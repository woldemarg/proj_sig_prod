"""The scale rehearsal of the multilingual map (#282; the design and its rules in
`docs/plans/scale-rehearsal-experiments.md`, every parameter in `design-scale.json`): the growth rule, the
communities' grain and the entity term, decided in turn over the saved graphs' named grids (`topology.py shape
--grid`), each rule fixed before its stage is read.

    scale.py controls <design> <dir>     the run's controls (the plan's «Verification»); `<dir>/controls.json`
    scale.py grow <design> <dir>         stage 1 on the `s1` grids: the growth rule, its confirmation, the graphs
                                         the later stages read and their `k0`; `<dir>/grow.json`
    scale.py noise <design> <dir> NAME   the null of stage 2 (`grain`) or 3 (`weight`) on those graphs, from medians of
                                         disjoint blocks of detections (`joint.noise`); `<dir>/noise-<NAME>.json`
    scale.py grain <design> <dir>        stage 2 on the `grain` grids, then its confirmation on `grain-check`, at the
                                         hold-out and at every earlier quarter; `<dir>/grain.json`
    scale.py screen <design> <dir>       stage 3b on the `screen` grids; `<dir>/screen.json`
    scale.py weight <design> <dir>       stage 3c on the `weight` grids; `<dir>/weight.json`
    scale.py transfer <design> <dir>     stage 3d on the `check3` and `raw` grids; `<dir>/transfer.json`

Each stage names the arms or grids it still lacks (`need`) and decides nothing while one is missing; no stage runs
while a control has not passed. A grid is an arm's points on each of the design's seeds; an earlier quarter's is
`<arm>[.<seed>].b<batch>.<grid>.shape.json`, named `<set>@b<batch>` here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

import entity_kernels
import entity_layer
import joint
import numpy as np
import topology
import verdict
from entity_layer import layers, without
from ig_graph.snapshot import GraphSnapshot

Grids = joint.Grids
LEVELS = verdict.LEVELS
TODAY = {"grain": 0, "share_rule": "fixed"}
PARTS = ("holds", "floors", "grouping", "guards")


def arm_of(rule: str, order: str, chosen: str) -> str:
    """Stage 1's arm of a growth rule, an order and a set."""
    return f"s1-{rule}-{order}-{chosen}"


def read(directory: Path, name: str) -> Any:
    """`<directory>/<name>.json`: a result, a decision or a grid's points."""
    return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))


def points(grids: Grids, name: str, values: dict[str, Any]) -> list[dict[str, Any]]:
    return [joint.at(grid, values) for grid in grids[name]]


def median(found: list[dict[str, Any]], marker: str) -> float:
    return float(statistics.median(float(p[marker]) for p in found))


def ready(
    mine: list[dict[str, Any]],
    bases: list[dict[str, Any]],
    design: dict[str, Any],
    chosen: str,
    one_sided: bool = False,
) -> bool:
    """Multilingual-ready (`verdict.ready`) in every part today's map passes, at every seed; `one_sided`, the
    concept guard reads only its lower bound (a refit is expected to grow more concepts)."""
    arm = {"set": chosen}
    found = verdict.ready(verdict.wrapped(mine), verdict.wrapped(bases), design, arm)
    own = verdict.ready(verdict.wrapped(bases), verdict.wrapped(bases), design, arm)
    if one_sided:
        low = (1 - design["rule"]["concepts_band"]) * float(bases[0]["concepts"])
        found["guards"]["concepts"] = all(float(p["concepts"]) >= low for p in mine)
    return all(found[part][key] or not own[part][key] for part in PARTS for key in own[part])


def topical(mine: list[dict[str, Any]], bases: list[dict[str, Any]], tolerance: float) -> bool:
    """Each level's topic agreement not below today's by more than `tolerance`, the median over the seeds."""
    pairs = list(zip(mine, bases, strict=True))
    return all(verdict.moved(pairs, f"ami_topic_{level}") >= -tolerance for level in LEVELS)


