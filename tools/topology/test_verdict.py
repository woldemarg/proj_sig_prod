import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from ig_analytics.profile import Profile
from ig_graph import engine
from ig_graph.latent import EXACT
from verdict import (
    adopt,
    bounds,
    decide,
    decide_domains,
    decide_entity,
    decide_multilingual,
    emit_profiles,
    gain,
    holds,
    judge,
    pick_b1,
    pick_b2,
    pick_entity,
    pick_shape,
    ready,
    scores,
    screen,
    stem,
    table,
)

DESIGN = json.loads((Path(__file__).parent / "design.json").read_text(encoding="utf-8"))
CONTROL: dict[
    str, list[Any]
] = {  # three seeds of a control; the isolated shares and the L2 counts are the Qwen3 control's
    "concepts": [500, 510, 495],
    "latent_isolated_share": [0.10, 0.12, 0.11],
    "isolated_share": [0.124, 0.1646, 0.1347],
    "single_member_share": [0.20, 0.22, 0.21],
    "top10_share": [0.50, 0.4768, 0.4618],
    "giant_share": [0.80, 0.82, 0.81],
    "communities_l2": [81, 93, 85],
    "l1_l2_ratio": [1.06, 1.03, 1.07],
    "ami_documents": [0.30, 0.32, 0.31],
}
RAW = CONTROL | {
    "latent_isolated_share": [0.40, 0.42, 0.41],
    "isolated_share": [0.276, 0.304, 0.3043],
    "single_member_share": [0.40, 0.42, 0.41],
    "giant_share": [0.40, 0.42, 0.41],
    "communities_l2": [169, 175, 171],
}
HEALTHY = CONTROL | {
    "latent_isolated_share": [0.04, 0.05, 0.03],
    "isolated_share": [0.04, 0.05, 0.03],
    "single_member_share": [0.10, 0.12, 0.11],
    "top10_share": [0.25, 0.28, 0.27],
    "giant_share": [0.95, 0.94, 0.96],
    "communities_l2": [30, 31, 29],
    "l1_l2_ratio": [2.0, 2.1, 1.9],
}


def result(markers: dict[str, list[Any]]) -> dict[str, Any]:
    early = dict.fromkeys(markers)  # only the panel after the last batch is judged
    runs = [
        {"seed": s, "curve": {"14": early, "27": {m: v[i] for m, v in markers.items()}}}
        for i, s in enumerate([42, 7, 1234])
    ]
    return {"runs": runs, "derived": {"rho": 0.4328}, "factor": 0.33, "peers": 21}


def test_the_bounds_come_from_the_control_s_seeds_one_sided_towards_health() -> None:
    found = bounds(result(CONTROL), DESIGN["rule"])
    assert found["isolated_share"] == (-math.inf, 0.2052)  # 0.1646 plus its seed range 0.0406
    assert found["communities_l2"] == (10, 105)  # 93 plus its seed range 12
    assert found["latent_isolated_share"] == (-math.inf, 0.15)  # the range 0.02 is below epsilon 0.03
    assert found["giant_share"] == (0.77, math.inf)


def test_a_healthier_arm_holds_and_a_more_fragmented_one_does_not() -> None:
    healthy = judge(result(HEALTHY), result(CONTROL), result(RAW), DESIGN)
    assert healthy["verdict"] and all(healthy["holds"].values()) and healthy["reduces"]
    worse = judge(result(HEALTHY | {"isolated_share": [0.04, 0.25, 0.03]}), result(CONTROL), None, DESIGN)
    assert not worse["verdict"] and not worse["holds"]["isolated_share"] and worse["reduces"] is None
    assert not judge(result(RAW), result(CONTROL), result(RAW), DESIGN)["verdict"]
    assert not judge(result(HEALTHY | {"communities_l2": [9, 30, 30]}), result(CONTROL), None, DESIGN)["verdict"]


