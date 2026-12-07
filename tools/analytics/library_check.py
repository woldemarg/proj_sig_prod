"""Stage 6 library check (plan WP6.1; ADR 0006; 05 §11, §12 A-3): which community-detection library analytics uses.

    uv run --no-project --with numpy --with scipy --with graspologic-native==1.3.1 --with igraph==1.0.0 \\
        --with leidenalg==0.12.0 python tools/analytics/library_check.py

Each candidate runs Leiden on modularity behind one function, `detect(graph, resolution, seed, start)`, the shape the
service gives its library (05 §4). On planted-partition graphs it must show the four properties of A-3 together:

1. `connected`: every community induces a connected subgraph, also when the start holds disconnected communities;
2. `resolution`: a lower resolution gives fewer communities on a graph whose blocks must merge;
3. `seed`: two calls with one seed give one membership;
4. `warm_start`: started from its own result on the same graph, it returns that result, at both levels.

Level 2 runs on the aggregated graph: a node per level-1 community, the weight inside a community on its self-loop
(plan decision 7). `aggregation` holds that encoding to the library's own modularity: the level-1 partition must score
the same with its communities as the aggregated graph's nodes as on the original. `recovers_level_2`: level 2 on the
aggregated graph, read back on the nodes, equals the planted groups. A candidate that fails a check is out. The
graphs hold no isolated node: the service gives each isolated concept a community of its own.
"""

from __future__ import annotations

import json
import random
import sys
from collections.abc import Callable
from importlib import metadata
from typing import Any

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

Edges = list[tuple[int, int, float]]  # (u, v, weight), u <= v; u == v is a self-loop
Detect = Callable[[int, Edges, float, int, list[int] | None], list[int]]
Score = Callable[[int, Edges, list[int], float], float]
SEED, LOW, HIGH = 42, 0.25, 4.0
GRAPHS = range(2, 12)  # generator seeds of the two-level graphs


def planted(blocks: list[list[int]], p: list[float], seed: int) -> tuple[int, Edges]:
    """Nodes in `blocks` of super-blocks; an edge joins two nodes with p[0] in a block, p[1] in a super-block and p[2]
    otherwise, its weight uniform in [0.5, 1.5]."""
    rng = np.random.default_rng(seed)
    sizes = [(g, size) for g, row in enumerate(blocks) for size in row]
    block = [b for b, (_, size) in enumerate(sizes) for _ in range(size)]
    group = [g for g, size in sizes for _ in range(size)]
    n, edges = len(block), []
    for u in range(n):
        for v in range(u + 1, n):
            chance = p[0] if block[u] == block[v] else p[1] if group[u] == group[v] else p[2]
            if rng.random() < chance:
                edges.append((u, v, float(rng.uniform(0.5, 1.5))))
    return n, edges


def aggregate(edges: Edges, membership: list[int]) -> tuple[int, Edges]:
    """The graph of communities: summed weights between them, and the weight inside each on its self-loop."""
    summed: dict[tuple[int, int], float] = {}
    for u, v, w in edges:
        a, b = sorted((membership[u], membership[v]))
        summed[a, b] = summed.get((a, b), 0.0) + w
    return max(membership) + 1, [(a, b, w) for (a, b), w in sorted(summed.items())]


def canonical(membership: list[int]) -> list[int]:
    first: dict[int, int] = {}
    return [first.setdefault(c, len(first)) for c in membership]


def connected(n: int, edges: Edges, membership: list[int]) -> bool:
    inside = [(u, v) for u, v, _ in edges if membership[u] == membership[v] and u != v]
    rows, cols = [u for u, _ in inside], [v for _, v in inside]
    graph = coo_matrix((np.ones(len(inside)), (rows, cols)), shape=(n, n))
    _, component = connected_components(graph, directed=False)
    return all(len({component[i] for i in range(n) if membership[i] == c}) == 1 for c in set(membership))


def graspologic() -> tuple[Detect, Score]:
    import graspologic_native as gn

    def detect(n: int, edges: Edges, resolution: float, seed: int, start: list[int] | None) -> list[int]:
        listed = [(str(u), str(v), w) for u, v, w in edges]
        begin = None if start is None else {str(i): c for i, c in enumerate(start)}
        _, found = gn.leiden(
            listed, starting_communities=begin, resolution=resolution, seed=seed, iterations=ITERATIONS
        )
        return [found[str(i)] for i in range(n)]

    def score(n: int, edges: Edges, membership: list[int], resolution: float) -> float:
        listed = [(str(u), str(v), w) for u, v, w in edges]
        return float(gn.modularity(listed, {str(i): c for i, c in enumerate(membership)}, resolution))

    return detect, score


def igraph_graph(n: int, edges: Edges) -> Any:
    import igraph

    graph = igraph.Graph(n=n, edges=[(u, v) for u, v, _ in edges])
    graph.es["weight"] = [w for _, _, w in edges]
    return graph


