import dataclasses
import json
import math
import re
import sys
from collections import Counter
from importlib.resources import files
from pathlib import Path
from typing import Any

import geometry
import numpy as np
import pytest
import topology
import verdict
from entity_kernels import medians
from entity_layer import apart, cohesion, halves, held_out, layer, layers, merged, modularity, prefix
from geometry import unit
from ig_analytics import detect, health
from ig_analytics.profile import Profile
from ig_graph.snapshot import GraphSnapshot
from topology import (
    COARSE,
    COSINE,
    STACK_CAPS,
    caps_of,
    config,
    curve_of,
    cut,
    fit_factor,
    fit_peers,
    grow,
    panel,
    prepare,
    profiles,
    ranked,
    related,
    resolved,
    run_arm,
    same_as_stack,
    shape,
    sublinear,
    trace,
)

PARITY = profiles("ig_graph", "parity")
LIVE = {p["name"]: p["config"] for p in json.loads(files("ig_graph").joinpath("live.json").read_text(encoding="utf-8"))}
DESIGN: dict[str, Any] = json.loads((Path(__file__).parent / "design.json").read_text(encoding="utf-8"))
MULTI: dict[str, Any] = json.loads((Path(__file__).parent / "design-multilingual.json").read_text(encoding="utf-8"))
PATTERN = MULTI["labels"]["s360"]
ANALYTICS_ML = topology.analytics_of(MULTI, {})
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
    assert 1 / found["communities_l2"] <= found["l2_largest_share"] <= 1  # of the memberships, level 2's largest
    assert found["l2_resolution"] == ANALYTICS.resolution_l2  # no share to move it
    assert -1 <= found["ami_documents"] <= 1
    without = {key: value for key, value in data.items() if key != "documents"}
    assert panel(grown, cfg, without, ANALYTICS)["ami_documents"] is None


def test_an_arm_runs_each_seed_on_its_chosen_values_and_reports_its_control() -> None:
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3, "expect": {"concepts": -1}}
    result, grown = run_arm(arm, small(), toy(), toy(), quiet)
    assert [run["seed"] for run in result["runs"]] == [42, 7] == list(grown) and result["grid"] == []
    assert list(result["runs"][0]["curve"]) == ["1", "3"]
    final = result["runs"][0]["curve"]["3"]
    assert final["concepts"] == len(grown[42].final.centroids)
    assert result["runs"][1]["curve"]["3"]["concepts"] == len(grown[7].final.centroids)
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
    result, grown = run_arm({"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}, design, toy(), toy(), quiet)
    first = grown[42].final
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    np.savez(tmp_path / "toy.npz", **toy())
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(first, key) for key in SNAPSHOT})
    points = shape(design, tmp_path, "toy")
    assert [p["peers"] for p in points] == [2, 4]
    assert points[0]["related_pairs"] <= points[1]["related_pairs"]  # mutual neighbours at 2 are mutual at 4
    assert points[0]["concepts"] == len(first.centroids)


