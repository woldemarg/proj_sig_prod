"""Controlled experiments on the latent graph's fragmentation under one corpus's vectors (issue #206; the design and
its rules: `docs/plans/gemini-topology-experiments.md`, the arms: `design.json`).

    topology.py export <corpus> <file>      a corpus's added chunks' vectors in batch order, under its bound
                                            embedding profile, and its chunks' mentions of bridging anchors
                                            (IG_ADMIN_DATABASE_URL); the file holds the texts' content and stays
                                            outside the repository
    topology.py run <design> <dir> [arm..]  each arm of the design, or those named: its vectors (`<dir>/<name>.npz`)
                                            transformed, its growth factor and related peers fitted or fixed, its
                                            markers at the chosen values and at each seed; one JSON per arm in <dir>
    topology.py table <design> <dir>        the report's table from the arms' JSON files in <dir>

An arm changes the vectors (`centre`, `mean_batches`, `components`) or the growth profile (`scale_mixture`,
`profile`), never the engine. Each growth runs the graph service's engine and the analytics service's supergraph,
detection (cold, without a previous run) and health markers, so its numbers are the stack's for the same inputs.
Run each process with one numeric thread, as the graph image does (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
from ig_analytics import detect, health, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_graph import engine
from ig_graph.snapshot import GraphSnapshot

COSINE = (  # the growth profile's values on the cosine scale (04 §3.1; tests of the graph service's profiles)
    "min_assign_threshold",
    "max_assign_threshold",
    "soft_merge_low",
    "min_activation_alignment",
    "related_to_min_weight",
)
COARSE = [round(1.5 - step / 10, 2) for step in range(15)]  # 1.5 down to 0.1: centred vectors may need values below
# the parity profile's
PEERS = range(1, 61)
MODES = (
    "neighbor_search",
    "threshold_estimate",
    "weight_refresh_epsilon",
)  # the worker's exact modes, not the engine's

VECTORS = """
SELECT b.batch_seq, v.vector::real[] FROM ingestion_api.batch_chunks_v1 b
JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind) = (b.corpus_id, 'embedding')
JOIN ingestion_api.chunk_vectors_v1 v
  ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (b.corpus_id, b.chunk_id, p.profile_id)
WHERE b.corpus_id = %(corpus)s AND b.op = 'add' ORDER BY b.batch_seq, b.position
"""
MENTIONS = """
SELECT row - 1, e.entity_id FROM (
    SELECT chunk_id, row_number() OVER (ORDER BY batch_seq, position) AS row
    FROM ingestion_api.batch_chunks_v1 WHERE corpus_id = %(corpus)s AND op = 'add') b
JOIN graph_api.chunk_entities_v1 e ON (e.corpus_id, e.chunk_id, e.link_type) = (%(corpus)s, b.chunk_id, 'mention')
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = e.entity_id AND n.anchor_status = 'bridging'
ORDER BY 1, 2
"""  # as `ig_analytics.export.HOLDINGS`, by chunk: a corpus without retirements, so every added chunk is current
ANCHORS = """
SELECT entity_id, specificity FROM graph_api.entity_nodes_v1
WHERE corpus_id = %(corpus)s AND anchor_status = 'bridging' ORDER BY entity_id
"""


def export(url: str, corpus: str, path: Path) -> None:
    import psycopg

    named = {"corpus": corpus}
    with psycopg.connect(url) as conn:
        rows = conn.execute(VECTORS, named, binary=True).fetchall()
        mentions = np.array(conn.execute(MENTIONS, named).fetchall(), dtype=np.int64).reshape(-1, 2)
        anchors = np.array(conn.execute(ANCHORS, named).fetchall(), dtype=np.float64).reshape(-1, 2)
    seqs = np.array([seq for seq, _ in rows])
    ends = np.flatnonzero(np.diff(seqs)) + 1
    np.savez_compressed(
        path,
        x=np.array([vector for _, vector in rows], dtype=np.float32),
        ends=np.append(ends, len(seqs)),
        mentions=mentions,
        anchors=anchors,
    )


def unit(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return (x / np.where(norms == 0, 1, norms)).astype(np.float32)


def transform(x: np.ndarray, ends: np.ndarray, arm: dict[str, Any]) -> np.ndarray:
    """The arm's vectors: as stored, or less the mean of all rows (`mean_batches` unset) or of the first
    `mean_batches` batches, then less their top `components` principal directions, at unit length."""
    if not arm.get("centre"):
        return x
    sample = x[: ends[arm["mean_batches"] - 1]] if arm.get("mean_batches") else x
    mean = sample.astype(np.float64).mean(axis=0)
    y = x.astype(np.float64) - mean
    if k := arm.get("components", 0):
        top = np.linalg.svd(sample - mean, full_matrices=False)[2][:k]
        y -= (y @ top.T) @ top
    return unit(y)


def mean_cosine(x: np.ndarray) -> float:
    """The mean cosine over distinct pairs of unit rows, exactly: (|Σx|² − n) / (n(n − 1))."""
    n, total = len(x), x.astype(np.float64).sum(axis=0)
    return float((total @ total - n) / (n * (n - 1)))


def config(parity: dict[str, Any], arm: dict[str, Any], factor: float, peers: int, seed: int) -> engine.EngineConfig:
    """The parity profile with its cosine-scale values at `factor` (`v ↦ 1 − s · (1 − v)`, as the live profiles),
    the mixture ratio too under `scale_mixture`, the arm's own `profile` values, the peers and the seed."""
    values = {name: value for name, value in parity.items() if name not in MODES}
    scaled = COSINE + (("mixture_ratio",) if arm.get("scale_mixture") else ())
    values |= {name: round(1 - factor * (1 - values[name]), 6) for name in scaled}
    values |= arm.get("profile", {}) | {"related_to_peer_count": peers, "random_seed": seed}
    return engine.EngineConfig(**values)


