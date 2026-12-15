"""Controlled experiments on the latent graph's topology under one corpus's vectors (#206; the design and its rules:
`docs/plans/gemini-topology-experiments.md`; the arms and every rule parameter: `design.json`).

    topology.py export <corpus> <file> [--texts]   a corpus's added chunks in batch order, under its bound embedding
                                                   profile: vectors, batch bounds, documents, text hashes and the
                                                   chunks' mentions of bridging anchors (IG_ADMIN_DATABASE_URL);
                                                   with --texts, the texts beside it in `<file>.texts.json`. Both
                                                   files hold the texts' content and stay outside the repository
    topology.py run <design> <dir> [arm ..] [--holdout]
                                                   each arm, or those named: its vectors (`<dir>/<vectors>.npz`)
                                                   transformed, its values fitted, fixed or transferred, then a
                                                   growth per seed with the marker panel along the growth curve;
                                                   `<dir>/<arm>.json`. --holdout fits on the first batches only
                                                   (`<dir>/<arm>.holdout.json`)
    topology.py shape <design> <dir> <arm>         the arm's seed-42 graph without regrowing, under the design's
                                                   grid of related peers and floors and analytics values;
                                                   `<dir>/<arm>.shape.json`

An arm changes the vectors or the growth profile, never the engine. Each growth runs the graph service's engine and
the analytics service's supergraph, detection (cold, without a previous run) and health markers, so its numbers are
the stack's for the same inputs, under the graph image's numeric settings, which `run` and `shape` require.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import itertools
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from importlib import metadata
from importlib.resources import files
from pathlib import Path
from typing import Any

import geometry
import networkx as nx
import numpy as np
from ig_analytics import detect, health, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_graph import engine
from ig_graph.snapshot import GraphSnapshot
from sklearn.metrics import adjusted_mutual_info_score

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
MODES = ("neighbor_search", "threshold_estimate", "weight_refresh_epsilon")  # the worker's, not the engine's
NUMERIC = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}  # the graph image's, and MKL
COVER = 0.95  # the share of memberships the largest top-level communities are counted to
LIBRARIES = ("numpy", "scipy", "scikit-learn", "networkx", "igraph", "leidenalg")

VECTORS = """
SELECT b.batch_seq, c.document_id::text, c.text_hash, c.text, v.vector::real[]
FROM ingestion_api.batch_chunks_v1 b
JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (b.corpus_id, b.chunk_id)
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


def export(url: str, corpus: str, path: Path, texts: bool) -> None:
    import psycopg

    named = {"corpus": corpus}
    with psycopg.connect(url) as conn:
        rows = conn.execute(VECTORS, named, binary=True).fetchall()
        mentions = np.array(conn.execute(MENTIONS, named).fetchall(), dtype=np.int64).reshape(-1, 2)
        anchors = np.array(conn.execute(ANCHORS, named).fetchall(), dtype=np.float64).reshape(-1, 2)
    seqs = np.array([row[0] for row in rows])
    number = {document: i for i, document in enumerate(dict.fromkeys(row[1] for row in rows))}
    np.savez_compressed(
        path,
        x=np.array([row[4] for row in rows], dtype=np.float32),
        ends=np.append(np.flatnonzero(np.diff(seqs)) + 1, len(seqs)),
        documents=np.array([number[row[1]] for row in rows], dtype=np.int64),
        hashes=np.array([row[2] for row in rows]),
        mentions=mentions,
        anchors=anchors,
    )
    if texts:
        Path(f"{path}.texts.json").write_text(json.dumps([row[3] for row in rows]), encoding="utf-8")


def config(
    parity: dict[str, Any], arm: dict[str, Any], factor: float | None, peers: int, seed: int, derived: dict[str, Any]
) -> engine.EngineConfig:
    """The parity profile with its cosine-scale values at `factor` (`v ↦ 1 − s · (1 − v)`, as the live profiles;
    none for a transfer arm), then the derived values (the transfer's, the cone ratio's rules), the arm's own
    `profile` values, the peers and the seed."""
    values = {name: value for name, value in parity.items() if name not in MODES}
    if factor is not None:
        values |= {name: round(1 - factor * (1 - values[name]), 6) for name in COSINE}
    values |= derived["values"] | arm.get("profile", {}) | {"related_to_peer_count": peers, "random_seed": seed}
    return engine.EngineConfig(**values)