def test_each_guard_stops_the_verdict() -> None:
    oversized = judge(result(HEALTHY | {"concepts": [500, 701, 500]}), result(CONTROL), None, DESIGN)
    assert oversized["guards"] == {"concepts": False, "documents": True} and not oversized["verdict"]
    assert judge(result(HEALTHY | {"concepts": [300, 700, 500]}), result(CONTROL), None, DESIGN)["verdict"]
    scattered = judge(result(HEALTHY | {"ami_documents": [0.30, 0.24, 0.31]}), result(CONTROL), None, DESIGN)
    assert scattered["guards"]["documents"] is False and not scattered["verdict"]  # 0.30 less the margin 0.05
    assert judge(result(HEALTHY | {"ami_documents": [0.30, 0.26, 0.31]}), result(CONTROL), None, DESIGN)["verdict"]
    unknown = judge(result(HEALTHY | {"ami_documents": [None] * 3}), result(CONTROL), None, DESIGN)
    assert unknown["guards"]["documents"] is None and unknown["verdict"] is None
    worse = judge(result(RAW | {"ami_documents": [None] * 3}), result(CONTROL), None, DESIGN)
    assert worse["verdict"] is False  # a failed bound decides, whatever the unknown guard


def test_the_label_asks_for_half_the_gap_at_the_arm_s_worst_seed() -> None:
    # the latent isolated share: raw's best seed 0.40 less half the gap between the medians (0.41 - 0.11) / 2
    near = HEALTHY | {"latent_isolated_share": [0.04, 0.25, 0.03]}
    assert judge(result(near), result(CONTROL), result(RAW), DESIGN)["reduces"]
    short = HEALTHY | {"latent_isolated_share": [0.04, 0.26, 0.03]}
    assert not judge(result(short), result(CONTROL), result(RAW), DESIGN)["reduces"]


def test_the_candidate_bounds_are_scored_at_the_worst_seed() -> None:
    traced = result(HEALTHY)
    for run, share in zip(traced["runs"], [0.5, 0.45, 0.6], strict=True):
        run["trace"] = {"recruiting_share": share, "batches": []}
    assert scores(traced, DESIGN["candidates"]) == dict.fromkeys(DESIGN["candidates"], True)
    assert scores(result(HEALTHY), DESIGN["candidates"]) == dict.fromkeys(
        set(DESIGN["candidates"]) - {"recruiting_share"}, True
    )
    found = scores(result(CONTROL), DESIGN["candidates"])
    assert not found["top10_share"] and not found["l1_l2_ratio"] and found["isolated_share"]
    assert "ami_documents" not in scores(result(CONTROL | {"ami_documents": [None] * 3}), DESIGN["candidates"])


def test_the_cheapest_adoptable_family_wins_a_tie_to_the_higher_agreement() -> None:
    arms = [{"name": n, "family": f} for n, f in (("v", "V"), ("p1", "P"), ("p2", "P"), ("p3", "P"), ("c", "check"))]
    design = DESIGN | {"arms": arms}
    results = {
        "v": result(HEALTHY),
        "p1": result(HEALTHY),
        "p2": result(HEALTHY | {"ami_documents": [0.3, 0.3, 0.3]}),
        "p3": result(HEALTHY | {"ami_documents": [0.4, 0.4, 0.4]}),
        "c": result(HEALTHY),
    }
    passed = {"verdict": True}
    judged = {name: passed for name in results} | {f"{n}.holdout": passed for n in ("v", "p2", "p3", "c")}
    assert adopt(design, judged, results) == "p3"  # p1 has no hold-out
    assert adopt(design, judged | {"p3.holdout": {"verdict": False}}, results) == "p2"
    no_p = {name: value for name, value in judged.items() if not name.startswith("p")}
    assert adopt(design, no_p, results) == "v"
    assert adopt(design, {"c": passed, "c.holdout": passed}, results) is None  # a check is never adopted


