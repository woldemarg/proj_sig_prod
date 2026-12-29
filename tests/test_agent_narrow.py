"""The bench of narrow subjects (tools/agent/narrow.py): how it joins the parts of a passage's score, what it takes for
candidates, how it counts a node, and what its rules read. No service and no model."""

import json
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import httpx
import narrow
import numpy as np
import places
import pytest
from ig_common.worker import JobFailed
from ig_navigation.search import Hit
from narrow import FAR, Bench, Fact, Parts, Way, fused, near, nearest, noded, planted, shares, taken, verdict
from places import Row

NONE = np.zeros(0)


def parts(dense: list[float], words: list[float], window: list[float]) -> Parts:
    return Parts(*(np.array(one) for one in (dense, words, window)))


def score(way: str, of: Parts, n: int = 9) -> list[float | None]:
    pool, values = fused(Way.read(way), of, n)
    return [round(float(values[one]), 4) if one in pool else None for one in range(len(of.dense))]


def test_a_way_is_read_as_it_is_written() -> None:
    assert Way.read("passage:0.1") == Way("passage", 0.1, "", 0, 1024, False)
    assert Way.read("max:0.3@3.2+5/512") == Way("max", 0.3, "3.2", 5, 512, False)
    assert Way.read("max:0.3@3.2*").reworded
    for wrong in ("max:0.3", "passage:0.1@1.1", "sum:1@1.1", "max@1.1"):  # windows where the fusion has them, alone
        with pytest.raises(SystemExit):
            Way.read(wrong)


OF = parts([0.6, 0.2, 0.5], [0.0, 1.0, 0.5], [0.1, 0.4, 0.7])


@pytest.mark.parametrize(
    ("way", "found"),
    [
        ("passage:0.3", [0.6, 0.5, 0.65]),
        ("window:0", [0.1, 0.4, 0.7]),
        ("max:0.1", [0.6, 0.5, 0.75]),
        ("kept:1", [0.6, 0.5, 0.7]),  # the words help the passage alone
        ("kept:1.2", [0.6, 0.5, 0.84]),
    ],
)
def test_the_parts_of_a_score_are_joined(way: str, found: list[float | None]) -> None:
    assert score(way if way.startswith("passage") else f"{way}@1.1", OF) == found


def test_places_alone_are_joined_so_that_the_first_of_every_list_has_one() -> None:
    first, second, third = 1, 61 / 62, 61 / 63
    by_list = [(first, 0, third), (third, first, second), (second, second, first)]  # the passage, the words, the window
    assert score("ranks:0@1.1", OF) == [round(sum(of) / 3, 4) for of in by_list]


def test_the_pool_is_the_best_of_each_list_with_every_part_of_each() -> None:
    of = parts([0.9, 0.1, 0.2, 0.3], [0, 0.5, 1, 0], [0.1, 0.2, 0.3, 0.8])
    assert score("max:0.1@1.1", of, 1) == [0.9, None, 0.4, 0.8]
    assert score("passage:0.1", of, 1) == [0.9, None, 0.3, None]  # without windows they bring nothing in
    nothing = of._replace(words=np.zeros(4))
    assert score("passage:0.1", nothing, 1) == [0.9, None, None, None]  # a word that is nowhere has no list


def test_of_a_tie_the_first_passage_stands_first() -> None:
    assert nearest(np.array([0.5, 0.7, 0.7, 0.5]), 3).tolist() == [1, 2, 0]


def test_a_passage_has_its_best_window() -> None:
    vectors = np.array([[1, 0], [0, 1], [0.6, 0.8], [0, -1]], dtype=np.float32)
    owner = np.array([0, 0, 2, 2])  # the second passage has none
    assert near(vectors, owner, 3, np.array([0.0, 1.0]), 0).tolist() == [1, -1, pytest.approx(0.8)]


def test_what_is_nearest_to_the_question_brings_what_is_near_to_it() -> None:
    side = [np.sqrt(1 - 0.8**2), 0.8]
    vectors = np.array([side, [-1, 0], [1, 0]], dtype=np.float32)
    alone = near(vectors, np.arange(3), 3, np.array([0.0, 1.0]), 0)
    led = near(vectors, np.arange(3), 3, np.array([0.0, 1.0]), 1)
    assert alone.tolist() == pytest.approx([0.8, 0, 0])
    assert led[0] == pytest.approx(0.8) and led[2] > 0 and led[1] == 0  # the best as near as it was, nothing further