def grow(design: dict[str, Any], grids: Grids) -> dict[str, Any]:
    """Stage 1. On `lead`, each order: `own`'s fall of the largest level-2 share (bound off) against today's means;
    a candidate leads when it recovers `recover` of every fall of at least `premise`. A leading candidate passes when,
    in every order on each `harm` set, its largest share is not above today's by more than `rise`, topic agreement
    not below by more than `topic`, and it is ready wherever today's is (`ready`, one-sided). The pick is the first
    candidate that passes; without a fall in any order, or a passing candidate, today's. A pick is confirmed on
    `confirm` (interleaved), on `worst` in its worst order and on the `guard`, by the same rules (on
    `share_not_above`, with no rise); unconfirmed, today's is decided. The decided rule's interleaved graphs of
    `grown` serve the later stages, and `k0` is the median concepts of its `cal` graphs."""
    rule, need = design["rule"]["grow"], list[str]()
    on, off, orders, lead = rule["on"], rule["off"], rule["orders"], rule["lead"]

    def have(*names: str) -> bool:  # notes the arms still lacking, in the order they are asked for
        need.extend(name for name in names if name not in grids and name not in need)
        return all(name in grids for name in names)

    def largest(name: str) -> float:
        return median(points(grids, name, off), "l2_largest_share")

    def harmless(rule_name: str, order: str, chosen: str, rise: float) -> dict[str, bool]:
        name, base = arm_of(rule_name, order, chosen), arm_of("profile", order, chosen)
        mine, own = points(grids, name, on), points(grids, base, on)
        return {
            "share": largest(name) - largest(base) <= rise,
            "topic": topical(mine, own, rule["topic"]),
            "ready": ready(mine, own, design, chosen, one_sided=True),
        }

    if not have(*[arm_of(r, o, lead) for r in ["profile", "own", *rule["candidates"]] for o in orders]):
        return {"need": need}
    falls = {o: round(largest(arm_of("profile", o, lead)) - largest(arm_of("own", o, lead)), 4) for o in orders}
    premise = any(fall >= rule["premise"] for fall in falls.values())
    found: dict[str, dict[str, Any]] = {}
    for r in rule["candidates"]:
        back = {o: round(largest(arm_of("profile", o, lead)) - largest(arm_of(r, o, lead)), 4) for o in orders}
        led = premise and all(falls[o] < rule["premise"] or back[o] >= rule["recover"] * falls[o] for o in orders)
        found[r] = {"recovered": back, "lead": led, "harm": {}}
        for o in orders if led else []:
            for s in rule["harm"]:
                if have(arm_of(r, o, s), arm_of("profile", o, s)):
                    found[r]["harm"][f"{o}/{s}"] = harmless(r, o, s, rule["rise"])
    result: dict[str, Any] = {"falls": falls, "premise": premise, "rules": found}
    if need:
        return result | {"need": need}
    for f in found.values():
        f["passes"] = f["lead"] and all(all(parts.values()) for parts in f["harm"].values())
    pick = next((r for r in rule["candidates"] if found[r]["passes"]), None)
    result["pick"] = pick or "profile"
    if pick:
        worst = min(
            (o for o in orders if falls[o] >= rule["premise"]), key=lambda o: found[pick]["recovered"][o] / falls[o]
        )
        listed = [("interleaved", s) for s in [*rule["confirm"], *rule["guard"]]]
        listed += [(worst, s) for s in rule["worst"] if worst != "interleaved"]
        confirm = {
            f"{o}/{s}": harmless(pick, o, s, 0.0 if s in rule["share_not_above"] else rule["rise"])
            for o, s in listed
            if have(arm_of(pick, o, s), arm_of("profile", o, s))
        }
        result |= {"worst": worst, "confirm": confirm}
        if need:
            return result | {"need": need}
        result["confirmed"] = all(all(parts.values()) for parts in confirm.values())
    decided = pick if pick and result["confirmed"] else "profile"
    graphs = {s: arm_of(decided, "interleaved", s) for s in rule["grown"]}
    result["decided"] = decided
    if not have(*graphs.values()):
        return result | {"need": need}
    return result | {"k0": median(points(grids, graphs["cal"], on), "concepts"), "graphs": graphs, "need": []}


