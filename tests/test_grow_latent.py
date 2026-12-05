"""`graph.grow_latent` on a migrated database (04 §7.2, §7.4, §7.8). Sealed batches of synthetic vectors grow the
latent layer through the tables as the engine grows it in memory; a batch is applied once and atomically, by the worker
that holds its lease; a retired chunk leaves its concepts. The scheduler queues the jobs, and a graph worker that
validates its jobs and events runs them."""

import os
from typing import Any

import numpy as np
import pytest
from contracts import validate
from ig_common.worker import Worker
from ig_coordinator import scheduler
from ig_graph import engine, latent, store
from ig_graph.snapshot import GraphSnapshot
from pgtest import connect, needs_database, role_url
from pipelinetest import enqueue, job, logged_events
from psycopg.types.json import Jsonb
from test_graph_store import CONFIG, arrays, batches
from test_ingestion_store import EMBEDDING, OTHER, add, seal, supersede
from test_stub_pipeline import start_graph
from test_worker import Crash, cancel, reclaim

pytestmark = needs_database
GROWN = "graph.latent.grown.v1"
FIRST, SECOND, *LATER = [x for x, config in batches() if config == CONFIG]  # later batches touch some concepts
BRIDGE = FIRST[6] + FIRST[12]  # between two clusters: the second batch gives this row two concepts
ROWS = [FIRST, np.vstack([SECOND, BRIDGE / np.linalg.norm(BRIDGE)]).astype(np.float32), *LATER]
CENTRES = np.random.default_rng(1).normal(size=(3, 32))
SET_VECTOR = "UPDATE ingestion.chunk_vectors SET vector = %s WHERE corpus_id = 'c' AND chunk_id = %s"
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


@pytest.fixture
def growth(url: str) -> str:
    """Corpus `c` binds the growth parity profile and the embedding profile of the chunks `add` writes; the growth
    profile's id."""
    profile = start_graph(url)
    with connect(url, "coordinator") as conn:
        assert conn.execute("SELECT pipeline.register_profile('embedding', 'p', '{}')").fetchone() == (EMBEDDING,)
        bind = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', %s, %s)"
        conn.execute(bind, ("growth", profile))
        conn.execute(bind, ("embedding", EMBEDDING))
    return profile


def around(centre: int, seed: int, count: int = 6) -> np.ndarray:
    """`count` unit rows around one of `CENTRES`."""
    x = CENTRES[centre] + np.random.default_rng(seed).normal(0, 0.3, (count, CENTRES.shape[1]))
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


def write(url: str, *documents: tuple[str, np.ndarray], version: int = 1) -> list[int]:
    """Each document ready as `version` (superseding the version before), a chunk per row with that row as its vector;
    the chunks' ids in the order of their positions in the next batch."""
    chunks = []
    with connect(url, "ingestion") as conn:
        for name, rows in documents:
            axes = [0] * len(rows)
            ids = add(conn, name, axes) if version == 1 else supersede(conn, name, axes, version)
            for chunk, row in zip(ids, rows, strict=True):
                conn.execute(SET_VECTOR, (str(row.tolist()), chunk))
            chunks += ids
    return chunks


def sealed(url: str) -> int:
    """The corpus's pending changes sealed as its next batch, and a scheduler pass that queues its growth."""
    with connect(url, "ingestion") as conn:
        sealing = seal(conn, "c")
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")
    assert sealing is not None
    return sealing[1]


def grow(url: str) -> bool:
    """One job, if one is claimable, by a graph worker that validates its jobs and events."""
    with Worker(role_url(url, "graph"), "graph", {latent.JOB: latent.grow}, validate=validate) as worker:
        return worker.run_once()


def rows(url: str, query: str, *params: Any) -> list[tuple[Any, ...]]:
    with connect(url) as conn:
        return conn.execute(query, params).fetchall()


def loaded(url: str) -> engine.ConceptStore:
    with connect(url) as conn:
        [(run,)] = conn.execute("SELECT growth_run FROM graph.growth_runs WHERE state = 'active'").fetchall()
        return store.load(conn, run)


def jobs(url: str) -> list[tuple[str, int, str | None]]:
    """The growth jobs; a scheduler pass after a growth also queues the batch's epoch."""
    query = "SELECT status, attempt, error->>'code' FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
    return rows(url, query, latent.JOB)


def grown(url: str) -> list[dict[str, Any]]:
    return [event["payload"] for event in logged_events(url) if event["event_type"] == GROWN]


def tables(url: str) -> list[list[tuple[Any, ...]]]:
    """Every row of the latent layer's tables, in a fixed order."""
    names = ("growth_runs", "concepts", "chunk_concepts", "concept_related", "growth_log", "pending_changes")
    return [rows(url, f"SELECT * FROM graph.{name} ORDER BY 1, 2, 3") for name in names]


def concept_weights(snapshot: GraphSnapshot, vectors: dict[int, np.ndarray]) -> list[float]:
    """The prototype's `concept_weights` (v3 `graph.py`) on a whole snapshot, one weight per membership."""
    passages = np.array([vectors[chunk] for chunk in snapshot.act_chunk.tolist()])
    cos = np.einsum("ij,ij->i", passages, snapshot.centroids[snapshot.act_concept].astype(np.float64))
    alpha = snapshot.act_weight.astype(np.float64)
    _, row = np.unique(snapshot.act_chunk, return_inverse=True)
    totals = np.bincount(row, weights=alpha)[row]
    return (np.divide(alpha, totals, out=np.zeros_like(alpha), where=totals > 0) * np.clip(cos, 0, None)).tolist()


