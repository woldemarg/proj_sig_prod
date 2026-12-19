"""`graph.grow_latent` on a migrated database (04 §7.2, §7.4, §7.8). Sealed batches of synthetic vectors grow the
latent layer through the tables as the engine grows it in memory, under a centred profile from the vectors less their
texts' means (04 §3.3, step 3c); a batch is applied once and atomically, by the worker
that holds its lease; a retired chunk leaves its concepts. The scheduler queues the jobs, and a graph worker that
validates its jobs and events runs them."""

import math
import os
from typing import Any

import numpy as np
import pytest
from graphtest import (
    ADAPTIVE,
    CENTRES,
    CONFIG,
    MEAN,
    REQUEUE,
    ROWS,
    SCRIPT_MEANS,
    around,
    arrays,
    jobs,
    loaded,
    rebind,
    run,
    sealed,
    tables,
    write,
)
from ig_coordinator.rules import GROWN
from ig_graph import engine, latent, store
from ig_graph.snapshot import GraphSnapshot, concept_weights
from ingestiontest import OTHER
from pgtest import connect, needs_database, rows
from pipelinetest import Crash, cancel, enqueue, job, logged_events, once, reclaim
from psycopg import pq

pytestmark = needs_database
ACTIVE = "JOIN graph.growth_runs r ON r.growth_run = c.growth_run AND r.state = 'active'"
MEMBERS = f"""
SELECT m.chunk_id, c.run_ordinal, m.activation, m.weight, m.assigned_batch_seq
FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id) {ACTIVE} ORDER BY 1, 2
"""
RELATED = f"""
SELECT c.run_ordinal, h.run_ordinal, e.weight FROM graph.concept_related e
JOIN graph.concepts c ON c.concept_id = e.concept_lo JOIN graph.concepts h ON h.concept_id = e.concept_hi {ACTIVE}
ORDER BY 1, 2
"""
UNCOUNTED = """
SELECT c.run_ordinal FROM graph.concepts c
WHERE c.member_count <> (SELECT coalesce(sum(m.multiplicity), 0) FROM graph.chunk_concepts m
                         WHERE m.concept_id = c.concept_id)
"""
CHANGES = """
SELECT p.batch_seq, c.run_ordinal, p.change
FROM graph.pending_changes p JOIN graph.concepts c ON p.node_ref = 'concept:' || c.concept_id ORDER BY 1, 2
"""


def grown(url: str) -> list[dict[str, Any]]:
    return [event["payload"] for event in logged_events(url) if event["event_type"] == GROWN]


def weights(snapshot: GraphSnapshot, vectors: dict[int, np.ndarray]) -> list[float]:
    """`concept_weights` on a whole snapshot, one weight per membership: a chunk is the passage row of its id."""
    passages = np.zeros((max(vectors) + 1, snapshot.centroids.shape[1]), dtype=np.float32)
    passages[list(vectors)] = list(vectors.values())
    matrix, _ = concept_weights(snapshot, passages)
    return matrix[snapshot.act_chunk, snapshot.act_concept].tolist()


