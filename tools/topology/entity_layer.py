"""The entity layers of the topology experiments (`docs/plans/entity-weight-experiments.md`,
`docs/plans/joint-calibration-experiments.md`): a layer recounted over an arm's rows, a concept's holdings of each
entity, the name layer's term merged into the supergraph's, and the map's held-out entity cohesion."""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import math
from collections import Counter, defaultdict

import networkx as nx
import numpy as np
from ig_analytics import detect, health, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_graph.snapshot import GraphSnapshot


def layer(links: np.ndarray, rows: int, cap: int) -> tuple[np.ndarray, dict[int, float]]:
    """One entity layer recounted over `rows` chunks (04 §7.3's status rule, migration 0021's specificity): the
    links `(row, entity)` of its bridging entities, those in 2 to `cap` chunks, and each one's `ln(1 + N / d)`."""
    degree = Counter(links[:, 1].tolist())
    bridging = {entity: math.log(1 + rows / d) for entity, d in degree.items() if 2 <= d <= cap}
    keep = np.fromiter((entity in bridging for entity in links[:, 1].tolist()), dtype=bool, count=len(links))
    return links[keep], bridging


def layers(data: dict[str, np.ndarray], caps: tuple[int, int]) -> dict[str, tuple[np.ndarray, dict[int, float]]]:
    """Both entity layers of the rows: recounted from every link at `caps` where the export holds them; else the
    stack's bridging mentions as exported, and no name layer."""
    if "links" not in data:
        return {"mention": (data["mentions"], {int(a): float(s) for a, s in data["anchors"].tolist()})}
    links, rows = data["links"], len(data["x"])
    return {
        kind: layer(links[links[:, 2] == flag][:, :2], rows, cap)
        for kind, flag, cap in (("mention", 0, caps[0]), ("name", 1, caps[1]))
    }


def holdings(grown: GraphSnapshot, links: np.ndarray) -> list[tuple[int, int, int]]:
    """`f(u, a)`: the member chunks of each concept that hold each entity, by the links `(row, entity)`."""
    held: defaultdict[int, list[int]] = defaultdict(list)
    for row, entity in links[:, :2].tolist():
        held[row].append(entity)
    found = Counter(
        (concept, a)
        for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True)
        for a in held[row]
    )
    return [(u, a, f) for (u, a), f in sorted(found.items())]


def merged(edges: list[supergraph.Edge], names: list[supergraph.Edge]) -> list[supergraph.Edge]:
    """The supergraph's edges with the name layer's term added to the entity term, pair by pair:
    `w = λ_sem·w_sem + λ_ent·w_mention + γ_name·w_name`."""
    total = {(lo, hi): [w, s, e] for lo, hi, w, s, e in edges}
    for lo, hi, w, _, e in names:
        cell = total.setdefault((lo, hi), [0.0, 0.0, 0.0])
        cell[0], cell[2] = cell[0] + w, cell[2] + e
    return [(lo, hi, w, s, e) for (lo, hi), (w, s, e) in sorted(total.items())]


@dataclasses.dataclass(frozen=True)
class Held:
    """A graph's mention layer in two halves (`halves`): each half's entity term at weight 1, and the graphs of every
    concept a partition is scored on, each half's term and its cross-chunk term (`apart`)."""

    terms: tuple[list[supergraph.Edge], list[supergraph.Edge]]
    scored: tuple[nx.Graph, nx.Graph]
    apart: tuple[nx.Graph, nx.Graph]


def halves(links: np.ndarray, anchors: dict[int, float]) -> list[tuple[np.ndarray, dict[int, float]]]:
    """The layer's bridging entities in two halves, dealt in turn in order of their chunk count (ties by a hash of the
    identifier), so that rare and common entities split evenly: each half's links and anchors."""
    degree = Counter(links[:, 1].tolist())
    order = sorted(anchors, key=lambda a: (degree[a], hashlib.blake2b(str(a).encode(), digest_size=8).digest()))
    found = []
    for half in (set(order[0::2]), set(order[1::2])):
        keep = np.fromiter((entity in half for entity in links[:, 1].tolist()), dtype=bool, count=len(links))
        found.append((links[keep], {a: anchors[a] for a in sorted(half)}))
    return found


