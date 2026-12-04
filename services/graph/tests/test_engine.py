"""The growth engine on planted clusters: coverage, signed repair, orphans and absorption, the K-sweep elbow,
the trust region, and immutable per-batch snapshots. Copied with the engine; they cover the paths the reference
corpus never takes (absorption, the lone orphan, a threshold above its floor)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from ig_graph.engine import (
    ConceptStore,
    EngineConfig,
    _omp_extract,
    clamp_steps,
    repair_extraction,
    replay,
    run_batch,
)

CONFIG = EngineConfig(
    concepts_per_chunk=3,
    top_k_assign=3,
    mixture_ratio=0.8,
    max_concept_count=40,
    dictionary_k_min=4,
    dictionary_k_step=2,
    reconstruction_error_tolerance=0.015,
    dead_concept_penalty=0.05,
    max_dead_concept_ratio=0.25,
    dictionary_batch_size=256,
    random_seed=42,
    centroid_alpha=0.05,
    adaptive_percentile=85.0,
    min_assign_threshold=0.75,
    max_assign_threshold=0.80,
    soft_merge_low=0.85,
    related_to_peer_count=3,
    related_to_min_weight=0.30,
    dictionary_input_scale=10.0,
    min_activation_alignment=0.20,
    max_centroid_step=0.10,
)
DIM = 48


def unit(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    return (v / np.linalg.norm(v)).astype(np.float32)


def clusters(
    rng: np.random.RandomState, centers: list[np.ndarray], per: int, noise: float = 0.05
) -> tuple[np.ndarray, list[int]]:
    """``per`` noisy unit copies of each centre, and their cluster labels."""
    return np.stack([unit(c + rng.normal(0, noise, c.shape)) for c in centers for _ in range(per)]), [
        k for k in range(len(centers)) for _ in range(per)
    ]


@pytest.fixture
def centers() -> list[np.ndarray]:
    rng = np.random.RandomState(0)
    return [unit(rng.normal(size=DIM)) for _ in range(3)]


def test_cold_start_covers_every_chunk_with_signed_unit_concepts(centers):
    x, labels = clusters(np.random.RandomState(1), centers, 6)
    store = ConceptStore()
    acts, stats = run_batch(store, x, list(range(len(x))), CONFIG, 0)
    assert stats["kept"] >= 3 and {a["chunk_id"] for a in acts} == set(range(len(x)))
    assert np.allclose(np.linalg.norm(store.embeddings, axis=1), 1.0, atol=1e-4)
    cos = x @ store.embeddings.T
    homes = {}  # concept -> planted clusters of the chunks it is the best-aligned concept for
    for a in acts:
        if cos[a["chunk_id"], a["concept_id"]] == max(
            cos[b["chunk_id"], b["concept_id"]] for b in acts if b["chunk_id"] == a["chunk_id"]
        ):
            homes.setdefault(a["concept_id"], set()).add(labels[a["chunk_id"]])
    assert all(len(h) == 1 for h in homes.values()) and set().union(*homes.values()) == {
        0,
        1,
        2,
    }  # no concept mixes clusters


def test_assignment_orphans_new_concepts_and_nearest_fallback(centers):
    rng = np.random.RandomState(2)
    store = ConceptStore()
    run_batch(store, clusters(rng, centers[:2], 6)[0], list(range(12)), CONFIG, 0)
    n0 = len(store.chunk_counts)
    _, stats = run_batch(store, clusters(rng, centers[:1], 2)[0], [12, 13], CONFIG, 1)  # near an existing concept
    assert stats["orphans"] == 0 and len(store.chunk_counts) == n0
    acts, stats = run_batch(store, clusters(rng, centers[2:], 3)[0], [14, 15, 16], CONFIG, 2)  # an unseen cluster
    assert stats["orphans"] == 3 and len(store.chunk_counts) > n0 and {a["chunk_id"] for a in acts} == {14, 15, 16}
    acts, stats = run_batch(store, unit(rng.normal(size=DIM))[None, :], [17], CONFIG, 3)  # a lone orphan
    assert stats["nearest"] == 1 and len(acts) == 1


def test_soft_merge_absorbs_new_concepts_close_to_existing_ones(centers):
    """Strict assignment, permissive merge: near-miss orphans move an existing concept instead of minting one."""
    cfg = replace(CONFIG, min_assign_threshold=0.97, max_assign_threshold=0.99, soft_merge_low=0.5)
    rng = np.random.RandomState(3)
    store = ConceptStore()
    run_batch(store, clusters(rng, centers[:1], 4, noise=0.01)[0], [0, 1, 2, 3], cfg, 0)
    before, n0 = store.embeddings.copy(), len(store.chunk_counts)
    acts, stats = run_batch(store, clusters(rng, centers[:1], 3, noise=0.12)[0], [4, 5, 6], cfg, 1)
    assert stats["orphans"] == 3 and stats["kept"] == 0 and len(store.chunk_counts) == n0
    assert {a["chunk_id"] for a in acts} == {4, 5, 6} and {a["concept_id"] for a in acts} <= set(range(n0))
    assert not np.allclose(store.embeddings, before)  # the absorbing concept moved towards the absorbed rows


def test_k_sweep_keeps_the_previous_k_at_the_elbow():
    """Four tight clusters: 4 atoms explain them; the step to 6 does not pay, so 4 are kept (v2 kept the larger K)."""
    rng = np.random.RandomState(4)
    rows = clusters(rng, [unit(rng.normal(size=DIM)) for _ in range(4)], 8, noise=0.01)[0] * np.float32(
        CONFIG.dictionary_input_scale
    )
    atoms, _ = _omp_extract(rows, CONFIG)
    assert len(atoms) == 4


def test_signed_repair_flips_merges_and_reroutes(centers):
    rows = clusters(np.random.RandomState(3), centers[:1], 3, noise=0.01)[0]
    fixed, counts, acts = repair_extraction(
        -centers[0][None, :], [{"chunk_id": i, "concept_id": 0, "weight": 0.9} for i in range(3)], rows, CONFIG
    )
    assert float(fixed[0] @ centers[0]) > 0.99 and counts.tolist() == [3] and len(acts) == 3  # flipped, not dropped
    twins = np.stack([centers[0], unit(centers[0] + 0.01 * centers[1])])
    fixed, counts, _ = repair_extraction(
        twins, [{"chunk_id": i, "concept_id": i % 2, "weight": 0.9} for i in range(3)], rows, CONFIG
    )
    assert len(fixed) == 1 and counts.tolist() == [3]  # near-duplicate atoms of one extraction merge
    _, _, acts = repair_extraction(
        np.stack([centers[1]]), [{"chunk_id": 0, "concept_id": 0, "weight": 0.9}], rows[:1], CONFIG
    )
    assert len(acts) == 1 and acts[0]["concept_id"] == 0  # below the floor, the row is rerouted to its best atom
    assert acts[0]["weight"] == pytest.approx(max(float(rows[0] @ centers[1]), 0.0))


def test_trust_region_caps_a_batch_move():
    store = ConceptStore()
    store.append_concepts(np.eye(3, dtype=np.float32), np.ones(3), 0)
    before = store.embeddings.astype(np.float64)
    store.embeddings[0] = unit([1, 1, 0])
    max_step, clamped = clamp_steps(store, before, replace(CONFIG, max_centroid_step=0.05))
    assert clamped == 1 and max_step > 0.05
    assert (
        0.04 < np.linalg.norm(store.embeddings[0] - before[0]) <= 0.05 + 1e-6
    )  # on the radius, then back on the sphere


def test_replay_yields_immutable_deterministic_snapshots(centers):
    x = clusters(np.random.RandomState(5), centers, 5)[0]
    runs = [list(replay(ConceptStore(), x, [6, 15], CONFIG)) for _ in range(2)]
    first, final = runs[0][0][0], runs[0][-1][0]
    assert first.act_chunk.max() < 6 <= final.act_chunk.max()  # the batch-0 snapshot does not see later batches
    for (a, _), (b, _) in zip(*runs, strict=True):
        for field in a.__dataclass_fields__:
            np.testing.assert_array_equal(getattr(a, field), getattr(b, field))
