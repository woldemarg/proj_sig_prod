"""Lineage (05 §7.3; PL-55) on constructed partitions: one case per event and per tie, redirected concepts, and the two
lineage settings, the demo profile's and the test profile's, which leaves both thresholds unset (05 §3.1)."""

import json
import random
from importlib.resources import files

from ig_analytics.lineage import Event, match, outcome
from ig_analytics.profile import Lineage, Profile

[_DEMO] = json.loads(files("ig_analytics").joinpath("profiles.json").read_text(encoding="utf-8"))
DEMO = Profile.model_validate(_DEMO["config"]).lineage  # theta 0.5, containment 0.5, size_change 0.25
TEST = Profile.model_validate(_DEMO["config"] | {"lineage": {"theta": 0.5}}).lineage  # test configuration only


def events(found: dict[int, set[int]], previous: dict[int, set[int]], lineage: Lineage = DEMO) -> list[Event]:
    return match(found, previous, {}, lineage)


def test_an_unchanged_partition_continues_every_community() -> None:
    previous = {10: {1, 2, 3}, 11: {4, 5}, 12: {6}}
    found = {0: {4, 5}, 1: {6}, 2: {1, 2, 3}}
    assert events(found, previous) == [
        Event("continuation", (10,), (2,), 1.0),
        Event("continuation", (11,), (0,), 1.0),
        Event("continuation", (12,), (1,), 1.0),
    ]
    assert outcome(events(found, previous)) == ({2: 10, 0: 11, 1: 12}, {})


def test_a_continuation_that_grows_or_shrinks_beyond_size_change_is_an_expansion_or_a_contraction() -> None:
    assert events({0: {1, 2, 3, 4, 5, 6}}, {10: {1, 2, 3, 4}}) == [Event("expansion", (10,), (0,), 4 / 6)]
    assert events({0: {1, 2, 3, 4, 5}}, {10: {1, 2, 3, 4}}) == [Event("continuation", (10,), (0,), 4 / 5)]  # 1 ≤ 1
    lost = events({0: {1, 2, 3, 4, 5, 6}}, {10: set(range(1, 9))})  # 2 ≤ 0.25 of the previous 8, not of the 6 now
    assert lost == [Event("continuation", (10,), (0,), 6 / 8)]
    shrunk = events({0: {1, 2, 3, 4}, 1: {5, 6}}, {10: {1, 2, 3, 4, 5, 6}})
    assert shrunk == [Event("contraction", (10,), (0,), 4 / 6), Event("birth", (), (1,), None)]
    assert events({0: {1, 2, 3, 4, 5, 6}}, {10: {1, 2, 3, 4}}, TEST) == [Event("continuation", (10,), (0,), 4 / 6)]
    grown = events({0: {1, 2, 3, 4, 5, 6}}, {10: {1, 2, 3, 4}})
    assert outcome(shrunk) == outcome(grown) == ({0: 10}, {})  # both keep their identifier


def test_a_merge_names_its_predecessors_and_under_the_test_profile_is_a_death_and_a_birth() -> None:
    found, previous = {0: {1, 2, 3, 4, 5, 6}}, {10: {1, 2, 3}, 11: {4, 5, 6}}  # J = 0.5 each: no continuation
    assert events(found, previous) == [Event("merge", (10, 11), (0,), None)]
    three = events({0: {1, 2, 3, 4, 5, 6}}, {10: {1, 2}, 11: {3, 4}, 12: {5, 6}})  # each wholly in 0, a third of it
    assert three == [Event("merge", (10, 11, 12), (0,), None)]
    assert outcome(events(found, previous)) == ({}, {10: "merged", 11: "merged"})
    assert events(found, previous, TEST) == [
        Event("birth", (), (0,), None),
        Event("death", (10,), (), None),
        Event("death", (11,), (), None),
    ]
    assert outcome(events(found, previous, TEST)) == ({}, {10: "retired", 11: "retired"})


def test_a_split_names_its_successors_and_under_the_test_profile_is_a_death_and_births() -> None:
    found, previous = {1: {4, 5, 6}, 0: {1, 2, 3}}, {10: {1, 2, 3, 4, 5, 6}}
    assert events(found, previous) == [Event("split", (10,), (0, 1), None)]  # successors by their lowest concept
    three = events({2: {1, 2, 3}, 0: {4, 5, 6}, 1: {7, 8}}, {10: set(range(1, 9))})  # each wholly from 10
    assert three == [Event("split", (10,), (2, 0, 1), None)]
    assert outcome(events(found, previous)) == ({}, {10: "split"})
    assert events(found, previous, TEST) == [
        Event("birth", (), (0,), None),
        Event("birth", (), (1,), None),
        Event("death", (10,), (), None),
    ]


def test_a_community_without_a_counterpart_is_a_birth_or_a_death() -> None:
    assert events({0: {3, 4}}, {10: {1, 2}}) == [Event("birth", (), (0,), None), Event("death", (10,), (), None)]
    assert events({0: {1, 2}}, {}) == [Event("birth", (), (0,), None)]
    assert events({}, {10: {1, 2}}) == [Event("death", (10,), (), None)]


