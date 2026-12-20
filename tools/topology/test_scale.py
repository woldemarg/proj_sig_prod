import json
import re
from pathlib import Path
from typing import Any

import geometry
import numpy as np
import online
import pytest
import scale
import topology
import verdict
from ig_analytics import detect
from ig_analytics.profile import Profile
from ig_analytics.supergraph import Edge
from scale import arm_of
from test_online import PRIOR_16, scripted
from test_topology import multi, quiet
from topology import run_arm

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


CENTRING: dict[str, Any] = json.loads((Path(__file__).parent / "design-centring.json").read_text(encoding="utf-8"))
RULE_C = CENTRING["rule"]["centring"]
FORMS = [f"online-{rows}-{shift}" for rows in RULE_C["rows"] for shift in RULE_C["shifts"]]
LEAD = [(o, RULE_C["lead"]) for o in RULE_C["orders"]]
LATER = [(o, s) for s in RULE_C["harm"] for o in RULE_C["orders"]]
LATER += [("interleaved", s) for s in (RULE_C["wide"], RULE_C["thin"], RULE_C["guard"])]


def maps(**on: Any) -> tuple[list[list[dict[str, Any]]], list[list[dict[str, Any]]]]:
    """S1.4a's `s1` grid (the product's map and the map without the bound) and `grain` grid of one arm, each seed."""
    shown = point(**(RULE_C["on"] | {"language_purity_l2": 0.5} | on))
    return [[shown, point(**RULE_C["off"])]] * 3, [[point(**RULE_C["grain_on"], **on)]] * 3


def centred(cells: list[tuple[str, str]], forms: list[str], **by: dict[str, Any]) -> tuple[Any, Any]:
    """Grids of `profile` and each form on `cells`; `by` maps an arm name's start to its markers."""
    grids, grains = {}, {}
    for o, s in cells:
        for form in ["profile", *RULE_C["references"], *forms]:
            name = arm_of(form, o, s)
            grids[name], grains[name] = maps(**next((v for k, v in by.items() if name.startswith(k)), {}))
    return grids, grains


def aligned(name: str) -> list[dict[str, float]]:
    return [{"cosine": 0.8, "angle": 36.87}] * 3


def test_s1_4a_reads_dev_first_then_builds_the_simplest_form_with_the_largest_gain() -> None:
    gain = {"ami_topic_l2": 0.66}  # today's 0.6, its tolerance 0.02
    grids, grains = centred(LEAD, FORMS)
    own = arm_of("own", "blocked", RULE_C["lead"])
    del grains[own]  # only a reference's concepts are read: its `s1` grid is enough
    first = scale.centring(CENTRING, grids, grains, aligned)
    assert all(f["stage_a"] for f in first["forms"].values())
    assert set(first["forms"]["online-2000-raw"]["cells"]["blocked/dev"]["read"]["concepts"]) == {
        arm_of(n, "blocked", RULE_C["lead"]) for n in ["online-2000-raw", "profile", *RULE_C["references"]]
    }
    grainless = arm_of("online-2000-raw", "interleaved", RULE_C["lead"])
    del grids[own], grains[grainless]  # a form needs both grids
    assert set(scale.centring(CENTRING, grids, grains, aligned)["need"]) == {own, grainless}
    assert set(first["need"]) == {arm_of(f, o, s) for f in ["profile", *FORMS] for o, s in LATER}
    wide = {arm_of(f, "interleaved", "l36"): gain for f in ("online-2000-scaled", "online-6000-none")}
    grids, grains = centred([*LEAD, *LATER], FORMS)
    for name, markers in wide.items():
        grains[name] = maps(**markers)[1]
    found = scale.centring(CENTRING, grids, grains, aligned)
    assert found["need"] == [] and all(f["passes_1_6"] for f in found["forms"].values())
    assert found["pick"] == "online-6000-none" and found["outcome"] == "build" and found["gemini"] is True
    assert (
        found["forms"]["online-2000-scaled"]["gain"]["gain"] and not found["forms"]["online-2000-raw"]["gain"]["gain"]
    )


