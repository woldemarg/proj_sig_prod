"""A passport's parts (06 §3, §3.1, §5) on hand-computed cases and against naive computations."""

import math
import random

import numpy as np
import pytest
from ig_common.forms import word_grams, words
from ig_common.profiles import profile_set
from ig_description.passport import (
    LONGEST,
    entity_profile,
    kept,
    medoids,
    member_hash,
    similarity,
    sketch,
    stop_words,
    term_counts,
    top_entities,
    top_terms,
)

HASH_OF_1 = -649571662916077706
TERMS = {"stop_words": {"de": ["der"], "en": ["of", "the"], "uk": ["і"]}, "no_language": ["en", "uk"]}


def test_a_chunk_takes_its_language_s_stop_words_the_union_without_one_and_none_for_a_language_without_a_list() -> None:
    assert stop_words(TERMS, "en") == {"of", "the"}
    assert stop_words(TERMS, "de") == {"der"}
    assert stop_words(TERMS, None) == {"of", "the", "і"}  # the lists no_language names; no chunk has a language yet
    assert stop_words(TERMS, "xx") == frozenset()  # not filtered (G-11)


def test_terms_are_the_grams_of_the_word_list_line_by_line_without_those_that_hold_a_stop_word() -> None:
    text = "The Flow of flow, flow;\nflow rate i і"
    assert term_counts(text, stop_words(TERMS, None)) == {
        "flow": 4,
        "flow flow": 1,  # "of flow" holds a stop word
        "rate": 1,
        "flow rate": 1,
        "i": 1,
        "rate i": 1,
    }  # across the line break "flow flow" would count twice
    assert term_counts(text, frozenset(), (2, 2))["the flow"] == 1
    for sample in (text, "Alpha beta\ngamma delta"):  # the grams entity and navigation take, never across a line
        assert set(term_counts(sample, frozenset())) == word_grams(sample, 2)


def test_a_stop_word_in_any_case_form_is_not_counted_and_a_content_word_with_its_lemma_is() -> None:
    [passport, *_] = profile_set("ig_description")
    stop = stop_words(passport["config"]["terms"], None)  # the default profile's union of its three lists
    for text, content in (
        ("The quens of their velto, and its quen", "quens velto quen"),
        (
            "Його квени та їхніми вельтами з нього, а не з цих квенів, дуже часто для будь-якого",
            "квени вельтами квенів часто",
        ),
        ("С ним, о нем и для неё еще раз: вельты его квенов из-за того", "вельты квенов"),
    ):
        assert set(" ".join(term_counts(text, stop)).split()) == set(words(content).split()), text
    assert term_counts("тому томів", stop) == {"том": 1}  # a listed form is not counted; one that is not listed is,
    assert term_counts("кілька разів", stop) == {"кілька": 1}  # though it shares a listed form's lemma; a counting word
    assert term_counts("ради", stop) == {words("ради"): 1}  # a content word of one language is no stop word of another


def test_a_gram_that_holds_a_word_of_too_few_letters_or_a_markup_command_is_not_counted() -> None:
    """Under two letters: a single letter, a word of digits only (none) and a subscript's fragment. A markup command
    (a backslash and letters) is no word, and no gram spans it, as none spans a line break."""
    text = "Flow 2 rate x c_ ab\nab \\cmd ab"
    assert term_counts(text, frozenset(), (1, 2), 2) == {"flow": 1, "rate": 1, "ab": 3}
    assert {"2 rate", "x", "c_ ab"} <= set(term_counts(text, frozenset(), (1, 2), 0))  # without the bound
    assert "cmd" not in term_counts(text, frozenset(), (1, 2), 0)
    joined = term_counts("c_d q.v", frozenset(), (1, 2), 2)  # a word that joins two letters holds two (06 §3.1)
    assert joined == {"c_d": 1, "q.v": 1, "c_d q.v": 1}


def test_a_gram_longer_than_its_bound_is_not_counted() -> None:
    word = "x" * LONGEST
    assert term_counts(f"{word} y", frozenset()) == {word: 1, "y": 1}  # its bigram is longer than the bound
    assert term_counts(f"{word}x", frozenset()) == {}


def test_a_node_stores_its_highest_counts_ties_by_term() -> None:
    assert kept({"b": 2, "a": 2, "c": 3, "d": 1}, 2) == {"c": 3, "a": 2}