def test_shape_gives_a_point_s_analytics_values_to_the_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    design = small(shape={"resolution_l2": [0.25], "max_share_l2": [None, 0.5]})
    result, grown = run_arm({"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}, design, toy(), toy(), quiet)
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    np.savez(tmp_path / "toy.npz", **toy())
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(grown[42].final, key) for key in SNAPSHOT})
    seen: list[Profile] = []
    real = topology.panel

    def panel(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.append(args[3])
        return real(*args, **kwargs)

    monkeypatch.setattr(topology, "panel", panel)
    plain, bound = shape(design, tmp_path, "toy")
    assert [(p.resolution_l2, p.max_share_l2) for p in seen] == [(0.25, None), (0.25, 0.5)]
    assert bound["l2_largest_share"] <= plain["l2_largest_share"] and bound["max_share_l2"] == 0.5
    assert 0.25 == plain["l2_resolution"] <= bound["l2_resolution"] <= 1


def test_a_design_s_analytics_values_lie_over_the_profile_s_and_under_an_arm_s() -> None:
    values: dict[str, Any] = {"max_share_l2": None, "resolution_l2": 0.6}
    design = {"analytics_profile": "multilingual", "analytics": values}
    named = Profile(**profiles("ig_analytics", "multilingual"))
    assert topology.analytics_of(design, {}) == named.model_copy(update=values)
    assert topology.analytics_of(design, {"analytics": {"resolution_l2": 0.7}}).resolution_l2 == 0.7
    assert topology.analytics_of({"analytics_profile": "multilingual"}, {}) == named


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


def labelled() -> dict[str, Any]:
    """`toy` with titles in the pattern (two topics, two languages, three documents of each pair), each row's language
    group, and links of both layers: the toy's mentions and one of four names a row."""
    data = toy()
    titles = np.array([f"{i:02d}-t0{1 + i % 2}-{('en', 'uk')[(i // 2) % 2]}" for i in range(12)])
    names = np.random.default_rng(3).integers(8, 12, 120)
    links = [[row, a, 0] for row, a in data["mentions"].tolist()] + [[row, int(a), 1] for row, a in enumerate(names)]
    return data | {
        "titles": titles,
        "groups": np.array([t[-2:] for t in titles])[data["documents"]],
        "links": np.array(links),
    }


def multi(**changes: Any) -> dict[str, Any]:
    """The multilingual design on the toy: its rule, two seeds, the toy's sets."""
    sets = {"all": {"corpus": "s360"}, "one": {"corpus": "s360", "topics": ["t01"]}}
    sets |= {"en": {"corpus": "s360", "topics": ["t01", "t02"], "languages": ["en"]}}
    reference = MULTI["reference"] | {"arms": {"all": "ref"}}
    return MULTI | {"seeds": [42, 7], "sets": sets, "reference": reference} | changes


def test_a_batch_takes_whole_documents_while_its_total_stays_within_the_cap() -> None:
    documents = np.repeat([0, 1, 2, 3], [3, 4, 2, 5])
    assert cut(documents, 6).tolist() == [3, 9, 14]
    assert cut(documents, 2).tolist() == [3, 7, 9, 14]  # a document over the cap is a batch of its own
    assert cut(documents, 100).tolist() == [14]


def test_an_order_moves_whole_documents_and_the_links_follow_their_rows() -> None:
    data = labelled()
    data["scripts"] = np.char.add("S", data["documents"].astype(str))  # a row's script, as the export records it

    def runs(found: dict[str, Any]) -> list[int]:
        return list(dict.fromkeys(found["documents"].tolist()))

    interleaved = prepare(data, {"set": "all", "order": "interleaved", "batch_size": 25}, multi())
    assert runs(interleaved) == [0, 2, 1, 3, 4, 6, 5, 7, 8, 10, 9, 11]  # each topic and language in turn
    assert interleaved["ends"].tolist() == [20, 40, 60, 80, 100, 120]
    blocked = prepare(data, {"set": "all", "order": "blocked", "batch_size": 400}, multi())
    assert runs(blocked) == [0, 4, 8, 1, 5, 9, 2, 6, 10, 3, 7, 11] and blocked["ends"].tolist() == [120]
    for found in (interleaved, blocked):
        assert all(len(set(np.flatnonzero(found["documents"] == d).tolist())) == 10 for d in range(12))
        before = Counter((int(data["documents"][r]), e, k) for r, e, k in data["links"].tolist())
        after = Counter((int(found["documents"][r]), e, k) for r, e, k in found["links"].tolist())
        assert before == after
        np.testing.assert_array_equal(found["x"][found["documents"] == 3], data["x"][data["documents"] == 3])
        assert found["scripts"].tolist() == [f"S{d}" for d in found["documents"].tolist()]
    stack = prepare(data, {"set": "all"}, multi())
    np.testing.assert_array_equal(stack["x"], data["x"])
    assert stack["ends"].tolist() == [40, 80, 120] and stack["languages"][:10].tolist() == ["en"] * 10
    one = prepare(data, {"set": "one", "batch_size": 400}, multi())
    assert (
        set(one["topics"].tolist()) == {"t01"}
        and one["ends"].tolist() == [60]
        and "ends" not in prepare(data, {"set": "one"}, multi())
    )
    en = prepare(data, {"set": "en"}, multi())  # one language of two topics, without the stack's batches
    assert set(zip(en["topics"].tolist(), en["languages"].tolist(), strict=True)) == {("t01", "en"), ("t02", "en")}
    assert "ends" not in en
    with pytest.raises(SystemExit, match="needs a set"):
        prepare(data, {"order": "interleaved"}, multi())


def test_a_layer_is_recounted_by_the_status_rule_and_the_stack_s_caps_reproduce_the_stack() -> None:
    links = np.array([[0, 1], [1, 1], [0, 2], [1, 2], [2, 2], [5, 3]])
    kept, found = layer(links, 10, 2)  # entity 1 in 2 chunks bridges; 2 in 3 is a hub; 3 in 1 is a singleton
    assert found == {1: pytest.approx(math.log(1 + 10 / 2))} and kept.tolist() == [[0, 1], [1, 1]]
    data = labelled()
    mentions, anchors = layers(data, STACK_CAPS)["mention"]
    assert set(anchors) == set(range(8)) and len(mentions) == 240  # every toy anchor is in 2 to 50 chunks
    assert layers(data, (20, 100))["mention"][1] == {}  # each is in about 30: hubs under a cap of 20
    same_as_stack(data | {"anchors": np.array([[a, s] for a, s in anchors.items()])})
    with pytest.raises(SystemExit, match="differs"):
        same_as_stack(data)  # the toy's stored specificities are not the formula's
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    grown = grow(data["x"], data["ends"], cfg).final
    stored = toy() | {"anchors": np.array([[a, s] for a, s in anchors.items()])}
    assert panel(grown, cfg, stored, ANALYTICS) == panel(grown, cfg, {k: v for k, v in data.items()}, ANALYTICS)


def test_the_name_layer_adds_its_term_whatever_the_mention_weight() -> None:
    edges = [(0, 1, 1.0, 0.8, 0.2), (1, 2, 0.5, 0.5, 0.0)]
    names = [(0, 1, 0.3, 0.0, 0.3), (0, 2, 0.1, 0.0, 0.1)]
    assert merged(edges, names) == [
        (0, 1, pytest.approx(1.3), 0.8, pytest.approx(0.5)),
        (0, 2, 0.1, 0.0, 0.1),
        (1, 2, 0.5, 0.5, 0.0),
    ]
    data = prepare(labelled(), {"set": "all"}, multi())
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    grown = grow(data["x"], data["ends"], cfg).final
    zero = ANALYTICS.model_copy(update={"lambda_ent": 0.0})
    plain, named = panel(grown, cfg, data, zero), panel(grown, cfg, data, zero, STACK_CAPS, 0.25)
    assert plain["edges_entity"] == 0 and plain["cross_mention"] is None and plain["cross_name"] is None
    assert named["edges_entity"] > 0 and named["cross_name"] is not None
    for level in ("l1", "l2"):
        assert -1 <= named[f"ami_topic_{level}"] <= 1 and 0 < named[f"language_purity_{level}"] <= 1
    assert 0 <= named["language_mixing"] <= 0.5  # two languages: a majority holds at least half


def test_the_sublinear_cap_and_the_curve_s_quarters() -> None:
    assert [sublinear(b) for b in (400, 1000, 2000, 4000)] == [
        {"max_concept_count": 200, "dictionary_k_step": 20},
        {"max_concept_count": 316, "dictionary_k_step": 32},
        {"max_concept_count": 447, "dictionary_k_step": 45},
        {"max_concept_count": 500, "dictionary_k_step": 50},
    ]
    scaled = config(PARITY, {"batch_size": 1000, "cap": "sublinear"}, 1.0, 3, 42, NONE)
    assert (scaled.max_concept_count, scaled.dictionary_k_step) == (316, 32)
    assert curve_of(multi(), np.array([40, 80, 120])) == [1, 2, 3]
    assert curve_of(multi(), np.array([10, 20, 30, 40, 50, 60, 70, 80])) == [2, 4, 6, 8]


def test_a_run_alone_writes_its_times_beside_the_arm_s_snapshot_and_is_no_hold_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in topology.NUMERIC.items():
        monkeypatch.setenv(name, value)
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}
    design = small(seeds=[42], reference=DESIGN["reference"] | {"vectors": "toy", "arm": "toy"}, arms=[arm])
    (tmp_path / "design.json").write_text(json.dumps(design), encoding="utf-8")
    np.savez(tmp_path / "toy.npz", **toy())
    (tmp_path / "toy.snapshot.npz").write_bytes(b"the arm's own run's")
    run = ["topology.py", "run", str(tmp_path / "design.json"), str(tmp_path), "toy", "--alone"]
    monkeypatch.setattr(sys, "argv", run)
    assert topology.main() == 0
    assert json.loads((tmp_path / "toy.alone.json").read_text(encoding="utf-8"))["runs"][0]["seed"] == 42
    assert (tmp_path / "toy.snapshot.npz").read_bytes() == b"the arm's own run's"  # `shape` still reads that run
    monkeypatch.setattr(sys, "argv", [*run, "--holdout"])
    with pytest.raises(SystemExit) as stopped:
        topology.main()
    assert stopped.value.code == 2 and not (tmp_path / "toy.holdout.alone.json").exists()


