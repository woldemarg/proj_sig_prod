"""Adaptive centring's parts that the engine and the growth profile decide (04 §3.3, step 3c; §7.2): a concept's shares
follow its centroid at the engine's own rate, the trust region's cut is learned from the engine's own update, and a
profile takes both of its keys or neither."""

import dataclasses
import itertools
import json
from importlib.resources import files
from typing import Any, cast

import numpy as np
import pytest
from ig_common.centring import Frame, after
from ig_common.worker import JobFailed
from ig_graph import engine, store
from ig_graph.adaptive import centring_of, touch, trust

PARITY = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))[0]["config"]
CONFIG = engine.EngineConfig(**{f.name: PARITY[f.name] for f in dataclasses.fields(engine.EngineConfig)})
PRIOR = np.zeros((2, 4))
MEANS = {"LATIN": [1.0, 0.0], "CYRILLIC": [0.0, 1.0]}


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


def test_each_pull_takes_the_rate_of_the_memberships_its_concept_has_by_then_as_the_engine_counts_them() -> None:
    """Two pulls in one batch: the second at the rate of one membership more, as the engine counts each pull."""
    store = engine.ConceptStore()
    store.append_concepts(np.array([[1.0, 0, 0, 0]], dtype=np.float32), np.array([3]), 0)
    store.update_concept_centroid(0, np.array([0, 1.0, 0, 0], dtype=np.float32), CONFIG.centroid_alpha, 1)
    assert store.chunk_counts.tolist() == [4], "premise: the engine counts a pull before the next"
    pure, one, frame = np.array([[1.0, 0.0]], dtype=np.float32), np.ones(1), Frame.start(PRIOR)

    def pulled(shares: np.ndarray, counts: list[int], pulls: int) -> np.ndarray:
        rate = CONFIG.centroid_alpha
        found, _ = after(frame, 0.0, shares, one, 1, [(0, 1)] * pulls, [], rate, np.array(counts), one, 1)
        return found

    np.testing.assert_allclose(pulled(pure, [3], 2), pulled(pulled(pure, [3], 1), [4], 1), rtol=1e-6)  # float4 between


def stream() -> list[tuple[np.ndarray, engine.EngineConfig]]:
    """Batches around one direction whose trust region cuts; then, under a threshold no row reaches, orphans whose
    atoms an existing concept absorbs, and a lone orphan that joins its nearest concept."""
    rng = np.random.default_rng(2)
    x = 5 * np.eye(16)[0] + rng.normal(size=(120, 16))
    x = (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)
    cfg = dataclasses.replace(CONFIG, max_centroid_step=0.02)
    edges = dataclasses.replace(cfg, min_assign_threshold=0.99, max_assign_threshold=0.99, soft_merge_low=0.5)
    return [(x[:40], cfg), (x[40:80], cfg), (x[80:118], edges), (x[118:119], edges)]


def test_the_pulls_replayed_through_the_engine_give_its_centroids_and_its_cut() -> None:
    """Each batch's pulls (the acts on concepts the batch found: assigned rows, rows of absorbed atoms, a lone orphan),
    replayed on a copy of its starting store, give the store's centroids bit for bit, and `t` is the cut."""
    store, seen, start = engine.ConceptStore(), {"clamped": 0, "absorbed": 0, "nearest": 0}, 0
    for batch, (x, cfg) in enumerate(stream()):
        size, centroids, counts = len(store.chunk_counts), store.embeddings.copy(), store.chunk_counts.copy()
        ids = list(range(start, start + len(x)))
        acts, stats = engine.run_batch(store, x, ids, cfg, batch)
        pulls = [(a["concept_id"], x[a["chunk_id"] - start]) for a in acts if a["concept_id"] < size]
        start += len(x)
        t, replayed = trust(cfg, centroids, counts, pulls, batch)
        assert not size or np.array_equal(replayed, store.embeddings[:size])  # an empty store has no width
        assert np.count_nonzero(t < 1) == stats.get("clamped", 0) and np.all(t <= 1)  # an uncut concept's `t` is 1
        free = engine.ConceptStore()  # the same pulls without the trust region: a cut step is the region's radius
        free.embeddings, free.chunk_counts = centroids.copy(), counts.copy()
        free.last_updated_batch = np.zeros(size, dtype=np.int64)
        for concept, row in pulls:
            free.update_concept_centroid(concept, row, cfg.centroid_alpha, batch)
        steps = np.linalg.norm(free.embeddings.astype(np.float64) - centroids, axis=1) if size else np.zeros(0)
        np.testing.assert_allclose((t * steps)[t < 1], cfg.max_centroid_step, rtol=1e-9)
        seen["clamped"] += stats.get("clamped", 0)
        seen["absorbed"] += stats["extracted"] - stats["kept"] if size else 0
        seen["nearest"] += stats["nearest"]
    assert all(seen.values()), seen


