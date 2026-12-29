"""Whether the map can place a question (tools/agent/places.py), over a map of three communities without a service."""

import hashlib
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any

import httpx
import places
import pytest
from navigationtest import written
from places import Asked, Json, Placed, Row, lifelong, planted, printed, rows, rules, share

HOLDS = {"community:1": range(5), "community:2": range(5, 7), "community:3": range(7, 10)}  # of ten passages
NEAR = (5, 6, 7, 0)  # nearest to whatever is asked
WORDS = (9,)  # found by its words alone


class Map(Placed):
    """A map of one domain, whose tools answer from the tables above, two passages a page. `cut` is a call of `map`
    whose answer is not whole."""

    cut: Json | None = None

    def asked(self, name: str, **given: Any) -> Json:
        if name == "map":
            nodes = [{"ref": one} for one in (HOLDS if "parent" in given else ("community:9",))]
            return {"nodes": nodes} | ({"truncated": True} if given == self.cut else {})
        if name == "find_nodes":
            return {"nodes": [{"ref": "community:3" if given["level"] else "community:2"}][: given["limit"]]}
        if name == "search":
            assert given["k"] == places.NEAREST
            return {"results": [{"ref": f"chunk:{one}"} for one in (WORDS if given.get("mode") == "lexical" else NEAR)]}
        ((node,),) = (one["in"] for one in given["scope"]["all"])
        held, at = HOLDS[node], int(given.get("cursor", 0))
        page = {"items": [{"ref": f"chunk:{one}"} for one in held[at : at + 2]]}
        return page | ({"next_cursor": str(at + 2)} if at + 2 < len(held) else {})


@pytest.fixture
def placed() -> Map:
    return Map(httpx.Client(), "corpus", 2)


def chunks(*numbers: int) -> places.Facts:
    return [{f"chunk:{one}"} for one in numbers]


def test_a_node_is_read_to_its_last_page_and_the_largest_stand_first(placed: Map) -> None:
    assert placed.chunks("community:1") == {f"chunk:{one}" for one in range(5)}
    assert placed.largest() == ["community:1", "community:3", "community:2"]


@pytest.mark.parametrize("cut", [{}, {"parent": "community:9"}])
def test_a_map_that_was_cut_is_not_read_as_a_whole_one(placed: Map, cut: Json) -> None:
    placed.cut = cut
    with pytest.raises(SystemExit, match="a level was cut"):
        placed.largest()


def test_the_nodes_that_hold_the_most_lead_and_of_two_the_larger(placed: Map) -> None:
    assert placed.holding(chunks(*NEAR), placed.largest()) == ["community:2", "community:1"]
    placed.held["community:1"] = {"chunk:1"}  # none of them, so there is one node less to lead
    assert placed.holding(chunks(*NEAR), ["community:1", "community:2"]) == ["community:2"]


def test_a_sentence_is_held_by_any_of_the_references_that_give_it() -> None:
    assert share([{"chunk:1", "document:8"}, {"chunk:2"}], {"chunk:1", "chunk:3"}) == Fraction(1, 2)


def test_each_way_is_told_with_what_its_nodes_hold_of_the_corpus(placed: Map) -> None:
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(0, 7, 8, 9, 99))])
    half, most = Fraction(1, 2), Fraction(4, 5)
    assert row.ways == {
        "ranked": (Fraction(3, 5), Fraction(3, 10)),
        "passages": (Fraction(1, 5), Fraction(7, 10)),
        "largest": (most, most),
        "topics": (0, Fraction(1, 5)),
        "oracle": (most, most),
    }
    # in the oracle's nodes, there are two of them; outside; and of the five the nearest hold two and the words one
    assert row.shape == [Fraction(3, 5), Fraction(1, 5), 0, Fraction(1, 5), Fraction(3, 5)]
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(5, 99))])
    assert row.ways["oracle"] == (half, Fraction(1, 5)) and row.shape == [half, 0, 0, half, half]


def test_what_a_fourth_place_holds_is_not_outside(placed: Map, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(HOLDS, "community:4", range(10, 11))
    placed.most = 4
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(0, 5, 7, 10, 99))])
    assert row.shape[:4] == [Fraction(1, 5)] * 4


def row(ranked: Any, passages: Any, largest: Any, oracle: Any = (0.8, 0.2)) -> Row:
    """Of each way what its nodes hold of a question, and of the corpus if it is not a fifth."""
    ways = dict(zip(places.WAYS, (ranked, passages, largest, 1, oracle), strict=True))
    pairs = {way: of if isinstance(of, tuple) else (of, 0.2) for way, of in ways.items()}
    shape = [Fraction(one, 10) for one in (5, 2, 1, 0, 4)]
    return Row({way: (Fraction(str(a)), Fraction(str(b))) for way, (a, b) in pairs.items()}, shape)


@pytest.mark.parametrize(
    ("oracle", "holds"), [((0.5, 0.25), True), ((0.49, 0.1), False), ((0.9, 0.46), False), ((0, 0), False)]
)
def test_the_map_has_places_where_the_best_nodes_hold_half_and_twice_their_share(oracle: Any, holds: bool) -> None:
    judged = [row(0, 0, 0, oracle)] * 2 + [row(0, 0, 0, (0, 0.5))]
    assert rules(judged)[0][:2] == ("S0a", holds)


