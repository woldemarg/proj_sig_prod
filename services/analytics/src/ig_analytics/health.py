"""Health reports (05 §7.4; PL-56): the markers of the three layers on a run's export, its supergraph and its two
levels, by layer and name, each a row of `health_reports`. The structural layer's are computed as the prototype
computes them, so that they compare with its reference (`fixtures/reference/health.json`): the co-mention graph
unweighted, networkx's average clustering, and the modularity of networkx's Louvain partition at its default
resolution with seed 42. A ratio that a graph without nodes or edges does not define is None. Under adaptive centring
the latent layer adds its run's frame (04 §3.3, step 3c): `centring_prior_weight` and `centring_pending_drift`, each the
largest over the scripts, and `centring_shift_count`."""

import math
from collections.abc import Iterable, Mapping

import networkx as nx

from ig_analytics.detect import Grain, groups, largest
from ig_analytics.export import Export
from ig_analytics.supergraph import Edge, Term

SEED = 42  # the prototype's, not the profile's (05 §7.4)
Value = int | float | None


def graph(nodes: Iterable[int], edges: Iterable[tuple[int, int, float]]) -> nx.Graph:
    """A graph with its nodes and its edges in order, so that Louvain visits the nodes and each node's neighbours the
    same way whatever the order of the export's rows (AN-11)."""
    found = nx.Graph()
    found.add_nodes_from(sorted(nodes))
    found.add_weighted_edges_from(sorted(edges))
    return found


def shape(found: nx.Graph, isolated: str) -> dict[str, Value]:
    """Nodes without an edge, connected components (an isolated node one of its own), the largest one's nodes and the
    largest degree."""
    degrees = [degree for _, degree in found.degree]
    sizes = [len(part) for part in nx.connected_components(found)]
    return {
        isolated: sum(degree == 0 for degree in degrees),
        "components": len(sizes),
        "giant_component": max(sizes, default=0),
        "degree_max": max(degrees, default=0),
    }


def report(
    export: Export,
    edges: list[Edge],
    levels: tuple[Mapping[int, int], Mapping[int, int]],
    grain: Grain,
    term: Term | None = None,
) -> dict[str, dict[str, Value]]:
    """The markers by layer; `levels` maps every exported concept, and no other, to its community of level 1 and of
    level 2, which were detected as finely as `grain` says, on `edges` that took the entity `term`, if any."""
    related = graph(export.concepts, export.related)
    comention = graph(export.anchors, ((lo, hi, 1) for lo, hi in export.comention))  # unweighted, as the prototype's
    supergraph = graph(export.concepts, ((lo, hi, weight) for lo, hi, weight, _, _ in edges))
    structural = {"bridging_anchors": comention.number_of_nodes(), "comention_edges": comention.number_of_edges()}
    structural |= shape(comention, "isolated_anchors") | {
        "clustering": nx.average_clustering(comention) if comention else None,
        "modularity": (
            nx.community.modularity(comention, nx.community.louvain_communities(comention, seed=SEED))
            if comention.number_of_edges()
            else None
        ),
    }
    connected = shape(supergraph, "isolated_concepts")
    markers: dict[str, Value] = {
        "edges": len(edges),
        "edges_semantic": sum(semantic > 0 for _, _, _, semantic, _ in edges),
        "edges_entity": sum(entity > 0 for _, _, _, _, entity in edges),
        "isolated_concepts": connected["isolated_concepts"],
        "components": connected["components"],
    }
    for level, partition in enumerate(levels, 1):
        parts = groups(partition)
        markers[f"communities_l{level}"] = len(parts)
        markers[f"size_max_l{level}"] = max(map(len, parts.values()), default=0)
        markers[f"share_max_l{level}"] = largest(partition, export.concepts)  # of the memberships, as `max_share_l2`
        weighted = nx.community.modularity(supergraph, parts.values()) if supergraph.number_of_edges() else None
        markers[f"modularity_l{level}"] = weighted  # by the edges' combined weight, at resolution 1
    markers |= grain._asdict()  # level 2's resolution, the profile's or the higher one the share bound moved it to
    if term is not None:  # the entity term's scale and reach, and its share of the edges' weight (05 AN-2)
        weight = math.fsum(w for _, _, w, _, _ in edges)  # exactly rounded, so in any order
        share = math.fsum(w_ent for *_, w_ent in edges) / weight if weight else 0.0
        markers |= {"entity_rho": term.rho, "entity_reach": term.reach, "entity_share": share}
    latent: dict[str, Value] = {"concepts": related.number_of_nodes(), "related_edges": related.number_of_edges()}
    if export.centring is not None:
        frame = export.centring
        latent |= {"centring_prior_weight": frame["prior_weight"], "centring_pending_drift": frame["pending_drift"]}
        latent["centring_shift_count"] = int(frame["shifts"])
    return {"latent": latent | shape(related, "isolated_concepts"), "structural": structural, "supergraph": markers}