def test_the_seed_gate_stops_an_arm_after_its_first_seed() -> None:
    arm = {"name": "toy", "set": "all", "batch_size": 40, "order": "interleaved", "factor": 1.0, "peers": 3}
    result, _ = run_arm(arm, multi(), labelled(), labelled(), quiet, stop=lambda found: True)
    assert len(result["runs"]) == 1 and result["gated"] and result["rows"] == 120
    assert {"x_cross", "s_topic"} <= set(result["card"]) and result["groups"] == {"agreement": 1.0, "ties": 0.0}
    assert result["runs"][0]["trace"]["epochs"] == 3 and result["runs"][0]["trace"]["first_seconds"] is not None
    full, _ = run_arm(arm, multi(), labelled(), labelled(), quiet, stop=lambda found: False)
    assert len(full["runs"]) == 2 and "gated" not in full


def test_a_hold_out_like_a_calibration_arm_takes_its_values_frozen(tmp_path: Path) -> None:
    calibration = {
        "name": "cal",
        "stage": "B2",
        "set": "one",
        "batch_size": 40,
        "order": "interleaved",
        "transfer": True,
    }
    frozen = dataclasses.asdict(config(PARITY, {}, 0.9, 5, 42, NONE))
    (tmp_path / "cal.json").write_text(json.dumps({"config": frozen}), encoding="utf-8")
    arm = resolved({"name": "val", "like": "cal", "set": "all"}, {"cal": calibration}, tmp_path)
    assert arm["set"] == "all" and arm["batch_size"] == 40 and arm["frozen"] == frozen and "stage" not in arm
    result, _ = run_arm(arm, multi(), labelled(), labelled(), quiet)
    assert result["config"] == frozen and result["peers"] == 5 and result["derived"] == NONE and result["grid"] == []
    assert result["runs"][1]["seed"] == 7  # only the seed moves


def test_shape_varies_the_supergraph_first_then_the_resolutions_on_its_best_points(tmp_path: Path) -> None:
    arm = {
        "name": "toy",
        "embedder": "toy",
        "set": "all",
        "batch_size": 40,
        "order": "interleaved",
        "factor": 1.0,
        "peers": 3,
    }
    grid: dict[str, Any] = {
        "step1": {"peers": [2, 3], "lambda_ent": [0, 0.5], "caps": [[50, 100], "sqrt"], "name_weight": [0, 0.25]},
        "best": {"count": 2, "ratio": 0, "isolated": 1.0},
        "step2": {"resolution_l1": [0.5, 1.0], "resolution_l2": [0.25, 0.5, 1.0]},
    }
    design = multi(shape=grid)
    result, grown = run_arm(arm, design, labelled(), labelled(), quiet)
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    np.savez(tmp_path / "s360-toy.npz", **labelled())
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(grown[42].final, key) for key in SNAPSHOT})
    points = shape(design, tmp_path, "toy")
    one, two = [p for p in points if p["step"] == 1], [p for p in points if p["step"] == 2]
    assert len(one) == 16 and len(two) == 2 * 3 and all(p["resolution_l2"] < p["resolution_l1"] for p in two)
    assert {tuple(p["caps"]) for p in one} == {(50, 100), (10, 20)}  # √120 is 10
    best = ranked(one, grid["best"])
    assert {(p["peers"], p["lambda_ent"]) for p in two} <= {(p["peers"], p["lambda_ent"]) for p in best}
    rule = design["rule"] | {"grouping": design["rule"]["grouping"] | {"l2_range": {"all": [1, 100]}}}
    verdict.pick_shape(points, result, design | {"rule": rule}, arm)  # a point holds every marker the rule reads


def test_the_best_points_of_a_shape_step_drop_a_grouping_by_language() -> None:
    points = [
        {"ami_topic_l1": 0.5, "ami_language_l1": 0.3, "isolated_share": 0.1},
        {"ami_topic_l1": 0.6, "ami_language_l1": 0.1, "isolated_share": 0.1},
        {"ami_topic_l1": 0.9, "ami_language_l1": 0.1, "isolated_share": 0.5},
        {"ami_topic_l1": 0.7, "ami_language_l1": 0.1, "isolated_share": 0.2},
    ]
    assert ranked(points, {"count": 3, "ratio": 2, "isolated": 0.2}) == [points[3], points[1]]