def derive(
    arm: dict[str, Any], reference_profile: dict[str, Any], parity: dict[str, Any], x: np.ndarray, reference: np.ndarray
) -> dict[str, Any]:
    """What an arm takes from the geometry of its fitting rows `x` against the reference's: the cone ratio, the
    reference profile's five cosine values transferred (`transfer`), and the cone ratio's named `rules`."""
    names = arm.get("rules", [])
    if not names and not arm.get("transfer"):
        return {"rho": None, "values": {}}
    rho = geometry.cone_ratio(x, reference)
    mapped = geometry.transfer(reference_profile, reference, x)
    values = {name: round(value, 6) for name, value in mapped.items()} if arm.get("transfer") else {}
    return {"rho": round(rho, 4), "values": values | geometry.rules(parity, rho, names, mapped)}


@dataclasses.dataclass
class Growth:
    final: GraphSnapshot
    shots: dict[int, GraphSnapshot]  # after the batches the curve names, counted from 1
    stats: list[dict[str, Any]]  # the engine's per batch
    sizes: list[int]  # concepts after each batch


def grow(x: np.ndarray, ends: np.ndarray, cfg: engine.EngineConfig, curve: Iterable[int] = ()) -> Growth:
    """The engine over the batches, as `engine.replay`, with a snapshot only where the curve asks for one."""
    store, acts, start, wanted = engine.ConceptStore(), [], 0, set(curve)
    found = Growth(GraphSnapshot.from_state(np.empty((0, 0)), [], []), {}, [], [])
    for batch, end in enumerate(ends.tolist()):
        new, stats = engine.run_batch(store, x[start:end], list(range(start, end)), cfg, batch)
        acts += new
        found.stats.append(stats)
        found.sizes.append(len(store.chunk_counts))
        if batch + 1 in wanted:
            found.shots[batch + 1] = GraphSnapshot.from_state(store.embeddings, acts, [])
        start = end
    found.final = GraphSnapshot.from_state(store.embeddings, acts, [])
    return found


def trace(growth: Growth, x: np.ndarray, ends: np.ndarray, cfg: engine.EngineConfig) -> dict[str, Any]:
    """The growth's mechanism: the first batch's atoms (the K-sweep, before the repair) and concepts, their share of
    the final memberships, the share of concepts that gain a member after their first batch, the orphan rate after
    the first batch, the clamped centroids, and the engine's statistics per batch."""
    first = x[: ends[0]]
    atoms = len(engine._omp_extract(first * np.float32(cfg.dictionary_input_scale), cfg)[0])
    grown = growth.final
    born = np.searchsorted(np.array(growth.sizes), np.arange(len(grown.centroids)), side="right")
    batch_of_row = np.searchsorted(ends, grown.act_chunk, side="right")
    recruited = np.zeros(len(grown.centroids), dtype=bool)
    recruited[grown.act_concept[batch_of_row > born[grown.act_concept]]] = True
    later = growth.stats[1:]
    return {
        "first_atoms": atoms,
        "first_concepts": growth.sizes[0],
        "first_share": round(float(np.mean(grown.act_concept < growth.sizes[0])), 4),
        "recruiting_share": round(float(recruited.mean()), 4),
        "orphan_rate": round(sum(s["orphans"] for s in later) / max(1, int(len(x) - ends[0])), 4),
        "clamped": sum(s.get("clamped", 0) for s in growth.stats),
        "batches": [
            {key: s.get(key) for key in ("orphans", "extracted", "kept", "max_step", "clamped")} for s in growth.stats
        ],
    }


def related(centroids: np.ndarray, cfg: engine.EngineConfig) -> list[tuple[int, int, float]]:
    return [(e["source"], e["target"], e["weight"]) for e in engine.calculate_knn_topology(centroids, cfg)]


def strongest(grown: GraphSnapshot) -> tuple[np.ndarray, np.ndarray]:
    """Each chunk with a membership and its strongest concept, the lower id on a tie."""
    order = np.lexsort((grown.act_concept, -grown.act_weight, grown.act_chunk))
    chunks, first = np.unique(grown.act_chunk[order], return_index=True)
    return chunks, grown.act_concept[order][first]