def test_the_decision_shows_open_bounds_as_none_and_the_table_a_row_an_arm() -> None:
    design = DESIGN | {
        "arms": [{"name": "control-qwen3"}, {"name": "raw", "family": "P"}, {"name": "x", "family": "V"}]
    }
    results = {"control-qwen3": result(CONTROL), "raw": result(RAW), "x": result(HEALTHY), "x.holdout": result(HEALTHY)}
    decided = decide(design, results)
    assert decided["bounds"]["isolated_share"] == [None, 0.2052] and decided["adopted"] == "x"
    assert decided["arms"]["control-qwen3"]["verdict"] and not decided["arms"]["raw"]["verdict"]
    rows = table(design, results, decided).splitlines()
    assert len(rows) == 5 and rows[4].startswith("| x | V | 0.4328 | 0.33 | 21 | 0.03–0.05 |")
    assert rows[4].endswith("| yes | yes | yes |") and rows[2].startswith("| control-qwen3 | control |")


def test_no_verdict_is_given_while_a_control_differs_from_the_stack() -> None:
    design = DESIGN | {"arms": [{"name": "control-qwen3"}, {"name": "x", "family": "V"}]}
    passed = result(CONTROL) | {"control_passed": True}
    assert decide(design, {"control-qwen3": passed, "x": result(HEALTHY)})["arms"]["x"]["verdict"]
    with pytest.raises(SystemExit, match="control-qwen3"):
        decide(design, {"control-qwen3": passed | {"control_passed": False}, "x": result(HEALTHY)})


MULTI: dict[str, Any] = json.loads((Path(__file__).parent / "design-multilingual.json").read_text(encoding="utf-8"))
TOPICAL = {  # one seed of a multilingual-ready arm: healthy, by topic at both levels, quick batches
    "latent_isolated_share": 0.05,
    "isolated_share": 0.08,
    "single_member_share": 0.12,
    "top10_share": 0.25,
    "giant_share": 0.85,
    "l1_l2_ratio": 3.0,
    "communities_l2": 12,
    "concepts": 300,
    "ami_topic_l1": 0.60,
    "ami_language_l1": 0.10,
    "ami_topic_l2": 0.50,
    "ami_language_l2": 0.10,
    "first_seconds": 40,
    "later_p95_seconds": 10,
}
CAL = {"name": "arm", "set": "cal", "batch_size": 1000}


def seeds(**changes: Any) -> dict[str, Any]:
    """Three seeds of `TOPICAL`, a change per marker the same at every seed or a list of one a seed."""
    return {
        "runs": [
            {"curve": {"1": TOPICAL | {k: v[i] if isinstance(v, list) else v for k, v in changes.items()}}}
            for i in range(3)
        ]
    }


REFERENCE = seeds(giant_share=[0.80, 0.82, 0.81], isolated_share=[0.10, 0.12, 0.11], ami_topic_l1=[0.55, 0.60, 0.58])


def test_a_topic_map_is_ready_and_a_language_map_is_not() -> None:
    assert ready(seeds(), REFERENCE, MULTI, CAL)["verdict"]
    by_language = ready(seeds(ami_language_l1=[0.1, 0.1, 0.4]), REFERENCE, MULTI, CAL)
    assert by_language["grouping"]["l1"] is False and by_language["verdict"] is False


def test_level_two_needs_its_topic_floor_and_the_set_s_range() -> None:
    weak = ready(seeds(ami_topic_l2=0.2, ami_language_l2=0.05), REFERENCE, MULTI, CAL)
    assert weak["grouping"] == {"l1": True, "l2": False, "l2_range": True}
    assert not ready(seeds(communities_l2=[12, 12, 30]), REFERENCE, MULTI, CAL)["grouping"]["l2_range"]
    assert not ready(seeds(communities_l2=2), REFERENCE, MULTI, CAL)["grouping"]["l2_range"]  # CAL's floor is 3
    assert ready(seeds(communities_l2=2), REFERENCE, MULTI, CAL | {"set": "val"})["grouping"]["l2_range"]


