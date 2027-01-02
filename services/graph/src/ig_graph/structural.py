"""`graph.build_structural` (04 §7.3, §7.8; PL-24): the entity feed's link changes applied to a corpus's structural
and name layers, one job a transaction, in set-based statements.

0. A job whose key is logged completes again with its logged counters and writes nothing. A batch job needs the
   preceding batch applied, or it fails with `conflict` (retryable).
1. The feed's changes above the applied offset, up to the job's `through_change_seq`, in order.
2. An `add` inserts its `chunk_entities` row, a `remove` deletes it, and the entity's degree of the link type moves
   by one. A link changes at most once a build: the feed adds a link only when it is absent, and a retired chunk never
   returns (03 §6). `any_degree`, the chunks by either link, moves by the changed pairs of a chunk and an entity that
   hold a link after the build less those that held one before it. A `merge` fails the job until Stage 5 (PL-27).
3. `current_chunks` moves by the batch's added and retired chunks.
4. The statuses of the entities the changes touched follow their degrees and the caps: `max_degree` for the anchor
   layer, `bridge_degree` for the name layer (the `absolute` mode until Stage 5).
5. The co-mention edges of the entities whose `mention` links changed are deleted and derived again from
   `chunk_entities`: two bridging anchors, each held by at most `link_degree` chunks, that share a chunk.
6. The pending changes of the batch's entities, if the corpus binds a growth profile and so publishes epochs: a new
   node `created`, a changed status `status_changed` (04 §7.5 files them into the epoch of the batch); the log row
   under the job's key, with the counters after it; the markers; `graph.structural.built.v1`.

A threshold sweep (cause `threshold_sweep`, the job of a `restructure` campaign) applies no link changes: under its own
profile's caps it evaluates every entity of the corpus again and derives all its co-mention edges again, files the
status changes at the layer's batch marker (the lower marker of 04 §5: a campaign runs on a quiet corpus, whose two
layers have applied the same batch), records the profile, and moves neither the batch marker nor `current_chunks`.
A build of cause `reresolve` (after a `reresolve` campaign's job) applies the job's net change as a batch's build
applies its changes, after no particular batch, and moves neither marker of a batch either.
"""

from typing import Any

import psycopg
from ig_common.worker import JobFailed, Task
from psycopg.types.json import Jsonb

JOB, BUILT = "graph.build_structural", "graph.structural.built.v1"
CAPS = ("max_degree", "link_degree", "bridge_degree")
COLUMNS = ("chunks", "entities", "types", "labels", "scores")  # of a change after its `op`