def grow(x: np.ndarray, ends: np.ndarray, cfg: engine.EngineConfig) -> GraphSnapshot:
    """The engine over the batches, as `engine.replay` without a snapshot per batch."""
    store, acts, start = engine.ConceptStore(), [], 0
    for batch, end in enumerate(ends.tolist()):
        acts += engine.run_batch(store, x[start:end], list(range(start, end)), cfg, batch)[0]
        start = end
    return GraphSnapshot.from_state(store.embeddings, acts, [])


def related(centroids: np.ndarray, cfg: engine.EngineConfig) -> list[tuple[int, int, float]]:
    return [(e["source"], e["target"], e["weight"]) for e in engine.calculate_knn_topology(centroids, cfg)]


def markers(
    grown: GraphSnapshot, cfg: engine.EngineConfig, data: dict[str, np.ndarray], analytics: Profile
) -> dict[str, Any]:
    """The members' spread and the supergraph's markers, as `ig_analytics.health.report` gives them."""
    members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
    pairs = related(grown.centroids, cfg)
    held: defaultdict[int, list[int]] = defaultdict(list)
    for row, anchor in data["mentions"].tolist():
        held[row].append(anchor)
    holdings = Counter(
        (concept, a)
        for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True)
        for a in held[row]
    )
    found = Export(
        epoch=0,
        growth_run=0,
        concepts=dict(enumerate(members.tolist())),
        related=pairs,
        anchors={int(a): float(s) for a, s in data["anchors"].tolist()},
        holdings=[(u, a, f) for (u, a), f in sorted(holdings.items())],
        comention=[],
    )
    edges = supergraph.edges(found, analytics.lambda_sem, analytics.lambda_ent)
    levels = detect.levels(found.concepts, edges, analytics, ({}, {}), {})
    shape = health.report(found, edges, levels)["supergraph"]
    top = np.sort(members)[::-1]
    return {
        "concepts": len(members),
        "memberships": int(members.sum()),
        "related_pairs": len(pairs),
        "median_members": float(np.median(members)),
        "under_10": int((members < 10).sum()),
        "top10_share": round(float(top[:10].sum() / top.sum()), 4),
        "isolated_share": round(int(shape["isolated_concepts"] or 0) / len(members), 4),
    } | {name: shape[name] for name in sorted(shape) if not name.startswith(("modularity", "size_max_l2"))}


def fit_peers(centroids: np.ndarray, cfg: engine.EngineConfig, target: int) -> int:
    """The peer count whose related pairs are nearest `target`, the smaller on a tie (the report's rule)."""
    counts = {
        k: len(related(centroids, engine.EngineConfig(**vars(cfg) | {"related_to_peer_count": k}))) for k in PEERS
    }
    return min(PEERS, key=lambda k: (abs(counts[k] - target), k))


def fit_factor(count: Callable[[float], dict[str, Any]], target: int) -> tuple[float, list[dict[str, Any]]]:
    """Stage 9's rule on a grid: by 0.1 from the top down to the first factor that grows at least `target` concepts,
    then by 0.01 above it; the count nearest `target` among the factors that leave a related pair, the larger factor
    on a tie. Returns the factor and the grid."""
    grid = []
    for coarse in COARSE:
        grid.append(count(coarse))
        if grid[-1]["concepts"] >= target:
            break
    if len(grid) > 1:
        grid += [count(round(grid[-1]["factor"] + step / 100, 2)) for step in range(1, 10)]
    kept = [point for point in grid if point["related_pairs"] > 0] or grid
    return min(kept, key=lambda point: (abs(point["concepts"] - target), -point["factor"]))["factor"], grid