def test_an_absolute_floor_fails_even_where_the_reference_is_worse() -> None:
    worse = seeds(giant_share=[0.50, 0.52, 0.51], l1_l2_ratio=1.1)
    judged = ready(seeds(giant_share=0.60, l1_l2_ratio=1.2), worse, MULTI, CAL)
    assert judged["holds"]["giant_share"] and not judged["floors"]["giant_share"]
    assert not judged["floors"]["l1_l2_ratio"] and judged["verdict"] is False


def test_the_guards_band_the_concepts_by_batch_size_and_hold_the_topic_agreement() -> None:
    assert not ready(seeds(concepts=150), REFERENCE, MULTI, CAL)["guards"]["concepts"]  # 0.5× at 1,000 rows a batch
    assert ready(seeds(concepts=150), REFERENCE, MULTI, CAL | {"batch_size": 2000})["guards"]["concepts"]
    assert not ready(seeds(concepts=450), REFERENCE, MULTI, CAL | {"batch_size": 2000})["guards"]["concepts"]
    assert not ready(seeds(ami_topic_l1=0.45), REFERENCE, MULTI, CAL)["guards"]["topic"]  # below 0.55 − 0.05


def test_the_card_s_x_screens_transforms_and_never_enters_the_graph_rule() -> None:
    transform = {"name": "t", "family": "static-language"}
    low, high = seeds() | {"card": {"x_cross": 0.3}}, seeds() | {"card": {"x_cross": 0.6}}
    assert ready(low, REFERENCE, MULTI, CAL) == ready(high, REFERENCE, MULTI, CAL)
    assert not screen(MULTI, transform, low) and screen(MULTI, transform, high)
    assert not screen(MULTI, transform, seeds(ami_topic_l1=0.2, ami_language_l1=0.4) | {"card": {"x_cross": 0.9}})
    assert screen(MULTI, {"name": "c", "family": "control"}, low)


def arms(stage: str, **sizes: dict[str, Any]) -> dict[str, Any]:
    """`MULTI` with one embedder's arms of `stage` only, named by the keyword."""
    extra = [
        {"name": name, "stage": stage, "embedder": "e", "order": "interleaved"} | arm for name, arm in sizes.items()
    ]
    return MULTI | {"arms": extra}


def test_b1_takes_the_cheapest_ready_family_and_a_tie_to_the_higher_topic_agreement() -> None:
    design = arms(
        "B1",
        graph={"family": "supergraph"},
        frozen={"family": "frozen"},
        mean={"family": "static-global"},
        means={"family": "static-global"},
    )
    results = {"graph": seeds(), "frozen": seeds(), "mean": seeds(ami_topic_l1=0.6), "means": seeds(ami_topic_l1=0.7)}
    judged = {name: {"verdict": True} for name in results}
    assert pick_b1(design, judged, results, "e") == "graph"
    judged["graph"]["verdict"] = judged["frozen"]["verdict"] = False
    assert pick_b1(design, judged, results, "e") == "means"
    assert pick_b1(design, judged, results, "other") is None


def test_b2_takes_the_largest_ready_batch_within_the_tolerance_and_the_time_limits() -> None:
    design = arms("B2", **{f"b{n}": {"batch_size": n} for n in (400, 1000, 2000, 4000)})
    results = {
        "b400": seeds(ami_topic_l1=0.60),
        "b1000": seeds(ami_topic_l1=0.61),
        "b2000": seeds(ami_topic_l1=0.605),
        "b4000": seeds(ami_topic_l1=0.62, first_seconds=[40, 95, 40]),  # over the first batch's 90 s
    }
    judged = {name: {"verdict": True} for name in results}
    assert pick_b2(design, judged, results, "e") == "b2000"  # within 0.02 of the best (0.62)
    results["b2000"] = seeds(ami_topic_l1=0.61, later_p95_seconds=[10, 31, None])  # over the later batches' 30 s
    assert pick_b2(design, judged, results, "e") == "b1000"
    results["b2000.alone"] = seeds(later_p95_seconds=[10, 12, 9])  # measured again alone: within the limit
    assert pick_b2(design, judged, results, "e") == "b2000"
    del results["b2000.alone"]
    judged["b1000"]["verdict"] = False
    assert pick_b2(design, judged, results, "e") == "b400"