def test_ties_go_to_the_higher_jaccard_then_to_the_lower_identifier_or_lowest_concept() -> None:
    low = Lineage(theta=0.3)
    higher = events({0: {1, 2, 3, 4}}, {10: {4, 5}, 11: {1, 2, 3}}, low)  # 3/4 over 1/5, though 10 is lower
    assert higher[0] == Event("continuation", (11,), (0,), 3 / 4)
    equal = events({0: {1, 2, 3, 4}}, {11: {1, 2}, 10: {3, 4}}, low)  # 0.5 each: the lower identifier
    assert equal == [Event("continuation", (10,), (0,), 0.5), Event("death", (11,), (), None)]
    current = events({0: {3, 4}, 1: {1, 2}}, {10: {1, 2, 3, 4}}, low)  # 0.5 each: the lower lowest concept
    assert current == [Event("continuation", (10,), (1,), 0.5), Event("birth", (), (0,), None)]
    alone = events({0: {1, 2, 3, 4}}, {10: {1, 2, 9}, 11: {3, 4}}, low)  # 10's best is 0, and 0's best is 11
    assert alone == [Event("continuation", (11,), (0,), 0.5), Event("death", (10,), (), None)]
    # 10 holds half its concepts in each of 0 and 1, at equal J: the merge into 0 takes it, and 1 has one predecessor
    shared = events({0: {1, 3}, 1: {2, 4}}, {10: {1, 2}, 11: {3}, 12: {4}})
    assert shared == [
        Event("merge", (10, 11), (0,), None),
        Event("birth", (), (1,), None),
        Event("death", (12,), (), None),
    ]


def test_a_community_goes_to_a_merge_or_a_split_that_can_form() -> None:
    # 10 holds half its concepts in each of 0 and 1, and its best is 0, which has no other predecessor
    assert events({0: {1, 2}, 1: {3, 4, 5, 6}}, {10: {1, 2, 3, 4}, 12: {5, 6}}) == [
        Event("merge", (10, 12), (1,), None),
        Event("birth", (), (0,), None),
    ]
    # 0 and 1 each hold half their concepts or more from 10, and 1 holds as much from 12, which has no other successor
    found = {0: {1, 2}, 1: {3, 4, 5, 6}, 3: {7, 20, 30, 31}}
    assert events(found, {10: {1, 2, 3, 4, 20}, 12: {5, 6, 7}}) == [
        Event("split", (10,), (0, 1), None),
        Event("birth", (), (3,), None),
        Event("death", (12,), (), None),
    ]
    # both merges can form; 10 joins the one of higher J (2/5 over 1/3), though the other's lowest concept is lower
    assert events({0: {1, 2, 5, 6}, 1: {3, 4, 7}}, {10: {1, 2, 3, 4}, 11: {5, 6}, 12: {7}}) == [
        Event("merge", (10, 12), (1,), None),
        Event("birth", (), (0,), None),
        Event("death", (11,), (), None),
    ]

    # 10's first merge, into 0, cannot form, since 11 goes to 2: 10 then joins the merge into 1
    previous = {10: {1, 2, 3, 4}, 11: {7, 8}, 12: {5}, 13: {6}, 14: {9}}
    assert events({0: {1, 2, 7}, 1: {3, 4, 5, 6}, 2: {8, 9}}, previous) == [
        Event("merge", (10, 12, 13), (1,), None),
        Event("merge", (11, 14), (2,), None),
        Event("birth", (), (0,), None),
    ]


def test_the_thresholds_compare_exactly() -> None:
    halves = {0: set(range(55)) | set(range(100, 155)), 1: set(range(55, 100)), 2: set(range(155, 200))}
    previous = {10: set(range(100)), 11: set(range(100, 200))}  # 55 of 100 each in 0: 0.55 × 100 is 55
    assert events(halves, previous, Lineage(theta=0.5, containment=0.55))[0] == Event("merge", (10, 11), (0,), None)
    # 243 - 180 = 63 = 0.35 × 180, a growth by no more than `size_change`
    grown = events({0: set(range(243))}, {10: set(range(180))}, Lineage(theta=0.5, size_change=0.35))
    assert grown == [Event("continuation", (10,), (0,), 180 / 243)]


def test_a_previous_community_s_redirected_concepts_are_matched_through_their_successors() -> None:
    redirects = {1: [7], 2: [8, 9], 3: [5], 5: [6]}  # a merge, a split, and a chain followed to its end
    previous = {10: {1, 2}, 11: {3}}
    assert match({0: {7, 8, 9}, 1: {6}}, previous, redirects, DEMO) == [
        Event("continuation", (10,), (0,), 1.0),
        Event("continuation", (11,), (1,), 1.0),
    ]


def test_every_community_of_either_run_is_in_exactly_one_event() -> None:
    for seed in range(50):
        rows = random.Random(seed)
        found: dict[int, set[int]] = {}
        previous: dict[int, set[int]] = {}
        for concept in range(40):
            found.setdefault(rows.randrange(8), set()).add(concept)
            previous.setdefault(100 + rows.randrange(8), set()).add(concept)
        for lineage in (DEMO, TEST, Lineage(theta=0.1, containment=0.3, size_change=0)):
            found_events = match(found, previous, {}, lineage)
            assert sorted(c for event in found_events for c in event.to) == sorted(found)
            assert sorted(f for event in found_events for f in event.from_ids) == sorted(previous)
