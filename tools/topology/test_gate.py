"""S1.5's gate (`gate.py`) on fabricated results: the design, each rule, the pick of `eta`, the controls."""

import json
from pathlib import Path
from typing import Any

import gate
import numpy as np
import pytest
import topology
import verdict
from ig_analytics.profile import Profile
from test_scale import DESIGN as SCALE
from test_scale import point

GATE: dict[str, Any] = json.loads((Path(__file__).parent / "design-gate.json").read_text(encoding="utf-8"))
RULE = GATE["rule"]["gate"]
QUARTERS = ["l36@b6", "w24@b6"]
NAMES = [*gate.graphs_of(GATE), *QUARTERS]
NOISE = {
    "gain": {"lift-mutual": 0.01, "today-mutual": 0.03},
    "cohesion": {"lift-mutual": 0.05, "today-mutual": 0.005},
    "fall": {"dev": 0.01, "dev-cyr": 0.01},
    "topic_fall": {"cal": 0.01, "dev": 0.01},
}
Marks = dict[Any, dict[str, Any]]  # a point's markers by `base`, `grain` or an `eta`


def graph(gains: dict[float, float] | None = None, marks: Marks | None = None) -> list[list[dict[str, Any]]]:
    """One graph's points on each seed: `base`, `grain` and the term at each `eta`, whose score rises over the term
    at 0 by `gains[eta]`; `marks` on top of a point."""
    gains, marks = gains or {}, marks or {}
    listed = [point(**RULE["base"], lambda_ent=0, **marks.get("base", {}))]
    for eta in [0, *RULE["etas"]]:
        rise = {"entity_cohesion_l1": 0.3 + 2 * gains.get(eta, 0.0)} | marks.get(eta or "grain", {})
        listed.append(point(**(RULE["grain"] | {"eta": eta}), lambda_ent=eta * 3.6, **rise))
    return [listed] * 3


def grids(**by: Any) -> dict[str, list[list[dict[str, Any]]]]:
    """Every graph the gate reads, healthy and gaining nothing; `by` maps a graph's name (`-` for `@`, `_` for `-`) to
    its own `graph`."""
    return {name: by.get(name.replace("@", "_").replace("-", "_"), graph()) for name in NAMES}


def test_the_gate_design_is_fixed_before_the_load() -> None:
    arms = {arm["name"]: arm for arm in GATE["arms"]}
    scale = {arm["name"]: arm for arm in SCALE["arms"]}
    for name in ("b-qwen3-static-script-cap-shaped", "p-gemini-static-script-cap-common"):
        assert {**arms[name], "stage": None} == {**scale[name], "stage": None}  # #282's calibration arms
    graphs = gate.graphs_of(GATE)
    assert set(graphs) == set(GATE["sets"]) - {"l36-stack"}
    assert all(arms[name] | {"stage": "S1"} == scale[name] for name in graphs.values())  # #282's arms, regrown
    stack = arms[RULE["stack"]["arm"]]
    assert stack["order"] == "stack" and "topics" not in GATE["sets"][stack["set"]]  # the stack's batches
    assert stack["means"] == scale["s1-profile-interleaved-l36"]["means"]
    assert {*RULE["quarters"], *RULE["gain"], *RULE["range"]} <= set(graphs)
    assert all(name in GATE["rule"]["grouping"]["l2_range"] for name in RULE["range"])
    base, chosen = GATE["grids"]["gate-base"], GATE["grids"]["gate"]
    assert all(base[key] == [value] for key, value in RULE["base"].items())
    assert all(chosen[key] == [value] for key, value in RULE["grain"].items() if key != "eta")
    assert chosen["eta"] == [0, *RULE["etas"]] and RULE["grids"] == ["gate-base", "gate"]
    assert RULE["base"] == RULE["grain"] | {"reference_concepts": None}  # today's detection on the same points
    noise, grid = GATE["rule"]["noise"], GATE["grids"][GATE["rule"]["noise"]["grid"]]
    assert noise["block"] == len(GATE["detections"]) == len(set(GATE["detections"])) == 10  # a rule's median
    assert len(grid["seed"]) >= 4 * noise["block"] and set(grid["cell"]) == {RULE["grain"]["cell"], RULE["read_cell"]}
    assert set(RULE["gain"]) <= set(noise["gain"]) and noise["key"] == GATE["rule"]["joint"]["key"] == "cell"
    stacked, live = GATE["grids"][RULE["stack"]["grid"]], topology.profiles("ig_analytics", GATE["analytics_profile"])
    assert all(stacked[key] == [value] for key, value in RULE["grain"].items())  # the stack's default, its seed
    assert stacked["seed"] == [live["seed"]] and live["lambda_ent"] == RULE["grain"]["eta"] == 0
    assert all(live[key] == RULE["grain"][key] for key in ("reference_concepts", "max_factor_l2"))
    assert RULE["grain"]["cell"] == f"{live['entity_term']['kernel']}-mutual"
    keys = {*Profile.model_fields, "threshold", "cell", "eta", "seed", "drop"}
    assert all(set(found) <= keys for found in GATE["grids"].values())
    dropped = {name: found.get("drop") for name, found in GATE["grids"].items()}  # the guard's load has seven labels
    assert dropped == {name: [["date"]] for name in dropped} | {
        RULE["stack"]["grid"]: None
    }  # the stack's, the product's
    grain = SCALE["rule"]["noise"]["grain"]  # #282's topic falls against today's: uncapped, on cal and dev
    assert RULE["topic"] == {"fall": grain["fall"], "cap_fall": grain["cap_fall"]}
    assert GATE["rule"]["joint"]["topic"] == grain["floor_fall"]


