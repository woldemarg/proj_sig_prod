"""`graph.grow_latent` (04 §7.2, §7.4, §7.8): a sealed batch grows its corpus's active growth run.

Steps 1 to 9 are computed from a read of the run and the batch, outside any write transaction, while the worker's
heartbeat keeps the lease. Step 10 is one transaction: it advances the run's applied marker and `state_version` only
if neither changed since the read (a change discards the result, which is computed again), writes what the batch
changed and completes the job with `graph.latent.grown.v1`. A batch already applied completes with its logged result.
A concept is addressed by (`growth_run`, `run_ordinal`), the engine's row; its id is resolved in SQL.

A `regrow` campaign's jobs (04 §7.7) replay the batches into the campaign's own run, which the first creates, state
`building`, after removing a run that a cancelled regrow left. A replay adds only the chunks that no batch up to the
active run's marker retires, so the run grows as if they had never been, and emits no event and no pending change.
The last job switches the runs, files `created` for every concept of the new one and emits the `rebuild` event.

A growth profile with `script_means` (04 §3.3, step 3c) grows each stored vector less the mean of its chunk's script
(`ig_common.centring`), at unit length: the batch's rows and the members' rows of step 9 alike. The stored vectors stay
as they were embedded. With `prior_strength_rows` and `centring_shift_threshold` too (adaptive centring,
`ig_graph.adaptive`), the means are the run's own: step 1 counts the batch's added rows, then subtracts its retired
ones in the order they were added; where the target drifts `eps` from the means, every concept moves before the engine
(never in a regrow's replay); step 5 updates the touched concepts' shares and scales; step 10 writes the run's frame
behind its check and, after a move, every concept the batch did not stamp. A regrow's first job reads the target over
the current chunks, in pages outside any transaction, and creates its run on it.
"""

import dataclasses
import logging
import os
import time
from collections import Counter
from collections.abc import Sequence
from typing import Any

import numpy as np
import psycopg
from ig_common import centring as rule
from ig_common.centring import ScriptMeans, centred, keys
from ig_common.worker import JobFailed, LeaseLost, Task
from psycopg.types.json import Jsonb

from ig_graph import adaptive, engine, store
from ig_graph.snapshot import GraphSnapshot, concept_weights

JOB, GROWN = "graph.grow_latent", "graph.latent.grown.v1"
EXACT = {"neighbor_search": "exact", "threshold_estimate": "exact", "weight_refresh_epsilon": 0}  # 04 §3.1
NUMERIC = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_CORETYPE")  # pinned in the image (04 §4, Determinism)
log = logging.getLogger("ig_graph.latent")