def grain(design: dict[str, Any], tolerance: float, grids: Grids) -> dict[str, Any]:
    """Stage 2 on each `selection` set's graphs (`grids` by set). A cell (`grain` p, `share_rule`) passes when on every
    set it is ready wherever today's detection is, and on `topic_sets` topic agreement is not below today's by more
    than `tolerance`. Its scores are each level's median topic agreement on its worst set. The pick: the cells within
    `tolerance` of the best level-1 score, of those within it of their best level-2 score, the smaller p, then the
    fixed bound. It replaces today's only when it rises above today's by more than `tolerance` at one level and is not
    below by more than it at the other (`won`, the level it rose at)."""
    rule = design["rule"]["grain"]
    judged: list[dict[str, Any]] = []
    for p in rule["grains"]:
        for s in rule["shares"]:
            values = {"grain": p, "share_rule": s}
            ok = all(
                ready(points(grids, c, values), points(grids, c, TODAY), design, c) for c in rule["selection"]
            ) and all(topical(points(grids, c, values), points(grids, c, TODAY), tolerance) for c in rule["topic_sets"])
            scores = {
                level: round(min(median(points(grids, c, values), f"ami_topic_{level}") for c in rule["selection"]), 4)
                for level in LEVELS
            }
            judged.append({"values": values, "passes": ok, "scores": scores})
    passing = [c for c in judged if c["passes"]]
    best = max(c["scores"]["l1"] for c in passing)
    level = [c for c in passing if c["scores"]["l1"] >= best - tolerance]
    best = max(c["scores"]["l2"] for c in level)
    level = [c for c in level if c["scores"]["l2"] >= best - tolerance]
    chosen = min(level, key=lambda c: (c["values"]["grain"], c["values"]["share_rule"] != "fixed"))
    today = next(c for c in judged if c["values"] == TODAY)
    rises = {lv: chosen["scores"][lv] - today["scores"][lv] for lv in LEVELS}
    won = next((lv for lv in LEVELS if rises[lv] > tolerance and all(r >= -tolerance for r in rises.values())), None)
    return {
        "cells": judged,
        "tolerance": tolerance,
        "pick": chosen["values"] if won else TODAY,
        "replaces": won is not None,
        "won": won,
    }


def grain_check(
    design: dict[str, Any], tolerance: float, pick: dict[str, Any], won: str, grids: Grids
) -> dict[str, Any]:
    """Stage 2's pick against today's detection on `confirm` (ready, and topic agreement not below by more than
    `tolerance`) and at every earlier quarter of `quarters` (`<set>@b<batch>`: ready), and on `wide` its median
    topic agreement at the level it won on above today's by more than `tolerance`."""
    rule = design["rule"]["grain"]
    passed = {}
    for name in grids:
        chosen = name.split("@")[0]
        mine, own = points(grids, name, pick), points(grids, name, TODAY)
        passed[name] = ready(mine, own, design, chosen) and ("@" in name or topical(mine, own, tolerance))
    wide = rule["wide"]
    rise = median(points(grids, wide, pick), f"ami_topic_{won}") - median(
        points(grids, wide, TODAY), f"ami_topic_{won}"
    )
    return {"passed": passed, "rise": round(rise, 4), "confirmed": all(passed.values()) and rise > tolerance}


