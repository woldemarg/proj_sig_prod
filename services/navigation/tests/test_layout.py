"""The packing of `navigation.build_layout` (07 §5; PL-60): siblings tight and apart, every circle inside its parent's,
areas in proportion, and the same rows from the same nodes in any order, on every platform; and the places that a layout
keeps of the one shown before it (PL-194)."""

import hashlib
import itertools
import math
import random
import statistics
import time

from ig_navigation.layout import Circle, Node, laid, pack

EPS = 1e-9


def circles(nodes: dict[str | None, list[Node]], before: dict[str, Circle] | None = None) -> dict[str, Circle]:
    """Each node's circle, checked: inside its parent's, apart from its siblings', areas in proportion."""
    circle: dict[str | None, Circle] = {None: (0.0, 0.0, 1.0)}
    circle |= {ref: (x, y, r) for ref, _, _, x, y, r in laid(nodes, before)}
    for parent, children in nodes.items():
        px, py, pr = circle[parent]
        ratios = [circle[node.ref][2] ** 2 / node.area for node in children]
        assert max(ratios) <= min(ratios) * (1 + EPS), parent  # area follows `memberships`
        for node in children:
            x, y, r = circle[node.ref]
            assert math.dist((x, y), (px, py)) + r <= pr * (1 + EPS), node
        for a, b in itertools.combinations(children, 2):
            gap = math.dist(circle[a.ref][:2], circle[b.ref][:2]) - circle[a.ref][2] - circle[b.ref][2]
            assert gap > -pr * 1e-6, (a, b)
    return {ref: c for ref, c in circle.items() if ref is not None}


def tree(seed: int, tops: int, middles: int, concepts: int) -> dict[str | None, list[Node]]:
    """A run's nodes by parent: `tops` level-2 communities, `middles` level-1 ones under them and `concepts`, each with
    a random number of memberships; some areas tie."""
    rng = random.Random(seed)
    nodes: dict[str | None, list[Node]] = {None: [Node(f"community:{i}", i, 2, 0) for i in range(1, tops + 1)]}
    middle = [Node(f"community:{i}", i, 1, 0) for i in range(tops + 1, tops + middles + 1)]
    for i, node in enumerate(middle):
        nodes.setdefault(f"community:{1 + i % tops}", []).append(node)
    for i in range(1, concepts + 1):
        parent = middle[rng.randrange(middles)].ref if i > middles else middle[i - 1].ref  # none left empty
        nodes.setdefault(parent, []).append(Node(f"concept:{i}", i, 0, rng.choice([1, 1, 2, 3, 5, 8, 13])))
    for parent in reversed(list(nodes)):  # a community's area is its concepts', as `memberships` sums them
        for k, node in enumerate(nodes[parent]):
            if node.level:
                nodes[parent][k] = node._replace(area=sum(child.area for child in nodes[node.ref]))
    return nodes


def test_siblings_are_packed_apart_and_each_touches_another() -> None:
    rng = random.Random(3)
    for n in (2, 3, 4, 10, 200):
        radii = sorted((rng.uniform(0.5, 6) for _ in range(n)), reverse=True)
        centres = pack(radii)
        gaps = {i: math.inf for i in range(n)}
        for i, j in itertools.combinations(range(n), 2):
            gap = math.dist(centres[i], centres[j]) - radii[i] - radii[j]
            assert gap > -1e-6, (n, i, j)  # the method's own tolerance
            gaps[i], gaps[j] = min(gaps[i], gap), min(gaps[j], gap)
        assert max(gaps.values()) < 1e-6, n  # tight: no circle stands alone


def test_every_circle_lies_in_its_parent_with_its_siblings_apart_and_areas_in_proportion() -> None:
    nodes = tree(7, 3, 9, 120)
    rows = list(laid(nodes))
    assert sorted(row[0] for row in rows) == sorted(node.ref for children in nodes.values() for node in children)
    circles(nodes)
    assert {(row[0].split(":")[0], row[1], row[2] is None) for row in rows} == {
        ("community", 2, True),
        ("community", 1, False),
        ("concept", 0, False),
    }


def test_a_single_child_fills_its_parent_and_the_order_of_the_input_changes_nothing() -> None:
    [(ref, level, parent, x, y, r)] = laid({None: [Node("community:4", 4, 2, 7)]})
    assert (ref, level, parent, x, y, r) == ("community:4", 2, None, 0.0, 0.0, 1.0)
    nodes = tree(11, 2, 5, 40)
    shuffled = {parent: random.Random(5).sample(children, len(children)) for parent, children in nodes.items()}
    assert list(laid(shuffled)) == list(laid(nodes)) == list(laid(nodes))  # by area descending, then by id


def test_the_rows_are_the_same_on_every_platform() -> None:
    """Square roots and the four operations round the same under IEEE arithmetic everywhere: CI checks this digest
    of the rows on another operating system than the one that wrote it."""
    rows = [
        (ref, level, parent, x.hex(), y.hex(), r.hex()) for ref, level, parent, x, y, r in laid(tree(1, 4, 12, 300))
    ]
    assert hashlib.sha256(repr(rows).encode()).hexdigest()[:16] == "4b08c40edebf4afc"


