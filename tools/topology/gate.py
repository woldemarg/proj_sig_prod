"""S1.5's gate (`docs/plans/scale-mechanisms.md`, «S1.5 The gate»; every rule in `design-gate.json`, committed
before the load): on the export of a live load, today's detection (`base`), the grain (`grain`) and the grain with
the entity term at each `eta`, each judged against `base`, and the `eta` picked; before that, the stack's served
run against the harness on the same graph (`controls`).

    IG_ADMIN_DATABASE_URL=<administrator> python gate.py stack <design> <dir> <run_id>
                          the run served after the last wave (`waves.py`'s `wave-<n>.json`) and the product's replay
                          of it, cold; `<dir>/stack.json`
    python gate.py controls <design> <dir>
                          control 3: `stack.json` against the harness's regrowth in the stack's order and its
                          `gate-stack` point; `<dir>/controls.json`
    python gate.py noise <design> <dir>
                          the tolerances, as #278's (`joint.noise`), and the topic falls uncapped, as #282's grain
                          stage, from the `gate-noise` grids; `<dir>/noise.json`
    python gate.py decide <design> <dir>
                          steps 5, 6 and 8 on the sets', quarters' and guard's grids; `<dir>/decide.json`

`noise` and `decide` refuse until the controls have passed. Each file carries its provenance.
"""

import argparse
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import entity_layer
import joint
import numpy as np
import scale
import topology

Grids = joint.Grids

# A named run (10 §8: a consumer names the run it reads; `analytics_api.runs_v1`), its profile's body and its report.
NAMED = """
SELECT r.corpus_id, r.based_on_epoch, r.metrics, p.config FROM analytics_api.runs_v1 r
JOIN pipeline_api.profiles_v1 p ON p.profile_id = r.analytics_profile
WHERE r.run_id = %(run)s
"""
HEALTH = "SELECT layer, marker, value FROM analytics_api.health_reports_v1 WHERE run_id = %(run)s ORDER BY 1, 2"
GRAPH = ("concepts", "memberships", "related_pairs")  # the latent graph's, in both the export and the harness's panel
# A detection's markers, the product's names to the harness panel's; the factors follow from the concepts
RUN = {
    "entity_share": "entity_share",
    "communities_l1": "communities_l1",
    "communities_l2": "communities_l2",
    "share_max_l2": "l2_largest_share",
    "resolution_l2": "l2_resolution",
    "entity_rho": "rho",
    "entity_reach": "reach",
}
ROUNDED = {"entity_share": 0.5e-4}  # the harness's panel keeps four decimals
STORED = ("entity_share", "entity_rho", "entity_reach")  # the edges' alone, so the run's own, not a detection's


def stack(url: str, run: str, timeout: float = 600.0) -> dict[str, Any]:
    """A named run (its corpus, epoch, metrics, profile seed and health report) and, on its corpus's newest epoch's
    export, the latent graph's counts and the product's replay of the run: `ig_analytics.run`'s steps at the run's
    profile, cold (no previous levels), as the harness detects. The served run itself starts from its predecessor."""
    import psycopg
    from ig_analytics import detect, export, health, supergraph
    from ig_analytics.profile import Profile

    with psycopg.connect(url, autocommit=True) as conn:  # the export takes its own read-only transaction
        [(corpus, epoch, metrics, config)] = conn.execute(NAMED, {"run": run}).fetchall()
        report = conn.execute(HEALTH, {"run": run}).fetchall()
        profile = Profile.model_validate(config)
        entity = profile.weighted_term  # as the run: no term at weight 0
        found = export.read(conn, corpus, timeout, entity is not None)
    if found is None:
        raise SystemExit(f"corpus {corpus} has no epoch")
    term = None if entity is None else supergraph.entity_term(found, profile.lambda_sem, entity.peers)
    edges = supergraph.edges(found, profile.lambda_sem, profile.lambda_ent, term)
    levels, grain = detect.detected(found.concepts, edges, profile, ({}, {}), found.redirects)
    replay = health.report(found, edges, levels, grain, term)["supergraph"]
    return {
        "run": {"run_id": run, "corpus": corpus, "epoch": epoch, "seed": profile.seed, "metrics": metrics},
        "report": [{"layer": layer, "marker": marker, "value": value} for layer, marker, value in report],
        "epoch": found.epoch,
        "graph": {"concepts": len(found.concepts), "memberships": sum(found.concepts.values())}
        | {"related_pairs": len(found.related)},
        "replay": {key: replay.get(key) for key in RUN},
    }


