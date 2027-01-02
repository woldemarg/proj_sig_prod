"""The bench of narrow subjects (tools/agent/narrow.py): how it joins the parts of a passage's score, what it takes for
candidates, how it counts a node, and what its rules read. No service and no model."""

import json
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from threading import Barrier, BrokenBarrierError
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

    def fetchone(self) -> dict[str, Any]:
        return self.rows[0]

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
    one.wordings = {}
    with pytest.raises(SystemExit):  # or its numbers would read as "other wordings add nothing"
        one.orders(Way.read("passage:0*"), 2, False)


def test_the_other_wordings_are_those_of_the_folder_by_the_question_s_text(tmp_path: Path) -> None:
    one = bench((), [])
    (tmp_path / "wordings.json").write_text(json.dumps({"q1": ["r1", "r2"], "q9": ["r9"]}), "utf-8")
    one.ask(["q0", "q1"], tmp_path)
    assert (one.wordings, one.asked) == ({"q1": ["r1", "r2"]}, 2)
    assert one.questions == ["q0", "q1", "r1", "r2"]
    one.ask(["q0"], tmp_path / "none")
    assert (one.wordings, one.questions) == ({}, ["q0"])


def test_a_passage_s_parts_are_read_from_the_cache_cut_and_of_unit_length(tmp_path: Path) -> None:
    one = bench((10, 20), [], Conn({"chunk_id": 20, "score": 4.0}, {"chunk_id": 10, "score": 1.0}))
    del one.parts, one.of_unit  # the bench's own
    one.cache, one.loaded = tmp_path, {}
    one.passages = np.array([10, 20]), np.array([[3.0, 4.0], [4.0, 3.0]])
    windows = np.array([[0.6, 0.8], [2.0, 0.0], [-3.0, 4.0]], dtype=np.float16)
    np.savez(tmp_path / "1.1.npz", ids=one.passages[0], cut="", owner=np.array([0, 0, 1]), vectors=windows)
    one.questions, one.queries = ["q"], np.array([[0.6, 0.8]])
    whole = one.parts(0, WINDOWS, 9)
    assert whole.dense.round(3).tolist() == [1.0, 0.96]
    assert whole.words.tolist() == [0.25, 1.0]  # of the best score, which is the first row's
    assert whole.window.round(3).tolist() == [1.0, 0.28]
    first = one.parts(0, Way.read("max:0@1.1/1"), 9)  # each cut to its first number and of unit length again
    assert (first.dense.tolist(), first.window.tolist()) == ([1.0, 1.0], [1.0, -1.0])
    np.savez(tmp_path / "2.2.npz", owner=np.array([0]), vectors=windows[:1])
    with pytest.raises(SystemExit):  # a file that does not say whose state of the corpus it is of
        one.of_unit("2.2", 2)
    one.passages = np.array([10, 30]), one.passages[1]
    with pytest.raises(SystemExit):  # the windows of another state of the corpus are those of other passages
        one.of_unit("1.1", 2)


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
        return {"data": [{"index": at, "embedding": [float(text[-2:-1] or 0), 0.0]} for at, text in enumerate(asked)]}

    one = bench((), [], Conn(*held))
    one.cache, one.embedder = tmp_path / "c", (call, 64)
    one.profile = SimpleNamespace(dimensions=2, route="r")
    monkeypatch.setattr(narrow, "unit", lambda vectors: vectors)  # so that a vector tells its sentence
    one.write(["1.1"])
    with np.load(tmp_path / "c" / "1.1.npz") as found:
        assert found["owner"].tolist() == [0, 0, 1, 2] and found["vectors"][:, 0].tolist() == [1, 2, 3, 1]
    one.embedder = None
    one.write(["1.1"])  # what is there is not asked for again


