"""`description.refresh_concepts` (06 §7.2, §7.6; PL-57, PL-58): the passports of the concepts that the epochs above
the corpus's applied one changed, under the job's passport profile.

The job reads the corpus's newest epoch E, whatever epoch its scope names, and stamps E as the basis of the passports it
writes, of `applied` and of its event. It leaves out what is newer than E's batch B: a concept created after B, a
membership assigned after B; a chunk counts as current when it was not retired at or before B. The nodes it refreshes
are the concepts the epochs' changes name (an `entity:` reference is ignored) and the set-based repair's: an active
concept without a passport of the job's profile, every one in a `repassport` (09 §8), and a passport of a concept that
is not active, every concept of the old run after a `regrow` included. Each node is refreshed in a transaction of its
own, under a lock of the corpus's term counts, so that an attempt whose lease ran out and the attempt after it never
apply one node's difference twice; under it, a node whose passport is already on a newer basis, or on the job's and of
its profile, is left as it is, since a later attempt or job wrote it. An active concept gets its term counts, entities,
their profile by type, representative chunks and sketch, and `term_totals` and `level_stats` move by the difference of
its old and new counts; its `fresh` summary turns `stale` when its members shifted beyond the summary profile's
`stale_shift` or a source of it has no current chunk left in the concept (PL-140), and a summary closed while it was
dormant turns `stale`. A concept that is not active loses its passport, term counts and entity counts, and its summary
is closed. The job completes with `applied` at E and `description.passports.updated.v1`.

The representative chunks are nearest a centroid the growth made, so they are picked among the members' vectors as the
growth read them: less their scripts' means where the growth has them (04 §3.3, step 3c), the run's own under adaptive
centring, else its profile's. `frame` reads them with the centroids in one statement, on E's growth run, so a node never
mixes a centroid and means of two frames; after a regrow's switch E's run has no frame, and its nodes are left to the
job of the switch's epoch."""

from collections import Counter
from collections.abc import Mapping
from typing import Any

import numpy as np
import psycopg
from ig_common.centring import ScriptMeans, centred
from ig_common.worker import JobFailed, Task
from psycopg.types.json import Jsonb

from ig_description import passport, summaries