def test_the_multilingual_design_names_known_keys_sets_and_references() -> None:
    keys = {"name", "stage", "family", "embedder", "set", "factor", "peers", "batch_size", "order", "centre", "by"}
    keys |= {"means", "mean_rows", "transfer", "rules", "profile", "expect", "caps", "name_weight", "analytics"}
    keys |= {"cap", "like"}
    named = {arm["name"]: arm for arm in MULTI["arms"]}
    for given in MULTI["arms"]:
        arm = {k: v for k, v in named.get(given.get("like", ""), {}).items() if k != "name"} | given  # as resolved
        assert set(given) <= keys and arm["set"] in MULTI["sets"], arm["name"]
        assert arm.get("order", "stack") in ("stack", "interleaved", "blocked"), arm["name"]
        assert arm.get("family") in [*MULTI["rule"]["b1_order"], "control"], arm["name"]
        if arm.get("centre") == "static":
            assert arm["means"] == "cal" and arm["by"] in ("global", "script", "language"), arm["name"]
        if "factor" in arm:  # the live profiles, rebuilt as #206's controls are
            live = LIVE[arm["embedder"]]
            built = dataclasses.asdict(config(PARITY, arm, arm["factor"], arm["peers"], live["random_seed"], NONE))
            ruled = {"max_concept_count", "dictionary_k_step"} if arm.get("cap") else set()  # the cap rule's own
            assert {k: v for k, v in built.items() if k not in ruled} == {
                k: live[k] for k in built if k not in ruled
            }, arm["name"]
    names = {arm["name"] for arm in MULTI["arms"]}
    assert set(MULTI["reference"]["arms"].values()) <= names
    assert set(MULTI["rule"]["grouping"]["l2_range"]) == set(MULTI["reference"]["arms"])
    for topics in (MULTI["sets"]["cal"]["topics"], MULTI["sets"]["val"]["topics"]):
        assert all(re.fullmatch(PATTERN, f"01-{t}-uk") for t in topics)
    assert not set(MULTI["sets"]["cal"]["topics"]) & set(MULTI["sets"]["val"]["topics"])


ENTITY: dict[str, Any] = json.loads((Path(__file__).parent / "design-entity.json").read_text(encoding="utf-8"))
DOMAINS: dict[str, Any] = json.loads((Path(__file__).parent / "design-domains.json").read_text(encoding="utf-8"))
# the keys of the `multilingual` analytics profile the entity experiment ran under
RAN_UNDER = {"lambda_sem", "lambda_ent", "method", "hierarchy", "resolution_l1", "resolution_l2", "warm_start", "seed"}
RAN_UNDER |= {"lineage"}
PINNED = ("max_share_l2", "reference_concepts", "max_factor_l2", "entity_term")  # the keys gained after the run
RIGHT = {0: 0, 1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 1, 7: 1}  # the two entity-bound groups of `bound`
MIXED = {0: 0, 1: 0, 2: 1, 3: 1, 4: 0, 5: 0, 6: 1, 7: 1}


def hand(chunks: list[list[int]]) -> GraphSnapshot:
    """A graph whose concepts have the member chunks listed."""
    act_chunk = [chunk for members in chunks for chunk in members]
    act_concept = [concept for concept, members in enumerate(chunks) for _ in members]
    weights = np.ones(len(act_chunk))
    return GraphSnapshot(
        np.zeros((len(chunks), 2)), np.array(act_chunk), np.array(act_concept), weights, *[np.empty(0)] * 3
    )


def bound() -> tuple[GraphSnapshot, np.ndarray, dict[int, float]]:
    """Eight concepts of two chunks each; entities 0, 1, 4 and 5 bind concepts 0 to 3, entities 2, 3 and 6 concepts 4
    to 7, at chunk counts 2 to 8, so that each half holds entities of both groups."""
    spans = [(1, 2), (3, 3), (9, 4), (10, 5), (1, 6), (0, 7), (8, 8)]  # first chunk, chunk count
    links = np.array(
        [[row, entity] for entity, (start, count) in enumerate(spans) for row in range(start, start + count)]
    )
    return hand([[2 * u, 2 * u + 1] for u in range(8)]), links, dict.fromkeys(range(len(spans)), 1.0)


def test_the_halves_split_the_bridging_entities_evenly_by_chunk_count() -> None:
    links = np.array([[row, a] for a in range(10) for row in range(a + 2)])  # entity a in a + 2 chunks
    (one, first), (two, second) = halves(links, dict.fromkeys(range(10), 1.0))
    assert first.keys() | second.keys() == set(range(10)) and not first.keys() & second.keys()
    assert len(one) + len(two) == len(links) and set(one[:, 1].tolist()) == set(first)
    degree = Counter(links[:, 1].tolist())
    assert [sorted(degree[a] for a in half) for half in (first, second)] == [[2, 4, 6, 8, 10], [3, 5, 7, 9, 11]]


def test_a_held_out_half_scores_the_entity_bound_split_above_a_mixed_one() -> None:
    held = held_out(*bound())
    for scored in held.scored:
        assert modularity(scored, RIGHT) > max(0.0, modularity(scored, MIXED))
    assert modularity(health.graph(range(3), []), {0: 0, 1: 0, 2: 1}) == 0.0  # a graph without weight


def test_the_cross_chunk_term_drops_an_entity_shared_only_through_a_common_chunk() -> None:
    grown = hand([[0, 1], [0, 2]])  # chunk 0 is a member of both concepts
    assert apart(grown, np.array([[0, 9]]), {9: 1.0}) == []
    assert apart(grown, np.array([[0, 9], [1, 9], [2, 9]]), {9: 1.0}) == [(0, 1, 1.0)]  # min(|{1}|, |{2}|)
    assert held_out(grown, np.array([[0, 9], [1, 9], [2, 9]]), {9: 1.0}).terms[0] == [(0, 1, 2.0, 0.0, 2.0)]