def igraph_leiden() -> tuple[Detect, Score]:
    import igraph

    def detect(n: int, edges: Edges, resolution: float, seed: int, start: list[int] | None) -> list[int]:
        igraph.set_random_number_generator(random.Random(seed))
        graph = igraph_graph(n, edges)
        found = graph.community_leiden(
            objective_function="modularity", weights="weight", resolution=resolution, initial_membership=start,
            n_iterations=-1, node_weights=graph.strength(weights="weight", loops=True),
        )  # fmt: skip  # without node_weights it leaves a self-loop's weight out of a node's strength
        return list(found.membership)

    def score(n: int, edges: Edges, membership: list[int], resolution: float) -> float:
        return float(igraph_graph(n, edges).modularity(membership, weights="weight", resolution=resolution))

    return detect, score


def leidenalg() -> tuple[Detect, Score]:
    import leidenalg as la

    def detect(n: int, edges: Edges, resolution: float, seed: int, start: list[int] | None) -> list[int]:
        found = la.find_partition(
            igraph_graph(n, edges), la.RBConfigurationVertexPartition, initial_membership=start, weights="weight",
            n_iterations=-1, seed=seed, resolution_parameter=resolution,
        )  # fmt: skip
        return list(found.membership)

    def score(n: int, edges: Edges, membership: list[int], resolution: float) -> float:
        graph = igraph_graph(n, edges)
        partition = la.RBConfigurationVertexPartition(
            graph, membership, weights="weight", resolution_parameter=resolution
        )
        return float(partition.quality())

    return detect, score


# graspologic-native has no until-stable mode (igraph and leidenalg run until stable): full Leiden cycles per call
ITERATIONS = 50
CANDIDATES = {"graspologic-native": graspologic, "igraph": igraph_leiden, "leidenalg": leidenalg}


def check(make: Callable[[], tuple[Detect, Score]]) -> dict[str, Any]:
    detect, score = make()
    flat = planted([[30]] * 8, [0.3, 0.005, 0.005], 1)
    nested = planted([[12] * 4] * 4, [0.6, 0.06, 0.002], 2)
    result: dict[str, Any] = {}

    result["connected"] = all(  # started from nothing and from a partition whose communities are all disconnected
        connected(*g, detect(*g, r, SEED, s))
        for g in (flat, nested)
        for r in (LOW, 1.0, HIGH)
        for s in (None, [i % 5 for i in range(g[0])])
    )

    counts = {r: len(set(detect(*nested, r, SEED, None))) for r in (LOW, 1.0, HIGH)}
    result["resolution"] = counts[LOW] < counts[1.0] < counts[HIGH]
    result["communities_by_resolution"] = counts

    result["seed"] = all(detect(*graph, 1.0, SEED, None) == detect(*graph, 1.0, SEED, None) for graph in (flat, nested))

    planted_blocks = [b for b in range(8) for _ in range(30)]
    planted_groups = [g for g in range(4) for _ in range(48)]
    result["recovers_level_1"] = canonical(detect(*flat, 1.0, SEED, None)) == planted_blocks
    warm, recovered, aggregated = 0, 0, 0
    for graph_seed in GRAPHS:  # two levels on planted graphs whose level-1 communities must merge
        graph = planted([[12] * 4] * 4, [0.6, 0.06, 0.002], graph_seed)
        level1 = detect(*graph, 1.0, SEED, None)
        upper = aggregate(graph[1], level1)
        aggregated += abs(score(*upper, sorted(set(level1)), LOW) - score(*graph, level1, LOW)) < 1e-9
        level2 = detect(*upper, LOW, SEED, None)
        same1 = canonical(detect(*graph, 1.0, SEED, level1)) == canonical(level1)
        warm += same1 and canonical(detect(*upper, LOW, SEED, level2)) == canonical(level2)
        recovered += canonical([level2[c] for c in level1]) == planted_groups
    result["aggregation"] = f"{aggregated}/{len(GRAPHS)}"
    result["warm_start"] = f"{warm}/{len(GRAPHS)}"
    result["recovers_level_2"] = f"{recovered}/{len(GRAPHS)}"
    passed = result["recovers_level_1"] and aggregated == warm == recovered == len(GRAPHS)
    result["passed"] = passed and all(result[key] for key in ("connected", "resolution", "seed"))
    return result


def main() -> int:
    passed = []
    for name, make in CANDIDATES.items():
        meta = metadata.metadata(name)
        classifiers = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
        licence = meta.get("License-Expression") or meta.get("License") or ", ".join(classifiers)
        report = {"candidate": name, "version": meta["Version"], "licence": licence} | check(make)
        print(json.dumps(report), flush=True)
        if report["passed"]:
            passed.append(name)
    print(json.dumps({"passed": passed}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