def apart(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> list[tuple[int, int, float]]:
    """The entity term at weight 1 counted only through chunks that are not members of both concepts: per anchor,
    `idf(a) · min(|S_u − S_v|, |S_v − S_u|)` over each concept's member chunks `S` that hold it, divided as the
    supergraph divides, by `sqrt(|A(u)| · |A(v)|)`."""
    held: defaultdict[int, list[int]] = defaultdict(list)
    for row, entity in links[:, :2].tolist():
        held[row].append(entity)
    chunks: defaultdict[int, defaultdict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True):
        for a in held[row]:
            chunks[a][concept].add(row)
    count = Counter(concept for holders in chunks.values() for concept in holders)  # |A(u)|
    shared: defaultdict[tuple[int, int], float] = defaultdict(float)
    for a in sorted(chunks):
        for (u, s_u), (v, s_v) in itertools.combinations(sorted(chunks[a].items()), 2):
            if f := min(len(s_u - s_v), len(s_v - s_u)):
                shared[u, v] += anchors[a] * f
    return [(u, v, s / math.sqrt(count[u] * count[v])) for (u, v), s in sorted(shared.items())]


def held_out(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> Held:
    """The halves of a graph's mention layer, their terms and their scoring graphs, built once per graph."""
    nodes = range(len(grown.centroids))
    terms, scored, cross = [], [], []
    for part, kept in halves(links, anchors):
        found = Export(
            epoch=0, growth_run=0, concepts={}, related=[], anchors=kept, holdings=holdings(grown, part), comention=[]
        )
        terms.append(supergraph.edges(found, 0.0, 1.0))
        scored.append(health.graph(nodes, ((lo, hi, w) for lo, hi, w, _, _ in terms[-1])))
        cross.append(health.graph(nodes, apart(grown, part, kept)))
    return Held((terms[0], terms[1]), (scored[0], scored[1]), (cross[0], cross[1]))


def modularity(graph: nx.Graph, level: dict[int, int]) -> float:
    """A level's modularity on a weighted graph of every concept; 0 on a graph without weight."""
    if not graph.size(weight="weight"):
        return 0.0
    return float(nx.community.modularity(graph, detect.groups(level).values(), weight="weight"))


def cohesion(
    concepts: dict[int, int],
    terms: tuple[list[supergraph.Edge], list[supergraph.Edge]],
    levels: detect.Levels,
    analytics: Profile,
    held: Held,
) -> dict[str, float]:
    """The map's held-out entity cohesion (`docs/plans/entity-weight-experiments.md`): for each half, the two levels
    detected with the mention term read from that half only, at the same weight, scored by modularity on the other
    half's term (`entity_cohesion`) and on its cross-chunk term (`cross_chunk_cohesion`); the mean over the halves.
    Weight 0 reads no entity, so both halves' levels are the map's own `levels`. `terms` are the supergraph's mention
    edges and the name layer's."""
    mentions, names = terms
    semantic = [(lo, hi, s, s, 0.0) for lo, hi, _, s, _ in mentions if s > 0]
    scores: defaultdict[str, list[float]] = defaultdict(list)
    for k, term in enumerate(held.terms):
        own = levels
        if analytics.lambda_ent:
            scaled = [(lo, hi, analytics.lambda_ent * w, 0.0, analytics.lambda_ent * w) for lo, hi, w, _, _ in term]
            own = detect.levels(concepts, merged(semantic, names + scaled), analytics, ({}, {}), {})
        for name, graphs in (("entity_cohesion", held.scored), ("cross_chunk_cohesion", held.apart)):
            for tag, level in zip(("l1", "l2"), own, strict=True):
                scores[f"{name}_{tag}"].append(modularity(graphs[1 - k], level))
    return {key: round(float(np.mean(found)), 4) for key, found in scores.items()}