JOB, UPDATED = "description.refresh_concepts", "description.passports.updated.v1"
PROFILE = "SELECT kind, config FROM pipeline_api.profiles_v1 WHERE profile_id = %s"
EPOCH = """
SELECT epoch, through_batch_seq, growth_run FROM graph_api.epochs_v1 WHERE corpus_id = %s ORDER BY epoch DESC LIMIT 1
"""
APPLIED = "SELECT epoch FROM description.applied WHERE corpus_id = %s AND stream = 'concepts'"
ACTIVE = """
SELECT concept_id FROM graph_api.concepts_v1
WHERE corpus_id = %(corpus)s AND status = 'active' AND created_batch_seq <= %(through)s
"""
NODES = f"""
SELECT substr(c.node_ref, 9)::bigint FROM graph_api.epoch_changes_v1 c
WHERE c.corpus_id = %(corpus)s AND c.epoch > %(applied)s AND c.epoch <= %(epoch)s AND c.node_ref LIKE 'concept:%%'
  AND NOT EXISTS (
    SELECT FROM description.passports p
    WHERE (p.corpus_id, p.node_ref) = (c.corpus_id, c.node_ref) AND (p.basis->>'epoch')::bigint >= %(epoch)s
  )  -- a repeat skips a passport already on the basis (06 §7.6)
UNION
SELECT concept_id FROM ({ACTIVE}) a
WHERE NOT EXISTS (
    SELECT FROM description.passports p
    WHERE (p.corpus_id, p.node_ref, p.passport_profile) = (%(corpus)s, 'concept:' || a.concept_id, %(profile)s)
)
UNION
SELECT substr(node_ref, 9)::bigint FROM description.passports
WHERE corpus_id = %(corpus)s AND node_ref LIKE 'concept:%%'
  AND node_ref NOT IN (SELECT 'concept:' || concept_id FROM ({ACTIVE}) a)
ORDER BY 1
"""  # the changed concepts, then the repair's: active without a passport of the profile, a passport of an inactive one
# The centroids of `concepts` on the growth run `run` if it is the active one (with `through`, only the active ones
# within that batch) and, on the first row, the means its growth read the vectors on: its own, else its profile's. No
# row: the run is no longer active. Without `means`, the centroids alone.
FRAME = """
SELECT c.concept_id, c.centroid::real[], CASE WHEN %(means)s AND row_number() OVER (ORDER BY c.concept_id) = 1
                                              THEN coalesce(r.script_means, p.config->'script_means') END
FROM graph_api.growth_runs_v1 r JOIN pipeline_api.profiles_v1 p ON p.profile_id = r.growth_profile
LEFT JOIN graph_api.concepts_v1 c ON c.corpus_id = r.corpus_id AND c.concept_id = ANY(%(concepts)s::bigint[])
  AND (%(through)s::bigint IS NULL OR c.status = 'active' AND c.created_batch_seq <= %(through)s)
WHERE r.growth_run = %(run)s
ORDER BY c.concept_id
"""
MEMBERS = """
SELECT c.chunk_id, c.text, c.lang, v.vector::real[] FROM graph_api.chunk_concepts_v1 m
JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (m.corpus_id, m.chunk_id)
JOIN pipeline_api.corpus_profiles_v1 b ON (b.corpus_id, b.kind) = (m.corpus_id, 'embedding')
JOIN ingestion_api.chunk_vectors_v1 v
  ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (c.corpus_id, c.chunk_id, b.profile_id)
WHERE m.corpus_id = %(corpus)s AND m.concept_id = %(concept)s AND m.assigned_batch_seq <= %(through)s
  AND (c.retired_batch_seq IS NULL OR c.retired_batch_seq > %(through)s)
ORDER BY c.chunk_id
"""
ENTITIES = """
SELECT x.entity_id, e.canonical_form, e.label, count(*), n.mention_degree, coalesce(n.specificity, 0),
       n.anchor_status = 'bridging'
FROM graph_api.chunk_entities_v1 x
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = x.entity_id
JOIN entity_api.entities_v1 e ON e.entity_id = x.entity_id
WHERE x.corpus_id = %s AND x.link_type = 'mention' AND x.chunk_id = ANY(%s::bigint[])
GROUP BY 1, 2, 3, 5, 6, 7
"""  # the entities the node's chunks mention, in how many of them, and which are bridging anchors (06 §3, DE-3)
PASSPORT = """
INSERT INTO description.passports (corpus_id, node_ref, top_terms, top_entities, entity_profile, medoid_chunks,
                                   member_count, members_sketch, basis, passport_profile)
VALUES (%(corpus)s, %(node)s, %(top_terms)s, %(top_entities)s, %(entity_profile)s, %(medoid_chunks)s,
        %(member_count)s, %(members_sketch)s::bigint[], %(basis)s, %(passport_profile)s)
ON CONFLICT (corpus_id, node_ref) DO UPDATE
SET top_terms = excluded.top_terms, top_entities = excluded.top_entities,
    entity_profile = excluded.entity_profile, medoid_chunks = excluded.medoid_chunks,
    member_count = excluded.member_count, members_sketch = excluded.members_sketch, basis = excluded.basis,
    passport_profile = excluded.passport_profile
"""
SUMMARY = """
SELECT s.state, s.members_sketch, (p.config->>'stale_shift')::float8 FROM description.summaries s
LEFT JOIN pipeline_api.profiles_v1 p ON p.profile_id = s.summary_profile
WHERE (s.corpus_id, s.node_ref) = (%s, %s) FOR UPDATE OF s
"""
NODE = "WHERE corpus_id = %(corpus)s AND node_ref = %(node)s"
LOCK = "SELECT pg_advisory_xact_lock(hashtext('description.terms'), hashtext(%(corpus)s))"
TOTALS = (
    "FROM description.term_totals WHERE corpus_id = %(corpus)s AND level = %(level)s AND term = ANY(%(terms)s::text[])"
)
STATS = "SELECT nodes, terms_total FROM description.level_stats WHERE corpus_id = %(corpus)s AND level = %(level)s"
MOVE = """
INSERT INTO description.term_totals (corpus_id, level, term, f)
SELECT %(corpus)s, %(level)s, t, f FROM unnest(%(terms)s::text[], %(fs)s::bigint[]) AS x (t, f)
ON CONFLICT (corpus_id, level, term) DO UPDATE SET f = excluded.f
"""
NODE_TERMS = """
INSERT INTO description.node_terms (corpus_id, node_ref, term, tf)
SELECT %(corpus)s, %(node)s, t, n FROM unnest(%(terms)s::text[], %(tfs)s::integer[]) AS x (t, n)
"""
NODE_ENTITIES = """
INSERT INTO description.node_entities (corpus_id, node_ref, entity_id, chunks)
SELECT %(corpus)s, %(node)s, e, n FROM unnest(%(entities)s::bigint[], %(chunks)s::integer[]) AS x (e, n)
"""
LEVEL = """
INSERT INTO description.level_stats (corpus_id, level, nodes, terms_total)
VALUES (%(corpus)s, %(level)s, %(nodes)s, %(total)s)
ON CONFLICT (corpus_id, level) DO UPDATE SET nodes = excluded.nodes, terms_total = excluded.terms_total
"""
CLOSE = f"UPDATE description.summaries SET state = 'closed' {NODE} AND state <> 'closed'"
BASED = f"""
SELECT FROM description.passports {NODE} AND ((basis->>'epoch')::bigint > %(epoch)s
    OR (basis->>'epoch')::bigint = %(epoch)s AND passport_profile = %(profile)s)
"""
APPLY = """
INSERT INTO description.applied (corpus_id, stream, epoch) VALUES (%s, 'concepts', %s)
ON CONFLICT (corpus_id, stream) DO UPDATE SET epoch = excluded.epoch
"""