def test_a_thousand_siblings_pack_in_well_under_a_second() -> None:
    rng = random.Random(2)
    radii = sorted((math.sqrt(rng.randint(1, 50)) for _ in range(1000)), reverse=True)
    started = time.perf_counter()
    pack(radii)
    assert time.perf_counter() - started < 1.0  # the front chain, not a search over every pair (07 §5)


def tops(*areas: int) -> dict[str | None, list[Node]]:
    return {None: [Node(f"community:{i}", i, 2, area) for i, area in enumerate(areas, 1)]}


def moved(now: dict[str, Circle], before: dict[str, Circle]) -> list[float]:
    """How far each circle on both maps travelled, as a share of the map's diameter."""
    return [math.dist(now[ref][:2], before[ref][:2]) / 2 for ref in sorted(now.keys() & before.keys())]


def test_a_community_keeps_its_place_when_the_order_of_sizes_changes_and_a_new_one_comes_beside() -> None:
    areas = [90, 80, 70, 60, 50, 40, 30, 20]
    first, turned = circles(tops(*areas)), tops(78, 84, 66, 64, 45, 47, 28, 24, 25)  # three pairs swap, one is new
    assert max(moved(circles(turned), first)) > 0.2, "premise: packed again, an island jumps"
    kept = circles(turned, first)
    assert max(moved(kept, first)) < 0.05
    assert kept["community:9"][2] > 0


def test_places_hold_at_every_level_over_many_runs_and_circles_stay_as_large_as_packed_ones() -> None:
    rng, nodes = random.Random(4), tree(9, 6, 24, 400)
    before = circles(nodes)
    for _ in range(12):  # each run some concepts grow, and the communities with them
        for parent, children in nodes.items():
            if parent and children[0].level == 0:
                nodes[parent] = [node._replace(area=node.area + rng.choice([0, 0, 0, 1, 4])) for node in children]
        for parent in reversed(list(nodes)):
            nodes[parent] = [
                node._replace(area=sum(child.area for child in nodes[node.ref])) if node.level else node
                for node in nodes[parent]
            ]
        now, packed = circles(nodes, before), circles(nodes)
        assert statistics.median(moved(now, before)) < 0.02
        assert all(now[node.ref][2] > 0.95 * packed[node.ref][2] for node in nodes[None])
        before = now


def test_a_run_that_shares_no_node_with_the_map_before_it_is_packed_as_a_first_one() -> None:
    nodes = tree(1, 4, 12, 300)
    other = {f"{ref}0000": circle for ref, circle in circles(nodes).items()}  # after a regrow every id is new
    assert list(laid(nodes, other)) == list(laid(nodes, {})) == list(laid(nodes))


def test_the_rows_that_keep_places_are_the_same_on_every_platform_and_in_any_order() -> None:
    nodes, later = tree(1, 4, 12, 300), tree(2, 5, 14, 320)  # the same ids under other parents, some of them new
    before = circles(nodes)
    circles(later, before)
    shuffled = {parent: random.Random(5).sample(children, len(children)) for parent, children in later.items()}
    assert list(laid(later, before)) == list(laid(shuffled, before))
    rows = [(ref, level, parent, x.hex(), y.hex(), r.hex()) for ref, level, parent, x, y, r in laid(later, before)]
    assert hashlib.sha256(repr(rows).encode()).hexdigest()[:16] == "55b6fe7abf815d0c"


def test_a_wedged_pair_does_not_shrink_its_level() -> None:
    areas = {1: 487, 5: 350, 8: 115, 9: 63, 10: 57, 11: 59, 12: 23, 14: 10, 15: 10, 16: 43, 17: 77}
    nodes: dict[str | None, list[Node]] = {None: [Node(f"community:{i}", i, 2, area) for i, area in areas.items()]}
    before = {  # 11 and 16 stay wedged between the others in a circle as tight as the packing's
        "community:1": (-0.445, -0.151, 0.436),
        "community:5": (0.276, 0.478, 0.375),
        "community:8": (0.059, -0.738, 0.22),
        "community:9": (0.79, 0.147, 0.157),
        "community:10": (0.475, -0.649, 0.153),
        "community:11": (0.354, -0.134, 0.152),
        "community:12": (0.714, -0.548, 0.1),
        "community:14": (0.029, -0.382, 0.065),
        "community:15": (0.927, -0.075, 0.065),
        "community:16": (0.247, -0.402, 0.136),
        "community:17": (0.714, -0.247, 0.175),
    }
    kept = circles(nodes, before)
    assert kept["community:1"][2] > 0.9 * circles(nodes)["community:1"][2]
    assert max(moved(kept, before)) < 0.1


def test_circles_set_on_one_spot_are_parted() -> None:
    before = {f"community:{i}": (0.0, 0.0, 0.1) for i in range(1, 7)}
    circles(tops(9, 8, 7, 6, 5, 4), before)


def test_a_thousand_siblings_keep_their_places_in_seconds() -> None:
    rng = random.Random(2)
    areas = [rng.randint(1, 50) for _ in range(1000)]
    before = {ref: (x, y, r) for ref, _, _, x, y, r in laid(tops(*areas))}
    started = time.perf_counter()
    list(laid(tops(*(area + rng.randint(0, 5) for area in areas)), before))
    assert time.perf_counter() - started < 10.0  # a sweep along one axis, not every pair each round