def test_the_windows_are_cut_again_where_the_corpus_is_not_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def held(**texts: int) -> Conn:
        line = "A sentence that is long enough to stand, of passage"
        return Conn(
            *({"chunk_id": one, "text": f"{line} {of}.", "vector": bytes(4) + bytes(8)} for of, one in texts.items())
        )

    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        asked = (body or {})["input"]
        return {"data": [{"index": at, "embedding": [float(text[-3:-1]), 0.0]} for at, text in enumerate(asked)]}

    one = bench((), [], held(p10=10, p20=20, p30=30))
    one.cache, one.embedder = tmp_path / "c", (call, 64)
    one.profile = SimpleNamespace(dimensions=2, route="r")
    monkeypatch.setattr(narrow, "unit", lambda vectors: vectors)  # so that a vector tells its passage
    one.write(["1.1"])
    one.pool = SimpleNamespace(connection=lambda: nullcontext(held(p15=15, p20=20, p30=30, p40=40)))
    one.write(["1.1"])  # one passage retired and two loaded: every place but one is another's
    with np.load(tmp_path / "c" / "1.1.npz") as found:
        assert found["owner"].tolist() == [0, 1, 2, 3] and found["vectors"][:, 0].tolist() == [15, 20, 30, 40]
        assert found["ids"].tolist() == [15, 20, 30, 40]
    one.pool = SimpleNamespace(connection=lambda: nullcontext(held(p15=16, p20=20, p30=30, p40=40)))
    one.write(["1.1"])  # the same texts under another id, as after a document is loaded again
    with np.load(tmp_path / "c" / "1.1.npz") as found:
        assert found["ids"].tolist() == [16, 20, 30, 40]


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


def test_a_question_is_held_to_the_first_nodes_that_an_arm_finds() -> None:
    rows = [{"chunk_id": 10 + at, "concept_id": at, "community_id": at} for at in range(6)]
    map_ = narrow.Grouped(httpx.Client(), bench(range(10, 16), [], Conn(*rows)), WINDOWS)
    asked = places.Asked(("sweep of no name", "en"), True, "q", [{"chunk:15"}, {"chunk:10"}])

    def arm(query: str, level: int) -> list[str]:
        return [f"{'community' if level else 'concept'}:{at}" for at in range(6)]

    [row] = map_.led(arm, [asked], [told_of(0, 0.2)])
    assert row.ways["ranked"] == row.ways["topics"] == (Fraction(1, 2), Fraction(5, 6))  # five nodes, not the sixth


def test_a_turn_opens_with_the_agent_s_search_or_with_the_words_alone() -> None:
    asked = []
    one = bench(range(10, 16), [parts([0] * 6, [0, 0.5, 0, 1, 0, 0], [])])
    one.order = lambda question, way, n, bridge: asked.append((question, way, n, bridge)) or [3, 1, 0]
    map_ = narrow.Grouped(httpx.Client(), one, WINDOWS)
    assert map_.near("q0") == {"chunk:13", "chunk:11", "chunk:10"}
    assert asked == [(0, WINDOWS, 200, True)]  # the candidates of the service, ranked with the bridge
    assert map_.near("q0", mode="lexical") == {"chunk:13", "chunk:11"}  # those that hold a word of it


def test_over_the_lifelong_corpus_a_share_is_of_the_first_passages(capsys: pytest.CaptureFixture[str]) -> None:
    order = [*range(60)]
    narrow.bearing({"w": [order, order]}, [{0, 1, 2, 3, 4, 59}, {*range(10)}])
    assert "| w | 0.375 (0.25) | 0.150 (0.10) |" in capsys.readouterr().out


