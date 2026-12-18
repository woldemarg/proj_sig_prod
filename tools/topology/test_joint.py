import json
from pathlib import Path
from typing import Any

import joint
import numpy as np
import pytest
import topology
import verdict

DESIGN: dict[str, Any] = json.loads((Path(__file__).parent / "design-joint.json").read_text(encoding="utf-8"))
RULE = DESIGN["rule"]["joint"]
BASE = RULE["base"]


def point(**changes: Any) -> dict[str, Any]:
    """A healthy grid point at the base, the markers the rules read; `changes` on top."""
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
        "seed": 42,
    }
    result: dict[str, Any] = found | BASE | changes
    return result


def test_the_noise_is_the_null_spread_of_the_statistic_each_rule_judges() -> None:
    rng = np.random.default_rng(0)
    seeds = list(range(16))
    # three graphs, two thresholds: at 0.5 the score moves with the detection seed by about 0.01, at 0.7 not at all
    graphs = [
        [
            point(threshold=t, seed=s, entity_cohesion_l1=0.3 + (0.02 * rng.normal() if t == 0.5 else 0))
            for t in (0.5, 0.7)
            for s in seeds
        ]
        for _ in range(3)
    ]
    found = joint.noise(RULE["noise"], {"a": graphs}, {"a": graphs})
    assert set(found["gain"]) == {"0.5", "0.7"} and found["gain"]["0.7"] == RULE["noise"]["floor_gain"]
    assert RULE["noise"]["floor_gain"] < found["gain"]["0.5"] < 0.03  # the median of three narrows the spread
    assert found["cohesion"]["0.7"] == RULE["noise"]["floor_cohesion"] < found["cohesion"]["0.5"]
    assert found["fall"] == {"a": 0.0}  # the map does not move with the threshold, nor with these seeds
    moving = [[p | {"ami_topic_l2": 0.6 + 0.2 * rng.random()} for p in g] for g in graphs]
    assert joint.noise(RULE["noise"], {"a": graphs}, {"a": moving})["fall"]["a"] == RULE["noise"]["cap_fall"]


def test_the_noise_of_a_median_of_five_detections_is_narrower_and_may_be_keyed_by_any_value() -> None:
    rng = np.random.default_rng(1)
    cells = ("a-dense", "b-mutual")
    graphs = [
        [point(cell=c, seed=s, entity_cohesion_l1=0.3 + 0.02 * rng.normal()) for c in cells for s in range(25)]
        for _ in range(3)
    ]
    rule = RULE["noise"] | {"key": "cell", "floor_gain": 0.0, "floor_cohesion": 0.0}
    one, five = (joint.noise(rule | {"block": b}, {"x": graphs}, {"x": graphs}) for b in (1, 5))
    assert one == joint.noise(rule, {"x": graphs}, {"x": graphs})  # a block of one is #278's null
    assert set(one["gain"]) == set(one["cohesion"]) == set(cells)
    for kind in ("gain", "cohesion"):  # the median of five detections moves about half as far as one
        assert all(0 < five[kind][c] < 0.75 * one[kind][c] for c in cells), (kind, one, five)


def card(precision: float, concepts: float) -> dict[str, Any]:
    return {"topic_precision_entity": precision, "entity_concepts": concepts}


def test_the_shortlist_drops_a_collapse_and_a_starved_layer_and_ranks_the_rest_by_topic_precision() -> None:
    rule = RULE["shortlist"] | {"thresholds": [0.3, 0.5, 0.6, 0.7, 0.8, 0.9]}
    f1 = {lang: {"0.3": 0.6, "0.5": 0.6, "0.6": 0.6, "0.7": 0.55, "0.8": 0.5, "0.9": 0.3} for lang in ("uk", "ru")}
    f1["uk"]["0.8"] = 0.44  # below 0.75 of 0.6: a collapse
    cards = {"0.3": card(0.5, 0.9), "0.5": card(0.6, 0.8), "0.6": card(0.7, 0.7), "0.7": card(0.8, 0.4)}
    cards |= {"0.8": card(0.9, 0.7), "0.9": card(0.95, 0.7)}  # 0.7 is starved: 0.4 < 0.75 × 0.8
    grids = {arm: [[point(threshold=float(t), card=c) for t, c in cards.items()]] * 3 for arm in rule["arms"]}
    found = joint.shortlist(rule, {"f1": f1}, grids)
    assert found["excluded"] == {"0.7": ["starved"], "0.8": ["collapse"], "0.9": ["collapse"]}
    assert found["shortlist"] == [0.5, 0.6, 0.3]


