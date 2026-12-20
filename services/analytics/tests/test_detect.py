"""Communities in two levels (05 §7.2 steps 4 and 5; AN-3, AN-4, AN-5, AN-11; plan decision 7) on generated graphs:
planted communities are recovered, 05 §10 criteria 1 and 2 hold, the membership does not depend on the order of the
export's rows, and both levels start from the previous run's partition, defined on concepts (PL-55)."""

import itertools
import random
from collections.abc import Iterable

import leidenalg
import networkx as nx
import pytest
from ig_analytics import detect, health
from ig_analytics.detect import aggregate, carried, levels
from ig_analytics.export import Export
from ig_analytics.lineage import resolver
from ig_analytics.profile import Profile
from ig_analytics.supergraph import Edge, edges
from ig_common.profiles import profile_set
from pydantic import ValidationError

[_DEMO] = profile_set("ig_analytics")
# the default but level 2 at 0.25, which these planted graphs are built for, whatever the reference corpus's default
DEMO = Profile.model_validate(_DEMO["config"] | {"resolution_l2": 0.25})  # warm start, seed 42
COLD = DEMO.model_copy(update={"warm_start": False})
NONE: tuple[dict[int, int], dict[int, int]] = ({}, {})
CYCLE: list[Edge] = [  # a ring of six concepts
    (min(a, b), max(a, b), 1.0, 1.0, 0.0) for a, b in zip(range(1, 7), [2, 3, 4, 5, 6, 1], strict=True)
]


def one(concepts: Iterable[int]) -> dict[int, int]:
    """The concepts, each with one member."""
    return dict.fromkeys(concepts, 1)


def planted(blocks: list[list[int]], p: tuple[float, float, float], seed: int) -> tuple[dict[int, int], list[Edge]]:
    """Concepts from 101, one member each, in blocks of the given sizes, grouped by row; a pair is an edge with p[0]
    in a block, p[1] in a group and p[2] otherwise, its weight uniform in [0.5, 1.5]."""
    rng = random.Random(seed)
    sizes = [(g, size) for g, row in enumerate(blocks) for size in row]
    block = [b for b, (_, size) in enumerate(sizes) for _ in range(size)]
    group = [g for g, size in sizes for _ in range(size)]
    found: list[Edge] = []
    for u, v in itertools.combinations(range(len(block)), 2):
        if rng.random() < (p[0] if block[u] == block[v] else p[1] if group[u] == group[v] else p[2]):
            weight = rng.uniform(0.5, 1.5)
            found.append((101 + u, 101 + v, weight, weight, 0.0))
    return one(101 + i for i in range(len(block))), found


def parts(level: dict[int, int]) -> set[frozenset[int]]:
    return {frozenset(concepts) for concepts in detect.groups(level).values()}


def runs(sizes: list[int]) -> set[frozenset[int]]:
    """The planted blocks (or groups) of `sizes`, as `planted` numbers the concepts."""
    starts = itertools.accumulate([101, *sizes])
    return {frozenset(range(start, start + size)) for start, size in zip(starts, sizes, strict=False)}


def test_planted_communities_are_recovered() -> None:
    concepts, found = planted([[30]] * 8, (0.3, 0.005, 0.005), 1)
    level1, _ = levels(concepts, found, DEMO, NONE, {})
    assert parts(level1) == runs([30] * 8)


@pytest.mark.parametrize("seed", range(2, 12))
def test_level_2_at_the_lower_resolution_merges_the_level_1_communities_into_the_planted_groups(seed: int) -> None:
    """Sixteen blocks in four groups: level 1 parts the groups (at resolution 1 it may join some blocks of one
    group), and level 2 at 0.25 joins its communities into the groups."""
    concepts, found = planted([[12] * 4] * 4, (0.6, 0.04, 0.002), seed)
    level1, level2 = levels(concepts, found, DEMO, NONE, {})
    groups = runs([48] * 4)
    assert all(any(part <= group for group in groups) for part in parts(level1))
    assert len(parts(level1)) > len(groups) and parts(level2) == groups