def screen(design: dict[str, Any], grids: Grids) -> dict[str, Any]:
    """Stage 3b, the cells' terms read without detection on graphs by set, dates out: a cell is out when its reach is
    under `reach` × today's (`control`) on a `reach_sets` set, or its edges a concept on `wide` exceed `cost` × its
    own on `narrow` (medians over the seeds); of the rest, the `others` with the highest topic precision on the lower
    of the `precision_sets`, and today's beside them."""
    rule = design["rule"]["screen"]

    def valued(chosen: str, cell: str, key: str) -> float:
        found = [joint.at(grid, {"cell": cell, "drop": rule["drop"]})[key] for grid in grids[chosen]]
        return float(statistics.median(-1.0 if value is None else value for value in found))

    excluded = {}
    for cell in rule["cells"]:
        why = []
        if any(
            valued(s, cell, "reach") < rule["reach"] * valued(s, rule["control"], "reach") for s in rule["reach_sets"]
        ):
            why.append("reach")
        if valued(rule["wide"], cell, "edges_per_concept") > rule["cost"] * valued(
            rule["narrow"], cell, "edges_per_concept"
        ):
            why.append("cost")
        if why:
            excluded[cell] = why
    precision = {c: min(valued(s, c, "precision") for s in rule["precision_sets"]) for c in rule["cells"]}
    kept = sorted((c for c in rule["cells"] if c not in excluded and c != rule["control"]), key=lambda c: -precision[c])
    return {"excluded": excluded, "precision": precision, "shortlist": [*kept[: rule["others"]], rule["control"]]}


def arms_of(names: list[str]) -> dict[str, dict[str, Any]]:
    """`joint`'s arms for grids kept by set (or `<set>@b<batch>`)."""
    return {name: {"name": name, "set": name.split("@")[0]} for name in names}


def weight(design: dict[str, Any], noise: dict[str, Any], grids: Grids, cells: list[str]) -> dict[str, Any]:
    """Stage 3c: each cell at each weight `eta` judged by #278's candidate rules (`joint.candidate`) against the map at
    eta 0, at the cell's own tolerances; of the candidates within `near` of the best strength, the higher balance
    (equal within the largest fall tolerance), then the smaller eta. No candidate: no pick, the weight stays 0. With a
    pick, its `raw` weight: the median `eta·rho` over `raw_from`'s seeds, at six decimals, the value stage 3d applies
    to the other graphs."""
    chosen = design["rule"]["joint"]["pick"]
    arms = arms_of(list(grids))
    seen = [joint.candidate(design, noise, grids, arms, {"cell": c, "eta": e}) for c in cells for e in chosen["etas"]]
    kept = [c for c in seen if c["candidate"]]
    if not kept:
        return {"points": seen, "candidates": [], "pick": None}
    best = max(c["strength"] for c in kept)
    near = [c for c in kept if c["strength"] >= chosen["near"] * best]
    top, spread = max(c["balance"] for c in near), max(noise["fall"].values())
    won = min((c for c in near if c["balance"] >= top - spread), key=lambda c: (c["eta"], -c["strength"]))
    picked = {"cell": won["cell"], "eta": won["eta"]}
    raw = round(median(points(grids, design["rule"]["transfer"]["raw_from"], picked), "lambda_ent"), 6)
    return {"points": seen, "candidates": kept, "pick": picked, "raw": raw}