@pytest.mark.parametrize("centred", [False, True])
def test_sealed_batches_grow_through_the_tables_as_the_engine_grows_them_in_memory(
    url: str, growth: str, centred: bool
) -> None:
    memory, activations, vectors, expected, logged, split = engine.ConceptStore(), [], {}, [], [], set()
    batch_of: dict[int, int] = {}
    if centred:  # the engine then reads each stored row less the mean of its text's script, at unit length
        growth = rebind(url, growth, "centred", script_means=SCRIPT_MEANS)
    for seq, stored in enumerate(ROWS, start=1):
        texts = [("abc def", "абв где")[i % 2] for i in range(len(stored))]
        chunks = write(url, (f"d{seq}", stored, texts))
        assert sealed(url) == seq
        assert run(url)
        x = stored
        if centred:  # the texts alternate Latin and Cyrillic, whose means are MEAN and -MEAN
            y = stored.astype(np.float64) - np.array([MEAN, -MEAN])[np.arange(len(stored)) % 2]
            x = (y / np.linalg.norm(y, axis=1, keepdims=True)).astype(np.float32)
        before = len(memory.chunk_counts)
        acts, stats = engine.run_batch(memory, x, chunks, CONFIG, seq)
        activations += acts
        vectors |= dict(zip(chunks, x, strict=True))
        batch_of |= dict.fromkeys(chunks, seq)
        edges = engine.calculate_knn_topology(memory.embeddings, CONFIG)
        snapshot = GraphSnapshot.from_state(memory.embeddings, activations, edges)
        assert arrays(loaded(url)) == arrays(memory)
        members = rows(url, MEMBERS)
        assert [m[:3] for m in members] == list(
            zip(snapshot.act_chunk.tolist(), snapshot.act_concept.tolist(), snapshot.act_weight.tolist(), strict=True)
        )
        assert [m[3] for m in members] == weights(snapshot, vectors)
        assert [m[4] for m in members] == [batch_of[chunk] for chunk in snapshot.act_chunk.tolist()]
        related = zip(
            snapshot.edge_src.tolist(), snapshot.edge_tgt.tolist(), snapshot.edge_weight.tolist(), strict=True
        )
        assert rows(url, RELATED) == sorted(related)
        assert rows(url, UNCOUNTED) == []
        changed = np.flatnonzero(memory.last_updated_batch == seq).tolist()
        split |= {m[0] for m in members if m[1] in changed} & {m[0] for m in members if m[1] not in changed}
        assert [c[1:] for c in rows(url, CHANGES) if c[0] == seq] == [
            (o, "created" if o >= before else "members_changed") for o in changed
        ]
        expected.append(
            {"batch_seq": seq, "cause": "batch", "growth_run": 1, "concepts_total": len(memory.chunk_counts)}
            | {"concepts_minted": stats["kept"], "concepts_merged": 0, "related_edges": len(edges)}
            | {"growth_profile": growth}
        )
        counts = {"concepts": len(memory.chunk_counts), "memberships": len(members), "related_to_edges": len(edges)}
        logged.append(stats | {"counts": counts})  # an epoch of this batch copies them (04 §7.5)
    later = {c[2] for c in rows(url, CHANGES) if c[0] > 1}
    assert later == {"created", "members_changed"}, "premise: later batches mint too"
    assert split, "premise: a chunk's weights refresh where one of its concepts is touched and another is not"
    assert grown(url) == expected
    numeric = {name: os.environ.get(name) for name in latent.NUMERIC}  # the image's pins (04 §4)
    log = "SELECT batch_seq, threshold, result, statistics - 'seconds' FROM graph.growth_log ORDER BY batch_seq"
    assert rows(url, log) == [
        (n, s["threshold"], p, s | {"numeric": numeric}) for n, s, p in zip(range(1, 5), logged, expected, strict=True)
    ]
    assert rows(url, "SELECT applied_batch_seq, state_version FROM graph.growth_runs") == [(4, 4)]
    assert jobs(url) == [("succeeded", 1, None)] * 4
    # without adaptive centring's keys, the run keeps no frame and its concepts no anchor (04 §3.3, step 3c)
    assert rows(url, "SELECT script_stats, script_means, shifts FROM graph.growth_runs") == [(None, None, 0)]
    assert rows(url, "SELECT DISTINCT anchor_scale, script_shares FROM graph.concepts") == [(None, None)]