@pytest.mark.parametrize(
    ("kind", "found"),
    [
        ("count", [4, 3, 0]),
        ("share", [0.04, 0.3, 0]),
        # of ten taken from two hundred: 5, 0.5 and 4.5 are what chance gives
        ("surprise", [(4 - 5) / 2.5**0.5, (3 - 0.5) / 0.475**0.5, -4.5 / 2.475**0.5]),
    ],
)
def test_a_node_is_counted_by_what_it_holds_of_the_pool(kind: str, found: list[float]) -> None:
    got = taken(kind, np.array([4, 3, 0]), np.array([100, 10, 90]), 10, 200)
    assert got.tolist() == pytest.approx(found)


def test_a_node_that_holds_the_whole_corpus_surprises_by_nothing() -> None:
    assert taken("surprise", np.array([10]), np.array([200]), 10, 200).tolist() == [0]


def test_the_nodes_lead_that_the_pool_lies_in() -> None:
    held = {"community:1": np.array([0, 1, 2, 3]), "community:2": np.array([4, 5]), "community:3": np.array([3, 6])}
    assert noded(held, np.array([3, 4, 5]), "count", 9) == ["community:2", "community:1", "community:3"]
    assert noded(held, np.array([3, 4, 5]), "share", 9) == ["community:2", "community:3", "community:1"]
    assert noded(held, np.array([4]), "count", 9) == ["community:2"]  # one that holds none of it does not lead


def test_several_lists_are_taken_from_in_turn() -> None:
    assert narrow.in_turn([[1, 2, 3], [2, 4], [1, 5, 6]]) == [1, 2, 4, 5, 3, 6]


def test_a_planted_sentence_stands_where_its_first_passage_does() -> None:
    facts = [Fact(0, ("a",), {3, 5}), Fact(0, ("a", "b"), {4}), Fact(1, ("a",), {9})]
    places = narrow.placed([[5, 4, 3], [1, 2]], facts)
    assert places.tolist() == [1, 2, FAR]
    assert shares(facts, places, "a", (1, 2)) == [Fraction(1, 3), Fraction(2, 3)]
    assert shares(facts, places, "b", (1, 2)) == [0, 1]


TRUTH: dict[str, Any] = {
    "questions": [
        {"id": "s-1", "family": "sweep", "by": "subject", "question": "What of the damp stores?", "items": []},
        {"id": "p-1", "family": "profile", "by": "plain", "question": "Who is N?", "items": []},
        {"id": "o-1", "family": "overview", "by": "corpus", "question": "All?", "items": [{"facts": []}]},
        {"id": "c-1", "family": "comparison", "by": "dated", "question": "How?", "items": []},
    ],
    "facts": {
        "f1": {"document": "d", "start": 0, "end": 21},
        "f2": {"document": "d", "start": 22, "end": 42},
    },
}


def test_a_sentence_is_told_apart_by_whether_it_shares_a_word_with_the_question(tmp_path: Path) -> None:
    truth = json.loads(json.dumps(TRUTH))
    truth["questions"][0]["items"] = [{"facts": ["f1"]}, {"facts": ["f1", "f2"]}]
    truth["questions"][1]["items"] = [{"facts": ["f2"]}]
    documents = [{"external_id": "d", "text": "Dampness came into it. Mould is what came."}]
    (tmp_path / "where.json").write_text('{"f1": ["chunk:7", "document:x"], "f2": ["chunk:8"]}', encoding="utf-8")
    texts, facts = planted(documents, truth, tmp_path, {7: 0, 8: 1})
    assert texts == ["What of the damp stores?", "Who is N?"]
    assert facts == [
        Fact(0, ("subjects", "share no word"), {0}),  # `damp` and `dampness` differ at the fifth letter,
        Fact(0, ("subjects", "share no word"), {1}),  # and `what` asks and tells of nothing
        Fact(1, ("profile", "name a thing"), {1}),
    ]
    documents[0]["text"] = "The stores were left. Mould is what came."
    _, facts = planted(documents, truth, tmp_path, {7: 0, 8: 1})
    assert facts[0].groups == ("subjects", "share a word")


