import json
import math
from pathlib import Path
from typing import Any

import pytest
from verdict import adopt, bounds, decide, judge, scores, table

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