def grids_of(points: dict[str, list[dict[str, Any]]]) -> dict[str, list[list[dict[str, Any]]]]:
    """Each arm's grid on each of three seeds, the same points on every seed."""
    return {arm: [[dict(p) for p in found] for _ in range(3)] for arm, found in points.items()}


def joint_points(gains: dict[tuple[float, float], float], **changes: Any) -> list[dict[str, Any]]:
    """A joint grid at today's resolutions: a point per (threshold, weight) with the score raised by its gain."""
    return [
        point(threshold=t, lambda_ent=w, entity_cohesion_l1=0.3 + g, entity_cohesion_l2=0.2 + g)
        | {"entity_share": round(w * (6 if t == 0.5 else 8), 4)}
        | changes
        for (t, w), g in gains.items()
    ]


NOISE = {"gain": {"0.5": 0.01, "0.6": 0.02}, "cohesion": {"0.5": 0.005, "0.6": 0.005}}
NOISE["fall"] = {"j-qwen3-dev": 0.01, "j-qwen3-dev-cyr": 0.01}
ARMS = {arm["name"]: {"name": arm["name"], "set": arm["set"]} for arm in DESIGN["arms"]}
SELECTING = [*RULE["pick"]["selection"], *RULE["pick"]["twins"]]


def selection(gains: dict[tuple[float, float], float]) -> dict[str, list[list[dict[str, Any]]]]:
    return grids_of({name: joint_points(gains) for name in SELECTING})


def changed(grids: list[list[dict[str, Any]]], weight: float, change: dict[str, Any]) -> list[list[dict[str, Any]]]:
    return [[p | change if p["lambda_ent"] == weight else p for p in grid] for grid in grids]


def test_the_pick_takes_the_better_balance_then_the_smaller_share_among_the_near_best() -> None:
    weights = [0, 0.035, 0.06, 0.1]
    gains = {(t, w): 0.0 for t in (0.5, 0.6) for w in weights}
    gains |= {(0.5, 0.06): 0.04, (0.5, 0.1): 0.05, (0.6, 0.06): 0.09}  # strengths 4, 5 and 4.5
    found = joint.pick(DESIGN, NOISE, [0.5, 0.6], selection(gains), ARMS, weights)
    assert [(c["threshold"], c["lambda_ent"]) for c in found["candidates"]] == [(0.5, 0.06), (0.5, 0.1), (0.6, 0.06)]
    assert found["pick"] == {"threshold": 0.5, "lambda_ent": 0.06}  # all near the best: the smaller share wins
    shifted = selection(gains)  # a balance better on dev at 0.1, by more than the spread over the four changes
    shifted["j-qwen3-dev"] = [
        [p | {"ami_topic_l1": 0.75} if (p["threshold"], p["lambda_ent"]) == (0.5, 0.1) else p for p in g]
        for g in shifted["j-qwen3-dev"]
    ]
    assert joint.pick(DESIGN, NOISE, [0.5, 0.6], shifted, ARMS, weights)["pick"] == {
        "threshold": 0.5,
        "lambda_ent": 0.1,
    }