def test_s1_4a_stops_without_a_gain_or_when_only_rules_1_to_3_pass_and_leaves_when_none_passes_them() -> None:
    grids, grains = centred([*LEAD, *LATER], FORMS)
    grains[arm_of("online-6000-none", "interleaved", "l36")] = maps(ami_topic_l2=0.61)[1]  # within its tolerance
    grids[arm_of("online-6000-none", "blocked", "dev")] = maps(l2_largest_share=0.34)[0]  # within the share's floor
    flat = scale.centring(CENTRING, grids, grains, aligned)
    assert flat["pick"] == "online-6000-none" and flat["outcome"] == "stop"  # no form rises beyond today's noise

    def drifted(name: str) -> list[dict[str, float]]:  # the shift leaves the concepts off their members
        return [{"cosine": 0.78 if "online" in name else 0.8, "angle": 0.0}] * 3

    found = scale.centring(CENTRING, grids, grains, drifted)
    assert (
        found["pick"] is None and found["outcome"] == "stop" and all(f["passes_1_3"] for f in found["forms"].values())
    )
    worse = centred(LEAD, FORMS, **{"s1-online": {"l2_largest_share": 0.36}})  # above today's 0.3 by more than 0.05
    left = scale.centring(CENTRING, *worse, aligned)
    assert left["outcome"] == "leave" and left["need"] == [] and not any(f["stage_a"] for f in left["forms"].values())


def test_s1_4a_picks_among_the_forms_that_gain_before_a_simpler_one_that_does_not() -> None:
    grids, grains = centred([*LEAD, *LATER], FORMS)
    wide = {"online-2000-none": maps(ami_topic_l2=0.615)[1], "online-2000-raw": maps(ami_topic_l2=0.63)[1]}
    for form, grain in wide.items():  # within the topic's tolerance of each other; only `raw` beyond today's
        grains[arm_of(form, "interleaved", RULE_C["wide"])] = grain
    found = scale.centring(CENTRING, grids, grains, aligned)
    assert found["pick"] == "online-2000-raw" and found["outcome"] == "build"
    assert not found["forms"]["online-2000-none"]["gain"]["gain"]


def test_s1_4a_reads_one_script_s_purity_and_balance_on_the_thin_set_and_the_guard_apart() -> None:
    grids, grains = centred([*LEAD, *LATER], FORMS)
    thin = arm_of("online-2000-none", "interleaved", RULE_C["thin"])
    grids[thin] = maps(language_purity_l2=0.53)[0]  # 0.03 above today's
    guard = arm_of("online-6000-none", "interleaved", RULE_C["guard"])
    grids[guard] = maps(l2_largest_share=0.4)[0]
    coarse = arm_of("online-2000-raw", "blocked", RULE_C["harm"][0])
    grains[coarse] = maps(l2_largest_share=0.4)[1]  # only with the grain on
    found = scale.centring(CENTRING, grids, grains, aligned)
    rules = found["forms"]["online-2000-raw"]["cells"][f"blocked/{RULE_C['harm'][0]}"]["rules"]
    assert not rules["grain"] and rules["ready"] and rules["topic"] and rules["share"]
    assert found["forms"]["online-2000-raw"]["passes_1_3"] and not found["forms"]["online-2000-raw"]["passes_1_6"]
    cell = found["forms"]["online-2000-none"]["cells"][f"interleaved/{RULE_C['thin']}"]["rules"]
    assert cell["purity"] is False and cell["balance"] and not found["forms"]["online-2000-none"]["passes_1_6"]
    assert found["pick"] == "online-6000-none" and found["gemini"] is False  # Gemini's guard only marks the pick
    grids[thin] = maps(ami_language_l2=0.05)[0]  # level 2's balance falls by 0.03
    balance = scale.centring(CENTRING, grids, grains, aligned)
    assert not balance["forms"]["online-2000-none"]["cells"][f"interleaved/{RULE_C['thin']}"]["rules"]["balance"]