def test_the_gate_picks_the_smallest_eta_within_tolerance_of_the_best_smaller_gain() -> None:
    cal = graph({0.05: 0.0, 0.1: 0.02, 0.15: 0.025, 0.2: 0.08})
    dev = graph({0.05: 0.0, 0.1: 0.02, 0.15: 0.025, 0.2: 0.005})  # 0.2 gains most on cal and least on dev
    found = gate.decide(GATE, NOISE, grids(cal=cal, dev=dev))
    assert found["grain"] == [] and all(e["failed"] == [] for e in found["etas"])
    assert [e["gains"] for e in found["etas"]][1] == {"cal": 0.02, "dev": 0.02}
    assert found["pick"] == 0.1 and found["outcome"] == "set"  # 0.15's 0.025 is the best; 0.1 is within 0.01
    assert found["tolerance"] == 0.02  # #278's floor over this run's falls
    wide = gate.decide(GATE, NOISE | {"topic_fall": {"cal": 0.04, "dev": 0.01}}, grids(cal=cal, dev=dev))
    assert wide["tolerance"] == 0.04  # a fall over the floor widens it


def test_without_a_candidate_the_weight_stays_0_and_every_failed_rule_is_named() -> None:
    dev = graph({0.05: -0.001, 0.1: -0.002, 0.15: -0.003, 0.2: -0.004})
    found = gate.decide(GATE, NOISE, grids(dev=dev))
    assert found["pick"] is None and found["outcome"] == "stop" and found["grain"] == []
    assert [e["failed"] for e in found["etas"]] == [["gain:dev"]] * 4


def test_a_grain_that_fails_alone_stops_the_gate_with_its_rule_named() -> None:
    worse = graph({e: 0.01 for e in RULE["etas"]}, {"grain": {"giant_share": 0.5}})  # under the absolute floor
    found = gate.decide(GATE, NOISE, grids(cal=graph({e: 0.01 for e in RULE["etas"]}), l36_b6=worse))
    assert found["grain"] == ["ready:l36@b6"] and found["outcome"] == "stop"
    assert found["pick"] == 0.05  # the term holds against the grain it is detected at: the stop is the grain's