def test_each_rule_drops_a_candidate_and_a_fall_inside_the_null_spread_does_not() -> None:
    weights = [0, 0.06, 0.1]
    gains = {(0.5, 0): 0.0, (0.5, 0.06): 0.04, (0.5, 0.1): 0.0}  # a lone safe weight between unsafe ones holds
    assert [
        c["lambda_ent"] for c in joint.pick(DESIGN, NOISE, [0.5], selection(gains), ARMS, weights)["candidates"]
    ] == [0.06]
    for arm, change, kept in (
        ("j-qwen3-dev", {"ami_topic_l2": 0.6 - 0.005}, True),  # inside dev's spread of 0.01
        ("j-qwen3-dev", {"ami_topic_l2": 0.6 - 0.015}, False),  # outside it, though inside `holds`' 0.02
        ("j-qwen3-cal", {"communities_l2": 4}, False),  # level 2 lost communities
        ("j-qwen3-cal-cyr", {"l2_largest_share": 0.6}, False),  # one domain holds more than half
        ("j-qwen3-dev-cyr", {"entity_cohesion_l1": 0.2}, False),  # a twin's gain below 0, and rule 5
        ("j-qwen3-dev-cyr", {"entity_cohesion_l1": 0.296, "entity_cohesion_l2": 0.196}, False),  # the gain alone
    ):
        grids = selection(gains)
        grids[arm] = changed(grids[arm], 0.06, change)
        found = joint.pick(DESIGN, NOISE, [0.5], grids, ARMS, weights)
        assert bool(found["candidates"]) is kept, (arm, change)
    small = selection({(0.5, 0): 0.0, (0.5, 0.06): 0.009, (0.5, 0.1): 0.0})  # a gain under the tolerance
    assert joint.pick(DESIGN, NOISE, [0.5], small, ARMS, weights) | {"points": []} == {
        "candidates": [],
        "points": [],
        "extend": {},
        "short": [],
        "pick": None,
    }
    assert joint.pick(DESIGN, NOISE, [0.5], selection({(0.5, 0): 0.0}), ARMS, weights)["extend"] == {"0.5": 0.06}


def test_a_threshold_s_weights_go_on_by_doubling_until_the_entity_share_reaches_its_mark() -> None:
    reach, cap = RULE["pick"]["share_reach"], RULE["pick"]["weight_cap"]
    low = {0: 0.0, 0.1: 0.1, 0.4: 0.4}
    assert joint.weights([0, 0.1, 0.4], low, reach, cap) == ([0, 0.1, 0.4], 0.8)  # 0.4 is under the mark: 0.8 next
    assert joint.weights([0, 0.1, 0.4], low | {0.8: 0.65}, reach, cap) == ([0, 0.1, 0.4, 0.8], None)
    assert joint.weights([0, 0.1, 0.4], {0: 0.0, 0.1: 0.2, 0.4: 0.8}, reach, cap) == ([0, 0.1, 0.4], None)
    assert joint.weights([0, 0.1, 0.4], {0: 0.0, 0.4: 0.8}, reach, cap) == ([0, 0.1, 0.4], 0.1)  # the list first
    flat = dict.fromkeys([0, 0.1, 0.4, 0.8, 1.6, 3.2, 6.4], 0.0)  # an entity term that never weighs: up to the cap
    assert joint.weights([0, 0.1, 0.4], flat, reach, cap) == ([0, 0.1, 0.4, 0.8, 1.6, 3.2, 6.4], None)
    ladder = [0, 0.06, 0.12, 0.24, 0.48, 0.96, 1.92, 3.84]  # 7.68 is over the cap
    never = grids_of({name: joint_points({(0.5, w): 0.0 for w in ladder}, entity_share=0.0) for name in SELECTING})
    found = joint.pick(DESIGN, NOISE, [0.5], never, ARMS, [0, 0.06])
    assert found["extend"] == {} and found["short"] == ["0.5"]


def test_a_tie_in_balance_share_and_strength_goes_to_the_threshold_nearer_the_base() -> None:
    noise = NOISE | {"gain": {"0.4": 0.01, "0.7": 0.01}, "cohesion": {"0.4": 0.005, "0.7": 0.005}}
    gains = {(t, w): g for t in (0.4, 0.7) for w, g in ((0, 0.0), (0.06, 0.04), (0.1, 0.0))}
    found = joint.pick(DESIGN, noise, [0.7, 0.4], selection(gains), ARMS, [0, 0.06, 0.1])
    assert len(found["candidates"]) == 2 and found["pick"] == {"threshold": 0.4, "lambda_ent": 0.06}


