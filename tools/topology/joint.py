"""The joint calibration of the multilingual map (#278; the design and its rules in
`docs/plans/joint-calibration-experiments.md`, every parameter in `design-joint.json`): the extractor's confidence
threshold and the analytics entity weight, picked together over the saved graphs' named grids (`topology.py shape
--grid`), each rule fixed before its stage is read.

    joint.py noise <design> <dir>         stage 0: each threshold's gain and cohesion tolerance, and each set's
                                          tolerance for a fall of topic agreement or balance, from the `noise` grids;
                                          `<dir>/noise.json`
    joint.py shortlist <design> <dir>     stage 2: the thresholds a collapse on the public check (`<dir>/
                                          extraction.json`) or a starved layer excludes, and the shortlist;
                                          `<dir>/shortlist.json`
    joint.py decide <design> <dir>        stage 3 on the `joint` grids: the weights a threshold still needs, the
                                          candidates, the pick and its refinement; then, on the `check` and `off`
                                          grids where they are there, the hold-out, the scale gate, the guard and the
                                          growth-rule probe; `<dir>/decision.json`
    joint.py compare <design> <old> <new> <out>
                                          controls 1 and 2: on the texts both exports hold, the vectors' cosine and the
                                          mention links per chunk, the new export's kept at the base threshold, against
                                          the design's `controls`; `<out>` is `<dir>/compare.json`
    joint.py borrow <vectors> <donor> <out>
                                          another load's links on the rows of the same texts; the rows left without
                                          one are counted, and their documents named

A grid is an arm's points on each of the design's seeds (`<arm>[.<seed>].<grid>.shape.json`). Every number a rule
reads is the design's or a stage's file; `verdict.holds` is the rules of #272 and #276, reused as it is. No stage runs
while a control has not passed (`controls`).
"""

from __future__ import annotations

import argparse
import functools
import itertools
import json
import operator
import statistics
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import topology
import verdict
from entity_layer import borrowed, kept
from geometry import unit

Grids = dict[str, list[list[dict[str, Any]]]]  # an arm's grid on each seed
LEVELS = verdict.LEVELS


def at(grid: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, Any]:
    """The grid's point of `values`, every key equal; a key a point does not hold reads as none."""
    for point in grid:
        if all(point.get(key) == value for key, value in values.items()):
            return point
    raise KeyError(values)


def balance(point: dict[str, Any], level: str) -> float:
    return float(point[f"ami_topic_{level}"]) - float(point[f"ami_language_{level}"])


