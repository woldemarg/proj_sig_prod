"""The supergraph's weights (05 §3, AN-2; PL-54): for a pair of concepts, `w = λ_sem · m · cos + λ_ent · Σ_a idf(a) ·
min(f_u,a, f_v,a) / sqrt(|A(u)| · |A(v)|)`, the two terms kept apart. A pair of positive combined weight is an edge;
nothing is sparsified. The entity term is summed anchor by anchor, in anchor order, so the result does not depend
on the order of the export's rows (AN-11)."""

import itertools
import math
from collections import Counter, defaultdict

from ig_analytics.export import Export

Edge = tuple[int, int, float, float, float]  # concept_lo, concept_hi, weight, w_semantic, w_entity


def edges(export: Export, lambda_sem: float, lambda_ent: float) -> list[Edge]:
    """The supergraph's edges, by pair."""
    semantic = {(lo, hi): lambda_sem * cosine for lo, hi, cosine in export.related}
    holders: defaultdict[int, list[tuple[int, int]]] = defaultdict(list)
    for concept, anchor, f in export.holdings:
        holders[anchor].append((concept, f))
    shared: defaultdict[tuple[int, int], float] = defaultdict(float)
    if lambda_ent:
        for anchor in sorted(holders):
            for (u, f_u), (v, f_v) in itertools.combinations(sorted(holders[anchor]), 2):
                shared[u, v] += export.anchors[anchor] * min(f_u, f_v)
    held = Counter(concept for concept, _, _ in export.holdings)  # |A(u)|
    entity = {(u, v): lambda_ent * s / math.sqrt(held[u] * held[v]) for (u, v), s in shared.items()}
    found = []
    for pair in sorted(semantic.keys() | entity.keys()):
        w_sem, w_ent = semantic.get(pair, 0.0), entity.get(pair, 0.0)
        if w_sem + w_ent > 0:
            found.append((*pair, w_sem + w_ent, w_sem, w_ent))
    return found