def test_a_neighbour_resolution_needs_a_higher_gain_and_a_higher_score() -> None:
    gains = {(0.5, 0): 0.0, (0.5, 0.06): 0.04}
    grids = selection(gains)
    neighbours = {  # a neighbour: its weight-0 map's and its pick's cohesion at both levels
        ("resolution_l1", 1.5): ((0.2, 0.1), (0.32, 0.22)),  # its own zero is lower: a higher gain, not a higher score
        ("resolution_l2", 0.35): ((0.3, 0.2), (0.37, 0.27)),  # both higher by more than the tolerance
        ("resolution_l1", 2.5): ((0.3, 0.2), (0.34, 0.24)),  # as today's
    }
    picked = {"threshold": 0.5, "lambda_ent": 0.06}
    for grid in (g for seeds in grids.values() for g in seeds):
        for (key, value), cohesions in neighbours.items():
            for w, (c1, c2) in zip((0, 0.06), cohesions, strict=True):
                grid.append(
                    point(threshold=0.5, lambda_ent=w, entity_cohesion_l1=c1, entity_cohesion_l2=c2) | {key: value}
                )
    assert joint.refine(DESIGN, NOISE, picked, grids, ARMS)["need"] == [
        picked | {"resolution_l1": 2, "resolution_l2": 0.15}
    ]
    for grid in (g for seeds in grids.values() for g in seeds):
        grid += [point(threshold=0.5, lambda_ent=w, resolution_l2=0.15) for w in (0, 0.06)]
    found = joint.refine(DESIGN, NOISE, picked, grids, ARMS)
    assert found["pick"] == picked | {"resolution_l1": 2, "resolution_l2": 0.35}
    assert {tuple(n["values"].values()) for n in found["neighbours"] if not n["replaces"]} >= {(0.5, 0.06, 1.5, 0.25)}


def test_the_hold_out_the_scale_and_the_guard_judge_the_pick_without_moving_it() -> None:
    picked = {"threshold": 0.5, "lambda_ent": 0.06, "resolution_l1": 2, "resolution_l2": 0.25}
    gains = {(0.5, 0): 0.0, (0.5, 0.06): 0.04}
    names = [*RULE["holdout"]["gain"], *RULE["holdout"]["twins"], *RULE["holdout"]["holds"], *RULE["guard"]]
    names += [*RULE["scale"]["arms"], *RULE["scale"]["arms"].values()]
    grids = grids_of({name: joint_points(gains) for name in names})
    grids["j-qwen3-val"] = grids_of({"v": joint_points({(0.5, 0): 0.0, (0.5, 0.06): 0.002})})["v"]  # no gain to need
    found = joint.check(DESIGN, NOISE, picked, grids, ARMS)
    assert found["holdout"] and found["scale"] and found["guard"] and found["propose"]
    grids["j-qwen3-l36"] = grids_of({"l": joint_points(gains, entity_share=0.05)})["l"]  # under 0.75 of cal's 0.36
    grids["j-gemini-val"] = changed(grids["j-gemini-val"], 0.06, {"communities_l2": 3})  # level 2 lost communities
    found = joint.check(DESIGN, NOISE, picked, grids, ARMS)
    assert found["holdout"] and not found["scale"] and not found["guard"] and not found["propose"]
    del grids["j-qwen3-test"]
    assert joint.check(DESIGN, NOISE, picked, grids, ARMS)["open"] == ["j-qwen3-test"]


def test_the_probe_s_trigger_fires_on_a_lower_share_beyond_cal_s_spread_or_a_failed_pick() -> None:
    picked = {"threshold": 0.5, "lambda_ent": 0.06, "resolution_l1": 2, "resolution_l2": 0.25}
    gains = {(0.5, 0): 0.0, (0.5, 0.06): 0.04}
    rule = RULE["probe"]
    names = {*rule["arms"], *[a for pair in rule["arms"].values() for a in pair], rule["spread"]}
    checks = grids_of({name: joint_points(gains) for name in names})
    offs = grids_of({name: [point(threshold=0.5, max_share_l2=None, l2_largest_share=0.5)] for name in names})
    assert not joint.probe(DESIGN, NOISE, picked, checks, offs, ARMS)["trigger"]
    own, first = rule["arms"]["j-qwen3-dev"]
    lower = offs | grids_of({own: [point(threshold=0.5, max_share_l2=None, l2_largest_share=0.44)]})
    assert joint.probe(DESIGN, NOISE, picked, checks, lower, ARMS)["falls"][own] == 0.06
    assert joint.probe(DESIGN, NOISE, picked, checks, lower, ARMS)["trigger"]
    failed = checks | {first: changed(checks[first], 0.06, {"communities_l2": 3})}
    assert joint.probe(DESIGN, NOISE, picked, failed, offs, ARMS)["trigger"]
    spread = [[point(threshold=0.5, max_share_l2=None, l2_largest_share=s)] for s in (0.5, 0.55, 0.6)]
    assert not joint.probe(DESIGN, NOISE, picked, checks, lower | {rule["spread"]: spread}, ARMS)["trigger"]