def noise(rule: dict[str, Any], gains: Grids, falls: Grids) -> dict[str, Any]:
    """Stage 0, on weight-0 maps detected at several detection seeds, the threshold scoring the held-out halves:
    - `gain`, per threshold: the `quantile` of the median over a set's graphs of the score's difference between two
      seeds (`draws` draws), the larger over the `gains` sets, at least `floor_gain`; the null of stage 3's gain;
    - `cohesion`, per threshold: the `quantile` of a level's difference between two seeds on one graph, the largest
      over the levels and sets, at least `floor_cohesion`; the null of rule 5, which is read seed by seed;
    - `fall`, per `falls` set: as `gain`, for each level's topic agreement and balance, the largest, at most
      `cap_fall`; a change that small is no fall.

    With a `block` above 1 (`docs/plans/scale-rehearsal-experiments.md`), a difference is between the medians of two
    disjoint blocks of that many seeds, as a rule reads a map detected at that many seeds; the grids may be keyed by
    another value than the threshold (`key`)."""
    rng, q = np.random.default_rng(rule["seed"]), rule["quantile"]
    block, key = rule.get("block", 1), rule.get("key", "threshold")

    def matrix(
        grids: list[list[dict[str, Any]]], threshold: float, value: Callable[[dict[str, Any]], float]
    ) -> np.ndarray:
        rows = [{p["seed"]: value(p) for p in grid if p[key] == threshold} for grid in grids]
        return np.array([[row[seed] for seed in sorted(rows[0])] for row in rows])

    def blocks(found: np.ndarray) -> np.ndarray:
        """`draws` differences per graph between the medians of two disjoint blocks of its seeds."""
        graphs, seeds = found.shape
        order = rng.permuted(np.broadcast_to(np.arange(seeds), (rule["draws"], graphs, seeds)), axis=2)
        held = np.take_along_axis(np.broadcast_to(found, order.shape), order[..., : 2 * block], axis=2)
        return np.asarray(np.median(held[..., :block], axis=2) - np.median(held[..., block:], axis=2))

    def null(found: np.ndarray) -> float:
        if block > 1:
            return float(np.quantile(np.median(blocks(found), axis=1), q))
        graphs, seeds = found.shape
        first = rng.integers(0, seeds, (rule["draws"], graphs))
        second = (first + rng.integers(1, seeds, first.shape)) % seeds  # another seed of the same graph
        rows = np.arange(graphs)
        return float(np.quantile(np.median(found[rows, first] - found[rows, second], axis=1), q))

    def pairs(found: np.ndarray) -> float:
        if block > 1:
            return float(np.quantile(blocks(found), q))
        return float(np.quantile([a - b for row in found for a, b in itertools.permutations(row, 2)], q))

    gain, cohesion = {}, {}
    thresholds = sorted({p[key] for grids in gains.values() for p in grids[0]})
    for t in thresholds:
        nulls = [null(matrix(grids, t, verdict.score)) for grids in gains.values()]
        seen = [
            pairs(matrix(grids, t, operator.itemgetter(f"entity_cohesion_{level}")))
            for grids in gains.values()
            for level in LEVELS
        ]
        gain[str(t)] = round(max(rule["floor_gain"], *nulls), 4)
        cohesion[str(t)] = round(max(rule["floor_cohesion"], *seen), 4)
    fall = {}
    for arm, grids in falls.items():
        t = min(p[key] for p in grids[0])  # at weight 0 the map does not read the threshold, nor the kernel
        markers: list[Callable[[dict[str, Any]], float]] = []
        for level in LEVELS:
            markers += [operator.itemgetter(f"ami_topic_{level}"), functools.partial(balance, level=level)]
        fall[arm] = round(min(rule["cap_fall"], max(0.0, *(null(matrix(grids, t, m)) for m in markers))), 4)
    return {"gain": gain, "cohesion": cohesion, "fall": fall}


def shortlist(rule: dict[str, Any], extraction: dict[str, Any], grids: Grids) -> dict[str, Any]:
    """Stage 2: a threshold is out on a collapse (its F1 on one of `languages` below `collapse` × the base
    threshold's) or a starved layer (on one of the `arms`, the median share of concepts with an entity edge below
    `starved` × the base's); the rest are ranked by the entity term's topic precision, the lower of the arms'
    medians, a tie to the threshold nearer the base. The shortlist is the base and the `others` best."""
    f1, base = extraction["f1"], rule["base"]

    def median(arm: str, t: float, key: str) -> float:
        found = [at(grid, {"threshold": t})["card"][key] for grid in grids[arm]]
        return float(statistics.median(-1.0 if value is None else value for value in found))

    excluded: dict[str, list[str]] = {}
    for t in rule["thresholds"]:
        why = []
        if any(f1[lang][str(t)] < rule["collapse"] * f1[lang][str(base)] for lang in rule["languages"]):
            why.append("collapse")
        if any(
            median(arm, t, "entity_concepts") < rule["starved"] * median(arm, base, "entity_concepts")
            for arm in rule["arms"]
        ):
            why.append("starved")
        if why:
            excluded[str(t)] = why
    rank = {
        t: min(median(arm, t, "topic_precision_entity") for arm in rule["arms"])
        for t in rule["thresholds"]
        if str(t) not in excluded and t != base
    }
    others = sorted(rank, key=lambda t: (-rank[t], abs(t - base)))[: rule["others"]]
    return {
        "excluded": excluded,
        "precision": {str(t): round(v, 4) for t, v in rank.items()},
        "shortlist": [base, *others],
    }


