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
    scale.py product <design> <dir>      S1.2, the grain in the product's detection (PL-128), on the `product` grids
                                         against stage 2's points and confirmation; `<dir>/product.json`
    scale.py centring <design> <dir>     S1.4a, online centring (`docs/plans/scale-mechanisms.md`), on the `s1`
                                         and `grain` grids once its own controls pass; `<dir>/centring.json`

Each stage names the arms or grids it still lacks (`need`) and decides nothing while one is missing; no stage runs
while a control has not passed. A grid is an arm's points on each of the design's seeds; an earlier quarter's is
`<arm>[.<seed>].b<batch>.<grid>.shape.json`, named `<set>@b<batch>` here.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import math
import statistics
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import entity_kernels
import entity_layer
import geometry
import joint
import numpy as np
import online
import topology
import verdict
from entity_layer import layers, without
from ig_graph.snapshot import GraphSnapshot
from scipy import sparse

Grids = joint.Grids
LEVELS = verdict.LEVELS
TODAY = {"grain": 0, "share_rule": "fixed"}
PARTS = ("holds", "floors", "grouping", "guards")
SHARE = "l2_largest_share"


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
    design: dict[str, Any],
    tolerance: float,
    pick: dict[str, Any],
    won: str,
    grids: Grids,
    today: dict[str, Any] = TODAY,
) -> dict[str, Any]:
    """Stage 2's pick against today's detection (`today`) on `confirm` (ready, and topic agreement not below by more
    than `tolerance`) and at every earlier quarter of `quarters` (`<set>@b<batch>`: ready), and on `wide` its median
    topic agreement at the level it won on above today's by more than `tolerance`."""
    rule = design["rule"]["grain"]
    passed = {}
    for name in grids:
        chosen = name.split("@")[0]
        mine, own = points(grids, name, pick), points(grids, name, today)
        passed[name] = ready(mine, own, design, chosen) and ("@" in name or topical(mine, own, tolerance))
    wide = rule["wide"]
    rise = median(points(grids, wide, pick), f"ami_topic_{won}") - median(
        points(grids, wide, today), f"ami_topic_{won}"
    )
    return {"passed": passed, "rise": round(rise, 4), "confirmed": all(passed.values()) and rise > tolerance}


