"""`graph.grow_latent` under adaptive centring (04 §3.3, step 3c; §7.2, §7.4): a growth profile with
`prior_strength_rows` and `centring_shift_threshold` grows through the tables as the rule grows in memory, bit for bit
(the harness's arithmetic: `ig_common.centring` around the engine, `ig_graph.adaptive.trust` for the cut). A move
rewrites every concept and stamps none; a retirement is subtracted in the order its rows were added."""

import dataclasses
from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest
from graphtest import CONFIG, ROWS, SCRIPT_MEANS, arrays, jobs, rebind, run, sealed, write
from ig_common.centring import Frame, after, before, centre, keys
from ig_graph import engine, latent, store
from ig_graph.adaptive import trust
from ig_graph.snapshot import GraphSnapshot, concept_weights
from pgtest import connect, needs_database, rows
from pipelinetest import Crash, once, reclaim

pytestmark = needs_database
NAMES = sorted(SCRIPT_MEANS)
PRIOR = np.array([SCRIPT_MEANS[name] for name in NAMES])
WIDTH = PRIOR.shape[1]
TEXTS = ("abc def", "абв где", "12 34")  # Latin, Cyrillic and no letters: a row of no script of the prior
N0, EPS = 4.0, 0.16  # `STORY` moves at batches 1, 3 and 5, and not at 2 and 4
STORY = [  # a document's rows, its texts' first of `TEXTS`, its version: batch 4 retires d1's first version and adds
    ("d1", ROWS[0], 0, 1),  # its second, batch 5 only retires d2
    ("d2", ROWS[1], 1, 1),
    ("d3", ROWS[2], 2, 1),
    ("d1", ROWS[3], 0, 2),
    ("d2", np.empty((0, WIDTH), dtype=np.float32), 0, 2),
]
FRAME = "SELECT growth_run, script_stats, script_means, shifts FROM graph.growth_runs WHERE state = 'active'"
CONCEPTS = """
SELECT c.run_ordinal, c.centroid::real[], c.anchor_scale, c.updated_batch_seq FROM graph.concepts c
JOIN graph.growth_runs r ON r.growth_run = c.growth_run AND r.state = 'active' ORDER BY 1
"""
RELATED = """
SELECT c.run_ordinal, h.run_ordinal, e.weight FROM graph.concept_related e
JOIN graph.concepts c ON c.concept_id = e.concept_lo JOIN graph.concepts h ON h.concept_id = e.concept_hi ORDER BY 1, 2
"""
MEMBERS = """
SELECT m.chunk_id, c.run_ordinal, m.weight FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)
ORDER BY 1, 2
"""
CENTRING = "SELECT batch_seq, statistics->'centring' FROM graph.growth_log ORDER BY 1"


def texts(count: int, offset: int = 0) -> list[str]:
    return [TEXTS[(i + offset) % len(TEXTS)] for i in range(count)]