def test_c_holds_out_b2_s_choice_on_its_stage_c_arm_whatever_a_post_hoc_arm_like_it_shows() -> None:
    design = arms("B2", b400={"batch_size": 400, "set": "cal"})
    design["arms"] += [
        {"name": "post", "stage": "post", "like": "b400", "set": "cal"},  # listed before the hold-out, by language
        {"name": "held", "stage": "C", "like": "b400", "set": "val"},
    ]
    results = {MULTI["reference"]["arms"][name]: REFERENCE for name in ("cal", "val")} | {
        "b400": seeds() | {"arm": CAL | {"batch_size": 400}},
        "post": seeds(ami_language_l1=0.4) | {"arm": CAL},
        "held": seeds() | {"arm": CAL | {"set": "val"}},
    }
    decided = decide_multilingual(design, results)
    assert decided["arms"]["post"]["verdict"] is False and decided["b2"] == {"e": "b400"}
    assert decided["c"] == {"e": True}


def test_shape_picks_the_last_step_s_ready_point_of_the_widest_topic_margin() -> None:
    points = [
        TOPICAL | {"step": 1, "ami_topic_l1": 0.9, "ami_language_l1": 0.0},
        TOPICAL | {"step": 2, "ami_topic_l1": 0.7, "ami_language_l1": 0.4, "resolution_l1": 2},  # by language
        TOPICAL | {"step": 2, "ami_topic_l1": 0.6, "ami_language_l1": 0.1, "resolution_l1": 1},
        TOPICAL | {"step": 2, "ami_topic_l1": 0.6, "ami_language_l1": 0.2, "resolution_l1": 0.5},
    ]
    chosen = pick_shape(points, REFERENCE, MULTI, CAL)
    assert chosen is not None and chosen["resolution_l1"] == 1
    assert pick_shape(points[1:2], REFERENCE, MULTI, CAL) is None


@pytest.mark.parametrize("by", ["script", "language"])
def test_the_emitted_profiles_load_as_the_services_take_them(tmp_path: Path, by: str) -> None:
    live = json.loads((Path(engine.__file__).parent / "live.json").read_text(encoding="utf-8"))
    growth = next(p["config"] for p in live if p["name"] == "gemini")
    fields = [f.name for f in dataclasses.fields(engine.EngineConfig)]
    analytics = {"lambda_ent": 0.25, "resolution_l1": 0.5, "resolution_l2": 0.25}
    arm = {"name": "w", "embedder": "e", "batch_size": 1000, "centre": "static", "by": by, "name_weight": 0.25}
    result = {"arm": arm | {"analytics": analytics}, "caps": [97, 194], "rows": 9500}
    (tmp_path / "w.json").write_text(json.dumps(result | {"config": {f: growth[f] for f in fields}}), encoding="utf-8")
    np.savez_compressed(
        tmp_path / "w.means.npz", latin=np.array([0.1, 0.2]), cyrillic=np.array([0.3, 0.4]), en=np.ones(2)
    )
    found = json.loads(emit_profiles(MULTI, tmp_path, tmp_path / "out", "w").read_text(encoding="utf-8"))
    kinds = {p["kind"]: p["config"] for p in found["profiles"]}
    assert engine.EngineConfig(**{f: kinds["growth"][f] for f in fields})
    assert kinds["growth"] | growth == kinds["growth"]  # the arm's values, and its means beside them
    assert {m: kinds["growth"][m] for m in EXACT} == EXACT
    if by == "script":  # the means the growth worker reads, under the scripts' Unicode names
        assert kinds["growth"]["script_means"] == {"LATIN": [0.1, 0.2], "CYRILLIC": [0.3, 0.4]}
    assert ("script_means" in kinds["growth"]) == (by == "script")
    assert Profile(**kinds["analytics"]).lambda_ent == 0.25
    assert kinds["structural"] == {"mode": "absolute", "max_degree": 97, "link_degree": 19, "bridge_degree": 194}
    assert found["IG_INGESTION_SEAL_MAX_CHUNKS"] == 1000
    assert len(found["product_changes"]) == (1 if by == "script" else 2)