def run_arm(arm: dict[str, Any], design: dict[str, Any], data: dict[str, np.ndarray], log: Any) -> dict[str, Any]:
    parity = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))[0]["config"]
    [analytics] = [
        Profile(**p["config"])
        for p in json.loads(files("ig_analytics").joinpath("profiles.json").read_text(encoding="utf-8"))
        if p["name"] == design["analytics_profile"]
    ]
    x = transform(data["x"], data["ends"], arm)
    target, seed = design["target"], design["seeds"][0]
    base_peers = parity["related_to_peer_count"]

    def count(factor: float) -> dict[str, Any]:
        cfg = config(parity, arm, factor, base_peers, seed)
        started = time.perf_counter()
        grown = grow(x, data["ends"], cfg)
        point = {
            "factor": factor,
            "concepts": len(grown.centroids),
            "related_pairs": len(related(grown.centroids, cfg)),
        }
        log(point | {"arm": arm["name"], "seconds": round(time.perf_counter() - started, 1)})
        return point

    factor, grid = (arm["factor"], []) if "factor" in arm else fit_factor(count, target["concepts"])
    cfg = config(parity, arm, factor, base_peers, seed)
    grown = grow(x, data["ends"], cfg)
    peers = arm.get("peers") or fit_peers(grown.centroids, cfg, target["related_pairs"])
    result: dict[str, Any] = {
        "arm": arm,
        "mean_cosine": round(mean_cosine(x), 4),
        "factor": factor,
        "peers": peers,
        "grid": grid,
    }
    cfg = config(parity, arm, factor, peers, seed)
    result["chosen"] = markers(grown, cfg, data, analytics)
    log({"arm": arm["name"], "chosen": result["chosen"]})
    result["seeds"] = []
    for other in design["seeds"][1:]:  # the seed's spread at the chosen values: the noise floor of every comparison
        cfg = config(parity, arm, factor, peers, other)
        result["seeds"].append({"seed": other} | markers(grow(x, data["ends"], cfg), cfg, data, analytics))
        log({"arm": arm["name"]} | result["seeds"][-1])
    if expect := arm.get("expect"):
        result["control"] = {name: [value, result["chosen"][name]] for name, value in expect.items()}
        result["control_passed"] = all(value == got for value, got in result["control"].values())
    return result


COLUMNS = (
    "concepts",
    "related_pairs",
    "median_members",
    "under_10",
    "top10_share",
    "isolated_concepts",
    "components",
    "communities_l1",
    "communities_l2",
    "edges_entity",
)


def table(results: list[dict[str, Any]]) -> str:
    """The report's table: each arm's markers at its chosen values, and its isolated share over the seeds."""
    head = ["arm", "mean cosine", "factor", "peers", *COLUMNS, "isolated share, seeds"]
    lines = ["| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
    for result in results:
        shares = [run["isolated_share"] for run in [result["chosen"], *result["seeds"]]]
        values = [result["mean_cosine"], result["factor"], result["peers"], *(result["chosen"][c] for c in COLUMNS)]
        cells = [result["arm"]["name"], *map(str, values), f"{min(shares):.3f} to {max(shares):.3f}"]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    out = commands.add_parser("export")
    out.add_argument("corpus")
    out.add_argument("file", type=Path)
    run = commands.add_parser("run")
    run.add_argument("design", type=Path)
    run.add_argument("dir", type=Path)
    run.add_argument("arms", nargs="*")
    shown = commands.add_parser("table")
    shown.add_argument("design", type=Path)
    shown.add_argument("dir", type=Path)
    args = parser.parse_args()
    if args.command == "export":
        export(os.environ["IG_ADMIN_DATABASE_URL"], args.corpus, args.file)
        return 0
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "table":
        found = [args.dir / f"{arm['name']}.json" for arm in design["arms"]]
        print(table([json.loads(path.read_text(encoding="utf-8")) for path in found if path.exists()]))
        return 0
    unknown = set(args.arms) - {arm["name"] for arm in design["arms"]}
    if unknown:
        parser.error(f"no such arm: {', '.join(sorted(unknown))}")
    for arm in design["arms"]:
        if args.arms and arm["name"] not in args.arms:
            continue
        with np.load(args.dir / f"{arm['vectors']}.npz") as loaded:
            data = dict(loaded)
        result = run_arm(arm, design, data, lambda line: print(json.dumps(line), flush=True))
        (args.dir / f"{arm['name']}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
