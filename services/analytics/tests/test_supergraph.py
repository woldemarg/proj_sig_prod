"""The supergraph's weights (05 §3, AN-2; PL-54) on hand-computed cases, and the analytics profile's shape (05 §3.1):
a pair of positive combined weight is an edge, the two terms are kept apart, and a profile that sets sparsification
is refused."""

import json
import math
import random
from importlib.resources import files

import pydantic
import pytest
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_analytics.supergraph import edges

# three concepts; 1-2 related at cosine 0.8; anchor 10 (idf 2) in 1 (twice), 2 and 3 (three times); anchor 20 (idf 1)
# in 2 and 3: |A(1)| = 1, |A(2)| = |A(3)| = 2
EXPORT = Export(
    epoch=4,
    through=3,
    growth_run=1,
    concepts={1: 5, 2: 3, 3: 4},
    related=[(1, 2, 0.8)],
    anchors={10: 2.0, 20: 1.0},
    holdings=[(1, 10, 2), (2, 10, 1), (2, 20, 1), (3, 10, 3), (3, 20, 1)],
    comention=[(10, 20)],
)


def test_each_pair_s_weight_is_its_semantic_and_its_entity_term_kept_apart() -> None:
    entity_12 = 0.5 * 2.0 * min(2, 1) / math.sqrt(1 * 2)
    entity_13 = 0.5 * 2.0 * min(2, 3) / math.sqrt(1 * 2)
    entity_23 = 0.5 * (2.0 * min(1, 3) + 1.0 * min(1, 1)) / math.sqrt(2 * 2)
    expected = [
        (1, 2, 0.8 + entity_12, 0.8, entity_12),
        (1, 3, entity_13, 0.0, entity_13),
        (2, 3, entity_23, 0.0, entity_23),
    ]
    assert [x for edge in edges(EXPORT, 1, 0.5) for x in edge] == pytest.approx([x for edge in expected for x in edge])


def test_a_pair_of_zero_weight_is_no_edge() -> None:
    assert edges(EXPORT, 1, 0) == [(1, 2, 0.8, 0.8, 0.0)]  # 05 §3.1's earlier values: the related pairs alone
    assert [pair[:2] for pair in edges(EXPORT, 0, 0.5)] == [(1, 2), (1, 3), (2, 3)]
    assert edges(EXPORT, 0, 0) == []


def test_the_edges_do_not_depend_on_the_order_of_the_export_s_rows() -> None:
    shared = {30: 0.1, 40: 0.2, 50: 0.3}  # summed in another order, these give another float
    base = Export(**(vars(EXPORT) | {"anchors": EXPORT.anchors | shared}))
    base = Export(**(vars(base) | {"holdings": base.holdings + [(u, a, 1) for a in shared for u in (4, 5)]}))
    shuffled = []
    for seed in range(5):
        rows = random.Random(seed)
        holdings, related = list(base.holdings), list(base.related)
        rows.shuffle(holdings)
        rows.shuffle(related)
        anchors = dict(rows.sample(sorted(base.anchors.items()), len(base.anchors)))
        export = Export(**(vars(base) | {"holdings": holdings, "related": related, "anchors": anchors}))
        shuffled.append(edges(export, 1, 0.5))
    assert all(found == edges(base, 1, 0.5) for found in shuffled)  # equal, not approximately equal (AN-11)


def test_the_demo_profile_parses_and_a_profile_that_sets_sparsification_or_another_method_is_refused() -> None:
    [demo] = json.loads(files("ig_analytics").joinpath("profiles.json").read_text(encoding="utf-8"))
    profile = Profile.model_validate(demo["config"])
    assert (profile.lambda_sem, profile.lambda_ent, profile.lineage.containment) == (1, 0.5, 0.5)
    unset = Profile.model_validate(demo["config"] | {"lineage": {"theta": 0.5}})  # the test profile's lineage
    assert (unset.lineage.containment, unset.lineage.size_change) == (None, None)
    for change in (
        {"min_edge_weight": 0.1},
        {"max_edges_per_concept": 20},
        {"method": "louvain"},
        {"lambda_ent": -1},
        {"seed": 2**63},
    ):
        with pytest.raises(pydantic.ValidationError):
            Profile.model_validate(demo["config"] | change)