CONFIG = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %(profile)s"
START = """
INSERT INTO graph.structural_state (corpus_id, structural_profile, max_degree, link_degree, bridge_degree)
VALUES (%(corpus)s, %(profile)s, %(max_degree)s, %(link_degree)s, %(bridge_degree)s)
ON CONFLICT (corpus_id) DO NOTHING
"""
# No lock: a corpus's builds share one ordering key, which claim rule 1 runs one at a time, and a second run of a job
# (a lost lease) rolls back at its log row's key
STATE = """
SELECT structural_profile, applied_change_seq, applied_batch_seq FROM graph.structural_state
WHERE corpus_id = %(corpus)s
"""
LOGGED = "SELECT counts FROM graph.structural_log WHERE idempotency_key = %(key)s"
FEED = """
SELECT op, chunk_id, entity_id, link_type, label, score FROM entity_api.link_changes_v1
WHERE corpus_id = %(corpus)s AND change_seq > %(applied)s AND change_seq <= %(through)s ORDER BY change_seq
"""
INSERT = """
INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)
SELECT %(corpus)s, c, e, t, l, s
FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[], %(labels)s::text[],
            %(scores)s::float8[]) AS u (c, e, t, l, s)
"""
DELETE = """
DELETE FROM graph.chunk_entities WHERE corpus_id = %(corpus)s AND (chunk_id, entity_id, link_type) IN (
    SELECT * FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[], %(types)s::text[]))
"""
HELD = """
SELECT entity_id, count(DISTINCT chunk_id) FROM graph.chunk_entities WHERE corpus_id = %(corpus)s
AND (chunk_id, entity_id) IN (SELECT * FROM unnest(%(chunks)s::bigint[], %(entities)s::bigint[])) GROUP BY entity_id
"""  # of the changed pairs, those with a link of either type
NODES = """
INSERT INTO graph.entity_nodes (entity_id, corpus_id, anchor_status, name_status)
SELECT e, %(corpus)s, 'singleton', 'singleton' FROM unnest(%(entities)s::bigint[]) AS e
ON CONFLICT (entity_id) DO NOTHING
RETURNING entity_id
"""  # degrees move in a second statement: a candidate row's CHECK fails on a negative change before any conflict
DEGREES = """
UPDATE graph.entity_nodes n
SET mention_degree = n.mention_degree + u.m, name_degree = n.name_degree + u.k, any_degree = n.any_degree + u.a
FROM unnest(%(entities)s::bigint[], %(mention)s::integer[], %(name)s::integer[], %(any)s::integer[]) AS u (e, m, k, a)
WHERE n.entity_id = u.e
"""
STATUS = """
WITH due AS (
    SELECT entity_id,
           CASE WHEN mention_degree < 2 THEN 'singleton' WHEN mention_degree <= %(max_degree)s THEN 'bridging'
                ELSE 'hub' END AS anchor,
           CASE WHEN name_degree < 2 THEN 'singleton' WHEN name_degree <= %(bridge_degree)s THEN 'bridging'
                ELSE 'hub' END AS name
    FROM graph.entity_nodes WHERE corpus_id = %(corpus)s AND (%(every)s OR entity_id = ANY(%(entities)s))
)
UPDATE graph.entity_nodes n SET anchor_status = due.anchor, name_status = due.name
FROM due WHERE n.entity_id = due.entity_id AND (n.anchor_status, n.name_status) IS DISTINCT FROM (due.anchor, due.name)
RETURNING n.entity_id
"""  # the entities whose status changed
PENDING = """
INSERT INTO graph.pending_changes (corpus_id, batch_seq, node_ref, change)
SELECT %(corpus)s, coalesce(%(seq)s, %(applied_batch)s), 'entity:' || e, c
FROM unnest(%(refs)s::bigint[], %(changes)s::text[]) AS u (e, c)
WHERE EXISTS (SELECT FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %(corpus)s AND kind = 'growth')
"""  # an epoch files them; a corpus without a growth profile has none (PL-33); a sweep's, a reresolve's: at the marker
UNLINK = """
DELETE FROM graph.entity_comention
WHERE corpus_id = %(corpus)s AND (%(every)s OR entity_lo = ANY(%(entities)s) OR entity_hi = ANY(%(entities)s))
"""
LINK = """
INSERT INTO graph.entity_comention (corpus_id, entity_lo, entity_hi)
SELECT DISTINCT %(corpus)s, least(a.entity_id, b.entity_id), greatest(a.entity_id, b.entity_id)
FROM graph.chunk_entities a
JOIN graph.chunk_entities b ON (b.corpus_id, b.chunk_id, b.link_type) = (a.corpus_id, a.chunk_id, 'mention')
JOIN graph.entity_nodes na ON na.entity_id = a.entity_id
JOIN graph.entity_nodes nb ON nb.entity_id = b.entity_id
WHERE a.corpus_id = %(corpus)s AND a.link_type = 'mention' AND (%(every)s OR a.entity_id = ANY(%(entities)s))
  AND b.entity_id <> a.entity_id
  AND na.anchor_status = 'bridging' AND na.mention_degree <= %(link_degree)s
  AND nb.anchor_status = 'bridging' AND nb.mention_degree <= %(link_degree)s
ON CONFLICT DO NOTHING
"""
CHUNKS = """
SELECT count(*) FILTER (WHERE op = 'add') - count(*) FILTER (WHERE op = 'retire') FROM ingestion_api.batch_chunks_v1
WHERE corpus_id = %(corpus)s AND batch_seq = %(seq)s
"""
ADVANCE = """
UPDATE graph.structural_state
SET applied_change_seq = %(through)s, applied_batch_seq = coalesce(%(seq)s, applied_batch_seq),
    current_chunks = current_chunks + %(chunks)s, structural_profile = %(profile)s, max_degree = %(max_degree)s,
    link_degree = %(link_degree)s, bridge_degree = %(bridge_degree)s
WHERE corpus_id = %(corpus)s
"""
# ponytail: the counters are counted over the corpus's entity nodes in each job, linear in its entities; they are kept
# incrementally when Stage 5's scale gate asks (04 §5)
COUNTS = """
SELECT jsonb_build_object(
    'anchors', count(*) FILTER (WHERE mention_degree > 0),
    'singleton_anchors', count(*) FILTER (WHERE mention_degree > 0 AND anchor_status = 'singleton'),
    'hub_anchors', count(*) FILTER (WHERE anchor_status = 'hub'),
    'bridging_anchors', count(*) FILTER (WHERE anchor_status = 'bridging'),
    'attachments', coalesce(sum(mention_degree) FILTER (WHERE anchor_status = 'bridging'), 0),
    'comention_edges', (SELECT count(*) FROM graph.entity_comention WHERE corpus_id = %(corpus)s),
    'names_bridging', count(*) FILTER (WHERE name_status = 'bridging'))
FROM graph.entity_nodes WHERE corpus_id = %(corpus)s
"""
LOG = """
INSERT INTO graph.structural_log (idempotency_key, corpus_id, cause, batch_seq, through_change_seq, counts)
VALUES (%(key)s, %(corpus)s, %(cause)s, %(seq)s, %(through)s, %(counts)s)
"""


