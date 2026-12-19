"""The entity term of the analytics profile (05 AN-2; PL-129) on hand-made exports: `lift` over every anchor of two
chunks or more, the smoothed cosine, the mutual frame of `peers`, computed a block of concepts at a time, and its
weight `lambda_ent · rho`."""

import math
import random
from collections import Counter

import pydantic
import pytest
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_analytics.supergraph import Term, edges, entity_term
from ig_common.profiles import profile_set

Concepts = dict[int, tuple[int, dict[int, int]]]


def held(concepts: Concepts, rows: int, related: list[tuple[int, int, float]] | None = None) -> Export:
    """An export of the entity term's inputs: each concept `(chunks, {anchor: chunks that mention it})` among `rows`
    chunks, each anchor's chunks `d_a` summed over the concepts."""
    degree: Counter[int] = Counter()
    for _, anchors in concepts.values():
        degree.update(anchors)
    specific = {a: math.log1p(rows / d) for a, d in sorted(degree.items())}
    return Export(
        epoch=1,
        growth_run=1,
        concepts={u: members + 1 for u, (members, _) in concepts.items()},  # the newest: the term reads `M_u`
        related=related or [],
        anchors=specific,
        holdings=[(u, a, f) for u, (_, anchors) in sorted(concepts.items()) for a, f in sorted(anchors.items())],
        comention=[],
        degrees=dict(sorted(degree.items())),
        chunks=rows,
        members={u: members for u, (members, _) in concepts.items()},
    )


def linked(term: Term) -> list[tuple[int, int]]:
    return [(lo, hi) for lo, hi, _ in term.pairs]


def test_lift_gives_nothing_to_an_entity_as_frequent_in_a_concept_as_in_the_corpus() -> None:
    # anchor 1 is a quarter of each concept's chunks and of the corpus; anchor 2 all of concepts 3 and 4
    concepts = {1: (4, {1: 1}), 2: (4, {1: 1}), 3: (4, {1: 1, 2: 4}), 4: (4, {1: 1, 2: 4})}
    [(lo, hi, s)] = entity_term(held(concepts, 16), 1, 25).pairs
    assert (lo, hi) == (3, 4) and s == pytest.approx(0.5)  # alike, and τ² over the two: |t|² / (2 |t|²)


def test_one_shared_chance_anchor_scores_below_ten_shared_once_the_norm_is_smoothed() -> None:
    ten = dict.fromkeys(range(10), 5)
    concepts = {1: (25, {99: 1}), 2: (30, {99: 1}), 3: (20, ten), 4: (20, ten)}
    found = dict(((lo, hi), s) for lo, hi, s in entity_term(held(concepts, 95), 1, 25).pairs)
    assert found[1, 2] < found[3, 4] < 1  # unsmoothed, the lone anchor would score 1


def test_of_equal_weights_the_higher_concept_is_taken() -> None:
    # concept 1 holds three anchors, each with one other concept alike: three equal neighbours, room for two
    concepts = {1: (6, {10: 2, 20: 2, 30: 2}), 2: (4, {10: 2}), 3: (4, {20: 2}), 4: (4, {30: 2})}
    assert linked(entity_term(held(concepts, 18), 1, 2)) == [(1, 3), (1, 4)]


def test_no_concept_is_its_own_peer() -> None:
    # with room for one peer, a concept's own profile would be its strongest match and leave no pair mutual
    concepts = {1: (4, {10: 3, 20: 1}), 2: (4, {10: 2}), 3: (4, {20: 2, 30: 2}), 4: (4, {30: 3})}
    assert linked(entity_term(held(concepts, 16), 1, 1)) == [(1, 2), (3, 4)]


def test_the_smoothing_mass_is_read_on_the_concepts_that_share_an_anchor() -> None:
    pair = {1: (4, {1: 2, 2: 1}), 2: (3, {1: 1, 2: 2})}
    alone = {3: (5, {7: 2}), 4: (6, {8: 3})}  # each holds an anchor no other concept holds: never reached
    assert entity_term(held(pair | alone, 30), 1, 25).pairs == entity_term(held(pair, 30), 1, 25).pairs


def test_every_chunk_duplicated_changes_nothing() -> None:
    concepts = {1: (4, {1: 2, 2: 1}), 2: (3, {1: 1, 3: 2}), 3: (5, {2: 3, 3: 1}), 4: (2, {2: 1, 4: 2})}
    twice = {u: (2 * m, {a: 2 * f for a, f in anchors.items()}) for u, (m, anchors) in concepts.items()}
    related = [(1, 2, 0.5), (3, 4, 0.7)]
    once = entity_term(held(concepts, 14, related), 1, 25)
    assert once.pairs and entity_term(held(twice, 28, related), 1, 25) == once


def wide(seed: int) -> Export:
    """Forty concepts over fifteen anchors, each anchor in a few concepts, some weights equal."""
    rows = random.Random(seed)
    concepts = {
        u: (6, {a: rows.choice((1, 2, 3)) for a in rows.sample(range(15), rows.randint(1, 4))}) for u in range(1, 41)
    }
    return held(concepts, 240, [(u, u + 1, 0.1 + 0.07 * (u % 5)) for u in range(1, 40, 3)])


def test_the_frame_is_symmetric_bounded_by_peers_and_the_same_for_any_block() -> None:
    export = wide(7)
    found = entity_term(export, 1, 3)
    assert found.pairs and all(lo < hi for lo, hi in linked(found)) and len(set(linked(found))) == len(found.pairs)
    assert max(Counter(u for pair in linked(found) for u in pair).values()) <= 3
    for cells in (1, 40, 333, 40 * 40):
        assert entity_term(export, 1, 3, cells) == found