@pytest.mark.parametrize(
    ("judged", "primer"),
    [
        ([row(0.6, 0.7, 0.1)] * 5, "passages"),  # of two that hold, the one that holds more
        ([row(0.7, 0.6, 0.1)] * 5, "ranked"),
        ([row(0.6, 0.4, 0.1)] * 5, "ranked"),
        ([row(0.6, (0.9, 0.46), 0.1)] * 5, "ranked"),  # as much of anything
        ([row(0.4, 0.4, 0.1)] * 5, "none"),
        ([row(0.6, 0.6, 0.1)] * 4, "none"),  # 4 of 4 is chance: 0.0625
        ([row(0.6, 0.6, 0.6)] * 9 + [row(0.6, 0.6, 0.1)] * 4, "none"),  # where they tie, nothing is told
        ([row(0.6, 0.6, 0.7)] * 5 + [row(0.6, 0.6, 0.1)] * 13, "ranked"),  # 13 of 18: 0.048
        ([row(0.6, 0.6, 0.7)] * 6 + [row(0.6, 0.6, 0.1)] * 12, "none"),
    ],
)
def test_the_tools_find_the_places_by_a_way_that_beats_the_largest_nodes(judged: list[Row], primer: str) -> None:
    name, holds, said = rules(judged)[1]
    assert (name, holds) == ("S0b", primer != "none") and said.endswith(f"the primer: {primer}")


def test_both_rules_are_asked_for_and_of_the_judged_questions_alone(capsys: pytest.CaptureFixture[str]) -> None:
    read, beside = Asked(("one", "en"), True, "A?", chunks(1)), Asked(("two", "uk"), False, "B?", chunks(1))
    good, bad = row(0.6, 0.6, 0.1), row(0, 0, 1, (0, 1))
    assert printed([read] * 5 + [beside] * 9, [good] * 5 + [bad] * 9)
    told = capsys.readouterr().out
    assert "| one | en | 5 | 0.60 | 0.20 |" in told and "| two | uk | 9 | 0.00 |" in told
    assert "| those that the rules read |  | 5 | 0.60 |" in told and "| all, the mean |  | 14 | 0.21 |" in told
    assert "| one | en | 5 | 0.50 | 0.20 | 0.10 | 0.00 | 0.40 |" in told and "A?" not in told
    assert not printed([read] * 5, [row(0.6, 0.6, 0.1, (0.4, 0.2))] * 5)  # the map has none, and yet they are found
    assert not printed([read] * 5, [row(0, 0, 0.1)] * 5)


def test_what_was_planted_for_a_question_bears_on_it(tmp_path: Path) -> None:
    named = {"family": "sweep", "by": "type", "language": "en", "question": "Which?", "items": [{"facts": ["f1"]}]}
    subject = named | {"by": "subject", "language": "uk", "items": [{"facts": ["f1"]}, {"facts": ["f1", "f2"]}]}
    overview = {"family": "overview", "language": "en", "question": "What?", "items": [{"facts": []}]}
    (tmp_path / "truth.json").write_text(json.dumps({"questions": [named, subject, overview]}), encoding="utf-8")
    (tmp_path / "where.json").write_text('{"f1": ["chunk:5"], "f2": ["chunk:9", "chunk:8"]}', encoding="utf-8")
    f1, f2 = {"chunk:5"}, {"chunk:9", "chunk:8"}
    assert planted(str(tmp_path), tmp_path) == [
        Asked(("sweep", "en"), False, "Which?", [f1]),
        Asked(("sweep of no name", "uk"), True, "Which?", [f1, f2]),
    ]


def test_the_chunks_of_the_documents_of_its_rubrics_bear_on_a_question(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = {"place-1": "Which?", "place-2": "Які?"}
    suite = [
        {"id": key, "language": language, "rubrics": rubrics, "sha256": hashlib.sha256(texts[key].encode()).hexdigest()}
        for key, language, rubrics in (("place-1", "en", ["a-1"]), ("place-2", "uk", ["a-1", "b-2"]))
    ]
    documents = [{"id": f"d{n}", "topic": topic} for n, topic in enumerate(("a-1", "b-2", "b-3", "a-1"))]
    monkeypatch.setattr(places, "LIFELONG", tmp_path / "suite.json")
    for name, held in (
        ("suite.json", suite),
        ("questions.json", texts),
        ("manifest.json", {"documents": documents}),
    ):
        (tmp_path / name).write_text(json.dumps(held), encoding="utf-8")
    served = [("chunk:1", "d0"), ("chunk:2", "d1"), ("chunk:3", "d2"), ("chunk:4", "d3"), ("chunk:5", "d0")]
    assert lifelong(tmp_path, served) == [
        Asked(("one rubric", "en"), True, "Which?", chunks(1, 4, 5)),
        Asked(("several rubrics", "uk"), True, "Які?", chunks(1, 4, 5, 2)),
    ]
    (tmp_path / "questions.json").write_text(json.dumps(texts | {"place-2": "Яка?"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="place-2: the text is not the one"):
        lifelong(tmp_path, served)


def test_a_chunk_that_was_retired_or_is_not_sealed_bears_on_nothing(url: str) -> None:
    g = written(url)  # `b1` is retired
    of = {g.a0: "a", g.a1: "a", g.a2: "a", g.b0: "b"}
    assert dict(places.current(url, "c")) == {f"chunk:{one}": name for one, name in of.items()}


def test_the_suite_over_the_lifelong_corpus_holds_codes_and_no_text() -> None:
    suite = json.loads(places.LIFELONG.read_text("utf-8"))
    assert [one["id"] for one in suite] == [f"place-{n}" for n in range(1, 19)]
    assert all(one.keys() == {"id", "language", "rubrics", "sha256"} for one in suite)
    assert Counter(one["language"] for one in suite) == {"en": 9, "uk": 9}
    genres = [sorted({code.split("-")[0] for code in one["rubrics"]}) for one in suite]
    assert genres[:12] == [[genre] for genre in ("g0", "g1", "g2", "g3") for _ in range(3)]
    assert all(len(some) == len(one["rubrics"]) > 1 for some, one in zip(genres[12:], suite[12:], strict=True))