def product(design: dict[str, Any], tolerance: float, k0: float, found: Grids, grains: Grids) -> dict[str, Any]:
    """S1.2 (PL-128): the product's detection at `reference_concepts` k0 against today's, both on `found`, its
    `product` grids. It gives stage 2's points at `grain` 1 and `share_rule` `root` (`grains`) at every seed, the
    markers equal (`same`), and passes stage 2's confirmation on every set, quarter and guard it was read on; level
    2's rise on the widest graph is reported, deciding nothing; without a reference width it gives stage 2's points of
    today. A set that fails is a stop for the owner."""
    rule, grids = design["rule"]["grain"], design["grids"]
    pick, rooted = {"reference_concepts": round(k0)}, {"grain": 1, "share_rule": "root", "k0": k0}
    pairs = ((pick, rooted), ({"reference_concepts": None}, TODAY))

    def markers(point: dict[str, Any], grid: str) -> dict[str, Any]:
        return {key: value for key, value in point.items() if key not in grids[grid]}

    same = {
        name: all(
            markers(joint.at(mine, ours), rule["product"]["grid"]) == markers(joint.at(theirs, round_s), rule["grid"])
            for mine, theirs in zip(found[name], grains[name], strict=True)
            for ours, round_s in pairs
        )
        for name in grains
    }
    check = grain_check(design, tolerance, pick, "l2", found, {"reference_concepts": None})
    return {"same": same, "check": check, "passed": all(same.values()) and all(check["passed"].values())}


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
    found["exports"] = exported(given, directory)
    found["reproduce"] = {
        new: finals(directory, new) == finals(directory, old) for new, old in given["reproduce"].items()
    }
    graph, prefix = given["graph"], given["prefix"]
    stems = [verdict.stem(design, graph, seed) for seed in design["seeds"]]
    last = max(read(directory, graph)["runs"][0]["curve"], key=int)
    found["last_quarter"] = all(
        same(directory / f"{s}.snapshot.npz", directory / f"{s}.b{last}.snapshot.npz") for s in stems
    )
    early = [run["curve"][str(prefix["batch"])] for run in read(directory, prefix["of"])["runs"]]
    found["prefix"] = early == finals(directory, prefix["arm"]) and all(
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
                finals(directory, graph),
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


def finals(directory: Path, name: str) -> list[dict[str, Any]]:
    """An arm's last panel at each seed."""
    return [run["curve"][max(run["curve"], key=int)] for run in read(directory, name)["runs"]]


def exported(given: dict[str, Any], directory: Path) -> bool:
    """The exports are the round's: their hashes."""
    return all(
        hashlib.sha256((directory / f"{name}.npz").read_bytes()).hexdigest() == sha
        for name, sha in given["exports"].items()
    )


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


def alignment(design: dict[str, Any], directory: Path, name: str) -> list[dict[str, float]]:
    """S1.4a's rule 4 on an arm's graph at each seed: the median cosine, and its angle, between a concept's centroid and
    the mean of its members' rows under the run's final means (an online arm's last, a static arm's own)."""
    arm = read(directory, name)["arm"]
    data = topology.prepare(topology.load(directory, topology.vectors_of(design, arm)), arm, design)
    with np.load(directory / f"{name}.means.npz") as saved:
        means = dict(saved)
    if "online" in arm:
        x = online.walk(data, data["ends"], arm, means).final
    else:
        x = geometry.transform(data["x"], data["ends"], arm, None, data.get("groups"), means, data.get("scripts"))
    found = []
    for seed in design["seeds"]:
        with np.load(directory / f"{verdict.stem(design, name, seed)}.snapshot.npz") as graph:
            chunks, concepts, centroids = graph["act_chunk"], graph["act_concept"], graph["centroids"]
        members = sparse.csr_array((np.ones(len(chunks)), (concepts, chunks)), shape=(len(centroids), len(x)))
        cosine = float(np.median(np.sum(geometry.unit(members @ x) * centroids, axis=1)))
        found.append({"cosine": round(cosine, 4), "angle": round(math.degrees(math.acos(min(1.0, cosine))), 2)})
    return found


def centring(
    design: dict[str, Any], grids: Grids, grains: Grids, aligned: Callable[[str], list[dict[str, float]]]
) -> dict[str, Any]:
    """S1.4a (`docs/plans/scale-mechanisms.md`): online centring's forms, `online-<rows>-<shift>`, each against today's
    means (`profile`) on the same set and order, seed by seed. A rule reads the product's map (`on`, the share bound
    at 0.5), and a tolerance is the larger of its floor and today's spread over the growth seeds:

    1. ready wherever today's is, at every seed (`ready`, one-sided);
    2. topic agreement at both levels not below (`topical`);
    3. the largest level-2 share not above;
    4. the concepts' median alignment with their members' mean (`alignment`) not below;
    5. on `thin`: language purity at level 2 not above, and level 2's balance not below;
    6. on the `grain_grid` at `grain_on`: rules 1–3;
    7. on `wide`'s grain grid, the gain: topic agreement at level 2 above by more than its tolerance, or within it and
       the largest level-2 share below by more than its own.

    Stage A reads `lead` in each order; a form that passes rules 1–3 there in every order goes on to stage B: `harm` in
    each order, then `wide`, `thin` and the `guard` (interleaved), which only keeps the pick out of its profile. The
    pick, among the forms that pass rules 1–6 everywhere, those that gain by rule 7 if any do: the highest rise of rule
    7's topic agreement; within that tolerance the lowest largest share; within its tolerance the simpler `shift`
    (`online.SHIFTS`), then the larger `rows`. `build` when the pick gains; `stop` when it does not, or when a form
    passes rules 1–3 everywhere and none passes 1–6; `leave` when none passes 1–3. The map without the bound (`off`),
    the concept counts and the angles are reported only, the counts beside the `references`' on `lead`."""
    rule, need = design["rule"]["centring"], list[str]()
    floors, orders, on = rule["floors"], rule["orders"], rule["on"]
    forms = {
        f"online-{rows}-{shift}": (online.SHIFTS.index(shift), -rows)
        for rows in rule["rows"]
        for shift in rule["shifts"]
    }

    def have(*names: str, among: tuple[Grids, ...] = (grids, grains)) -> bool:
        missing = [name for name in names if any(name not in found for found in among)]
        need.extend(name for name in missing if name not in need)
        return not missing

    def spread(values: list[float]) -> float:
        return max(values) - min(values)

    def tolerance(floor: str, found: list[dict[str, Any]], *markers: str) -> float:
        return float(max(floors[floor], *(spread([float(p[m]) for p in found]) for m in markers)))

    def basic(mine: list[dict[str, Any]], own: list[dict[str, Any]], chosen: str) -> dict[str, bool]:
        return {
            "ready": ready(mine, own, design, chosen, one_sided=True),
            "topic": topical(mine, own, tolerance("topic", own, *(f"ami_topic_{level}" for level in LEVELS))),
            "share": median(mine, SHARE) - median(own, SHARE) <= tolerance("share", own, SHARE),
        }

    def judged(form: str, order: str, chosen: str) -> dict[str, Any]:
        name, base = arm_of(form, order, chosen), arm_of("profile", order, chosen)
        mine, own = points(grids, name, on), points(grids, base, on)
        rules = basic(mine, own, chosen)
        shown, today = aligned(name), aligned(base)
        cosines = [a["cosine"] for a in today]
        low = statistics.median(cosines) - max(floors["alignment"], max(cosines) - min(cosines))
        rules["aligned"] = statistics.median(a["cosine"] for a in shown) >= low
        grained = [points(grains, n, rule["grain_on"]) for n in (name, base)]
        rules["grain"] = all(basic(grained[0], grained[1], chosen).values())
        if chosen == rule["thin"]:
            purity, pairs = "language_purity_l2", list(zip(mine, own, strict=True))
            rules["purity"] = median(mine, purity) - median(own, purity) <= tolerance("purity", own, purity)
            gap = max(floors["balance"], spread([joint.balance(p, "l2") for p in own]))
            rules["balance"] = verdict.moved(pairs, "ami_topic_l2", "ami_language_l2") >= -gap
        counted = [name, base, *(arm_of(n, order, chosen) for n in rule["references"] if chosen == rule["lead"])]
        read_out = {
            "share_off": [median(points(grids, n, rule["off"]), SHARE) for n in (name, base)],
            "concepts": {n: median(points(grids, n, on), "concepts") for n in counted},  # rule 6's beside `own`'s
        }
        return {"rules": rules, "read": read_out | {"angle": [[a["angle"] for a in x] for x in (shown, today)]}}

    def gain(form: str) -> dict[str, Any]:
        mine, own = (
            points(grains, arm_of(n, "interleaved", rule["wide"]), rule["grain_on"]) for n in (form, "profile")
        )
        topic, share = (
            median(mine, "ami_topic_l2") - median(own, "ami_topic_l2"),
            median(own, SHARE) - median(mine, SHARE),
        )
        tolerances = tolerance("topic", own, "ami_topic_l2"), tolerance("share", own, SHARE)
        rises = topic > tolerances[0] or (abs(topic) <= tolerances[0] and share > tolerances[1])
        return {"topic": round(topic, 4), "share": round(share, 4), "tolerances": tolerances, "gain": rises}

    lead = [(o, rule["lead"]) for o in orders]
    later = [(o, s) for s in rule["harm"] for o in orders] + [("interleaved", s) for s in (rule["wide"], rule["thin"])]
    guard = ("interleaved", rule["guard"])
    found: dict[str, dict[str, Any]] = {}
    for form in forms:
        references = [arm_of(n, o, s) for n in rule["references"] for o, s in lead]  # only their concepts are read
        if not all(
            [have(*(arm_of(n, o, s) for n in (form, "profile") for o, s in lead)), have(*references, among=(grids,))]
        ):
            continue
        cells = {f"{o}/{s}": judged(form, o, s) for o, s in lead}
        first = all(c["rules"][k] for c in cells.values() for k in ("ready", "topic", "share"))
        if first and have(*(arm_of(n, o, s) for n in (form, "profile") for o, s in [*later, guard])):
            cells |= {f"{o}/{s}": judged(form, o, s) for o, s in [*later, guard]}
        found[form] = {"stage_a": first, "cells": cells}
    if need:
        return {"forms": found, "need": need}
    qwen = [f"{o}/{s}" for o, s in [*lead, *later]]
    for form, f in found.items():
        cells = f["cells"]
        f["passes_1_3"] = all(
            k in cells and all(cells[k]["rules"][r] for r in ("ready", "topic", "share")) for k in qwen
        )
        f["passes_1_6"] = all(k in cells and all(cells[k]["rules"].values()) for k in qwen)
        key = "/".join(guard)
        f["gemini"] = all(cells[key]["rules"].values()) if key in cells else None
        if f["passes_1_6"]:
            f["gain"] = gain(form)
    passing = [form for form in forms if found[form]["passes_1_6"]]
    if not passing:
        outcome = "stop" if any(f["passes_1_3"] for f in found.values()) else "leave"
        return {"forms": found, "pick": None, "outcome": outcome, "need": []}
    gains = {form: found[form]["gain"] for form in passing}
    topic_tolerance, share_tolerance = gains[passing[0]]["tolerances"]  # today's, the same for every form
    passing = [form for form in passing if gains[form]["gain"]] or passing  # a form that gains goes before any other
    best = max(gains[form]["topic"] for form in passing)
    near = [form for form in passing if gains[form]["topic"] >= best - topic_tolerance]
    lowest = max(gains[form]["share"] for form in near)
    pick = min((form for form in near if gains[form]["share"] >= lowest - share_tolerance), key=forms.__getitem__)
    outcome = "build" if gains[pick]["gain"] else "stop"
    return {"forms": found, "pick": pick, "outcome": outcome, "gemini": found[pick]["gemini"], "need": []}


def centring_run(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """S1.4a on the saved arms, once its controls pass: the exports are the round's; each arm `reproduce` names, an
    earlier design's, regrown by this harness gives its panels and `grid` points; each arm `repeat` names, grown twice
    by this design, gives them again."""
    given, grid = design["controls"], design["rule"]["centring"]["grid"]
    checks = {"exports": exported(given, directory)}
    for kind in ("reproduce", "repeat"):
        for new, old in given[kind].items():
            shapes = [
                read(directory, f"{verdict.stem(design, n, seed)}.{grid}.shape")
                for seed in design["seeds"]
                for n in (new, old)
            ]
            made = {read(directory, n)["provenance"]["design_sha256"] for n in (new, old)}
            same = finals(directory, new) == finals(directory, old) and shapes[::2] == shapes[1::2]
            checks[new] = same and (len(made) == 2) == (kind == "reproduce")  # a regrow of itself proves nothing
    if not all(checks.values()):
        return {"controls": checks, "passed": False}
    rule = design["rule"]["centring"]
    names = [arm["name"] for arm in design["arms"] if (directory / f"{arm['name']}.json").exists()]
    grids, grains = (joint.grids_of(design, directory, rule[key], names) for key in ("grid", "grain_grid"))
    aligned = functools.cache(lambda name: alignment(design, directory, name))
    return {"controls": checks, "passed": True} | centring(design, grids, grains, aligned)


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
    if command == "product":
        chosen, at = rule["grain"], {"k0": grown["k0"]}
        names = [*chosen["selection"], *chosen["confirm"], *chosen["product"]["guard"]]
        names += [q for s in chosen["quarters"] for q in quarters(design, directory, graphs[s], s)]
        found, need = stage(chosen["product"]["grid"], names, {})
        grains, more = stage(chosen["grid"], chosen["selection"], at)
        checked, rest = stage(chosen["check"], chosen["confirm"], at)
        if need or more or rest:
            return {"need": need + more + rest}
        tolerance = read(directory, "noise-grain")["tolerance"]
        return product(design, tolerance, grown["k0"], found, grains | checked)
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
    commands = ("controls", "grow", "noise", "grain", "product", "screen", "weight", "transfer", "centring")
    parser.add_argument("command", choices=commands)
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("name", nargs="?", choices=("grain", "weight"))
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "controls":
        found = controls(design, args.dir)
    elif args.command == "centring":
        found = centring_run(design, args.dir)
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