def weights(
    listed: list[float], shares: dict[float, float], reach: float, cap: float
) -> tuple[list[float], float | None]:
    """A threshold's weights: the design's list, then by doubling its largest, up to `cap`, until the entity share (on
    the first selection set, `shares` by weight) reaches `reach`; and the next weight the grid still lacks, if any."""
    found = list(listed)
    if missing := [w for w in found if w not in shares]:
        return found, missing[0]
    while shares[found[-1]] < reach and (following := round(2 * found[-1], 6)) <= cap:
        if following not in shares:
            return found, following
        found.append(following)
    return found, None


def assess(
    design: dict[str, Any],
    noise: dict[str, Any],
    grids: Grids,
    arm: dict[str, Any],
    values: dict[str, Any],
    base: dict[str, Any],
) -> dict[str, Any]:
    """A point on one set's seeds: rules 1 to 5 against the base (`verdict.holds`, rule 5 at the threshold's
    cohesion tolerance), rule 6 (no level-2 community over `share` of the memberships at any seed, where the base meets
    that), and on a set with a fall tolerance, topic agreement and balance not below the base's by more than it; the
    median gain over the point's own weight-0 map, score, balance change and entity share. The rule's `key` (the
    threshold by default) names the value the tolerances are kept by, and its `zero` the values of the weight-0 map."""
    rule = design["rule"]["joint"]
    points = [at(grid, values) for grid in grids[arm["name"]]]
    bases = [at(grid, base) for grid in grids[arm["name"]]]
    zeros = [at(grid, values | rule.get("zero", {"lambda_ent": 0})) for grid in grids[arm["name"]]]
    tolerances = {
        "topic": rule["topic"],
        "balance": rule["balance"],
        "cohesion": noise["cohesion"][str(values[rule.get("key", "threshold")])],
    }
    rules = verdict.holds(points, bases, design, arm, tolerances)
    bound = rule["share"]
    rules["share"] = all(p["l2_largest_share"] <= bound for p in points) or any(
        b["l2_largest_share"] > bound for b in bases
    )
    pairs = list(zip(points, bases, strict=True))
    if (fall := noise["fall"].get(arm["name"])) is not None:
        rules["fall"] = all(
            verdict.moved(pairs, f"ami_topic_{level}") >= -fall
            and verdict.moved(pairs, f"ami_topic_{level}", f"ami_language_{level}") >= -fall
            for level in LEVELS
        )
    return {
        "rules": rules,
        "holds": all(rules.values()),
        "gain": round(
            statistics.median(verdict.score(p) - verdict.score(z) for p, z in zip(points, zeros, strict=True)), 4
        ),
        "score": round(statistics.median(verdict.score(p) for p in points), 4),
        "balance": round(
            statistics.mean(verdict.moved(pairs, f"ami_topic_{lv}", f"ami_language_{lv}") for lv in LEVELS), 4
        ),
        "share": round(statistics.median(float(p["entity_share"]) for p in points), 4),
    }


def candidate(
    design: dict[str, Any], noise: dict[str, Any], grids: Grids, arms: dict[str, Any], values: dict[str, Any]
) -> dict[str, Any]:
    """A point on the selection sets against today's map at its threshold: a candidate when it holds on every one,
    its median gain is at least the threshold's tolerance on each `selection` set and 0 or more on each twin; its
    strength is the lower selection gain over the tolerance, its balance the mean change on the sets with a fall
    tolerance, its share the first selection set's."""
    rule = design["rule"]["joint"]
    key = rule.get("key", "threshold")
    chosen, tolerance = rule["pick"], noise["gain"][str(values[key])]
    base = rule["base"] | {key: values[key]}
    found = {
        name: assess(design, noise, grids, arms[name], values, base)
        for name in [*chosen["selection"], *chosen["twins"]]
    }
    ok = all(f["holds"] for f in found.values())
    ok = ok and all(found[name]["gain"] >= tolerance for name in chosen["selection"])
    ok = ok and all(found[name]["gain"] >= 0 for name in chosen["twins"])
    return values | {
        "candidate": ok,
        "strength": round(min(found[name]["gain"] for name in chosen["selection"]) / tolerance, 3),
        "balance": round(statistics.mean(found[name]["balance"] for name in found if name in noise["fall"]), 4),
        "share": found[chosen["selection"][0]]["share"],
        "arms": found,
    }