def differ(new: dict[str, np.ndarray], old: dict[str, np.ndarray], drop: list[str], threshold: float) -> float:
    """The share of mention links that differ between two exports of one corpus, a read-out: each kept at the
    extractor's `threshold` and less the labels `drop` (`entity_layer`), on the chunks both hold (by their text's
    hash), the links of each label counted per chunk; the difference over the larger."""

    def counted(data: dict[str, np.ndarray]) -> Counter[tuple[str, str]]:
        data = entity_layer.without(entity_layer.kept(data, threshold), drop)
        hashes, links = data["hashes"], data["links"]
        mentions = links[:, 2] == 0
        labels = data["link_labels"][mentions]
        return Counter((str(hashes[row]), str(label)) for row, label in zip(links[mentions, 0], labels, strict=True))

    shared = set(map(str, new["hashes"])) & set(map(str, old["hashes"]))
    left, right = counted(new), counted(old)
    keys = {key for key in left.keys() | right.keys() if key[0] in shared}
    larger = sum(max(left[key], right[key]) for key in keys)
    return round(sum(abs(left[key] - right[key]) for key in keys) / larger, 4) if larger else 0.0


def same(a: Any, b: Any, rounded: float = 0.0) -> bool:
    """Equal; two floats from the product's and the harness's sums, to their last bits, or within the harness's
    `rounded`."""
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=rounded + 1e-12)
    return bool(a == b)