def test_the_class_based_weight_on_a_hand_computed_case() -> None:
    tf, f = {"a": 3, "b": 1, "c": 1, "d": 1}, {"a": 6, "b": 1, "c": 1, "d": 2}
    assert top_terms(tf, f, 4.0, 3) == [
        {"term": "b", "weight": pytest.approx(math.log(5))},  # 1.609: rare in the level
        {"term": "c", "weight": pytest.approx(math.log(5))},  # its tie, by term
        {"term": "a", "weight": pytest.approx(3 * math.log(1 + 4 / 6))},  # 1.532: common, though three times here
    ]  # d: log 3 = 1.099, cut by the count


def test_entities_rank_by_chunks_times_specificity_ties_by_id() -> None:
    rows = [(7, "x", 2, 0.5), (3, "y", 1, 1.0), (5, "z", 4, 0.1), (9, "w", 3, 1.0)]
    assert top_entities(rows, 3) == [
        {"entity_id": 9, "form": "w", "chunks": 3, "score": 3.0},
        {"entity_id": 3, "form": "y", "chunks": 1, "score": 1.0},
        {"entity_id": 7, "form": "x", "chunks": 2, "score": 1.0},
    ]


def test_the_entity_profile_of_a_hand_built_node() -> None:
    rows = [  # (entity_id, form, label, the node's chunks, the corpus's)
        (4, "d", "person", 2, 2),
        (1, "a", "place", 4, 40),  # everywhere: a tenth of it is here
        (2, "b", "place", 2, 4),
        (3, "c", "place", 1, 1),  # ties with b at 1.0, after it by id
        (5, "e", "person", 3, 2),  # a sum over concepts may pass the corpus's count: all of it is here, not more
        (6, "f", "group", 1, 8),
        (7, "g", "group", 1, 0),  # no count of the corpus yet
    ]
    assert entity_profile(rows, memberships=10, per_label=2, capped=True) == {
        "entities": 7,
        "capped": True,
        "labels": [
            {
                "label": "place",
                "entities": 3,
                "chunks": 7,
                "density": 0.7,
                "top": [
                    {"entity_id": 2, "form": "b", "chunks": 2, "of_item": 0.5},
                    {"entity_id": 3, "form": "c", "chunks": 1, "of_item": 1.0},
                ],
            },
            {
                "label": "group",
                "entities": 2,
                "chunks": 2,
                "density": 0.2,
                "top": [
                    {"entity_id": 7, "form": "g", "chunks": 1, "of_item": 1.0},
                    {"entity_id": 6, "form": "f", "chunks": 1, "of_item": 0.125},
                ],
            },
            {
                "label": "person",
                "entities": 2,
                "chunks": 5,
                "density": 0.5,
                "top": [
                    {"entity_id": 5, "form": "e", "chunks": 3, "of_item": 1.0},
                    {"entity_id": 4, "form": "d", "chunks": 2, "of_item": 1.0},
                ],
            },
        ],
    }
    empty = {"entities": 0, "capped": False, "labels": []}
    assert entity_profile([], memberships=0, per_label=2, capped=False) == empty


def naive_medoids(
    ids: list[int], vectors: list[list[float]], centroid: list[float], candidates: int, count: int, diversity: float
) -> list[int]:
    def cos(u: list[float], v: list[float]) -> float:
        return sum(a * b for a, b in zip(u, v, strict=True)) / math.sqrt(sum(a * a for a in u) * sum(b * b for b in v))

    pool = sorted(range(len(ids)), key=lambda i: (-cos(vectors[i], centroid), ids[i]))[:candidates]
    chosen: list[int] = []
    while pool and len(chosen) < count:
        scored = []
        for i in pool:
            redundancy = max((cos(vectors[i], vectors[j]) for j in chosen), default=0.0)
            scored.append(((1 - diversity) * cos(vectors[i], centroid) - diversity * redundancy, -ids[i], i))
        best = max(scored)[2]
        chosen.append(best)
        pool.remove(best)
    return [ids[i] for i in chosen]


@pytest.mark.parametrize("seed", range(20))
def test_the_representative_chunks_are_those_of_a_naive_selection(seed: int) -> None:
    rng = random.Random(seed)
    n, dims = rng.randint(1, 12), rng.randint(2, 6)
    vectors = [[rng.gauss(0, 1) for _ in range(dims)] for _ in range(n)]
    centroid = [sum(column) / n + 0.1 for column in zip(*vectors, strict=True)]
    ids = rng.sample(range(1, 100), n)
    candidates, count, diversity = rng.randint(1, 8), rng.randint(1, 4), rng.choice([0.0, 0.3, 0.7, 1.0])
    chosen = medoids(ids, np.array(vectors), np.array(centroid), candidates, count, diversity)
    assert [c["chunk_id"] for c in chosen] == naive_medoids(ids, vectors, centroid, candidates, count, diversity)
    assert len(chosen) == min(n, candidates, count)