def pick(
    design: dict[str, Any],
    noise: dict[str, Any],
    thresholds: list[float],
    grids: Grids,
    arms: dict[str, Any],
    listed: list[float] | None = None,
) -> dict[str, Any]:
    """Stage 3 at today's resolutions: each shortlisted threshold's weights (`weights`); the candidates; among those
    within `near` of the best strength, the higher balance (equal within the largest fall tolerance), then the smaller
    entity share, the higher strength and the threshold nearer the base. No candidate: no pick, weight 0 kept. While a
    threshold lacks a weight (`extend`), there is no pick yet; a threshold whose share stays under the mark at the cap
    is `short`, judged on the weights tried."""
    rule = design["rule"]["joint"]
    chosen, base = rule["pick"], rule["base"]
    today = {"resolution_l1": base["resolution_l1"], "resolution_l2": base["resolution_l2"]}
    lead = grids[chosen["selection"][0]]
    seen, extend, short = [], {}, []
    for t in thresholds:
        shares = {
            p["lambda_ent"]: statistics.median(
                at(grid, {"threshold": t, "lambda_ent": p["lambda_ent"]} | today)["entity_share"] for grid in lead
            )
            for p in lead[0]
            if p["threshold"] == t and all(p[key] == value for key, value in today.items())
        }
        listing = chosen["weights"] if listed is None else listed
        found, need = weights(listing, shares, chosen["share_reach"], chosen["weight_cap"])
        if need is not None:
            extend[str(t)] = need
            continue
        if shares[found[-1]] < chosen["share_reach"]:
            short.append(str(t))
        seen += [
            candidate(design, noise, grids, arms, {"threshold": t, "lambda_ent": w} | today) for w in found if w > 0
        ]
    kept_points = [c for c in seen if c["candidate"]]
    result: dict[str, Any] = {"candidates": kept_points, "points": seen, "extend": extend, "short": short, "pick": None}
    if extend or not kept_points:
        return result
    best = max(c["strength"] for c in kept_points)
    near = [c for c in kept_points if c["strength"] >= chosen["near"] * best]
    top, spread = max(c["balance"] for c in near), max(noise["fall"].values())
    tied = [c for c in near if c["balance"] >= top - spread]
    won = min(tied, key=lambda c: (c["share"], -c["strength"], abs(c["threshold"] - base["threshold"])))
    return result | {"pick": {"threshold": won["threshold"], "lambda_ent": won["lambda_ent"]}}


def refine(
    design: dict[str, Any], noise: dict[str, Any], picked: dict[str, Any], grids: Grids, arms: dict[str, Any]
) -> dict[str, Any]:
    """The pick at one step of each resolution around today's (`refine`), each against today's map and gaining over
    its own weight-0 map: a neighbour replaces today's resolutions only when it is a candidate and, on each selection
    set, both its gain and its score exceed the unrefined pick's by more than the gain tolerance; of several, the one
    whose smallest rise, of gain and score on the selection sets, is largest. `need` lists the neighbours the grids
    still lack."""
    rule = design["rule"]["joint"]
    base, tolerance = rule["base"], noise["gain"][str(picked["threshold"])]
    today = picked | {"resolution_l1": base["resolution_l1"], "resolution_l2": base["resolution_l2"]}
    unrefined = candidate(design, noise, grids, arms, today)
    steps = [("resolution_l1", r) for r in rule["refine"]["resolution_l1"]]
    steps += [("resolution_l2", r) for r in rule["refine"]["resolution_l2"]]
    found, need = [], []
    for key, value in steps:
        values = today | {key: value}
        try:
            judged = candidate(design, noise, grids, arms, values)
        except KeyError:
            need.append(values)
            continue
        rises = [
            min(judged["arms"][n][m] - unrefined["arms"][n][m] for m in ("gain", "score"))
            for n in rule["pick"]["selection"]
        ]
        found.append({"values": values, "candidate": judged["candidate"], "rise": round(min(rises), 4)})
        found[-1]["replaces"] = judged["candidate"] and min(rises) > tolerance
    replacing = [n for n in found if n["replaces"]]
    chosen = max(replacing, key=lambda n: n["rise"])["values"] if replacing and not need else today
    return {"pick": chosen, "unrefined": unrefined, "neighbours": found, "need": need}