def test_at_weight_zero_the_halves_read_the_map_and_at_a_weight_only_their_own_term(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grown, links, anchors = bound()
    held, concepts = held_out(grown, links, anchors), dict.fromkeys(range(8), 2)
    semantic = [(0, 1, 0.5, 0.5, 0.0), (4, 5, 0.5, 0.5, 0.0)]
    seen: list[list[Any]] = []

    def levels(nodes: Any, edges: list[Any], *rest: Any) -> tuple[dict[int, int], dict[int, int]]:
        seen.append(edges)
        return RIGHT, RIGHT

    monkeypatch.setattr(detect, "levels", levels)
    unweighted = ANALYTICS.model_copy(update={"lambda_ent": 0.0})
    found = cohesion(concepts, (semantic, []), (RIGHT, RIGHT), unweighted, held, ANALYTICS.resolution_l2)
    expected = np.mean([modularity(scored, RIGHT) for scored in held.scored])
    assert seen == [] and found["entity_cohesion_l1"] == found["entity_cohesion_l2"] == round(float(expected), 4)
    weighted = ANALYTICS.model_copy(update={"lambda_ent": 0.5})
    cohesion(concepts, (semantic, []), (MIXED, MIXED), weighted, held, ANALYTICS.resolution_l2)
    for edges, term in zip(seen, held.terms, strict=True):  # each half's detection sees its own term only
        assert {(lo, hi): e for lo, hi, _, _, e in edges if e} == {
            (lo, hi): pytest.approx(0.5 * w) for lo, hi, w, _, _ in term
        }


def test_the_panel_holds_the_entity_share_and_the_held_out_cohesion() -> None:
    data = prepare(labelled(), {"set": "all"}, multi())
    cfg = config(PARITY, {}, 1.0, 3, 42, NONE)
    grown = grow(data["x"], data["ends"], cfg).final
    zero, half = (panel(grown, cfg, data, ANALYTICS.model_copy(update={"lambda_ent": w})) for w in (0.0, 0.5))
    assert zero["entity_share"] == 0 and 0 < half["entity_share"] < 1
    names = ("entity_cohesion", "cross_chunk_cohesion")
    assert all(-0.5 <= found[f"{n}_{level}"] <= 1 for found in (zero, half) for n in names for level in ("l1", "l2"))
    held = held_out(grown, *layers(data, STACK_CAPS)["mention"])
    assert panel(grown, cfg, data, ANALYTICS, held=held) == half  # the halves computed once give the same panel
    empty = panel(grown, cfg, data, ANALYTICS.model_copy(update={"lambda_ent": 0.5}), entity=[])
    assert empty["entity_share"] == 0 and empty["ami_topic_l1"] == zero["ami_topic_l1"]  # a kernel that links nothing


def test_a_run_keeps_every_seed_s_graph_and_shape_reads_the_one_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in topology.NUMERIC.items():
        monkeypatch.setenv(name, value)
    arm = {"name": "toy", "vectors": "toy", "factor": 1.0, "peers": 3}
    grid = {"lambda_ent": [0.0], "resolution_l1": [1.0], "resolution_l2": [0.5]}
    design = small(reference=DESIGN["reference"] | {"vectors": "toy", "arm": "toy"}, arms=[arm], shape=grid)
    design["keep_curve"] = True
    (tmp_path / "design.json").write_text(json.dumps(design), encoding="utf-8")
    np.savez(tmp_path / "toy.npz", **toy())
    monkeypatch.setattr(sys, "argv", ["topology.py", "run", str(tmp_path / "design.json"), str(tmp_path), "toy"])
    assert topology.main() == 0
    result = json.loads((tmp_path / "toy.json").read_text(encoding="utf-8"))
    saved_as = {f"{stem}{tag}.snapshot.npz" for stem in ("toy", "toy.7") for tag in ("", ".b1", ".b3")}
    assert {path.name for path in tmp_path.glob("*.snapshot.npz")} == saved_as  # and each curve batch's
    for seed, run in zip((42, 7), result["runs"], strict=True):
        for tag, batch in (("", "3"), (".b1", "1"), (".b3", "3")):
            with np.load(tmp_path / f"{verdict.stem(design, 'toy', seed)}{tag}.snapshot.npz") as saved:
                assert len(saved["centroids"]) == run["curve"][batch]["concepts"]
    early = ["topology.py", "shape", str(tmp_path / "design.json"), str(tmp_path), "toy", "--seed", "7", "--batch", "1"]
    monkeypatch.setattr(sys, "argv", early)
    assert topology.main() == 0
    (point,) = json.loads((tmp_path / "toy.7.b1.shape.json").read_text(encoding="utf-8"))
    assert point["concepts"] == result["runs"][1]["curve"]["1"]["concepts"]  # the graph after batch 1, read again
    shown = ["topology.py", "shape", str(tmp_path / "design.json"), str(tmp_path), "toy", "--seed", "7"]
    monkeypatch.setattr(sys, "argv", shown)
    assert topology.main() == 0
    (point,) = json.loads((tmp_path / "toy.7.shape.json").read_text(encoding="utf-8"))
    assert (
        point["concepts"] == result["runs"][1]["curve"]["3"]["concepts"] and not (tmp_path / "toy.shape.json").exists()
    )
    made = json.loads((tmp_path / "toy.7.shape.provenance.json").read_text(encoding="utf-8"))
    assert made["design_sha256"] == result["provenance"]["design_sha256"]  # the grid names the design it ran


def test_the_entity_design_is_fixed_before_its_run() -> None:
    named, rule, grid = {arm["name"]: arm for arm in ENTITY["arms"]}, ENTITY["rule"]["entity"], ENTITY["shape"]
    assert set(grid) == set(verdict.KEYS) and grid["lambda_ent"][0] == 0
    assert all(r2 < r1 for r1 in grid["resolution_l1"] for r2 in grid["resolution_l2"])
    ran = topology.analytics_of(ENTITY, {})
    assert ran.model_dump(include=set(verdict.KEYS)) == rule["base"]  # the base is the product's profile
    # less PL-124's share bound, which came after the run; a key the profile gains is pinned in the design or named here
    assert ran.max_share_l2 is None and ENTITY["analytics"] == dict.fromkeys(PINNED, None)
    assert set(profiles("ig_analytics", ENTITY["analytics_profile"])) - set(ENTITY["analytics"]) == RAN_UNDER
    assert all(rule["base"][key] in grid[key] for key in verdict.KEYS)
    sources = {arm["name"]: arm for arm in MULTI["arms"]}
    for name in {*rule["screen"], *rule["decides"], *rule["guards"]}:
        arm = named[name]
        source = {k: v for k, v in named[arm["like"]].items() if k != "stage"}
        assert source == {k: v for k, v in sources[arm["like"]].items() if k != "stage"}, name  # #260's product arm
        assert source["analytics"] == rule["base"] and arm["set"] in ENTITY["rule"]["grouping"]["l2_range"], name
        chosen = ENTITY["sets"][arm["set"]]
        assert all(re.fullmatch(ENTITY["labels"][chosen["corpus"]], f"01-{t}-uk") for t in chosen["topics"]), name
    assert rule["screen"][0] in rule["decides"] and rule["screen"][1] in rule["guards"]
    assert set(ENTITY["sets"]["cal"]["topics"]) | set(ENTITY["sets"]["val"]["topics"]) < set(
        ENTITY["sets"]["l36"]["topics"]
    )


def test_the_domains_design_is_fixed_before_its_run() -> None:
    named, rule, grid = {arm["name"]: arm for arm in DOMAINS["arms"]}, DOMAINS["rule"]["domains"], DOMAINS["shape"]
    assert all(set(point) == set(grid) for point in (rule["base"], *rule["arms"]))
    assert all(point[key] in grid[key] for point in (rule["base"], *rule["arms"]) for key in grid)
    assert rule["base"] not in rule["arms"] and set(grid) <= set(Profile.model_fields)
    entity = {arm["name"]: arm for arm in ENTITY["arms"]}
    for name in rule["graphs"]:  # #272's graphs: the same arms, their level 2 without a share
        arm = named[name]
        assert arm == entity[name] and arm["set"] in DOMAINS["rule"]["grouping"]["l2_range"], name
        source, before = named[arm["like"]], entity[arm["like"]]
        assert source == before | {"analytics": before["analytics"] | {"max_share_l2": None}}, name
    for key in ("primary", "absolute", "grouping"):  # judged by #272's floors
        kept = {k: v for k, v in ENTITY["rule"][key].items() if k != "l2_range"}
        assert {k: v for k, v in DOMAINS["rule"][key].items() if k != "l2_range"} == kept


def scored(data: dict[str, Any]) -> dict[str, Any]:
    """`labelled` with a score in 0.3 to 1 on each mention link, none on a name link, and a label on each."""
    flags = data["links"][:, 2]
    scores = np.where(flags == 0, np.random.default_rng(4).uniform(0.3, 1.0, len(flags)).round(4), np.nan)
    return data | {
        "link_scores": scores,
        "link_labels": np.array([("person", "date")[i % 2] for i in range(len(flags))]),
    }


def test_the_links_scores_and_labels_follow_their_rows() -> None:
    data = scored(labelled())
    found = prepare(data, {"set": "all", "order": "blocked", "batch_size": 400}, multi())

    def keyed(rows: dict[str, Any]) -> Counter[tuple[Any, ...]]:
        columns = (rows["links"].tolist(), rows["link_scores"].tolist(), rows["link_labels"].tolist())
        return Counter(
            (int(rows["documents"][r]), e, k, str(s), label) for (r, e, k), s, label in zip(*columns, strict=True)
        )

    assert keyed(found) == keyed(data)


def test_a_static_arm_centres_on_a_profile_s_stored_means_or_on_its_own_first_rows(tmp_path: Path) -> None:
    stored = profiles("ig_graph", "qwen3-multilingual")["script_means"]
    means = topology.means_of(multi(), {"means": "profile:qwen3-multilingual"}, tmp_path)
    assert means["latin"].tolist() == stored["LATIN"] and means["cyrillic"].tolist() == stored["CYRILLIC"]
    np.testing.assert_allclose(means["global"], (means["latin"] + means["cyrillic"]) / 2)  # another script's
    np.savez(tmp_path / "s360-toy.npz", **labelled())
    arm = {"means": "all", "embedder": "toy", "order": "interleaved"}
    whole, first = (topology.means_of(multi(), arm | more, tmp_path) for more in ({}, {"mean_rows": 30}))
    rows = prepare(labelled(), {"set": "all", "order": "interleaved"}, multi())
    for found, n in ((whole, 120), (first, 30)):
        expected = geometry.static_means(rows["x"][:n], rows["groups"][:n])
        assert all(np.allclose(found[key], expected[key]) for key in expected)
    assert not np.allclose(whole["latin"], first["latin"])


def test_a_named_grid_scores_each_threshold_on_its_own_layer_and_adds_only_its_missing_points(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, value in topology.NUMERIC.items():
        monkeypatch.setenv(name, value)
    arm = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3}
    scaled = {"threshold": [0.6], "lambda_ent": [0], "caps": ["sqrt"]}
    design = multi(grids={"joint": {"threshold": [0.3, 0.6], "lambda_ent": [0, 0.5]}, "scaled": scaled})
    result, grown = run_arm(arm, design, scored(labelled()), scored(labelled()), quiet)
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    (tmp_path / "design.json").write_text(json.dumps(design), encoding="utf-8")
    np.savez(tmp_path / "s360-toy.npz", **scored(labelled()))
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(grown[42].final, key) for key in SNAPSHOT})
    calls: list[float] = []
    real = topology.panel

    def panel(*args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args[3].lambda_ent)
        return real(*args, **kwargs)

    monkeypatch.setattr(topology, "panel", panel)
    real_provenance = topology.provenance
    monkeypatch.setattr(topology, "provenance", lambda design: real_provenance(design) | {"modified": True})
    command = ["topology.py", "shape", str(tmp_path / "design.json"), str(tmp_path), "toy", "--grid", "joint"]
    monkeypatch.setattr(sys, "argv", [*command, "--where", "lambda_ent=0"])
    assert topology.main() == 0
    monkeypatch.setattr(topology, "provenance", lambda design: real_provenance(design) | {"modified": False})
    first = json.loads((tmp_path / "toy.joint.shape.json").read_text(encoding="utf-8"))
    assert [(p["threshold"], p["lambda_ent"]) for p in first] == [(0.3, 0), (0.6, 0)] and calls == [0, 0]
    low, high = first
    assert min(map(float, high["card"]["purity"])) >= 0.6 and min(map(float, low["card"]["purity"])) < 0.6
    assert "efficiency" not in low and "mean_path" not in low and "giant_share" in low  # the reach no rule reads
    assert low["concepts"] == result["runs"][0]["curve"]["3"]["concepts"]
    monkeypatch.setattr(sys, "argv", command)
    assert topology.main() == 0
    found = json.loads((tmp_path / "toy.joint.shape.json").read_text(encoding="utf-8"))
    assert found[:2] == first and len(found) == 4 and calls == [0, 0, 0.5, 0.5]  # the points there are kept
    stored = json.loads((tmp_path / "toy.joint.shape.provenance.json").read_text(encoding="utf-8"))
    assert stored["modified"]  # points added from a modified tree keep the mark
    # each threshold reads its own layer and halves, as a grid of that threshold alone does; and a point scored on
    # another threshold's halves, at weight 0, where the map reads no threshold, scores as that threshold's point
    by = {(p["threshold"], p["lambda_ent"]): p for p in found}
    cohesive = ["entity_cohesion_l1", "entity_cohesion_l2"]
    alone = shape(design, tmp_path, "toy", None, {"threshold": [0.6], "lambda_ent": [0.5]})[0]
    assert [alone[k] for k in cohesive] == [by[0.6, 0.5][k] for k in cohesive]
    held = shape(design, tmp_path, "toy", None, {"threshold": [0.6], "lambda_ent": [0], "held_threshold": [0.3]})[0]
    assert [held[k] for k in cohesive] == [by[0.3, 0][k] for k in cohesive] != [by[0.6, 0][k] for k in cohesive]
    monkeypatch.setattr(sys, "argv", [*command[:-1], "scaled"])
    before = len(calls)
    assert topology.main() == 0 and topology.main() == 0
    capped = json.loads((tmp_path / "toy.scaled.shape.json").read_text(encoding="utf-8"))
    assert [p["caps"] for p in capped] == [[10, 20]] and len(calls) == before + 1  # a cap named by its rule is there
    (tmp_path / "design.json").write_text(json.dumps(design | {"seeds": [42]}), encoding="utf-8")
    with pytest.raises(SystemExit, match="another design"):
        topology.main()


