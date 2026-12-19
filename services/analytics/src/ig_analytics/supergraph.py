"""The supergraph's weights (05 §3, AN-2; PL-54, PL-129): for a pair of concepts, `w = λ_sem · m · cos + λ_ent · e`,
the two terms kept apart. A pair of positive combined weight is an edge; nothing is sparsified.

Without the profile's entity term, `e = Σ_a idf(a) · min(f_u,a, f_v,a) / sqrt(|A(u)| · |A(v)|)` over the bridging
anchors, summed anchor by anchor, in anchor order. With it, `e = rho · s`: `s` the smoothed cosine of the concepts'
`lift` profiles over every anchor of two chunks or more, kept where each concept is among the other's `peers`
strongest, and `rho` the scale that puts the term against the semantic one. Either way the result does not depend on
the order of the export's rows (AN-11)."""

import array
import itertools
import math
from collections import Counter, defaultdict
from typing import NamedTuple

import numpy as np
from scipy import sparse

from ig_analytics.export import Export

Edge = tuple[int, int, float, float, float]  # concept_lo, concept_hi, weight, w_semantic, w_entity
Pair = tuple[int, int, float]
REACH = 0.5  # the share of the concepts under which the term's scale fades
CELLS = 1 << 22  # the most pairs of concepts one block of the term's product holds


class Term(NamedTuple):
    """The entity term at weight 1: its pairs, `rho` and its reach, the share of the concepts its pairs link."""

    pairs: list[Pair]
    rho: float
    reach: float


def entity_term(export: Export, lambda_sem: float, peers: int, cells: int = CELLS) -> Term:
    """The term on an export that holds its inputs (`export.read` with `term`). A concept's profile is `t(u, a) = f~ ·
    max(0, ln(f~ · N / d_a))`, `f~ = f(u, a) / M_u`; a pair's weight `<t_u, t_v> / sqrt((|t_u|² + τ²)(|t_v|² + τ²))`,
    `τ²` the median `|t_u|²` of the concepts that share an anchor of positive weight with another. The product is
    taken `cells // K` concepts at a time, each block keeping its concepts' `peers` strongest others, of equal weights
    the higher concept, as the growth engine keeps its related pairs; a pair is kept when each is among the other's.
    `rho` is the semantic weight a concept over the term's weight a concept it reaches, times the share of the
    concepts it reaches over `REACH`, at most 1; a term that reaches no concept is 0."""
    concepts = sorted(export.concepts)
    index = {u: i for i, u in enumerate(concepts)}
    column = {a: j for j, a in enumerate(sorted(export.degrees))}
    at_row, at_column, at_value = array.array("q"), array.array("q"), array.array("d")  # 24 bytes a holding
    for concept, anchor, f in export.holdings:  # in any order: the matrix sorts its entries
        part = f / export.members[concept]
        value = part * math.log(part * export.chunks / export.degrees[anchor])
        if value > 0:  # `max(0, ·)`: a profile stores its positive values only
            at_row.append(index[concept])
            at_column.append(column[anchor])
            at_value.append(value)
    rows, columns = np.frombuffer(at_row, dtype=np.int64), np.frombuffer(at_column, dtype=np.int64)
    holders = np.bincount(columns, minlength=len(column))  # the concepts that hold an anchor at positive weight
    linked = np.unique(rows[holders[columns] > 1])
    if not linked.size:
        return Term([], 0.0, 0.0)
    size = len(concepts)
    t = sparse.csr_matrix((np.frombuffer(at_value), (rows, columns)), shape=(size, len(column)))
    norms = np.asarray(t.multiply(t).sum(axis=1)).ravel()
    tau2 = float(np.median(norms[linked]))
    kept = []
    # ponytail: memory is one block plus the holdings, but time follows the pairs that share an anchor, near K² where
    # hubs reach most concepts (minutes for 20,000 such concepts on one core); prune a hub's holders first if needed
    step, transposed = max(1, cells // size), t.T.tocsr()
    for start in range(0, size, step):
        block = (t[start : start + step] @ transposed).tocoo()
        u, v = block.row.astype(np.int64) + start, block.col.astype(np.int64)
        other = u != v
        u, v, dot = u[other], v[other], block.data[other]
        weight = dot / np.sqrt((norms[u] + tau2) * (norms[v] + tau2))
        order = np.lexsort((v, weight, u))  # by concept, then weight, then the other concept
        u, v, weight = u[order], v[order], weight[order]
        left = np.searchsorted(u, u, side="right") - np.arange(len(u))  # of its concept's, this one and those after
        kept.append((u[left <= peers], v[left <= peers], weight[left <= peers]))
    u, v, weight = (np.concatenate(side) for side in zip(*kept, strict=True))
    mutual = (u < v) & np.isin(v * size + u, u * size + v)
    order = np.argsort(u[mutual] * size + v[mutual])
    lo, hi, s = (side[mutual][order].tolist() for side in (u, v, weight))
    reached = len(set(lo) | set(hi))  # 2 or more: the strongest pair is mutual, its weight the same both ways
    pairs = [(concepts[a], concepts[b], w) for a, b, w in zip(lo, hi, s, strict=True)]
    per_semantic = lambda_sem * math.fsum(cosine for _, _, cosine in export.related) / size  # in any order
    per_entity = math.fsum(s) / reached
    reach = reached / size
    return Term(pairs, per_semantic / per_entity * min(1.0, reach / REACH), reach)


def edges(export: Export, lambda_sem: float, lambda_ent: float, term: Term | None = None) -> list[Edge]:
    """The supergraph's edges, by pair; with the profile's entity `term` (`entity_term`), its pairs at
    `lambda_ent · rho` take the place of AN-2's sum."""
    semantic = {(lo, hi): lambda_sem * cosine for lo, hi, cosine in export.related}
    if term is None:
        entity = summed(export, lambda_ent)
    else:
        weight = lambda_ent * term.rho
        entity = {(lo, hi): weight * s for lo, hi, s in term.pairs}
    terms = [(pair, semantic.get(pair, 0.0), entity.get(pair, 0.0)) for pair in sorted(semantic.keys() | entity.keys())]
    return [(*pair, w_sem + w_ent, w_sem, w_ent) for pair, w_sem, w_ent in terms if w_sem + w_ent > 0]


def summed(export: Export, lambda_ent: float) -> dict[tuple[int, int], float]:
    """AN-2's sum over the bridging anchors, at `lambda_ent`."""
    holders: defaultdict[int, list[tuple[int, int]]] = defaultdict(list)
    for concept, anchor, f in export.holdings:
        holders[anchor].append((concept, f))
    shared: defaultdict[tuple[int, int], float] = defaultdict(float)
    for anchor in sorted(holders):
        for (u, f_u), (v, f_v) in itertools.combinations(sorted(holders[anchor]), 2):
            shared[u, v] += export.anchors[anchor] * min(f_u, f_v)
    held = Counter(concept for concept, _, _ in export.holdings)  # |A(u)|
    return {(u, v): lambda_ent * s / math.sqrt(held[u] * held[v]) for (u, v), s in shared.items()}
