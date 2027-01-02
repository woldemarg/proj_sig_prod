from typing import Any

import pytest
from extraction import ask, gold, leak, measure, requested, same
from ig_entity import extract

TAGS = ["O", "B-PER", "I-PER", "B-ORG", "I-ORG", "B-LOC", "I-LOC"]


def tags(*names: str) -> list[int]:
    return [TAGS.index(name) for name in names]


def test_token_labels_become_character_spans_of_the_joined_sentence() -> None:
    text, spans = gold(["Ab", "Cd", "ef", "Gh", "Ij", "Kl"], tags("B-PER", "I-PER", "O", "B-LOC", "B-LOC", "I-ORG"))
    assert text == "Ab Cd ef Gh Ij Kl"
    # a B- after a span opens another; an I- of another type, or without its B-, opens one too
    assert spans == {(0, 5, "person"), (9, 11, "location"), (12, 14, "location"), (15, 17, "organization")}


def span(start: int, end: int, label: str, score: float) -> dict[str, object]:
    return {"start": start, "end": end, "label": label, "score": score, "text": ""}


def test_f1_at_each_threshold_counts_exact_spans_of_the_three_labels_only() -> None:
    truth = [{(0, 5, "person"), (9, 11, "location")}, {(0, 2, "organization")}]
    found = [
        [span(0, 5, "person", 0.9), span(9, 11, "location", 0.45), span(12, 14, "date", 0.99)],
        [span(0, 2, "organization", 0.6), span(3, 5, "person", 0.35)],
    ]
    scores = measure(truth, found, [0.3, 0.5, 0.7])
    assert scores["0.3"] == {"precision": 0.75, "recall": 1.0, "f1": pytest.approx(0.8571, abs=1e-4)}
    assert scores["0.5"] == {"precision": 1.0, "recall": pytest.approx(0.6667, abs=1e-4), "f1": 0.8}
    assert scores["0.7"] == {"precision": 1.0, "recall": pytest.approx(0.3333, abs=1e-4), "f1": 0.5}
    assert measure([set()], [[]], [0.5])["0.5"] == {"precision": 0.0, "recall": 0.0, "f1": 0.0}


def test_a_threshold_s_own_spans_are_the_lowest_s_filtered_except_at_the_boundary() -> None:
    low = [span(0, 2, "person", 0.8), span(3, 5, "date", 0.4), span(6, 8, "location", 0.5004)]
    at_half = [span(0, 2, "person", 0.8)]  # the third's score moved under 0.5 in this request
    found = same([low], {0.5: [at_half]}, boundary=0.001)
    assert found["0.5"] == {"texts": 1, "equal": 0, "spans_apart": 1, "beyond_boundary": 0, "refused": 0}
    low = [span(0, 2, "person", 0.8), span(3, 5, "date", 0.4), span(6, 8, "location", 0.7)]
    found = same([low], {0.5: [[span(0, 2, "person", 0.8), span(3, 5, "date", 0.6)]]}, boundary=0.001)
    assert found["0.5"]["beyond_boundary"] == 2  # a span the filter lacks, and one it keeps that the request did not
    found = same([low, low], {0.7: [None, [span(0, 2, "person", 0.8), span(6, 8, "location", 0.7)]]}, boundary=0.001)
    assert found["0.7"] == {"texts": 2, "equal": 1, "spans_apart": 0, "beyond_boundary": 0, "refused": 1}


def test_a_label_left_out_leaks_where_its_spans_return_under_another_and_moves_the_others() -> None:
    full = [
        [span(0, 4, "date", 0.9), span(10, 14, "person", 0.8), span(20, 24, "date", 0.7)],
        [span(0, 6, "date", 0.6), span(8, 12, "location", 0.9)],
    ]
    without = [
        [span(0, 9, "event", 0.6), span(10, 14, "person", 0.8)],  # one date span returns, overlapping, as an event
        [span(8, 12, "organization", 0.7), span(30, 33, "product", 0.5)],  # another span moved, one is new
    ]
    found = leak(full, without, "date", {"returned": 0.5, "changed": 0.5})
    assert found == {"texts": 2, "spans": 3, "returned": 0.3333, "others": 2, "changed": 1.5, "passed": False}
    assert leak(full, [None, without[1]], "date", {"returned": 0.5, "changed": 2})["texts"] == 1  # a refusal
    assert leak([None, full[1]], without, "date", {"returned": 0.5, "changed": 2})["texts"] == 1  # either way
    assert leak(full[:1], [[span(10, 14, "person", 0.8)]], "date", {"returned": 0.05, "changed": 0.02})["passed"]
    assert not leak([[]], [[]], "date", {"returned": 0.05, "changed": 0.02})["passed"]  # nothing asked again


def test_the_server_is_asked_as_the_profile_has_the_worker_ask_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_EXTRACTOR_URL", "http://extractor.test")
    monkeypatch.setenv("IG_EXTRACTOR_KEY", "a-key")
    keys: list[str] = []

    def remote(config: dict[str, Any], url: str, in_flight: int, key: str) -> extract.Predict:
        keys.append(key)
        return extract.stub

    monkeypatch.setattr(extract, "Remote", remote)
    found = {"text": "Fund «Ab Cd»", "label": "organization", "score": 1.0, "start": 3, "end": 15}
    assert ask(["та Fund «Ab Cd»."], 0.5, ["organization"]) == ([[found]], 0)
    assert keys == ["a-key"]


def test_stage_3a_asks_the_label_last_and_without_it_whether_the_profile_names_it_or_not() -> None:
    seven = ["person", "organization", "location", "event", "creative work", "product", "date"]  # the reference's
    six = seven[:-1]  # PL-127's profile: #282's two requests are asked again
    assert requested(seven, "date") == requested(six, "date") == (seven, six)
