"""Adaptive centring's parts that the engine decides (04 §3.3, step 3c; §7.2): a concept's shares follow its centroid
at the engine's own rate, and the trust region's cut is learned from the engine's own update."""

import dataclasses
import json
from importlib.resources import files

import numpy as np
import pytest
from ig_common.centring import Frame, after
from ig_graph import engine
from ig_graph.adaptive import trust

PARITY = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))[0]["config"]
CONFIG = engine.EngineConfig(**{f.name: PARITY[f.name] for f in dataclasses.fields(engine.EngineConfig)})
PRIOR = np.zeros((2, 4))


@pytest.mark.parametrize("members", [0, 1, 3, 24, 40])
def test_one_pull_from_a_pure_state_moves_a_concepts_shares_as_the_engine_moves_its_centroid(members: int) -> None:
    """A concept on one script's axis pulled by a row on the other's: the engine's blend of the two axes is the shares'
    blend, at its rate and its floor."""
    store = engine.ConceptStore()
    store.append_concepts(np.array([[1.0, 0, 0, 0]], dtype=np.float32), np.array([members]), 0)
    store.update_concept_centroid(0, np.array([0, 1.0, 0, 0], dtype=np.float32), CONFIG.centroid_alpha, 1)
    pure, one = np.array([[1.0, 0.0]], dtype=np.float32), np.ones(1)
    shares, _ = after(
        Frame.start(PRIOR), 0.0, pure, one, 1, [(0, 1)], [], CONFIG.centroid_alpha, np.array([members]), one, 1
    )
    assert shares[0, 1] / shares[0, 0] == pytest.approx(store.embeddings[0, 1] / store.embeddings[0, 0], rel=1e-5)
    assert shares.sum() == pytest.approx(1.0)


def test_the_pulls_replayed_through_the_engine_give_its_centroids_and_its_cut() -> None:
    """A growth whose trust region cuts: each batch's pulls (the acts on concepts the batch found), replayed on a copy
    of its starting store, give the store's centroids bit for bit, and `t` is the cut."""
    rng = np.random.default_rng(2)
    x = 5 * np.eye(16)[0] + rng.normal(size=(120, 16))
    x = (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)
    cfg = dataclasses.replace(CONFIG, max_centroid_step=0.02)
    store, cut = engine.ConceptStore(), 0
    for batch, (start, end) in enumerate([(0, 40), (40, 80), (80, 120)]):
        size, centroids, counts = len(store.chunk_counts), store.embeddings.copy(), store.chunk_counts.copy()
        acts, stats = engine.run_batch(store, x[start:end], list(range(start, end)), cfg, batch)
        pulls = [(a["concept_id"], x[a["chunk_id"]]) for a in acts if a["concept_id"] < size]
        t, replayed = trust(cfg, centroids, counts, pulls, batch)
        assert not size or np.array_equal(replayed, store.embeddings[:size])  # an empty store has no width
        assert np.count_nonzero(t < 1) == stats.get("clamped", 0)
        free = engine.ConceptStore()  # the same pulls without the trust region: a cut step is the region's radius
        free.embeddings, free.chunk_counts = centroids.copy(), counts.copy()
        free.last_updated_batch = np.zeros(size, dtype=np.int64)
        for concept, row in pulls:
            free.update_concept_centroid(concept, row, cfg.centroid_alpha, batch)
        steps = np.linalg.norm(free.embeddings.astype(np.float64) - centroids, axis=1) if size else np.zeros(0)
        np.testing.assert_allclose((t * steps)[t < 1], cfg.max_centroid_step, rtol=1e-9)
        cut += stats.get("clamped", 0)
    assert cut > 0
