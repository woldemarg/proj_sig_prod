"""What a context holds of the graph's tools, and what a call may still ask given that (13 §7.2): the references that a
reading names, a scope read on by the same call, and a call whose result stands above."""

import json
from dataclasses import replace
from typing import Any

import pytest
from agenttest import MOST, READER, SCOPE, Kept, Model, calls, extract, found, graph, part, profile, says, turned
from ig_agent import catalogue, held, loop, navigation, prompt
from ig_agent.results import Result
from ig_agent.transcript import ToolStep


@pytest.mark.parametrize(
    ("asked_for", "question", "sent", "left"),
    [
        (["chunk:1"], "?", {"refs": ["chunk:1"]}, None),  # which an earlier turn was given
        ("chunk:8", "What does chunk:8 say?", {"refs": ["chunk:8"]}, None),  # and the reader
        (["chunk:1", "chunk:8", "chunk:9"], "?", {"refs": ["chunk:1"]}, "chunk:8, chunk:9"),
        ([["chunk:1", "chunk:9"]], "?", {"refs": ["chunk:1"]}, "chunk:9"),  # each is seen as one, whatever its shape
        ([{"ref": "chunk:9"}], "?", None, "chunk:9"),
        (["chunk:8"], "?", None, "chunk:8"),
        (["chunk:8"], "What does chunk:81 say?", None, "chunk:8"),
        (["[chunk:1], [chunk:9]"], "?", {"refs": ["chunk:1"]}, "chunk:9"),  # as a citation, and two in one text
        (["../chunk:1"], "?", None, "../chunk:1"),
        ("chunk:8", "?", None, "chunk:8"),
    ],
)
def test_a_reading_leaves_out_the_references_that_nothing_gave(
    asked_for: Any, question: str, sent: dict[str, Any] | None, left: str | None
) -> None:
    for scope, scoped in ((None, {}), (SCOPE, {"scope": SCOPE}), ({"all": []}, {})):  # the last holds everything
        read = list[dict[str, Any]]()
        model = Model(calls(("read", {"refs": asked_for, "scope": scope})), says("An answer."))
        first = int((sent or {"refs": ["chunk:1"]})["refs"][0][6:])
        given = lambda path, body, read=read, first=first: read.append(body) or extract("The text.", first)  # noqa: E731
        turned(model, None, given, question=question)
        said = model.sent[1]["messages"][-1]
        if sent is None and not scoped:
            assert not read and said["is_error"] and f"No result gave you {left}." in said["content"]
            continue
        [body] = read
        assert {key: body[key] for key in ("refs", "scope") if body.get(key)} == (sent or {}) | scoped
        result, *told = said["content"].split("\n\n")  # what is to be done next stays the last
        assert "The text." in result and not said["is_error"]
        assert told[:-1] == ([] if left is None else [prompt.LEFT_OUT.format(refs=left)]), told
        assert told[-1] == catalogue.DATED


def test_what_a_reading_leaves_out_is_told_within_its_bound() -> None:
    for size in range(39_300, 39_720, 30):  # the JSON around a text takes what a test cannot name, so each is tried
        sizes = iter([size])
        model = Model(calls(("read", {"refs": ["chunk:8"], "scope": SCOPE})), says("An answer."))
        turned(model, None, lambda path, body, sizes=sizes: extract("t" * next(sizes, body["max_chars"])))
        said = model.sent[1]["messages"][-1]["content"]
        assert "Left out" in said and 35_000 < len(said) <= 40_000


@pytest.mark.parametrize("given", [{"refs": 5}, {"refs": [5]}, {"refs": ["the first"]}])
def test_a_reading_of_what_is_no_reference_is_refused(given: dict[str, Any]) -> None:
    model = Model(calls(("read", given)), says("An answer."))
    turned(model)
    assert model.sent[1]["messages"][-1]["is_error"]


def test_a_document_of_which_a_part_was_read_was_read_and_its_passage_may_be_read_whole_yet() -> None:
    of_a, of_b = {"ref": "document:a"}, {"ref": "document:b"}
    extracts = [
        {"document": of_a, "text": {"chunk:1": "All."}},
        {"document": of_b, "text": {"chunk:2": "So"}, "cut": True},
    ]
    had = [held.Had(None, replace(Result("{}"), extracts=extracts))]
    assert [*held.texts(had)] == ["chunk:1"] and [*held.documents(had)] == ["document:a", "document:b"]


