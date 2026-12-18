"""`entity.resolve` (03 §7.3, PL-25): a batch's mentions become entities, its chunks' links, and the feed's changes, in
one transaction under the corpus's lock, ending with the `applied` marker.

0. A job whose key is applied completes again with its stored mark and the counts its batch's rows give; otherwise the
   preceding batch must be applied.
1. Each span of an added chunk's text, under the corpus's extractor profile, resolves to the entity of its canonical
   key (`exact`: `key`, by the span's label), created when new, with its name form `words(key)` registered in `forms`;
   a new entity with a Cyrillic key shows its first mention's surface (03 §3.2, PL-113).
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

The one job of a `reresolve` campaign (03 §7.4, PL-23; scope corpus, no batch) replays steps 1 to 5 of every resolved
batch, in order, under its new profile into temporary copies of `forms` and `links` that its commit drops; it appends
the net change between the copy of `links` and the corpus's links to the feed and applies it, takes the copy's
`projectable` flags, stamps the entities with the profile, writes its `applied` row without a batch and completes with
cause `reresolve`. Readers see the old profile until that commit; a crash or a cancel leaves nothing behind. The replay
rests on the stored mentions and their keys being those that each batch was resolved from: a key the registry lacks,
a `mention` link in the net change, or a registered form the replay never met fails the job (`conflict`, for good).
"""

from typing import Any

import psycopg
from ig_common.forms import CYRILLIC, NUMBER, canon, lemmas, word_grams, words
from ig_common.worker import JobFailed, Task

JOB, RESOLVED = "entity.resolve", "entity.batch.resolved.v1"
Change = tuple[str, int, int, str, str | None, float | None]  # op, chunk, entity, link type, label, score

LIVE = {"forms": "entity.forms", "links": "entity.links"}
COPIES = {"forms": "pg_temp.forms", "links": "pg_temp.links"}  # a `reresolve`'s, made by `COPY`
COPY = (
    "CREATE TEMP TABLE forms (LIKE entity.forms INCLUDING ALL) ON COMMIT DROP",
    "CREATE TEMP TABLE links (LIKE entity.links INCLUDING ALL) ON COMMIT DROP",
)  # dropped at the commit: a worker keeps its connection, and the next `reresolve` on it makes them again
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
SELECT e.canonical_key, e.entity_id, f.entity_id IS NOT NULL FROM entity.entities e
LEFT JOIN {forms} f ON (f.corpus_id, f.entity_id, f.origin) = (e.corpus_id, e.entity_id, 'canonical')
WHERE e.corpus_id = %(corpus)s AND e.canonical_key = ANY(%(keys)s)
"""  # whether the entity's form is registered: always in the live tables, once the replay met its key in a copy
HIGH = "SELECT coalesce(max(change_seq), 0) FROM entity.link_changes WHERE corpus_id = %(corpus)s"
CREATE = """
INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, resolution_profile, created_change_seq)
SELECT %(corpus)s, k, f, l, %(profile)s, s
FROM unnest(%(keys)s::text[], %(shown)s::text[], %(labels)s::text[], %(seqs)s::bigint[])
    WITH ORDINALITY AS u (k, f, l, s, o)
ORDER BY o
RETURNING canonical_key, entity_id
"""
FORMS = """
INSERT INTO {forms} (corpus_id, form_words, entity_id, origin, projectable, resolution_profile)
SELECT %(corpus)s, f, e, 'canonical', p, %(profile)s
FROM unnest(%(forms)s::text[], %(ids)s::bigint[], %(projectable)s::boolean[]) AS u (f, e, p)
"""
NAMED = """
SELECT form_words, entity_id FROM {forms} WHERE corpus_id = %(corpus)s AND projectable ORDER BY 1, 2
"""
EARLIER = """
SELECT chunk_id, text FROM ingestion_api.chunks_v1
WHERE corpus_id = %(corpus)s AND batch_seq < %(seq)s AND (retired_batch_seq IS NULL OR retired_batch_seq > %(seq)s)
ORDER BY batch_seq, chunk_id
"""
LINKED = """
SELECT chunk_id, entity_id, link_type FROM {links} WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(retired)s)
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
INSERT INTO {links} (corpus_id, chunk_id, entity_id, link_type)
SELECT %(corpus)s, c, e, t FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[]) AS u (c, e, t)
"""
REMOVE = """
DELETE FROM {links} WHERE corpus_id = %(corpus)s AND (chunk_id, entity_id, link_type) IN (
    SELECT * FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[]))
