import dataclasses
import json
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import topology
from geometry import unit
from ig_analytics.profile import Profile
from topology import (
    COARSE,
    COSINE,
    config,
    fit_factor,
    fit_peers,
    grow,
    panel,
    profiles,
    related,
    run_arm,
    shape,
    trace,
)

PARITY = profiles("ig_graph", "parity")
LIVE = {p["name"]: p["config"] for p in json.loads(files("ig_graph").joinpath("live.json").read_text(encoding="utf-8"))}
DESIGN: dict[str, Any] = json.loads((Path(__file__).parent / "design.json").read_text(encoding="utf-8"))
ANALYTICS = Profile(**profiles("ig_analytics", DESIGN["analytics_profile"]))
NONE: dict[str, Any] = {"rho": None, "values": {}}
SNAPSHOT = ("centroids", "act_chunk", "act_concept", "act_weight")


def toy(later: int | None = None) -> dict[str, Any]:
    """Three batches of 40 unit rows in a narrow cone, twelve documents of ten rows, two of eight bridging anchors a
    row; with `later`, the rows past the first batch are drawn from that seed instead."""
    rng = np.random.default_rng(2)
    x = unit(5 * np.eye(16)[0] + rng.normal(size=(120, 16)))
    if later is not None:
        x[40:] = unit(5 * np.eye(16)[0] + np.random.default_rng(later).normal(size=(80, 16)))
    return {
        "x": x,
        "ends": np.array([40, 80, 120]),
        "documents": np.repeat(np.arange(12), 10),
        "mentions": np.array([[row, a] for row in range(120) for a in rng.choice(8, 2, replace=False)]),
        "anchors": np.array([[a, 1.0 + a / 10] for a in range(8)]),
    }


def small(**changes: Any) -> dict[str, Any]:
    toy_rule = DESIGN["rule"] | {"holdout_batches": 1}
    return (
        DESIGN
        | {"seeds": [42, 7], "curve": [1, 3], "target": {"concepts": 8, "related_pairs": 6}, "rule": toy_rule}
        | changes
    )


def quiet(line: dict[str, Any]) -> None:
    pass


def test_the_factor_scales_the_cosine_values_and_the_derived_values_come_after_it() -> None:
    plain = config(PARITY, {}, 0.5, 9, 3, NONE)
    assert {name: getattr(plain, name) for name in COSINE} == {
        name: round(1 - 0.5 * (1 - PARITY[name]), 6) for name in COSINE
    }
    assert (plain.mixture_ratio, plain.related_to_peer_count, plain.random_seed) == (0.8, 9, 3)
    derived = {"rho": 0.4, "values": {"soft_merge_low": 0.7, "mixture_ratio": 0.92}}
    moved = config(PARITY, {"profile": {"top_k_assign": 1}}, 0.5, 9, 3, derived)
    assert (moved.soft_merge_low, moved.mixture_ratio, moved.top_k_assign) == (0.7, 0.92, 1)
    assert moved.min_assign_threshold == plain.min_assign_threshold
    transferred = config(PARITY, {}, None, 9, 3, {"rho": 0.4, "values": dict.fromkeys(COSINE, 0.6)})
    assert {name: getattr(transferred, name) for name in COSINE} == dict.fromkeys(COSINE, 0.6)


def test_the_controls_rebuild_the_live_growth_profiles() -> None:
    for arm in (arm for arm in DESIGN["arms"] if "expect" in arm):
        live = LIVE[arm["vectors"]]
        built = dataclasses.asdict(config(PARITY, arm, arm["factor"], arm["peers"], live["random_seed"], NONE))
        assert built == {key: live[key] for key in built}, arm["name"]


def test_the_arms_name_known_keys_and_the_rule_names_the_panel_s_markers() -> None:
    keys = {"name", "family", "vectors", "factor", "peers", "expect", "centre", "mean_batches", "components"}
    for arm in DESIGN["arms"]:
        assert set(arm) <= keys | {"transfer", "rules", "profile"}, arm["name"]
        assert set(arm.get("rules", [])) <= {"tolerance", "step", "mixture", "soft_merge"}, arm["name"]
    assert {arm["name"] for arm in DESIGN["arms"]} >= {DESIGN["reference"]["arm"], DESIGN["rule"]["raw_arm"]}
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    growth = grow(toy()["x"], toy()["ends"], cfg)
    found = {*panel(growth.final, cfg, toy(), ANALYTICS), *trace(growth, toy()["x"], toy()["ends"], cfg)}
    assert {*DESIGN["rule"]["primary"], *DESIGN["rule"]["label_markers"], *DESIGN["candidates"]} <= found


def test_the_factor_is_the_count_nearest_the_target_on_the_coarse_then_the_fine_grid() -> None:
    def count(factor: float) -> dict[str, float]:  # falls as the factor rises; 500 concepts but no related pair at 0.87
        return {"factor": factor, "concepts": round(2000 * (1.5 - factor) ** 3), "related_pairs": int(factor != 0.87)}

    factor, grid = fit_factor(count, 500)  # 0.8 is the first coarse factor at 686; 0.88 gives 477, 0.86 gives 524
    fine = [round(0.8 + s / 100, 2) for s in range(1, 10)]
    assert [p["factor"] for p in grid] == [*COARSE[: COARSE.index(0.8) + 1], *fine]
    assert factor == 0.88


