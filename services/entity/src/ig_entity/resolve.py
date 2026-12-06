"""`entity.resolve` (03 §7.3, PL-25): a batch's mentions become entities, its chunks' links, and the feed's changes, in
one transaction under the corpus's lock, ending with the `applied` marker.

0. A job whose key is applied completes again with its stored mark and the counts its batch's rows give; otherwise the
   preceding batch must be applied.
1. Each span of an added chunk's text, under the corpus's extractor profile, resolves to the entity of its canonical
   key (`exact`: `canon`), created when new, with its name form `words(key)` registered in `forms`.
2. One `mention` link per chunk and entity, with the best score of the chunk's spans that resolve to it.
3. `name` links of each added chunk: the projectable forms among its lines' word n-grams, to every entity of the form.
4. `name` links of the forms this batch made projectable, onto the corpus's earlier current chunks (`scan`).
5. `remove` changes for every link of a chunk the batch retires.
6. The `applied` row; the job completes with `entity.batch.resolved.v1`.

The resolver reads the corpus as of its batch: a chunk that a later seal retired is still current for it, so a
resolver that lags behind later seals appends the same feed. Every `add` inserts a `links` row and every `remove`
deletes one; `change_seq` is gapless per corpus. A text that failed extraction has no spans, and a failure is final
(PL-28), so a batch's texts read the same whenever it is resolved; a text with neither row under the extractor profile
fails the job with `profile_mismatch`.
"""

from typing import Any

import psycopg
from ig_common.forms import NUMBER, canon, word_grams, words
from ig_common.worker import JobFailed, Task

JOB, RESOLVED = "entity.resolve", "entity.batch.resolved.v1"
Change = tuple[str, int, int, str, str | None, float | None]  # op, chunk, entity, link type, label, score

LOCK = "SELECT pg_advisory_xact_lock(hashtext('entity.links'), hashtext(%(corpus)s))"
APPLIED = "SELECT through_change_seq FROM entity.applied WHERE idempotency_key = %(key)s"
OPS = "SELECT op FROM entity.link_changes WHERE corpus_id = %(corpus)s AND batch_seq = %(seq)s"
CREATED = """
SELECT count(*) FROM entity.entities e JOIN entity.link_changes l
ON (l.corpus_id, l.change_seq) = (e.corpus_id, e.created_change_seq)
WHERE e.corpus_id = %(corpus)s AND l.batch_seq = %(seq)s
"""
PREVIOUS = "SELECT 1 FROM entity.applied WHERE corpus_id = %(corpus)s AND batch_seq = %(seq)s - 1"
CONFIG = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %(profile)s"
EXTRACTOR = "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %(corpus)s AND kind = 'extractor'"
BATCH = """
SELECT b.op, b.chunk_id, c.text, m.spans, f.text_hash IS NOT NULL
FROM ingestion_api.batch_chunks_v1 b
JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
LEFT JOIN entity.mentions m ON (m.text_hash, m.extractor_profile) = (c.text_hash, %(extractor)s)
LEFT JOIN entity.extraction_failures f ON (f.text_hash, f.extractor_profile) = (c.text_hash, %(extractor)s)
WHERE b.corpus_id = %(corpus)s AND b.batch_seq = %(seq)s
ORDER BY b.position NULLS LAST, b.chunk_id
"""
KNOWN = """
SELECT canonical_key, entity_id FROM entity.entities WHERE corpus_id = %(corpus)s AND canonical_key = ANY(%(keys)s)
"""
HIGH = "SELECT coalesce(max(change_seq), 0) FROM entity.link_changes WHERE corpus_id = %(corpus)s"
CREATE = """
INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, resolution_profile, created_change_seq)
SELECT %(corpus)s, k, k, l, %(profile)s, s
FROM unnest(%(keys)s::text[], %(labels)s::text[], %(seqs)s::bigint[]) WITH ORDINALITY AS u (k, l, s, o)
ORDER BY o
RETURNING canonical_key, entity_id
"""
FORMS = """
INSERT INTO entity.forms (corpus_id, form_words, entity_id, origin, projectable, resolution_profile)
SELECT %(corpus)s, f, e, 'canonical', p, %(profile)s
FROM unnest(%(forms)s::text[], %(ids)s::bigint[], %(projectable)s::boolean[]) AS u (f, e, p)
"""
NAMED = """
SELECT form_words, entity_id FROM entity.forms WHERE corpus_id = %(corpus)s AND projectable ORDER BY 1, 2
"""
EARLIER = """
SELECT chunk_id, text FROM ingestion_api.chunks_v1
WHERE corpus_id = %(corpus)s AND batch_seq < %(seq)s AND (retired_batch_seq IS NULL OR retired_batch_seq > %(seq)s)
ORDER BY batch_seq, chunk_id
"""
LINKED = """
SELECT chunk_id, entity_id, link_type FROM entity.links WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(retired)s)
ORDER BY 1, 2, 3
"""
CHANGES = """
INSERT INTO entity.link_changes (corpus_id, change_seq, batch_seq, op, chunk_id, entity_id, link_type, label, score,
                                 resolution_profile)
SELECT %(corpus)s, s, %(seq)s, op, c, e, t, l, sc, %(profile)s
FROM unnest(%(seqs)s::bigint[], %(ops)s::text[], %(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[],
            %(labels)s::text[], %(scores)s::float8[]) AS u (s, op, c, e, t, l, sc)
"""
ADD = """
INSERT INTO entity.links (corpus_id, chunk_id, entity_id, link_type)
SELECT %(corpus)s, c, e, t FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[]) AS u (c, e, t)
"""
DROP = "DELETE FROM entity.links WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(retired)s)"
MARK = """
INSERT INTO entity.applied (idempotency_key, corpus_id, stage, batch_seq, campaign_id, through_change_seq)
VALUES (%(key)s, %(corpus)s, 'resolve', %(seq)s, %(campaign)s, %(through)s)
"""