def test_with_no_candidate_today_s_values_are_kept_and_the_probe_is_still_read(tmp_path: Path) -> None:
    (tmp_path / "noise.json").write_text(json.dumps(NOISE), encoding="utf-8")
    (tmp_path / "shortlist.json").write_text(json.dumps({"shortlist": [0.5]}), encoding="utf-8")
    for name, arm in ARMS.items():
        (tmp_path / f"{name}.json").write_text(json.dumps({"arm": arm}), encoding="utf-8")
    rule = RULE["probe"]
    names = {*rule["arms"], *[a for pair in rule["arms"].values() for a in pair], rule["spread"]}
    offs = grids_of({name: [point(threshold=0.5, max_share_l2=None, l2_largest_share=0.5)] for name in names})
    own = rule["arms"]["j-qwen3-dev"][0]
    offs |= grids_of({own: [point(threshold=0.5, max_share_l2=None, l2_largest_share=0.44)]})
    written = {"joint": selection({(0.5, w): 0.0 for w in RULE["pick"]["weights"]}), "off": offs}  # no gain at all
    for grid, held in written.items():
        for name, per_seed in held.items():
            for seed, points in zip(DESIGN["seeds"], per_seed, strict=True):
                path = tmp_path / f"{verdict.stem(DESIGN, name, seed)}.{grid}.shape.json"
                path.write_text(json.dumps(points), encoding="utf-8")
    decided = joint.decide(DESIGN, tmp_path)
    assert decided["pick"] is None and not decided["candidates"] and "check" not in decided
    assert decided["probe"]["falls"][own] == 0.06 and decided["probe"]["holds"] == {} and decided["probe"]["trigger"]


def test_borrowed_links_are_written_beside_the_vectors_with_the_rows_left_out(tmp_path: Path) -> None:
    empty = np.empty((0, 3), dtype=np.int64)
    np.savez(
        tmp_path / "a.npz", x=np.zeros((2, 2)), hashes=["h1", "h9"], links=empty, documents=[0, 1], titles=["d0", "d1"]
    )
    links = np.array([[0, 5, 0]])
    np.savez(tmp_path / "b.npz", hashes=["h1"], links=links, link_scores=[0.7], link_labels=["date"])
    left = joint.borrow(tmp_path / "a.npz", tmp_path / "b.npz", tmp_path / "c.npz")
    with np.load(tmp_path / "c.npz") as found:
        assert found["links"].tolist() == [[0, 5, 0]] and found["link_labels"].tolist() == ["date"]
    assert left == {"rows_without_links": 1, "documents": ["d1"]}


def test_no_stage_is_read_while_a_control_has_not_passed(tmp_path: Path) -> None:
    arms = [{k: v for k, v in a.items() if k != "expect"} if a["stage"] == "control" else a for a in DESIGN["arms"]]
    with pytest.raises(SystemExit, match="j-qwen3-l36-check has no expect"):
        joint.controls(DESIGN | {"arms": arms}, tmp_path)  # before the stack's numbers are committed
    design = DESIGN
    with pytest.raises(SystemExit, match="compare.json, same.json, j-qwen3-l36-check not passed"):
        joint.controls(design, tmp_path)
    passed = {"compare": {"passed": True}, "same": {"passed": True}, "j-qwen3-l36-check": {"control_passed": True}}
    for name, found in passed.items():
        (tmp_path / f"{name}.json").write_text(json.dumps(found), encoding="utf-8")
    joint.controls(design, tmp_path)
    (tmp_path / "j-gemini-cal.json").write_text(json.dumps({"control_passed": False}), encoding="utf-8")
    with pytest.raises(SystemExit, match="j-gemini-cal not passed"):
        joint.controls(design, tmp_path)  # a guard arm that does not reproduce #272's graph