def test_topic_by_topic_and_a_cut_after_some_batches() -> None:
    data = labelled()

    def runs(found: dict[str, Any]) -> list[int]:
        return list(dict.fromkeys(found["documents"].tolist()))

    by_topic = prepare(data, {"set": "all", "order": "topics", "batch_size": 25}, multi())
    assert runs(by_topic) == [0, 2, 4, 6, 8, 10, 1, 3, 5, 7, 9, 11]  # a topic's documents, its languages in turn
    arm = {"set": "all", "order": "interleaved", "batch_size": 25}
    cut_off, whole = prepare(data, arm | {"batches": 2}, multi()), prepare(data, arm, multi())
    assert cut_off["ends"].tolist() == [20, 40] and cut_off["x"].tolist() == whole["x"][:40].tolist()
    assert cut_off["links"].tolist() == prefix(whole, 40)["links"].tolist()


def test_an_early_batch_s_panel_counts_the_entities_of_the_rows_grown_so_far() -> None:
    arm = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3}
    design = multi(curve=[1, 3])
    full, _ = run_arm(arm, design, scored(labelled()), scored(labelled()), quiet)
    alone, _ = run_arm(arm | {"batches": 1}, multi(curve=[1]), scored(labelled()), scored(labelled()), quiet)
    for first, own in zip(full["runs"], alone["runs"], strict=True):
        assert first["curve"]["1"] == own["curve"]["1"]  # every marker, the entity layer's included