CONFIG = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %s"
# The corpus's first run, under its embedding profile; a regrow's run is its campaign's. An insert that finds the run
# spends an identity value.
FIRST_RUN = """
INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)
SELECT corpus_id, %(profile)s, profile_id, 'active' FROM pipeline_api.corpus_profiles_v1
WHERE corpus_id = %(corpus)s AND kind = 'embedding'
ON CONFLICT (corpus_id) WHERE state = 'active' DO NOTHING
"""
RUN = """
SELECT growth_run, growth_profile, embedding_profile, applied_batch_seq, state_version, script_stats, script_means,
       shifts
FROM graph.growth_runs
WHERE corpus_id = %(corpus)s AND (campaign_id = %(campaign)s::uuid OR %(campaign)s::uuid IS NULL AND state = 'active')
"""  # a campaign's job grows its campaign's run, any other job the active one
BUILDING = "SELECT growth_run FROM graph.growth_runs WHERE corpus_id = %(corpus)s AND state = 'building'"
# a run that a cancelled regrow left, removed with its rows, then the campaign's run beside the active one
REPLACE = (
    "DELETE FROM graph.chunk_concepts m USING graph.concepts c WHERE m.corpus_id = %(corpus)s"
    f" AND c.concept_id = m.concept_id AND c.growth_run IN ({BUILDING})",
    "DELETE FROM graph.concept_related r USING graph.concepts c WHERE c.concept_id = r.concept_lo"
    f" AND c.growth_run IN ({BUILDING})",
    f"DELETE FROM graph.growth_log WHERE growth_run IN ({BUILDING})",
    f"DELETE FROM graph.concepts WHERE growth_run IN ({BUILDING})",
    "DELETE FROM graph.growth_runs WHERE corpus_id = %(corpus)s AND state = 'building'",
    """
INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state, campaign_id, script_means)
SELECT corpus_id, %(profile)s, embedding_profile, 'building', %(campaign)s, %(means)s FROM graph.growth_runs
WHERE corpus_id = %(corpus)s AND state = 'active'
""",
)
ACTIVE = "SELECT applied_batch_seq FROM graph.growth_runs WHERE corpus_id = %(corpus)s AND state = 'active'"
# A regrow's target (04 §7.7): the chunks a replay grows, every batch up to the active run's marker, a page by the
# chunks' key, so a page reads its own rows only. A chunk's `batch_seq` is the batch that added it (`sealing`).
CURRENT = """
SELECT ch.chunk_id, v.vector::real[], ch.text
FROM (SELECT embedding_profile, applied_batch_seq FROM graph.growth_runs
      WHERE corpus_id = %(corpus)s AND state = 'active') AS r (embedding, marker)
JOIN ingestion_api.chunks_v1 ch ON ch.corpus_id = %(corpus)s AND ch.batch_seq <= r.marker
JOIN ingestion_api.chunk_vectors_v1 v
  ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (ch.corpus_id, ch.chunk_id, r.embedding)
WHERE ch.chunk_id > %(after)s AND (ch.retired_batch_seq IS NULL OR ch.retired_batch_seq > r.marker)
ORDER BY ch.chunk_id LIMIT %(page)s
"""
PAGE = 10_000  # chunks a page of a regrow's target
MISFIT = "the growth profile's script means do not fit the vectors"
LOGGED = "SELECT result FROM graph.growth_log WHERE growth_run = %(run)s AND batch_seq = %(seq)s"
BATCH = """
SELECT b.op, b.chunk_id, v.vector::real[], ch.text
FROM ingestion_api.batch_chunks_v1 b
LEFT JOIN ingestion_api.chunk_vectors_v1 v
       ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (b.corpus_id, b.chunk_id, %(embedding)s)
LEFT JOIN ingestion_api.chunks_v1 ch ON (ch.corpus_id, ch.chunk_id) = (b.corpus_id, b.chunk_id)
LEFT JOIN ingestion_api.batch_chunks_v1 a
       ON b.op = 'retire' AND (a.corpus_id, a.batch_seq, a.chunk_id) = (ch.corpus_id, ch.batch_seq, ch.chunk_id)
WHERE b.corpus_id = %(corpus)s AND b.batch_seq = %(seq)s
  AND (%(current)s::bigint IS NULL OR b.op = 'add' AND NOT EXISTS (
      SELECT FROM ingestion_api.chunks_v1 c WHERE c.chunk_id = b.chunk_id AND c.retired_batch_seq <= %(current)s))
ORDER BY b.position, ch.batch_seq, a.position
"""  # a replay (`current` set): the adds of the chunks still current at the active run's marker; texts for a centring;
# the retired chunks last, in the order they were added (their batch, their position), as a frame subtracts them
ELSEWHERE = """
SELECT EXISTS (SELECT FROM ingestion_api.chunk_vectors_v1 WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(missing)s))
"""
RETIRED = """
SELECT c.run_ordinal, m.multiplicity FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)
WHERE m.corpus_id = %(corpus)s AND c.growth_run = %(run)s AND m.chunk_id = ANY(%(retired)s::bigint[])
"""
# Every membership of each chunk that has one in a touched concept: a weight's denominator is its chunk's activations.
# ponytail: each member's text is read again for its script, which only a centred profile uses; a script stored with
# the chunk if this read grows heavy at Stage 5's scale.
TOUCHED = """
SELECT m.chunk_id, c.run_ordinal, m.activation, m.multiplicity, v.vector::real[], ch.text
FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)
JOIN ingestion_api.chunk_vectors_v1 v
  ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (m.corpus_id, m.chunk_id, %(embedding)s)
LEFT JOIN ingestion_api.chunks_v1 ch ON (ch.corpus_id, ch.chunk_id) = (m.corpus_id, m.chunk_id)
WHERE m.corpus_id = %(corpus)s AND c.growth_run = %(run)s AND m.chunk_id <> ALL(%(retired)s::bigint[])
  AND m.chunk_id IN (SELECT t.chunk_id FROM graph.chunk_concepts t JOIN graph.concepts k USING (concept_id)
                     WHERE t.corpus_id = %(corpus)s AND k.growth_run = %(run)s
                       AND k.run_ordinal = ANY(%(touched)s::integer[]))
ORDER BY m.chunk_id, c.run_ordinal
"""
# Step 10 opens with it: the row lock, and the re-check of the run as `RUN` read it.
ADVANCE = """
UPDATE graph.growth_runs SET applied_batch_seq = %(seq)s, state_version = state_version + 1,
    script_stats = %(stats)s, script_means = %(means)s, shifts = %(shifts)s
WHERE growth_run = %(run)s AND (applied_batch_seq, state_version) = (%(applied)s, %(version)s)
"""
# Step 10 after the touched concepts are saved, in this order, with the job's parameters and `_Grown.writes()`; then
# a batch's pending changes, or a switch's.
WRITES = (
    """
DELETE FROM graph.chunk_concepts m USING graph.concepts c
WHERE m.corpus_id = %(corpus)s AND m.chunk_id = ANY(%(retired)s::bigint[]) AND c.concept_id = m.concept_id
  AND c.growth_run = %(run)s
""",
    """
INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, multiplicity, assigned_batch_seq)
SELECT %(corpus)s, m.chunk_id, c.concept_id, m.activation, m.weight, m.multiplicity, %(seq)s
FROM unnest(%(chunks)s::bigint[], %(ordinals)s::integer[], %(activations)s::float8[], %(weights)s::float8[],
            %(multiplicities)s::integer[]) AS m (chunk_id, ordinal, activation, weight, multiplicity)
JOIN graph.concepts c ON (c.growth_run, c.run_ordinal) = (%(run)s, m.ordinal)
ON CONFLICT (corpus_id, chunk_id, concept_id) DO UPDATE SET weight = excluded.weight
WHERE chunk_concepts.weight <> excluded.weight
""",
    # ponytail: every relation of the run is rewritten (step 8 recomputes all pairs); `ann` mode bounds both (Stage 5)
    """
DELETE FROM graph.concept_related r USING graph.concepts c WHERE c.concept_id = r.concept_lo AND c.growth_run = %(run)s
""",
    """
INSERT INTO graph.concept_related (concept_lo, concept_hi, weight)
SELECT lo.concept_id, hi.concept_id, e.weight
FROM unnest(%(sources)s::integer[], %(targets)s::integer[], %(related)s::float8[]) AS e (source, target, weight)
JOIN graph.concepts lo ON (lo.growth_run, lo.run_ordinal) = (%(run)s, e.source)
JOIN graph.concepts hi ON (hi.growth_run, hi.run_ordinal) = (%(run)s, e.target)
""",
    # ponytail: the run's memberships counted per batch, for the epoch's counters; kept incrementally if it costs
    """
INSERT INTO graph.growth_log (idempotency_key, growth_run, batch_seq, threshold, statistics, result)
VALUES (%(key)s, %(run)s, %(seq)s, %(threshold)s, jsonb_set(%(statistics)s, '{counts,memberships}', (
    SELECT to_jsonb(count(*)) FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)
    WHERE m.corpus_id = %(corpus)s AND c.growth_run = %(run)s)), %(result)s)
""",
)
PENDING = """
INSERT INTO graph.pending_changes (corpus_id, batch_seq, node_ref, change)
SELECT %(corpus)s, %(seq)s, 'concept:' || c.concept_id, x.change
FROM unnest(%(changed)s::integer[], %(changes)s::text[]) AS x (ordinal, change)
JOIN graph.concepts c ON (c.growth_run, c.run_ordinal) = (%(run)s, x.ordinal)
"""
SWITCH = (  # one active run a corpus: the old one retires first; `ADVANCE` moved the new one's `state_version`
    "UPDATE graph.growth_runs SET state = 'retired' WHERE corpus_id = %(corpus)s AND state = 'active'",
    "UPDATE graph.growth_runs SET state = 'active' WHERE growth_run = %(run)s",
    """
INSERT INTO graph.pending_changes (corpus_id, batch_seq, node_ref, change)
SELECT %(corpus)s, %(seq)s, 'concept:' || concept_id, 'created' FROM graph.concepts WHERE growth_run = %(run)s
""",
)