def configured(conn: psycopg.Connection, profile_id: str) -> Any:
    """The configuration of the job's passport profile."""
    found = conn.execute(PROFILE, (profile_id,)).fetchone()
    if found is None or found[0] != "passport":
        raise JobFailed("profile_mismatch", f"{profile_id} is not a passport profile", retryable=False)
    if "kept_per_node" in found[1]["entities"] and "per_label" not in found[1]["entities"]:  # 06 §3.1
        raise JobFailed("profile_mismatch", f"{profile_id} has no entities.per_label", retryable=False)
    return found[1]


def refresh_concepts(task: Task) -> None:
    job, conn = task.job, task.conn
    corpus, profile_id = job["corpus_id"], job["profile_id"]
    config = configured(conn, profile_id)
    newest = conn.execute(EPOCH, (corpus,)).fetchone()
    if newest is None:
        raise JobFailed("not_found", f"corpus {corpus} has no epoch", retryable=False)
    [applied] = conn.execute(APPLIED, (corpus,)).fetchone() or [0]
    named = {"corpus": corpus, "applied": applied, "epoch": newest[0], "through": newest[1], "run": newest[2]}
    named |= {"profile": profile_id}
    updated = staled = 0
    for (concept,) in conn.execute(NODES, named).fetchall():
        task.check()  # a lost lease stops the job between nodes (09 §4)
        changed, turned = refreshed(conn, named | {"concept": concept}, config)
        updated, staled = updated + changed, staled + turned
    payload = {"scope": "concepts", "basis": {"epoch": newest[0]}, "nodes_updated": updated}
    payload |= {"summaries_staled": staled, "passport_profile": profile_id}
    with task.finish([(UPDATED, f"epoch:{newest[0]}", payload)]) as tx:
        tx.execute(APPLY, (corpus, newest[0]))


