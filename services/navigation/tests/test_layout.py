"""The packing of `navigation.build_layout` (07 §5; PL-60): siblings tight and apart, every circle inside its parent's,
areas in proportion, and the same rows from the same nodes in any order, on every platform."""

import hashlib
import itertools
import math
import random
import time

from ig_navigation.layout import Node, laid, pack

EPS = 1e-9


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
    circle = {row[0]: row[3:] for row in rows} | {None: (0.0, 0.0, 1.0)}
    for parent, children in nodes.items():
        px, py, pr = circle[parent]
        ratios = []
        for node in children:
            x, y, r = circle[node.ref]
            assert math.dist((x, y), (px, py)) + r <= pr * (1 + EPS), node
            ratios.append(r * r / node.area)
        assert max(ratios) <= min(ratios) * (1 + EPS), parent  # area follows `memberships`
        for a, b in itertools.combinations(children, 2):
            gap = math.dist(circle[a.ref][:2], circle[b.ref][:2]) - circle[a.ref][2] - circle[b.ref][2]
            assert gap > -pr * 1e-6, (a, b)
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