def test_a_call_that_was_answered_in_a_context_is_not_run_again_in_it() -> None:
    seen = list[str]()
    one, other = ("search", {"query": "a"}), ("search", {"query": "b"})
    model = Model(calls(one), calls(one, other), calls(other), says("An answer."))
    given = {"a": found(1), "b": found(results=[])}
    _, kept = turned(model, None, lambda path, body: seen.append(body["query"]) or given[body["query"]])
    assert seen == ["a", "b"]
    came = [step.error.code if step.error else step.outcome for step in kept.rows if isinstance(step, ToolStep)]
    assert came == ["ok", "repeated", "ok", "repeated"]
    told = [json.loads(model.sent[n]["messages"][at]["content"])["error"] for n, at in ((2, -2), (3, -1))]
    way = [prompt.UNREAD.format(refs="chunk:1"), prompt.OTHERWISE]  # what it listed is to be read, where it listed any
    assert told == [{"code": "repeated", "message": f"{prompt.REPEATED} {one}"} for one in way]


def test_a_repeated_call_is_told_the_first_of_what_it_listed_and_the_context_did_not_read() -> None:
    listed = Result("{}", refs=[{"ref": "entity:3"}, *({"ref": f"chunk:{n}"} for n in range(1, 11))])
    said = held.repeated(listed, ["chunk:2"], 1_000)
    assert "not read chunk:1, chunk:3, chunk:4, chunk:5, chunk:6, chunk:7, which" in said.content


def test_a_repeated_call_that_listed_no_passage_is_told_again_how_to_go_on() -> None:
    then = "Next call: `read` with a `scope`."
    entities = Result("{}", refs=[{"ref": "entity:3"}], then=then)
    assert held.repeated(entities, [], 1_000).content.count(f"{prompt.REPEATED} {then}") == 1
    read = Result("{}", refs=[{"ref": "chunk:1"}], then=then)  # which was to read what it listed
    assert prompt.OTHERWISE in held.repeated(read, ["chunk:1"], 1_000).content


@pytest.mark.parametrize("given", [{}, {"refs": ["chunk:1"]}, {"refs": ["chunk:5"]}, {"from": "chunk:3"}])
def test_a_scope_is_read_on_by_the_same_call_until_nothing_of_it_is_left(given: dict[str, Any]) -> None:
    sent, pages = list[dict[str, Any]](), iter([part(1, 2, left=2), part(3, left=1), part(4, left=0)])
    again = calls(("read", {"scope": SCOPE} | given))
    model = Model(calls(("read", {"scope": SCOPE})), *[again] * 3, says("An answer."))
    turned(model, None, lambda path, body: sent.append(body) or next(pages))
    above = [{"not": {"in": [f"chunk:{n}" for n in range(1, most)]}} for most in (3, 4)]
    assert [body["scope"]["all"][1:] for body in sent] == [[], above[:1], above[1:]]
    assert not any({"refs", "from"} & {*body} for body in sent)
    told = [body["messages"][-1]["content"] for body in model.sent[1:]]
    assert ["Not finished: 2 passages" in told[0], "Not finished: 1 passages" in told[1]] == [True, True]
    assert "Not finished" not in told[2] and prompt.REPEATED in told[3]


def test_a_scope_that_stands_above_whole_is_told_with_its_passages_and_once() -> None:
    def given(path: str, body: dict[str, Any]) -> dict[str, Any]:
        sent.append(body)
        less = len(body["scope"]["all"]) > 1
        return part(*([] if less else [1, 2]), left=0) | {"scope_size": dict.fromkeys(("chunks", "documents"), 2)}

    sent, other = list[dict[str, Any]](), calls(("read", {"scope": SCOPE, "max_chars": 9000}))
    model = Model(calls(("read", {"scope": SCOPE})), other, other, says("An answer."))
    turned(model, None, given)
    assert [len(body["scope"]["all"]) for body in sent] == [1, 2, 1]
    first, again = (model.sent[n]["messages"][-1] for n in (2, 3))
    assert [one["chunks"] for one in json.loads(first["content"].split("\n\n")[0])["already_read"]] == [
        ["chunk:1"],
        ["chunk:2"],
    ]
    assert catalogue.READ_ALL.format(chunks=2) in first["content"] and not first["is_error"]
    assert again["is_error"] and prompt.REPEATED in again["content"]