def frame(
    conn: psycopg.Connection, run: int, concepts: list[int], through: int | None = None, means: bool = True
) -> tuple[dict[int, list[float]], ScriptMeans | None] | None:
    """The centroids of `concepts` on growth run `run` (with `through`, only the active ones within that batch) and,
    with `means`, the script means under which its growth read the vectors they came from (04 §3.3, step 3c), in one
    read; None when the run is no longer the corpus's active one."""
    found = conn.execute(FRAME, {"run": run, "concepts": concepts, "through": through, "means": means}).fetchall()
    if not found:
        return None
    return {concept: centroid for concept, centroid, _ in found if concept is not None}, found[0][2]


def refreshed(conn: psycopg.Connection, named: Mapping[str, Any], config: Any) -> tuple[bool, bool]:
    """One concept, in a transaction of its own: whether its passport changed, and whether its summary turned
    stale. A concept of a run a regrow switched out changes nothing: the switch's epoch refreshes it."""
    corpus, node, concept, through = named["corpus"], f"concept:{named['concept']}", named["concept"], named["through"]
    read = frame(conn, named["run"], [concept], through)
    if read is None:
        return False, False
    centroids, means = read
    if concept not in centroids:  # not active, or a concept of a batch beyond the epoch's
        with conn.transaction():
            return not ahead(conn, {**named, "node": node}) and removed(conn, corpus, node), False
    centroid = centroids[concept]
    members = conn.execute(MEMBERS, named).fetchall()
    terms = config["terms"]
    counts: Counter[str] = Counter()
    for _, text, lang, _ in members:
        counts.update(
            passport.term_counts(text, passport.stop_words(terms, lang), terms["ngrams"], terms["min_letters"])
        )
    ids = [chunk for chunk, *_ in members]
    rows = conn.execute(ENTITIES, (corpus, ids)).fetchall()
    held, profile = profiled(rows, len(members), config["entities"])
    medoids = config["medoids"]
    vectors = np.array([vector for *_, vector in members], dtype=np.float64).reshape(len(members), len(centroid))
    vectors = centred(vectors, [text for _, text, *_ in members], means)
    chosen = passport.medoids(
        ids, vectors, np.array(centroid), medoids["candidates"], medoids["count"], medoids["diversity"]
    )
    size = config["sketch"]["size"]
    sketch = passport.sketch(ids, size)
    kept = passport.kept(counts, terms["kept_per_node"])
    with (
        conn.transaction()
    ):  # under the lock: written by a later attempt, or no longer active and perhaps removed by one
        again = None if ahead(conn, {**named, "node": node}) else frame(conn, named["run"], [concept], through, False)
        if again is None or concept not in again[0]:
            return False, False
        f, a = stored(conn, corpus, node, kept, held, keeps=True)
        top = passport.top_terms(kept, f, a, terms["count"])
        bridging = ((e, form, n, s) for e, form, _, n, _, s, bridges in rows if bridges)
        entities = passport.top_entities(bridging, config["entities"]["count"])
        parts: dict[str, Any] = {"corpus": corpus, "node": node, "passport_profile": named["profile"]}
        parts |= {"top_terms": Jsonb(top), "top_entities": Jsonb(entities), "medoid_chunks": Jsonb(chosen)}
        parts |= {"entity_profile": profile and Jsonb(profile), "member_count": len(members), "members_sketch": sketch}
        conn.execute(PASSPORT, parts | {"basis": Jsonb({"epoch": named["epoch"]})})
        return True, staled(conn, corpus, node, sketch, size) or summaries.unsourced(conn, corpus, None, node) > 0


def profiled(
    rows: list[tuple[Any, ...]], memberships: int, limits: Mapping[str, int]
) -> tuple[dict[int, int], dict[str, Any] | None]:
    """The entity counts a concept stores and its entity profile, counted before their cut (06 §5): none under a
    passport profile without `entities.kept_per_node`, as profiles registered before PL-135 are."""
    if "kept_per_node" not in limits:
        return {}, None
    chunks = {entity: n for entity, _, _, n, *_ in rows}
    held = passport.kept(chunks, limits["kept_per_node"])
    capped = len(held) < len(chunks)
    return held, passport.entity_profile((row[:5] for row in rows), memberships, limits["per_label"], capped)