@pytest.mark.parametrize("seed", range(30))
def test_every_concept_is_in_one_community_of_each_level_and_every_community_is_connected(seed: int) -> None:
    """05 §10 criteria 1 and 2, from no start and from starts whose communities are disconnected and hold concepts
    without an edge."""
    rng = random.Random(seed)
    blocks = [[rng.randint(1, 12) for _ in range(rng.randint(1, 4))] for _ in range(rng.randint(1, 4))]
    concepts, found = planted(blocks, (0.5, 0.08, 0.01), seed)
    concepts |= one([9001, 9002, 9003])  # without an edge
    previous = {concept: 10 + rng.randrange(4) for concept in concepts if rng.random() < 0.8}
    graph = health.graph(concepts, ((lo, hi, weight) for lo, hi, weight, _, _ in found))
    for profile, start in (
        (DEMO, NONE),
        (DEMO, (previous, {c: 20 + k % 2 for c, k in previous.items()})),
        (COLD, NONE),
    ):
        level1, level2 = levels(dict(rng.sample(sorted(concepts.items()), len(concepts))), found, profile, start, {})
        assert level1.keys() == level2.keys() == set(concepts)
        assert all(len({level2[c] for c in part}) == 1 for part in parts(level1))  # each in one level-2 community
        assert all(nx.is_connected(graph.subgraph(part)) for level in (level1, level2) for part in parts(level))


def test_the_steps_give_one_membership_whatever_the_order_of_the_export_s_rows() -> None:
    """05 §10's determinism row: the supergraph and both levels on one export, its rows shuffled, give equal
    membership, here on a graph whose result depends on the order Leiden visits the nodes in."""
    rng = random.Random(5)
    concepts, found = planted([[8] * 6] * 3, (0.3, 0.1, 0.05), 3)
    holdings = [(c, a, rng.randint(1, 3)) for c in concepts for a in rng.sample(range(1, 31), rng.randint(0, 3))]
    export = Export(
        epoch=2,
        growth_run=1,
        concepts=concepts,
        related=[(lo, hi, cosine) for lo, hi, cosine, _, _ in found],
        anchors={anchor: rng.uniform(0.5, 3) for anchor in range(1, 31)},
        holdings=holdings,
        comention=[],
    )
    previous = ({c: 10 + c % 5 for c in list(concepts)[::2]}, {c: 20 + c % 2 for c in list(concepts)[::2]})

    def steps(export: Export) -> tuple[dict[int, int], dict[int, int]]:
        return levels(export.concepts, edges(export, DEMO.lambda_sem, DEMO.lambda_ent), DEMO, previous, {})

    expected = steps(export)
    for seed in range(10):
        rows = random.Random(seed)
        shuffled = {
            "concepts": dict(rows.sample(sorted(export.concepts.items()), len(export.concepts))),
            "related": rows.sample(export.related, len(export.related)),
            "anchors": dict(rows.sample(sorted(export.anchors.items()), len(export.anchors))),
            "holdings": rows.sample(export.holdings, len(export.holdings)),
        }
        assert steps(Export(**(vars(export) | shuffled))) == expected


@pytest.mark.parametrize("seed", range(10))
def test_started_from_its_own_result_on_an_unchanged_graph_it_returns_that_result(seed: int) -> None:
    """05 §10's stability row at both levels, on graphs of weak structure, where Leiden needs several passes."""
    concepts, found = planted([[10] * 5] * 4, (0.25, 0.06, 0.03), seed)
    first = levels(concepts, found, DEMO, NONE, {})
    ids = tuple(
        {concept: 100 * (2 + level) + label for concept, label in found_.items()} for level, found_ in enumerate(first)
    )
    again = levels(concepts, found, DEMO, ids, {})
    assert [parts(level) for level in again] == [parts(level) for level in first]


TIED = (0.6, 0.06, 0.02)  # sixteen blocks in four groups tied closely enough for resolution 0.25 to join them all
HALF = DEMO.model_copy(update={"max_share_l2": 0.5})