def test_a_way_holds_by_what_it_gains_and_by_what_named_things_lose() -> None:
    now = {"subjects": [0.2, 0.3], "share no word": [0.0, 0.1], "name a thing": [0.8, 0.9], "chain": [0.7, 0.9]}
    now["roster"] = [0.5, 0.5]

    def exact(shares: dict[str, list[float]]) -> dict[str, list[Fraction]]:
        return {group: [Fraction(str(one)) for one in some] for group, some in shares.items()}

    def held(**other: list[float]) -> list[bool]:
        best = {"subjects": [0.32, 0.4], "share no word": [0.1, 0.32], "name a thing": [0.78, 0.9], "chain": [0.65, 0]}
        best["roster"] = [0.6, 0.6]  # what one family gains hides nothing that another loses
        best |= {key.replace("_", " "): of for key, of in other.items()}
        return [holds for _, holds, _ in verdict(exact(now), exact(best))]

    assert held() == [True, True, True, True]
    assert held(subjects=[0.31, 0.9]) == [False, True, True, True]
    assert held(share_no_word=[0.9, 0.31]) == [True, False, True, True]
    assert held(name_a_thing=[0.77, 1]) == [True, True, False, True]
    assert held(chain=[0.64, 1]) == [True, True, True, False]


class Conn:
    """A connection that answers every statement with the same rows."""

    def __init__(self, *rows: dict[str, Any]) -> None:
        self.rows = [*rows]

    def cursor(self, binary: bool) -> Conn:
        return self

    def execute(self, statement: str, named: dict[str, Any]) -> Conn:
        return self

    def fetchall(self) -> list[dict[str, Any]]:
        return self.rows

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.rows)


def bench(ids: Iterable[int], parts_of: list[Parts], conn: Conn | None = None) -> Any:
    """A bench whose passages stand to each question as they are told, over no corpus."""
    one: Any = Bench.__new__(Bench)
    one.corpus, one.named, one.longest = "c", {}, None
    one.pool = SimpleNamespace(connection=lambda: nullcontext(conn or Conn()))
    one.passages = np.array([*ids]), np.zeros((0, 2))
    one.questions, one.wordings = [f"q{at}" for at in range(len(parts_of))], {}
    one.asked, one.queries = len(parts_of), np.zeros((len(parts_of), 2))
    one.parts = lambda question, way, n: parts_of[question]
    one.of_unit = lambda unit, dimensions: None
    return one


WINDOWS = Way.read("max:0@1.1")


def test_a_bridge_is_from_the_two_best_and_brings_its_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    def pinned(conn: Any, named: Any, hits: dict[int, Hit], seeds: list[int], *_: Any) -> dict[int, Hit]:
        asked.append((sorted(hits), seeds))
        return hits | {40: Hit(40, 0.2 + 0.3, "bridge", bonus=0.3)}  # as the service scores it, by its cosine

    monkeypatch.setattr(narrow.search, "pinned", pinned)
    of = parts([0.9, 0.1, 0.7, 0.2], [0, 1, 0, 0], [0.3, 0.6, 0.8, 0.45])
    one = bench((10, 20, 30, 40), [of])
    assert one.order(0, WINDOWS, 1, True) == [0, 2, 3, 1]  # the fourth by its window and its bonus, 0.75
    assert asked == [([10, 20, 30], [10, 30])]
    assert one.order(0, WINDOWS, 1, False) == [0, 2, 1] and len(asked) == 1


def test_a_question_s_other_wordings_are_asked_where_the_way_says_so() -> None:
    of = [parts([0.9, 0.8, 0, 0], [0] * 4, [0] * 4), parts([0, 0, 0.9, 0.8], [0] * 4, [0] * 4)]
    one = bench(range(4), of)
    one.asked, one.wordings = 1, {"q0": ["q1"]}
    assert one.orders(Way.read("passage:0"), 2, False) == [[0, 1]]
    assert one.orders(Way.read("passage:0*"), 2, False) == [[0, 2, 1, 3]]


