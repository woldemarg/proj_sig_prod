import dataclasses
import math
from collections import Counter
from typing import Any

import numpy as np
import pytest
from entity_kernels import cap, edges, medians, mutual, reach, rho, screened, shared, term
from entity_layer import entity_edges, holdings
from ig_analytics import supergraph
from ig_analytics.export import Export
from ig_graph import engine
from ig_graph.snapshot import GraphSnapshot
from sklearn.metrics.pairwise import cosine_similarity
from topology import config, profiles


def built(concepts: list[tuple[int, dict[int, int]]]) -> tuple[GraphSnapshot, np.ndarray]:
    """A graph of concepts, each `(members, {entity: chunks})`: its member chunks numbered in turn, and the entity on
    the first that many of them."""
    act_chunk, act_concept, links, row = [], [], [], 0
    for concept, (members, held) in enumerate(concepts):
        rows = list(range(row, row + members))
        act_chunk += rows
        act_concept += [concept] * members
        links += [[r, entity] for entity, f in held.items() for r in rows[:f]]
        row += members
    shot = GraphSnapshot(
        np.zeros((len(concepts), 2)), np.array(act_chunk), np.array(act_concept), np.ones(row), *[np.empty(0)] * 3
    )
    return shot, np.array(links).reshape(-1, 2)


def doubled(grown: GraphSnapshot, links: np.ndarray, rows: int) -> tuple[GraphSnapshot, np.ndarray]:
    """Every chunk twice: a copy `rows` further on, in the same concept and with the same entities."""
    shot = dataclasses.replace(
        grown,
        act_chunk=np.r_[grown.act_chunk, grown.act_chunk + rows],
        act_concept=np.r_[grown.act_concept, grown.act_concept],
        act_weight=np.r_[grown.act_weight, grown.act_weight],
    )
    return shot, np.r_[links, links + [rows, 0]]


def test_the_shared_minimum_sums_as_the_supergraph_does_and_relative_frequencies_divide_by_members() -> None:
    grown, links = built([(3, {1: 2, 2: 1}), (2, {1: 1, 3: 1}), (4, {2: 2, 3: 1}), (1, {2: 1})])
    anchors = {1: 1.3, 2: 0.7, 3: 2.1}
    product = [(lo, hi, w) for lo, hi, _, _, w in entity_edges(grown, links, anchors)]
    assert shared(holdings(grown, links), anchors) == product  # bit for bit
    found = {(u, v): s for u, v, s in term(grown, links, anchors, 10, "relative-dense", 25)}
    expected = {(0, 1): 0.65 / 2, (0, 2): 0.7 / 3 / 2, (0, 3): 0.7 / 3 / math.sqrt(2), (1, 2): 0.525 / 2}
    assert found == pytest.approx(expected | {(2, 3): 0.35 / math.sqrt(2)})
    assert term(grown, links, anchors, 10, "today-dense", 25) == product
    assert edges("today-dense", 10, 25)(grown, links, anchors) == entity_edges(grown, links, anchors)  # the halves'


def test_a_lone_chance_entity_scores_below_ten_shared_ones_once_the_norm_is_smoothed() -> None:
    ten = dict.fromkeys(range(10), 5)
    grown, links = built([(25, {99: 1}), (30, {99: 1}), (20, ten | {50: 1, 51: 1}), (20, ten | {60: 1, 61: 1})])
    anchors = dict.fromkeys(set(links[:, 1].tolist()), 1.0)
    for kernel in ("cosine", "lift"):
        found = {(u, v): s for u, v, s in term(grown, links, anchors, 95, f"{kernel}-dense", 25)}
        assert found[0, 1] < found[2, 3] < 1, kernel  # unsmoothed, the lone entity would score 1


def test_the_smoothing_mass_is_read_on_the_concepts_the_term_reaches() -> None:
    pair = [(4, {1: 2, 2: 1}), (3, {1: 1, 2: 2}), (6, {})]  # with chunks of no entity, so both lift entities 1-2
    alone = [(5, {7: 2}), (6, {8: 3})]  # each holds an entity no other concept holds: the term never reaches them
    for kernel in ("cosine", "lift"):
        weights = []
        for concepts in (pair, pair + alone):
            grown, links = built(concepts)
            rows = sum(members for members, _ in concepts)
            weights.append(term(grown, links, dict.fromkeys(range(1, 9), 1.0), rows, f"{kernel}-dense", 25))
        assert weights[0] and [(u, v) for u, v, _ in weights[1]] == [(0, 1)], kernel
        if kernel == "cosine":  # lift's weight reads q(a) = d_a / N, which the extra rows move
            assert [w for *_, w in weights[1]] == pytest.approx([w for *_, w in weights[0]]), kernel


def test_the_profile_kernels_do_not_move_when_every_chunk_is_duplicated() -> None:
    grown, links = built([(4, {1: 2, 2: 1}), (3, {1: 1, 3: 2}), (5, {2: 3, 3: 1}), (2, {2: 1, 4: 2})])
    anchors = {1: 1.1, 2: 0.4, 3: 0.9, 4: 1.7}  # a fixed entity set: the status rule's bounds are tested apart
    again, linked = doubled(grown, links, 14)
    for kernel in ("cosine", "lift"):
        once = {(u, v): s for u, v, s in term(grown, links, anchors, 14, f"{kernel}-dense", 25)}
        twice = {(u, v): s for u, v, s in term(again, linked, anchors, 28, f"{kernel}-dense", 25)}
        assert once and twice == pytest.approx(once), kernel