def test_a_retired_chunk_leaves_its_concepts_before_the_batch_grows_and_a_concept_left_without_members_is_dormant(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = write(url, ("a", around(0, 1)), ("b", around(0, 2)), ("c", around(1, 3)))
    x1 = np.vstack([around(0, 1), around(0, 2), around(1, 3)])
    retired = set(first[:6] + first[12:])  # the chunks of the first versions of `a` and `c`
    run_batch = engine.run_batch

    def twice(
        concepts: engine.ConceptStore, x: np.ndarray, ids: list[int], config: engine.EngineConfig, batch: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The engine as it runs when two atoms that one concept absorbs share a chunk: that chunk's pair is activated,
        and the concept pulled, twice."""
        acts, stats = run_batch(concepts, x, ids, config, batch)
        act = next(a for a in acts if a["chunk_id"] in retired)
        concepts.update_concept_centroid(act["concept_id"], x[ids.index(act["chunk_id"])], config.centroid_alpha, batch)
        return [*acts, act], stats

    monkeypatch.setattr(engine, "run_batch", twice)
    assert (sealed(url), run(url)) == (1, True)
    assert rows(url, "SELECT max(multiplicity) FROM graph.chunk_concepts") == [(2,)], "premise: a pair counted twice"
    monkeypatch.setattr(engine, "run_batch", run_batch)
    second = write(url, ("a", around(0, 4)), ("c", around(2, 5)), version=2)
    assert (sealed(url), run(url)) == (2, True)
    memory = engine.ConceptStore()
    acts, _ = twice(memory, x1, first, CONFIG, 1)
    lost = {act["concept_id"] for act in acts if act["chunk_id"] in retired}
    for act in acts:  # every membership the engine counted, a row's multiplicity included
        if act["chunk_id"] in retired:
            memory.chunk_counts[act["concept_id"]] -= 1
            memory.last_updated_batch[act["concept_id"]] = 2
    acts, _ = engine.run_batch(memory, np.vstack([around(0, 4), around(2, 5)]), second, CONFIG, 2)
    assert lost & {act["concept_id"] for act in acts}, "premise: a concept loses members and is pulled in one batch"
    assert arrays(loaded(url)) == arrays(memory)
    assert {chunk for chunk, *_ in rows(url, MEMBERS)} == set(first + second) - retired
    assert rows(url, UNCOUNTED) == []
    dormant = np.flatnonzero(memory.chunk_counts == 0).tolist()
    assert dormant, "premise: a concept lost every member"
    statuses = rows(url, "SELECT run_ordinal, status FROM graph.concepts ORDER BY 1")
    assert statuses == [(o, "dormant" if o in dormant else "active") for o in range(len(memory.chunk_counts))]
    changes = {ordinal: change for seq, ordinal, change in rows(url, CHANGES) if seq == 2}
    assert {changes[o] for o in dormant} == {"status_changed"}
    assert set(changes.values()) == {"status_changed", "members_changed", "created"}
    emptied = write(url, ("c", np.empty((0, CENTRES.shape[1]), dtype=np.float32)), version=3)
    assert (emptied, sealed(url), run(url)) == ([], 3, True)  # a batch that only retires `c`'s second version
    for act in acts:
        if act["chunk_id"] in second[6:]:
            memory.chunk_counts[act["concept_id"]] -= 1
            memory.last_updated_batch[act["concept_id"]] = 3
    assert arrays(loaded(url)) == arrays(memory)
    assert {chunk for chunk, *_ in rows(url, MEMBERS)} == set(first + second[:6]) - retired
    assert rows(url, UNCOUNTED) == []


def test_a_job_delivered_again_after_its_batch_was_applied_completes_with_the_same_result_and_changes_nothing(
    url: str, growth: str
) -> None:
    for seq, x in enumerate(ROWS[:2], start=1):
        write(url, (f"d{seq}", x))
        assert (sealed(url), run(url)) == (seq, True)
    before, results = tables(url), grown(url)
    with connect(url) as admin:  # an at-least-once queue may deliver jobs again, an older batch's too
        admin.execute(REQUEUE, (latent.JOB,))
    assert (run(url), run(url)) == (True, True)
    assert tables(url) == before
    assert (grown(url), jobs(url)) == (results, [("succeeded", 2, None)] * 2)
    query = "SELECT result FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
    assert rows(url, query, latent.JOB) == [(result,) for result in results]


def test_a_worker_whose_lease_was_reclaimed_while_it_computed_writes_nothing_and_the_batch_is_applied_once(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    chunks = write(url, ("a", ROWS[0]))
    sealed(url)
    compute, taken = latent._compute, []

    def reclaimed_meanwhile(*args: Any) -> Any:
        computed = compute(*args)
        if not taken:  # the first worker computed; its lease runs out and another worker applies the batch
            taken.append(True)
            with connect(url) as admin:
                [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs").fetchall()
                reclaim(admin, job_id)
                admin.execute("UPDATE pipeline.jobs SET available_at = now()")
            assert run(url)
        return computed

    monkeypatch.setattr(latent, "_compute", reclaimed_meanwhile)
    assert run(url)
    memory = engine.ConceptStore()
    engine.run_batch(memory, ROWS[0], chunks, CONFIG, 1)
    assert arrays(loaded(url)) == arrays(memory)
    assert (len(grown(url)), len(rows(url, "SELECT FROM graph.growth_log"))) == (1, 1)
    assert jobs(url) == [("succeeded", 2, None)]  # the reclaimed attempt's error leaves with the success (10 §5)


def test_a_run_that_changed_while_the_batch_was_computed_is_read_and_the_batch_computed_again(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(url, ("a", ROWS[0]))
    sealed(url)
    compute, calls = latent._compute, []

    def changed_meanwhile(*args: Any) -> Any:
        calls.append(args[0].info.transaction_status)
        computed = compute(*args)
        if len(calls) == 1:  # another writer of the run, as a consolidation (Stage 3) is
            with connect(url) as admin:
                admin.execute("UPDATE graph.growth_runs SET state_version = state_version + 1")
        return computed

    monkeypatch.setattr(latent, "_compute", changed_meanwhile)
    assert run(url)
    assert calls == [pq.TransactionStatus.IDLE] * 2  # computed twice, each time outside any transaction
    assert rows(url, "SELECT applied_batch_seq, state_version FROM graph.growth_runs") == [(1, 2)]
    assert jobs(url) == [("succeeded", 1, None)]


def test_a_crash_inside_the_write_transaction_leaves_nothing_and_the_retry_applies_the_batch(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    chunks = write(url, ("a", ROWS[0]))
    sealed(url)
    once(monkeypatch, store, "save")
    with pytest.raises(Crash):
        run(url)
    assert tables(url)[1:] == [[]] * 5
    assert (rows(url, "SELECT applied_batch_seq FROM graph.growth_runs"), grown(url)) == ([(0,)], [])
    with connect(url) as admin:
        [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs").fetchall()
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert run(url)
    memory = engine.ConceptStore()
    engine.run_batch(memory, ROWS[0], chunks, CONFIG, 1)
    assert arrays(loaded(url)) == arrays(memory)
    assert jobs(url) == [("succeeded", 2, None)]


FIRST_BATCH = 177.1  # seconds: the model stack's first batch, 1,000 rows, as a job in the image (04 §3.3, step 3c)


def test_the_growth_lease_is_twice_the_measured_first_batch_rounded_up_to_the_minute(url: str) -> None:
    query = "SELECT extract(epoch FROM lease)::int FROM pipeline.job_type_config WHERE job_type = %s"
    assert rows(url, query, latent.JOB) == [(math.ceil(2 * FIRST_BATCH / 60) * 60,)]  # plan decision 4


def test_a_batch_under_another_growth_profile_than_its_run_was_grown_under_fails_for_good_and_grows_nothing(
    url: str, growth: str
) -> None:
    write(url, ("a", ROWS[0]))
    assert (sealed(url), run(url)) == (1, True)
    rebind(url, growth, "other")  # the same settings under another name: a new growth profile is a regrow's (Stage 3)
    before = tables(url)
    write(url, ("b", ROWS[1]))
    assert (sealed(url), run(url)) == (2, True)
    assert jobs(url)[-1] == ("dead", 1, "profile_mismatch")
    assert tables(url) == before


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("a gap", "conflict"),
        ("no vector", "not_found"),
        ("another profile's vector", "profile_mismatch"),
        ("a scale mode", "profile_mismatch"),
        ("one key of adaptive centring", "profile_mismatch"),
        ("adaptive means of another width", "profile_mismatch"),
        ("adaptive means of unequal widths", "profile_mismatch"),
        ("an adaptive key that is no number", "profile_mismatch"),
    ],
)
def test_a_batch_the_run_cannot_take_fails_for_good_with_its_code_and_grows_nothing(
    url: str, growth: str, case: str, code: str
) -> None:
    if case == "a gap":  # batch 1's job taken off its key: batch 2 reaches a run that has applied nothing
        with connect(url, "coordinator") as conn:
            first, _ = enqueue(conn, *(job(seq, key=f"{latent.JOB}|c") | {"profile_id": growth} for seq in (1, 2)))
        with connect(url) as admin:
            cancel(admin, first)
    else:
        [chunk, *_] = write(url, ("a", ROWS[0]))
        with connect(url, "ingestion") as conn:
            if case == "no vector":
                conn.execute("DELETE FROM ingestion.chunk_vectors WHERE chunk_id = %s", (chunk,))
            if case == "another profile's vector":
                move = "UPDATE ingestion.chunk_vectors SET embedding_profile = %s WHERE chunk_id = %s"
                conn.execute(move, (OTHER, chunk))
        if case == "a scale mode":
            rebind(url, growth, "ann", neighbor_search="ann")
        if case == "one key of adaptive centring":
            rebind(url, growth, "half", script_means=SCRIPT_MEANS, prior_strength_rows=4)
        wide, short = [*MEAN.tolist(), 0.0], MEAN.tolist()[:-1]
        if case == "adaptive means of another width":
            rebind(url, growth, "wide", **ADAPTIVE | {"script_means": {"LATIN": wide, "CYRILLIC": wide}})
        if case == "adaptive means of unequal widths":
            rebind(url, growth, "uneven", **ADAPTIVE | {"script_means": {"LATIN": MEAN.tolist(), "CYRILLIC": short}})
        if case == "an adaptive key that is no number":
            rebind(url, growth, "word", **ADAPTIVE | {"prior_strength_rows": "many"})
        sealed(url)
    assert run(url)
    assert jobs(url)[-1] == ("dead", 1, code)
    assert tables(url)[1:] == [[]] * 5