def test_without_an_entity_term_no_structural_profile_is_emitted(tmp_path: Path) -> None:
    live = json.loads((Path(engine.__file__).parent / "live.json").read_text(encoding="utf-8"))
    config = next(p["config"] for p in live if p["name"] == "gemini")
    arm = {"name": "w", "embedder": "e", "batch_size": 400, "analytics": {"lambda_ent": 0}, "name_weight": 0}
    result = {"arm": arm, "caps": [50, 100], "rows": 400, "config": config}
    (tmp_path / "w.json").write_text(json.dumps(result), encoding="utf-8")
    found = json.loads(emit_profiles(MULTI, tmp_path, tmp_path / "out", "w").read_text(encoding="utf-8"))
    assert [p["kind"] for p in found["profiles"]] == ["growth", "analytics"] and found["product_changes"] == []


ENTITY: dict[str, Any] = json.loads((Path(__file__).parent / "design-entity.json").read_text(encoding="utf-8"))
E_ARM = {"name": "e", "set": "cal", "batch_size": 1000}
BASE = TOPICAL | {  # the base point of one graph: weight 0 at the profile's resolutions
    "lambda_ent": 0,
    "resolution_l1": 2,
    "resolution_l2": 0.25,
    "communities_l1": 12,
    "communities_l2": 4,
    "entity_cohesion_l1": 0.30,
    "entity_cohesion_l2": 0.30,
    "cross_chunk_cohesion_l1": 0.20,
    "cross_chunk_cohesion_l2": 0.20,
    "entity_share": 0.0,
}


def point(**changes: Any) -> dict[str, Any]:
    return BASE | changes


def test_each_entity_rule_drops_a_point_the_base_would_not() -> None:
    def failed(base: dict[str, Any] = BASE, **changes: Any) -> list[str]:
        found = holds([point(**changes)], [base], ENTITY, E_ARM, ENTITY["rule"]["entity"])
        return sorted(rule for rule, kept in found.items() if not kept)

    assert failed(lambda_ent=0.1) == []
    assert failed(giant_share=0.6) == ["ready"]  # an absolute floor the base passes
    assert failed(BASE | {"giant_share": 0.6}, giant_share=0.6) == []  # one it fails too
    assert failed(ami_topic_l2=0.47, ami_language_l2=0.08) == ["topic"] and failed(ami_topic_l2=0.49) == []
    assert failed(ami_topic_l2=0.47) == ["balance", "topic"]  # the topic's fall moves the balance too
    assert failed(ami_topic_l1=0.595, ami_language_l1=0.125) == ["balance"]  # each within 0.02, together 0.03
    assert failed(communities_l2=3) == ["level2"]
    assert failed(entity_cohesion_l1=0.29) == ["cohesion"] and failed(entity_cohesion_l2=0.296) == []