@pytest.mark.parametrize("seed", range(2, 12))
def test_a_level_2_community_over_its_share_is_detected_again_until_none_is(seed: int) -> None:
    """`max_share_l2`: level 2 is detected at higher resolutions until no community holds over half the memberships
    (here one a concept); it still joins level-1 communities, and level 1 is as without the share."""
    concepts, found = planted([[12] * 4] * 4, TIED, seed)
    level1, joined = levels(concepts, found, DEMO, NONE, {})
    again, level2 = levels(concepts, found, HALF, NONE, {})
    assert len(parts(joined)) == 1 and again == level1
    assert max(map(len, parts(level2))) <= len(concepts) / 2
    assert 1 < len(parts(level2)) < len(parts(level1))


@pytest.mark.parametrize("seed", range(2, 12))
def test_a_level_2_within_its_share_is_the_detection_at_resolution_l2(seed: int) -> None:
    concepts, found = planted([[12] * 4] * 4, (0.6, 0.04, 0.002), seed)  # four groups, a quarter each
    assert levels(concepts, found, HALF, NONE, {}) == levels(concepts, found, DEMO, NONE, {})


WEAK = {  # graphs of weak structure, and of each the seeds where one search's result, as a start, stops a rung lower
    (TIED, 4, 12): (17, 79, 125),
    ((0.25, 0.06, 0.03), 5, 10): (37, 100, 135, 156, 170),
    ((0.3, 0.1, 0.05), 6, 8): (7, 33, 34, 42, 67, 93),
}


@pytest.mark.parametrize(
    ("p", "blocks", "size", "seed"),
    [(p, blocks, size, seed) for (p, blocks, size), lower in WEAK.items() for seed in (*range(2, 8), *lower)],
)
def test_under_a_share_it_returns_its_own_result_on_an_unchanged_graph(
    p: tuple[float, float, float], blocks: int, size: int, seed: int
) -> None:
    """05 §10's stability row where level 2 was detected again: the search is repeated from its own result until it
    returns it, since from that start a lower resolution can be within the share."""
    concepts, found = planted([[size] * blocks] * (4 if blocks < 6 else 3), p, seed)
    first = levels(concepts, found, HALF, NONE, {})
    again = levels(concepts, found, HALF, first, {})
    assert [parts(level) for level in again] == [parts(level) for level in first]