@dataclasses.dataclass(frozen=True)
class _Grown:
    """What steps 2 to 9 leave for step 10: the run's concepts as the batch leaves them, the job's result, and the
    columns of the rows step 10 writes."""

    concepts: engine.ConceptStore
    anchored: adaptive.Anchored | None  # under adaptive centring: the frame, the shares and scales, the move
    result: dict[str, Any]
    retired: list[int]  # the batch's retired chunks
    chunks: list[int]  # a membership a position, old and new: its chunk, concept, activation, multiplicity, weight
    ordinals: list[int]
    activations: list[float]
    multiplicities: list[int]
    weights: list[float]
    sources: list[int]  # a relation a position: its two concepts and its weight
    targets: list[int]
    related: list[float]
    changed: list[int]  # a touched concept a position, and its pending change
    changes: list[str]
    threshold: float | None
    statistics: dict[str, Any]

    def writes(self) -> dict[str, Any]:
        """The parameters of `WRITES` beside the job's."""
        columns = {
            f.name: getattr(self, f.name) for f in dataclasses.fields(self) if f.name not in ("concepts", "anchored")
        }
        return columns | {"statistics": Jsonb(self.statistics), "result": Jsonb(self.result)}


class _Stale(Exception):
    """The run changed between the read and the write (04 §7.2): the result is discarded and computed again."""