def check(
    design: dict[str, Any], noise: dict[str, Any], picked: dict[str, Any], grids: Grids, arms: dict[str, Any]
) -> dict[str, Any]:
    """The fixed pick against today's map on the sets that did not choose it: the hold-out (`gain` sets: holds, a
    median gain of at least the tolerance; `twins`: holds, a gain of 0 or more; `holds` sets: holds), the scale gate
    (holds, and an entity share of at least `keep` × the reference set's at the same values) and the guard (holds).
    A set without grids is `open`, and the part it belongs to unknown. The values are proposed when all three pass."""
    rule = design["rule"]["joint"]
    tolerance = noise["gain"][str(picked["threshold"])]
    base = rule["base"] | {"threshold": picked["threshold"]}
    names = [*rule["holdout"]["gain"], *rule["holdout"]["twins"], *rule["holdout"]["holds"]]
    names += [*rule["scale"]["arms"], *rule["guard"]]
    found = {name: assess(design, noise, grids, arms[name], picked, base) for name in names if name in grids}
    passed = {name: f["holds"] for name, f in found.items()}
    for name in rule["holdout"]["gain"]:
        passed[name] = passed.get(name, False) and found[name]["gain"] >= tolerance
    for name in rule["holdout"]["twins"]:
        passed[name] = passed.get(name, False) and found[name]["gain"] >= 0
    for name, reference in rule["scale"]["arms"].items():
        if name in found:
            own = statistics.median(float(at(g, picked)["entity_share"]) for g in grids[reference])
            passed[name] = passed[name] and found[name]["share"] >= rule["scale"]["keep"] * own
    open_arms = [name for name in names if name not in grids]

    def part(listed: list[str]) -> bool | None:
        return None if any(name in open_arms for name in listed) else all(passed[name] for name in listed)

    holdout = part([*rule["holdout"]["gain"], *rule["holdout"]["twins"], *rule["holdout"]["holds"]])
    scale, guard = part(list(rule["scale"]["arms"])), part(rule["guard"])
    return {
        "arms": found,
        "passed": passed,
        "open": open_arms,
        "holdout": holdout,
        "scale": scale,
        "guard": guard,
        "propose": None if None in (holdout, scale, guard) else bool(holdout and scale and guard),
    }


def probe(
    design: dict[str, Any],
    noise: dict[str, Any],
    picked: dict[str, Any] | None,
    checks: Grids,
    offs: Grids,
    arms: dict[str, Any],
) -> dict[str, Any]:
    """The growth-rule probe, which decides nothing in this round: with the share bound off (`offs`), the largest
    level-2 community's share under today's means against the set's own; and the pick's rules, if there is a pick, on
    the graphs centred by the set's own means and its first rows' (`checks`). The trigger for a round of its own: a
    share lower under the set's own means by at least `fall` and by more than the `spread` set's range over its seeds,
    or a pick that fails on either graph."""
    rule = design["rule"]["joint"]
    chosen = rule["probe"]
    off = {"threshold": (picked or rule["base"])["threshold"], "lambda_ent": 0, "max_share_l2": None}

    def largest(name: str) -> list[float]:
        return [float(at(grid, off)["l2_largest_share"]) for grid in offs[name]]

    spread = max(largest(chosen["spread"])) - min(largest(chosen["spread"]))
    falls = {
        own: round(statistics.median(largest(name)) - statistics.median(largest(own)), 4)
        for name, (own, _) in chosen["arms"].items()
    }
    base = rule["base"] | {"threshold": off["threshold"]}
    held = (
        {}
        if picked is None
        else {
            name: assess(design, noise, checks, arms[name], picked, base)["holds"]
            for pair in chosen["arms"].values()
            for name in pair
        }
    )
    lower = any(fall >= chosen["fall"] and fall > spread for fall in falls.values())
    return {"falls": falls, "spread": round(spread, 4), "holds": held, "trigger": lower or not all(held.values())}


