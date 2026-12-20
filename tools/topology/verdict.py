"""The pre-registered rule of the topology experiments over the arms' result files. #206
(`docs/plans/gemini-topology-experiments.md`, `design.json`): one-sided bounds from the control's seeds, the guards,
the verdict, the label for the report, the hold-out and the adoption order; and the scores of the candidate health
bounds, which gate nothing. #260 (`docs/plans/multilingual-topology-experiments.md`, `design-multilingual.json`, whose
rule has `grouping`): *multilingual-ready* against the reference of the same set, the screen of stage A, the choices
of B1 and B2, the hold-out of C, the pick of a `shape` grid and the winner's profiles. #272
(`docs/plans/entity-weight-experiments.md`, `design-entity.json`, whose rule has `entity`): the screen of the entity
weight's grid, its pick or none, and the pick's confirmation on each judged arm's seeds. The top level's balance
(`docs/plans/domain-balance-experiments.md`, `design-domains.json`, whose rule has `domains`): each level-2 arm against
the base on every graph and seed, and the passing arm that moves the fewest maps.

    verdict.py <design> <dir> [--table]           one JSON object (the bounds, each arm's judgement, the adopted arm or
                                                  none; for #260 the stages' choices; for #272 the pick and each
                                                  judged arm's rules; for the domains each arm's rules and the
                                                  pick), or with --table the table
    verdict.py <design> <dir> --shape <arm>       #260: the point of the arm's `shape` grid the rule picks
    verdict.py <design> <dir> --emit-profiles <out> <arm>
                                                  #260: the arm's growth profile (with its script means), analytics
                                                  profile and, where entities weigh, structural profile in the
                                                  services' `live.json` shape, its batch size and the product changes
                                                  it needs, in `<out>/<arm>.json`
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
from ig_graph.latent import EXACT

Bounds = dict[str, tuple[float, float]]
LEVELS = ("l1", "l2")
KEYS = ("lambda_ent", "resolution_l1", "resolution_l2")  # a point of the entity grid
SHOWN = (  # the markers of the pick and the base the entity decision shows, a seed each
    "communities_l1",
    "communities_l2",
    "ami_topic_l1",
    "ami_topic_l2",
    "ami_language_l1",
    "ami_language_l2",
    "entity_cohesion_l1",
    "entity_cohesion_l2",
    "cross_chunk_cohesion_l1",
    "cross_chunk_cohesion_l2",
    "entity_share",
)
ANSWER = {True: "yes", False: "no", None: "unknown"}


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
    ok = all(holds.values()) and False not in guard.values()
    return {
        "holds": holds,
        "guards": guard,
        "verdict": (None if None in guard.values() else True) if ok else False,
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


def grouping(result: dict[str, Any], rule: dict[str, Any], chosen: str) -> dict[str, bool]:
    """*By topic*, at every seed: level 1's `AMI_t` at least `ratio` × its `AMI_l`; the same at level 2 with `AMI_t`
    at least `l2_topic_floor`; level 2's communities within the set's `l2_range`."""
    rule, seen = rule["grouping"], finals(result)
    low, high = rule["l2_range"][chosen]
    return {
        "l1": all(f["ami_topic_l1"] >= rule["ratio"] * f["ami_language_l1"] for f in seen),
        "l2": all(
            f["ami_topic_l2"] >= rule["ratio"] * f["ami_language_l2"] and f["ami_topic_l2"] >= rule["l2_topic_floor"]
            for f in seen
        ),
        "l2_range": all(low <= f["communities_l2"] <= high for f in seen),
    }


def ready(
    result: dict[str, Any], reference: dict[str, Any], design: dict[str, Any], arm: dict[str, Any]
) -> dict[str, Any]:
    """*Multilingual-ready*: every primary marker within the reference's one-sided bound and every absolute floor
    at every seed, by topic, the concept count within its band of the reference's first seed (wider from
    `large_batch` rows a batch), and level 1's `AMI_t` not below the reference's lowest seed by more than
    `topic_margin`."""
    rule = design["rule"]
    holds = {
        marker: all(low <= value <= high for value in values(result, marker))
        for marker, (low, high) in bounds(reference, rule).items()
    }
    target, band = values(reference, "concepts")[0], rule["concepts_band"]
    low, high = rule["concepts_band_large"] if arm.get("batch_size", 0) >= rule["large_batch"] else (1 - band, 1 + band)
    guard = {
        "concepts": all(target * low <= c <= target * high for c in values(result, "concepts")),
        "topic": min(values(result, "ami_topic_l1")) >= min(values(reference, "ami_topic_l1")) - rule["topic_margin"],
    }
    floors, topic = scores(result, rule["absolute"]), grouping(result, rule, arm["set"])
    parts = [*holds.values(), *floors.values(), *topic.values(), *guard.values()]
    return {"holds": holds, "floors": floors, "grouping": topic, "guards": guard, "verdict": all(parts)}


def median(result: dict[str, Any], marker: str) -> float:
    return float(statistics.median(values(result, marker)))


def screen(design: dict[str, Any], arm: dict[str, Any], result: dict[str, Any]) -> bool:
    """Stage A: a control always goes on; a transform when its card's `X` is at least `x_floor` and its level 1 is
    not by language at any seed (`AMI_l` ≥ `ratio` × `AMI_t`, L3.1b's rule)."""
    if arm.get("family", "control") == "control":
        return True
    rule = design["rule"]
    by_language = any(f["ami_language_l1"] >= rule["grouping"]["ratio"] * f["ami_topic_l1"] for f in finals(result))
    return (result.get("card", {}).get("x_cross") or 0) >= rule["x_floor"] and not by_language


def pick_b1(design: dict[str, Any], judged: dict[str, Any], results: dict[str, Any], embedder: str) -> str | None:
    """B1: the cheapest multilingual-ready configuration (`b1_order` over the arms' families), a tie to the higher
    median `AMI_t` at level 1."""
    order = design["rule"]["b1_order"]
    found = [
        arm
        for arm in design["arms"]
        if arm.get("stage") == "B1"
        and arm.get("embedder") == embedder
        and arm.get("family") in order
        and judged.get(arm["name"], {}).get("verdict")
    ]
    best = min(
        found, key=lambda a: (order.index(a["family"]), -median(results[a["name"]], "ami_topic_l1")), default=None
    )
    return None if best is None else str(best["name"])


def pick_b2(design: dict[str, Any], judged: dict[str, Any], results: dict[str, Any], embedder: str) -> str | None:
    """B2: among the interleaved arms that are multilingual-ready, those whose median `AMI_t` at level 1 is within
    `b2_tolerance` of the best and whose first batch and later batches' 95th percentile keep their limits; the
    largest batch, a tie to the higher median `AMI_t`. An arm's times are its run alone's where it has one
    (`topology.py run --alone`), since a breach is measured again alone before it decides."""
    rule = design["rule"]
    ready_arms = [
        arm
        for arm in design["arms"]
        if arm.get("stage") == "B2"
        and arm.get("embedder") == embedder
        and arm.get("order") == "interleaved"
        and judged.get(arm["name"], {}).get("verdict")
    ]
    if not ready_arms:
        return None
    best = max(median(results[a["name"]], "ami_topic_l1") for a in ready_arms)
    timed = {a["name"]: results.get(f"{a['name']}.alone", results[a["name"]]) for a in ready_arms}
    kept = [
        a
        for a in ready_arms
        if median(results[a["name"]], "ami_topic_l1") >= best - rule["b2_tolerance"]
        and max(values(timed[a["name"]], "first_seconds")) <= rule["first_seconds"]
        and max(v or 0 for v in values(timed[a["name"]], "later_p95_seconds")) <= rule["later_p95_seconds"]
    ]
    chosen = max(kept, key=lambda a: (a["batch_size"], median(results[a["name"]], "ami_topic_l1")), default=None)
    return None if chosen is None else str(chosen["name"])


def pick_shape(
    points: list[dict[str, Any]], reference: dict[str, Any], design: dict[str, Any], arm: dict[str, Any]
) -> dict[str, Any] | None:
    """The `shape` point the rule picks: of the last step's points that are multilingual-ready on their one seed,
    the highest `AMI_t` − `AMI_l` at level 1."""
    last = max(point.get("step", 1) for point in points)
    passing = [
        point
        for point in points
        if point.get("step", 1) == last
        and ready({"runs": [{"curve": {"1": point}}]}, reference, design, arm)["verdict"]
    ]
    return max(passing, key=lambda p: p["ami_topic_l1"] - p["ami_language_l1"], default=None)


def decide_multilingual(design: dict[str, Any], results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Each arm's readiness against the reference of its set, stage A's screen, B1's and B2's choices per embedder
    and C's hold-out of B2's choice (the arm `like` it); none while a control differs from the stack's numbers."""
    if failed := sorted(name for name, result in results.items() if result.get("control_passed") is False):
        raise SystemExit(f"no verdict: {', '.join(failed)} did not reproduce the stack's numbers")
    judged: dict[str, Any] = {}
    for arm in design["arms"]:
        reference = results.get(design["reference"]["arms"].get(arm.get("set", ""), ""))
        if (result := results.get(arm["name"])) is not None and reference is not None:
            judged[arm["name"]] = ready(result, reference, design, result["arm"]) | {"gated": bool(result.get("gated"))}
    embedders = sorted({arm["embedder"] for arm in design["arms"] if "embedder" in arm})
    stage_a = [
        a["name"]
        for a in design["arms"]
        if a.get("stage") == "A" and a["name"] in results and screen(design, a, results[a["name"]])
    ]
    b1 = {e: pick_b1(design, judged, results, e) for e in embedders}
    b2 = {e: pick_b2(design, judged, results, e) for e in embedders}
    c_arms = [a for a in design["arms"] if a.get("stage") == "C"]  # a post-hoc arm like B2's choice decides nothing
    held = {
        e: next((judged.get(a["name"], {}).get("verdict") for a in c_arms if a.get("like") == b2[e]), None)
        for e in embedders
    }
    return {"arms": judged, "stage_a": stage_a, "b1": b1, "b2": b2, "c": held}


def table_multilingual(design: dict[str, Any], results: dict[str, dict[str, Any]], decided: dict[str, Any]) -> str:
    """One row an arm: its stage, embedder, set and batch size, the agreements' ranges over the seeds, the card's
    `X`, the health markers' ranges and the verdict."""
    markers = [
        "ami_topic_l1",
        "ami_language_l1",
        "ami_topic_l2",
        "ami_language_l2",
        "communities_l2",
        "giant_share",
        "isolated_share",
        "l1_l2_ratio",
        "concepts",
    ]
    head = ["arm", "stage", "embedder", "set", "batch", "X", *markers, "ready"]
    lines = ["| " + " | ".join(head) + " |", "|---|---|---|---|" + "---:|" * (len(head) - 4)]
    for arm in design["arms"]:
        if (result := results.get(arm["name"])) is None:
            continue
        judged = decided["arms"].get(arm["name"], {})
        cells = [
            arm["name"],
            arm.get("stage", "—"),
            arm.get("embedder", "—"),
            arm.get("set", "—"),
            str(result["arm"].get("batch_size", "stack")),
            str(result.get("card", {}).get("x_cross", "—")),
            *(f"{min(values(result, m))}–{max(values(result, m))}" for m in markers),
            ANSWER.get(judged.get("verdict"), "—") + (" (gated)" if judged.get("gated") else ""),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def emit_profiles(design: dict[str, Any], directory: Path, out: Path, name: str) -> Path:
    """The arm's configuration as the services take it: its growth values with the worker's exact modes and, for a
    static transform by script, its means as the profile's `script_means` (`ig_common.centring`); the analytics
    profile with its values; where the supergraph weighs entities (`lambda_ent` or the name term), the structural
    profile at its caps (`link_degree` = max(10, ⌊0.2·√N⌋), 04 §3.2); the batch size as
    `IG_INGESTION_SEAL_MAX_CHUNKS`; and the product changes the configuration needs before a deployment can take it."""
    result = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    arm, caps = result["arm"], result["caps"]
    listed = json.loads(files("ig_analytics").joinpath("profiles.json").read_text(encoding="utf-8"))
    analytics = {p["name"]: p["config"] for p in listed}[design["analytics_profile"]] | arm.get("analytics", {})
    growth = result["config"] | EXACT
    changes = []
    if arm.get("centre") == "static" and arm.get("by") == "script":
        with np.load(directory / f"{name}.means.npz") as means:  # the study's two scripts (`geometry.static_means`)
            growth["script_means"] = {s.upper(): means[s].tolist() for s in ("latin", "cyrillic")}
    elif arm.get("centre"):
        changes.append("a transform the product lacks: it centres by script only (ig_common.centring, 04 §3.3 3c)")
    if arm.get("name_weight"):
        changes.append("the name layer's term in the supergraph's weight (ig_analytics.supergraph, 05 A-2)")
    profiles = [
        {"kind": "growth", "name": f"{arm.get('embedder', 'arm')}-multilingual", "config": growth},
        {"kind": "analytics", "name": "multilingual", "config": analytics},
    ]
    if analytics["lambda_ent"] or arm.get("name_weight"):  # without either, entities move no community
        link = max(10, math.floor(0.2 * math.sqrt(result["rows"])))
        structural = {"mode": "absolute", "max_degree": caps[0], "link_degree": link, "bridge_degree": caps[1]}
        profiles.append({"kind": "structural", "name": "multilingual", "config": structural})
    found = {
        "arm": name,
        "profiles": profiles,
        "IG_INGESTION_SEAL_MAX_CHUNKS": arm.get("batch_size"),
        "product_changes": changes,
    }
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.json"
    path.write_text(json.dumps(found, indent=1), encoding="utf-8")
    return path


def stem(design: dict[str, Any], name: str, seed: int | None) -> str:
    """The file stem of an arm's graph and grid of one seed: the arm's name for the design's first seed or none
    named, `<arm>.<seed>` for another."""
    return name if seed in (None, design["seeds"][0]) else f"{name}.{seed}"


def wrapped(points: list[dict[str, Any]]) -> dict[str, Any]:
    """Points, one a seed, as a result's runs, as `ready` reads them."""
    return {"runs": [{"curve": {"1": point}} for point in points]}


def moved(pairs: list[tuple[dict[str, Any], dict[str, Any]]], marker: str, less: str | None = None) -> float:
    """The median over the seeds of a marker's change from the base to the point, or of its difference with `less`."""

    def value(found: dict[str, Any]) -> float:
        return float(found[marker]) - (float(found[less]) if less else 0.0)

    return statistics.median(value(point) - value(base) for point, base in pairs)


def holds(
    points: list[dict[str, Any]],
    bases: list[dict[str, Any]],
    design: dict[str, Any],
    arm: dict[str, Any],
    rule: dict[str, Any],
) -> dict[str, bool]:
    """The entity rules of a point against the base, a seed each, both on one graph: (1) `ready`, every part the
    base passes; (2) each level's `AMI_t` and (3) its `AMI_t` − `AMI_l`, the median change within `topic` and
    `balance`; (4) level 2's median count at least the base's, and at every seed at least the lesser of the base's
    less one and the set's topic count (on one seed: the base's or more); (5) each level's entity cohesion within
    `cohesion` of the base's at every seed. `rule` holds the three tolerances."""
    pairs = list(zip(points, bases, strict=True))
    mine, own = ready(wrapped(points), wrapped(bases), design, arm), ready(wrapped(bases), wrapped(bases), design, arm)
    parts = ("holds", "floors", "grouping", "guards")
    topics = len(design["sets"][arm["set"]]["topics"])
    counts = [(point["communities_l2"], base["communities_l2"]) for point, base in pairs]  # a median may be a half
    return {
        "ready": all(mine[part][key] or not own[part][key] for part in parts for key in own[part]),
        "topic": all(moved(pairs, f"ami_topic_{level}") >= -rule["topic"] for level in LEVELS),
        "balance": all(
            moved(pairs, f"ami_topic_{level}", f"ami_language_{level}") >= -rule["balance"] for level in LEVELS
        ),
        "level2": statistics.median(p for p, _ in counts) >= statistics.median(b for _, b in counts)
        and all(p >= min(b - 1, topics) for p, b in counts),
        "cohesion": all(
            point[f"entity_cohesion_{level}"] - base[f"entity_cohesion_{level}"] >= -rule["cohesion"]
            for point, base in pairs
            for level in LEVELS
        ),
    }


def score(point: dict[str, Any]) -> float:
    """A point's entity score: the mean of its two levels' entity cohesion."""
    return (float(point["entity_cohesion_l1"]) + float(point["entity_cohesion_l2"])) / 2


def at(grid: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
    """The grid's point of the analytics values."""
    return next(point for point in grid if all(point[key] == values[key] for key in KEYS))


def gain(grid: list[dict[str, Any]], point: dict[str, Any], design: dict[str, Any], arm: dict[str, Any]) -> float:
    """A point's score less the highest score of its graph's weight-0 points that hold against the base: a gain the
    resolutions alone give does not count, and a weight-0 map that fails the rules does not raise the bar."""
    rule = design["rule"]["entity"]
    base = at(grid, rule["base"])
    zero = [q for q in grid if q["lambda_ent"] == 0 and all(holds([q], [base], design, arm, rule).values())]
    return score(point) - max(score(q) for q in zero)


def pick_entity(
    design: dict[str, Any], grids: dict[str, list[dict[str, Any]]], arms: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The screen on the first seed's grids of the `screen` arms: the points with weight that hold on every one of
    them, with the next larger weight at the same resolutions holding too, and whose gain on the first is at least
    `gain`; the highest gain, within `tie` of it the smaller weight, then the resolutions nearer the base's. No pick
    keeps weight 0."""
    rule = design["rule"]["entity"]
    (lead, *_), base = rule["screen"], rule["base"]
    weights = sorted({point["lambda_ent"] for point in grids[lead]})

    def holding(values: dict[str, Any]) -> bool:
        return all(
            all(holds([at(grids[n], values)], [at(grids[n], base)], design, arms[n], rule).values())
            for n in rule["screen"]
        )

    found = []
    for point in grids[lead]:
        values, step = {key: point[key] for key in KEYS}, weights.index(point["lambda_ent"]) + 1
        if values["lambda_ent"] == 0 or step == len(weights) or not holding(values):
            continue
        if holding(values | {"lambda_ent": weights[step]}):
            found.append({"gain": round(gain(grids[lead], point, design, arms[lead]), 4)} | values)
    kept = [c for c in found if c["gain"] >= rule["gain"]]
    best = max((c["gain"] for c in kept), default=None)

    def near(c: dict[str, Any]) -> tuple[float, ...]:
        apart = abs(c["resolution_l1"] - base["resolution_l1"]) + abs(c["resolution_l2"] - base["resolution_l2"])
        return c["lambda_ent"], apart, c["resolution_l1"], c["resolution_l2"]

    chosen = None if best is None else min((c for c in kept if c["gain"] >= best - rule["tie"]), key=near)
    return {"pick": None if chosen is None else {key: chosen[key] for key in KEYS}, "candidates": found}


def confirm(
    design: dict[str, Any], grids: list[list[dict[str, Any]]], arm: dict[str, Any], pick: dict[str, Any], gains: bool
) -> dict[str, Any]:
    """The pick against the base on each seed's grid of one arm: the rules over the seeds and, where the arm decides
    (`gains`), the gain, its median at least `gain` and above 0 at every seed."""
    rule = design["rule"]["entity"]
    points, bases = [at(grid, pick) for grid in grids], [at(grid, rule["base"]) for grid in grids]
    found = holds(points, bases, design, arm, rule)
    seen = [round(gain(grid, point, design, arm), 4) for grid, point in zip(grids, points, strict=True)]
    if gains:
        found["gain"] = statistics.median(seen) >= rule["gain"] and min(seen) > 0
    shown = [
        {"pick": {m: p[m] for m in SHOWN}, "base": {m: b[m] for m in SHOWN}} for p, b in zip(points, bases, strict=True)
    ]
    return {"rules": found, "gains": seen, "seeds": shown, "verdict": all(found.values())}


def decide_entity(design: dict[str, Any], results: dict[str, dict[str, Any]], directory: Path) -> dict[str, Any]:
    """#272's decision: the screen's pick or none (weight 0 kept), then the pick's confirmation on every `decides` and
    `guards` arm whose result and seeds' grids (`<arm>[.<seed>].shape.json`) are there. The adoption is proposed when
    every such arm passes, open while one is missing, and refused at the first that fails; none while a control
    differs from its saved numbers."""
    if failed := sorted(name for name, result in results.items() if result.get("control_passed") is False):
        raise SystemExit(f"no verdict: {', '.join(failed)} did not reproduce the saved numbers")
    rule = design["rule"]["entity"]
    grids, arms = {}, {}
    for name in dict.fromkeys([*rule["screen"], *rule["decides"], *rule["guards"]]):
        paths = [directory / f"{stem(design, name, seed)}.shape.json" for seed in design["seeds"]]
        if name in results and all(path.exists() for path in paths):
            grids[name] = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
            arms[name] = results[name]["arm"]
    if missing := [name for name in rule["screen"] if name not in grids]:
        raise SystemExit(f"no screen: {', '.join(missing)} has no result or grids")
    screened = pick_entity(design, {name: grids[name][0] for name in rule["screen"]}, arms)
    judged = [*rule["decides"], *rule["guards"]]
    found = {
        name: confirm(design, grids[name], arms[name], screened["pick"], name in rule["decides"])
        for name in judged
        if name in grids and screened["pick"] is not None
    }
    open_arms = [name for name in judged if name not in found]
    refused = screened["pick"] is None or not all(arm["verdict"] for arm in found.values())
    return screened | {"arms": found, "open": open_arms, "adopt": False if refused else None if open_arms else True}


def decide_domains(design: dict[str, Any], results: dict[str, dict[str, Any]], directory: Path) -> dict[str, Any]:
    """The top level's balance: each arm against the base on every graph's seeds (`<graph>[.<seed>].shape.json`),
    by the entity rules (`holds`, the tolerances of `domains`) and the share, no level-2 community over `share` of the
    memberships at any seed; an arm passes where every graph holds. The pick is the passing arm that moves the fewest
    maps (a graph's seed whose level 2 differs from the base's), a tie to the earlier arm; none where no arm passes."""
    if failed := sorted(name for name, result in results.items() if result.get("control_passed") is False):
        raise SystemExit(f"no verdict: {', '.join(failed)} did not reproduce the saved numbers")
    rule = design["rule"]["domains"]
    keys = list(rule["base"])
    grids = {
        name: [
            json.loads((directory / f"{stem(design, name, seed)}.shape.json").read_text(encoding="utf-8"))
            for seed in design["seeds"]
        ]
        for name in rule["graphs"]
    }

    def found(grid: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
        return next(point for point in grid if all(point[key] == values[key] for key in keys))

    shown = ("communities_l2", "l2_largest_share", "ami_topic_l2", "ami_language_l2")
    arms = []
    for values in rule["arms"]:
        judged, moved = {}, 0
        for name, seeds in grids.items():
            points, bases = [found(g, values) for g in seeds], [found(g, rule["base"]) for g in seeds]
            judged[name] = holds(points, bases, design, results[name]["arm"], rule) | {
                "share": all(p["l2_largest_share"] <= rule["share"] for p in points)
            }
            moved += sum(any(p[m] != b[m] for m in shown) for p, b in zip(points, bases, strict=True))
        arms.append(
            {
                "values": values,
                "graphs": judged,
                "moved": moved,
                "verdict": all(all(rules.values()) for rules in judged.values()),
            }
        )
    passing = [arm for arm in arms if arm["verdict"]]
    pick = min(passing, key=lambda arm: arm["moved"])["values"] if passing else None  # min keeps the earlier
    return {"arms": arms, "pick": pick}


def read(design: dict[str, Any], directory: Path) -> dict[str, dict[str, Any]]:
    found = {}
    for arm in design["arms"]:
        for stem in (arm["name"], f"{arm['name']}.holdout", f"{arm['name']}.alone"):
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
            ANSWER[judged["verdict"]],
            {True: "yes", False: "no", None: "—"}[judged["reduces"]],
            "—" if holdout is None else ANSWER[holdout["verdict"]],
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("--table", action="store_true")
    parser.add_argument("--shape", metavar="ARM")
    parser.add_argument("--emit-profiles", nargs=2, metavar=("OUT", "ARM"))
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    results = read(design, args.dir)
    if args.emit_profiles:
        print(emit_profiles(design, args.dir, Path(args.emit_profiles[0]), args.emit_profiles[1]))
        return 0
    if args.shape:
        arm = results[args.shape]["arm"]
        points = json.loads((args.dir / f"{args.shape}.shape.json").read_text(encoding="utf-8"))
        reference = results[design["reference"]["arms"][arm["set"]]]
        print(json.dumps(pick_shape(points, reference, design, arm), indent=1))
        return 0
    if "entity" in design["rule"]:
        print(json.dumps(decide_entity(design, results, args.dir), indent=1))
        return 0
    if "domains" in design["rule"]:
        print(json.dumps(decide_domains(design, results, args.dir), indent=1))
        return 0
    if "grouping" in design["rule"]:
        found = decide_multilingual(design, results)
        print(table_multilingual(design, results, found) if args.table else json.dumps(found, indent=1))
        return 0
    decided = decide(design, results)
    print(table(design, results, decided) if args.table else json.dumps(decided, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