def panel(
    grown: GraphSnapshot, cfg: engine.EngineConfig, data: dict[str, np.ndarray], analytics: Profile
) -> dict[str, Any]:
    """The marker panel of a grown graph: its members' spread, the latent layer, the supergraph's health and
    reach, the map's two levels and the agreement with the documents. The supergraph, the levels and the health
    markers are the analytics service's own."""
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
    level1, level2 = detect.levels(found.concepts, edges, analytics, ({}, {}), {})
    report = health.report(found, edges, (level1, level2))
    latent, markers = report["latent"], report["supergraph"]
    graph = health.graph(found.concepts, ((lo, hi, weight) for lo, hi, weight, _, _ in edges))
    giant = graph.subgraph(max(nx.connected_components(graph), key=len))
    n = len(members)
    top = np.sort(members)[::-1]
    held_l2 = Counter({community: 0 for community in level2.values()})
    for concept, community in level2.items():
        held_l2[community] += int(members[concept])
    sizes = sorted(held_l2.values(), reverse=True)
    cover = int(np.searchsorted(np.cumsum(sizes), COVER * sum(sizes)) + 1)
    chunks, concepts = strongest(grown)
    documents = data.get("documents")
    return {
        "concepts": n,
        "memberships": int(members.sum()),
        "related_pairs": len(pairs),
        "median_members": float(np.median(members)),
        "single_member_share": round(float(np.mean(members == 1)), 4),
        "top10_share": round(float(top[:10].sum() / top.sum()), 4),
        "latent_isolated_share": round(int(latent["isolated_concepts"] or 0) / n, 4),
        "latent_giant_share": round(int(latent["giant_component"] or 0) / n, 4),
        "isolated_concepts": markers["isolated_concepts"],
        "isolated_share": round(int(markers["isolated_concepts"] or 0) / n, 4),
        "components": markers["components"],
        "giant_share": round(giant.number_of_nodes() / n, 4),
        "efficiency": round(nx.global_efficiency(graph), 4),
        "mean_path": round(nx.average_shortest_path_length(giant), 3) if giant.number_of_nodes() > 1 else None,
        "degree_max_share": round(max(dict(graph.degree).values()) / max(1, n - 1), 4),
        "clustering": round(nx.average_clustering(graph), 4),
        "edges_entity": markers["edges_entity"],
        "communities_l1": markers["communities_l1"],
        "communities_l2": markers["communities_l2"],
        "l2_cover95": cover,
        "l2_single": sum(len(group) == 1 for group in detect.groups(level2).values()),
        "l1_l2_ratio": round(int(markers["communities_l1"] or 0) / max(1, int(markers["communities_l2"] or 0)), 3),
        "modularity_l1": round(float(markers["modularity_l1"] or 0), 4),
        "ami_documents": None
        if documents is None
        else round(float(adjusted_mutual_info_score(documents[chunks], [level1[c] for c in concepts.tolist()])), 4),
    }


def fit_peers(centroids: np.ndarray, cfg: engine.EngineConfig, target: int) -> int:
    """The peer count whose related pairs are nearest `target`, the smaller on a tie (the report's rule)."""
    counts = {k: len(related(centroids, dataclasses.replace(cfg, related_to_peer_count=k))) for k in PEERS}
    return min(PEERS, key=lambda k: (abs(counts[k] - target), k))


def fit_factor(count: Callable[[float], dict[str, Any]], target: int) -> tuple[float, list[dict[str, Any]]]:
    """Stage 9's rule on a grid: by 0.1 from the top down to the first factor that grows at least `target` concepts,
    then by 0.01 above it; the count nearest `target` among the factors that leave a related pair, the larger factor
    on a tie. Returns the factor and the grid."""
    grid: list[dict[str, Any]] = []
    for coarse in COARSE:
        grid.append(count(coarse))
        if grid[-1]["concepts"] >= target:
            break
    if len(grid) > 1:
        grid += [count(round(grid[-1]["factor"] + step / 100, 2)) for step in range(1, 10)]
    kept = [point for point in grid if point["related_pairs"] > 0] or grid
    return min(kept, key=lambda point: (abs(point["concepts"] - target), -point["factor"]))["factor"], grid