def test_sealed_batches_grow_through_the_tables_as_the_engine_grows_them_in_memory(url: str, growth: str) -> None:
    memory, activations, vectors, expected, logged, split = engine.ConceptStore(), [], {}, [], [], set()
    batch_of: dict[int, int] = {}
    for seq, x in enumerate(ROWS, start=1):
        chunks = write(url, (f"d{seq}", x))
        assert sealed(url) == seq
        assert grow(url)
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
        assert [m[3] for m in members] == concept_weights(snapshot, vectors)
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
        logged.append(stats)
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
    assert (sealed(url), grow(url)) == (1, True)
    assert rows(url, "SELECT max(multiplicity) FROM graph.chunk_concepts") == [(2,)], "premise: a pair counted twice"
    monkeypatch.setattr(engine, "run_batch", run_batch)
    second = write(url, ("a", around(0, 4)), ("c", around(2, 5)), version=2)
    assert (sealed(url), grow(url)) == (2, True)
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
    assert (emptied, sealed(url), grow(url)) == ([], 3, True)  # a batch that only retires `c`'s second version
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
        assert (sealed(url), grow(url)) == (seq, True)
    before, results = tables(url), grown(url)
    with connect(url) as admin:  # an at-least-once queue may deliver jobs again, an older batch's too
        again = "UPDATE pipeline.jobs SET status = 'queued', available_at = now(), result = NULL WHERE job_type = %s"
        admin.execute(again, (latent.JOB,))
    assert (grow(url), grow(url)) == (True, True)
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
            assert grow(url)
        return computed

    monkeypatch.setattr(latent, "_compute", reclaimed_meanwhile)
    assert grow(url)
    memory = engine.ConceptStore()
    engine.run_batch(memory, ROWS[0], chunks, CONFIG, 1)
    assert arrays(loaded(url)) == arrays(memory)
    assert (len(grown(url)), len(rows(url, "SELECT FROM graph.growth_log"))) == (1, 1)
    assert jobs(url) == [("succeeded", 2, "lease_lost")]  # the reclaimed attempt's error stays on the job


def test_a_run_that_changed_while_the_batch_was_computed_is_read_and_the_batch_computed_again(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(url, ("a", ROWS[0]))
    sealed(url)
    compute, calls = latent._compute, []

    def changed_meanwhile(*args: Any) -> Any:
        calls.append(args)
        computed = compute(*args)
        if len(calls) == 1:  # another writer of the run, as a consolidation (Stage 3) is
            with connect(url) as admin:
                admin.execute("UPDATE graph.growth_runs SET state_version = state_version + 1")
        return computed

    monkeypatch.setattr(latent, "_compute", changed_meanwhile)
    assert grow(url)
    assert len(calls) == 2
    assert rows(url, "SELECT applied_batch_seq, state_version FROM graph.growth_runs") == [(1, 2)]
    assert jobs(url) == [("succeeded", 1, None)]


def test_a_crash_inside_the_write_transaction_leaves_nothing_and_the_retry_applies_the_batch(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    chunks = write(url, ("a", ROWS[0]))
    sealed(url)
    save = store.save

    def saved_then_crashed(*args: Any) -> None:
        save(*args)
        raise Crash

    monkeypatch.setattr(store, "save", saved_then_crashed)
    with pytest.raises(Crash):
        grow(url)
    assert tables(url)[1:] == [[]] * 5
    assert (rows(url, "SELECT applied_batch_seq FROM graph.growth_runs"), grown(url)) == ([(0,)], [])
    monkeypatch.setattr(store, "save", save)
    with connect(url) as admin:
        [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs").fetchall()
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert grow(url)
    memory = engine.ConceptStore()
    engine.run_batch(memory, ROWS[0], chunks, CONFIG, 1)
    assert arrays(loaded(url)) == arrays(memory)
    assert jobs(url) == [("succeeded", 2, "lease_lost")]


def rebind(url: str, growth: str, name: str, **changes: Any) -> None:
    """The corpus binds instead another growth profile, `name`: the settings of `growth` with `changes`."""
    with connect(url, "coordinator") as conn:
        [(config,)] = conn.execute("SELECT config FROM pipeline.profiles WHERE profile_id = %s", (growth,)).fetchall()
        register = "SELECT pipeline.register_profile('growth', %s, %s)"
        [(other,)] = conn.execute(register, (name, Jsonb(config | changes))).fetchall()
        conn.execute("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'growth'", (other,))


def test_a_batch_under_another_growth_profile_than_its_run_was_grown_under_fails_for_good_and_grows_nothing(
    url: str, growth: str
) -> None:
    write(url, ("a", ROWS[0]))
    assert (sealed(url), grow(url)) == (1, True)
    rebind(url, growth, "other")  # the same settings under another name: a new growth profile is a regrow's (Stage 3)
    before = tables(url)
    write(url, ("b", ROWS[1]))
    assert (sealed(url), grow(url)) == (2, True)
    assert jobs(url)[-1] == ("dead", 1, "profile_mismatch")
    assert tables(url) == before


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("a gap", "conflict"),
        ("no vector", "not_found"),
        ("another profile's vector", "profile_mismatch"),
        ("a scale mode", "profile_mismatch"),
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
        sealed(url)
    assert grow(url)
    assert jobs(url)[-1] == ("dead", 1, code)
    assert tables(url)[1:] == [[]] * 5
