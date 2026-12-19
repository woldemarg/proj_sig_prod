"""Health reports (05 §7.4; PL-56) on hand-made graphs: the markers of the three layers, computed by hand here."""

import random
from collections import Counter

import pytest
from ig_analytics.detect import Grain
from ig_analytics.export import Export
from ig_analytics.health import report
from ig_analytics.supergraph import Edge, Term

# concepts 1-6, 6 of four members, a related path 1-2-3; anchors 10-16, a co-mention triangle 10-11-12 with a tail
# 12-13-14-15, 16 alone
EXPORT = Export(
    epoch=2,
    growth_run=1,
    concepts={concept: 1 for concept in range(1, 6)} | {6: 4},
    related=[(1, 2, 0.9), (2, 3, 0.8)],
    anchors={anchor: 1.0 for anchor in range(10, 17)},
    holdings=[],
    comention=[(10, 11), (10, 12), (11, 12), (12, 13), (13, 14), (14, 15)],
)
EDGES: list[Edge] = [(1, 2, 1.2, 0.9, 0.3), (1, 3, 0.2, 0.0, 0.2), (2, 3, 0.8, 0.8, 0.0), (4, 5, 0.5, 0.0, 0.5)]
LEVELS = ({1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 2}, {1: 7, 2: 7, 3: 7, 4: 7, 5: 7, 6: 8})
PLAIN = Grain(0.25, 1.0, 1.0, None)  # level 2 at the profile's resolution, no factor and no share bound


def modularity(edges: list[Edge], partition: dict[int, int]) -> float:
    """Weighted modularity at resolution 1, by its definition."""
    total = sum(weight for _, _, weight, _, _ in edges)
    inside: Counter[int] = Counter()
    degree: Counter[int] = Counter()
    for lo, hi, weight, _, _ in edges:
        degree[partition[lo]] += weight
        degree[partition[hi]] += weight
        if partition[lo] == partition[hi]:
            inside[partition[lo]] += weight
    return sum(inside[c] / total - (degree[c] / (2 * total)) ** 2 for c in degree)


def test_the_markers_of_the_three_layers() -> None:
    found = report(EXPORT, EDGES, LEVELS, Grain(0.3, 2.5, 2.0, 0.3536))
    assert found["latent"] == {
        "concepts": 6,
        "related_edges": 2,
        "isolated_concepts": 3,
        "components": 4,
        "giant_component": 3,
        "degree_max": 2,
    }
    structural = found["structural"]
    assert {name: value for name, value in structural.items() if name not in ("clustering", "modularity")} == {
        "bridging_anchors": 7,
        "comention_edges": 6,
        "isolated_anchors": 1,
        "components": 2,
        "giant_component": 6,
        "degree_max": 3,
    }
    # two nodes of the triangle at 1, its joint at 1/3, the rest at 0; Louvain at resolution 1 parts the triangle
    # (3 edges, degree 7) from the tail (2 edges, degree 5), of 6 edges; at resolution 2 it would part the tail more
    assert structural["clustering"] == pytest.approx((2 + 1 / 3) / 7)
    assert structural["modularity"] == pytest.approx(3 / 6 - (7 / 12) ** 2 + 2 / 6 - (5 / 12) ** 2)
    supergraph = found["supergraph"]
    assert {name: value for name, value in supergraph.items() if not name.startswith("modularity")} == {
        "edges": 4,
        "edges_semantic": 2,
        "edges_entity": 3,
        "isolated_concepts": 1,
        "components": 3,
        "communities_l1": 3,
        "communities_l2": 2,
        "size_max_l1": 3,
        "size_max_l2": 5,
        "share_max_l1": 4 / 9,  # of the memberships: concept 6 alone, over the three of one member each
        "share_max_l2": 5 / 9,
        "resolution_l2": 0.3,  # as given: the resolution level 2 was detected at, its factor and share bound
        "resolution_factor_l1": 2.5,
        "resolution_factor_l2": 2.0,
        "share_bound_l2": 0.3536,
    }
    assert supergraph["modularity_l1"] == pytest.approx(modularity(EDGES, LEVELS[0]))
    assert supergraph["modularity_l2"] == pytest.approx(modularity(EDGES, LEVELS[1]))


def test_the_entity_term_s_scale_reach_and_share_of_the_weight() -> None:
    term = Term([(1, 3, 0.4), (4, 5, 0.9)], 1.5, 4 / 6)  # as the term gave them; the share is the edges' own
    found = report(EXPORT, EDGES, LEVELS, PLAIN, term)["supergraph"]
    named = {"entity_rho": 1.5, "entity_reach": 4 / 6, "entity_share": pytest.approx((0.3 + 0.2 + 0.5) / 2.7)}
    assert {name: found[name] for name in named} == named
    assert not named.keys() & report(EXPORT, EDGES, LEVELS, PLAIN)["supergraph"].keys()  # no term, no marker
    for seed in range(5):
        shuffled = random.Random(seed).sample(EDGES, len(EDGES))
        assert report(EXPORT, shuffled, LEVELS, PLAIN, term) == report(EXPORT, EDGES, LEVELS, PLAIN, term)


def test_the_markers_do_not_depend_on_the_order_of_the_export_s_rows() -> None:
    comention = [(a, b) for a in range(40) for b in range(a + 1, 40) if (a * 7 + b * 3) % 11 < 2]  # Louvain-sensitive
    base = Export(**(vars(EXPORT) | {"anchors": dict.fromkeys(range(40), 1.0), "comention": comention}))
    expected = report(base, EDGES, LEVELS, PLAIN)
    for seed in range(20):
        rows = random.Random(seed)
        anchors = dict(rows.sample(sorted(base.anchors.items()), len(base.anchors)))
        shuffled = Export(**(vars(base) | {"anchors": anchors, "comention": rows.sample(comention, len(comention))}))
        assert report(shuffled, rows.sample(EDGES, len(EDGES)), LEVELS, PLAIN) == expected  # equal, not approximately


def test_a_layer_without_nodes_or_edges_has_counts_and_no_ratio() -> None:
    empty = Export(epoch=1, growth_run=1, concepts={}, related=[], anchors={}, holdings=[], comention=[])
    found = report(empty, [], ({}, {}), PLAIN)
    assert found["latent"] == dict.fromkeys(found["latent"], 0)
    assert (found["structural"]["clustering"], found["structural"]["modularity"]) == (None, None)
    assert found["supergraph"]["modularity_l1"] is None and found["supergraph"]["communities_l1"] == 0
    lone = Export(**(vars(empty) | {"concepts": {1: 1, 2: 1}, "anchors": {10: 1.0}}))
    found = report(lone, [], ({1: 0, 2: 1}, {1: 0, 2: 0}), PLAIN)
    assert found["structural"]["clustering"] == 0 and found["structural"]["modularity"] is None
    assert (found["supergraph"]["isolated_concepts"], found["supergraph"]["modularity_l2"]) == (2, None)