def profiles(package: str, name: str) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for listed in ("profiles.json", "live.json"):
        path = files(package).joinpath(listed)
        if path.is_file():
            found |= {p["name"]: p["config"] for p in json.loads(path.read_text(encoding="utf-8"))}
    return dict(found[name])


def run_arm(
    arm: dict[str, Any],
    design: dict[str, Any],
    data: dict[str, np.ndarray],
    reference: dict[str, np.ndarray],
    log: Callable[[dict[str, Any]], None],
    holdout: dict[str, int] | None = None,
) -> tuple[dict[str, Any], GraphSnapshot]:
    """One arm: its vectors, its values (fixed, fitted at the first seed on the fitting batches, or transferred), then
    one growth per seed on every batch with the panel along the curve. `holdout` holds the reference's concepts and
    related pairs after the hold-out's last fitting batch: the targets of a fit on those batches only. Returns the
    result and the first seed's final graph."""
    parity, analytics = profiles("ig_graph", "parity"), Profile(**profiles("ig_analytics", design["analytics_profile"]))
    ends, seeds = data["ends"], design["seeds"]
    if design["curve"][-1] != len(ends) or not 0 < design["rule"]["holdout_batches"] < len(ends):
        raise SystemExit(
            f"{arm['name']}: the vectors hold {len(ends)} batches; design.json's curve must end at the last and its "
            "hold-out end before it"
        )
    batches = design["rule"]["holdout_batches"] if holdout else len(ends)
    upto, reference_upto = int(ends[batches - 1]), int(reference["ends"][batches - 1])
    x = geometry.transform(data["x"], ends, arm, upto)
    reference_x = reference["x"][:reference_upto]
    derived = derive(arm, profiles("ig_graph", design["reference"]["profile"]), parity, x[:upto], reference_x)
    targets = holdout or design["target"]
    base = parity["related_to_peer_count"]

    def count(factor: float) -> dict[str, Any]:
        cfg = config(parity, arm, factor, base, seeds[0], derived)
        started, grown = time.perf_counter(), grow(x, ends[:batches], cfg).final
        point = {
            "factor": factor,
            "concepts": len(grown.centroids),
            "related_pairs": len(related(grown.centroids, cfg)),
        }
        log(point | {"arm": arm["name"], "seconds": round(time.perf_counter() - started, 1)})
        return point

    if "factor" in arm or arm.get("transfer"):
        factor, grid = arm.get("factor"), list[dict[str, Any]]()
    else:
        factor, grid = fit_factor(count, targets["concepts"])
    peers = arm.get("peers")
    if peers is None:
        cfg = config(parity, arm, factor, base, seeds[0], derived)
        peers = fit_peers(grow(x, ends[:batches], cfg).final.centroids, cfg, targets["related_pairs"])
    result: dict[str, Any] = {
        "arm": arm,
        "holdout": bool(holdout),
        "mean_cosine": round(geometry.mean_cosine(x), 4),
        "derived": derived,
        "factor": factor,
        "peers": peers,
        "config": dataclasses.asdict(config(parity, arm, factor, peers, seeds[0], derived)),
        "grid": grid,
        "runs": [],
    }
    first: GraphSnapshot | None = None
    for seed in seeds:
        cfg = config(parity, arm, factor, peers, seed, derived)
        growth = grow(x, ends, cfg, design["curve"])
        curve = {str(b): panel(shot, cfg, data, analytics) for b, shot in sorted(growth.shots.items())}
        result["runs"].append({"seed": seed, "trace": trace(growth, x, ends, cfg), "curve": curve})
        log({"arm": arm["name"], "seed": seed, "final": curve[str(len(ends))]})
        first = first or growth.final
    if expect := arm.get("expect"):
        final = result["runs"][0]["curve"][str(len(ends))]
        result["control"] = {name: [value, final[name]] for name, value in expect.items()}
        result["control_passed"] = all(value == got for value, got in result["control"].values())
    assert first is not None
    return result, first


