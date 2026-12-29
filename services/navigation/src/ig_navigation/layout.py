"""`navigation.build_layout` (07 §5, §7.2; PL-60, PL-79): a run's map as nested circles in the unit circle.

The packing. A node's circle has an area in proportion to its `memberships` (a concept's: its member count), at least
1. Siblings are placed by area descending, then by id, with the front-chain method of Wang et al. (2006) as
d3-hierarchy's `packSiblings` implements it (`src/pack/siblings.js`, unchanged since its release 3.1.2; the notice of
its repository's licence is below), and scaled so that the circle enclosing them is their parent's: level-2
communities in the unit circle, level-1 communities in theirs, concepts in theirs. It takes square roots and the four
operations only, which IEEE arithmetic rounds the same everywhere, and nothing random. ponytail: the enclosing circle
is centred on the siblings' bounding box rather than the smallest one (Welzl's), which leaves a little slack in a
parent.

The places kept (PL-194). A node that the served layout holds keeps its place there, as a share of its parent's circle,
at every level; siblings are then moved apart by as little as it takes (`settle`) in the circle that their packing
takes, so that circles stay about as large as packed ones. The arithmetic is the same: a run, a profile and the served
layout give the same rows on every platform. Siblings of which the served layout holds none are packed: a corpus's
first run, and one after a regrow, whose concepts and communities are all new.

The handler reads the run's communities and members, the served layout and the corpus's newest epoch in one `REPEATABLE
READ` transaction (10 §8 rule 3), packs outside any transaction and writes in one: the circles, the layout `ready` with
its build time, `served` switched unless a run of a newer epoch is already served, the layouts of runs that analytics
has pruned deleted but the served one and this build's own, and `navigation.layout.built.v1`. A layout already `ready`,
or a run without communities (pruned), completes the job without work. A failure, a lost lease included, marks the
layout `failed` and leaves `served` as it was. A concept's member count is the one the build reads, at or beyond the
epoch it records, so two builds of a run are equal on one graph state (PL-79) and one served layout.

d3-hierarchy: Copyright 2010-2026 Mike Bostock. Permission to use, copy, modify, and/or distribute this software for
any purpose with or without fee is hereby granted, provided that the above copyright notice and this permission notice
appear in all copies. THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS
SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR
PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH
THE USE OR PERFORMANCE OF THIS SOFTWARE.
"""

import math
import time
from collections.abc import Iterator, Mapping, Sequence
from typing import NamedTuple

from ig_common.worker import Task
from psycopg.types.json import Jsonb

JOB, BUILT = "navigation.build_layout", "navigation.layout.built.v1"
ROUNDS, TIGHT = 300, 100  # of `settle`: all, and those before its circle widens
Circle = tuple[float, float, float]  # x, y, r
Row = tuple[str, int, str | None, float, float, float]  # node_ref, level, parent_ref, x, y, r


class Node(NamedTuple):
    ref: str  # `community:<id>` or `concept:<id>`
    id: int
    level: int
    area: int  # `memberships`, at least 1


