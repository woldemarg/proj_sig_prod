"""The pre-registered rule of the topology experiments (`docs/plans/gemini-topology-experiments.md`; every parameter
in `design.json`'s `rule`) over the arms' result files: one-sided bounds from the control's seeds, the guards, the
verdict, the label for the report, the hold-out and the adoption order; and the scores of the candidate health
bounds, which gate nothing.

    verdict.py <design> <dir> [--table]   one JSON object (the bounds, each arm's judgement, the adopted arm or
                                          none), or with --table the report's table
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

Bounds = dict[str, tuple[float, float]]


def finals(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Each seed's panel after the last batch, with its growth trace's markers (all but the per-batch statistics)."""
    return [
        {key: value for key, value in run.get("trace", {}).items() if key != "batches"}
        | run["curve"][max(run["curve"], key=int)]
        for run in result["runs"]
    ]


def values(result: dict[str, Any], marker: str) -> list[Any]:
    return [final[marker] for final in finals(result)]


def bounds(control: dict[str, Any], rule: dict[str, Any]) -> Bounds:
    """Each primary marker's interval, one-sided towards health: the control's worst seed widened by its seed range,
    at least `epsilon`; a value on the healthy side of the control always holds. `range` markers have a floor."""
    found: Bounds = {}
    for marker, spec in rule["primary"].items():
        seen = values(control, marker)
        width = max(max(seen) - min(seen), spec["epsilon"])
        low, high = -math.inf, math.inf
        if spec["healthy"] == "lower":
            high = max(seen) + width
        elif spec["healthy"] == "higher":
            low = min(seen) - width
        else:
            low, high = spec["floor"], max(seen) + width
        found[marker] = (round(low, 4), round(high, 4))
    return found


def guards(result: dict[str, Any], control: dict[str, Any], rule: dict[str, Any], target: int) -> dict[str, Any]:
    """The concept count within `concepts_band` of the target at every seed; AMI with the documents not below the
    control's lowest seed by more than `ami_margin` or the control's own seed range. None where the files hold no
    documents: the guard is unknown, so the verdict cannot be given."""
    band = rule["concepts_band"]
    size = all(target * (1 - band) <= c <= target * (1 + band) for c in values(result, "concepts"))
    own, control_ami = values(result, "ami_documents"), values(control, "ami_documents")
    documents = None
    if None not in own and None not in control_ami:
        margin = max(rule["ami_margin"], max(control_ami) - min(control_ami))
        documents = min(own) >= min(control_ami) - margin
    return {"concepts": size, "documents": documents}


def reduces(result: dict[str, Any], control: dict[str, Any], raw: dict[str, Any], rule: dict[str, Any]) -> bool:
    """The report's label: on each `label_markers` marker the arm's worst seed beats raw's best seed by at least
    `label_share` of the gap between raw's and the control's medians."""
    for marker in rule["label_markers"]:
        arm, base, own = values(result, marker), values(raw, marker), values(control, marker)
        gap = rule["label_share"] * abs(statistics.median(base) - statistics.median(own))
        lower = rule["primary"][marker]["healthy"] == "lower"
        if (min(base) - max(arm) if lower else min(arm) - max(base)) < gap:
            return False
    return True


def judge(
    result: dict[str, Any], control: dict[str, Any], raw: dict[str, Any] | None, design: dict[str, Any]
) -> dict[str, Any]:
    """*No worse than the control*: every primary marker within its bound at every seed, and both guards hold;
    None where nothing fails but a guard is unknown."""
    rule = design["rule"]
    holds = {
        marker: all(low <= value <= high for value in values(result, marker))
        for marker, (low, high) in bounds(control, rule).items()
    }
    guard = guards(result, control, rule, design["target"]["concepts"])
    verdict: bool | None = False
    if all(holds.values()) and False not in guard.values():
        verdict = None if None in guard.values() else True
    return {
        "holds": holds,
        "guards": guard,
        "verdict": verdict,
        "reduces": None if raw is None else reduces(result, control, raw, rule),
    }