@dataclasses.dataclass
class Memory:
    """The rule in memory, as the harness runs it around the engine: a batch's adds counted, its retirements (in the
    order they were added) subtracted, the move where the drift reaches `eps`, the retired memberships left, the
    engine on the rows centred on the active means, then the touched concepts' shares and scales."""

    eps: float = EPS
    store: engine.ConceptStore = dataclasses.field(default_factory=engine.ConceptStore)
    frame: Frame = dataclasses.field(default_factory=lambda: Frame.start(PRIOR))
    shares: np.ndarray = dataclasses.field(default_factory=lambda: np.zeros((0, len(NAMES)), dtype=np.float32))
    scales: np.ndarray = dataclasses.field(default_factory=lambda: np.zeros(0))
    acts: list[engine.Activation] = dataclasses.field(default_factory=list)
    rows: dict[int, tuple[np.ndarray, str]] = dataclasses.field(default_factory=dict)
    documents: dict[str, list[int]] = dataclasses.field(default_factory=dict)
    drifts: list[float] = dataclasses.field(default_factory=list)
    moves: list[bool] = dataclasses.field(default_factory=list)

    def grow(self, seq: int, ids: list[int], x: np.ndarray, given: list[str], retired: Sequence[int] = ()) -> None:
        k = keys(given, NAMES)
        self.rows |= {chunk: (row, text) for chunk, row, text in zip(ids, x, given, strict=True)}
        frame = self.frame.counted(x, k)
        if retired:
            gone = np.array([self.rows[chunk][0] for chunk in retired])
            frame = frame.counted(gone, keys([self.rows[chunk][1] for chunk in retired], NAMES), -1)
        size = len(self.store.chunk_counts)
        self.drifts.append(frame.drift(N0))
        centroids = self.store.embeddings if size else np.empty((0, WIDTH), dtype=np.float32)
        frame, centroids, self.scales, moved = before(frame, centroids, self.shares, self.scales, N0, self.eps)
        self.frame = frame
        self.moves.append(moved)
        if moved and size:
            self.store.embeddings = centroids
        for act in self.acts:
            if act["chunk_id"] in retired:
                self.store.chunk_counts[act["concept_id"]] -= 1
                self.store.last_updated_batch[act["concept_id"]] = seq
        self.acts = [act for act in self.acts if act["chunk_id"] not in retired]
        if not ids:
            return
        y = centre(x, k, frame.active)
        found, counts = self.store.embeddings.copy(), self.store.chunk_counts.copy()
        acts, _ = engine.run_batch(self.store, y, ids, CONFIG, seq)
        at = {chunk: row for row, chunk in enumerate(ids)}
        pulled = [(a["concept_id"], at[a["chunk_id"]]) for a in acts if a["concept_id"] < size]
        t, _ = trust(CONFIG, found, counts, [(c, y[row]) for c, row in pulled], seq)
        minted = [(a["concept_id"], int(k[at[a["chunk_id"]]]), a["weight"]) for a in acts if a["concept_id"] >= size]
        pulls, total = [(c, int(k[row])) for c, row in pulled], len(self.store.chunk_counts)
        self.shares, self.scales = after(
            frame, N0, self.shares, self.scales, size, pulls, minted, CONFIG.centroid_alpha, counts, t, total
        )
        self.acts += acts

    def state(self) -> list[Any]:
        """The concepts, their shares and scales, the frame's counts and sums, its means and moves, bit for bit."""
        f = self.frame
        frame = [f.count.tolist(), f.total.tobytes(), f.active.tobytes(), f.shifts]
        return [arrays(self.store), self.shares.tobytes(), self.scales.tobytes(), *frame]


def state(url: str) -> list[Any]:
    """The active run's `Memory.state`, read from its tables."""
    with connect(url) as conn:
        [(run_id, stats, means, shifts)] = conn.execute(FRAME).fetchall()
        shares, scales = store.anchors(conn, run_id, len(NAMES))
        concepts = store.load(conn, run_id)
    count = [float(stats["count"][name]) for name in NAMES]
    total, active = (np.array([held[name] for name in NAMES], dtype=np.float64) for held in (stats["total"], means))
    return [arrays(concepts), shares.tobytes(), scales.tobytes(), count, total.tobytes(), active.tobytes(), shifts]


def grown(url: str, memory: Memory, seq: int, name: str, x: np.ndarray, offset: int, version: int = 1) -> None:
    """Version `version` of document `name` written as batch `seq`, sealed and grown, by the job and in `memory`."""
    given, retired = texts(len(x), offset), memory.documents.get(name, []) if version > 1 else []
    chunks = write(url, (name, x, given), version=version)
    assert (sealed(url), run(url)) == (seq, True)
    memory.grow(seq, chunks, x, given, retired)
    memory.documents[name] = chunks


def told(url: str, memory: Memory, *seqs: int) -> None:
    """The batches `seqs` of `STORY`."""
    for seq in seqs:
        grown(url, memory, seq, *STORY[seq - 1])


def adaptive_profile(url: str, growth: str, eps: float = EPS) -> str:
    centring = {"prior_strength_rows": N0, "centring_shift_threshold": eps}
    return rebind(url, growth, "adaptive", script_means=SCRIPT_MEANS, **centring)