def grow(task: Task) -> None:
    """Apply the job's batch to its corpus's active growth run, or a regrow's replay to its campaign's run, once."""
    while True:
        try:
            return _grow(task)
        except _Stale:
            log.info("the growth run changed while the batch was computed", extra={"job_id": task.job["job_id"]})


def _grow(task: Task) -> None:
    job, conn = task.job, task.conn
    params = {"corpus": job["corpus_id"], "seq": job["input"]["batch_seq"], "profile": job["profile_id"]}
    params |= {"campaign": job.get("campaign_id"), "current": None}
    switch = job["input"].get("switch", False)
    config, script_means, centring = _config(conn, job["profile_id"])
    if params["campaign"] is None:
        conn.execute(FIRST_RUN, params)
    else:  # a replay grows the chunks still current at the active run's marker, which stays until the switch
        params["means"] = None
        if centring is not None and conn.execute(RUN, params).fetchone() is None:  # the run's frame, its target
            params["means"] = centring.columns(_target(task, centring, params))["means"]
        with conn.transaction():
            if conn.execute(RUN, params).fetchone() is None:
                # still the job's owner, its row locked: a job of a cancelled campaign removes and makes no run
                beat = conn.execute("SELECT pipeline.heartbeat(%s, %s, NULL)", (job["job_id"], task.worker_id))
                if not beat.fetchone()[0]:  # type: ignore[index]
                    raise LeaseLost(job["job_id"])
                for query in REPLACE:
                    conn.execute(query, params)
        [(params["current"],)] = conn.execute(ACTIVE, params).fetchall()
    [(run, growth, embedding, applied, version, *frame)] = conn.execute(RUN, params).fetchall()
    if growth != job["profile_id"]:  # another growth profile grows a new run: a regrow (04 §7.7)
        raise JobFailed("profile_mismatch", "the corpus's run was grown under another growth profile", False)
    params |= {"run": run, "embedding": embedding, "applied": applied, "version": version, "frame": frame}
    subject = f"batch:{params['seq']}"
    if params["seq"] <= applied:  # applied already (04 §7.8): the same completion again, a replay's without an event
        [(result,)] = conn.execute(LOGGED, params).fetchall()
        with task.finish([(GROWN, subject, result)] if switch or not params["campaign"] else []):
            return
    if params["seq"] > applied + 1:
        raise JobFailed("conflict", f"batch {params['seq']} does not follow the applied batch {applied}", False)
    grown = _compute(conn, config, script_means, centring, params)
    events = [(GROWN, subject, grown.result)] if switch or not params["campaign"] else []  # a replay: none
    then = SWITCH if switch else () if params["campaign"] else (PENDING,)  # a replay files no change
    anchored, columns = grown.anchored, {"stats": None, "means": None, "shifts": 0}
    if anchored is not None and centring is not None:
        columns = centring.columns(anchored.frame)
    with task.finish(events):
        if conn.execute(ADVANCE, params | columns).rowcount != 1:
            raise _Stale
        if anchored is None:
            store.save(conn, run, grown.concepts, params["seq"])
        else:
            if anchored.moved:
                store.moved(conn, run, grown.concepts, anchored.scales, params["seq"])
            store.save(conn, run, grown.concepts, params["seq"], anchored.shares, anchored.scales)
        writes = params | {"key": job["idempotency_key"]} | grown.writes()
        for query in WRITES + then:
            conn.execute(query, writes)