def test_the_cache_keeps_each_window_with_its_passage_and_leaves_out_what_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    line = "A sentence that is long enough to stand, number "
    texts = [f"{line}1. {line}2.", f"{line}3.", f"{line}odd. {line}1."]
    held = [{"chunk_id": 7 + at, "text": text, "vector": bytes(4) + bytes(8)} for at, text in enumerate(texts)]

    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        asked = (body or {})["input"]
        if any("odd" in text for text in asked):
            raise JobFailed("upstream_error", "403", retryable=False)
        return {"data": [{"index": at, "embedding": [float(text[-2]), 0.0]} for at, text in enumerate(asked)]}

    one = bench((), [], Conn(*held))
    one.cache, one.embedder = tmp_path / "c", (call, 64)
    one.profile = SimpleNamespace(dimensions=2, route="r")
    monkeypatch.setattr(narrow, "unit", lambda vectors: vectors)  # so that a vector tells its sentence
    one.write(["1.1"])
    with np.load(tmp_path / "c" / "1.1.npz") as found:
        assert found["owner"].tolist() == [0, 0, 1, 2] and found["vectors"][:, 0].tolist() == [1, 2, 3, 1]
    one.embedder = None
    one.write(["1.1"])  # what is there is not asked for again


@pytest.mark.parametrize(("mode", "bridge"), [("bridge", True), ("hybrid", False)])
def test_a_reading_ranks_as_the_mode_it_is_asked_in(
    mode: str, bridge: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = []

    class Told:
        def __init__(self, corpus: str, cache: str) -> None: ...

        def orders(self, way: Way, n: int, bridge: bool) -> list[list[int]]:
            asked.append(bridge)
            return [[1, 2, 3]]

    groups = ("subjects", "share a word", "share no word", "by a question", "name a thing", "chain")
    monkeypatch.setattr(narrow, "Bench", Told)
    monkeypatch.setattr(narrow, "read", lambda of, folder, bench: [Fact(0, groups, {2}), Fact(0, groups, {9})])
    assert narrow.main("search", "s", "c", "k", "f", mode, "passage:0.1") == 0
    assert asked == [bridge]
    assert "| passage:0.1 | 0.50 / 0.50 / 0.50 (2) |" in capsys.readouterr().out
    with pytest.raises(KeyError):
        narrow.main("search", "s", "c", "k", "f", "bridged", "passage:0.1")


def test_the_pool_is_counted_by_topic_or_by_community(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [{"chunk_id": 10 + at, "concept_id": at // 2, "community_id": 7 if at < 4 else None} for at in range(6)]
    one = bench(range(10, 16), [], Conn(*rows, {"chunk_id": 99, "concept_id": 0, "community_id": 7}))  # not current
    map_ = narrow.Grouped(httpx.Client(), one, WINDOWS)
    map_.pool = {"q": [5, 2, 3]}
    assert map_.pooled(3, "count", "q", 0) == ["concept:1", "concept:2"]
    assert map_.pooled(1, "count", "q", 0) == ["concept:2"]
    assert map_.pooled(3, "count", "q", 1) == ["community:7"]
    assert map_.chunks("concept:1") == {"chunk:12", "chunk:13"}
    assert map_.chunks("community:7") == {f"chunk:{at}" for at in range(10, 14)}
    monkeypatch.setattr(narrow, "noded", lambda lying, pool, kind, corpus: [kind, corpus])
    assert map_.pooled(3, "surprise", "q", 0) == ["surprise", 6]  # by chance of the whole corpus


def test_so_many_calls_are_in_flight_at_once_and_the_slowest_are_told(monkeypatch: pytest.MonkeyPatch) -> None:
    together, asked = Barrier(4), []

    def call(at: int) -> None:
        asked.append(at)
        together.wait(5)

    assert len(narrow.clocked(call, 4, 8)) == 8 and sorted(asked) == [*range(8)]
    ticks = iter([0.0, 3.0, 10.0, 11.0, 20.0, 22.0])
    monkeypatch.setattr(narrow.time, "perf_counter", lambda: next(ticks))
    assert narrow.clocked(lambda at: None, 1, 3) == [1, 2, 3]


@pytest.mark.parametrize(("slow", "ends"), [(1, 0), (2, 1)])
def test_a_scan_is_fast_enough_by_its_95th_with_eight_in_flight(
    slow: int, ends: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def clocked(call: Any, flight: int, times: int) -> list[float]:
        return [0.5] * (times - slow) + [1.01] * slow if flight == 8 else [9.0] * times

    for name in ("IG_API_URL", "IG_API_TOKEN"):
        monkeypatch.setenv(name, "http://a")
    monkeypatch.setattr(narrow, "Bench", lambda corpus, cache: bench((), []))
    monkeypatch.setattr(narrow, "clocked", clocked)
    monkeypatch.setitem(narrow.TIMES, "window_search_v1", 20)
    monkeypatch.setattr(narrow, "told", lambda of: {"questions": [{"question": "q"}]})
    monkeypatch.setattr(Bench, "ask", lambda self, questions, folder: None)
    assert narrow.main("timed", "s", "c", "k", "f") == ends
    told = capsys.readouterr().out
    assert f"| window_search_v1 | 8 | 20 | 0.50 | {'1.01' if ends else '0.50'} | 1.01 |" in told
    assert "| a search for 12 things | 4 |" in told


def told_of(ranked: float, largest: float, oracle: float = 0.9, corpus: float = 0.1, without: float = 0.3) -> Row:
    share = {"ranked": ranked, "largest": largest, "oracle": oracle, "topics": 0.0}
    ways = {way: (Fraction(str(of)), Fraction(str(corpus))) for way, of in share.items()}
    return Row(ways, [], Fraction(0), Fraction(str(without)))


def test_the_nodes_are_held_to_the_map_s_rules() -> None:
    good, level = [told_of(0.8, 0.2)] * 5, told_of(0.8, 0.8, 0.8)
    assert [ok for _, ok, _ in narrow.locates(good, good)] == [True, True, True]
    assert [ok for _, ok, _ in narrow.locates([told_of(0.4, 0.2)] * 5, good)] == [False, True, True]
    assert [ok for _, ok, _ in narrow.locates(good, [told_of(0.4, 0.2, without=0.1)] * 5)] == [True, False, True]
    assert [ok for _, ok, _ in narrow.locates(good, [told_of(0.8, 0.2, without=0.6)] * 5)] == [True, True, False]
    # with no planted sentence S0b alone is read, of the questions on which a way could be above the largest nodes
    assert [ok for _, ok, _ in narrow.locates([*good, *[told_of(0.1, 0.1, 0.1)] * 6], [])] == [True]
    assert [ok for _, ok, _ in narrow.locates([*good[:4], *[level] * 6], [])] == [False]


@pytest.mark.parametrize(("worst", "centres", "ends"), [(0.8, 0, 0), (0.4, 0, 1), (0.4, 0.8, 1)])
def test_an_arm_of_the_pool_is_taken_that_holds_every_rule(
    worst: float, centres: float, ends: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = [places.Asked(("sweep of no name", "en"), True, f"q{at}", [{"chunk:1"}]) for at in range(5)]

    class Map:
        def __init__(self, *_: Any) -> None:
            self.pooled = "the pool"

        def led(self, arm: Any, questions: list[Any], rows: list[Row]) -> list[Row]:
            pool = getattr(arm, "func", None) == "the pool"
            return [
                told_of(0.8 if questions is papers else worst, 0.2) if pool else told_of(centres, 0.2) for _ in rows
            ]

    papers = [*asked]
    for name in ("IG_ADMIN_DATABASE_URL", "IG_API_URL", "IG_API_TOKEN"):
        monkeypatch.setenv(name, "http://a")
    one = bench((1,), [])
    one.ask = lambda questions, folder: setattr(one, "asked", 0)
    monkeypatch.setattr(narrow, "Bench", lambda corpus, cache: one)
    monkeypatch.setattr(narrow, "Grouped", Map)
    monkeypatch.setattr(narrow, "partial", lambda func, *_: SimpleNamespace(func=func))
    monkeypatch.setattr(narrow, "told", lambda of: {})
    monkeypatch.setattr(places, "current", lambda url, corpus: [])
    monkeypatch.setattr(places, "planted", lambda truth, folder: asked)
    monkeypatch.setattr(places, "of_papers", lambda truth, chunks: papers)
    monkeypatch.setattr(places, "rows", lambda map_, some: [told_of(0, 0.2)] * len(some))
    assert narrow.main("nodes", "s", "c", "k", "f", "passage:0.1", "max:0@1.1") == ends
    told = capsys.readouterr().out
    assert f"| count of 50 | {'NO' if ends else 'yes'} | yes: ranked 0.80, 8.0 times" in told
    assert f"| centres, passage | {'yes' if centres else 'NO'} |" in told and "| 0 of 0 |" in told
    assert ("| 5 of 5 |" in told) == (not centres)