def refreshed(url: str, memory: Memory, seq: int) -> tuple[list[float], list[float]]:
    """The weights of every membership of a chunk the batch touched, as stored and as step 9 gives them on the rows
    centred on the active means."""
    graph = GraphSnapshot.from_state(memory.store.embeddings, memory.acts, [])
    ids = sorted(memory.rows)
    x = np.array([memory.rows[chunk][0] for chunk in ids])
    passages = np.zeros((max(ids) + 1, WIDTH), dtype=np.float32)
    passages[ids] = centre(x, keys([memory.rows[chunk][1] for chunk in ids], NAMES), memory.frame.active)
    matrix, _ = concept_weights(graph, passages)
    stamped = set(np.flatnonzero(memory.store.last_updated_batch == seq).tolist())
    members = rows(url, MEMBERS)
    chunks = {chunk for chunk, ordinal, _ in members if ordinal in stamped}
    held = [(chunk, ordinal, weight) for chunk, ordinal, weight in members if chunk in chunks]
    return [weight for *_, weight in held], [float(matrix[chunk, ordinal]) for chunk, ordinal, _ in held]


def test_an_adaptive_growth_grows_through_the_tables_as_the_rule_grows_in_memory_bit_for_bit(
    url: str, growth: str
) -> None:
    adaptive_profile(url, growth)
    memory = Memory()
    for seq in range(1, 5):
        told(url, memory, seq)
        assert state(url) == memory.state()
        stored, expected = refreshed(url, memory, seq)
        assert stored and stored == expected  # the touched chunks' rows are read on the run's means
    assert memory.moves == [True, False, True, False], "premise: a move with concepts, and batches below eps"
    assert rows(url, CENTRING) == [
        (seq, {"drift": drift, "moved": moved})
        for seq, drift, moved in zip(range(1, 5), memory.drifts, memory.moves, strict=True)
    ]
    assert rows(url, "SELECT count(*) FROM graph.concepts WHERE anchor_scale IS NULL OR script_shares IS NULL") == [
        (0,)
    ]