"""
RESOLVED_BATCHES = """
SELECT batch_seq FROM entity.applied WHERE corpus_id = %(corpus)s AND stage = 'resolve' AND batch_seq IS NOT NULL
ORDER BY 1
"""
# the net change, removals first; a `mention` link depends on the stored mentions and their keys alone, and every
# profile of this release keys as `exact` does (03 §7.4), so only `name` links change, which carry no label or score
GONE = """
SELECT chunk_id, entity_id, link_type FROM entity.links WHERE corpus_id = %(corpus)s
EXCEPT SELECT chunk_id, entity_id, link_type FROM pg_temp.links WHERE corpus_id = %(corpus)s ORDER BY 1, 2, 3
"""
NEW = """
SELECT chunk_id, entity_id, link_type FROM pg_temp.links WHERE corpus_id = %(corpus)s
EXCEPT SELECT chunk_id, entity_id, link_type FROM entity.links WHERE corpus_id = %(corpus)s ORDER BY 1, 2, 3
"""
FORMS_LIVE = "SELECT count(*) FROM entity.forms WHERE corpus_id = %(corpus)s"
SWITCH = (
    """
    UPDATE entity.forms f SET projectable = c.projectable, resolution_profile = c.resolution_profile
    FROM pg_temp.forms c WHERE f.corpus_id = %(corpus)s
      AND (c.corpus_id, c.form_words, c.entity_id) = (f.corpus_id, f.form_words, f.entity_id)
    """,
    "UPDATE entity.entities SET resolution_profile = %(profile)s WHERE corpus_id = %(corpus)s",
)
MARK = """
INSERT INTO entity.applied (idempotency_key, corpus_id, stage, batch_seq, campaign_id, through_change_seq)
VALUES (%(key)s, %(corpus)s, 'resolve', %(seq)s, %(campaign)s, %(through)s)
"""


UNLEMMATISED = {"date", "product"}  # labels whose key keeps its case forms: their words' lemmas join wrongly (L3.2)


def key(surface: str, label: str) -> str:
    """A mention's canonical key under `exact` (03 §3.2, PL-113): `canon`, its Cyrillic words as their lemmas unless the
    label is in `UNLEMMATISED`."""
    form = canon(surface)
    return form if label in UNLEMMATISED else lemmas(form)


def display(surface: str, k: str) -> str:
    """What an entity of key `k` shows (03 §3.2): the surface of its first mention when the key has a Cyrillic letter,
    else the key, as the prototype showed it."""
    return surface if CYRILLIC.search(k) else k


def projectable(form: str, config: dict[str, Any]) -> bool:
    """Whether a name form is matched in texts: long enough, short enough in words, and not a number unless allowed."""
    return (
        len(form) >= config["min_form_chars"]
        and len(form.split()) <= config["max_form_words"]
        and (config["numeric_forms"] or not NUMBER.fullmatch(form))
    )


def resolve(task: Task) -> None:
    """Resolve the job's batch, once, after its predecessor; or replay the corpus under a `reresolve`'s profile."""
    job, conn = task.job, task.conn
    replay = job["input"].get("cause") == "reresolve"
    params = {"corpus": job["corpus_id"], "seq": None if replay else job["input"]["batch_seq"]}
    params |= {"profile": job["profile_id"], "key": job["idempotency_key"], "campaign": job.get("campaign_id")}
    with conn.transaction():
        conn.execute(LOCK, params)
        if marked := conn.execute(APPLIED, params).fetchone():  # the first completion's result, read again
            # a `reresolve`'s feed rows have no batch to count them by, so its repeat reports its mark alone; no
            # operation repeats a job that completed, which it did in the transaction of its writes
            [(created,)] = conn.execute(CREATED, params).fetchall()
            return _finish(task, params, marked[0], created, conn.execute(OPS, params).fetchall())
        if params["seq"] is not None and params["seq"] > 1 and not conn.execute(PREVIOUS, params).fetchone():
            raise JobFailed("conflict", f"batch {params['seq'] - 1} of the corpus is not resolved yet", True)
        [(config,)] = conn.execute(CONFIG, params).fetchall()
        if (config.get("type"), config.get("retro_projection")) != ("exact", "scan"):
            raise JobFailed(
                "profile_mismatch", "this resolver keys as `exact` and projects by `scan` (PL-27, PL-29)", False
            )
        [(params["extractor"],)] = conn.execute(EXTRACTOR, params).fetchall()
        [(high,)] = conn.execute(HIGH, params).fetchall()
        if replay:
            changes, new = _reresolve(conn, params, config), 0
        else:
            changes, new = _batch(conn, params, config, high, LIVE)
            _apply(conn, params, changes, LIVE)
        _append(conn, params, high, changes)
        return _finish(task, params, high + len(changes), new, changes)


def _batch(
    conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any], high: int, tables: dict[str, str]
) -> tuple[list[Change], int]:
    """Steps 1 to 5 of batch `params["seq"]` on `tables`, the live ones or a replay's copies: its changes, numbered
    from `high`, and how many entities it created."""
    batch = conn.execute(BATCH, params).fetchall()
    if missing := sum(op == "add" and spans is None and not failed for op, _, _, spans, failed in batch):
        raise JobFailed("profile_mismatch", f"{missing} chunks have no rows under the extractor profile", False)
    added = [(chunk, text, spans or []) for op, chunk, text, spans, _ in batch if op == "add"]
    retired = [chunk for op, chunk, _, _, _ in batch if op == "retire"]
    mentions, new, created = _entities(conn, params, config, added, high, tables)
    changes = mentions + _named(conn, params, config, added, tables) + _retro(conn, params, config, created)
    linked = conn.execute(LINKED.format(**tables), params | {"retired": retired})
    return changes + [("remove", c, e, t, None, None) for c, e, t in linked], new


def _reresolve(conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any]) -> list[Change]:
    """Every resolved batch replayed in order into the copies; the net change from the corpus's links to the copy's
    applied to the live links, the copy's flags taken and the entities stamped: the change to append."""
    for statement in COPY:
        conn.execute(statement)
    for (seq,) in conn.execute(RESOLVED_BATCHES, params).fetchall():
        replayed, created = _batch(conn, params | {"seq": seq}, config, 0, COPIES)
        if created:  # each entity exists, unless a stored mention changed since its batch was resolved
            raise JobFailed("conflict", f"batch {seq} replays a key that the corpus's registry lacks", False)
        _apply(conn, params, replayed, COPIES)
    changes: list[Change] = [("remove", c, e, t, None, None) for c, e, t in conn.execute(GONE, params)]
    changes += [("add", c, e, t, None, None) for c, e, t in conn.execute(NEW, params)]
    if any(link_type == "mention" for _, _, _, link_type, _, _ in changes):
        raise JobFailed("conflict", "the replay changes a `mention` link: a stored mention changed", False)
    _apply(conn, params, changes, LIVE)
    [(registered,)] = conn.execute(FORMS_LIVE, params).fetchall()
    if conn.execute(SWITCH[0], params).rowcount != registered:  # every form of the corpus takes the copy's flag
        raise JobFailed("conflict", "the replay did not meet every registered form", False)
    conn.execute(SWITCH[1], params)
    return changes


