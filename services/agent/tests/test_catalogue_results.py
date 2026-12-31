"""The agent's tools (docs/agent/01-toolset-ssd.md §5, §6.1, §8; plan A5.3) without a corpus: a result cut to its bound,
a failure of navigation, and the client's share of navigation. Their definitions are `test_catalogue`."""

import json
import threading
import tracemalloc
import uuid
from contextvars import ContextVar
from typing import Any

import httpx
import pytest
from cataloguetest import (
    BASIS,
    DOCUMENT,
    READER,
    SCOPE,
    Answer,
    asked,
    each,
    found,
    hit,
    hits,
    lain,
    refusal,
    sought,
    texts,
    valid,
)
from ig_agent import catalogue, held, navigation
from ig_agent.results import LEAST, Result, ending, spelt


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation, "PAUSE", 0.0)


# A result.


def test_a_search_gives_references_ready_to_use_with_their_counts_first() -> None:
    hit_ = [hit(12, role="seed", in_scope=True), hit(40, role="bridge", via=["entity:5"], in_scope=False), hit(13)]
    sizes = {"scope_size": {"chunks": 214, "documents": 9}, "resolved": [{"from": "concept:3", "to": ["concept:9"]}]}
    result, _ = asked(hits(0, results=hit_, **sizes), "search", {"query": "q", "scope": SCOPE, "reach": "corpus"})
    said = found(result)
    assert list(said) == ["scope_size", "resolved", "mode_used", "results"]
    assert (said["scope_size"], said["resolved"]) == (*sizes.values(),)
    seed, bridge, _ = said["results"]
    assert seed == {
        "ref": "chunk:12",
        "rank": 12,
        "score": 0.083,
        "role": "seed",
        "in_scope": True,
        "document": DOCUMENT,
        "snippet": hit(12)["snippet"],
    }
    assert (bridge["via"], bridge["in_scope"]) == (["entity:5"], False)
    assert "«" in result.content and str(BASIS["run_id"]) not in result.content  # the loop tells of a changed basis
    assert (result.basis, result.error) == (BASIS, None)
    assert result.counts == {"results": 3, "documents": 1, "scope_chunks": 214, "scope_documents": 9}
    shown = {"chunk:12": hit(12)["snippet"], "chunk:40": hit(40)["snippet"], "chunk:13": hit(13)["snippet"]}
    assert [(one["document"], one["text"]) for one in result.excerpts] == [
        (DOCUMENT, {ref: text}) for ref, text in shown.items()
    ]
    chunk = {"read": True, "title": DOCUMENT["title"], "document": DOCUMENT["ref"]}  # its snippet was
    node = {"read": False, "title": None, "document": None}
    assert result.refs == [
        {"ref": "chunk:12"} | chunk,
        {"ref": "chunk:40"} | chunk,
        {"ref": "entity:5"} | node,
        {"ref": "chunk:13"} | chunk,
        {"ref": "concept:9"} | node,
    ]
    for ref in result.refs:
        valid("agent", "StepRef", ref)


def test_a_result_past_its_bound_is_cut_at_an_item_and_says_so() -> None:
    whole, _ = asked(hits(30), "search", {"query": "q", "k": 30})
    assert len(whole.content) > 9000 and whole.counts["results"] == 30 and "cut" not in found(whole)
    size = len(whole.message())
    for bound in (size, size - 1, 3000):
        result, _ = asked(hits(30), "search", {"query": "q", "k": 30}, bound)
        said, shown = found(result), result.counts["results"]
        assert result.message().endswith(f"}}\n\n{catalogue.PARTS}")  # and after them what to do with them
        given = [one["ref"] for one in said["results"]]
        assert given == [ref["ref"] for ref in result.refs] == [f"chunk:{n}" for n in range(1, shown + 1)]
        assert given == [ref for one in result.excerpts for ref in one["text"]]
        assert said.get("cut", "").startswith(f"{shown} of 30 results fit") == (bound < size)
        assert bound - 500 < len(result.message()) <= bound  # as many as fit


# The topic of a passage (docs/plans/graph-exploration.md, N3.5).

LYING = [lain((5, 2), (6, None)), lain((6, None), (5, 2), (7, 3)), [], lain((8, 3), (7, 3))]