def shape(design: dict[str, Any], directory: Path, name: str) -> list[dict[str, Any]]:
    """The design's `shape` grid on an arm's saved seed-42 graph: related peers, a shift of the related floor and
    the analytics values, without regrowing."""
    result = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    with np.load(directory / f"{name}.snapshot.npz") as saved:
        grown = GraphSnapshot(
            *(saved[key] for key in ("centroids", "act_chunk", "act_concept", "act_weight")), *([np.empty(0)] * 3)
        )
    data = load(directory, result["arm"]["vectors"])
    cfg = engine.EngineConfig(**result["config"])
    analytics = Profile(**profiles("ig_analytics", design["analytics_profile"]))
    grid = design["shape"]
    points = []
    for values in itertools.product(*grid.values()):
        point = dict(zip(grid, values, strict=True))
        moved = dataclasses.replace(
            cfg,
            related_to_peer_count=point["peers"],
            related_to_min_weight=round(cfg.related_to_min_weight + point["floor_shift"], 6),
        )
        chosen = analytics.model_copy(update={k: point[k] for k in ("lambda_ent", "resolution_l1", "resolution_l2")})
        points.append(point | panel(grown, moved, data, chosen))
    return points


def load(directory: Path, name: str) -> dict[str, np.ndarray]:
    with np.load(directory / f"{name}.npz") as loaded:
        return dict(loaded)


def provenance(design: Path) -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=Path(__file__).parent).stdout.strip()

    return {
        "design_sha256": hashlib.sha256(design.read_bytes()).hexdigest(),
        "commit": git("rev-parse", "HEAD") or None,
        "modified": bool(git("status", "--porcelain")),  # the tree differs from the commit
        "variables": {name: os.environ.get(name) for name in [*NUMERIC, "OPENBLAS_CORETYPE"]},
        "libraries": {name: metadata.version(name) for name in LIBRARIES},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    out = commands.add_parser("export")
    out.add_argument("corpus")
    out.add_argument("file", type=Path)
    out.add_argument("--texts", action="store_true")
    run = commands.add_parser("run")
    run.add_argument("design", type=Path)
    run.add_argument("dir", type=Path)
    run.add_argument("arms", nargs="*")
    run.add_argument("--holdout", action="store_true")
    shown = commands.add_parser("shape")
    shown.add_argument("design", type=Path)
    shown.add_argument("dir", type=Path)
    shown.add_argument("arm")
    args = parser.parse_args()
    if args.command == "export":
        export(os.environ["IG_ADMIN_DATABASE_URL"], args.corpus, args.file, args.texts)
        return 0
    if unset := [f"{name}={value}" for name, value in NUMERIC.items() if os.environ.get(name) != value]:
        parser.error(f"the graph image's numeric settings are required: {' '.join(unset)}")
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "shape":
        found = shape(design, args.dir, args.arm)
        (args.dir / f"{args.arm}.shape.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        return 0
    if unknown := set(args.arms) - {arm["name"] for arm in design["arms"]}:
        parser.error(f"no such arm: {', '.join(sorted(unknown))}")
    reference = load(args.dir, design["reference"]["vectors"])
    holdout = None
    if args.holdout:
        own = json.loads((args.dir / f"{design['reference']['arm']}.json").read_text(encoding="utf-8"))
        at = own["runs"][0]["curve"][str(design["rule"]["holdout_batches"])]
        holdout = {"concepts": at["concepts"], "related_pairs": at["related_pairs"]}
    for arm in design["arms"]:
        if args.arms and arm["name"] not in args.arms:
            continue
        result, grown = run_arm(arm, design, load(args.dir, arm["vectors"]), reference, print_line, holdout)
        result["provenance"] = provenance(args.design)
        stem = f"{arm['name']}.holdout" if holdout else arm["name"]
        (args.dir / f"{stem}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        if not holdout:
            arrays = {key: getattr(grown, key) for key in ("centroids", "act_chunk", "act_concept", "act_weight")}
            np.savez_compressed(args.dir / f"{arm['name']}.snapshot.npz", **arrays)
    return 0


def print_line(line: dict[str, Any]) -> None:
    print(json.dumps(line), flush=True)


if __name__ == "__main__":
    sys.exit(main())