def borrow(vectors: Path, donor: Path, out: Path) -> dict[str, Any]:
    """`vectors`' rows with `donor`'s links (`entity_layer.borrowed`), written to `out`; the rows left without links
    and their documents."""
    with np.load(vectors) as loaded, np.load(donor) as given:
        data = dict(loaded)
        found, missing = borrowed(data, dict(given))
    np.savez_compressed(out, **found)
    documents = sorted({str(data["titles"][d]) for d in data["documents"][missing].tolist()})
    return {"rows_without_links": len(missing), "documents": documents}


def controls(design: dict[str, Any], directory: Path) -> None:
    """Every stage refuses while a control has not passed (the plan's «Controls»): 1 and 2 (`compare.json`), 3
    (`same.json`), the stack check (its `expect`, committed after the load, and its result) and every arm with an
    `expect` whose result is there (the guard's, against #272's graphs). Control 5 stops `run` itself."""

    def read(name: str) -> dict[str, Any]:
        path = directory / f"{name}.json"
        found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return found

    if unset := [a["name"] for a in design["arms"] if a.get("stage") == "control" and "expect" not in a]:
        raise SystemExit(f"no stage: {', '.join(unset)} has no expect: commit the stack's numbers first")
    failed = [f"{name}.json" for name in ("compare", "same") if read(name).get("passed") is not True]
    failed += [
        arm["name"]
        for arm in design["arms"]
        if "expect" in arm
        and (arm.get("stage") == "control" or (directory / f"{arm['name']}.json").exists())
        and read(arm["name"]).get("control_passed") is not True
    ]
    if failed:
        raise SystemExit(f"no stage: {', '.join(failed)} not passed")


def compare(old: dict[str, Any], new: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any]:
    """Controls 1 and 2 on the texts both exports hold: the lowest cosine between a text's two vectors, at least
    `cosine`, and the share of its chunks whose mention links number the same, at least `links_equal`, the new
    export's kept at the base threshold; and the documents of `old` none of whose texts `new` holds."""
    controls, threshold = rule["controls"], rule["base"]["threshold"]
    index = {text: row for row, text in enumerate(new["hashes"].tolist())}
    rows = [(row, index[text]) for row, text in enumerate(old["hashes"].tolist()) if text in index]
    mine, theirs = (np.array(side) for side in zip(*rows, strict=True))
    cosine = np.sum(unit(old["x"][mine].astype(np.float64)) * unit(new["x"][theirs].astype(np.float64)), axis=1)

    def counts(data: dict[str, Any]) -> np.ndarray:
        links = data["links"]
        return np.bincount(links[links[:, 2] == 0][:, 0], minlength=len(data["x"]))

    before, after = counts(old)[mine], counts(kept(new, threshold))[theirs]
    held, equal = set(old["documents"][mine].tolist()), float(np.mean(before == after))
    return {
        "passed": bool(cosine.min() >= controls["cosine"] and equal >= controls["links_equal"]),
        "rows": len(old["x"]),
        "matched": len(rows),
        "cosine_min": round(float(cosine.min()), 6),
        "links_equal": round(equal, 4),
        "links": [int(before.sum()), int(after.sum())],
        "left_out": sorted({str(old["titles"][d]) for d in set(old["documents"].tolist()) - held}),
    }


