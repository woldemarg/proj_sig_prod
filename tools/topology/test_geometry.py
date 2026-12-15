import numpy as np
import pytest
from geometry import (
    PAIR_VALUES,
    card,
    cone_ratio,
    mean_cosine,
    neighbours,
    quantile_map,
    rules,
    transfer,
    transform,
    unit,
)

ENDS = np.array([40, 80, 120])


def cone(n: int = 120, dim: int = 16, seed: int = 0, shared: float = 5.0) -> np.ndarray:
    """Unit rows that share one large component, as a model whose vectors sit in a narrow cone."""
    rng = np.random.default_rng(seed)
    return unit(shared * np.eye(dim)[0] + rng.normal(size=(n, dim)))


def test_the_rows_are_kept_without_centring_and_lose_their_shared_component_with_it() -> None:
    x = cone()
    assert transform(x, ENDS, {}) is x
    centred = transform(x, ENDS, {"centre": True})
    assert mean_cosine(x) > 0.5 > 0.05 > abs(mean_cosine(centred))
    np.testing.assert_allclose(np.linalg.norm(centred, axis=1), 1, rtol=1e-6)


def test_a_frozen_mean_comes_from_the_first_batches_only() -> None:
    x = cone()
    frozen = transform(x, ENDS, {"centre": True, "mean_batches": 1})
    np.testing.assert_allclose(frozen, unit(x.astype(np.float64) - x[:40].astype(np.float64).mean(axis=0)), atol=1e-6)
    assert not np.allclose(frozen, transform(x, ENDS, {"centre": True}))


def test_the_hold_out_s_fitting_rows_alone_decide_the_transform() -> None:
    x, other = cone(), cone(seed=9)
    changed = np.vstack([x[:80], other[80:]])  # the same fitting rows, other rows after them
    arm = {"centre": True, "components": 2}
    np.testing.assert_allclose(transform(x, ENDS, arm, 80)[:80], transform(changed, ENDS, arm, 80)[:80], atol=1e-6)


def test_the_top_components_are_removed_after_the_mean() -> None:
    x = cone()
    sample = x.astype(np.float64) - x.astype(np.float64).mean(axis=0)
    top = np.linalg.svd(sample, full_matrices=False)[2][:2]
    assert np.abs(transform(x, ENDS, {"centre": True, "components": 2}) @ top.T).max() < 1e-5


def test_the_mean_cosine_is_the_mean_over_distinct_pairs_and_the_cone_ratio_compares_two() -> None:
    x, y = cone(n=30), cone(n=30, seed=3, shared=1.0)
    sims = x.astype(np.float64) @ x.T.astype(np.float64)
    assert mean_cosine(x) == pytest.approx(sims[~np.eye(30, dtype=bool)].mean(), abs=1e-6)
    assert cone_ratio(x, x) == pytest.approx(1.0)
    assert cone_ratio(x, y) == pytest.approx((1 - mean_cosine(x)) / (1 - mean_cosine(y)))
    assert cone_ratio(x, y) < 1  # x's cone is the narrower


def test_the_nearest_neighbours_are_exact_and_never_the_row_itself() -> None:
    x = cone(n=50, seed=4)
    index, cosine = neighbours(x, 3)
    sims = x.astype(np.float64) @ x.T.astype(np.float64)
    np.fill_diagonal(sims, -np.inf)
    np.testing.assert_array_equal(index, np.argsort(-sims, axis=1)[:, :3])
    np.testing.assert_allclose(cosine, np.sort(sims, axis=1)[:, ::-1][:, :3], atol=1e-5)


def test_a_value_keeps_its_quantile_from_one_distribution_to_the_other() -> None:
    source = np.sort(np.random.default_rng(5).normal(size=10_000))
    target = 0.5 * source + 0.3  # an increasing map of the same distribution
    for value in (-1.0, 0.0, 1.5):
        assert quantile_map(value, source, target) == pytest.approx(0.5 * value + 0.3, abs=0.01)


def test_a_transfer_into_the_same_geometry_returns_the_values() -> None:
    x = cone(n=400, seed=6)
    values = dict(zip(PAIR_VALUES, np.quantile(x @ x.T, [0.5, 0.7, 0.4, 0.3]).tolist(), strict=True))
    values["soft_merge_low"] = float(np.median(neighbours(x, 1)[1]))
    moved = transfer(values, x, x)
    assert moved == pytest.approx(values, abs=0.01)


def test_the_cone_ratio_s_rules_by_hand() -> None:
    values = {
        "reconstruction_error_tolerance": 0.015,
        "dead_concept_penalty": 0.05,
        "max_centroid_step": 0.1,
        "mixture_ratio": 0.8,
    }
    found = rules(values, 0.25, ["tolerance", "step", "mixture", "soft_merge"], {"soft_merge_low": 0.7})
    assert found == {
        "reconstruction_error_tolerance": 0.00375,
        "dead_concept_penalty": 0.0125,
        "max_centroid_step": 0.05,
        "mixture_ratio": 0.95,
        "soft_merge_low": 0.7,
    }
    assert rules(values, 0.25, [], {}) == {}


def test_the_card_reads_the_cone_and_a_transform_that_moves_no_neighbour() -> None:
    x = cone(n=200, seed=7)
    found = card(x, ENDS * 5 // 3, x)
    assert found["rows"] == 200 and found["mean_cosine"] == round(mean_cosine(x), 4)
    assert found["pair_quantiles"] == sorted(found["pair_quantiles"])
    assert 0 < found["top1_variance"] <= found["top8_variance"] <= 1
    assert found["halves_cosine"] > 0.9  # the shared component is in both halves
    assert found["neighbour_overlap"] == 1.0
    assert "neighbour_overlap" not in card(x, ENDS * 5 // 3)