def _config(
    conn: psycopg.Connection[Any], profile: str
) -> tuple[engine.EngineConfig, ScriptMeans | None, adaptive.Centring | None]:
    """The growth profile's engine settings, its script means and its adaptive centring; this worker applies the exact
    modes only (04 §3.1)."""
    [(config,)] = conn.execute(CONFIG, (profile,)).fetchall()
    if {mode: config.get(mode) for mode in EXACT} != EXACT:
        raise JobFailed("profile_mismatch", "the growth profile asks for a scale mode this worker lacks", False)
    fields = {f.name: config[f.name] for f in dataclasses.fields(engine.EngineConfig)}
    return engine.EngineConfig(**fields), config.get("script_means"), adaptive.centring_of(config)


def _target(task: Task, centring: adaptive.Centring, params: dict[str, Any]) -> rule.Frame:
    """A regrow's frame (04 §7.7): the current chunks of every batch up to the active run's marker, counted in pages by
    key outside any transaction, the lease checked between pages; its means moved onto their target."""
    frame, after = rule.Frame.start(centring.prior), 0
    while rows := task.conn.execute(CURRENT, params | {"after": after, "page": PAGE}, binary=True).fetchall():
        task.check()
        x = np.array([vector for _, vector, _ in rows], dtype=np.float32)
        if x.shape[1] != centring.prior.shape[1]:
            raise JobFailed("profile_mismatch", MISFIT, False)
        frame, after = frame.counted(x, keys([text for *_, text in rows], centring.names)), rows[-1][0]
    return rule.Frame(frame.prior, frame.count, frame.total, frame.target(centring.n0))


def _rows(vectors: Sequence[Any], texts: Sequence[str], script_means: ScriptMeans | None) -> np.ndarray:
    """The engine's rows of stored `vectors`: as stored, or each less the mean of its text's script, at unit length
    (04 §3.3, step 3c)."""
    x = np.array(vectors, dtype=np.float32)
    if script_means is not None and len(x) and {len(mean) for mean in script_means.values()} != {x.shape[1]}:
        raise JobFailed("profile_mismatch", MISFIT, False)
    return centred(x, texts, script_means).astype(np.float32, copy=False)


