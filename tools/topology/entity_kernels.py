"""The entity term's kernels and frames of the scale rehearsal (`docs/plans/scale-rehearsal-experiments.md`, stage 3):
a pair of concepts' entity weight at weight 1, from a grown graph's member chunks and the mention links of an entity
layer, and the scale that puts the term against the semantic one.

A cell is `<kernel>-<frame>`. With `f(u, a)` the member chunks of concept `u` that hold entity `a`, `M_u` its member
chunks, `d_a` the chunks that hold `a`, `N` the chunks, and `idf(a) = ln(1 + N / d_a)`, the layer's specificity:

- `today`: `Σ_a idf · min(f(u,a), f(v,a)) / sqrt(|A(u)| · |A(v)|)`, the supergraph's own term (`ig_analytics`);
- `relative`: the same sum over `f(u,a) / M_u`;
- `cosine`: the profiles `t(u,a) = f(u,a) / M_u · idf(a)` under a smoothed cosine,
  `<t_u, t_v> / sqrt((|t_u|² + τ²)(|t_v|² + τ²))`, `τ²` the median `|t_u|²` of the concepts the term reaches;
- `lift`: the same, with `t(u,a) = f(u,a) / M_u · max(0, ln(f(u,a) / M_u / (d_a / N)))`.

The frame `dense` keeps every pair of positive weight; `mutual` keeps a pair when each concept is among the other's
`peers` strongest, as the growth engine keeps its related pairs.
"""

from __future__ import annotations

import itertools
import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Any

import numpy as np
from entity_layer import Term, holdings, incident, major, share
from ig_graph.snapshot import GraphSnapshot
from scipy import sparse

TODAY_CAP = 50  # the `absolute` structural profile's `max_degree`
REACH = 0.5  # the share of concepts under which the term's scale fades
Pairs = list[tuple[int, int, float]]


def cap(kernel: str, rows: int) -> int:
    """The status rule's upper bound on an entity's chunks under a kernel: today's 50; ⌊√N⌋ for `relative` and
    `cosine`, never under 50 (04 §3.2's `corpus_relative` rule at β = 0.5); none for `lift`, whose weight leaves a
    general entity by itself."""
    if kernel == "today":
        return TODAY_CAP
    return rows if kernel == "lift" else max(TODAY_CAP, math.isqrt(rows))


def shared(held: Iterable[tuple[int, int, float]], anchors: dict[int, float]) -> Pairs:
    """`Σ_a idf(a) · min(f(u,a), f(v,a)) / sqrt(|A(u)| · |A(v)|)` per pair over the holdings `(u, a, f)`, summed anchor
    by anchor in the order the supergraph sums them, so that integer holdings give its term bit for bit."""
    holders: defaultdict[int, list[tuple[int, float]]] = defaultdict(list)
    count: Counter[int] = Counter()
    for u, a, f in held:
        holders[a].append((u, f))
        count[u] += 1
    found: defaultdict[tuple[int, int], float] = defaultdict(float)
    for a in sorted(holders):
        for (u, f_u), (v, f_v) in itertools.combinations(sorted(holders[a]), 2):
            found[u, v] += anchors[a] * min(f_u, f_v)
    return [(u, v, s / math.sqrt(count[u] * count[v])) for (u, v), s in sorted(found.items())]


def smoothed(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float], rows: int, kernel: str) -> Pairs:
    """The profile kernels (`cosine`, `lift`) under the smoothed cosine, as one sparse product."""
    members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
    degree = Counter(links[:, 1].tolist())
    column = {a: i for i, a in enumerate(sorted(anchors))}
    entries = []
    for u, a, f in holdings(grown, links):
        part = f / members[u]
        value = part * anchors[a] if kernel == "cosine" else part * max(0.0, math.log(part * rows / degree[a]))
        entries.append((u, column[a], value))
    if not entries:
        return []
    concepts, columns, values = (np.array(side) for side in zip(*entries, strict=True))
    t = sparse.csr_matrix((values, (concepts, columns)), shape=(len(members), len(column)))
    norms = np.asarray(t.multiply(t).sum(axis=1)).ravel()
    gram = sparse.triu(t @ t.T, k=1).tocoo()
    held = gram.data > 0  # the pairs the term links, and so the concepts it reaches, on which tau is read
    lo, hi, dot = gram.row[held], gram.col[held], gram.data[held]
    if not held.any():
        return []
    tau2 = float(np.median(norms[np.union1d(lo, hi)]))
    weight = dot / np.sqrt((norms[lo] + tau2) * (norms[hi] + tau2))
    return [(int(u), int(v), w) for u, v, w in sorted(zip(lo.tolist(), hi.tolist(), weight.tolist(), strict=True))]