def _place(b: Circle, a: Circle, r: float) -> tuple[float, float]:
    """The centre of a circle of radius `r` that touches `a` and `b`, on the side the front chain grows to."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d2 = dx * dx + dy * dy
    a2, b2 = (a[2] + r) * (a[2] + r), (b[2] + r) * (b[2] + r)
    if a2 > b2:
        x = (d2 + b2 - a2) / (2 * d2)
        y = math.sqrt(max(0.0, b2 / d2 - x * x))
        return b[0] - x * dx - y * dy, b[1] - x * dy + y * dx
    x = (d2 + a2 - b2) / (2 * d2)
    y = math.sqrt(max(0.0, a2 / d2 - x * x))
    return a[0] + x * dx - y * dy, a[1] + x * dy + y * dx


def _overlap(a: Circle, b: Circle) -> bool:
    dr, dx, dy = a[2] + b[2] - 1e-6, b[0] - a[0], b[1] - a[1]
    return dr > 0 and dr * dr > dx * dx + dy * dy


def pack(radii: Sequence[float]) -> list[tuple[float, float]]:
    """The centres of circles of `radii`, in that order, packed apart around the origin by the front chain."""
    n = len(radii)
    xy = [(0.0, 0.0)] * n
    if n < 2:
        return xy
    xy[0], xy[1] = (-radii[1], 0.0), (radii[0], 0.0)

    def c(i: int) -> Circle:
        return (*xy[i], radii[i])

    if n == 2:
        return xy
    xy[2] = _place(c(1), c(0), radii[2])
    after, before = [1, 2, 0] + [0] * (n - 3), [2, 0, 1] + [0] * (n - 3)  # the front chain as a ring
    a, b, i = 0, 1, 3

    def score(k: int) -> float:  # how near the origin the pair of `k` and the circle after it lies
        p, q = c(k), c(after[k])
        pq = p[2] + q[2]
        dx, dy = (p[0] * q[2] + q[0] * p[2]) / pq, (p[1] * q[2] + q[1] * p[2]) / pq
        return dx * dx + dy * dy

    while i < n:
        xy[i] = _place(c(a), c(b), radii[i])
        j, k, sj, sk = after[b], before[a], radii[b], radii[a]
        moved = False
        while True:  # the nearest circle on the chain that the new one overlaps, if any, either way along it
            if sj <= sk:
                if _overlap(c(j), c(i)):
                    b, moved = j, True
                    break
                sj, j = sj + radii[j], after[j]
            else:
                if _overlap(c(k), c(i)):
                    a, moved = k, True
                    break
                sk, k = sk + radii[k], before[k]
            if j == after[k]:
                break
        if moved:  # cut the chain between `a` and `b`, and place the circle again
            after[a], before[b] = b, a
            continue
        before[i], after[i] = a, b
        after[a] = before[b] = b = i
        best, k = a, after[i]
        while k != i:
            if score(k) < score(best):
                best = k
            k = after[k]
        a, b, i = best, after[best], i + 1
    return xy


def _enclosing(circles: Sequence[Circle]) -> Circle:
    x0, x1 = min(x - r for x, _, r in circles), max(x + r for x, _, r in circles)
    y0, y1 = min(y - r for _, y, r in circles), max(y + r for _, y, r in circles)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return cx, cy, max(math.sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy)) + r for x, y, r in circles)


def _direction(turns: int) -> tuple[float, float]:
    """A unit vector turned `turns` times by the angle of the 3-4-5 triangle, whose multiples never coincide."""
    x, y = 1.0, 0.0
    for _ in range(turns):
        x, y = 0.6 * x - 0.8 * y, 0.8 * x + 0.6 * y
    return x, y


def settle(radii: Sequence[float], places: Sequence[tuple[float, float]], size: float) -> list[tuple[float, float]]:
    """The centres of circles of `radii` set at `places`, moved apart inside a circle of radius `size` around the
    origin: each round brings back what lies outside and parts each overlapping pair, the smaller circle moving more.
    After `TIGHT` rounds the circle around them widens by a thousandth a round, which frees a wedged pair; what still
    overlaps after `ROUNDS` is parted by spreading all the centres."""
    xs, ys = [x for x, _ in places], [y for _, y in places]
    n, widest = len(radii), max(radii)
    for turn in range(ROUNDS):
        if turn >= TIGHT:
            size *= 1.001
        for i, r in enumerate(radii):
            away = math.sqrt(xs[i] * xs[i] + ys[i] * ys[i])
            if away > size - r:
                xs[i], ys[i] = xs[i] * ((size - r) / away), ys[i] * ((size - r) / away)
        apart, order = True, sorted(range(n), key=lambda i: (xs[i], i))
        for at, i in enumerate(order):
            for j in order[at + 1 :]:
                if xs[j] - xs[i] >= radii[i] + widest:  # nor does any circle after it reach this one
                    break
                dx, dy, touch = xs[j] - xs[i], ys[j] - ys[i], radii[i] + radii[j]
                d = math.sqrt(dx * dx + dy * dy)
                if d >= touch * (1 - 1e-9):
                    continue
                apart = False
                ux, uy = (dx / d, dy / d) if d > touch * 1e-9 else _direction(i + j)
                a, b = radii[i] * radii[i], radii[j] * radii[j]
                back, on = (touch - d) * (b / (a + b)), (touch - d) * (a / (a + b))
                xs[i], ys[i] = xs[i] - ux * back, ys[i] - uy * back
                xs[j], ys[j] = xs[j] + ux * on, ys[j] + uy * on
        if apart:
            break
    spread = 1.0
    for i in range(n):
        for j in range(i):
            dx, dy = xs[i] - xs[j], ys[i] - ys[j]
            spread = max(spread, (radii[i] + radii[j]) / math.sqrt(dx * dx + dy * dy))
    return [(x * spread, y * spread) for x, y in zip(xs, ys, strict=True)]


def laid(
    nodes: Mapping[str | None, Sequence[Node]],
    before: Mapping[str, Circle] | None = None,
    parent: str | None = None,
    frame: Circle = (0.0, 0.0, 1.0),
) -> Iterator[Row]:
    """The rows of the children of `parent` in `frame`, each followed by its own children's, and so on. Where `before`,
    the circles of the layout shown until now, holds `parent` and some of its children, those keep their places in it
    (one from another parent comes in at the side it was on) and the new ones start at the rim; else all are packed."""
    children = sorted(nodes.get(parent, ()), key=lambda node: (-node.area, node.id))
    if not children:
        return
    before = before or {}
    radii = [math.sqrt(node.area) for node in children]
    centres = pack(radii)
    cx, cy, scale = _enclosing([(x, y, r) for (x, y), r in zip(centres, radii, strict=True)])
    held = (0.0, 0.0, 1.0) if parent is None else before.get(parent)
    if held and len(children) > 1 and any(node.ref in before for node in children):
        places, new = [], 0
        for node, r in zip(children, radii, strict=True):
            if was := before.get(node.ref):
                x, y = (was[0] - held[0]) / held[2], (was[1] - held[1]) / held[2]
                places.append((x * scale, y * scale))
            else:
                x, y = _direction(new)
                places.append((x * (scale - r), y * (scale - r)))
                new += 1
        centres = settle(radii, places, scale)
        cx, cy = 0.0, 0.0
        scale = max(math.sqrt(x * x + y * y) + r for (x, y), r in zip(centres, radii, strict=True))
    fx, fy, fr = frame
    for node, (x, y), r in zip(children, centres, radii, strict=True):
        circle = fx + fr * ((x - cx) / scale), fy + fr * ((y - cy) / scale), fr * (r / scale)
        yield node.ref, node.level, parent, *circle
        yield from laid(nodes, before, node.ref, circle)


NODES = """
SELECT 'community:' || community_id, community_id, level, 'community:' || parent_id, greatest(memberships, 1)
FROM analytics_api.communities_v1 WHERE run_id = %(run)s AND corpus_id = %(corpus)s
UNION ALL
SELECT 'concept:' || m.concept_id, m.concept_id, 0, 'community:' || m.community_id, greatest(c.member_count, 1)
FROM analytics_api.community_members_v1 m LEFT JOIN graph_api.concepts_v1 c ON c.concept_id = m.concept_id
WHERE m.run_id = %(run)s AND m.corpus_id = %(corpus)s
"""  # a concept the active growth run no longer holds counts 1
SHOWN = """
SELECT n.node_ref, n.x, n.y, n.r FROM navigation.served s
JOIN navigation.layout_nodes n USING (corpus_id, run_id, layout_profile) WHERE s.corpus_id = %s
"""
SEEN = "SELECT max(epoch) FROM graph_api.epochs_v1 WHERE corpus_id = %s"
STATUS = """
INSERT INTO navigation.layouts AS l (corpus_id, run_id, layout_profile, status) VALUES (%s, %s, %s, %s)
ON CONFLICT (corpus_id, run_id, layout_profile) DO UPDATE SET status = excluded.status WHERE l.status <> 'ready'
RETURNING status
"""
READY = """
INSERT INTO navigation.layouts AS l (corpus_id, run_id, layout_profile, status, built_at, metrics)
VALUES (%s, %s, %s, 'ready', now(), %s)
ON CONFLICT (corpus_id, run_id, layout_profile)
DO UPDATE SET status = 'ready', built_at = excluded.built_at, metrics = excluded.metrics
"""
CIRCLES = """
INSERT INTO navigation.layout_nodes (corpus_id, run_id, layout_profile, node_ref, level, parent_ref, x, y, r)
SELECT %s, %s, %s, * FROM unnest(%s::text[], %s::smallint[], %s::text[], %s::float8[], %s::float8[], %s::float8[])
"""
SWITCH = """
INSERT INTO navigation.served AS s (corpus_id, run_id, layout_profile) VALUES (%(corpus)s, %(run)s, %(profile)s)
ON CONFLICT (corpus_id) DO UPDATE SET run_id = excluded.run_id, layout_profile = excluded.layout_profile
WHERE coalesce((SELECT based_on_epoch FROM analytics_api.runs_v1 r WHERE r.run_id = s.run_id), -1) <= %(epoch)s
"""  # layout jobs are unordered: an older run's layout never takes the map back (07 §7.2)
PRUNED = """
DELETE FROM navigation.layouts l
WHERE l.corpus_id = %(corpus)s AND l.run_id <> %(run)s
  AND NOT EXISTS (SELECT FROM analytics_api.communities_v1 c WHERE c.run_id = l.run_id)
  AND NOT EXISTS (SELECT FROM navigation.served s WHERE (s.run_id, s.layout_profile) = (l.run_id, l.layout_profile))