def _entities(
    conn: psycopg.Connection,
    params: dict[str, Any],
    config: dict[str, Any],
    added: list[Any],
    high: int,
    tables: dict[str, str],
) -> tuple[list[Change], int, list[tuple[str, int]]]:
    """Steps 1 and 2: the batch's `mention` changes, numbered from `high`; how many entities it created, and the
    projectable forms it registered."""
    # (chunk, key) -> the first best span's score, label and surface
    best: dict[tuple[int, str], tuple[float, str, str]] = {}
    for chunk, _, spans in added:
        for span in spans:
            k = key(span["surface"], span["label"])
            if k and ((chunk, k) not in best or span["score"] > best[chunk, k][0]):
                best[chunk, k] = (span["score"], span["label"], span["surface"])
    first: dict[str, tuple[int, str, str]] = {}  # a key's first `mention` change in the batch: seq, label, surface
    for seq, ((_, k), (_, label, surface)) in enumerate(best.items(), start=high + 1):
        first.setdefault(k, (seq, label, surface))
    known = conn.execute(KNOWN.format(**tables), params | {"keys": list(first)}).fetchall()
    ids = {key: entity for key, entity, _ in known}
    registered = {key for key, _, form in known if form}
    new = [key for key in first if key not in ids]  # in a replay, none
    made = [(k, *first[k]) for k in new]
    rows = {
        "keys": new,
        "shown": [display(surface, k) for k, _, _, surface in made],
        "labels": [label for _, _, label, _ in made],
        "seqs": [seq for _, seq, _, _ in made],
    }
    ids |= dict(conn.execute(CREATE, params | rows).fetchall())
    keys = [key for key in first if key not in registered]
    forms = [words(key) for key in keys]
    flags = [projectable(form, config) for form in forms]
    rows = {"forms": forms, "ids": [ids[k] for k in keys], "projectable": flags}
    conn.execute(FORMS.format(**tables), params | rows)
    mentions: list[Change] = [
        ("add", chunk, ids[key], "mention", label, score) for (chunk, key), (score, label, _) in best.items()
    ]
    return mentions, len(new), [(form, ids[key]) for form, key, flag in zip(forms, keys, flags, strict=True) if flag]


