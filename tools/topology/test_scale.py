import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import scale
from ig_analytics.profile import Profile
from scale import arm_of

DESIGN: dict[str, Any] = json.loads((Path(__file__).parent / "design-scale.json").read_text(encoding="utf-8"))
JOINT: dict[str, Any] = json.loads((Path(__file__).parent / "design-joint.json").read_text(encoding="utf-8"))
RULE = DESIGN["rule"]
SEEDS = DESIGN["seeds"]


def point(**changes: Any) -> dict[str, Any]:
    """A healthy point of one detection's markers; `changes` on top."""
    found: dict[str, Any] = {
        "latent_isolated_share": 0.0,
        "isolated_share": 0.0,
        "single_member_share": 0.05,
        "top10_share": 0.2,
        "giant_share": 1.0,
        "l1_l2_ratio": 3.0,
        "concepts": 300,
        "communities_l1": 30,
        "communities_l2": 10,
        "ami_topic_l1": 0.7,
        "ami_language_l1": 0.02,
        "ami_topic_l2": 0.6,
        "ami_language_l2": 0.02,
        "entity_cohesion_l1": 0.3,
        "entity_cohesion_l2": 0.2,
        "l2_largest_share": 0.3,
        "entity_share": 0.0,
        "threshold": 0.5,
    }
    return found | changes


def grown(largest: float, **on: Any) -> list[list[dict[str, Any]]]:
    """Stage 1's grid of one arm on each seed: the product's map (`on`) and the map with the bound off."""
    return [
        [point(max_share_l2=0.5, lambda_ent=0, **on), point(max_share_l2=None, lambda_ent=0, l2_largest_share=largest)]
    ] * 3


def test_stage_1_takes_the_first_refit_that_recovers_half_of_own_s_fall_in_every_order_and_harms_nothing() -> None:
    rule = RULE["grow"]
    grids = {arm_of("profile", o, "dev"): grown(0.8) for o in rule["orders"]}
    grids |= {arm_of("own", o, "dev"): grown(0.5) for o in rule["orders"]}  # a fall of 0.3 in every order
    for o in rule["orders"]:
        grids[arm_of("refit-1000", o, "dev")] = grown(0.75 if o == "topics" else 0.6)  # 0.05 < 0.15 in one order
        grids[arm_of("refit-1000-shrunk", o, "dev")] = grown(0.65)
        grids[arm_of("refit-2000", o, "dev")] = grown(0.6)
    first = scale.grow(DESIGN, grids)
    assert not first["rules"]["refit-1000"]["lead"] and first["rules"]["refit-1000-shrunk"]["lead"]
    led = ("profile", "refit-1000-shrunk", "refit-2000")
    assert set(first["need"]) == {arm_of(r, o, s) for r in led for o in rule["orders"] for s in rule["harm"]}
    for name in first["need"]:
        grids[name] = grown(0.3)
    grids[arm_of("refit-1000-shrunk", "blocked", "cal")] = grown(0.3, ami_topic_l2=0.55)  # topic falls by 0.05
    second = scale.grow(DESIGN, grids)
    assert second["pick"] == "refit-2000" and second["worst"] == "interleaved"  # the lowest recovery, first on a tie
    assert set(second["need"]) == {
        arm_of(r, "interleaved", s) for r in ("refit-2000", "profile") for s in [*rule["confirm"], *rule["guard"]]
    }
    for name in second["need"]:
        grids[name] = grown(0.3)
    grids[arm_of("refit-2000", "interleaved", "test")] = grown(0.31)  # above today's on the set that forbids it
    third = scale.grow(DESIGN, grids)
    assert third["confirmed"] is False and third["decided"] == "profile"
    grids[arm_of("refit-2000", "interleaved", "test")] = grown(0.3, concepts=450)  # 1.5 times the concepts: ready
    fourth = scale.grow(DESIGN, grids)
    assert fourth["confirmed"] and fourth["decided"] == "refit-2000" and fourth["need"]  # the decided graphs next
    assert set(fourth["need"]) == {arm_of("refit-2000", "interleaved", s) for s in ("w24", "cal-cyr", "w24h", "g-cal")}
    grids[arm_of("refit-2000", "interleaved", "cal")] = grown(0.3, concepts=320)
    for name in fourth["need"]:
        grids[name] = grown(0.3, concepts=400)
    fifth = scale.grow(DESIGN, grids)
    assert fifth["k0"] == 320 and fifth["graphs"]["l36"] == arm_of("refit-2000", "interleaved", "l36")