def transfer(
    design: dict[str, Any], noise: dict[str, Any], picked: dict[str, Any], raw_weight: float, grids: Grids
) -> dict[str, Any]:
    """Stage 3d: the pick unchanged on every graph of `grids` (the sets, the earlier quarters, the guard): it holds
    against eta 0 (`joint.assess`) with a gain of at least the tolerance on `gain`, 0 or more elsewhere, and on the
    `guard` it holds. The raw weight `eta·rho` is read on each graph, and `raw_from`'s (`raw_weight`, stage 3c's)
    applied to the others as one more point (`raw` grids): the normalised form is proposed when the raw one fails
    where it passes, or the raw weights spread over more than `spread` times."""
    rule, base = design["rule"]["transfer"], design["rule"]["joint"]["base"] | {"cell": picked["cell"]}
    tolerance, arms = noise["gain"][picked["cell"]], arms_of(list(grids))

    def judged(name: str, values: dict[str, Any]) -> bool:
        found = joint.assess(design, noise, grids, arms[name], values, base)
        guard = arms[name]["set"] in rule["guard"]
        return bool(found["holds"] and (guard or found["gain"] >= (tolerance if name in rule["gain"] else 0)))

    passed = {name: judged(name, picked) for name in grids}
    raws = {
        name: median(points(grids, name, picked), "lambda_ent")
        for name in grids
        if arms[name]["set"] not in rule["guard"]
    }
    applied = {"cell": picked["cell"], "lambda_ent": raw_weight}
    raw = {name: judged(name, applied) for name in raws if name != rule["raw_from"]}
    spread = (
        max(raws.values()) / min(raws.values()) if min(raws.values()) > 0 else math.inf
    )  # a term that reaches nothing
    normalised = any(passed[name] and not ok for name, ok in raw.items()) or spread > rule["spread"]
    return {
        "passed": all(passed.values()),
        "sets": passed,
        "raw": {"weights": raws, "passed": raw, "spread": round(spread, 3) if math.isfinite(spread) else None},
        "form": "normalised" if normalised else "raw",
    }