def test_script_means_fitted_on_a_set_s_first_rows_and_drawn_towards_the_profile_s() -> None:
    x = np.arange(24, dtype=np.float64).reshape(8, 3)
    scripts = np.array(["LATIN", "CYRILLIC", "LATIN", "", "LATIN", "CYRILLIC", "LATIN", "GREEK"])
    prior = {"latin": np.zeros(3), "cyrillic": np.ones(3)}
    found = geometry.fitted(x, scripts, prior, 3, 0)
    np.testing.assert_allclose(found["latin"], x[[0, 2, 4]].mean(axis=0))  # its first three of four
    assert found["cyrillic"] is prior["cyrillic"] and "greek" not in found  # under the count: the profile's or none
    shrunk = geometry.fitted(x, scripts, prior, 3, 3)
    np.testing.assert_allclose(shrunk["latin"], x[[0, 2, 4]].mean(axis=0) / 2)  # half its own, half the prior's
    whole = geometry.fitted(x, scripts, prior, None, 0)
    np.testing.assert_allclose(whole["cyrillic"], x[[1, 5]].mean(axis=0))
    np.testing.assert_allclose(whole["greek"], x[7])  # all of a script's rows, one row is enough
    lengths = geometry.residual(x, scripts)  # what centring leaves of each script's mean
    assert set(lengths) == {"LATIN", "CYRILLIC", "GREEK"} and lengths["GREEK"] == round(float(np.linalg.norm(x[7])), 4)