def test_stage_1_keeps_today_s_means_when_its_own_give_no_fall() -> None:
    rule = RULE["grow"]
    names = [arm_of(r, o, "dev") for r in ("profile", "own", *rule["candidates"]) for o in rule["orders"]]
    found = scale.grow(DESIGN, {name: grown(0.6 if "-own-" in name else 0.62) for name in names})
    assert found["premise"] is False and found["pick"] == "profile" and "confirm" not in found


def cells(**by: dict[str, float]) -> list[list[dict[str, Any]]]:
    """Stage 2's grid of one graph on each seed: today's detection, and the cells `by` names with their markers."""
    today = {"grain": 0, "share_rule": "fixed"}
    listed = [today | {"grain": p, "share_rule": s} for p in RULE["grain"]["grains"] for s in RULE["grain"]["shares"]]
    keyed = {f"p{c['grain']}-{c['share_rule']}": c for c in listed}
    return [[point(**c, **by.get(name, {})) for name, c in keyed.items()]] * 3


def test_a_stage_reads_only_the_points_at_its_decided_values() -> None:
    right = cells(**{"p1-root": {"ami_topic_l2": 0.69, "communities_l2": 15}})
    stale = [[p | {"k0": None} for p in grid] for grid in cells()]  # a run without `--where k0=` came first
    fresh = [[p | {"k0": 466} for p in grid] for grid in right]
    grids = {s: [old + new for old, new in zip(stale, fresh, strict=True)] for s in RULE["grain"]["selection"]}
    assert not scale.grain(DESIGN, 0.02, grids)["replaces"]  # read blind, the stale points decide
    assert scale.grain(DESIGN, 0.02, scale.holding(grids, {"k0": 466}))["pick"] == {"grain": 1, "share_rule": "root"}
    assert scale.holding({"cal": [[point()], [point(k0=1)]]}, {"k0": 1}) == {}  # a seed without one: still needed


def test_stage_2_reads_level_1_then_level_2_and_replaces_today_s_only_on_a_clear_rise() -> None:
    rule, tolerance = RULE["grain"], 0.02
    finer = {"ami_topic_l2": 0.66, "communities_l2": 14}
    bounded = {"ami_topic_l2": 0.69, "communities_l2": 15}
    grids = {
        s: cells(**{"p1-fixed": finer, "p1-root": bounded, "p0.5-fixed": {"ami_topic_l1": 0.6}})
        for s in rule["selection"]
    }
    found = scale.grain(DESIGN, tolerance, grids)
    assert {c["values"]["grain"] for c in found["cells"] if not c["passes"]} == {0.5}  # level 1 falls on cal and dev
    assert found["pick"] == {"grain": 1, "share_rule": "root"} and found["replaces"] and found["won"] == "l2"
    level = {s: cells(**{"p1-fixed": {"ami_topic_l2": 0.61}}) for s in rule["selection"]}
    kept = scale.grain(DESIGN, tolerance, level)
    assert kept["pick"] == {"grain": 0, "share_rule": "fixed"} and not kept["replaces"]  # within the tolerance
    unready = {
        s: cells(**{"p1-root": bounded | ({"giant_share": 0.5} if s == "val" else {})}) for s in rule["selection"]
    }
    assert scale.grain(DESIGN, tolerance, unready)["pick"] == {"grain": 0, "share_rule": "fixed"}