def test_what_was_noted_before_a_hand_off_is_not_called_unread_after_it() -> None:
    whole = Result("{}", refs=[{"ref": f"chunk:{n}"} for n in (1, 2, 3)])
    above = Result("{}", extracts=[{"text": {"chunk:3": "T"}}])  # what this context has read
    call = {"function": {"name": "read", "arguments": json.dumps({"scope": SCOPE})}}
    client = navigation.Navigation(graph(lambda *_: part(1)))
    turn = loop.Turn("q", "c", READER, "agent@1", profile(), 200_000, MOST, Model(), client, Kept())
    turn.notes.read |= {"chunk:1": None}
    had = [held.Had(("read", call["function"]["arguments"]), whole), held.Had(None, above)]
    result, _ = loop.ran(turn, call, 1_000, None, had)
    assert result.error and "not read chunk:2, which" in result.error["message"]


def test_a_scope_too_wide_to_be_read_to_its_end_is_read_on_too() -> None:
    sent, pages = list[dict[str, Any]](), iter([part(1, left=900), part(2, left=899)])
    model = Model(*[calls(("read", {"scope": SCOPE}))] * 2, says("An answer."))
    turned(model, None, lambda path, body: sent.append(body) or next(pages))
    assert len(sent) == 2 and "Narrow it" in model.sent[1]["messages"][-1]["content"]


def test_a_reading_that_shares_its_step_is_judged_by_what_it_would_give_alone() -> None:
    scopes = [{"all": [{"text": [f"word{n}"]}]} for n in range(4)]
    for left, said in ((10, catalogue.ONWARD), (11, catalogue.MANY)):  # of 40,000 characters it has 14,730
        model = Model(calls(*[("read", {"scope": scope}) for scope in scopes]), says("An answer."))
        turned(model, None, lambda *_, left=left: part(1, left=left))
        ends = [one["content"].split("\n\n")[-1] for one in model.sent[1]["messages"][-4:]]
        assert ends == [said.format(left=left)] * 4


def test_a_reading_alone_in_its_step_is_judged_by_what_it_gives_there() -> None:
    small = profile("window-32k")  # whose step holds less than a reading may
    for left, said in ((8, catalogue.ONWARD), (9, catalogue.MANY)):
        model = Model(calls(("read", {"scope": SCOPE})), says("An answer."))
        turned(model, small, lambda *_, left=left: part(1, 2, left=left), window=32_000)
        assert model.sent[1]["messages"][-1]["content"].endswith(said.format(left=left)), left


def test_a_call_whose_result_was_cut_for_room_is_run_again_where_there_is_more() -> None:
    one = calls(("search", {"query": "q", "k": 50}))
    crowd = calls(*[("search", {"query": "q", "k": 50})], *[("search", {"query": f"q{n}"}) for n in range(5)])
    for first, then, times in ((crowd, one, 2), (one, crowd, 1)):
        sent, model = list[str](), Model(first, then, says("An answer."))
        turned(model, None, lambda path, body, sent=sent: sent.append(body["query"]) or found(50))
        assert sent.count("q") == times


def test_a_call_that_may_come_to_something_else_is_run_again() -> None:
    call, whole = ("search", '{"query": "q"}'), Result("{}")
    refused, cut = replace(whole, error={"code": "x", "message": ""}), replace(whole, more_from=5_000)
    told = lambda *had, bound=4_000: held.answered([held.Had(call, one) for one in had], call, bound)  # noqa: E731
    assert told(refused) is None  # which may hold after another
    assert told(whole) is whole and told(whole, refused) is whole
    assert (told(cut), told(cut, bound=5_000), told(cut, whole, bound=5_000)) == (cut, None, whole)
    assert told(replace(whole, more_from=0)) is None  # it goes on
    assert held.answered([held.Had(("describe", "{}"), whole)], ("describe", "{}"), 4_000) is None
    assert held.answered([held.Had(None, whole)], call, 4_000) is None  # the loop's own


def test_a_passage_of_which_a_part_was_given_was_read_and_one_that_a_search_lists_was_not() -> None:
    def read(chunk: int, **more: Any) -> held.Had:
        return held.Had(None, Result("", extracts=[{"document": {}, "text": {f"chunk:{chunk}": "A"}} | more]))

    listed = Result("", excerpts=[{"document": {}, "text": {"chunk:1": "A", "chunk:2": "A", "chunk:3": "A"}}])
    had = [read(1, cut=True), held.Had(None, listed), read(2)]
    assert held.seen(had) == {"chunk:1": True, "chunk:2": True, "chunk:3": False} and [*held.texts(had)] == ["chunk:2"]
