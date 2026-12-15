import json
from importlib.resources import files
from pathlib import Path

import numpy as np
import pytest
from ig_graph import engine
from topology import (
    COARSE,
    COSINE,
    config,
    fit_factor,
    fit_peers,
    mean_cosine,
    related,
    run_arm,
    table,
    transform,
    unit,
)

PARITY = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))[0]["config"]
LIVE = {p["name"]: p["config"] for p in json.loads(files("ig_graph").joinpath("live.json").read_text(encoding="utf-8"))}
DESIGN = json.loads((Path(__file__).parent / "design.json").read_text(encoding="utf-8"))


def shared(n: int = 120, dim: int = 16, seed: int = 0) -> np.ndarray:
    """Unit rows that share one large component, as a model whose vectors sit in a narrow cone."""
    rng = np.random.default_rng(seed)
    return unit(5 * np.eye(dim)[0] + rng.normal(size=(n, dim)))


def test_the_rows_are_kept_without_centring_and_lose_their_shared_component_with_it() -> None:
    x, ends = shared(), np.array([40, 80, 120])
    assert transform(x, ends, {}) is x
    centred = transform(x, ends, {"centre": True})
    assert mean_cosine(x) > 0.5 > 0.05 > abs(mean_cosine(centred))
    np.testing.assert_allclose(np.linalg.norm(centred, axis=1), 1, rtol=1e-6)


def test_a_frozen_mean_comes_from_the_first_batches_only() -> None:
    x, ends = shared(), np.array([40, 80, 120])
    frozen = transform(x, ends, {"centre": True, "mean_batches": 1})
    np.testing.assert_allclose(frozen, unit(x.astype(np.float64) - x[:40].astype(np.float64).mean(axis=0)), atol=1e-6)
    assert not np.allclose(frozen, transform(x, ends, {"centre": True}))


def test_the_top_components_are_removed_after_the_mean() -> None:
    x, ends = shared(), np.array([40, 80, 120])
    sample = x.astype(np.float64) - x.astype(np.float64).mean(axis=0)
    top = np.linalg.svd(sample, full_matrices=False)[2][:2]
    assert np.abs(transform(x, ends, {"centre": True, "components": 2}) @ top.T).max() < 1e-5


def test_the_mean_cosine_is_the_mean_over_distinct_pairs() -> None:
    x = shared(n=30)
    sims = x.astype(np.float64) @ x.T.astype(np.float64)
    assert mean_cosine(x) == pytest.approx(sims[~np.eye(30, dtype=bool)].mean(), abs=1e-6)


def test_the_factor_scales_the_cosine_values_and_the_mixture_only_when_asked() -> None:
    plain = config(PARITY, {}, 0.5, 9, 3)
    assert {name: getattr(plain, name) for name in COSINE} == {
        name: round(1 - 0.5 * (1 - PARITY[name]), 6) for name in COSINE
    }
    assert (plain.mixture_ratio, plain.related_to_peer_count, plain.random_seed) == (0.8, 9, 3)
    assert config(PARITY, {"scale_mixture": True}, 0.5, 9, 3).mixture_ratio == 0.9
    assert config(PARITY, {"profile": {"top_k_assign": 1}}, 0.5, 9, 3).top_k_assign == 1


def test_the_controls_rebuild_the_live_growth_profiles() -> None:
    controls = {arm["name"]: arm for arm in DESIGN["arms"] if "expect" in arm}
    for name, arm in controls.items():
        live = LIVE[arm["vectors"]]
        built = config(PARITY, arm, arm["factor"], arm["peers"], live["random_seed"])
        assert vars(built) == {key: value for key, value in live.items() if key in vars(built)}, name


def test_the_factor_is_the_count_nearest_the_target_on_the_coarse_then_the_fine_grid() -> None:
    def count(factor: float) -> dict[str, float]:  # falls as the factor rises; 500 concepts but no related pair at 0.87
        return {"factor": factor, "concepts": round(2000 * (1.5 - factor) ** 3), "related_pairs": int(factor != 0.87)}

    factor, grid = fit_factor(count, 500)  # 0.8 is the first coarse factor at 686; 0.88 gives 477, 0.86 gives 524
    assert [p["factor"] for p in grid] == [
        *COARSE[: COARSE.index(0.8) + 1],
        *(round(0.8 + s / 100, 2) for s in range(1, 10)),
    ]
    assert factor == 0.88


def test_a_tie_takes_the_larger_factor_and_a_top_already_over_the_target_has_no_fine_grid() -> None:
    assert fit_factor(lambda f: {"factor": f, "concepts": 400 if f > 1.25 else 600, "related_pairs": 1}, 500)[0] == 1.5
    assert fit_factor(lambda f: {"factor": f, "concepts": 900, "related_pairs": 1}, 500) == (
        1.5,
        [{"factor": 1.5, "concepts": 900, "related_pairs": 1}],
    )


def test_the_peers_give_the_related_pairs_nearest_the_target() -> None:
    centroids = shared(n=60, seed=1)
    cfg = config(PARITY, {}, 1.0, 7, 42)
    peers = fit_peers(centroids, cfg, 40)
    counts = {
        k: len(related(centroids, engine.EngineConfig(**vars(cfg) | {"related_to_peer_count": k})))
        for k in range(1, 61)
    }
    assert abs(counts[peers] - 40) == min(abs(c - 40) for c in counts.values())
    assert all(abs(counts[k] - 40) > abs(counts[peers] - 40) for k in range(1, peers))


def test_an_arm_reports_the_stack_s_markers_at_each_seed_and_its_control(tmp_path: Path) -> None:
    rng = np.random.default_rng(2)
    data = {
        "x": shared(),
        "ends": np.array([40, 80, 120]),
        "mentions": np.array([[row, anchor] for row in range(120) for anchor in rng.choice(8, 2, replace=False)]),
        "anchors": np.array([[anchor, 1.0 + anchor / 10] for anchor in range(8)]),
    }
    design = DESIGN | {"seeds": [42, 7]}
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3, "expect": {"concepts": -1}}
    result = run_arm(arm, design, data, lambda line: None)
    chosen = result["chosen"]
    assert chosen["memberships"] >= 120  # every row keeps a home concept
    assert chosen["isolated_share"] == round(chosen["isolated_concepts"] / chosen["concepts"], 4)
    assert [run["seed"] for run in result["seeds"]] == [7]
    assert result["control"] == {"concepts": [-1, chosen["concepts"]]} and not result["control_passed"]
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    assert table([result]).splitlines()[2].startswith("| toy | ")