def test_a_static_arm_may_refit_its_profile_s_means_on_its_own_rows(tmp_path: Path) -> None:
    data = labelled()
    data["scripts"] = np.where(np.arange(120) % 3 == 0, "CYRILLIC", "LATIN")
    np.savez(tmp_path / "s360-toy.npz", **data)
    arm = {"means": "profile:qwen3-multilingual", "embedder": "toy", "set": "all", "order": "interleaved"}
    found = topology.means_of(multi(), arm | {"refit": {"rows": 30, "shrink": 0}}, tmp_path)
    rows = prepare(data, arm, multi())
    stored = {k.lower(): np.array(v) for k, v in profiles("ig_graph", "qwen3-multilingual")["script_means"].items()}
    expected = geometry.fitted(rows["x"], rows["scripts"], stored, 30, 0)
    assert all(np.allclose(found[key], expected[key]) for key in expected)
    np.testing.assert_allclose(found["global"], (found["latin"] + found["cyrillic"]) / 2)


def test_a_grid_point_reads_its_map_at_each_detection_seed_its_grain_its_cell_and_its_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    arm = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3}
    design = multi(detections=[42, 7, 1234])
    result, grown = run_arm(arm, design, scored(labelled()), scored(labelled()), quiet)
    (tmp_path / "toy.json").write_text(json.dumps(result), encoding="utf-8")
    np.savez(tmp_path / "s360-toy.npz", **scored(labelled()))
    np.savez(tmp_path / "toy.snapshot.npz", **{key: getattr(grown[42].final, key) for key in SNAPSHOT})
    seen: list[Profile] = []
    real_panel, resolutions, real_leiden = topology.panel, [], detect.leiden

    def panel(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.append(args[3])
        return real_panel(*args, **kwargs)

    def leiden(starts: Any, edges: Any, resolution: float, seed: int) -> list[int]:
        resolutions.append(resolution)
        return real_leiden(starts, edges, resolution, seed)

    monkeypatch.setattr(topology, "panel", panel)
    monkeypatch.setattr(detect, "leiden", leiden)
    base: dict[str, list[Any]] = {"threshold": [0.3], "lambda_ent": [0]}
    singles = [shape(design, tmp_path, "toy", None, base | {"seed": [s]})[0] for s in (42, 7, 1234)]
    (pooled,) = shape(design, tmp_path, "toy", None, base)
    assert [p.seed for p in seen] == [42, 7, 1234] * 2  # a seed named is one detection; else the design's
    assert pooled == {k: v for k, v in medians(singles).items() if k != "seed"}  # each number their median
    plain, size = singles[1], len(grown[42].final.centroids)
    (level,) = shape(design, tmp_path, "toy", None, base | {"seed": [7], "grain": [0], "k0": [size]})
    assert level == plain | {"grain": 0, "k0": size}  # a factor of 1 is the product's detection
    resolutions.clear()
    shape(design, tmp_path, "toy", None, base | {"seed": [7], "grain": [1], "k0": [size / 4]})
    assert resolutions[0] == 4 * ANALYTICS_ML.resolution_l1  # the factor, (K / K0)^p, on every resolution
    resolutions.clear()
    shape(design, tmp_path, "toy", None, base | {"seed": [7], "grain": [1], "k0": [4 * size]})
    assert resolutions[0] == ANALYTICS_ML.resolution_l1  # never coarser than the profile
    seen.clear()
    rooted: dict[str, list[Any]] = {"seed": [7], "max_share_l2": [0.5], "share_rule": ["root"], "k0": [size / 4]}
    shape(design, tmp_path, "toy", None, base | rooted)
    assert seen[0].max_share_l2 == 0.25  # 0.5·√(K0/K)
    (cell,) = shape(design, tmp_path, "toy", None, base | {"seed": [7], "cell": ["lift-mutual"], "eta": [0.5]})
    assert cell["rho"] > 0 and cell["lambda_ent"] == pytest.approx(0.5 * cell["rho"]) and cell["entity_share"] > 0
    assert cell["caps"] == [120, 240]  # lift's: no cap within the rows
    (today,) = shape(design, tmp_path, "toy", None, base | {"seed": [7], "cell": ["today-dense"], "eta": [0]})
    unchanged = {k: v for k, v in today.items() if k not in ("cell", "eta", "rho", "reach", "lambda_ent")}
    assert unchanged | {"lambda_ent": 0} == plain and today["lambda_ent"] == 0  # the product's path at weight 0
    dated, undated = shape(design, tmp_path, "toy", None, base | {"seed": [7], "drop": [[], ["date"]]})
    assert "date" in dated["card"]["labels"] and "date" not in undated["card"]["labels"]
    (screen,) = shape(design, tmp_path, "toy", None, base | {"cell": ["cosine-dense"], "screen": [True]})
    assert 0 < screen["reach"] <= 1 and "communities_l1" not in screen  # read without detection
    pinned: dict[str, list[Any]] = base | {"cell": ["lift-dense"], "caps": [[10, 20]], "screen": [True]}
    assert shape(design, tmp_path, "toy", None, pinned)[0]["caps"] == [10, 20]  # a cap named over the kernel's
    (unset,) = shape(design, tmp_path, "toy", None, base | {"seed": [7], "grain": [1], "k0": [None]})
    assert unset == plain | {"grain": 1, "k0": None}  # a k0 not filled in yet: no factor


def test_the_caps_follow_the_corpus_at_its_root_or_twice_it_and_no_batch_size_keeps_the_stack_s_batches() -> None:
    assert [caps_of(spec, 120) for spec in ("sqrt", "2sqrt", [50, 100])] == [(10, 20), (20, 40), (50, 100)]
    data = labelled()
    assert prepare(data, {"set": "all", "batch_size": None}, multi())["ends"].tolist() == [40, 80, 120]