def test_lift_gives_nothing_to_an_entity_as_frequent_in_a_concept_as_in_the_corpus() -> None:
    # entity 1 holds a quarter of each concept's chunks and a quarter of the corpus; entity 2 is all of concepts 2-3
    grown, links = built([(4, {1: 1}), (4, {1: 1}), (4, {1: 1, 2: 4}), (4, {1: 1, 2: 4})])
    found = term(grown, links, {1: 1.0, 2: 1.0}, 16, "lift-dense", 25)
    assert [(u, v) for u, v, _ in found] == [(2, 3)]


def test_the_analytics_service_s_term_is_lift_in_the_mutual_frame_bit_for_bit_at_any_block() -> None:
    # concept 0 shares an anchor with each of 1-3 alike: three equal neighbours, room for two, the higher two taken
    concepts = [(6, {1: 2, 2: 2, 3: 2}), (4, {1: 2}), (4, {2: 2}), (4, {3: 2}), (4, {4: 2, 5: 1}), (3, {4: 1, 5: 2})]
    grown, links = built(concepts)
    rows, degree = sum(members for members, _ in concepts), Counter(links[:, 1].tolist())
    related = [(0, 1, 0.5), (2, 4, 0.3), (3, 5, 0.6)]
    expected = term(grown, links, dict.fromkeys(degree, 1.0), rows, "lift-mutual", 2)
    members = dict(enumerate(np.bincount(grown.act_concept).tolist()))
    export = Export(0, 0, members, related, {}, holdings(grown, links), [], {}, dict(degree), rows, members)
    dense = {(u, v) for u, v, _ in term(grown, links, dict.fromkeys(degree, 1.0), rows, "lift-dense", 2)}
    assert (0, 1) in dense and [(u, v) for u, v, _ in expected] == [(0, 2), (0, 3), (4, 5)]
    for cells in (1, 5, 36):
        found = supergraph.entity_term(export, 1.0, 2, cells)
        assert found.pairs == expected and found.rho == rho(related, expected, 6, 1.0)  # equal, not approximately
        assert found.reach == reach(expected, 6) == 5 / 6  # concept 1 keeps no mutual pair


def test_the_status_rule_s_bound_of_each_kernel() -> None:
    assert [cap(kernel, 10_000) for kernel in ("today", "relative", "cosine", "lift")] == [50, 100, 100, 10_000]
    assert cap("cosine", 900) == 50  # never under today's


def test_the_mutual_frame_is_the_engine_s_neighbour_rule() -> None:
    centroids = np.random.default_rng(3).normal(size=(30, 8))
    sims = cosine_similarity(centroids)
    pairs = [(u, v, float(sims[u, v])) for u in range(30) for v in range(u + 1, 30) if sims[u, v] > 0]
    cfg = dataclasses.replace(
        config(profiles("ig_graph", "parity"), {}, None, 4, 42, {"rho": None, "values": {}}),
        related_to_min_weight=0.0,
    )
    rule = {(e["source"], e["target"]) for e in engine.calculate_knn_topology(centroids, cfg)}
    found = mutual(pairs, 30, 4)
    assert {(u, v) for u, v, _ in found} == rule and all(u < v for u, v, _ in found)
    assert max(np.bincount(np.array([[u, v] for u, v, _ in found]).ravel())) <= 4
    # equal weights fall by concept order: of three equal neighbours with room for two, the higher two are taken
    assert [(u, v) for u, v, _ in mutual([(0, 1, 0.5), (0, 2, 0.5), (0, 3, 0.5)], 4, 2)] == [(0, 2), (0, 3)]


def test_the_weight_s_scale_fades_only_when_the_term_reaches_under_half_the_concepts() -> None:
    semantic = [(0, 1, 0.5), (2, 3, 0.5)]  # 1.0 over four concepts: 0.25 a concept
    assert rho(semantic, [(0, 1, 0.4), (2, 3, 0.6)], 4, 1.0) == pytest.approx(0.25 / 0.25)
    assert rho(semantic, [(0, 1, 1.0)], 4, 1.0) == pytest.approx(0.25 / 0.5)  # half the concepts: no fade
    assert rho(semantic, [(0, 1, 1.0)], 8, 1.0) == pytest.approx(0.125 / 0.5 * 0.5)  # a quarter: halved
    assert rho(semantic, [], 4, 1.0) == 0.0


def test_detections_of_one_map_give_each_number_s_median_and_the_first_of_anything_else() -> None:
    panels = [
        {"n": n, "share": s, "card": {"k": n}, "flag": True, "none": None} for n, s in ((3, 0.4), (5, 0.1), (4, 0.9))
    ]
    assert medians(panels) == {"n": 4, "share": 0.4, "card": {"k": 3}, "flag": True, "none": None}
    assert medians(panels[:1]) == panels[0]
    assert medians([{"m": 1}, {"m": None}]) == {"m": 1}  # a number some detection lacks is not a median


def test_the_screen_reads_a_term_s_topics_reach_and_cost() -> None:
    grown, links = built([(2, {1: 1}), (2, {1: 1, 2: 1}), (2, {2: 1}), (2, {})])
    data: dict[str, Any] = {"topics": np.array(list("aaaabbbb"))}
    found = screened(grown, data, [(0, 1, 1.0), (1, 2, 3.0)], [(0, 1, 0.5), (2, 3, 0.5)], links)
    assert found["precision"] == 0.25 and found["chance"] == pytest.approx(2 / 6, abs=1e-4)
    assert found["reach"] == 0.75 and found["single"] == pytest.approx(2 / 3, abs=1e-4)  # of the concepts with one
    # incident weight a concept: the semantic term 0.5 each; the entity term 1, 4 and 3 on the three it reaches
    assert found["edges_per_concept"] == 0.5 and found["ratio"] == pytest.approx(0.5 / (8 / 3), abs=1e-4)