def grids_of(design: dict[str, Any], directory: Path, name: str, names: list[str]) -> Grids:
    """Each named arm's `name` grid on every seed, for the arms whose files are all there."""
    found = {}
    for arm in names:
        paths = [directory / f"{verdict.stem(design, arm, seed)}.{name}.shape.json" for seed in design["seeds"]]
        if all(path.exists() for path in paths):
            found[arm] = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    return found


def decide(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    rule = design["rule"]["joint"]
    stage = {key: json.loads((directory / f"{key}.json").read_text(encoding="utf-8")) for key in ("noise", "shortlist")}
    arms = {
        arm["name"]: json.loads((directory / f"{arm['name']}.json").read_text(encoding="utf-8"))["arm"]
        | {"name": arm["name"]}
        for arm in design["arms"]
        if (directory / f"{arm['name']}.json").exists()
    }
    selecting = [*rule["pick"]["selection"], *rule["pick"]["twins"]]
    joint_grids = grids_of(design, directory, "joint", selecting)
    result = pick(design, stage["noise"], stage["shortlist"]["shortlist"], joint_grids, arms)
    if result["extend"]:
        return result
    later = [name for name in arms if name not in selecting]
    checks = grids_of(design, directory, "check", later) | {
        name: grids for name, grids in joint_grids.items() if name in rule["scale"]["arms"].values()
    }
    picked = None  # no candidate: today's values are kept, and only the probe is left to read
    if result["pick"] is not None:
        result["refine"] = refine(design, stage["noise"], result["pick"], joint_grids, arms)
        if result["refine"]["need"]:
            return result
        picked = result["refine"]["pick"]
        result["check"] = check(design, stage["noise"], picked, checks, arms)
    offs = grids_of(design, directory, "off", list(arms))
    probed = [
        *rule["probe"]["arms"],
        *[n for pair in rule["probe"]["arms"].values() for n in pair],
        rule["probe"]["spread"],
    ]
    if all(name in offs for name in probed) and (
        picked is None or all(n in checks for pair in rule["probe"]["arms"].values() for n in pair)
    ):
        result["probe"] = probe(design, stage["noise"], picked, checks, offs, arms)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("noise", "shortlist", "decide"):
        stage = commands.add_parser(name)
        stage.add_argument("design", type=Path)
        stage.add_argument("dir", type=Path)
    pair = commands.add_parser("compare")
    for name in ("design", "old", "new", "out"):
        pair.add_argument(name, type=Path)
    lent = commands.add_parser("borrow")
    for name in ("vectors", "donor", "out"):
        lent.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.command == "compare":
        rule = json.loads(args.design.read_text(encoding="utf-8"))["rule"]["joint"]
        with np.load(args.old) as old, np.load(args.new) as new:
            compared = compare(dict(old), dict(new), rule)
        args.out.write_text(json.dumps(compared, indent=1), encoding="utf-8")
        print(json.dumps(compared, indent=1))
        return 0
    if args.command == "borrow":
        print(json.dumps(borrow(args.vectors, args.donor, args.out), ensure_ascii=False))
        return 0
    design = json.loads(args.design.read_text(encoding="utf-8"))
    rule = design["rule"]["joint"]
    controls(design, args.dir)
    if args.command == "noise":
        names = [*rule["noise"]["gain"], *rule["noise"]["fall"]]
        grids = grids_of(design, args.dir, "noise", names)
        found = noise(
            rule["noise"], {n: grids[n] for n in rule["noise"]["gain"]}, {n: grids[n] for n in rule["noise"]["fall"]}
        )
    elif args.command == "shortlist":
        extraction = json.loads((args.dir / "extraction.json").read_text(encoding="utf-8"))
        found = shortlist(rule["shortlist"], extraction, grids_of(design, args.dir, "noise", rule["shortlist"]["arms"]))
    else:
        found = decide(design, args.dir)
    found["provenance"] = topology.provenance(args.design)
    (args.dir / f"{'decision' if args.command == 'decide' else args.command}.json").write_text(
        json.dumps(found, indent=1), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in found.items() if k not in ("points", "candidates", "provenance")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