def mutual(found: Pairs, size: int, peers: int) -> Pairs:
    """The pairs of `found` whose concepts are each among the other's `peers` strongest: the growth engine's rule for
    its related pairs (`calculate_knn_topology`, the last `peers` of a sort), with a stable sort, so that of equal
    weights the higher concept is taken."""
    weight = np.zeros((size, size))
    for u, v, s in found:
        weight[u, v] = weight[v, u] = s
    np.fill_diagonal(weight, -1)
    top = np.argsort(weight, axis=1, kind="stable")[:, -min(peers, size - 1) :]
    chosen = np.zeros((size, size), dtype=bool)
    chosen[np.arange(size)[:, None], top] = True
    keep = chosen & chosen.T
    return [(u, v, s) for u, v, s in found if keep[u, v]]


def term(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float], rows: int, cell: str, peers: int) -> Pairs:
    """A cell's entity term at weight 1, `(lo, hi, weight)` per pair, over the links `(row, entity)` of the layer's
    bridging `anchors` among `rows` chunks."""
    kernel, frame = cell.split("-")
    if kernel == "today":  # the supergraph's sum written out, held to it bit for bit (`scale.controls`, the tests)
        found = shared(holdings(grown, links), anchors)
    elif kernel == "relative":
        members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
        found = shared(((u, a, f / members[u]) for u, a, f in holdings(grown, links)), anchors)
    else:
        found = smoothed(grown, links, anchors, rows, kernel)
    return mutual(found, len(grown.centroids), peers) if frame == "mutual" else found


def edges(cell: str, rows: int, peers: int) -> Term:
    """A cell's term as the supergraph's edges of the entity term alone, for the held-out halves (`held_out`);
    `today-dense` gives `entity_edges` tuple for tuple."""
    return lambda grown, links, anchors: [
        (lo, hi, w, 0.0, w) for lo, hi, w in term(grown, links, anchors, rows, cell, peers)
    ]


def reach(entity: Pairs, size: int) -> float:
    """The share of the `size` concepts the term links, as the analytics service's `entity_reach`."""
    return len({u for lo, hi, _ in entity for u in (lo, hi)}) / size


def rho(semantic: Pairs, entity: Pairs, size: int, lambda_sem: float) -> float:
    """The scale that puts the entity term against the semantic one: the semantic weight a concept, over the entity
    weight a concept the term reaches, faded by the share of concepts it reaches where that is under `REACH`."""
    reached = {u for lo, hi, _ in entity for u in (lo, hi)}
    if not reached:
        return 0.0
    per_semantic = lambda_sem * sum(c for _, _, c in semantic) / size
    per_entity = sum(s for _, _, s in entity) / len(reached)
    return per_semantic / per_entity * min(1.0, len(reached) / size / REACH)


def screened(
    grown: GraphSnapshot, data: dict[str, Any], entity: Pairs, semantic: Pairs, links: np.ndarray
) -> dict[str, Any]:
    """A cell's term on a labelled graph, read without detection: its topic precision, the share of concept pairs of
    one majority topic (chance), the share of concepts it reaches, the share of concepts holding an entity that hold
    one, its pairs a concept, each term's response to concept size, and the ratio of their mean incident weights."""
    size = len(grown.centroids)
    topic = {c: value for c, (value, _) in major(grown, data["topics"]).items()}
    counts = Counter(topic.values())
    pairs = math.comb(len(topic), 2)
    held = Counter(u for u, _, _ in holdings(grown, links))
    members = np.bincount(grown.act_concept, minlength=size)
    found: dict[str, Any] = {
        "precision": share(entity, lambda lo, hi: lo in topic and topic[lo] == topic.get(hi)),
        "chance": round(sum(math.comb(n, 2) for n in counts.values()) / pairs, 4) if pairs else None,
        "reach": round(len({u for lo, hi, _ in entity for u in (lo, hi)}) / size, 4),
        "single": round(sum(n == 1 for n in held.values()) / len(held), 4) if held else None,
        "edges_per_concept": round(len(entity) / size, 4),
    }
    found |= incident(entity, members, "entity") | incident(semantic, members, "semantic")
    mean = found.pop("incident_mean_entity")
    found["ratio"] = round(found.pop("incident_mean_semantic") / mean, 4) if mean else None
    return found


def medians(panels: list[dict[str, Any]]) -> dict[str, Any]:
    """Panels of one map detected at several seeds as one: each number the median of its values, anything else the
    first panel's."""

    def number(value: Any) -> bool:
        return isinstance(value, int | float) and not isinstance(value, bool)

    return {
        key: statistics.median(p[key] for p in panels) if all(number(p.get(key)) for p in panels) else value
        for key, value in panels[0].items()
    }