def test_level_2_must_stay_in_the_wide_set_s_range_where_today_s_does_not() -> None:
    few = {"communities_l2": 7}  # under l36's 8, for today's as well: `ready` asks nothing today's fails
    found = gate.decide(GATE, NOISE, grids(l36=graph(marks={"base": few, "grain": few, 0.1: few})))
    assert found["grain"] == ["range:l36"] and found["etas"][1]["failed"] == ["range:l36"]
    assert gate.decide(GATE, NOISE, grids(w24h=graph(marks={"grain": few})))["grain"] == []  # within w24h's 6-50
    many = {"communities_l2": 71}  # over l36's 70
    assert gate.decide(GATE, NOISE, grids(l36=graph(marks={"base": many, "grain": many})))["grain"] == ["range:l36"]
    below = {"communities_l2": 5}  # under w24h's 6, for today's as well: no range rule there
    assert gate.decide(GATE, NOISE, grids(w24h=graph(marks={"base": below, "grain": below})))["grain"] == []


def test_a_half_level_2_count_of_ten_detections_is_compared_as_it_is() -> None:
    half = graph(marks={"grain": {"communities_l2": 7.5}} | {e: {"communities_l2": 7} for e in RULE["etas"]})
    found = gate.decide(GATE, NOISE, grids(val=half))  # the term at 0 holds 7.5: an eta at 7 is under it
    assert all("holds:val" in e["failed"] for e in found["etas"])


def test_an_eta_fails_on_a_hold_out_a_quarter_or_the_guard_by_each_rule() -> None:
    fall = {0.1: {"ami_topic_l2": 0.57}}  # 0.03 under today's and the grain's, over the tolerance of 0.02
    loose = {0.15: {"entity_cohesion_l2": 0.12}}  # 0.08 under the term at 0, over the cell's 0.05
    split = {0.2: {"ami_topic_l1": 0.03}}  # level 1 by language
    found = gate.decide(GATE, NOISE, grids(test=graph(marks=fall), g_val=graph(marks=loose), w24_b6=graph(marks=split)))
    failed = {e["eta"]: e["failed"] for e in found["etas"]}
    assert failed == {0.05: [], 0.1: ["topic:test", "holds:test"], 0.15: ["holds:g-val"], 0.2: failed[0.2]}
    assert failed[0.2] == ["ready:w24@b6", "topic:w24@b6", "holds:w24@b6"]
    assert found["pick"] == 0.05 and found["outcome"] == "set"  # gaining nothing is enough


def test_an_eta_is_judged_against_the_term_at_0_not_against_today_s_map() -> None:
    tighter = graph(marks={"grain": {"entity_cohesion_l2": 0.3}})  # 0.1 over today's and each eta's
    found = gate.decide(GATE, NOISE, grids(val=tighter))
    assert found["grain"] == [] and all(e["failed"] == ["holds:val"] for e in found["etas"])


def test_an_eta_is_read_at_the_narrower_cohesion_tolerance_beside_its_own() -> None:
    drift = graph(marks={0.1: {"entity_cohesion_l2": 0.18}})  # 0.02: within lift's 0.05, beyond today's 0.005
    found = gate.decide(GATE, NOISE, grids(cal_cyr=drift, dev=graph({0.05: -0.001})))
    assert found["etas"][1]["failed"] == [] and found["etas"][1]["holds_narrow"] is False
    assert found["etas"][0]["failed"] == ["gain:dev"]  # a loss, not a cohesion that fails at the narrower tolerance
    assert all(e["holds_narrow"] for e in found["etas"] if e["eta"] != 0.1)


def exports(directory: Path, name: str, rows: list[tuple[str, list[tuple[str, int, float]]]]) -> None:
    """An export of chunks by text hash, each with its (label, kind, score) links."""
    links = [(row, entity, kind) for row, (_, held) in enumerate(rows) for entity, (_, kind, _) in enumerate(held)]
    labels, scores = [link[0] for _, held in rows for link in held], [link[2] for _, held in rows for link in held]
    hashes, linked = np.array([h for h, _ in rows]), np.array(links).reshape(-1, 3)
    np.savez(directory / name, hashes=hashes, links=linked, link_labels=np.array(labels), link_scores=np.array(scores))


