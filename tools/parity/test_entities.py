import hashlib
import itertools
import json
from typing import Any

import entities
from entities import pairs_sha256, structural
from parity import FIXTURE

# The prototype's own run log (anchors, singletons, hubs, bridging, attachments, co-mention edges after each batch).
PROTOTYPE_LOG = [
    (428, 376, 0, 52, 129, 48),
    (627, 533, 0, 94, 241, 141),
    (875, 736, 0, 139, 398, 188),
    (1352, 1106, 0, 246, 724, 515),
    (1702, 1344, 0, 358, 1148, 883),
    (1893, 1499, 0, 394, 1269, 947),
    (2144, 1673, 0, 471, 1501, 1117),
    (2396, 1874, 0, 522, 1681, 1198),
]


def load(name: str) -> Any:
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


def test_the_capture_reproduces_the_prototype_after_every_batch_and_names_815_forms() -> None:
    captured, mentions = load("entities.json"), load("mentions.json")
    assert [tuple(batch[key] for key in entities.COUNTS) for batch in captured["batches"]] == PROTOTYPE_LOG
    assert captured["names"]["bridging_anchors"] == captured["names"]["names_bridging"] == 815  # forms, entities
    assert len(mentions["chunks"]) == load("fixture.json")["batch_ends"][-1] == 3115
    assert mentions["forms"] == 2396 and mentions["cache"]["rows"] == 3552 and mentions["cache"]["stale_rows"] == 450


def test_the_text_free_fixture_alone_rebuilds_every_batch() -> None:
    captured, chunks = load("entities.json"), load("mentions.json")["chunks"]
    caps = captured["caps"]
    for n, batch in zip(load("fixture.json")["batch_ends"], captured["batches"], strict=True):
        assert structural(chunks, n, caps["max_degree"], caps["link_degree"]) == batch, n


def test_ordinals_number_the_forms_by_first_appearance() -> None:
    seen = 0
    for chunk in load("mentions.json")["chunks"]:
        for ordinal, _, _ in chunk:
            assert ordinal <= seen
            seen += ordinal == seen
    assert seen == 2396


def test_the_reference_build_applies_both_caps() -> None:
    # form 0 in three chunks (a hub at max_degree 2), 1 and 2 in two, 3 in one; at link_degree 1 none co-mentions
    chunks = [[[0, "l", 1.0], [1, "l", 1.0]], [[0, "l", 1.0], [1, "l", 1.0], [2, "l", 1.0]], [[0, "l", 1.0]]]
    chunks += [[[2, "l", 1.0], [3, "l", 1.0]]]
    got = structural(chunks, 4, max_degree=2, link_degree=2)
    assert {key: got[key] for key in entities.COUNTS} == {
        "anchors": 4,
        "singleton_anchors": 1,
        "hub_anchors": 1,
        "bridging_anchors": 2,
        "attachments": 4,
        "comention_edges": 1,
    }
    assert got["incidence_sha256"] == pairs_sha256([(0, 1), (1, 1), (1, 2), (3, 2)])
    assert got["comention_sha256"] == pairs_sha256([(1, 2)])
    narrow = structural(chunks, 4, max_degree=2, link_degree=1)
    assert narrow["comention_edges"] == 0 and narrow["comention_sha256"] == pairs_sha256([])
    assert structural(chunks, 2, max_degree=2, link_degree=2)["hub_anchors"] == 0  # a prefix of the corpus
    mixed = structural(chunks, 4, max_degree=3, link_degree=2)  # 0 bridges but is too broad to co-mention
    assert (mixed["bridging_anchors"], mixed["hub_anchors"], mixed["attachments"]) == (3, 0, 7)
    assert mixed["comention_sha256"] == pairs_sha256([(1, 2)])


def test_a_digest_is_the_sha256_of_the_sorted_pairs_as_compact_json() -> None:
    assert pairs_sha256([(1, 2), (0, 1)]) == hashlib.sha256(b"[[0,1],[1,2]]").hexdigest()


def test_the_bridge_cases_hold_their_seeds_and_a_ranked_top_five() -> None:
    cases = load("entities.json")["cases"]
    assert len(cases) == 200 and sum(case["seed_tie"] for case in cases) == 2
    for case in cases:
        assert set(case["seeds"]) <= set(case["bridged"]) and len(case["top"]) == 6
        assert case["scores"] == sorted(case["scores"], reverse=True) and case["scores"][1] > case["scores"][2]
        ranked = list(zip(case["top"], case["scores"], strict=True))  # the ranking's seeds lead it (top[:2])
        assert all(a < b for (a, x), (b, y) in itertools.pairwise(ranked) if x == y)  # ties in chunk-row order
