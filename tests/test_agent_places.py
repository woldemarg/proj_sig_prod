"""Whether the map can place a question (tools/agent/places.py), over a map of three communities without a service."""

import hashlib
import json
from collections import Counter
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import places
import pytest
from navigationtest import written
from places import (
    Asked,
    Json,
    Placed,
    Row,
    accepted,
    lifelong,
    of_papers,
    off_the_ceiling,
    planted,
    printed,
    room,
    rows,
    rules,
    share,
)

HOLDS = {"community:1": range(5), "community:2": range(5, 7), "community:3": range(7, 10)}  # of ten passages
NEAR = (5, 6, 7, 0)  # nearest to whatever is asked
WORDS, WORDED = (9,), {"mode": "lexical"}  # found by its words alone
OVERLAP = (range(6), range(5), range(5, 9))  # the passages of three nodes, the second within the first


class Map(Placed):
    """A map of one domain, whose tools answer from the tables above, two passages a page. `cut` is a call of `map`
    whose answer is not whole."""

    cut: Json | None = None

    def asked(self, name: str, **given: Any) -> Json:
        if name == "map":
            nodes = [{"ref": one} for one in (HOLDS if "parent" in given else ("community:9",))]
            return {"nodes": nodes} | ({"truncated": True} if given == self.cut else {})
        if name == "find_nodes":
            found = ("community:3", "community:2", "community:1") if given["level"] else ("community:2",)
            return {"nodes": [{"ref": one} for one in found[: given["limit"]]]}
        if name == "search":
            assert given["k"] == places.NEAREST
            return {"results": [{"ref": f"chunk:{one}"} for one in (WORDS if given.get("mode") == "lexical" else NEAR)]}
        [asked] = (one["in"] for one in given["scope"]["all"])
        if given["by"] == "community":
            assert (given["level"], given["order"]) == (1, "chunks")
            count = {node: sum(f"chunk:{one}" in asked for one in of) for node, of in HOLDS.items()}
            led = sorted((node for node in count if count[node]), key=lambda node: (-count[node], node))
            return {"items": [{"ref": node} for node in led[: given["limit"]]]}
        held, at = HOLDS[asked[0]], int(given.get("cursor", 0))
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


def test_a_passage_that_lies_in_several_nodes_is_counted_in_one(placed: Map) -> None:
    placed.held = {f"community:{node}": {f"chunk:{one}" for one in of} for node, of in enumerate(OVERLAP)}
    of = placed.holding(chunks(*range(10)), [*placed.held])
    assert of == {"community:0": Fraction(3, 5), "community:2": Fraction(3, 10)}  # and not the first and the second
    placed.most = 9
    of = placed.holding(chunks(*range(10)), [*placed.held])
    assert [*of.values()] == [Fraction(3, 5), Fraction(3, 10)]  # the others would add nothing
    assert placed.holding(chunks(11, 12), [*placed.held]) == {}
    placed.most = 1
    assert [*placed.holding(chunks(*range(10)), [*placed.held])] == ["community:0"]
    placed.held["community:8"] = placed.held["community:2"]
    assert [*placed.holding(chunks(6), ["community:8", "community:2"])] == ["community:8"]  # the first of a tie


@pytest.mark.parametrize("name", ["search", "find_nodes"])
@pytest.mark.parametrize(
    ("given", "mode", "read"), [({}, "dense", True), ({}, "lexical", False), (WORDED, "lexical", True)]
)
def test_a_question_that_was_not_embedded_is_not_read(
    name: str, given: Json, mode: str, read: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = SimpleNamespace(error=None, content=json.dumps({"mode_used": mode}))
    monkeypatch.setattr(places.catalogue, "run", lambda *_: result)
    placed = Placed(httpx.Client(), "corpus", 2)
    if read:
        assert placed.asked(name, **given) == {"mode_used": mode}
    else:
        with pytest.raises(SystemExit, match="answered by words alone"):
            placed.asked(name, **given)


def test_a_sentence_is_held_by_any_of_the_references_that_give_it() -> None:
    assert share([{"chunk:1", "document:8"}, {"chunk:2"}], {"chunk:1", "chunk:3"}) == Fraction(1, 2)


def test_each_way_is_told_with_what_its_nodes_hold_of_the_corpus(placed: Map) -> None:
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(0, 7, 8, 9, 99))])
    half, most = Fraction(1, 2), Fraction(4, 5)
    assert row.ways == {
        "ranked": (Fraction(3, 5), half),
        "passages": (Fraction(1, 5), Fraction(7, 10)),
        "largest": (most, most),
        "topics": (0, Fraction(1, 5)),
        "oracle": (most, most),
    }
    # in the oracle's nodes, there are two of them; outside; and of the five the nearest hold two and the words one
    assert row.first == [Fraction(3, 5), Fraction(1, 5), 0]
    assert (row.outside, row.without) == (Fraction(1, 5), Fraction(3, 5))
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(5, 99))])
    assert row.ways["oracle"] == (half, Fraction(1, 5)) and row[1:] == ([half, 0, 0], half, half)