def test_over_the_seeds_level_two_and_the_tolerances_are_read_on_medians() -> None:
    def judged(arm: dict[str, Any] = E_ARM, base: dict[str, Any] = BASE, **per_seed: list[Any]) -> dict[str, bool]:
        points = [point(**{k: v[i] for k, v in per_seed.items()}) for i in range(3)]
        return holds(points, [base] * 3, ENTITY, arm, ENTITY["rule"]["entity"])

    assert judged(communities_l2=[4, 3, 4])["level2"]  # a seed one below, the median holds
    assert not judged(communities_l2=[3, 3, 4])["level2"]  # the median drops
    assert not judged(communities_l2=[4, 2, 5])["level2"]  # a seed more than one below
    val = E_ARM | {"set": "val"}  # four topics: a base of 7 may merge down to them at a seed
    assert judged(val, BASE | {"communities_l2": 7}, communities_l2=[7, 4, 7])["level2"]
    assert judged(ami_topic_l2=[0.47, 0.49, 0.50])["topic"] and not judged(ami_topic_l2=[0.47, 0.47, 0.5])["topic"]
    assert not judged(entity_cohesion_l2=[0.3, 0.29, 0.3])["cohesion"]  # at every seed


def test_the_gain_is_counted_over_the_best_weight_zero_map_that_holds() -> None:
    better = point(resolution_l2=0.5, entity_cohesion_l1=0.40, entity_cohesion_l2=0.40)
    candidate = point(lambda_ent=0.1, entity_cohesion_l1=0.36, entity_cohesion_l2=0.36)
    failing = better | {"communities_l2": 3}  # a weight-0 map that fails level 2 sets no bar
    assert gain([BASE, failing, candidate], candidate, ENTITY, E_ARM) == pytest.approx(0.06)
    assert gain([BASE, better, candidate], candidate, ENTITY, E_ARM) == pytest.approx(-0.04)


def screened(scores: dict[float, float], failing: tuple[float, ...] = ()) -> dict[str, Any] | None:
    """The screen on one row of resolutions: the first arm's scores by weight, a weight in `failing` losing a level-2
    community there; the second arm holds everywhere."""
    lead = [
        point(lambda_ent=w, entity_cohesion_l1=s, entity_cohesion_l2=s)
        | ({"communities_l2": 3} if w in failing else {})
        for w, s in scores.items()
    ]
    grids = {"e-qwen3-cal": lead, "e-gemini-cal": [point(lambda_ent=w) for w in scores]}
    picked: dict[str, Any] | None = pick_entity(ENTITY, grids, dict.fromkeys(grids, E_ARM))["pick"]
    return picked


def test_the_screen_needs_the_next_weight_to_hold_and_a_tie_takes_the_smaller() -> None:
    at = {"resolution_l1": 2, "resolution_l2": 0.25}
    assert screened({0: 0.30, 0.016: 0.33, 0.035: 0.335, 0.06: 0.34}, (0.06,)) == {"lambda_ent": 0.016} | at
    assert screened({0: 0.30, 0.016: 0.32, 0.035: 0.335, 0.06: 0.34}) == {"lambda_ent": 0.035} | at
    assert screened({0: 0.30, 0.016: 0.331, 0.035: 0.335, 0.06: 0.34}) == {"lambda_ent": 0.016} | at  # within 0.005
    assert screened({0: 0.30, 0.016: 0.31, 0.035: 0.315, 0.06: 0.34}) is None  # the largest weight has no next: keep 0


def test_the_entity_decision_reads_each_seed_s_grid_and_waits_for_a_missing_arm(tmp_path: Path) -> None:
    design = ENTITY | {"seeds": [42, 7]}
    grid = [BASE, point(lambda_ent=0.016, entity_cohesion_l1=0.34, entity_cohesion_l2=0.34), point(lambda_ent=0.035)]
    results: dict[str, Any] = {}
    for name in ("e-qwen3-cal", "e-gemini-cal", "e-qwen3-val"):
        results[name] = {
            "arm": {"name": name, "set": name.rsplit("-", 1)[1], "batch_size": 1000},
            "control_passed": True,
        }
        for seed in design["seeds"]:
            (tmp_path / f"{stem(design, name, seed)}.shape.json").write_text(json.dumps(grid), encoding="utf-8")
    assert stem(design, "e-qwen3-cal", 7) == "e-qwen3-cal.7" and stem(design, "e-qwen3-cal", 42) == "e-qwen3-cal"
    found = decide_entity(design, results, tmp_path)
    assert found["pick"] == {"lambda_ent": 0.016, "resolution_l1": 2, "resolution_l2": 0.25}
    assert found["open"] == ["e-qwen3-l36", "e-gemini-val"] and found["adopt"] is None
    assert found["arms"]["e-qwen3-cal"]["gains"] == [0.04, 0.04] and found["arms"]["e-qwen3-cal"]["rules"]["gain"]
    assert "gain" not in found["arms"]["e-gemini-cal"]["rules"]  # a guard needs no gain
    with pytest.raises(SystemExit, match="did not reproduce"):
        decide_entity(design, results | {"e-gemini-val": {"control_passed": False}}, tmp_path)