def build(task: Task) -> None:
    """Apply the job's link changes to its corpus's structural and name layers, once."""
    job, conn = task.job, task.conn
    params = {"corpus": job["corpus_id"], "profile": job["profile_id"], "key": job["idempotency_key"]}
    params |= {"cause": job["input"]["cause"], "seq": job["input"].get("batch_seq")}
    params |= {"through": job["input"]["through_change_seq"], "every": params["cause"] == "threshold_sweep"}
    if params["cause"] not in ("batch", "threshold_sweep", "reresolve"):  # a consolidation's: Stage 5 (PL-27)
        raise JobFailed("invalid_request", f"a build of cause {params['cause']} arrives with Stage 5", False)
    [(config,)] = conn.execute(CONFIG, params).fetchall()
    if config.get("mode") != "absolute":
        raise JobFailed("profile_mismatch", "this release builds under the `absolute` caps only (04 §3.2)", False)
    params |= {cap: config[cap] for cap in CAPS}
    with conn.transaction():
        conn.execute(START, params)
        [(profile, applied, applied_batch)] = conn.execute(STATE, params).fetchall()
        if logged := conn.execute(LOGGED, params).fetchone():
            return _finish(task, params, logged[0])
        # ponytail: a sweep evaluates every entity and derives every edge again, not only those between an old and a
        # new cap (04 §7.3 step 4); the same result, linear in the corpus; a degree range scan if a sweep is too slow
        if not params["every"]:  # a sweep takes its own profile: it is the campaign's new one (09 §8)
            if profile != params["profile"]:
                raise JobFailed("profile_mismatch", "the corpus's layers were built under another profile", False)
            if params["cause"] == "batch" and applied_batch != params["seq"] - 1:
                raise JobFailed("conflict", f"batch {params['seq'] - 1} of the corpus is not built yet", True)
        params["applied_batch"] = applied_batch
        mentioned = _apply(conn, params, conn.execute(FEED, params | {"applied": applied}).fetchall())
        conn.execute(UNLINK, params | {"entities": mentioned})
        conn.execute(LINK, params | {"entities": mentioned})
        [(chunks,)] = conn.execute(CHUNKS, params).fetchall()
        conn.execute(ADVANCE, params | {"chunks": chunks})
        [(counts,)] = conn.execute(COUNTS, params).fetchall()
        conn.execute(LOG, params | {"counts": Jsonb(counts)})
        return _finish(task, params, counts)


def _apply(conn: psycopg.Connection[Any], params: dict[str, Any], changes: list[tuple[Any, ...]]) -> list[int]:
    """Steps 2 and 4, and the pending changes of step 6: the changes applied, each entity's degrees moved by its
    changes, the statuses evaluated again; a new entity node is `created`, one whose status changed `status_changed`;
    the entities whose `mention` links changed."""
    net: dict[int, dict[str, int]] = {}
    for op, _, entity, link_type, _, _ in changes:
        if op == "merge":
            raise JobFailed("invalid_request", "a `merge` change arrives with Stage 5 (PL-27)", False)
        net.setdefault(entity, {"mention": 0, "name": 0})[link_type] += 1 if op == "add" else -1
    pairs = params | _columns(changes)
    before = dict(conn.execute(HELD, pairs).fetchall())
    conn.execute(INSERT, params | _columns([change for change in changes if change[0] == "add"]))
    conn.execute(DELETE, params | _columns([change for change in changes if change[0] == "remove"]))
    after = dict(conn.execute(HELD, pairs).fetchall())
    entities = list(net)
    degrees = {kind: [net[entity][kind] for entity in entities] for kind in ("mention", "name")}
    degrees["any"] = [after.get(entity, 0) - before.get(entity, 0) for entity in entities]
    created = [entity for (entity,) in conn.execute(NODES, params | {"entities": entities})]
    conn.execute(DEGREES, params | degrees | {"entities": entities})
    filed = {entity: "status_changed" for (entity,) in conn.execute(STATUS, params | {"entities": entities})}
    filed |= dict.fromkeys(created, "created")
    conn.execute(PENDING, params | {"refs": list(filed), "changes": list(filed.values())})
    return sorted({entity for _, _, entity, link_type, _, _ in changes if link_type == "mention"})


def _columns(changes: list[tuple[Any, ...]]) -> dict[str, list[Any]]:
    return {name: [change[n + 1] for change in changes] for n, name in enumerate(COLUMNS)}


def _finish(task: Task, params: dict[str, Any], counts: dict[str, int]) -> None:
    """The job completes with `graph.structural.built.v1`, its payload made of the job's input and its counters."""
    result = {"batch_seq": params["seq"], "cause": params["cause"], "through_change_seq": params["through"]}
    result |= {"anchors_bridging": counts["bridging_anchors"], "names_bridging": counts["names_bridging"]}
    result |= {"comention_edges": counts["comention_edges"], "structural_profile": params["profile"]}
    subject = f"batch:{params['seq']}" if params["seq"] else f"corpus:{params['corpus']}"
    with task.finish([(BUILT, subject, result)]):
        pass