def test_a_tie_takes_the_larger_factor_and_a_top_already_over_the_target_has_no_fine_grid() -> None:
    assert fit_factor(lambda f: {"factor": f, "concepts": 400 if f > 1.25 else 600, "related_pairs": 1}, 500)[0] == 1.5
    assert fit_factor(lambda f: {"factor": f, "concepts": 900, "related_pairs": 1}, 500) == (
        1.5,
        [{"factor": 1.5, "concepts": 900, "related_pairs": 1}],
    )


def test_the_peers_give_the_related_pairs_nearest_the_target() -> None:
    centroids = toy()["x"][:60]
    cfg = config(PARITY, {}, 1.0, 7, 42, NONE)
    peers = fit_peers(centroids, cfg, 40)
    counts = {k: len(related(centroids, dataclasses.replace(cfg, related_to_peer_count=k))) for k in range(1, 61)}
    assert abs(counts[peers] - 40) == min(abs(c - 40) for c in counts.values())
    assert all(abs(counts[k] - 40) > abs(counts[peers] - 40) for k in range(1, peers))


def test_the_curve_is_taken_inside_the_one_pass_and_the_trace_reads_the_first_batch() -> None:
    data = toy()
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    growth = grow(data["x"], data["ends"], cfg, [1, 3])
    assert sorted(growth.shots) == [1, 3] and len(growth.shots[1].centroids) == growth.sizes[0]
    np.testing.assert_array_equal(growth.shots[3].act_chunk, growth.final.act_chunk)
    found = trace(growth, data["x"], data["ends"], cfg)
    assert found["first_concepts"] == growth.sizes[0] <= found["first_atoms"]  # the repair only merges or drops
    assert 0 < found["first_share"] <= 1 and 0 <= found["recruiting_share"] <= 1
    assert [b["orphans"] for b in found["batches"]][0] == 0 and len(found["batches"]) == 3  # a cold start takes all


def test_the_panel_holds_the_health_markers_and_the_agreement_with_the_documents() -> None:
    data = toy()
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    grown = grow(data["x"], data["ends"], cfg).final
    found = panel(grown, cfg, data, ANALYTICS)
    members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
    assert found["concepts"] == len(members) and found["memberships"] == members.sum() >= 120
    assert found["single_member_share"] == round(float(np.mean(members == 1)), 4)
    assert found["isolated_share"] == round(found["isolated_concepts"] / found["concepts"], 4)
    assert 0 < found["giant_share"] <= 1 and found["l2_cover95"] <= found["communities_l2"]
    assert -1 <= found["ami_documents"] <= 1
    without = {key: value for key, value in data.items() if key != "documents"}
    assert panel(grown, cfg, without, ANALYTICS)["ami_documents"] is None


def test_an_arm_runs_each_seed_on_its_chosen_values_and_reports_its_control() -> None:
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3, "expect": {"concepts": -1}}
    result, first = run_arm(arm, small(), toy(), toy(), quiet)
    assert [run["seed"] for run in result["runs"]] == [42, 7] and result["grid"] == []
    assert list(result["runs"][0]["curve"]) == ["1", "3"]
    final = result["runs"][0]["curve"]["3"]
    assert final["concepts"] == len(first.centroids)
    assert result["control"] == {"concepts": [-1, final["concepts"]]} and not result["control_passed"]
    assert result["config"]["random_seed"] == 42 and result["derived"] == NONE


def test_a_hold_out_fits_on_its_first_batches_only() -> None:
    design = small(seeds=[42])
    targets = {"concepts": 1, "related_pairs": 6}  # the fit's first point already reaches it: one growth to compare
    for arm in (
        {"name": "fitted", "vectors": "toy"},
        {"name": "moved", "vectors": "toy", "centre": True, "transfer": True, "rules": ["tolerance", "mixture"]},
    ):
        seen = [run_arm(arm, design, toy(later), toy(), quiet, targets)[0] for later in (None, 11)]
        for key in ("derived", "factor", "peers", "grid", "config"):
            assert seen[0][key] == seen[1][key], (arm["name"], key)
        assert seen[0]["runs"][0]["curve"]["3"] != seen[1]["runs"][0]["curve"]["3"]  # the growth itself saw them


def test_shape_reads_the_saved_graph_under_its_grid(tmp_path: Path) -> None:
    grid = {"peers": [2, 4], "floor_shift": [0.0], "lambda_ent": [0.5], "resolution_l1": [1.0], "resolution_l2": [0.5]}
    design = small(shape=grid)
    result, first = run_arm({"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}, design, toy(), toy(), quiet)
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    np.savez(tmp_path / "toy.npz", **toy())
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(first, key) for key in SNAPSHOT})
    points = shape(design, tmp_path, "toy")
    assert [p["peers"] for p in points] == [2, 4]
    assert points[0]["related_pairs"] <= points[1]["related_pairs"]  # mutual neighbours at 2 are mutual at 4
    assert points[0]["concepts"] == len(first.centroids)


def test_a_design_that_does_not_fit_the_vectors_batches_stops_before_any_growth() -> None:
    logged: list[dict[str, Any]] = []
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}
    for design in (small(curve=[1, 2]), small(rule=DESIGN["rule"] | {"holdout_batches": 3})):
        with pytest.raises(SystemExit, match="3 batches"):
            run_arm(arm, design, toy(), toy(), logged.append)
    assert logged == []


def test_a_run_refuses_to_start_without_the_image_s_numeric_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["topology.py", "run", "design.json", "."])
    monkeypatch.delenv("MKL_NUM_THREADS", raising=False)
    with pytest.raises(SystemExit) as stopped:
        topology.main()
    assert stopped.value.code == 2