def test_stage_2_s_pick_holds_on_the_hold_out_and_along_depth_and_rises_on_the_widest_graph() -> None:
    pick, rose = {"grain": 1, "share_rule": "fixed"}, {"ami_topic_l1": 0.75}
    grids = {s: cells(**{"p1-fixed": rose}) for s in RULE["grain"]["confirm"]}
    grids |= {f"{s}@b6": cells(**{"p1-fixed": rose}) for s in RULE["grain"]["quarters"]}
    found = scale.grain_check(DESIGN, 0.02, pick, "l1", grids)
    assert found["confirmed"] and found["rise"] == pytest.approx(0.05)
    grids["l36@b6"] = cells(**{"p1-fixed": rose | {"communities_l2": 3}})  # under the widest set's range at a quarter
    assert scale.grain_check(DESIGN, 0.02, pick, "l1", grids)["confirmed"] is False


def screened(cell: str, **values: float) -> dict[str, Any]:
    base = {"precision": 0.4, "reach": 0.9, "edges_per_concept": 10.0}
    return {"cell": cell, "drop": ["date"], "screen": True} | base | values


def test_stage_3b_leaves_out_a_term_that_starves_or_grows_with_width_and_keeps_the_two_most_topical() -> None:
    rule = RULE["screen"]
    by_set: dict[str, dict[str, dict[str, float]]] = {s: {} for s in ("dev", "dev-cyr", "cal", "w24")}
    by_set["dev"]["relative-dense"] = {"reach": 0.6}  # under 0.75 of today's 0.9
    by_set["w24"]["cosine-dense"] = {"edges_per_concept": 25.0}  # over twice cal's 10
    by_set["dev"] |= {
        "lift-mutual": {"precision": 0.7},
        "cosine-mutual": {"precision": 0.6},
        "today-mutual": {"precision": 0.65},
    }
    by_set["dev-cyr"] |= {"lift-mutual": {"precision": 0.55}, "today-mutual": {"precision": 0.5}}
    grids = {
        s: [
            [screened(c, **by_set[s].get(c, {})) for c in rule["cells"]]
            + [screened(c) | {"drop": []} for c in rule["cells"]]
        ]
        * 3
        for s in by_set
    }
    found = scale.screen(DESIGN, grids)
    assert found["excluded"] == {"relative-dense": ["reach"], "cosine-dense": ["cost"]}
    assert found["shortlist"] == ["lift-mutual", "today-mutual", "today-dense"]  # by the lower set's precision


def weighted(cell: str, eta: float, gain: float, **changes: Any) -> dict[str, Any]:
    return point(cell=cell, eta=eta, lambda_ent=eta * 0.2, entity_cohesion_l1=0.3 + gain, **changes)


def test_stage_3c_judges_each_cell_and_weight_by_278_s_rules_at_the_cell_s_tolerances() -> None:
    noise = {
        "gain": {"lift-mutual": 0.01, "today-dense": 0.01},
        "cohesion": {"lift-mutual": 0.005, "today-dense": 0.005},
    }
    noise |= {"fall": {"dev": 0.01, "dev-cyr": 0.01}}
    etas = [0, *RULE["joint"]["pick"]["etas"]]
    rises = {0.05: 0.0, 0.1: 0.03, 0.2: 0.05, 0.4: 0.06, 0.8: 0.06}

    def grid(chosen: str) -> list[list[dict[str, Any]]]:
        listed = [weighted("lift-mutual", e, 2 * rises.get(e, 0)) for e in etas]
        listed += [weighted("today-dense", e, 0, ami_topic_l2=0.6 - e) for e in etas]  # loses topic agreement
        return [listed] * 3

    sets = [*RULE["joint"]["pick"]["selection"], *RULE["joint"]["pick"]["twins"]]
    found = scale.weight(DESIGN, noise, {s: grid(s) for s in sets}, ["lift-mutual", "today-dense"])
    assert [(c["cell"], c["eta"]) for c in found["candidates"]] == [("lift-mutual", e) for e in (0.1, 0.2, 0.4, 0.8)]
    assert found["pick"] == {"cell": "lift-mutual", "eta": 0.2}  # within 0.75 of the best, the smaller weight
    assert found["raw"] == 0.04  # eta·rho on cal, the weight 3d applies elsewhere