def _named(
    conn: psycopg.Connection, params: dict[str, Any], config: dict[str, Any], added: list[Any], tables: dict[str, str]
) -> list[Change]:
    """Step 3: the `name` links of the added chunks, to every entity of each projectable form they hold."""
    grams = {chunk: word_grams(text, config["max_form_words"]) for chunk, text, _ in added}
    named: dict[str, list[int]] = {}
    for form, entity in conn.execute(NAMED.format(**tables), params):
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
    """Step 4 (`scan`): the forms this batch registered, projected onto the earlier current chunks, at most
    `retro_max` chunks a form; a new entity whose form was known already reaches that form's chunks too."""
    if not created:
        return []
    # ponytail: every earlier chunk is tokenised again for a batch's new forms, and its Cyrillic words lemmatised past
    # what `forms.lemma`'s cache of 65,536 words holds, linear in the corpus; the automaton and the `lexical` mode
    # arrive with Stage 5's scale gate (PL-29)
    forms = {form for form, _ in created}
    found: dict[str, list[int]] = {}
    for chunk, text in conn.execute(EARLIER, params):
        for form in word_grams(text, config["max_form_words"]) & forms:
            found.setdefault(form, []).append(chunk)
    reached = {form: chunks[: config["retro_max"]] for form, chunks in found.items()}  # null: every chunk
    links = sorted((chunk, entity) for form, entity in created for chunk in reached.get(form, []))
    return [("add", chunk, entity, "name", None, None) for chunk, entity in links]


def _apply(conn: psycopg.Connection, params: dict[str, Any], changes: list[Change], tables: dict[str, str]) -> None:
    """The changes applied to `tables`' links, in sets."""
    for op, statement in (("add", ADD), ("remove", REMOVE)):
        picked = [change for change in changes if change[0] == op]
        links = {"chunks": [c[1] for c in picked], "entities": [c[2] for c in picked], "types": [c[3] for c in picked]}
        conn.execute(statement.format(**tables), params | links)


def _append(conn: psycopg.Connection, params: dict[str, Any], high: int, changes: list[Change]) -> None:
    """The changes appended to the feed, numbered from `high`, in a set; the `applied` row."""
    ops, chunks, entities, types, labels, scores = ([change[i] for change in changes] for i in range(6))
    feed = {"seqs": list(range(high + 1, high + 1 + len(changes))), "ops": ops, "chunks": chunks}
    conn.execute(CHANGES, params | feed | {"entities": entities, "types": types, "labels": labels, "scores": scores})
    conn.execute(MARK, params | {"through": high + len(changes)})


def _finish(task: Task, params: dict[str, Any], through: int, created: int, changes: list[Any]) -> None:
    result = {
        "batch_seq": params["seq"],
        "cause": "batch" if params["seq"] else "reresolve",
        "through_change_seq": through,
        "entities_created": created,
        "entities_merged": 0,
        "links_added": sum(change[0] == "add" for change in changes),
        "links_removed": sum(change[0] == "remove" for change in changes),
        "resolution_profile": params["profile"],
    }
    subject = f"batch:{params['seq']}" if params["seq"] else f"corpus:{params['corpus']}"
    with task.finish([(RESOLVED, subject, result)]):
        pass