def test_what_a_fourth_place_holds_is_not_outside(placed: Map, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(HOLDS, "community:4", range(10, 11))
    placed.most = 4
    [row] = rows(placed, [Asked(("k", "en"), True, "What is told?", chunks(0, 5, 7, 10, 99))])
    assert [*row.first, row.outside] == [Fraction(1, 5)] * 4


def row(ranked: Any, passages: Any, largest: Any, oracle: Any = (0.8, 0.2)) -> Row:
    """Of each way what its nodes hold of a question, and of the corpus if it is not a fifth."""
    ways = dict(zip(places.WAYS, (ranked, passages, largest, 1, oracle), strict=True))
    pairs = {way: of if isinstance(of, tuple) else (of, 0.2) for way, of in ways.items()}
    *first, outside, without = (Fraction(one, 10) for one in (5, 2, 1, 0, 4))
    return Row({way: (Fraction(str(a)), Fraction(str(b))) for way, (a, b) in pairs.items()}, first, outside, without)


@pytest.mark.parametrize(
    ("oracle", "holds"), [((0.5, 0.25), True), ((0.49, 0.1), False), ((0.9, 0.46), False), ((0, 0), False)]
)
def test_the_map_has_places_where_the_best_nodes_hold_half_and_twice_their_share(oracle: Any, holds: bool) -> None:
    judged = [row(0, 0, 0, oracle)] * 2 + [row(0, 0, 0, (0, 0.5))]
    assert rules(judged)[0][:2] == ("S0a", holds)


def test_it_is_the_median_question_that_holds_twice_its_share_of_the_corpus() -> None:
    judged = [row(0, 0, 0, of) for of in ((0.5, 0.1), (0.6, 0.4), (0.9, 0.5))]  # 5, 1.5 and 1.8 times; medians: 1.5
    assert rules(judged)[0] == ("S0a", False, "oracle 0.60, 1.8 times the corpus's")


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
    each = "| 1 | 0.60 (0.20, 3.0) | 0.60 (0.20, 3.0) | 0.10 (0.20, 0.5) | 1.00 (0.20, 5.0) | 0.80 (0.20, 4.0) |"
    assert each in told and "| 5 | 0.60 (0.20, 3.0)" in told and "| 6 | " not in told  # each that is read
    assert not printed([read] * 5, [row(0.6, 0.6, 0.1, (0.4, 0.2))] * 5)  # the map has none, and yet they are found
    assert not printed([read] * 5, [row(0, 0, 0.1)] * 5)


def test_a_question_that_the_largest_nodes_hold_as_the_best_do_is_at_the_ceiling() -> None:
    low, high = row(0.6, 0.6, 0.1), row(0.6, 0.6, 0.75)  # the best nodes hold 0.8 of each
    near = row(0.6, 0.6, 0.74)
    assert off_the_ceiling([low, high, near, high]) == [low, near]


def test_the_ceiling_is_told_with_the_way_that_beats_the_largest_nodes_below_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    asked = Asked(("one", "en"), True, "A?", chunks(1))
    printed([asked] * 6, [row(0.6, 0.6, 0.8)] * 2 + [row(0.6, 0.1, 0.2)] * 4)
    told = capsys.readouterr().out
    assert "2 of the 6 questions stand at the ceiling" in told
    assert "ranked is above them on 4 of the 4 below it that differ (p 0.062)" in told
    assert "passages is above them on 0 of the 4 below it that differ (p 1.000)" in told


@pytest.mark.parametrize(
    ("held", "without", "most", "leaves"),
    [
        (0.7, 0.45, 0.5, True),
        (0.69, 0.45, 0.5, False),
        (0.8, 0.51, 0.5, False),
        (0.8, 0.51, 0.65, True),
        (0.8, 0.5, 0.5, True),
    ],
)
def test_the_map_has_room_by_what_is_found_without_it(held: float, without: float, most: float, leaves: bool) -> None:
    some = [shaped(held, 0.1, 0, without)] * 3
    assert room(some, "passages", most) == ("room", leaves, f"{held:.2f}, without {without:.2f}")


@pytest.mark.parametrize("held", [True, False])
@pytest.mark.parametrize("of", ["lifelong", "planted"])
def test_the_program_ends_with_0_where_both_rules_hold(of: str, held: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = [Asked(("one", "en"), True, "A?", chunks(1))] * 5
    monkeypatch.setattr(places, "current", lambda url, corpus: [("chunk:1", f"{url} {corpus}")])
    monkeypatch.setattr(places, "lifelong", lambda at, served: asked if served == [("chunk:1", "url c")] else [])
    monkeypatch.setattr(places, "told", lambda name: {"questions": name})
    monkeypatch.setattr(places, "planted", lambda truth, at: asked if truth["questions"] == "planted" else [])
    monkeypatch.setattr(places, "rows", lambda placed, _: [row(0.6, 0.6, 0.1 if held else 0.6)] * (placed.most - 2))
    for name in ("IG_API_URL", "IG_API_TOKEN", "IG_ADMIN_DATABASE_URL"):
        monkeypatch.setenv(name, "url" if "DATABASE" in name else "http://a")
    assert places.main(of, "c", "folder", "7") == (not held)


def shaped(passages: Any, largest: Any, outside: float, without: float) -> Row:
    of = row(0, passages, largest)
    return of._replace(outside=Fraction(str(outside)), without=Fraction(str(without)))


@pytest.mark.parametrize(
    ("chunks", "sentences", "read"),
    [
        (shaped(0.6, 0.1, 0.25, 0), shaped(0.7, 0.1, 0, 0.45), (True, True, True)),
        (shaped(0.6, 0.1, 0.25, 0), shaped(0.7, 0.1, 0, 0.46), (True, True, False)),  # less than a quarter more
        (shaped(0.6, 0.1, 0.25, 0), shaped(0.9, 0.1, 0, 0.51), (True, True, False)),  # half is found without the map
        (shaped(0.6, 0.1, 0.4, 0), shaped(0.7, 0.1, 0, 0.45), (True, True, True)),
        (shaped(0.6, 0.1, 0.41, 0), shaped(0.7, 0.1, 0, 0.45), (False, True, True)),  # more scattered than a real one
        (shaped(0.6, 0.1, 0.19, 0), shaped(0.7, 0.1, 0, 0.45), (False, True, True)),
        (shaped(0.4, 0.1, 0.25, 0), shaped(0.7, 0.1, 0, 0.45), (False, True, True)),
        (shaped(0.6, 0.6, 0.25, 0), shaped(0.7, 0.7, 0, 0.45), (False, True, True)),  # above the largest on none
        (shaped(0.6, 0.1, 0.25, 0), shaped(0.49, 0.1, 0, 0.2), (True, False, True)),
    ],
)
def test_a_corpus_is_accepted_by_its_shape_by_its_sentences_and_by_the_room_that_it_leaves(
    monkeypatch: pytest.MonkeyPatch, chunks: Row, sentences: Row, read: tuple[bool, ...]
) -> None:
    monkeypatch.setitem(places.DESIGN, "places", {"primer": "passages", "outside": 0.3, "outside_by": 0.1})
    held = accepted([chunks] * 5, [sentences] * 5)
    assert tuple(holds for _, holds, _ in held) == read
    assert [name for name, _, _ in held] == ["S0b, of its papers' chunks", "its sentences", "room"]


def test_a_corpus_is_accepted_by_the_way_that_was_chosen_on_the_real_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(places.DESIGN, "places", {"primer": "passages", "outside": 0.3, "outside_by": 0.1})
    ways = {"ranked": (Fraction(9, 10), Fraction(1, 5))}
    [chunks, sentences] = [
        one._replace(ways=one.ways | ways) for one in (shaped(0.4, 0.1, 0.3, 0), shaped(0.4, 0.1, 0, 0.1))
    ]
    assert [holds for _, holds, _ in accepted([chunks] * 5, [sentences] * 5)] == [False, False, True]


@pytest.mark.parametrize("left", [True, False])
def test_a_corpus_with_places_is_read_by_its_papers_and_by_its_sentences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], left: bool
) -> None:
    sweep = {"family": "sweep", "by": "subject", "language": "en", "question": "A?", "items": [{"facts": ["f1"]}]}
    truth = {"questions": [sweep] * 5, "facts": {"f1": {"document": "d1"}}, "papers": {}}
    (tmp_path / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    (tmp_path / "where.json").write_text('{"f1": ["chunk:5"]}', encoding="utf-8")
    design = {"primer": "passages", "outside": 0.3, "outside_by": 0.1, "without": 0.65}
    monkeypatch.setitem(places.DESIGN, "places", design)
    for name, value in (("IG_ADMIN_DATABASE_URL", "u"), ("IG_API_URL", "http://a"), ("IG_API_TOKEN", "t")):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(places, "current", lambda url, corpus: [("chunk:1", "d1"), ("chunk:2", "d1")])
    chunks, sentences = shaped(0.6, 0.1, 0.25, 0), shaped(0.7, 0.1, 0, 0.45 if left else 0.46)
    monkeypatch.setattr(
        places, "rows", lambda _, asked: [chunks if len(one.facts) == 2 else sentences for one in asked]
    )
    assert places.main(str(tmp_path), "c", str(tmp_path)) == (0 if left else 1)
    told = capsys.readouterr().out
    assert "| its papers' chunks | en | 5 |" in told and "| sweep of no name | en | 5 |" in told
    assert f"| room | {'yes' if left else 'NO'} |" in told
    assert f"by D6 of the plan: room, {'yes (0.70, without 0.45' if left else 'NO (0.70, without 0.46'})" in told


def test_the_chunks_of_the_papers_of_a_subject_bear_on_it() -> None:
    subject = {"family": "sweep", "by": "subject", "language": "uk", "question": "Які?"}
    subject |= {"items": [{"facts": ["f1"]}, {"facts": ["f1", "f2"]}]}
    questions = [subject, subject | {"by": "type"}, subject | {"family": "profile", "by": "plain"}]
    facts = {"f1": {"document": "d1"}, "f2": {"document": "d2"}, "f3": {"document": "d3"}}
    truth = {"questions": questions, "facts": facts}
    served = [("chunk:1", "d1"), ("chunk:2", "d2"), ("chunk:3", "d3"), ("chunk:4", "d1")]
    assert of_papers(truth, served) == [Asked(("its papers' chunks", "uk"), True, "Які?", chunks(1, 4, 2))]


def test_what_was_planted_for_a_question_bears_on_it(tmp_path: Path) -> None:
    named = {"family": "sweep", "by": "type", "language": "en", "question": "Which?", "items": [{"facts": ["f1"]}]}
    subject = named | {"by": "subject", "language": "uk", "items": [{"facts": ["f1"]}, {"facts": ["f1", "f2"]}]}
    overview = {"family": "overview", "language": "en", "question": "What?", "items": [{"facts": []}]}
    (tmp_path / "where.json").write_text('{"f1": ["chunk:5"], "f2": ["chunk:9", "chunk:8"]}', encoding="utf-8")
    f1, f2 = {"chunk:5"}, {"chunk:9", "chunk:8"}
    assert planted({"questions": [named, subject, overview]}, tmp_path) == [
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
        Asked(("one rubric", ""), True, "Which?", chunks(1, 4, 5)),
        Asked(("several rubrics", ""), True, "Які?", chunks(1, 4, 5, 2)),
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