def test_the_scale_puts_the_term_against_the_semantic_one_and_fades_under_half_the_concepts() -> None:
    concepts = {1: (4, {10: 2}), 2: (4, {10: 2}), 3: (4, {}), 4: (4, {})}
    found = entity_term(held(concepts, 16, [(1, 2, 0.6), (3, 4, 0.2)]), 2, 25)
    [(_, _, s)] = found.pairs
    assert found.reach == 0.5 and found.rho == pytest.approx((2 * 0.8 / 4) / (s / 2))  # half: no fade
    wider = concepts | {5: (4, {}), 6: (4, {}), 7: (4, {}), 8: (4, {})}
    found = entity_term(held(wider, 32, [(1, 2, 0.6), (3, 4, 0.2)]), 2, 25)
    [(_, _, s)] = found.pairs
    assert found.reach == 0.25 and found.rho == pytest.approx((2 * 0.8 / 8) / (s / 2) * 0.5)  # a quarter: halved


def test_the_term_s_pairs_take_its_weight_beside_the_semantic_term() -> None:
    concepts = {1: (4, {10: 2, 20: 2}), 2: (4, {10: 2}), 3: (4, {20: 2})}
    export = held(concepts, 12, [(1, 2, 0.8)])
    term = entity_term(export, 1, 25)
    weight = {(lo, hi): 0.5 * term.rho * s for lo, hi, s in term.pairs}
    assert len(weight) == 2 and edges(export, 1, 0.5, term) == [
        (lo, hi, w_sem + weight[lo, hi], w_sem, weight[lo, hi])
        for (lo, hi), w_sem in sorted({(1, 2): 0.8, (1, 3): 0.0}.items())
    ]
    assert edges(export, 1, 0, term) == edges(export, 1, 0) == [(1, 2, 0.8, 0.8, 0.0)]  # weight 0: the profile's


def test_a_term_that_reaches_nothing_gives_the_semantic_edges() -> None:
    concepts = {1: (4, {10: 2}), 2: (4, {20: 2}), 3: (4, {10: 1, 20: 1})}  # 3 holds both anchors at the corpus's rate
    export = held(concepts, 12, [(1, 2, 0.8)])
    term = entity_term(export, 1, 25)
    assert term == Term([], 0.0, 0.0) and edges(export, 1, 0.5, term) == edges(export, 1, 0)
    assert entity_term(held({1: (4, {})}, 4), 1, 25) == Term([], 0.0, 0.0)


def test_without_semantic_weight_the_term_gives_no_edge_at_any_weight() -> None:
    concepts = {1: (4, {10: 2, 20: 2}), 2: (4, {10: 2}), 3: (4, {20: 2})}
    for export, lambda_sem in ((held(concepts, 12, [(1, 2, 0.8)]), 0), (held(concepts, 12), 1)):  # `μ_sem` 0
        term = entity_term(export, lambda_sem, 25)
        assert term.pairs and term.rho == 0 and not any(w_ent for *_, w_ent in edges(export, lambda_sem, 5, term))


def test_the_term_does_not_depend_on_the_order_of_the_export_s_rows() -> None:
    base = wide(11)
    expected = entity_term(base, 1, 3), edges(base, 1, 0.5, entity_term(base, 1, 3))
    for seed in range(5):
        rows = random.Random(seed)
        shuffled = {
            "holdings": rows.sample(base.holdings, len(base.holdings)),
            "related": rows.sample(base.related, len(base.related)),
            "members": dict(rows.sample(sorted(base.members.items()), len(base.members))),
            "degrees": dict(rows.sample(sorted(base.degrees.items()), len(base.degrees))),
            "anchors": dict(rows.sample(sorted(base.anchors.items()), len(base.anchors))),
        }
        export = Export(**(vars(base) | shuffled))
        found = entity_term(export, 1, 3)
        assert (found, edges(export, 1, 0.5, found)) == expected  # equal, not approximately equal (AN-11)


def test_the_profile_s_entity_term_is_lift_with_its_peers() -> None:
    [demo] = profile_set("ig_analytics")
    term = {"kernel": "lift", "peers": 25}
    found = Profile.model_validate(demo["config"] | {"entity_term": term}).entity_term
    assert found is not None and found.model_dump() == term
    assert Profile.model_validate(demo["config"]).entity_term is None  # unset: AN-2's sum
    for wrong in ({"kernel": "cosine", "peers": 25}, {"kernel": "lift", "peers": 0}, term | {"cap": 50}, {}):
        with pytest.raises(pydantic.ValidationError):
            Profile.model_validate(demo["config"] | {"entity_term": wrong})


def test_a_run_computes_the_term_only_above_weight_0() -> None:
    [demo] = profile_set("ig_analytics")
    term = {"kernel": "lift", "peers": 25}
    weighted = Profile.model_validate(demo["config"] | {"entity_term": term, "lambda_ent": 0.05})
    assert weighted.weighted_term is not None and weighted.weighted_term == weighted.entity_term
    assert Profile.model_validate(demo["config"] | {"entity_term": term, "lambda_ent": 0}).weighted_term is None
    assert Profile.model_validate(demo["config"] | {"lambda_ent": 0.05}).weighted_term is None  # AN-2's sum