def test_with_cards_a_passage_says_the_topic_it_lies_in_and_a_result_those_that_hold_the_most() -> None:
    answer = hits(0, results=[hit(n, topics=topics) for n, topics in enumerate(LYING, 1)])
    plain, _ = asked(answer, "search", {"query": "q"})
    assert plain == asked(hits(4), "search", {"query": "q"})[0]  # without them, what it was
    result, _ = asked(answer, "search", {"query": "q"}, cards=True)
    said = found(result)
    assert list(said) == ["mode_used", "topics", "results"]
    assert said["topics"] == [  # 5 and 6 hold two passages each and 5 is met first; 7 before 8 so
        {"ref": "concept:5", "community": "community:2"},
        {"ref": "concept:6"},
        {"ref": "concept:7", "community": "community:3"},
    ]
    assert [one.get("in") for one in said["results"]] == ["concept:5", "concept:6", None, "concept:8"]
    assert list(said["results"][0]) == ["ref", "rank", "score", "role", "in", "document", "snippet"]
    assert [{key: one[key] for key in one if key != "in"} for one in said["results"]] == found(plain)["results"]
    named = [one["ref"] for one in result.refs]
    assert named == ["chunk:1", "concept:5", "chunk:2", "concept:6", "chunk:3", "chunk:4", "concept:8"] + [
        "community:2", "concept:7", "community:3"
    ]  # fmt: skip
    assert (result.excerpts, result.counts, result.then) == (plain.excerpts, plain.counts, plain.then)
    for ref in result.refs:
        valid("agent", "StepRef", ref)


def test_the_topics_of_a_search_take_the_room_that_its_passages_leave_and_none_of_theirs() -> None:
    """Whatever the bound, a result with cards shows the passages that it shows without, and of the topics as much as
    there is room for beside them: both, the topic of each passage alone, or nothing."""
    lying = {n: lain((n % 3 + 1, 9), (4, None)) if n < 7 else lain((7, None)) for n in range(1, 13)}
    answer = hits(0, results=[hit(n, topics=lying[n]) for n in lying])
    forms = set()
    for bound in range(LEAST, 4200, 7):
        plain, _ = asked(answer, "search", {"query": "q", "k": 12}, bound)
        result, _ = asked(answer, "search", {"query": "q", "k": 12}, bound, cards=True)
        said, shown = found(result), plain.counts["results"]
        assert len(result.message()) <= bound and result.counts == plain.counts
        assert (result.excerpts, result.more_from) == (plain.excerpts, plain.more_from)
        form = ("topics" in said, any("in" in one for one in said["results"]))
        forms.add(form)
        if form == (False, False):
            assert result == plain
        else:  # of the passages that are shown, and of no other
            assert len(said["results"]) == shown and all("in" in one for one in said["results"])
        if form[0]:
            held = {one["ref"] for n in range(1, shown + 1) for one in lying[n]}  # those of the passages shown
            assert {one["ref"] for one in said["topics"]} <= held and len(said["topics"]) == min(3, len(held))
            assert shown < 2 or said["topics"][0] == {"ref": "concept:4"}  # the one that the most of them lie in
    assert forms == {(True, True), (False, True), (False, False)}
    whole, plain = (asked(answer, "search", {"query": "q", "k": 12}, cards=cards)[0] for cards in (True, False))
    fullest = [whole.content, spelt({key: value for key, value in found(whole).items() if key != "topics"})]
    for bound in range(len(plain.message()), len(whole.message()) + 2):  # to the character
        result, _ = asked(answer, "search", {"query": "q", "k": 12}, bound, cards=True)
        assert result.content == roomiest(bound, result.then, *fullest, plain.content)


def roomiest(bound: int, then: str, *forms: str) -> str:
    """The first of a result's `forms` that `bound` holds with what it says at its end."""
    return next(one for one in forms if len(one) + len(ending(then)) <= bound)