def test_s1_4a_decides_only_once_the_regrown_arms_give_the_round_s_panels_and_grid(tmp_path: Path) -> None:
    controls = {"exports": {}, "reproduce": {"new": "old"}, "repeat": {"again": "new"}}
    design: dict[str, Any] = CENTRING | {"controls": controls}

    def grown(name: str, made: str, concepts: int = 300) -> None:
        result = {"runs": [{"curve": {"8": point()}}] * 3, "provenance": {"design_sha256": made}}
        (tmp_path / f"{name}.json").write_text(json.dumps(result), encoding="utf-8")
        for seed in design["seeds"]:
            path = tmp_path / f"{verdict.stem(design, name, seed)}.{RULE_C['grid']}.shape.json"
            path.write_text(json.dumps(maps(concepts=concepts)[0][0]), encoding="utf-8")

    grown("old", "earlier")
    grown("new", "this")
    grown("again", "this")
    found = scale.centring_run(design, tmp_path)
    assert found["controls"] == {"exports": True, "new": True, "again": True} and found["passed"] and found["need"]
    grown("old", "this")  # the round's arm regrown by this design: the control would compare it with itself
    assert scale.centring_run(design, tmp_path)["controls"]["new"] is False
    grown("old", "earlier")
    grown("again", "this", concepts=301)
    assert scale.centring_run(design, tmp_path) == {
        "controls": {"exports": True, "new": True, "again": False},
        "passed": False,
    }


def test_the_centring_design_names_every_arm_its_rule_reads() -> None:
    arms = {arm["name"]: arm for arm in CENTRING["arms"]}
    for o, s in [*LEAD, *LATER]:
        for form in ["profile", *FORMS]:
            arm = arms[arm_of(form, o, s)]
            assert (arm["set"], arm["order"]) == (s, o) and arm["means"].startswith("profile:")
            assert arm["like"] in arms and arms[arm["like"]]["embedder"] in arm["means"]
            if form != "profile":
                assert f"online-{arm['online']['rows']}-{arm['online']['shift']}" == form
    assert set(RULE_C["shifts"]) == set(online.SHIFTS) and set(CENTRING["grids"]) == {
        RULE_C["grid"],
        RULE_C["grain_grid"],
    }
    pairs = [*CENTRING["controls"]["reproduce"].items(), *CENTRING["controls"]["repeat"].items()]
    assert all(arms[new] | {"name": old, "stage": arms[old]["stage"]} == arms[old] for new, old in pairs)
    assert set(CENTRING["rule"]["grouping"]["l2_range"]) == set(CENTRING["sets"])


def test_rule_4_reads_each_graph_under_its_own_final_means(tmp_path: Path) -> None:
    data = scripted()
    np.savez(tmp_path / "s360-toy.npz", **data)
    design = multi() | {"seeds": [42]}
    arm = {"name": "toy", "embedder": "toy", "set": "all", "batch_size": 40, "order": "interleaved"}
    arm |= {"factor": 1.0, "peers": 3, "centre": "static", "by": "script"}
    for name, more in (("static", {}), ("moving", {"online": {"rows": 30, "shift": "scaled"}})):
        result, grown = run_arm(arm | {"name": name} | more, design, data, data, quiet, means=PRIOR_16)
        (tmp_path / f"{name}.json").write_text(json.dumps(result), encoding="utf-8")
        np.savez(tmp_path / f"{name}.means.npz", **PRIOR_16)
        rows = topology.prepare(data, arm, design)
        space = (
            online.walk(rows, rows["ends"], arm | more, PRIOR_16).final
            if more
            else geometry.transform(rows["x"], rows["ends"], arm, None, rows["groups"], PRIOR_16, rows["scripts"])
        )
        graph = grown[42].final  # each centroid set on its members' mean in that space: alignment 1
        members = np.zeros((len(graph.centroids), space.shape[1]))
        np.add.at(members, graph.act_concept, space[graph.act_chunk])
        arrays: dict[str, Any] = {key: getattr(graph, key) for key in topology.SAVED} | {
            "centroids": geometry.unit(members)
        }
        np.savez(tmp_path / f"{name}.snapshot.npz", **arrays)
        [found] = scale.alignment(design, tmp_path, name)
        assert found["cosine"] == 1.0 and found["angle"] < 0.1


NO: tuple[Any, ...] = (({}, {}), {})  # no previous run, no redirects