def controls(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Control 3 on `stack.json`: the replay is on the run's epoch, and what the edges alone decide (`STORED`) and the
    concept count are the run's stored metrics; the harness's regrowth of the export in the stack's batches
    (`stack.arm`, at the design's first seed) holds the export's latent graph; its `gate-stack` point, one detection at
    the run's profile and seed, is the replay, the term's legs only where the run has a term (above weight 0). The
    share of links that differ from the round's layer, both kept at `base`'s threshold and less `drop`, is read out."""
    rule = design["rule"]["gate"]["stack"]
    found = scale.read(directory, "stack")
    final = scale.finals(directory, rule["arm"])[0]
    [point] = scale.read(directory, f"{rule['arm']}.{rule['grid']}.shape")
    graph = {key: [found["graph"][key], final[key]] for key in GRAPH}
    held = {key: theirs for key, theirs in RUN.items() if key not in STORED or found["replay"][key] is not None}
    run = {key: [found["replay"][key], point.get(theirs)] for key, theirs in held.items()}  # no term at weight 0
    stored, replay = found["run"]["metrics"], found["graph"] | found["replay"]
    checks = {
        "epoch": found["epoch"] == found["run"]["epoch"],
        "stored": all(same(stored.get(key), replay[key]) for key in ("concepts", *STORED)),
        "seed": point["seed"] == found["run"]["seed"],
        "graph": all(same(a, b) for a, b in graph.values()),
        "run": all(same(a, b, ROUNDED.get(key, 0.0)) for key, (a, b) in run.items()),
    }
    with np.load(directory / rule["export"]) as new, np.load(directory / rule["round"]) as old:
        links = differ(dict(new), dict(old), rule["drop"], design["rule"]["gate"]["base"]["threshold"])
    return {"checks": checks, "passed": all(checks.values()), "graph": graph, "run": run, "links_differ": links}


def graphs_of(design: dict[str, Any]) -> dict[str, str]:
    """Each set's graph: the gate's arm of that set."""
    return {arm["set"]: arm["name"] for arm in design["arms"] if arm.get("stage") == "gate"}


def decide(design: dict[str, Any], noised: dict[str, Any], grids: Grids) -> dict[str, Any]:
    """Steps 5, 6 and 8 of the plan's gate on every graph of `grids` (the sets, the earlier quarters and the guard),
    a point against another on the same graph and seed:

    - `grain` and the term at each `eta` against `base`: ready wherever `base` is (`scale.ready`); topic agreement at
      both levels not below `base`'s by more than the larger of #278's floor and this run's uncapped falls
      (`topic_fall`, as #282's grain stage; `scale.topical`); on each `range` set, level 2's communities within the
      set's range (`grouping`) at every seed;
    - each `eta` against the term at 0 (the `grain` point): #278's rules (`joint.assess`) at the cell's cohesion
      tolerance, and a median gain of at least 0 on each `gain` set;
    - a candidate is an `eta` that passes both; of those whose smaller gain is within the cell's gain tolerance of the
      highest, the smallest `eta`;
    - `set` when the grain passes and there is a candidate, else `stop`, every failed rule named.

    Each `eta` is also judged at `read_cell`'s cohesion tolerance, a read-out."""
    rule = design["rule"]["gate"]
    arms, cell = scale.arms_of(list(grids)), rule["grain"]["cell"]
    tolerance = max(design["rule"]["joint"]["topic"], *noised["topic_fall"].values())
    ranges = design["rule"]["grouping"]["l2_range"]

    def against_base(values: dict[str, Any]) -> list[str]:
        failed = []
        for name in grids:
            mine, base = scale.points(grids, name, values), scale.points(grids, name, rule["base"])
            if not scale.ready(mine, base, design, arms[name]["set"]):
                failed.append(f"ready:{name}")
            if not scale.topical(mine, base, tolerance):
                failed.append(f"topic:{name}")
            if name in rule["range"]:
                low, high = ranges[name]
                if not all(low <= p["communities_l2"] <= high for p in mine):
                    failed.append(f"range:{name}")
        return failed

    def held(values: dict[str, Any], noise: dict[str, Any]) -> tuple[list[str], dict[str, float]]:
        """The graphs where #278's rules fail, and the gains on the `gain` sets."""
        found = {name: joint.assess(design, noise, grids, arms[name], values, rule["grain"]) for name in grids}
        gains = {name: found[name]["gain"] for name in rule["gain"]}
        return [f"holds:{name}" for name, f in found.items() if not f["holds"]], gains

    narrow = noised | {"cohesion": {cell: noised["cohesion"][rule["read_cell"]]}}
    grain = against_base(rule["grain"])
    etas: list[dict[str, Any]] = []
    for eta in rule["etas"]:
        values = rule["grain"] | {"eta": eta}
        holds, gains = held(values, noised)
        failed = against_base(values) + holds + [f"gain:{name}" for name, gain in gains.items() if gain < 0]
        etas.append({"eta": eta, "failed": failed, "gains": gains, "holds_narrow": not held(values, narrow)[0]})
    kept = [e for e in etas if not e["failed"]]
    pick = None
    if kept:
        best = max(min(e["gains"].values()) for e in kept)
        pick = min(e["eta"] for e in kept if min(e["gains"].values()) >= best - noised["gain"][cell])
    outcome = "set" if pick is not None and not grain else "stop"
    return {"tolerance": tolerance, "grain": grain, "etas": etas, "pick": pick, "outcome": outcome}


def run(command: str, design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """A command on the saved grids; a stage refuses until the controls have passed."""
    if command == "controls":
        return controls(design, directory)
    if not (directory / "controls.json").exists() or scale.read(directory, "controls").get("passed") is not True:
        raise SystemExit("no stage: the controls have not passed (gate.py controls)")
    graphs = graphs_of(design)
    if command == "noise":
        chosen, wide = design["rule"]["noise"], design["rule"]["gate"]["topic"]
        names = [*chosen["gain"], *chosen["fall"], *wide["fall"]]
        found = scale.stage_grids(design, directory, chosen["grid"], graphs, names)
        if need := [name for name in names if name not in found]:
            return {"need": need}
        nulls = joint.noise(chosen, {s: found[s] for s in chosen["gain"]}, {s: found[s] for s in chosen["fall"]})
        return nulls | {"topic_fall": joint.noise(chosen | wide, {}, {s: found[s] for s in wide["fall"]})["fall"]}
    rule, names = design["rule"]["gate"], [*graphs]
    names += [q for s in rule["quarters"] for q in scale.quarters(design, directory, graphs[s], s)]
    stages = [scale.stage_grids(design, directory, grid, graphs, names) for grid in rule["grids"]]
    if need := [f"{n}:{grid}" for grid, got in zip(rule["grids"], stages, strict=True) for n in names if n not in got]:
        return {"need": need}
    merged: Grids = {  # each set's points on a seed: every grid's
        n: [[point for grid in seeds for point in grid] for seeds in zip(*(got[n] for got in stages), strict=True)]
        for n in names
    }
    return decide(design, scale.decided(directory, "noise"), merged)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("stack", "controls", "noise", "decide"))
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("run", nargs="?", help="stack: the run's id, served after the last wave")
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "stack":
        if not args.run or not (url := os.environ.get("IG_ADMIN_DATABASE_URL")):
            parser.error("stack needs a run's id and IG_ADMIN_DATABASE_URL")
        found = stack(url, args.run)
    else:
        found = run(args.command, design, args.dir)
    found["provenance"] = topology.provenance(args.design)
    (args.dir / f"{args.command}.json").write_text(json.dumps(found, indent=1, default=str), encoding="utf-8")
    print(json.dumps({key: value for key, value in found.items() if key not in ("report", "provenance")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