@pytest.mark.parametrize("words_alone", [False, True])
def test_the_service_is_asked_in_each_mode_and_has_to_embed_the_question(
    words_alone: bool, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    heard = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        heard.append((request.url.path, body))
        order = [20, 10] if body["mode"] == "bridge" else [10, 30, 20]
        used = "lexical" if words_alone else body["mode"]
        return httpx.Response(200, json={"mode_used": used, "results": [{"chunk_id": one} for one in order]})

    groups = ("subjects", "share a word", "share no word", "by a question", "name a thing", "chain")
    one = bench((10, 20, 30), [parts([0] * 3, [0] * 3, [])])
    monkeypatch.setattr(narrow, "Bench", lambda corpus, cache: one)
    monkeypatch.setattr(narrow, "read", lambda of, folder, bench: [Fact(0, groups, {1})])
    client = httpx.Client  # the module's own, which the bench is given another in place of
    monkeypatch.setattr(
        narrow.httpx, "Client", lambda **_: client(transport=httpx.MockTransport(answer), base_url="http://a")
    )
    monkeypatch.setenv("IG_API_URL", "http://a")
    monkeypatch.setenv("IG_API_TOKEN", "t")
    if words_alone:
        with pytest.raises(SystemExit):
            narrow.main("served", "s", "c", "k", "f")
        return
    assert narrow.main("served", "s", "c", "k", "f") == 0
    asked = {"query": "q0", "k": 100}
    assert heard == [("/v1/corpora/c/search", asked | {"mode": mode}) for mode in ("bridge", "hybrid")]
    told = capsys.readouterr().out
    assert "| served, bridge | 1.00 / 1.00 (1) |" in told and "| served, hybrid | 1.00 / 1.00 (3) |" in told


def test_so_many_calls_are_in_flight_at_once_and_the_slowest_are_told(monkeypatch: pytest.MonkeyPatch) -> None:
    together, asked = Barrier(4), []

    def call(at: int) -> None:
        asked.append(at)
        together.wait(5)

    assert len(narrow.clocked(call, 4, 8)) == 8 and sorted(asked) == [*range(8)]
    pair = Barrier(2)
    with pytest.raises(BrokenBarrierError):  # one at a time: the second never comes while the first waits
        narrow.clocked(lambda at: pair.wait(0.2), 1, 2)
    ticks = iter([0.0, 3.0, 10.0, 11.0, 20.0, 22.0])
    monkeypatch.setattr(narrow.time, "perf_counter", lambda: next(ticks))
    assert narrow.clocked(lambda at: None, 1, 3) == [1, 2, 3]


@pytest.mark.parametrize("of", ["s", "lifelong"])
def test_the_searches_of_a_served_corpus_are_timed_one_four_and_eight_at_once(
    of: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    posted, agents, flown = [], [], []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert (request.url.path, request.url.query) == ("/v1/corpora/c/map", b"")  # the top level
            return httpx.Response(
                200, json={"nodes": [{"node_ref": f"community:{n}", "size": n % 7} for n in (3, 6, 9)]}
            )
        posted.append((request.url.path, json.loads(request.content), request.headers["authorization"]))
        return httpx.Response(200, json={"mode_used": "dense"})

    class Agent:
        def __init__(self, client: httpx.Client, corpus: str, most: int) -> None:
            assert corpus == "c"
            self.heard = list[tuple[str, dict[str, Any]]]()
            agents.append(self)

        def asked(self, name: str, **given: Any) -> None:
            self.heard.append((name, given))

    def clocked(call: Any, flight: int, times: int) -> list[float]:
        flown.append((flight, times))
        for at in range(times if flight == 1 else 0):
            call(at)
        return [0.1] * 10 + [0.2] * 8 + [0.3, 0.9]

    ours, others = ["A OR b", "c"], ["x"]
    monkeypatch.setattr(narrow, "told", lambda of: {"questions": [{"question": one} for one in ours]})
    if of == "lifelong":
        monkeypatch.setattr(narrow, "told", lambda of: {"questions": [{"question": one} for one in others]})
        monkeypatch.setattr(narrow.places, "suite", lambda folder: [({}, one) for one in ours if folder == Path("f")])
    client = httpx.Client  # the module's own, which the bench is given another in place of
    monkeypatch.setattr(narrow.httpx, "Client", lambda **given: client(transport=httpx.MockTransport(answer), **given))
    monkeypatch.setattr(narrow.places, "Placed", Agent)
    monkeypatch.setattr(narrow, "clocked", clocked)
    monkeypatch.setattr(narrow, "TIMES", dict.fromkeys(narrow.TIMES, 3))
    monkeypatch.setenv("IG_API_URL", "http://a")
    monkeypatch.setenv("IG_API_TOKEN", "t")
    assert narrow.main("timed", of, "c", *["f"] * (of == "lifelong")) == 0
    asked, under = ["A OR b", "c", "A OR b"], "community:6"  # the largest of the map's top level
    assert posted == [
        *(("/v1/corpora/c/search", {"query": one, "mode": "bridge", "k": 20}, "Bearer t") for one in asked),
        *(("/v1/corpora/c/nodes:search", {"query": one, "level": 1}, "Bearer t") for one in asked),
        *(("/v1/corpora/c/nodes:search", {"query": one, "level": 1, "parent": under}, "Bearer t") for one in asked),
    ]
    first, second = " OR ".join(["A or b", "c"] * 6), " OR ".join(["c", "A or b"] * 6)
    assert [one.heard for one in agents] == [[("search", {"query": first})] * 2, [("search", {"query": second})]]
    assert flown == [(1, 3), (4, 3), (8, 3)] * 4
    told = capsys.readouterr().out
    for name in ("POST /search", "POST /nodes:search", "POST /nodes:search under a parent", "a search for 12 things"):
        assert f"| {name} | 8 | 3 | 0.10 | 0.30 | 0.90 |" in told
    del flown[:], posted[:]
    only = ("a search for 12 things", "POST /nodes:search")  # the rows that are named, and no other
    assert narrow.main("timed", of, "c", "f" if of == "lifelong" else "", *only) == 0
    assert flown == [(1, 3), (4, 3), (8, 3)] * 2 and {path for path, _, _ in posted} == {"/v1/corpora/c/nodes:search"}
    assert [line.split(" | ")[0] for line in capsys.readouterr().out.splitlines()[2:] if line] == [
        *["| POST /nodes:search"] * 3,
        *["| a search for 12 things"] * 3,
    ]
    assert narrow.TIMES["a search for 12 things"] == 3  # as it stands here; of the bench:
    monkeypatch.undo()
    assert narrow.TIMES["a search for 12 things"] == 24  # the calls that its rule is read over


@pytest.mark.parametrize("answer", [httpx.Response(200, json={"mode_used": "lexical"}), httpx.Response(500)])
def test_a_timed_call_that_fails_or_is_answered_by_words_alone_ends_the_reading(
    answer: httpx.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, top = httpx.Client, httpx.Response(200, json={"nodes": [{"node_ref": "community:1", "size": 1}]})
    transport = httpx.MockTransport(lambda request: top if request.method == "GET" else answer)
    monkeypatch.setattr(narrow.httpx, "Client", lambda **given: client(transport=transport, **given))
    monkeypatch.setattr(narrow, "told", lambda of: {"questions": [{"question": "q"}]})
    monkeypatch.setenv("IG_API_URL", "http://a")
    monkeypatch.setenv("IG_API_TOKEN", "t")
    with pytest.raises((SystemExit, httpx.HTTPStatusError)) as stopped:
        narrow.main("timed", "s", "c")
    assert isinstance(stopped.value, SystemExit) == (answer.status_code == 200)


def test_every_thing_of_a_timed_search_has_to_be_embedded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The agent's search asks for several things in a request and tells of the first alone how it was answered."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"nodes": [{"node_ref": "community:1", "size": 1}]})
        body = json.loads(request.content)
        basis = {"epoch": 1, "run_id": "00000000-0000-4000-8000-0000000000aa"}
        one = {"mode_used": "dense", "results": [], "basis": basis}
        if not request.url.path.endswith("/search:batch"):
            return httpx.Response(200, json=one)
        by_words = [one | {"mode_used": "lexical" if thing == "second" else "dense"} for thing in body["queries"]]
        return httpx.Response(200, json={"answers": by_words})

    client = httpx.Client
    monkeypatch.setattr(narrow.httpx, "Client", lambda **given: client(transport=httpx.MockTransport(answer), **given))
    things = ["first", "second", *(f"thing{n}" for n in range(10))]  # `second` is never the first of its request
    monkeypatch.setattr(narrow, "told", lambda of: {"questions": [{"question": one} for one in things]})
    monkeypatch.setattr(narrow, "TIMES", dict.fromkeys(narrow.TIMES, 1))
    monkeypatch.setattr(narrow, "FLIGHTS", (1,))
    monkeypatch.setenv("IG_API_URL", "http://a")
    monkeypatch.setenv("IG_API_TOKEN", "t")
    with pytest.raises(SystemExit, match="/search:batch: answered by words alone"):
        narrow.main("timed", "s", "c")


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


@pytest.mark.parametrize(("worst", "served", "ends"), [(0.8, 0, 0), (0.4, 0, 1), (0.4, 0.8, 1)])
def test_an_arm_of_the_pool_is_taken_that_holds_every_rule(
    worst: float, served: float, ends: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = [places.Asked(("sweep of no name", "en"), True, f"q{at}", [{"chunk:1"}]) for at in range(5)]

    seen: list[Any] = []

    class Map:
        def __init__(self, client: Any, bench: Any, opened: Way) -> None:
            self.pooled = "the pool"
            seen.append(opened)

        def led(self, arm: Any, questions: list[Any], rows: list[Row]) -> list[Row]:
            assert arm.func == "the pool"  # and none for the service, whose rows are the map's own
            return [told_of(0.8 if questions is papers else worst, 0.2) for _ in rows]

    papers = [*asked]
    for name in ("IG_ADMIN_DATABASE_URL", "IG_API_URL", "IG_API_TOKEN"):
        monkeypatch.setenv(name, "http://a")
    one = bench((1,), [])
    one.ask = lambda questions, folder: setattr(one, "asked", 0)
    one.orders = lambda way, n, bridge: seen.append((way, n, bridge)) or []
    monkeypatch.setattr(narrow, "Bench", lambda corpus, cache: one)
    monkeypatch.setattr(narrow, "Grouped", Map)
    monkeypatch.setattr(narrow, "partial", lambda func, *given: SimpleNamespace(func=func, given=given))
    monkeypatch.setattr(narrow, "told", lambda of: {})
    monkeypatch.setattr(places, "current", lambda url, corpus: [])
    monkeypatch.setattr(places, "planted", lambda truth, folder: asked)
    monkeypatch.setattr(places, "of_papers", lambda truth, chunks: papers)
    monkeypatch.setattr(places, "rows", lambda map_, some: [told_of(served, 0.2)] * len(some))
    assert narrow.main("nodes", "s", "c", "k", "f", "passage:0.1", "max:0@1.1") == ends
    told = capsys.readouterr().out
    assert f"| count of 50 | {'NO' if ends else 'yes'} | yes: ranked 0.80, 8.0 times" in told
    assert f"| served | {'yes' if served else 'NO'} |" in told and "| 0 of 0 |" in told
    assert told.index("| served |") < told.index("| count of 50 |")  # the table begins with the service's own
    [pool] = [line for line in told.split("\n") if line.startswith("| count of 50 |")]
    assert f"| {0 if served else 5} of 5 |" in pool  # against what the service gives
    # the turn opens as the agent searches; the pool is of the deepest arm's candidates, ranked without the bridge
    assert seen == [Way.read("passage:0.1"), (Way.read("max:0@1.1"), 400, False)]