def ahead(conn: psycopg.Connection, named: Mapping[str, Any]) -> bool:
    """Under the lock of the corpus's term counts: whether the node's passport is already on a newer basis than the
    job's, or on its basis and of its profile. Then a later attempt or job wrote it after this attempt's lease ran out,
    and this one writes nothing."""
    conn.execute(LOCK, named)
    return conn.execute(BASED, named).fetchone() is not None


def stored(
    conn: psycopg.Connection,
    corpus: str,
    node: str,
    new: Mapping[str, int],
    entities: Mapping[int, int],
    keeps: bool,
) -> tuple[dict[str, int], float]:
    """The concept's stored term counts replaced by `new` and its entity counts by `entities`, and level 0's
    `term_totals` and `level_stats` moved by the terms' difference (PL-58); `keeps`: whether the node has a passport
    afterwards. The level's totals of `new`'s terms and its terms per node, `A`, after the move."""
    named = {"corpus": corpus, "level": 0, "node": node}
    conn.execute(LOCK, named)  # a node's counts and the level's totals move one transaction at a time (09 §4)
    old: dict[str, int] = dict(conn.execute(f"SELECT term, tf FROM description.node_terms {NODE}", named).fetchall())
    had = conn.execute(f"SELECT FROM description.passports {NODE} FOR UPDATE", named).fetchone() is not None
    diff = {t: n for t in old.keys() | new.keys() if (n := new.get(t, 0) - old.get(t, 0))}
    if diff:
        held: dict[str, int] = dict(
            conn.execute(f"SELECT term, f {TOTALS} FOR UPDATE", named | {"terms": list(diff)}).fetchall()
        )
        after = {t: held.get(t, 0) + n for t, n in diff.items()}
        conn.execute(f"DELETE {TOTALS}", named | {"terms": [t for t, f in after.items() if not f]})
        moved = {t: f for t, f in after.items() if f}
        conn.execute(MOVE, named | {"terms": list(moved), "fs": list(moved.values())})
        conn.execute(f"DELETE FROM description.node_terms {NODE}", named)
        conn.execute(NODE_TERMS, named | {"terms": list(new), "tfs": list(new.values())})
    if dict(conn.execute(f"SELECT entity_id, chunks FROM description.node_entities {NODE}", named)) != entities:
        conn.execute(f"DELETE FROM description.node_entities {NODE}", named)
        conn.execute(NODE_ENTITIES, named | {"entities": list(entities), "chunks": list(entities.values())})
    nodes, total = conn.execute(f"{STATS} FOR UPDATE", named).fetchone() or (0, 0)
    nodes, total = nodes + keeps - had, total + sum(diff.values())
    conn.execute(LEVEL, named | {"nodes": nodes, "total": total})
    f: dict[str, int] = dict(conn.execute(f"SELECT term, f {TOTALS}", named | {"terms": list(new)}).fetchall())
    return f, total / nodes if nodes else 0.0


def removed(conn: psycopg.Connection, corpus: str, node: str) -> bool:
    """The concept's passport, term counts and entity counts removed and its summary closed; whether there was any to
    remove or close."""
    stored(conn, corpus, node, {}, {}, keeps=False)
    named = {"corpus": corpus, "node": node}
    gone = conn.execute(f"DELETE FROM description.passports {NODE}", named).rowcount
    closed = conn.execute(CLOSE, named).rowcount
    return bool(gone or closed)


def staled(conn: psycopg.Connection, corpus: str, node: str, sketch: list[int], size: int) -> bool:
    """The node's summary turned `stale`: a `fresh` one whose members shifted beyond its own profile's `stale_shift`
    (DE-7), or one closed while its concept was dormant (06 §7.1); whether it turned."""
    found = conn.execute(SUMMARY, (corpus, node)).fetchone()
    if found is None:
        return False
    state, before, shift = found
    if not (
        state == "closed"
        or state == "fresh"
        and shift is not None
        and 1 - passport.similarity(before or [], sketch, size) > shift
    ):
        return False
    conn.execute(
        "UPDATE description.summaries SET state = 'stale' WHERE (corpus_id, node_ref) = (%s, %s)", (corpus, node)
    )
    return True