def test_acts_out_of_the_engines_order_fail_the_job_for_good() -> None:
    """Step 5 holds only while the acts on the concepts a batch found are its pulls in the engine's order: in that order
    they pass; two pulls of one concept swapped replay to other centroids, and the job fails rather than anchor every
    later move on shares the engine never made."""
    store, [(first, cfg), (second, _), *_] = engine.ConceptStore(), stream()
    engine.run_batch(store, first, list(range(40)), cfg, 0)
    found, counts, ids = store.embeddings.copy(), store.chunk_counts.copy(), list(range(40, 80))
    acts, _ = engine.run_batch(store, second, ids, cfg, 1)
    frame, size = Frame.start(np.zeros((2, 16))), len(counts)
    shares, scales, k = np.full((size, 2), 0.5, dtype=np.float32), np.ones(size), np.zeros(40, dtype=np.int64)
    touch(frame, 0.0, shares, scales, cfg, found, counts, store, acts, second, k, ids, 1)
    pairs = itertools.combinations(acts, 2)
    a, b = next(
        (a, b) for a, b in pairs if a["concept_id"] == b["concept_id"] < size and a["chunk_id"] != b["chunk_id"]
    )
    i, j = acts.index(a), acts.index(b)
    swapped = acts.copy()
    swapped[i], swapped[j] = acts[j], acts[i]
    with pytest.raises(JobFailed) as failed:
        touch(frame, 0.0, shares, scales, cfg, found, counts, store, swapped, second, k, ids, 1)
    assert (failed.value.code, failed.value.retryable) == ("internal_error", False)


@pytest.mark.parametrize(
    "config",
    [
        {"prior_strength_rows": 4, "script_means": MEANS},
        {"centring_shift_threshold": 0.1, "script_means": MEANS},
        {"prior_strength_rows": 4, "centring_shift_threshold": 0.1},
        {"prior_strength_rows": -1, "centring_shift_threshold": 0.1, "script_means": MEANS},
        {"prior_strength_rows": 4, "centring_shift_threshold": 0, "script_means": MEANS},
    ],
)
def test_one_key_alone_the_keys_without_script_means_or_a_key_out_of_bounds_fail_as_profile_mismatch(
    config: dict[str, object],
) -> None:
    with pytest.raises(JobFailed) as failed:
        centring_of(config)
    assert (failed.value.code, failed.value.retryable) == ("profile_mismatch", False)


def test_a_profile_without_the_keys_centres_on_its_means_alone_and_one_with_them_holds_its_scripts_sorted() -> None:
    assert centring_of({"script_means": MEANS}) is None
    centring = centring_of({"prior_strength_rows": 0, "centring_shift_threshold": 1e-9, "script_means": MEANS})
    assert centring is not None
    assert (centring.names, centring.prior.tolist(), centring.n0, centring.eps) == (
        ["CYRILLIC", "LATIN"],
        [[0.0, 1.0], [1.0, 0.0]],
        0.0,
        1e-9,
    )


def test_a_move_rewrites_every_concept_the_batch_did_not_stamp_a_page_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After a move `store.moved` writes the unstamped concepts' centroids and scales, `PAGE` a statement, and leaves
    the stamped ones to `save`."""
    written: list[dict[str, Any]] = []

    class Conn:
        def execute(self, query: str, params: dict[str, Any]) -> None:
            written.append(params)

    concepts = engine.ConceptStore()
    concepts.append_concepts(np.eye(5, 4, dtype=np.float32), np.ones(5, dtype=np.int64), 0)
    concepts.last_updated_batch = np.array([3, 1, 3, 2, 0])
    monkeypatch.setattr(store, "PAGE", 2)
    store.moved(cast(Any, Conn()), 7, concepts, np.arange(5.0), 3)
    assert [page["ordinals"] for page in written] == [[1, 3], [4]]
    assert [page["scales"] for page in written] == [[1.0, 3.0], [4.0]]
    assert written[1]["centroids"] == [str(concepts.embeddings[4].tolist())] and {p["growth_run"] for p in written} == {
        7
    }