def test_the_product_s_grain_detects_as_the_rehearsal_s_factor_at_p_1_with_the_root_share() -> None:
    """PL-128: a profile's `reference_concepts` K0 gives the levels #282's wrapper gave at `grain` 1 and `share_rule`
    `root` (`topology.shape`): every resolution times `max(1, K / K0)`, the share times `min(1, sqrt(K0 / K))`."""
    rng = np.random.default_rng(3)
    blocks = np.repeat(np.arange(12), 10)  # 120 concepts in twelve blocks, of weak ties between them
    found: list[Edge] = []
    for u in range(120):
        for v in range(u + 1, 120):
            if rng.random() < (0.3 if blocks[u] == blocks[v] else 0.02):
                weight = float(rng.uniform(0.5, 1.5))
                found.append((u, v, weight, weight, 0.0))
    concepts = dict.fromkeys(range(120), 1)
    base = topology.analytics_of(DESIGN, {"analytics": {"lambda_ent": 0}})  # the live profile, no reference width
    for k0 in (40, 60, 200):
        product = detect.detected(concepts, found, base.model_copy(update={"reference_concepts": k0}), *NO)
        share = round(0.5 * min(1.0, (k0 / 120) ** 0.5), 4)
        with topology.finer(max(1.0, 120 / k0)):
            harness = detect.detected(concepts, found, base.model_copy(update={"max_share_l2": share}), *NO)
        assert (product[0], product[1].resolution_l2) == (harness[0], harness[1].resolution_l2)


def test_the_earlier_rounds_designs_detect_without_a_reference_width() -> None:
    """The live profile sets `reference_concepts` (PL-128); the rounds before it pin it off, so they replay as run. A
    later round's design detects under the live profile as it is."""
    for name in ("", "-multilingual", "-entity", "-domains", "-joint", "-scale", "-centring", "-gate"):
        path = Path(__file__).parent / f"design{name}.json"
        design = json.loads(path.read_text(encoding="utf-8"))
        ran = topology.analytics_of(design, {})
        assert (ran.reference_concepts, ran.max_factor_l2) == (None, None), path.name


def test_s1_2_s_grain_must_give_the_rehearsal_s_points_and_be_ready_wherever_today_s_is() -> None:
    """S1.2 on the saved graphs: the product's detection at `reference_concepts` k0 gives stage 2's points at `grain`
    1 and `share_rule` `root`, and passes stage 2's confirmation against today's on every set, quarter and guard."""
    rule = RULE["grain"]
    rooted = {"grain": 1, "share_rule": "root", "k0": 246.0}
    finer = {"ami_topic_l2": 0.69, "communities_l2": 15}

    def product(**changes: Any) -> list[list[dict[str, Any]]]:
        today, chosen = {"reference_concepts": None}, {"reference_concepts": 246}
        return [[point(**today, max_factor_l2=10), point(**chosen, max_factor_l2=10, **finer | changes)]] * 3

    names = [*rule["selection"], *rule["confirm"], *rule["product"]["guard"], "l36@b6", "w24@b5"]
    found = {name: product() for name in names}
    rounds = [[point(**rooted, **finer), point(**scale.TODAY, k0=246.0)]] * 3
    grains = {name: rounds for name in [*rule["selection"], *rule["confirm"]]}
    held = scale.product(DESIGN, 0.02, 246.0, found, grains)
    assert held["passed"] and held["check"]["rise"] == pytest.approx(0.09)  # reported, deciding nothing
    moved_today = [[point(reference_concepts=None, ami_topic_l2=0.5), product()[0][1]]] * 3
    for moved in (product(communities_l2=16), moved_today):
        unlike = scale.product(DESIGN, 0.02, 246.0, found | {"l36": moved}, grains)  # the round's or today's
        assert not unlike["same"]["l36"] and not unlike["passed"]
    late = scale.product(DESIGN, 0.02, 246.0, found | {"l36@b6": product(communities_l2=3)}, grains)
    assert late["same"]["l36"] and not late["passed"]  # a quarter under the widest set's range: a stop
    harmed = scale.product(DESIGN, 0.02, 246.0, found | {"g-val": product(ami_topic_l1=0.6)}, grains)
    assert not harmed["check"]["passed"]["g-val"] and not harmed["passed"]