def test_the_joint_design_is_fixed_before_its_run() -> None:
    arms = {arm["name"]: arm for arm in DESIGN["arms"]}
    multi = json.loads((Path(__file__).parent / "design-multilingual.json").read_text(encoding="utf-8"))
    sources = {arm["name"]: arm for arm in multi["arms"]}
    used = {arm["like"] for arm in arms.values() if "like" in arm}
    for name, arm in arms.items():
        if name in used:
            assert arm == sources[name], name  # #260's product arms, as they ran
            continue
        if arm["stage"] == "control":  # the stack's own batches over the whole corpus
            assert (
                arm["set"] == "l36-stack" and arm["batch_size"] is None and "topics" not in DESIGN["sets"]["l36-stack"]
            )
            continue
        chosen = DESIGN["sets"][arm["set"]]
        assert arm["set"] in DESIGN["rule"]["grouping"]["l2_range"] and "topics" in chosen, name
        profile = f"profile:{sources[arm['like']]['embedder']}-multilingual"
        assert arm["means"] == profile or (arm["stage"] == "probe" and arm["means"] == arm["set"]), name
    named = [*RULE["pick"]["selection"], *RULE["pick"]["twins"], *RULE["holdout"]["gain"], *RULE["holdout"]["twins"]]
    named += [*RULE["holdout"]["holds"], *RULE["scale"]["arms"], *RULE["guard"], *RULE["noise"]["gain"]]
    named += [*RULE["noise"]["fall"], *RULE["shortlist"]["arms"], *RULE["probe"]["arms"], RULE["probe"]["spread"]]
    named += [n for pair in RULE["probe"]["arms"].values() for n in pair]
    assert set(named) <= set(arms) and RULE["base"]["lambda_ent"] == 0 and RULE["base"]["threshold"] == 0.5
    assert RULE["pick"]["weights"][0] == 0 and BASE["threshold"] in RULE["shortlist"]["thresholds"]
    topics = {key: set(DESIGN["sets"][key]["topics"]) for key in ("cal", "dev", "test", "val", "l36")}
    assert not topics["test"] & (topics["cal"] | topics["dev"] | topics["val"])  # the hold-out is new to every set
    assert topics["cal"] | topics["dev"] | topics["test"] | topics["val"] == topics["l36"]
    analytics = topology.analytics_of(DESIGN, {})
    assert analytics.max_share_l2 == RULE["share"] and analytics.lambda_ent == 0  # today's profile, the bound on
    with pytest.raises(KeyError):
        joint.at([point()], {"threshold": 0.9})


def test_the_controls_compare_the_texts_both_exports_hold_at_the_base_threshold() -> None:
    old = {
        "x": np.array([[1.0, 0.0], [0.0, 1.0], [1.0, 1.0]]),
        "hashes": np.array(["a", "b", "c"]),
        "documents": np.array([0, 0, 1]),
        "titles": np.array(["01-t01-en", "01-t02-en"]),
        "links": np.array([[0, 7, 0], [1, 8, 0], [1, 9, 1]]),
    }
    new = {
        "x": np.array([[0.0, 2.0], [3.0, 0.0]]),
        "hashes": np.array(["b", "a"]),
        "links": np.array([[0, 8, 0], [0, 6, 0], [1, 7, 0]]),
        "link_scores": np.array([0.9, 0.4, 0.5]),
    }
    found = joint.compare(old, new, RULE)
    assert found["matched"] == 2 and found["cosine_min"] == 1.0 and found["links_equal"] == 1.0  # 0.4 is not kept
    assert found["left_out"] == ["01-t02-en"] and found["passed"]
    assert not joint.compare(old, new | {"link_scores": np.array([0.9, 0.6, 0.5])}, RULE)["passed"]