def _compute(
    conn: psycopg.Connection[Any],
    config: engine.EngineConfig,
    script_means: ScriptMeans | None,
    centring: adaptive.Centring | None,
    params: dict[str, Any],
) -> _Grown:
    """Steps 1 to 9 on a read of the batch and the run."""
    started, seq = time.perf_counter(), params["seq"]
    batch = conn.execute(BATCH, params, binary=True).fetchall()
    added = [(chunk, vector, text) for op, chunk, vector, text in batch if op == "add"]
    if missing := [chunk for chunk, vector, _ in added if vector is None]:  # 04 §8: the sealing contract is broken
        [(elsewhere,)] = conn.execute(ELSEWHERE, params | {"missing": missing}).fetchall()
        message = f"{len(missing)} chunks of the batch have no vector under the run's embedding profile"
        raise JobFailed("profile_mismatch" if elsewhere else "not_found", message, False)
    retiring = [(chunk, vector, text) for op, chunk, vector, text in batch if op == "retire"]
    params = params | {"retired": [chunk for chunk, *_ in retiring]}
    concepts = store.load(conn, params["run"])
    anchored = None if centring is None else _moved(conn, centring, params, concepts, added, retiring)
    before = concepts.chunk_counts.copy()
    for ordinal, multiplicity in conn.execute(RETIRED, params).fetchall():  # 04 §7.4: centroids are not moved back
        concepts.chunk_counts[ordinal] -= multiplicity
        concepts.last_updated_batch[ordinal] = seq

    def read(vectors: Sequence[Any], texts: Sequence[str]) -> np.ndarray:
        """Rows as the growth reads them: on the run's own means under adaptive centring, else on the profile's."""
        if anchored is None or centring is None:
            return _rows(vectors, texts, script_means)
        x = np.array(vectors, dtype=np.float32).reshape(len(vectors), centring.prior.shape[1])
        return rule.centre(x, keys(texts, centring.names), anchored.frame.active)

    ids = [chunk for chunk, *_ in added]
    x = read([vector for _, vector, _ in added], [text for *_, text in added])
    # under adaptive centring, the store as the engine finds it, for step 5's replay
    found = None if anchored is None else (concepts.embeddings.copy(), concepts.chunk_counts.copy())
    # a document emptied by its new version or deleted makes a batch of retirements only; the engine takes no rows
    acts, stats = engine.run_batch(concepts, x, ids, config, seq) if ids else ([], {"rows": 0, "threshold": None})
    if anchored is not None and centring is not None and found is not None and ids:
        a, k = anchored, keys([text for *_, text in added], centring.names)
        step5 = (a.frame, centring.n0, a.shares, a.scales, config, *found, concepts, acts, x, k, ids, seq)
        shares, scales = adaptive.touch(*step5)
        anchored = dataclasses.replace(a, shares=shares, scales=scales)
    edges = engine.calculate_knn_topology(concepts.embeddings, config)
    grown = GraphSnapshot.from_state(concepts.embeddings, acts, edges)  # the batch's memberships, one row a pair
    touched = np.flatnonzero(concepts.last_updated_batch == seq)
    pulls, rows = Counter((a["chunk_id"], a["concept_id"]) for a in acts), dict(zip(ids, x, strict=True))
    new = [
        (chunk, ordinal, activation, pulls[chunk, ordinal], rows[chunk])
        for chunk, ordinal, activation in zip(
            grown.act_chunk.tolist(), grown.act_concept.tolist(), grown.act_weight.tolist(), strict=True
        )
    ]
    old = conn.execute(TOUCHED, params | {"touched": touched.tolist()}, binary=True).fetchall()
    held = read([row[4] for row in old], [row[5] for row in old])
    members = [(*row[:4], vector) for row, vector in zip(old, held, strict=True)] + new
    result = {
        "batch_seq": seq,
        "cause": "rebuild" if params["campaign"] else "batch",
        "growth_run": params["run"],
        "concepts_total": len(concepts.chunk_counts),
        "concepts_minted": len(concepts.chunk_counts) - len(before),
        "concepts_merged": 0,
        "related_edges": len(edges),
        "growth_profile": params["profile"],
    }
    numeric = {name: os.environ.get(name) for name in NUMERIC}
    counts = {"concepts": len(concepts.chunk_counts), "related_to_edges": len(edges)}  # and the memberships, in SQL
    statistics = stats | {"seconds": round(time.perf_counter() - started, 3), "numeric": numeric, "counts": counts}
    if anchored is not None:  # the drift the batch found and whether the means moved (04 §3.3, step 3c)
        statistics["centring"] = {"drift": anchored.drift, "moved": anchored.moved}
    return _Grown(
        concepts=concepts,
        anchored=anchored,
        result=result,
        retired=params["retired"],
        chunks=[member[0] for member in members],
        ordinals=[member[1] for member in members],
        activations=[member[2] for member in members],
        multiplicities=[member[3] for member in members],
        weights=_weights(members, concepts.embeddings),
        sources=grown.edge_src.tolist(),
        targets=grown.edge_tgt.tolist(),
        related=grown.edge_weight.tolist(),
        changed=touched.tolist(),
        changes=[_change(ordinal, before, concepts.chunk_counts) for ordinal in touched.tolist()],
        threshold=stats["threshold"],
        statistics=statistics,
    )