def test_stage_3d_proposes_the_normalised_weight_only_where_the_raw_one_fails_or_spreads() -> None:
    noise = {"gain": {"lift-mutual": 0.01}, "cohesion": {"lift-mutual": 0.005}, "fall": {}}
    picked = {"cell": "lift-mutual", "eta": 0.2}

    def grid(raw: float, gain: float = 0.04) -> list[list[dict[str, Any]]]:
        listed = [weighted("lift-mutual", e, gain if e else 0) | {"lambda_ent": raw * e / 0.2} for e in (0, 0.2)]
        return [listed + [weighted("lift-mutual", 0.2, gain) | {"lambda_ent": 0.05, "eta": None}]] * 3

    names = ["cal", "dev", *RULE["transfer"]["sets"], "l36@b6", "w24@b8", *RULE["transfer"]["guard"]]
    grids = {name: grid(0.05) for name in names}
    found = scale.transfer(DESIGN, noise, picked, 0.05, grids)
    assert found["passed"] and found["raw"]["spread"] == 1 and found["form"] == "raw"
    grids["l36"] = grid(0.1)  # the scale twice cal's on the widest graph
    assert scale.transfer(DESIGN, noise, picked, 0.05, grids)["form"] == "normalised"
    grids["l36"] = grid(0.05, gain=-0.01)
    assert scale.transfer(DESIGN, noise, picked, 0.05, grids)["passed"] is False


def test_a_refit_graph_is_the_product_s_only_once_every_script_that_reaches_the_count_has_reached_it() -> None:
    scripts = np.array(["Latn", "Cyrl", "Latn", "", "Latn", "Cyrl", "Latn", "Cyrl", "Grek", "Cyrl"])
    ends = np.array([2, 4, 6, 8, 10])
    assert scale.settled(scripts, ends, None) == 1  # today's means, or the corpus's own: every quarter
    assert scale.settled(scripts, ends, 2) == 3  # Cyrl's second row is row 6, in batch 3; Latn's is row 3
    assert scale.settled(scripts, ends, 3) == 4  # Latn's third row is row 5, Cyrl's row 8; Grek never fits
    assert scale.settled(scripts, ends, 9) == 1  # no script reaches the count: the profile's means throughout


def test_the_scale_design_is_fixed_before_its_run() -> None:
    named = {arm["name"]: arm for arm in DESIGN["arms"]}
    joint = {arm["name"]: arm for arm in JOINT["arms"]}
    for name in ("b-qwen3-static-script-cap-shaped", "p-gemini-static-script-cap-common"):
        assert named[name] == joint[name]  # the calibration arms #278's graphs were frozen from
    rule = RULE["grow"]
    for r in ["profile", *rule["candidates"]]:
        for o in rule["orders"]:
            for s in [rule["lead"], *rule["harm"]]:
                assert arm_of(r, o, s) in named
        for s in [*rule["confirm"], *rule["guard"], *rule["grown"]]:
            arm = named[arm_of(r, "interleaved", s)]
            assert arm.get("refit") == rule["rules"][r] and arm["set"] == s
    selection = {*RULE["grain"]["selection"], *RULE["joint"]["pick"]["selection"], *RULE["joint"]["pick"]["twins"]}
    selection |= {rule["lead"], *rule["harm"]}
    held_out = {f"t{i}" for i in range(25, 37)}
    assert all(not held_out & set(DESIGN["sets"][s]["topics"]) for s in selection)  # t25–t36 never select
    assert all(s in RULE["grouping"]["l2_range"] for arm in DESIGN["arms"] for s in [arm["set"]])
    keys = {
        *Profile.model_fields,
        "threshold",
        "caps",
        "peers",
        "drop",
        "cell",
        "eta",
        "screen",
        "grain",
        "k0",
    }
    assert all(set(grid) <= keys | {"share_rule", "seed"} for grid in DESIGN["grids"].values())
    seeds = DESIGN["grids"]["noise"]["seed"]
    assert len(set(seeds)) == 25 and set(DESIGN["detections"]) <= set(seeds) and len(DESIGN["detections"]) == 5
    assert set(RULE["screen"]["cells"]) == {
        f"{k}-{f}" for k in ("today", "relative", "cosine", "lift") for f in ("dense", "mutual")
    }
    assert all(re.fullmatch(DESIGN["labels"]["l36"], f"01-{t}-uk") for t in DESIGN["sets"]["w24h"]["topics"])