def test_the_links_that_differ_are_counted_by_label_on_the_chunks_both_exports_hold(tmp_path: Path) -> None:
    p, q = ("p", 0, 0.9), ("q", 0, 0.9)
    exports(tmp_path, "new.npz", [("a", [p, p, q]), ("b", [p]), ("n", [p])])
    # the name link's entity (1) keeps a mention at 0.5 (b's q), so only the count of mentions leaves it out
    exports(tmp_path, "old.npz", [("a", [p, ("p", 1, 0.9), ("d", 0, 0.9)]), ("b", [p, q, ("p", 0, 0.4)]), ("o", [])])
    with np.load(tmp_path / "new.npz") as new, np.load(tmp_path / "old.npz") as old:
        # a: p 2 against 1, q 1 against 0; b: q 0 against 1; the date, the name link and the link under 0.5 apart;
        # n and o unshared
        assert gate.differ(dict(new), dict(old), ["d"], 0.5) == round(3 / 5, 4)
        assert gate.differ(dict(old), dict(old), [], 0.5) == 0.0


def stacked(directory: Path, **changes: Any) -> None:
    """A stack's read, the harness's regrowth in its order and its `gate-stack` point, alike; `changes` on the read's
    replay."""
    replay: dict[str, Any] = {"communities_l1": 30, "communities_l2": 10, "share_max_l2": 0.3, "resolution_l2": 0.25}
    replay |= {"entity_rho": 3.7, "entity_reach": 0.96, "entity_share": 0.16123}
    replay |= changes
    stored = {"concepts": 300} | {key: replay[key] for key in gate.STORED}  # the run's own metrics
    found: dict[str, Any] = {"run": {"epoch": 9, "seed": 42, "metrics": stored}, "epoch": 9, "replay": replay}
    found["graph"] = {"concepts": 300, "memberships": 900, "related_pairs": 1200}
    (directory / "stack.json").write_text(json.dumps(found), encoding="utf-8")
    final = point(memberships=900, related_pairs=1200)
    arm = {"runs": [{"curve": {"8": final}}] * 3}
    (directory / f"{RULE['stack']['arm']}.json").write_text(json.dumps(arm), encoding="utf-8")
    shown = point(seed=42, l2_largest_share=0.3, l2_resolution=0.25, rho=3.7 * (1 + 1e-15), reach=0.96)
    shown["entity_share"] = 0.1612  # the panel's four decimals
    grid = directory / f"{RULE['stack']['arm']}.{RULE['stack']['grid']}.shape.json"
    grid.write_text(json.dumps([shown]), encoding="utf-8")
    exports(directory, RULE["stack"]["export"], [("a", [("p", 0, 0.9)])])
    exports(directory, RULE["stack"]["round"], [("a", [("p", 0, 0.9), ("date", 0, 0.9), ("q", 0, 0.4)])])


def test_the_controls_pass_only_where_the_replay_is_the_harness_s_point_on_the_stack_s_graph(tmp_path: Path) -> None:
    stacked(tmp_path)
    found = gate.controls(GATE, tmp_path)
    assert found["passed"] and found["links_differ"] == 0.0  # the round's dates and links under 0.5 apart; rho exact
    assert gate.same(None, None) and not gate.same(None, 0.0) and not gate.same(0.0, None)  # a marker one side lacks
    for changes in ({"communities_l2": 11}, {"entity_reach": 0.95}, {"resolution_l2": None}, {"entity_share": 0.1613}):
        stacked(tmp_path, **changes)
        checks = {"epoch": True, "stored": True, "seed": True, "graph": True, "run": False}
        assert gate.controls(GATE, tmp_path)["checks"] == checks
    stacked(tmp_path)
    found = json.loads((tmp_path / "stack.json").read_text(encoding="utf-8"))
    run, metrics = found["run"], found["run"]["metrics"]
    for check, key, value in (
        ("epoch", "epoch", 8),
        ("graph", "graph", {"concepts": 301, "memberships": 900, "related_pairs": 1200}),
        ("seed", "run", run | {"seed": 7}),
        ("stored", "run", run | {"metrics": metrics | {"entity_rho": 3.6}}),  # another run's edges
        ("stored", "run", run | {"metrics": metrics | {"concepts": 301}}),
    ):
        (tmp_path / "stack.json").write_text(json.dumps(found | {key: value}), encoding="utf-8")
        assert gate.controls(GATE, tmp_path)["checks"][check] is False, (check, value)