def test_a_repeated_chunk_is_passed_over_for_a_different_one_and_ties_go_to_the_lower_id() -> None:
    vectors = np.array([[1.0, 0.0], [1.0, 0.0], [0.6, 0.8]])
    plain = medoids([4, 2, 9], vectors, np.array([1.0, 0.1]), 3, 2, 0.0)
    diverse = medoids([4, 2, 9], vectors, np.array([1.0, 0.1]), 3, 2, 0.5)
    assert [c["chunk_id"] for c in plain] == [2, 4]  # nearest first; the twin ties by id
    assert [c["chunk_id"] for c in diverse] == [2, 9]


def test_copies_of_the_nearest_chunk_never_fill_the_candidate_window() -> None:
    """A community passes its members' representative chunks, so one chunk can come many times (06 §7.3)."""
    vectors = np.array([[1.0, 0.0]] * 20 + [[0.9, 0.1], [0.8, 0.2], [0.7, 0.3]])
    chosen = medoids([7] * 20 + [3, 5, 9], vectors, np.array([1.0, 0.0]), 3, 3, 0.0)
    assert [c["chunk_id"] for c in chosen] == [7, 3, 5]


def test_a_chunk_listed_twice_counts_once_a_zero_vector_has_cosine_0_and_no_chunks_give_none() -> None:
    vectors = np.array([[1.0, 0.0], [1.0, 0.0], [0.0, 0.0], [0.6, 0.8]])
    chosen = medoids([7, 7, 3, 9], vectors, np.array([1.0, 0.1]), 4, 4, 0.3)
    assert [(c["chunk_id"], round(c["cosine"], 3)) for c in chosen] == [(7, 0.995), (9, 0.677), (3, 0.0)]
    assert [c["cosine"] for c in medoids([1], np.array([[1.0, 0.0]]), np.zeros(2), 1, 1, 0.3)] == [0.0]
    assert medoids([], np.empty((0, 2)), np.array([1.0, 0.0]), 20, 3, 0.3) == []


def test_a_member_s_hash_is_fixed_signed_and_64_bits() -> None:
    assert member_hash(1) == HASH_OF_1  # the same in every process and version
    hashes = [member_hash(m) for m in range(10_000)]
    assert len(set(hashes)) == len(hashes) and all(-(2**63) <= h < 2**63 for h in hashes)
    assert min(hashes) < 0 < max(hashes)  # signed, as `bigint` holds it


def test_a_sketch_is_the_smallest_hashes_ascending_and_exact_below_its_size() -> None:
    assert sketch([3, 1, 2, 1], 128) == sorted({member_hash(m) for m in (1, 2, 3)})
    assert sketch(range(1000), 128) == sorted(member_hash(m) for m in range(1000))[:128]
    assert similarity(sketch([1, 2, 3], 128), sketch([2, 3, 4], 128), 128) == 0.5
    assert similarity([1, 2, 3], [1, 4, 5], 3) == 1 / 3  # of the union's 3 smallest, 2 and 3 are not in the second
    assert similarity([], [], 128) == 1.0 and similarity(sketch([1], 128), [], 128) == 0.0


PAIRS = [(range(0, 600), range(400, 1000)), (range(0, 200), range(0, 600)), (range(0, 1000), range(0, 10_000))]


@pytest.mark.parametrize(("a", "b"), PAIRS)
def test_the_estimate_is_the_share_of_the_union_s_smallest_hashes_in_both_sets(a: range, b: range) -> None:
    whole_a, whole_b = {member_hash(m) for m in a}, {member_hash(m) for m in b}
    smallest = sorted(whole_a | whole_b)[:128]  # from the whole sets, not the sketches
    exact = sum(h in whole_a and h in whole_b for h in smallest) / 128
    assert similarity(sketch(a, 128), sketch(b, 128), 128) == exact  # a subset of another size included
    truth = len(set(a) & set(b)) / len(set(a) | set(b))
    assert abs(exact - truth) <= 3 * math.sqrt(truth * (1 - truth) / 128)


@pytest.mark.parametrize("members", [300, 2_000, 10_000])
@pytest.mark.parametrize("jaccard", [0.1, 0.5, 0.9])
def test_the_estimate_is_within_three_standard_errors_of_the_exact_similarity(members: int, jaccard: float) -> None:
    shared = round(2 * members * jaccard / (1 + jaccard))  # |A ∩ B| for |A| = |B| = members
    a, b = range(members), range(members - shared, 2 * members - shared)
    exact = shared / (2 * members - shared)
    estimate = similarity(sketch(a, 128), sketch(b, 128), 128)
    assert abs(estimate - exact) <= 3 * math.sqrt(exact * (1 - exact) / 128)