def scores(result: dict[str, Any], candidates: dict[str, list[Any]]) -> dict[str, bool]:
    """The candidate health bounds at the arm's worst seed: `max` (at most), `min` (at least), `range` (within)."""
    found = {}
    for marker, (kind, value) in candidates.items():
        seen = [v for final in finals(result) if (v := final.get(marker)) is not None]
        if not seen:
            continue
        if kind == "max":
            found[marker] = max(seen) <= value
        elif kind == "min":
            found[marker] = min(seen) >= value
        else:
            found[marker] = value[0] <= min(seen) and max(seen) <= value[1]
    return found


def adopt(design: dict[str, Any], judged: dict[str, dict[str, Any]], results: dict[str, dict[str, Any]]) -> str | None:
    """The adoption rule: an arm is adoptable only when it is no worse than the control and passes the hold-out;
    the cheapest family wins (`families`, in order), a tie to the higher median AMI with the documents; else none."""
    families = design["rule"]["families"]
    adoptable = [
        arm
        for arm in design["arms"]
        if arm.get("family") in families
        and judged.get(arm["name"], {}).get("verdict")
        and judged.get(f"{arm['name']}.holdout", {}).get("verdict")
    ]
    if not adoptable:
        return None

    def key(arm: dict[str, Any]) -> tuple[int, float]:
        ami = statistics.median(values(results[arm["name"]], "ami_documents"))
        return families.index(arm["family"]), -ami

    return str(min(adoptable, key=key)["name"])


def read(design: dict[str, Any], directory: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for arm in design["arms"]:
        for stem in (arm["name"], f"{arm['name']}.holdout"):
            if (path := directory / f"{stem}.json").exists():
                found[stem] = json.loads(path.read_text(encoding="utf-8"))
    return found


def decide(design: dict[str, Any], results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The bounds, each arm's judgement and the adopted arm; none while a control differs from the stack's numbers
    (its `expect`), since then the environment differs."""
    if failed := sorted(name for name, result in results.items() if result.get("control_passed") is False):
        raise SystemExit(f"no verdict: {', '.join(failed)} did not reproduce the stack's numbers")
    control = results[design["reference"]["arm"]]
    raw = results.get(design["rule"]["raw_arm"])
    judged = {name: judge(result, control, raw, design) for name, result in results.items()}
    for name, result in results.items():
        judged[name]["candidates"] = scores(result, design["candidates"])
    shown = {m: [None if math.isinf(v) else v for v in pair] for m, pair in bounds(control, design["rule"]).items()}
    return {"bounds": shown, "arms": judged, "adopted": adopt(design, judged, results)}


def table(design: dict[str, Any], results: dict[str, dict[str, Any]], decided: dict[str, Any]) -> str:
    """One row an arm: its family, cone ratio, factor and peers, each primary marker's range over the seeds, the
    verdict, the label and the hold-out."""
    primary = list(design["rule"]["primary"])
    head = ["arm", "family", "ρ", "factor", "peers", *primary, "no worse", "reduces", "hold-out"]
    lines = ["| " + " | ".join(head) + " |", "|---|---|" + "---:|" * (len(head) - 2)]
    for arm in design["arms"]:
        if (result := results.get(arm["name"])) is None:
            continue
        judged, holdout = decided["arms"][arm["name"]], decided["arms"].get(f"{arm['name']}.holdout")
        ranges = [f"{min(values(result, m))}–{max(values(result, m))}" for m in primary]
        cells = [
            arm["name"],
            arm.get("family", "control"),
            str(result["derived"]["rho"] or "—"),
            str(result["factor"] if result["factor"] is not None else "transfer"),
            str(result["peers"]),
            *ranges,
            {True: "yes", False: "no", None: "unknown"}[judged["verdict"]],
            {True: "yes", False: "no", None: "—"}[judged["reduces"]],
            "—" if holdout is None else {True: "yes", False: "no", None: "unknown"}[holdout["verdict"]],
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    results = read(design, args.dir)
    decided = decide(design, results)
    print(table(design, results, decided) if args.table else json.dumps(decided, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