"""  # a pruned run keeps no per-run community row (05 §7.2); its circles go with it. This build's own, if analytics
# pruned its run meanwhile, is the next build's to delete


def build_layout(task: Task) -> None:
    job, conn = task.job, task.conn
    corpus, profile, run_id, epoch = (
        job["corpus_id"],
        job["profile_id"],
        job["input"]["run_id"],
        job["input"]["based_on_epoch"],
    )
    key, started = (corpus, run_id, profile), time.perf_counter()
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        nodes: dict[str | None, list[Node]] = {}
        for ref, node_id, level, parent, area in conn.execute(NODES, {"run": run_id, "corpus": corpus}):
            nodes.setdefault(parent, []).append(Node(ref, node_id, level, area))
        before = {ref: (x, y, r) for ref, x, y, r in conn.execute(SHOWN, (corpus,))}
        [(seen,)] = conn.execute(SEEN, (corpus,)).fetchall()
    if not nodes or conn.execute(STATUS, (*key, "building")).fetchone() is None:  # pruned, or `ready` already
        with task.finish([]):
            return
    try:
        rows = list(laid(nodes, before))
        seconds = round(time.perf_counter() - started, 6)
        result = {
            "run_id": run_id,
            "levels": len({row[1] for row in rows}),
            "nodes": len(rows),
            "layout_profile": profile,
        }
        with task.finish([(BUILT, f"run:{run_id}", result)]) as tx:
            tx.execute(READY, (*key, Jsonb({"seconds": seconds, "nodes": len(rows), "epoch": seen})))
            tx.execute(CIRCLES, (*key, *(list(column) for column in zip(*rows, strict=True))))
            tx.execute(SWITCH, {"corpus": corpus, "run": run_id, "profile": profile, "epoch": epoch})
            tx.execute(PRUNED, {"corpus": corpus, "run": run_id})
    except Exception:
        conn.execute(STATUS, (*key, "failed"))  # the map keeps what it served
        raise