def _moved(
    conn: psycopg.Connection[Any],
    centring: adaptive.Centring,
    params: dict[str, Any],
    concepts: engine.ConceptStore,
    added: list[tuple[Any, ...]],
    retiring: list[tuple[Any, ...]],
) -> adaptive.Anchored:
    """Steps 1 to 3 of adaptive centring on the run's frame and its concepts' shares and scales: the batch's added rows
    counted, its retired ones subtracted, then, where the target drifts `eps` or more from the means and the job is no
    regrow's replay, every concept moved onto the target in `concepts`."""
    shares, scales = store.anchors(conn, params["run"], len(centring.names))
    frame, width = centring.frame(*params["frame"]), centring.prior.shape[1]
    if any(len(vector) != width for rows in (added, retiring) for _, vector, _ in rows):
        raise JobFailed("profile_mismatch", MISFIT, False)
    for rows, sign in ((added, 1), (retiring, -1)):
        x = np.array([vector for _, vector, _ in rows], dtype=np.float32).reshape(len(rows), width)
        frame = frame.counted(x, keys([text for *_, text in rows], centring.names), sign)
    drift, size = frame.drift(centring.n0), len(concepts.chunk_counts)
    centroids = concepts.embeddings if size else np.empty((0, width), dtype=np.float32)
    replay = params["campaign"] is not None
    frame, centroids, scales, moved = rule.before(frame, centroids, shares, scales, centring.n0, centring.eps, replay)
    if moved and size:
        concepts.embeddings = centroids
    return adaptive.Anchored(frame, shares, scales, drift, moved)


def _weights(members: list[tuple[Any, ...]], centroids: np.ndarray) -> list[float]:
    """Step 9, `concept_weights`, on (chunk, ordinal, activation, multiplicity, vector) rows: whole chunks' memberships,
    each chunk a row of the passages. ponytail: dense passages x concepts, as the prototype's; Stage 5's scale reads
    the memberships' cells only."""
    if not members:  # a batch of retirements only can touch concepts that kept no member
        return []
    chunks, ordinals, activations, _, vectors = zip(*members, strict=True)
    _, row = np.unique(chunks, return_inverse=True)
    passages = np.zeros((row.max() + 1, centroids.shape[1]), dtype=np.float32)
    passages[row] = np.array(vectors, dtype=np.float32)
    none = np.array([], dtype=np.int64)
    alpha = np.array(activations, dtype=np.float32)
    matrix, _ = concept_weights(GraphSnapshot(centroids, row, np.array(ordinals), alpha, none, none, none), passages)
    weights: list[float] = matrix[row, list(ordinals)].tolist()
    return weights


def _change(ordinal: int, before: np.ndarray, after: np.ndarray) -> str:
    """A touched concept's pending change (10 §8): minted, left without members or given some again, or its members."""
    if ordinal >= len(before):
        return "created"
    return "status_changed" if (before[ordinal] == 0) != (after[ordinal] == 0) else "members_changed"