DOMAINS: dict[str, Any] = json.loads((Path(__file__).parent / "design-domains.json").read_text(encoding="utf-8"))


def domain(resolution: float, share: float | None, largest: float, **changes: Any) -> dict[str, Any]:
    """A point of the domains grid: its two analytics values, its largest level-2 community's share, the rest the
    base's."""
    return BASE | {"resolution_l2": resolution, "max_share_l2": share, "l2_largest_share": largest} | changes


def decided(tmp_path: Path, grids: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """The decision on one graph, a grid a seed."""
    design = json.loads(json.dumps(DOMAINS))
    design["rule"]["domains"]["graphs"] = ["e-qwen3-cal"]
    for seed, grid in zip(design["seeds"], grids, strict=True):
        (tmp_path / f"{stem(design, 'e-qwen3-cal', seed)}.shape.json").write_text(json.dumps(grid), encoding="utf-8")
    return decide_domains(design, {"e-qwen3-cal": {"arm": E_ARM}}, tmp_path)


def test_the_domains_pick_holds_under_the_share_and_moves_the_fewest_graphs(tmp_path: Path) -> None:
    """One seed's level 2 is over the share. The share of a half cuts it there and moves nothing else; the tighter
    share moves every seed; 0.5 leaves a seed over the share; 0.75 and 1 make level 2 too near level 1."""

    def grid(largest: float) -> list[dict[str, Any]]:
        over = largest > 0.5
        return [
            domain(0.25, None, largest),
            domain(0.25, 0.5, 0.45 if over else largest, communities_l2=5 if over else 4),
            domain(0.25, 0.4, 0.38, communities_l2=5),
            domain(0.5, None, 0.55 if over else largest, communities_l2=5),
            domain(0.75, None, 0.3, communities_l2=9, l1_l2_ratio=1.3),
            domain(1.0, None, 0.2, communities_l2=11, l1_l2_ratio=1.1),
        ]

    found = decided(tmp_path, [grid(0.6), grid(0.42), grid(0.45)])
    assert found["pick"] == {"resolution_l2": 0.25, "max_share_l2": 0.5}
    half, tight, fixed, *near = found["arms"]
    assert (half["verdict"], half["moved"]) == (True, 1) and (tight["verdict"], tight["moved"]) == (True, 3)
    assert not fixed["verdict"] and not fixed["graphs"]["e-qwen3-cal"]["share"]
    assert [arm["graphs"]["e-qwen3-cal"]["ready"] for arm in near] == [False, False]


def test_no_arm_is_picked_where_each_fails_a_rule(tmp_path: Path) -> None:
    lost = {"ami_topic_l2": 0.40}  # every arm's level 2 agrees less with the topics than the base's
    grid = [domain(0.25, None, 0.6)] + [
        domain(arm["resolution_l2"], arm["max_share_l2"], 0.4, **lost) for arm in DOMAINS["rule"]["domains"]["arms"]
    ]
    found = decided(tmp_path, [grid] * 3)
    assert found["pick"] is None and not any(arm["verdict"] for arm in found["arms"])