def projectable(form: str, config: dict[str, Any]) -> bool:
    """Whether a name form is matched in texts: long enough, short enough in words, and not a number unless allowed."""
    return (
        len(form) >= config["min_form_chars"]
        and len(form.split()) <= config["max_form_words"]
        and (config["numeric_forms"] or not NUMBER.fullmatch(form))
    )


def resolve(task: Task) -> None:
    """Resolve the job's batch, once, after its predecessor."""
    job, conn = task.job, task.conn
    if job.get("campaign_id"):  # a corpus-scoped replay has no batch
        raise JobFailed("invalid_request", "a reresolve arrives with plan WP3.10", False)
    params = {"corpus": job["corpus_id"], "seq": job["input"]["batch_seq"], "profile": job["profile_id"]}
    params |= {"key": job["idempotency_key"], "campaign": job.get("campaign_id")}
    with conn.transaction():
        conn.execute(LOCK, params)
        if marked := conn.execute(APPLIED, params).fetchone():  # the first completion's result, read again
            [(created,)] = conn.execute(CREATED, params).fetchall()
            return _finish(task, params, marked[0], created, conn.execute(OPS, params).fetchall())
        if params["seq"] > 1 and not conn.execute(PREVIOUS, params).fetchone():
            raise JobFailed("conflict", f"batch {params['seq'] - 1} of the corpus is not resolved yet", True)
        [(config,)] = conn.execute(CONFIG, params).fetchall()
        if (config.get("type"), config.get("retro_projection")) != ("exact", "scan"):
            raise JobFailed(
                "profile_mismatch", "this resolver keys as `exact` and projects by `scan` (PL-27, PL-29)", False
            )
        [(extractor,)] = conn.execute(EXTRACTOR, params).fetchall()
        batch = conn.execute(BATCH, params | {"extractor": extractor}).fetchall()
        if missing := sum(op == "add" and spans is None and not failed for op, _, _, spans, failed in batch):
            raise JobFailed("profile_mismatch", f"{missing} chunks have no rows under the extractor profile", False)
        added = [(chunk, text, spans or []) for op, chunk, text, spans, _ in batch if op == "add"]
        retired = [chunk for op, chunk, _, _, _ in batch if op == "retire"]
        [(high,)] = conn.execute(HIGH, params).fetchall()
        mentions, new, created = _entities(conn, params, config, added, high)
        changes = mentions + _named(conn, params, config, added) + _retro(conn, params, config, created)
        changes += [("remove", *link, None, None) for link in conn.execute(LINKED, params | {"retired": retired})]
        _write(conn, params, high, changes, retired)
        return _finish(task, params, high + len(changes), new, changes)