def test_a_retirement_only_batch_that_crosses_eps_moves_every_concept_stamps_only_the_retired_rows_and_runs_no_engine(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    adaptive_profile(url, growth)
    memory = Memory()
    told(url, memory, 1, 2, 3, 4)
    found = rows(url, CONCEPTS)
    lost = {act["concept_id"] for act in memory.acts if act["chunk_id"] in memory.documents["d2"]}

    def none(*args: Any) -> Any:
        raise AssertionError("a batch without added rows calls no engine")

    monkeypatch.setattr(engine, "run_batch", none)
    told(url, memory, 5)
    assert memory.moves[-1], "premise: the retirement alone crosses eps"
    assert state(url) == memory.state()
    moved = rows(url, CONCEPTS)
    assert all(new[1] != old[1] for old, new in zip(found, moved, strict=True))  # every centroid
    assert {ordinal for ordinal, *_, seq in moved if seq == 5} == lost
    assert [row[3] for row in moved if row[0] not in lost] == [row[3] for row in found if row[0] not in lost]
    edges = engine.calculate_knn_topology(memory.store.embeddings, CONFIG)
    graph = GraphSnapshot.from_state(memory.store.embeddings, [], edges)
    assert edges and rows(url, RELATED) == list(
        zip(graph.edge_src.tolist(), graph.edge_tgt.tolist(), graph.edge_weight.tolist(), strict=True)
    )


@pytest.mark.parametrize("reached", [True, False])
def test_below_eps_no_concept_is_rewritten_and_at_eps_every_one_is_and_keeps_its_batch(
    url: str, growth: str, reached: bool
) -> None:
    dry = Memory()  # batch 3's drift, after a move at batch 1 and none at batch 2
    for seq, (_, x, offset, _) in enumerate(STORY[:3], start=1):
        dry.grow(seq, list(range(100 * seq, 100 * seq + len(x))), x, texts(len(x), offset))
    eps = dry.drifts[2] if reached else float(np.nextafter(dry.drifts[2], np.inf))
    adaptive_profile(url, growth, eps)
    memory = Memory(eps)
    told(url, memory, 1, 2)
    found = rows(url, CONCEPTS)
    told(url, memory, 3)
    assert memory.moves == [True, False, reached]
    assert state(url) == memory.state()  # a concept the batch also pulled holds its pulled centroid
    changed = rows(url, CONCEPTS)[: len(found)]
    kept = [(old, new) for old, new in zip(found, changed, strict=True) if new[3] != 3]
    assert kept and len(kept) < len(found), "premise: the batch pulls some concepts and not others"
    if reached:
        assert all(new[1:3] != old[1:3] and new[3] == old[3] for old, new in kept)
    else:
        assert all(new == old for old, new in kept)


@pytest.mark.parametrize("case", ["a crash", "a stale read"])
def test_a_moving_batch_retried_after_a_crash_or_computed_again_after_a_stale_read_is_applied_once(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    adaptive_profile(url, growth)
    memory = Memory()
    told(url, memory, 1, 2)
    name, x, offset, _ = STORY[2]
    chunks = write(url, (name, x, texts(len(x), offset)))
    assert sealed(url) == 3
    if case == "a crash":
        once(monkeypatch, store, "moved")
        with pytest.raises(Crash):
            run(url)
        with connect(url) as admin:
            [job_id] = [job for (job,) in admin.execute("SELECT job_id FROM pipeline.jobs WHERE status = 'running'")]
            reclaim(admin, job_id)
            admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    else:
        compute, calls = latent._compute, []

        def changed_meanwhile(*args: Any) -> Any:
            computed = compute(*args)
            calls.append(computed)
            if len(calls) == 1:
                with connect(url) as admin:
                    admin.execute("UPDATE graph.growth_runs SET state_version = state_version + 1")
            return computed

        monkeypatch.setattr(latent, "_compute", changed_meanwhile)
    assert run(url)
    memory.grow(3, chunks, x, texts(len(x), offset))
    assert memory.moves[-1], "premise: the batch moves"
    assert state(url) == memory.state()
    assert jobs(url)[-1] == ("succeeded", 2 if case == "a crash" else 1, None)


def test_a_retirement_subtracts_its_rows_in_the_order_they_were_added_and_changes_no_share_or_scale(
    url: str, growth: str
) -> None:
    # float32 rows sum exactly in float64 unless their magnitudes span more than its digits: one component of d1's
    # Latin rows (positions 0, 3, ..., 15) spans them, so that their sum depends on its order, and d2's is zero
    first, second = ROWS[0].copy(), ROWS[1].copy()
    first[::3, 0], second[:, 0] = [1.0, -1.0, 0.0, 0.0, 2.0**-60, 0.0], 0.0
    adaptive_profile(url, growth, eps=10.0)  # nothing moves
    memory = Memory(eps=10.0)
    grown(url, memory, 1, "d1", first, 0)
    grown(url, memory, 2, "d2", second, 1)
    added = memory.documents["d1"]
    with connect(url) as admin:  # d1's first nine chunks written again, after the others in the table
        admin.execute("UPDATE ingestion.chunks SET token_count = token_count WHERE chunk_id = ANY(%s)", (added[:9],))
    found, frame = state(url), memory.frame
    grown(url, memory, 3, "d1", np.empty((0, WIDTH), dtype=np.float32), 0, version=2)  # retires d1 only
    assert state(url) == memory.state()
    for order in (added[::-1], added[9:] + added[:9]):
        gone = np.array([memory.rows[chunk][0] for chunk in order])
        other = frame.counted(gone, keys([memory.rows[chunk][1] for chunk in order], NAMES), -1)
        assert other.total.tobytes() != memory.frame.total.tobytes(), "premise: another order gives other bits"
    alone = Frame.start(PRIOR).counted(second, keys(texts(len(second), 1), NAMES))
    assert memory.frame.count.tolist() == alone.count.tolist()
    np.testing.assert_allclose(memory.frame.total, alone.total, atol=1e-12)  # as if d1 had never been added
    assert state(url)[1:3] == found[1:3]