def controls(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """The run's controls: the exports are #278's (their hashes); the arms regrown under today's rule give #278's
    panels; the last quarter's snapshot is the final graph; the first quarter read through `prefix` equals an arm
    grown on those rows alone, on its panel and its grid point; today's kernel through `entity_kernels` is the
    supergraph's entity term; a factor of 1 is the product's detection; the date filter drops exactly the
    date-labelled mention links and the names left without a mention."""
    given, found = design["controls"], dict[str, Any]()

    def finals(name: str) -> list[dict[str, Any]]:
        return [run["curve"][max(run["curve"], key=int)] for run in read(directory, name)["runs"]]

    found["exports"] = all(
        hashlib.sha256((directory / f"{name}.npz").read_bytes()).hexdigest() == sha
        for name, sha in given["exports"].items()
    )
    found["reproduce"] = {new: finals(new) == finals(old) for new, old in given["reproduce"].items()}
    graph, prefix = given["graph"], given["prefix"]
    stems = [verdict.stem(design, graph, seed) for seed in design["seeds"]]
    last = max(read(directory, graph)["runs"][0]["curve"], key=int)
    found["last_quarter"] = all(
        same(directory / f"{s}.snapshot.npz", directory / f"{s}.b{last}.snapshot.npz") for s in stems
    )
    early = [run["curve"][str(prefix["batch"])] for run in read(directory, prefix["of"])["runs"]]
    found["prefix"] = early == finals(prefix["arm"]) and all(
        read(directory, f"{verdict.stem(design, prefix['of'], seed)}.b{prefix['batch']}.s1.shape")
        == read(directory, f"{verdict.stem(design, prefix['arm'], seed)}.s1.shape")
        for seed in design["seeds"]
    )
    result = read(directory, graph)
    data = topology.prepare(topology.load(directory, topology.vectors_of(design, result["arm"])), result["arm"], design)
    with np.load(directory / f"{stems[0]}.snapshot.npz") as saved:
        grown = GraphSnapshot(*(saved[key] for key in topology.SAVED), *([np.empty(0)] * 3))
    links, anchors = layers(data, topology.STACK_CAPS)["mention"]
    own = entity_layer.term(grown, links, anchors)  # the product's supergraph against its copy written out
    found["kernel"] = entity_kernels.term(grown, links, anchors, len(data["x"]), "today-dense", 25) == own
    found["factor"] = (
        all(  # the `factor` grid, one detection at the profile's seed at a factor of 1, is the run's panel
            all(point[key] == panel[key] for key in set(point) & set(panel) - {"caps"})
            for point, panel in zip(
                (read(directory, f"{s}.factor.shape")[0] for s in stems),
                finals(graph),
                strict=True,
            )
        )
    )
    label, links = design["rule"]["dates"]["label"], data["links"]
    dropped = without(data, [label])
    left = dropped["links"]
    still = set(left[left[:, 2] == 0, 1].tolist())  # the entities a mention keeps, counted apart from `without`
    names = links[links[:, 2] == 1]
    found["dates"] = (
        int((left[:, 2] == 0).sum()) == int(((links[:, 2] == 0) & (data["link_labels"] != label)).sum())
        and not (dropped["link_labels"][left[:, 2] == 0] == label).any()
        and int((left[:, 2] == 1).sum()) == sum(int(entity) in still for entity in names[:, 1])
    )
    found["passed"] = all(v if isinstance(v, bool) else all(v.values()) for v in found.values())
    return found


def same(left: Path, right: Path) -> bool:
    with np.load(left) as one, np.load(right) as other:
        return all(np.array_equal(one[key], other[key]) for key in topology.SAVED)


def stage_grids(design: dict[str, Any], directory: Path, grid: str, graphs: dict[str, str], names: list[str]) -> Grids:
    """The `grid` of each named set's decided graph, `<set>@b<batch>` at that batch, kept by those names."""
    found = {}
    for name in names:
        chosen, _, batch = name.partition("@")
        got = joint.grids_of(design, directory, f"{batch}.{grid}" if batch else grid, [graphs[chosen]])
        if graphs[chosen] in got:
            found[name] = got[graphs[chosen]]
    return found


def settled(scripts: np.ndarray, ends: np.ndarray, rows: int | None) -> int:
    """The first batch whose graph a refit rule's product holds: by then every script that reaches `rows` rows (in
    growth order, as `geometry.fitted` counts them) has reached it, fitted its mean and regrown. Before it the
    product's graph is today's, so a quarter there is left out. 1 without a count."""
    if not rows:
        return 1
    names = sorted(set(scripts.tolist()) - {""})
    last = max((int(np.flatnonzero(scripts == n)[rows - 1]) for n in names if (scripts == n).sum() >= rows), default=-1)
    return int(np.searchsorted(ends, last + 1)) + 1


def quarters(design: dict[str, Any], directory: Path, arm: str, chosen: str) -> list[str]:
    """`<set>@b<batch>` of an arm's earlier quarters, from its result's curve, from the batch its rule is `settled`."""
    result = read(directory, arm)
    curve, rows = sorted(int(b) for b in result["runs"][0]["curve"]), (result["arm"].get("refit") or {}).get("rows")
    first = 1
    if rows:
        data = topology.prepare(
            topology.load(directory, topology.vectors_of(design, result["arm"])), result["arm"], design
        )
        first = settled(data["scripts"], data["ends"], rows)
    return [f"{chosen}@b{b}" for b in curve[:-1] if b >= first]


def holding(grids: Grids, values: dict[str, Any]) -> Grids:
    """Each set's grids at `values` only: a grid file keeps every point it was given, so a point of another `k0` or
    detection may stand first. A set left without a point at some seed is left out, so a stage lists it as needed."""
    found = {
        name: [[p for p in grid if all(p.get(key) == value for key, value in values.items())] for grid in seeds]
        for name, seeds in grids.items()
    }
    return {name: seeds for name, seeds in found.items() if all(seeds)}


def decided(directory: Path, name: str) -> dict[str, Any]:
    """A stage's decision, which a later stage reads only once it lacks nothing."""
    found: dict[str, Any] = read(directory, name)
    if found.get("need"):
        raise SystemExit(f"{name}.json still needs {found['need']}")
    return found


def run(command: str, design: dict[str, Any], directory: Path, name: str | None) -> dict[str, Any]:
    """A stage on the saved grids. Stage 2 reads only points at stage 1's `k0`; stage 3 only points at stage 2's
    detection: its pick where it replaced today's and was confirmed, else today's (where `k0` changes nothing)."""
    rule = design["rule"]
    if command == "grow":
        listed = [arm["name"] for arm in design["arms"] if arm.get("stage") == "S1"]
        return grow(design, joint.grids_of(design, directory, rule["grow"]["grid"], listed))
    grown = decided(directory, "grow")
    graphs: dict[str, str] = grown["graphs"]

    def stage(grid: str, names: list[str], values: dict[str, Any]) -> tuple[Grids, list[str]]:
        found = holding(stage_grids(design, directory, grid, graphs, names), values)
        return found, [f"{n}:{grid} at {values}" for n in names if n not in found]

    def noise(chosen: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
        found, need = stage(chosen["grid"], [*chosen["gain"], *chosen["fall"]], values)
        if need:
            return {"need": need}
        nulls = joint.noise(chosen, {s: found[s] for s in chosen["gain"]}, {s: found[s] for s in chosen["fall"]})
        return nulls | {"tolerance": max(chosen.get("floor_fall", 0.0), *nulls["fall"].values())}

    if command == "noise" and name == "grain":
        return noise(rule["noise"]["grain"], {})
    if command == "grain":
        tolerance, at = read(directory, "noise-grain")["tolerance"], {"k0": grown["k0"]}
        found, need = stage(rule["grain"]["grid"], rule["grain"]["selection"], at)
        if need:
            return {"need": need}
        picked = grain(design, tolerance, found)
        if not picked["replaces"]:
            return picked
        names = [*rule["grain"]["confirm"]]
        names += [q for s in rule["grain"]["quarters"] for q in quarters(design, directory, graphs[s], s)]
        found, need = stage(rule["grain"]["check"], names, at)
        if need:
            return picked | {"need": need}
        return picked | {"check": grain_check(design, tolerance, picked["pick"], picked["won"], found)}
    if command == "screen":
        sets = rule["screen"]
        names = sorted({*sets["reach_sets"], *sets["precision_sets"], sets["wide"], sets["narrow"]})
        found, need = stage(sets["grid"], names, {})
        return {"need": need} if need else screen(design, found)
    detection = decided(directory, "grain")
    replaced = detection["replaces"] and detection["check"]["confirmed"]
    at = detection["pick"] | {"k0": grown["k0"]} if replaced else dict(TODAY)
    if command == "noise":
        return noise(rule["noise"]["weight"], at) | {"detection": at}
    errors = decided(directory, "noise-weight")
    if command == "weight":
        chosen = rule["joint"]["pick"]
        found, need = stage(rule["joint"]["grid"], [*chosen["selection"], *chosen["twins"]], at)
        shortlist = decided(directory, "screen")["shortlist"]
        return {"need": need} if need else weight(design, errors, found, shortlist) | {"detection": at}
    picked = decided(directory, "weight")
    if picked["pick"] is None:
        return {"pick": None, "propose": False}
    sets = rule["transfer"]
    names = [*sets["gain"], *sets["sets"], *sets["guard"]]
    names += [q for s in sets["quarters"] for q in quarters(design, directory, graphs[s], s)]
    found, need = stage(sets["grid"], names, at)
    raws, more = stage(sets["raw"], [n for n in names if n not in sets["guard"] and n != sets["raw_from"]], at)
    if need or more:
        return {"need": need + more}
    merged = {n: [g + r for g, r in zip(found[n], raws[n], strict=True)] if n in raws else found[n] for n in found}
    return transfer(design, errors, picked["pick"], picked["raw"], merged) | {"detection": at}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("controls", "grow", "noise", "grain", "screen", "weight", "transfer"))
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("name", nargs="?", choices=("grain", "weight"))
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "controls":
        found = controls(design, args.dir)
    else:
        if not (args.dir / "controls.json").exists() or read(args.dir, "controls").get("passed") is not True:
            raise SystemExit("no stage: the controls have not passed (scale.py controls)")
        found = run(args.command, design, args.dir, args.name)
    found["provenance"] = topology.provenance(args.design)
    stem = f"noise-{args.name}" if args.command == "noise" else args.command
    (args.dir / f"{stem}.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in found.items() if k not in ("points", "cells", "provenance")}, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