def _entities(
    conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any], added: list[Any], high: int
) -> tuple[list[Change], int, list[tuple[str, int]]]:
    """Steps 1 and 2: the batch's `mention` changes, numbered from `high`; how many entities it created, and their
    projectable forms."""
    best: dict[tuple[int, str], tuple[float, str]] = {}  # (chunk, key) -> (score, label), the first best kept
    for chunk, _, spans in added:
        for span in spans:
            key = canon(span["surface"])
            if key and ((chunk, key) not in best or span["score"] > best[chunk, key][0]):
                best[chunk, key] = (span["score"], span["label"])
    first: dict[str, tuple[int, str]] = {}  # a key's first `mention` change in the batch and that span's label
    for seq, ((_, key), (_, label)) in enumerate(best.items(), start=high + 1):
        first.setdefault(key, (seq, label))
    ids: dict[str, int] = dict(conn.execute(KNOWN, params | {"keys": list(first)}).fetchall())
    new = [key for key in first if key not in ids]
    rows = {"keys": new, "labels": [first[k][1] for k in new], "seqs": [first[k][0] for k in new]}
    ids |= dict(conn.execute(CREATE, params | rows).fetchall())
    forms = [words(key) for key in new]
    flags = [projectable(form, config) for form in forms]
    conn.execute(FORMS, params | {"forms": forms, "ids": [ids[k] for k in new], "projectable": flags})
    mentions: list[Change] = [
        ("add", chunk, ids[key], "mention", label, score) for (chunk, key), (score, label) in best.items()
    ]
    return mentions, len(new), [(form, ids[key]) for form, key, flag in zip(forms, new, flags, strict=True) if flag]


def _named(conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any], added: list[Any]) -> list[Change]:
    """Step 3: the `name` links of the added chunks, to every entity of each projectable form they hold."""
    grams = {chunk: word_grams(text, config["max_form_words"]) for chunk, text, _ in added}
    named: dict[str, list[int]] = {}
    for form, entity in conn.execute(NAMED, params):
        named.setdefault(form, []).append(entity)
    return [
        ("add", chunk, entity, "name", None, None)
        for chunk, held in grams.items()
        for form in sorted(held & named.keys())
        for entity in named[form]
    ]


def _retro(
    conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any], created: list[tuple[str, int]]
) -> list[Change]:
    """Step 4 (`scan`): the forms of the entities this batch created, projected onto the earlier current chunks, at
    most `retro_max` chunks a form; a new entity whose form was known already reaches that form's chunks too."""
    if not created:
        return []
    # ponytail: every earlier chunk is tokenised again for a batch's new forms, linear in the corpus; the automaton
    # and the `lexical` mode arrive with Stage 5's scale gate (PL-29)
    forms = {form for form, _ in created}
    found: dict[str, list[int]] = {}
    for chunk, text in conn.execute(EARLIER, params):
        for form in word_grams(text, config["max_form_words"]) & forms:
            found.setdefault(form, []).append(chunk)
    limit = config["retro_max"]
    reached = {form: chunks[:limit] if limit is not None else chunks for form, chunks in found.items()}
    links = sorted((chunk, entity) for form, entity in created for chunk in reached.get(form, []))
    return [("add", chunk, entity, "name", None, None) for chunk, entity in links]


def _write(
    conn: psycopg.Connection, params: dict[str, Any], high: int, changes: list[Change], retired: list[int]
) -> None:
    """The changes appended to the feed and applied to `links`, in sets; the `applied` row."""
    ops, chunks, entities, types, labels, scores = ([change[i] for change in changes] for i in range(6))
    feed = {"seqs": list(range(high + 1, high + 1 + len(changes))), "ops": ops, "chunks": chunks}
    conn.execute(CHANGES, params | feed | {"entities": entities, "types": types, "labels": labels, "scores": scores})
    add = [i for i, op in enumerate(ops) if op == "add"]
    links = {
        "chunks": [chunks[i] for i in add],
        "entities": [entities[i] for i in add],
        "types": [types[i] for i in add],
    }
    conn.execute(ADD, params | links)
    conn.execute(DROP, params | {"retired": retired})
    conn.execute(MARK, params | {"through": high + len(changes)})


def _finish(task: Task, params: dict[str, Any], through: int, created: int, changes: list[Any]) -> None:
    result = {
        "batch_seq": params["seq"],
        "cause": "batch",
        "through_change_seq": through,
        "entities_created": created,
        "entities_merged": 0,
        "links_added": sum(change[0] == "add" for change in changes),
        "links_removed": sum(change[0] == "remove" for change in changes),
        "resolution_profile": params["profile"],
    }
    with task.finish([(RESOLVED, f"batch:{params['seq']}", result)]):
        pass