def test_a_run_at_entity_weight_0_is_controlled_on_its_detection_alone(tmp_path: Path) -> None:
    stacked(tmp_path, entity_rho=None, entity_reach=None, entity_share=None)  # no term at weight 0 (PL-129)
    found = gate.controls(GATE, tmp_path)
    assert found["passed"] and set(found["run"]) == set(gate.RUN) - set(gate.STORED)


def saved(directory: Path, name: str, grid: str, points: list[dict[str, Any]], batch: int | None = None) -> None:
    """A set's grid on each seed of its gate arm, at a quarter's `batch` or the last."""
    arm = gate.graphs_of(GATE)[name]
    for seed in GATE["seeds"]:
        at = f".b{batch}" if batch else ""
        path = directory / f"{verdict.stem(GATE, arm, seed)}{at}.{grid}.shape.json"
        path.write_text(json.dumps(points), encoding="utf-8")


def test_a_stage_runs_only_after_the_controls_and_reads_the_quarters_of_each_arm_s_curve(tmp_path: Path) -> None:
    for command in ("noise", "decide"):
        with pytest.raises(SystemExit, match="controls"):
            gate.run(command, GATE, tmp_path)
    (tmp_path / "controls.json").write_text(json.dumps({"passed": False}), encoding="utf-8")
    with pytest.raises(SystemExit, match="controls"):
        gate.run("decide", GATE, tmp_path)
    (tmp_path / "controls.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
    rng = np.random.default_rng(0)
    for name in ("cal", "dev", "dev-cyr"):
        topic = 0.05 if name == "dev" else 0.0  # dev's topic agreement moves beyond 0.02 between two blocks of seeds
        jitter = [
            point(
                **RULE["grain"],
                seed=s,
                entity_cohesion_l1=0.3 + 0.01 * rng.normal(),
                ami_topic_l2=0.6 + topic * rng.normal(),
            )
            for s in range(50)
        ]
        noisy = [p | {"cell": cell} for cell in ("lift-mutual", "today-mutual") for p in jitter]
        saved(tmp_path, name, "gate-noise", noisy)
    found = gate.run("noise", GATE, tmp_path)
    assert set(found["gain"]) == set(found["cohesion"]) == {"lift-mutual", "today-mutual"}
    assert set(found["fall"]) == {"dev", "dev-cyr"} and found["fall"]["dev"] == 0.02  # #278's, capped
    assert set(found["topic_fall"]) == {"cal", "dev"} and found["topic_fall"]["dev"] > 0.02  # #282's, uncapped
    (tmp_path / "noise.json").write_text(json.dumps(NOISE), encoding="utf-8")
    graphs = gate.graphs_of(GATE)
    for name in RULE["quarters"]:  # the four quarters' panels: three earlier quarters each
        arm: dict[str, Any] = {"arm": {}, "runs": [{"curve": {"3": {}, "6": {}, "9": {}, "12": {}}}]}
        (tmp_path / f"{graphs[name]}.json").write_text(json.dumps(arm), encoding="utf-8")
    [listed] = graph()[:1]
    for name in graphs:
        for batch in (3, 6, 9, None) if name in RULE["quarters"] else (None,):
            saved(tmp_path, name, "gate-base", listed[:1], batch)
            if not (name == "w24" and batch == 6):
                saved(tmp_path, name, "gate", listed[1:], batch)
    assert gate.run("decide", GATE, tmp_path) == {"need": ["w24@b6:gate"]}
    saved(tmp_path, "w24", "gate", listed[1:], 6)
    names = [*graphs, *(f"{name}@b{batch}" for name in RULE["quarters"] for batch in (3, 6, 9))]
    assert gate.run("decide", GATE, tmp_path) == gate.decide(GATE, NOISE, {n: graph() for n in names})