def test_where_the_repeated_search_goes_round_every_run_keeps_the_same_member_of_the_round(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A library that, from either of two partitions within the share, returns the other: each run stops where a
    result comes again, and keeps the least of the round (by its largest share, then its resolution, then its labels),
    so the next run, which starts at it, keeps it too."""
    a, b = [0, 0, 1, 1], [0, 1, 1, 0]

    def leiden(starts: list[int | None], edges: object, resolution: float, seed: int) -> list[int]:
        if resolution == DEMO.resolution_l1:
            return [0, 1, 2, 3]  # every concept a level-1 community of its own
        if resolution == DEMO.resolution_l2:
            return [0, 0, 0, 0]  # one community: over the share
        return b if starts == a else a

    monkeypatch.setattr(detect, "leiden", leiden)
    concepts, pairs = one([1, 2, 3, 4]), [(1, 2, 1.0, 1.0, 0.0), (3, 4, 1.0, 1.0, 0.0)]
    first = levels(concepts, pairs, HALF, NONE, {})
    assert [parts(level) for level in levels(concepts, pairs, HALF, first, {})] == [parts(level) for level in first]
    assert parts(first[1]) == {frozenset({1, 2}), frozenset({3, 4})}  # a, the least


@pytest.mark.parametrize("seed", (2, 4, 5))
def test_a_share_no_resolution_gives_keeps_the_first_detection_with_the_smallest_largest_community(seed: int) -> None:
    """A block that level 1 keeps whole holds two thirds of the memberships, so no level 2 is within half. Level 2 is
    then the detection at `resolution_l2`, where that block's community is already as small as it can be, and not the
    one at resolution 1, which cuts the rest of the map for nothing."""
    concepts, found = planted([[48], [12] * 4, [12] * 4, [12] * 4], (0.6, 0.04, 0.002), seed)
    heavy = concepts | dict.fromkeys(list(concepts)[:48], 6)
    plain = levels(heavy, found, DEMO, NONE, {})
    assert detect.largest(plain[0], heavy) > 0.5 and len(parts(plain[1])) < len(parts(plain[0]))
    assert levels(heavy, found, HALF, NONE, {}) == plain


def test_the_resolution_level_2_was_detected_at_comes_with_the_levels() -> None:
    concepts, found = planted([[12] * 4] * 4, TIED, 2)
    plain = (levels(concepts, found, DEMO, NONE, {}), (0.25, 1, 1, None))
    assert detect.detected(concepts, found, DEMO, NONE, {}) == plain
    both, grain = detect.detected(concepts, found, HALF, NONE, {})
    assert both == levels(concepts, found, HALF, NONE, {}) and 0.25 < grain.resolution_l2 <= 1


@pytest.mark.parametrize("seed", range(2, 12))
def test_the_share_counts_the_memberships_not_the_concepts(seed: int) -> None:
    """Four groups, a quarter of the concepts each. With one member a concept the level 2 at `resolution_l2` is within
    the share; with four in the first group, it holds 0.57 of the memberships there, and level 2 is detected again
    until it holds at most half."""
    concepts, found = planted([[12] * 4] * 4, (0.6, 0.02, 0.002), seed)
    assert levels(concepts, found, HALF, NONE, {}) == levels(concepts, found, DEMO, NONE, {})
    heavy = concepts | dict.fromkeys(list(concepts)[:48], 4)
    plain, (level1, level2) = levels(heavy, found, DEMO, NONE, {}), levels(heavy, found, HALF, NONE, {})
    assert level1 == plain[0] and detect.largest(level2, heavy) <= 0.5
    assert detect.largest(plain[1], heavy) > 0.5 or level2 == plain[1]  # within the share at 0.25: as detected


def test_the_largest_share_of_the_memberships() -> None:
    assert detect.largest({1: 7, 2: 7, 3: 8}, {1: 1, 2: 2, 3: 9}) == 0.75  # 9 of 12, though one concept of three
    assert detect.largest({1: 7}, {1: 0}) == detect.largest({}, {}) == 0.0


def test_communities_tied_above_chance_stay_one_community_over_its_share() -> None:
    """The resolutions end at 1: level-1 communities with more weight between them than chance gives stay one
    level-2 community, though it holds 12 of the 17 concepts. Here two groups of six tied at 0.8 of their own
    weight, which level 1 at resolution 2 parts, and a group of five on one edge."""
    a, b, c = range(1, 7), range(7, 13), range(13, 18)
    found: list[Edge] = [(x, y, 1.0, 1.0, 0.0) for group in (a, b, c) for x, y in itertools.combinations(group, 2)]
    found += [(x, y, 0.8, 0.8, 0.0) for x in a for y in b] + [(6, 13, 1.0, 1.0, 0.0)]
    level1, level2 = levels(one(range(1, 18)), found, HALF.model_copy(update={"resolution_l1": 2}), NONE, {})
    assert len(parts(level1)) > 2
    assert parts(level2) == {frozenset([*a, *b]), frozenset(c)}


def test_a_share_is_above_0_and_at_most_1() -> None:
    for share in (0, 1.01, -0.5):
        with pytest.raises(ValidationError):
            Profile.model_validate(DEMO.model_dump() | {"max_share_l2": share})
    assert Profile.model_validate(DEMO.model_dump() | {"max_share_l2": 1}).max_share_l2 == 1
    assert DEMO.max_share_l2 is None  # unset: one detection at `resolution_l2`


def test_level_2_scores_the_level_1_communities_as_the_supergraph_does() -> None:
    """The aggregated graph's encoding: a node per level-1 community, the weight inside it on its self-loop, read by
    the library with the same quality as the level-1 partition of the supergraph."""
    concepts, found = planted([[12] * 4] * 4, (0.6, 0.04, 0.002), 2)
    level1, _ = levels(concepts, found, DEMO, NONE, {})
    index = {concept: i for i, concept in enumerate(sorted(concepts))}
    flat = detect.graph(len(concepts), [(index[lo], index[hi], weight) for lo, hi, weight, _, _ in found])
    upper = detect.graph(
        len(set(level1.values())), [(*pair, weight) for pair, weight in aggregate(found, level1).items()]
    )

    def quality(graph: object, membership: list[int]) -> float:
        partition = leidenalg.RBConfigurationVertexPartition(
            graph, membership, weights="weight", resolution_parameter=DEMO.resolution_l2
        )
        return float(partition.quality())

    expected = quality(flat, [level1[concept] for concept in sorted(concepts)])
    assert quality(upper, list(range(upper.vcount()))) == pytest.approx(expected)


def test_the_weights_between_and_inside_communities() -> None:
    found: list[Edge] = [(1, 2, 1.0, 1.0, 0.0), (2, 3, 0.5, 0.0, 0.5), (3, 4, 2.0, 1.5, 0.5), (1, 4, 0.25, 0.25, 0)]
    assert aggregate(found, {1: 0, 2: 0, 3: 1, 4: 1}) == {(0, 0): 1.0, (0, 1): 0.75, (1, 1): 2.0}  # `community_edges`
    assert aggregate(found, {1: 5, 2: 5, 3: 2, 4: 2}) == {(5, 5): 1.0, (2, 5): 0.75, (2, 2): 2.0}  # lo < hi


def test_a_run_without_concepts_or_edges() -> None:
    assert levels({}, [], DEMO, NONE, {}) == ({}, {})


def test_a_concept_without_an_edge_is_alone_whatever_its_start() -> None:
    triangle: list[Edge] = [(1, 2, 1.0, 1.0, 0.0), (1, 3, 1.0, 1.0, 0.0), (2, 3, 1.0, 1.0, 0.0)]
    previous = (dict.fromkeys([1, 2, 3, 4, 5], 10), dict.fromkeys([1, 2, 3, 4, 5], 20))
    level1, level2 = levels(one([1, 2, 3, 4, 5]), triangle, DEMO, previous, {})
    assert parts(level1) == parts(level2) == {frozenset({1, 2, 3}), frozenset({4}), frozenset({5})}


def test_a_community_joined_by_weights_too_small_to_move_a_node_is_cut_into_its_parts() -> None:
    """Two pairs of a weight far below the rest, started in one community: the library moves a node only for a gain
    above its rounding threshold, so the start's connected parts are taken, not the start."""
    block, found = planted([[200]], (0.1, 0.0, 0.0), 1)
    found += [(1001, 1002, 1e-6, 1e-6, 0.0), (1003, 1004, 1e-6, 1e-6, 0.0)]
    previous = dict.fromkeys(block, 10) | dict.fromkeys([1001, 1002, 1003, 1004], 11)
    level1, level2 = levels(block | one([1001, 1002, 1003, 1004]), found, DEMO, (previous, {}), {})
    assert {frozenset({1001, 1002}), frozenset({1003, 1004})} <= parts(level1) & parts(level2)


def test_the_restarts_end_where_exact_ties_let_the_library_move_between_equally_good_partitions() -> None:
    """A complete bipartite graph of equal weights and a start under which the library, started again from its
    result, went round partitions of equal quality; started from what it returns, it returns that again."""
    edges = [(i, 7 + j, 0.1) for i in range(7) for j in range(28)]
    starts: list[int | None] = [1, 0, None, None, 2, 1, 0, 0, None, 0, 1, 0, 0, 0, None, 1, 2, 1]
    starts += [None, 1, None, None, 1, 0, 2, 2, None, 1, 0, 1, 2, 2, 1, 2, 2]
    found = detect.leiden(starts, edges, 1.0, 1)
    assert detect.leiden(list(found), edges, 1.0, 1) == found


def test_a_community_the_library_returns_disconnected_is_cut_into_its_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Criterion 2 by construction, not by the library's numerics: here a library that joins two triangles without
    an edge between them, which at resolution 0.1 scores above the start."""

    def joined(self: object, partition: leidenalg.RBConfigurationVertexPartition, n_iterations: int) -> float:
        partition.set_membership([0] * 6)
        return 0.0

    monkeypatch.setattr(leidenalg.Optimiser, "optimise_partition", joined)
    triangles = [(0, 1, 1.0), (0, 2, 1.0), (1, 2, 1.0), (3, 4, 1.0), (3, 5, 1.0), (4, 5, 1.0)]
    assert detect.leiden([None] * 6, triangles, 0.1, 42) == [0, 0, 0, 1, 1, 1]


def test_the_seed_decides_between_equally_good_partitions() -> None:
    found = [
        parts(levels(one(range(1, 7)), CYCLE, DEMO.model_copy(update={"seed": seed}), NONE, {})[0])
        for seed in range(20)
    ]
    assert len({frozenset(part) for part in found}) > 1
    assert all(
        parts(levels(one(range(1, 7)), CYCLE, DEMO.model_copy(update={"seed": seed}), NONE, {})[0]) == part
        for seed, part in enumerate(found)
    )


def ring(start: int) -> dict[int, int]:
    """Concepts 1 to 6 of a ring in two runs of three from `start`: every rotation scores the same."""
    return {1 + (start + i) % 6: 10 + i // 3 for i in range(6)}


def test_level_1_starts_from_the_previous_run_s_communities() -> None:
    for start in range(6):  # equally good partitions: the start decides
        assert parts(levels(one(range(1, 7)), CYCLE, DEMO, (ring(start), {}), {})[0]) == parts(ring(start))
    cold = {frozenset(parts(levels(one(range(1, 7)), CYCLE, COLD, (ring(start), {}), {})[0])) for start in range(6)}
    assert len(cold) == 1  # without `warm_start`, no start


def test_a_concept_carries_its_community_or_its_predecessors() -> None:
    previous = {1: 10, 2: 11, 3: 11, 4: 12, 5: 13, 6: 13, 7: 14, 10: 15}
    redirects = {2: [1, 9], 3: [1], 4: [8], 5: [8], 6: [8], 7: [70], 70: [71]}  # merges, a split, a chain
    assert carried(previous, resolver(redirects)) == {
        1: 10,  # its own, although two redirected concepts of 11 end at it
        8: 13,  # predecessors in 12, 13 and 13: the most
        9: 11,  # a split concept's successors both
        10: 15,
        71: 14,  # a chain to its end
    }
    assert carried({3: 12, 5: 11}, resolver({3: [8], 5: [8]})) == {8: 11}  # a tie to the lower id


def started(monkeypatch: pytest.MonkeyPatch) -> list[list[int | None]]:
    """The starts `levels` gives the library, level 1 then level 2."""
    calls: list[list[int | None]] = []
    real = detect.leiden

    def leiden(starts: list[int | None], *rest: object) -> list[int]:
        calls.append(starts)
        return real(starts, *rest)  # type: ignore[arg-type]

    monkeypatch.setattr(detect, "leiden", leiden)
    return calls


def test_the_starts_of_both_levels(monkeypatch: pytest.MonkeyPatch) -> None:
    """Level 1 by concept: its own, its predecessor's, alone when new. Level 2 by level-1 community: the previous
    level-2 community that held the most of its concepts, a tie to the lower id, alone when none had one."""
    calls = started(monkeypatch)
    clique = [
        (a, b, 1.0, 1.0, 0.0)
        for group in ([1, 2, 3, 4, 5, 6], [7, 8, 9, 30])
        for a, b in itertools.combinations(group, 2)
    ]
    clique += [(a, b, 1.0, 1.0, 0.0) for a, b in itertools.combinations([40, 41], 2)]
    l1 = {1: 10, 2: 10, 3: 11, 4: 11, 5: 12, 6: 12, 7: 13, 8: 13, 9: 14, 29: 14}
    l2 = {1: 20, 2: 20, 3: 21, 4: 21, 5: 21, 6: 21, 7: 23, 8: 23, 9: 22, 29: 22}
    level1, _ = levels(one([1, 2, 3, 4, 5, 6, 7, 8, 9, 30, 40, 41]), clique, DEMO, (l1, l2), {29: [30]})
    assert calls[0] == [10, 10, 11, 11, 12, 12, 13, 13, 14, 14, None, None]
    assert parts(level1) == {frozenset(range(1, 7)), frozenset({7, 8, 9, 30}), frozenset({40, 41})}
    by_community = {level1[concept]: start for concept, start in zip([1, 7, 40], [21, 22, None], strict=True)}
    assert calls[1] == [by_community[community] for community in range(3)]  # 21 of 2 against 4; 22 and 23 tie


def resolutions(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The resolutions `detected` asks the library for, in turn."""
    calls: list[float] = []
    real = detect.leiden

    def leiden(
        starts: list[int | None], edges: list[tuple[int, int, float]], resolution: float, seed: int
    ) -> list[int]:
        calls.append(resolution)
        return real(starts, edges, resolution, seed)

    monkeypatch.setattr(detect, "leiden", leiden)
    return calls


def test_a_map_s_factor_is_its_width_over_the_reference_never_under_1_and_its_share_narrows_with_level_2_s() -> None:
    """PL-128: both levels at `max(1, K / K0)`, level 2's at most `max_factor_l2`, and the share bound over the root of
    level 2's factor, so the cap stops the bound too; without `reference_concepts`, 1, 1 and the profile's bound."""
    wide = HALF.model_copy(update={"reference_concepts": 20})
    assert detect.scaled(HALF, 400) == (1, 1, 0.5)  # unset: as today, at any width
    assert detect.scaled(wide, 10) == detect.scaled(wide, 20) == (1, 1, 0.5)  # a narrower map is not coarser
    assert detect.scaled(wide, 80) == (4, 4, 0.25)
    assert detect.scaled(wide.model_copy(update={"max_factor_l2": 2}), 80) == (4, 2, 0.3536)
    assert detect.scaled(wide.model_copy(update={"max_share_l2": None}), 80) == (4, 4, None)


@pytest.mark.parametrize("seed", range(2, 6))
def test_both_levels_are_detected_finer_and_level_2_s_search_keeps_its_steps_in_the_profile_s_units(
    monkeypatch: pytest.MonkeyPatch, seed: int
) -> None:
    concepts, found = planted([[12] * 4] * 4, TIED, seed)  # 192 concepts: factor 4, level 2's capped at 2
    calls = resolutions(monkeypatch)
    update = {"warm_start": False, "reference_concepts": 48, "max_factor_l2": 2, "max_share_l2": 0.3}
    (level1, level2), grain = detect.detected(concepts, found, HALF.model_copy(update=update), NONE, {})
    rungs = detect.rungs(DEMO.resolution_l2)
    assert len(calls) > 2 and calls == [DEMO.resolution_l1 * 4, *(rung * 2 for rung in rungs[: len(calls) - 1])]
    assert grain == (rungs[len(calls) - 2], 4, 2, 0.2121) and detect.largest(level2, concepts) <= 0.2121


def test_a_factor_without_a_share_bound_detects_each_level_once(monkeypatch: pytest.MonkeyPatch) -> None:
    concepts, found = planted([[12] * 4] * 4, TIED, 2)
    calls = resolutions(monkeypatch)
    detect.detected(concepts, found, DEMO.model_copy(update={"reference_concepts": 48}), NONE, {})
    assert calls == [DEMO.resolution_l1 * 4, DEMO.resolution_l2 * 4]


@pytest.mark.parametrize("seed", range(2, 6))
def test_a_map_no_wider_than_its_reference_is_detected_as_without_one(seed: int) -> None:
    concepts, found = planted([[12] * 4] * 4, TIED, seed)
    assert levels(concepts, found, HALF.model_copy(update={"reference_concepts": 192}), NONE, {}) == levels(
        concepts, found, HALF, NONE, {}
    )


def test_a_reference_is_a_positive_count_and_level_2_s_cap_at_least_1() -> None:
    for update in ({"reference_concepts": 0}, {"reference_concepts": 2.5}, {"max_factor_l2": 0.5}):
        with pytest.raises(ValidationError):
            Profile.model_validate(DEMO.model_dump() | update)
    assert DEMO.reference_concepts is None and DEMO.max_factor_l2 is None  # unset: as today