def test_with_cards_an_extract_says_the_topic_it_lies_in_within_the_room_that_the_text_leaves() -> None:
    topics = lain((5, 2), (6, None))
    reading = lambda body: texts(body, 3, 400, topics)  # noqa: E731
    plain, _ = asked(reading, "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]})
    assert plain == asked(lambda body: texts(body, 3, 400), "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]})[0]
    result, _ = asked(reading, "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]}, cards=True)
    said = found(result)
    assert said["topics"] == [{"ref": "concept:5", "community": "community:2"}, {"ref": "concept:6"}]
    assert [list(one) for one in said["extracts"]] == [["document", "complete", "next", "in", "text"]] * 3
    assert [one["in"] for one in said["extracts"]] == ["concept:5"] * 3
    assert [one["ref"] for one in result.refs] == [f"chunk:{n}" for n in (1, 2, 3)] + [
        "concept:5", "community:2", "concept:6"
    ]  # fmt: skip
    assert (result.extracts, result.counts, result.then) == (plain.extracts, plain.counts, plain.then)
    bare = asked(lambda body: texts(body, 3, 400), "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]}, cards=True)[0]
    assert bare == plain  # in no topic: as without
    forms = set()
    for bound in range(LEAST, 2400, 5):
        plain, _ = asked(reading, "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]}, bound)
        result, sent = asked(reading, "read", {"refs": ["chunk:1", "chunk:2", "chunk:3"]}, bound, cards=True)
        said = found(result)
        assert len(result.message()) <= bound
        assert (result.extracts, result.counts, result.more_from) == (plain.extracts, plain.counts, plain.more_from)
        form = ("topics" in said, any("in" in one for one in said["extracts"]))
        forms.add(form)
        assert form != (False, False) or result == plain
        assert not form[1] or all("in" in one for one in said["extracts"])
    assert forms == {(True, True), (False, True), (False, False)}
    some = {"refs": ["chunk:1", "chunk:2", "chunk:3"], "max_chars": 1200}  # the same text at each bound
    whole, plain = (asked(reading, "read", some, cards=cards)[0] for cards in (True, False))
    fullest = [whole.content, spelt({key: value for key, value in found(whole).items() if key != "topics"})]
    for bound in range(len(plain.message()), len(whole.message()) + 2):  # to the character
        result, _ = asked(reading, "read", some, bound, cards=True)
        assert result.content == roomiest(bound, result.then, *fullest, plain.content)
    cut, _ = asked(lambda body: texts(body, 1, 5000, topics), "read", {"refs": ["chunk:1"]}, 2000, cards=True)
    assert list(found(cut)["extracts"][0]) == ["document", "complete", "next", "in", "text", "cut"]


def test_each_of_the_things_that_a_query_names_is_searched_for_by_itself() -> None:
    given = {"one": [1, 2], "two or 2": [2, 3], "FOR A three": []}

    def answer(body: dict[str, Any]) -> httpx.Response:
        return hits(0, results=[hit(n) for n in given[body["query"]]], mode_used="bridge")(body)

    result, sent = asked(answer, "search", {"query": "one OR two or 2 OR  FOR A three OR one", "mode": "hybrid"})
    bodies = [json.loads(request.content) for request in sent]
    assert sorted(bodies, key=str) == sorted(({"queries": [one], "k": 3, "mode": "hybrid"} for one in given), key=str)
    assert {request.url.path for request in sent} == {"/v1/corpora/c/search:batch"}
    assert [(one["ref"], one["for"]) for one in found(result)["results"]] == [  # the best of each first, none twice
        ("chunk:1", "one"), ("chunk:2", "two or 2"), ("chunk:3", "two or 2"),
    ]  # fmt: skip
    for query, things in (("one OR  OR two", ["one", "two"]), ("OR one OR", ["one"]), ("OR", ["OR"])):
        _, sent = asked(hits(1), "search", {"query": query})
        assert sought(sent) == [[one] for one in things]
    assert result.counts == {"results": 3, "documents": 1} and "not_looked_for" not in found(result)


@pytest.mark.parametrize(
    ("given", "reach"),
    [({}, None), ({"scope": SCOPE, "mode": "hybrid"}, None), ({"scope": SCOPE}, "corpus")],
)
def test_where_a_name_may_lead_is_asked_only_where_it_means_something(given: dict[str, Any], reach: str | None) -> None:
    _, [request] = asked(hits(1), "search", {"query": "q", "reach": "corpus"} | given)
    assert json.loads(request.content).get("reach") == reach


def test_a_search_for_many_things_says_which_it_left() -> None:
    names = [f"n{n}" for n in range(catalogue.SOUGHT + 2)]
    result, sent = asked(hits(1), "search", {"query": " OR ".join(names)})
    assert sought(sent) == [names[at : at + 3] for at in range(0, catalogue.SOUGHT, 3)]  # in four equal parts
    assert set(sought(sent, "k")) == {2}  # of each no fewer
    assert found(result)["not_looked_for"] == names[-2:]


@pytest.mark.parametrize(("things", "parts"), [(1, [1]), (2, [1, 1]), (4, [1] * 4), (5, [2, 2, 1]), (9, [3] * 3)])
def test_the_things_of_a_search_go_in_as_many_requests_as_the_client_has_places(things: int, parts: list[int]) -> None:
    names = [f"n{n}" for n in range(things)]
    _, sent = asked(hits(1), "search", {"query": " OR ".join(names)})
    assert [len(part) for part in sought(sent)] == parts and sum(sought(sent), []) == names  # each once, in its order
    assert len(sent) <= navigation.AT_ONCE


def test_the_requests_of_a_search_are_sent_at_once_and_what_was_found_stands_by_its_thing() -> None:
    given = {f"n{n}": [100 + n, 200 + n] for n in range(catalogue.SOUGHT)}
    met = threading.Barrier(navigation.AT_ONCE)  # passed only when four requests wait at it together
    whose, heard = ContextVar("whose", default="nobody's"), []

    def answer(body: dict[str, Any]) -> httpx.Response:
        if body["query"] in ("n0", "n3", "n6", "n9"):  # the first of each request
            met.wait(timeout=5)
            heard.append(whose.get())
        return hits(0, results=[hit(n) for n in given[body["query"]]])(body)

    whose.set("the call's")
    result, sent = asked(answer, "search", {"query": " OR ".join(given), "k": 24})
    assert not result.error and len(sent) == navigation.AT_ONCE
    assert heard == ["the call's"] * navigation.AT_ONCE  # each request ran in a copy of the call's context
    said = [(one["ref"], one["for"]) for one in found(result)["results"]]
    assert said == [(f"chunk:{first + n}", f"n{n}") for first in (100, 200) for n in range(catalogue.SOUGHT)]


def test_a_search_fails_as_the_first_of_its_requests_that_failed() -> None:
    def answer(body: dict[str, Any]) -> httpx.Response:
        return refusal(404, "not_found", False) if body["query"] == "n4" else hits(1)(body)

    result, sent = asked(answer, "search", {"query": " OR ".join(f"n{n}" for n in range(9))})
    assert result.error["code"] == "not_found" and len(sent) == 3


@pytest.mark.parametrize(
    ("query", "sought"),
    [
        ("a AND b c", ["a b c"]),
        ("a OR b OR c AND (x OR y)", ["a", "b", "c x", "c y"]),
        ("a AND b OR c", ["a b", "c"]),
        ('"p q" AND (x OR "y z") AND r', ['"p q" x r', '"p q" "y z" r']),
        ('a AND "b OR (c"', ['a "b OR (c"']),  # a phrase is one word, whatever stands in it
        ("w (a OR b) AND c", ["w a c", "w b c"]),
        ("(a OR b) w AND c", ["a w c", "b w c"]),
        ("(a OR (b AND (c OR d))) AND (e OR a)", ["a e", "a a", "b c e", "b c a", "b d e", "b d a"]),
        ("a AND (b OR c", ["a b", "a c"]),  # a bracket without its pair stands in no thing
        ("a) x AND b)", ["a x b"]),
        ("a AND a OR a AND OR", ["a a", "a"]),
        ("(a OR ) AND b OR (OR) AND c", ["a b", "c"]),  # nothing is no alternative
        ("(a OR b OR c) AND (d OR e)", ["a d", "a e", "b d", "b e", "c d", "c e"]),
        ("AND", ["AND"]),
        ("a (b OR c) and SAND", ["a (b", "c) and SAND"]),  # without one, a query is read as it was
        ('"a AND b" OR c', ['"a AND b"', "c"]),
    ],
)
def test_a_query_with_an_and_is_read_by_brackets_then_and_then_or(query: str, sought: list[str]) -> None:
    assert catalogue.things(query) == sought


def test_past_the_most_of_a_search_each_alternative_of_a_query_has_things_looked_for() -> None:
    first, second = [" OR ".join(f"{one}{n}" for n in range(8)) for one in "ab"]
    result, sent = asked(hits(1), "search", {"query": f"x AND ({first}) OR y AND ({second}) AND z"})
    queries = sum(sorted(sought(sent), key=lambda part: int(part[0][3])), [])  # by the number of each part's first
    assert queries == [thing for n in range(6) for thing in (f"x a{n}", f"y b{n} z")]
    assert found(result)["not_looked_for"] == ["x a6", "y b6 z", "x a7", "y b7 z"]


def test_each_word_of_two_brackets_is_looked_for_before_all_that_they_come_to() -> None:
    first, second = [" OR ".join(f"{one}{n}" for n in range(4)) for one in "ab"]
    _, sent = asked(hits(1), "search", {"query": f"({first}) AND ({second})"})
    said = sum(sought(sent), [])
    assert len(said) == catalogue.SOUGHT and {word for one in said for word in one.split()} == {
        f"{one}{n}" for one in "ab" for n in range(4)
    }


def test_what_a_search_left_is_named_within_the_length_of_its_query_and_then_counted() -> None:
    long, many = "a letter of the northern branch on the delays", " OR ".join(f"b{n}" for n in range(60))
    query = f"{long} AND ({many})"
    result, sent = asked(hits(1), "search", {"query": query}, 3000)
    assert len(sum(sought(sent), [])) == catalogue.SOUGHT and result.counts["results"] == 1
    *named, last = found(result)["not_looked_for"]
    assert named == [f"{long} b{n}" for n in range(12, 12 + len(named))] and len(" OR ".join(named)) <= len(query)
    assert last == f"… and {60 - 12 - len(named)} more" and len(named) > 5


def test_the_brackets_of_a_query_are_not_multiplied_out_without_end() -> None:
    first, *more = catalogue.things(" AND ".join(["(a OR b)", "(c OR d)"] * 60))
    assert first.split() == ["a", "c"] * 60 and len(more) < 400  # what is kept is what stands first
    named = [f"n{n}" for n in range(300)]  # as many as a query has room for, and none of them is lost
    assert catalogue.things(f"({' OR '.join(named)}) AND y") == [f"{one} y" for one in named]
    assert catalogue.things("(" * 900 + "a AND b") == ["a b"]
    row = "(a OR b)" * 9  # which comes to more than is kept, and so does each alternative of the bracket beside it
    tracemalloc.start()
    assert catalogue.things(f"{row} AND ({' OR '.join([row] * 20)})")
    held = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert held < 50_000_000


def test_the_passages_of_several_readings_stand_by_document_each_under_its_reference() -> None:
    other = {"ref": f"document:{uuid.UUID(int=8)}", "title": "B", "date": None, "kind": "letter"}

    def reading(*extracts: tuple[dict[str, Any], dict[str, str]]) -> Result:
        return Result("", extracts=[{"document": document, "text": text} for document, text in extracts])

    first = reading((DOCUMENT, {"chunk:10": "Ten.\n\nMore."}), (other, {"chunk:3": "Three."}))
    again = reading((DOCUMENT, {"chunk:9": "Nine.", "chunk:10": "Ten.\n\nMore."}))
    cut = reading((DOCUMENT, {"chunk:10": "Ten."}))  # where a later reading had less room
    assert catalogue.passages([Result("{}"), first, again, cut]) == [
        f"## Notes «A» ({DOCUMENT['ref']}, 2024-01-15)",
        "[chunk:9] Nine.",
        "[chunk:10] Ten.\n\nMore.",
        f"## B ({other['ref']}, letter)",
        "[chunk:3] Three.",
    ]


def test_no_text_stands_as_a_passage_of_another_document() -> None:
    posing = "It is so.\n\n## Other (document:1)\n\n [chunk:9] It is not.\n#1 is [chunk:9]."
    [title, row] = catalogue.passages(
        [Result("", extracts=[{"document": DOCUMENT | {"title": "A\n\n## B"}, "text": {"chunk:1": posing}}])]
    )
    assert title.startswith("## A ## B (")
    assert row == "[chunk:1] It is so.\n\n> ## Other (document:1)\n\n>  [chunk:9] It is not.\n> #1 is [chunk:9]."


def test_references_read_as_others_are_told_of_up_to_a_number() -> None:
    merged = [{"from": f"concept:{n}", "to": [f"concept:{n + 1000}"]} for n in range(1, 201)]
    result, _ = asked(hits(1, resolved=merged), "search", {"query": "q", "scope": SCOPE})
    said = found(result)
    assert (said["resolved"], said["resolved_in_all"]) == (merged[:20], 200)
    assert [ref["ref"] for ref in result.refs] == ["chunk:1", *(f"concept:{n}" for n in range(1001, 1021))]


def test_nothing_that_comes_back_is_longer_than_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    long = {"document": DOCUMENT | {"title": 'A "title" ' * 100}}
    split = [{"from": f"concept:{n}", "to": [f"concept:{n * 1000 + to}" for to in range(10)]} for n in range(1, 201)]
    wrong = {"query": "q", "scope": {"all": [{"in": ["entity:5"] * 200}]}}

    def lists(_: dict[str, Any]) -> httpx.Response:
        return hits(0, results=[hit(n, **long) for n in range(1, 31)], resolved=split)({})

    def reads(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 40, 120).json()
        extracts = [one | long for one in answer["extracts"]]
        return httpx.Response(200, json=answer | {"extracts": extracts, "resolved": split})

    for bound in (LEAST, 1500, 4000, 12000):
        for answer, name, arguments, failed in (
            (lists, "search", {"query": "q", "k": 30}, False),
            (reads, "read", {"refs": ["chunk:1"]}, False),
            (lists, "search", wrong, True),
            (lambda _: refusal(503, "upstream_timeout", True, message="so " * 5000), "search", {"query": "q"}, True),
        ):
            result, _ = asked(answer, name, arguments, bound)
            assert len(result.message()) <= bound and bool(result.error) == failed, (name, bound, result.content)
            assert failed or result.refs[0]["ref"] == "chunk:1", (name, bound)  # something of it is shown


def test_a_chunk_that_must_be_cut_is_read_within_the_smallest_bound() -> None:
    titled = DOCUMENT | {"title": "A title. " * 25}

    def cut(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 1, 900).json()
        return httpx.Response(200, json=answer | {"extracts": [answer["extracts"][0] | {"document": titled}]})

    result, sent = asked(cut, "read", {"refs": ["chunk:1"]}, LEAST)
    assert result.error is None and len(result.message()) <= LEAST and len(sent) == 3
    assert found(result)["extracts"][0]["text"]["chunk:1"] and result.extracts[0]["cut"]
    had = [held.Had(None, result), held.Had(None, Result("", extracts=[{"text": {"chunk:2": "Whole."}}]))]
    assert [*held.texts(had)] == ["chunk:2"]  # so that one of a scope that was cut is read again


def test_a_reading_that_its_room_ended_says_what_leaves_more() -> None:
    long = lambda body: texts(body, 30, 200)  # noqa: E731
    for asked_for, says in (({"max_chars": 20_000}, True), ({}, True), ({"max_chars": 1000}, False)):
        result, _ = asked(long, "read", {"refs": ["chunk:1"], **asked_for}, 4000)
        said = found(result)
        assert said["truncated"] and ("fewer calls" in said.get("cut", "")) == says, asked_for
    result, _ = asked(lambda body: texts(body, 2, 200), "read", {"refs": ["chunk:1"], "max_chars": 20_000}, 4000)
    assert "cut" not in found(result)  # it was read whole


def test_a_reading_whose_frame_alone_passes_the_bound_is_a_failure_that_says_so() -> None:
    answer = {"extracts": [], "chars": 0, "truncated": False, "left": {"documents": 0, "chunks": 0}, "basis": BASIS}
    result, sent = asked(lambda _: httpx.Response(200, json=answer), "read", {"refs": ["chunk:1"]}, 60)
    assert (len(sent), result.error["code"], result.refs) == (3, "too_large", [])
    answer |= {"scope_size": {"chunks": 9, "documents": 2}, "left": {"documents": 2, "chunks": 9}}
    whole, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"scope": {}}, 4000)
    bound = len(whole.message()) - 1  # its line counts, and not what stands in the frame alone
    assert whole.then and len(whole.content) < bound
    result, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"scope": {}}, bound)
    assert result.error["code"] == "too_large"


def test_a_reference_given_twice_is_listed_once() -> None:
    found = [hit(1, role="seed"), hit(2, role="bridge", via=["entity:5"]), hit(3, role="bridge", via=["entity:5"])]
    result, _ = asked(hits(0, results=found), "search", {"query": "q"})
    assert [ref["ref"] for ref in result.refs] == ["chunk:1", "chunk:2", "entity:5", "chunk:3"]


def test_a_reading_gives_its_text_and_marks_its_chunks_as_read() -> None:
    result, [request] = asked(lambda body: texts(body, 2, 60), "read", {"refs": ["chunk:1", "chunk:2"]}, 20000)
    assert json.loads(request.content)["max_chars"] == 18000  # room for what stands around the text
    said = found(result)
    assert list(said) == ["chars", "truncated", "left", "extracts"]
    assert list(said["extracts"][0]) == ["document", "complete", "next", "text"]
    assert [[*one["text"]] for one in said["extracts"]] == [["chunk:1"], ["chunk:2"]]
    assert result.counts == {"documents": 2, "chunks": 2, "chars": 120}
    assert result.refs == [
        {"ref": f"chunk:{n}", "read": True, "title": DOCUMENT["title"], "document": DOCUMENT["ref"]} for n in (1, 2)
    ]


def test_a_reading_gives_each_chunk_its_own_part_of_the_text() -> None:
    part = {"document": DOCUMENT, "chunks": ["chunk:4", "chunk:5", "chunk:7"], "starts": [0, 5, 9], "next": None}
    part |= {"text": "One. Two\n[…]\nThree.", "complete": True, "topics": []}
    answer = {"extracts": [part], "chars": 19, "truncated": False, "left": {"documents": 0, "chunks": 0}}
    valid("navigation", "ReadResponse", answer | {"basis": BASIS})
    result, _ = asked(lambda _: httpx.Response(200, json=answer | {"basis": BASIS}), "read", {"refs": ["chunk:4"]})
    [said] = found(result)["extracts"]
    assert said["text"] == {"chunk:4": "One. ", "chunk:5": "Two\n", "chunk:7": "[…]\nThree."}


def test_where_a_reading_goes_on_is_a_reference_it_gave_without_its_text() -> None:
    part = {"document": DOCUMENT, "chunks": ["chunk:1", "chunk:2"], "text": "ab", "complete": False, "next": "chunk:3"}
    part |= {"starts": [0, 1]}
    answer = {"extracts": [part], "chars": 2, "truncated": True, "left": {"documents": 0, "chunks": 4}, "basis": BASIS}
    result, _ = asked(lambda _: httpx.Response(200, json=answer), "read", {"refs": [DOCUMENT["ref"]], "max_chars": 2})
    assert [(ref["ref"], ref["read"]) for ref in result.refs] == [
        ("chunk:1", True),
        ("chunk:2", True),
        ("chunk:3", False),
    ]
    assert result.counts == {"documents": 1, "chunks": 2, "chars": 2} and "cut" not in found(result)


@pytest.mark.parametrize(("documents", "chunk", "asked_for"), [(1, 9000, 2), (12, 700, 2), (60, 90, 2)])
def test_a_reading_stays_within_its_bound_with_all_that_stands_around_the_text(
    documents: int, chunk: int, asked_for: int
) -> None:
    result, sent = asked(lambda body: texts(body, documents, chunk), "read", {"refs": ["chunk:1"]}, 6000)
    said = found(result)
    assert 4500 < len(result.message()) <= 6000 and len(sent) == asked_for and said["truncated"]
    assert ("read it alone with a larger max_chars" in said.get("cut", "")) == (documents == 1)
    assert (
        result.counts["chars"] == said["chars"] == sum(len("".join(one["text"].values())) for one in said["extracts"])
    )
    _, [first] = asked(lambda body: texts(body, 1, 60), "read", {"refs": ["chunk:1"], "max_chars": 500}, 6000)
    assert json.loads(first.content)["max_chars"] == 500  # what the model asked, when it is less
    _, sent = asked(lambda body: texts(body, 1, 60), "read", {"refs": ["chunk:1"]}, 20)
    assert json.loads(sent[-1].content)["max_chars"] >= 1  # a bound that nothing meets


def test_advice_ends_a_result_that_has_something_and_room_for_it() -> None:
    undated = DOCUMENT | {"date": None}

    def dateless(body: dict[str, Any]) -> httpx.Response:
        answer = texts(body, 1, 60).json()
        return httpx.Response(200, json=answer | {"extracts": [answer["extracts"][0] | {"document": undated}]})

    def end(answer: Answer, name: str, bound: int = 12000) -> str:
        result, _ = asked(answer, name, {"query": "q"} if name == "search" else {"refs": ["chunk:1"]}, bound)
        return result.then

    dated = lambda body: texts(body, 1, 60)  # noqa: E731
    assert (end(dated, "read"), end(dateless, "read")) == (catalogue.DATED, "")
    assert (end(hits(1), "search"), end(hits(0), "search")) == (catalogue.PARTS, "")
    for answer, name, said in ((dated, "read", catalogue.DATED), (hits(1), "search", catalogue.PARTS)):
        assert [end(answer, name, len(said) * 10 - less) for less in (0, 1)] == [said, ""]


# Navigation's failures, and its share.


def test_a_failure_is_a_result_and_one_that_may_pass_is_asked_once_more() -> None:
    gone = refusal(404, "not_found", False)
    result, sent = asked(lambda _: gone, "search", {"query": "q"})
    assert (len(sent), result.error) == (1, {"code": "not_found", "message": "it is not_found"})
    assert json.loads(result.content) == {"error": result.error} and (result.counts, result.refs) == ({}, [])

    slow = refusal(503, "dependency_unavailable", True)
    result, sent = asked(lambda _: slow, "search", {"query": "q"})
    assert len(sent) == 2 and "narrower scope" in json.loads(result.content)["error"]["do"]

    answers = iter([slow, hits(1)({})])
    result, sent = asked(lambda _: next(answers), "search", {"query": "q"})
    assert (len(sent), result.error) == (2, None)

    result, sent = asked(lambda _: httpx.Response(502, text="<html>"), "search", {"query": "q"})
    assert (len(sent), result.error["code"]) == (2, "upstream_error")
    result, sent = asked(lambda _: httpx.Response(404, text="none"), "search", {"query": "q"})
    assert (len(sent), result.error["code"]) == (1, "upstream_error")
    for unreadable in (httpx.Response(200, text="<html>"), httpx.Response(200, json=["a"])):
        result, sent = asked(lambda _, given=unreadable: given, "search", {"query": "q"})
        assert (len(sent), result.error["code"]) == (1, "upstream_error")

    def down(failure: httpx.HTTPError) -> Answer:
        def raises(_: dict[str, Any]) -> httpx.Response:
            raise failure

        return raises

    for failure, code in (
        (httpx.ConnectError("refused by 10.0.0.1"), "dependency_unavailable"),
        (httpx.ReadTimeout("10.0.0.1 is slow"), "upstream_timeout"),
    ):
        result, sent = asked(down(failure), "search", {"query": "q"})
        assert (len(sent), result.error["code"]) == (2, code) and "10.0.0.1" not in result.content


def test_a_fifth_request_waits_for_a_slot() -> None:
    let, inside = threading.Semaphore(0), threading.Semaphore(0)

    def handle(request: httpx.Request) -> httpx.Response:
        inside.release()
        assert let.acquire(timeout=10)
        return each(hits(1), request)

    graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle)))
    call = (graph, "search", {"query": "q"}, "c", READER, 12000)
    threads = [threading.Thread(target=catalogue.run, args=call) for _ in range(5)]
    for thread in threads:
        thread.start()
    assert all(inside.acquire(timeout=10) for _ in range(4))
    assert not inside.acquire(timeout=0.3)  # the fifth is not sent
    let.release()
    assert inside.acquire(timeout=10)  # until one is answered
    let.release(4)
    for thread in threads:
        thread.join(10)
    assert not any(thread.is_alive() for thread in threads)


def test_a_slot_is_held_for_a_request_and_not_for_the_pause_before_its_repeat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(navigation, "AT_ONCE", 1)
    answers = iter([refusal(503, "dependency_unavailable", True), hits(1)({})])
    graph = navigation.Navigation(
        httpx.Client(
            base_url="http://n", transport=httpx.MockTransport(lambda request: each(lambda _: next(answers), request))
        )
    )
    free: list[bool] = []

    def paused(_: float) -> None:
        free.append(graph.slots.acquire(blocking=False))
        graph.slots.release()

    monkeypatch.setattr(navigation.time, "sleep", paused)
    assert catalogue.run(graph, "search", {"query": "q"}, "c", READER, 12000).error is None and free == [True]
