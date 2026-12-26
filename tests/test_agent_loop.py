"""The loop (docs/agent/04 §7, §10; plan A5.4) with a model by script and a navigation by rule: what the model is sent
and what a reader is shown, a reply that is no answer, the budgets, the hand-off, the bound of a step, the window."""

import hashlib
import itertools
import json
import threading
import time
import uuid
from dataclasses import replace
from typing import Any

import httpx
import pytest
from agenttest import (
    BASIS,
    BROKEN,
    CUT,
    DOCUMENT,
    EMPTY,
    LOOK,
    MOST,
    READER,
    READS,
    SHIPPED,
    WINDOWS,
    Kept,
    Model,
    Reply,
    Stopped,
    asked,
    calls,
    extract,
    found,
    full,
    graph,
    marks,
    node,
    note,
    profile,
    says,
    small,
    top,
    turned,
    valid,
)
from ig_agent import catalogue, loop, navigation, prompt
from ig_agent.opening import Earlier
from ig_agent.profile import LOG_TAIL, NOTE, QUESTION, REPAIR, Profile
from ig_agent.results import Result
from ig_agent.transcript import Answer, Basis, MarkStep, ToolStep, TurnDelta, WordsStep
from ig_common.http import ApiError
from ig_common.worker import JobFailed


def test_a_turn_asks_reads_and_answers_and_its_reader_sees_what_is_kept() -> None:
    first = calls(("search", {"query": "alpha"}), say="I look for alpha.", think="Where to begin?")
    then = calls(("read", {"refs": ["chunk:1"]}), ("read", {"refs": ["chunk:2"]}))
    model = Model(first, then, says("Alpha is said [chunk:1].", think="Enough."))
    seen, kept = turned(model)

    assert sorted((row.seq, row.call, row.kind) for row in kept.steps) == [  # the calls of a reply end in any order
        (0, 0, "tool"), (1, 1, "think"), (2, 1, "say"), (3, 1, "tool"), (4, 2, "tool"), (5, 2, "tool"), (6, 3, "think"),
        (7, 3, "mark"), (8, 4, "think"),
    ]  # fmt: skip
    begun = [row for row in seen if isinstance(row, ToolStep) and row.outcome == "started"]
    assert [row.seq for row in begun] == [0, 3, 4, 5] and all(not row.refs for row in begun)
    whole = [row for row in seen if row not in begun and not isinstance(row, TurnDelta)]
    assert whole == [*kept.steps, kept.answer]
    look = kept.steps[3]
    assert isinstance(look, ToolStep) and (look.tool, look.input, look.outcome) == ("search", {"query": "alpha"}, "ok")
    assert look.counts == {"results": 2, "documents": 1} and [ref.ref for ref in look.refs] == ["chunk:1", "chunk:2"]
    assert kept.answer and (kept.answer.text, kept.answer.partial) == ("Alpha is said [chunk:1].", False)
    assert kept.usage.calls == 4 and kept.usage.cached_prompt_tokens == 28 and kept.usage.model == "m-1"
    assert kept.usage.completion_tokens == 200 and kept.basis == Basis.model_validate(BASIS)

    system, opening = model.sent[0]["messages"]
    assert (system["role"], opening["role"]) == ("system", "user") and "What is said of A?" in opening["content"]
    replied, result = model.sent[1]["messages"][2:]
    assert replied == {"role": "assistant"} | {k: v for k, v in first["message"].items() if k != "reasoning"}
    assert (result["role"], result["tool_call_id"], result["is_error"]) == ("tool", "t0", False)
    assert look.result_chars == len(result["content"])
    assert [message["tool_call_id"] for message in model.sent[2]["messages"][-2:]] == ["t0", "t1"]


def test_a_reply_is_shown_as_it_is_written_and_then_what_came_of_it() -> None:
    look = calls(("search", {"query": "q"}), say="I look for it.", think="So it is.")
    given, kept = turned(Model(look, CUT, UNREAD, READ))
    told: list[Any] = []
    for one in given:
        if isinstance(one, TurnDelta):
            if not told or told[-1][:2] != (one.call, one.kind):
                told.append((one.call, one.kind, ""))
            told[-1] = (*told[-1][:2], told[-1][2] + one.text)
        elif not isinstance(one, ToolStep):
            told.append(one.code if isinstance(one, MarkStep) else type(one).__name__)
    words = [(1, "think", "So it is."), (1, "say", "I look for it."), "WordsStep", "WordsStep"]
    drafts = [(number, "say", reply["message"]["content"]) for number, reply in ((2, CUT), (3, UNREAD), (4, READ))]
    assert told == [*words, drafts[0], "again", drafts[1], "repair", drafts[2], "Answer"]
    assert [one for one in given if isinstance(one, WordsStep | MarkStep)] == [
        one for one in kept.steps if not isinstance(one, ToolStep)
    ]


def test_the_drafts_of_two_replies_with_nothing_between_them_are_told_apart_by_their_calls() -> None:
    given, _ = turned(Model(LOOK, CUT, says("From the notes.")), profile(budget={"steps": 3}))
    [budget] = [n for n, one in enumerate(given) if isinstance(one, MarkStep)]
    pieces = given[budget + 1 : -1]
    assert all(isinstance(one, TurnDelta) for one in pieces) and {one.call for one in pieces} == {2, 3}


def test_a_request_begins_with_the_one_before_it() -> None:  # criterion 4
    model = Model(LOOK, EMPTY, LOOK, CUT, LOOK, BROKEN, says("An answer."))
    turned(model)
    for before, after in itertools.pairwise(model.sent):
        assert after["messages"][: len(before["messages"])] == before["messages"]
        assert (after["tools"], after["model"]) == (before["tools"], before["model"])


# A reply that is no answer (§6.3).


def test_a_cut_reply_at_a_step_is_left_out_and_asked_for_again_with_a_higher_cap() -> None:
    model = Model(LOOK, CUT, LOOK, says("An answer."))
    _, kept = turned(model)
    assert model.sent[2]["messages"] == [*model.sent[1]["messages"], {"role": "user", "content": prompt.CUT}]
    assert asked(model) == [("auto", 8000), ("auto", 8000), ("auto", MOST), ("auto", 8000)]
    assert marks(kept) == [(2, "again", {"reason": "cut"})] and kept.usage.calls == 4
    assert not [step for step in kept.rows if isinstance(step, WordsStep)]  # its words are not kept


@pytest.mark.parametrize("budget", [{}, {"steps": 10, "notice": 0.3}])  # the second says one more line before it
def test_the_higher_cap_leaves_the_window_room_for_what_comes_after(budget: dict[str, Any]) -> None:
    reads = calls(("read", {"refs": ["chunk:1"]}))
    model, given = Model(reads, reads, CUT, says("An answer.")), profile("window-32k", budget=budget)
    turned(model, given, lambda path, body: extract("y" * body["max_chars"]), window=32_000)
    before, after = model.sent[2]["messages"], model.sent[3]["messages"]
    size = model(model.sent[2])["usage"]["prompt_tokens"] + round(
        sum(len(m["content"]) for m in after[len(before) :]) / 2.2
    )
    assert after[: len(before)] == before and [m["content"].startswith(prompt.CUT) for m in after[len(before) :]] == [
        True
    ]
    assert ("Left for this question" in after[-1]["content"]) == bool(budget)
    assert model.sent[3]["max_tokens"] == 32_000 - size - round((6000 + REPAIR) / 2.2) - 2 * 3000 < MOST
    model = Model(LOOK, EMPTY, CUT, says("From the notes."))  # after the answer comes its repair
    turned(model, profile("window-32k", budget={"steps": 3}), window=32_000, most=32_000)
    size = model(model.sent[2])["usage"]["prompt_tokens"]
    assert model.sent[3]["max_tokens"] == 32_000 - size - round(REPAIR / 2.2) - 3000


def test_an_empty_reply_at_a_step_is_left_out_and_asked_for_again_after_a_line() -> None:
    model = Model(says("  \n", think="So."), says("An answer."))
    _, kept = turned(model)
    assert model.sent[1]["messages"] == [*model.sent[0]["messages"], {"role": "user", "content": prompt.EMPTY}]
    assert asked(model) == [("auto", 8000), ("auto", 8000)] and marks(kept) == [(1, "again", {"reason": "empty"})]
    assert len(kept.rows) == 1  # what it thought is not kept either


def test_a_reply_that_breaks_off_is_taken_back_and_asked_for_once_more() -> None:
    model = Model(LOOK, BROKEN, says("An answer."))
    given, kept = turned(model)
    assert model.sent[2] == model.sent[1] and kept.answer
    assert marks(kept) == [(2, "again", {"reason": "broken"})] and kept.usage.calls == 2  # it is no other call
    pieces = [one for one in given if isinstance(one, TurnDelta)]
    assert {one.call for one in pieces} == {2} and "".join(one.text for one in pieces) == "The first woAn answer."
    assert turned(Model(CUT, BROKEN, says("An answer.")))[1].answer  # nor a second reply that is no answer
    for last, sent, code in (
        (BROKEN, 3, "upstream_error"),
        (says("", "broken"), 2, "upstream_error"),  # nothing was shown: the gateway's client asked again by itself
        (says("I", "declined"), 2, "content_rejected"),  # and here nothing would change
    ):
        with pytest.raises(JobFailed) as failed:
            turned(model := Model(LOOK, last), kept=(kept := Kept()))
        assert (failed.value.code, len(model.sent), kept.usage.calls) == (code, sent, 1)


@pytest.mark.parametrize("second", [CUT, EMPTY])
def test_a_second_in_a_row_fails_the_turn(second: Reply) -> None:
    model = Model(LOOK, CUT, second)
    with pytest.raises(ApiError) as failed:
        turned(model)
    assert (failed.value.code, failed.value.details) == ("upstream_error", {"reason": "no_answer"})
    assert len(model.sent) == 3
    model = Model(CUT, LOOK, EMPTY, LOOK, says("An answer."))  # not in a row
    assert turned(model)[1].answer


@pytest.mark.parametrize(("first", "cap"), [(CUT, MOST), (EMPTY, 8000)])
def test_an_answer_asked_for_without_tools_is_asked_for_once_more(first: Reply, cap: int) -> None:
    brief = profile(budget={"steps": 3})
    model = Model(LOOK, EMPTY, first, says("From what was read."))  # the notes' reply, empty, is not asked for again
    _, kept = turned(model, brief)
    assert asked(model) == [("auto", 8000), ("auto", 8000), ("none", 8000), ("none", cap)]
    for body in model.sent[2:]:
        assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant", "tool"]  # no note was written
        assert body["messages"][-1]["content"].endswith(prompt.ANSWER) and body["tools"] == model.sent[0]["tools"]
    assert kept.answer and kept.answer.partial and [mark[1] for mark in marks(kept)] == ["budget", "again"]
    model = Model(LOOK, EMPTY, first, first)
    with pytest.raises(ApiError, match="no answer twice"):
        turned(model, brief)
    assert len(model.sent) == 4


def test_an_answer_at_a_budget_s_end_is_written_from_what_was_read_where_no_note_was_and_the_window_holds_it() -> None:
    write = ("notes", {"command": "create", "path": "findings/t.md", "title": "T", "content": "A [chunk:1]."})
    refused = ("notes", {"command": "create", "path": "findings/t.md", "title": "T"})
    for kept, window, roles in (
        (refused, 200_000, ["system", "user", "assistant", "tool", "assistant", "tool"]),
        (refused, 18_000, ["system", "user"]),
        (write, 200_000, ["system", "user"]),
    ):
        model = Model(LOOK, calls(kept), says("An answer."))
        turned(model, profile(budget={"steps": 3}), window=window)
        last = model.sent[2]["messages"]
        assert [m["role"] for m in last] == roles and last[-1]["content"].endswith(prompt.ANSWER)
        assert ("content: Field required" in last[-1]["content"]) == (kept is refused)


NEAREST = {"nearest_chars": 20_000}
READ_TWO = calls(("read", {"refs": ["chunk:1"], "around": 0}), ("read", {"refs": ["chunk:2"]}))


def of_two(path: str, body: dict[str, Any]) -> dict[str, Any]:
    return found() if path == "search" else extract(f"Text of {body['refs'][0]}.", int(body["refs"][0][6:]))


def test_an_answer_is_written_once_more_from_every_passage_that_was_read() -> None:
    whole = says("A is so [chunk:1], and so is B [chunk:2].")
    model = Model(LOOK, READ_TWO, says("A is so [chunk:1]."), whole)
    given, kept = turned(model, answer=of_two)
    assert marks(kept) == [(3, "again", {"reason": "draft"})] and kept.usage.calls == 4
    assert kept.answer and (kept.answer.text, kept.answer.partial) == (whole["message"]["content"], False)
    assert asked(model)[2:] == [("auto", 8000), (None, 8000)] and "tools" not in model.sent[3]  # nothing to call
    assert model.until[3] < model.until[2] - 300  # it is not waited for as long as the turn has time
    system, message = model.sent[3]["messages"]  # a context of its own
    parts = message["content"].split("\n\n# ")
    assert system == model.sent[0]["messages"][0] and parts[0] == "The question:\n\nWhat is said of A?"
    title = f"## {DOCUMENT['title']} ({DOCUMENT['ref']}, {DOCUMENT['date']})"
    texts = f"{title}\n\n[chunk:1] Text of chunk:1.\n\n[chunk:2] Text of chunk:2."
    assert parts[-2].strip() == f"The passages that you have read\n\n{texts}"
    asks = f"{prompt.WHOLE.format(keeping=', and keep what your draft has right')}\n\n{catalogue.DATED}"
    assert parts[-1] == f"Your draft of the answer\n\nA is so [chunk:1].\n\n{asks}"
    shown = [one.text for one in given if isinstance(one, TurnDelta) and one.call == 4]
    assert "".join(shown) == whole["message"]["content"]


@pytest.mark.parametrize(
    ("draft", "then", "taken"),
    [
        ("A [chunk:1], B [chunk:2].", "A alone [chunk:1].", True),  # half of its sources
        ("A [chunk:1].\n\n[[findings/t.md]]", "A alone [chunk:1].", True),
        ("It is this:\n\n[[findings/t.md]]", "A alone [chunk:1].", False),  # the note cites another
        ("A is so.", "A is so [chunk:1].", True),
        ("A is so.", "I will look for the rest.", False),
        (f"A [chunk:1], B [chunk:2], C [{DOCUMENT['ref']}].", "A alone [chunk:1].", False),  # a third of them
    ],
)
def test_the_draft_gives_way_to_a_reply_that_cites_as_it_does(draft: str, then: str, taken: bool) -> None:
    write = calls(("notes", {"command": "create", "path": "findings/t.md", "title": "T", "content": "B [chunk:2]."}))
    _, kept = turned(Model(LOOK, READ_TWO, write, says(draft), says(then)), answer=of_two)
    assert kept.answer and kept.answer.text.startswith((then if taken else draft)[:12])


def test_an_answer_that_no_passage_was_read_for_stands_as_it_came() -> None:
    _, kept = turned(model := Model(LOOK, says("Nothing is said of it.")))
    assert len(model.sent) == 2 and not marks(kept) and kept.answer


@pytest.mark.parametrize(
    ("then", "window", "sent"),
    [
        ([BROKEN, BROKEN], 200_000, 5),
        ([EMPTY], 200_000, 4),
        ([CUT], 200_000, 4),
        ([says("A is so [chunk:1], and so is", "length")], 200_000, 4),
        ([says("", "declined")], 200_000, 4),
        ([says("I will look for the rest.\n\nfacet(by='chunk')")], 200_000, 4),
        ([says("A is so [chunk:9].")], 200_000, 4),  # which no tool gave
        ([], 24_000, 3),  # the window has no room for the passages beside the draft
    ],
)
def test_the_draft_is_the_answer_where_nothing_better_comes(then: list[Reply], window: int, sent: int) -> None:
    model = Model(LOOK, READ_TWO, says("A is so [chunk:1]."), *then)
    _, kept = turned(model, answer=of_two, window=window)
    assert kept.answer and kept.answer.text == "A is so [chunk:1]." and kept.answer.grounded and len(model.sent) == sent
    model = Model(LOOK, READ_TWO, says("A is so [chunk:9]."), says("I will look."), says("A is so [chunk:1]."))
    assert turned(model, answer=of_two)[1].usage.calls == 5  # the reply that was not taken is counted at the repair


def test_at_a_budget_s_end_as_many_passages_go_with_the_notes_as_fit() -> None:
    write = calls(("notes", {"command": "create", "path": "findings/t.md", "title": "T", "content": "A [chunk:1]."}))
    model = Model(LOOK, READ_TWO, write, says("An answer."))
    _, kept = turned(model, profile(budget={"steps": 4}), of_two)
    [_, message] = model.sent[3]["messages"]
    said = message["content"]
    assert "[chunk:2] Text of chunk:2." in said and "A [chunk:1]." in said and "Your draft" not in said
    assert (
        prompt.WHOLE.format(keeping=", and say what is missing in it") in said and kept.answer and kept.answer.partial
    )


def test_an_answer_at_a_budget_s_end_that_holds_no_text_is_asked_for_once_more() -> None:
    brief, write = profile(budget={"steps": 4}), calls(("notes", {"command": "view", "path": "plan.md"}))
    model = Model(LOOK, READ_TWO, write, EMPTY, says("An answer."))
    _, kept = turned(model, brief, of_two)
    assert "tools" not in model.sent[4] and kept.answer and (3, "again", {"reason": "empty"}) in marks(kept)
    refused = "content_rejected"  # by which the gateway tells both, and what else fails is asked again by its client
    for nothing, code, sent in (
        (EMPTY, refused, 5),
        (says("", "declined"), refused, 5),
        (says("", "broken"), "upstream_error", 4),
    ):
        with pytest.raises(JobFailed) as failed:
            turned(model := Model(LOOK, READ_TWO, write, nothing), brief, of_two)
        assert (failed.value.code, len(model.sent)) == (code, sent)
    with pytest.raises(ApiError, match="no answer twice"):
        turned(Model(LOOK, READ_TWO, write, CUT), brief, of_two)


def test_the_last_passage_that_fits_stands_though_the_rest_of_its_document_does_not() -> None:
    def long(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found() if path == "search" else extract("x" * 12_000, int(body["refs"][0][6:]))

    write = calls(("notes", {"command": "view", "path": "plan.md"}))
    turned(model := Model(LOOK, READ_TWO, write, says("An answer.")), profile(budget={"steps": 4}), long, window=33_600)
    said = model.sent[3]["messages"][1]["content"]
    assert "[chunk:1] xxx" in said and "[chunk:2]" not in said


@pytest.mark.parametrize(("steps", "sent"), [(40, 3), (4, 4)])
def test_passages_that_the_window_has_no_room_for_leave_the_draft_or_go_as_far_as_they_fit(
    steps: int, sent: int
) -> None:
    def long(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "search":
            return found()
        number = int(body["refs"][0][6:])
        given = extract("x" * 12_000, number)
        given["extracts"][0]["document"] = DOCUMENT | {"ref": f"document:{uuid.UUID(int=number)}"}
        return given

    then = says("A is so [chunk:1].") if steps > 4 else calls(("notes", {"command": "view", "path": "plan.md"}))
    model = Model(LOOK, READ_TWO, then, says("An answer."))
    _, kept = turned(model, profile(budget={"steps": steps}), long, window=33_600)
    assert len(model.sent) == sent and kept.answer and kept.answer.partial == (steps == 4)
    if steps == 4:
        said = model.sent[3]["messages"][1]["content"]
        assert "[chunk:1] xxx" in said and "[chunk:2]" not in said


def test_who_writes_a_note_before_it_has_looked_is_told_once_more_where_to_look() -> None:
    write = calls(("notes", {"command": "create", "path": "plan.md", "title": "T"}))
    model = Model(write, LOOK, write, says("An answer."))
    turned(model, profile(context=NEAREST), of_two)
    last = [body["messages"][-1]["content"].endswith(prompt.BEYOND) for body in model.sent[:4]]
    assert last == [True, True, False, False]
    turned(model := Model(write, says("An answer.")))  # nor where the turn opened with no passage
    assert prompt.BEYOND not in model.sent[1]["messages"][-1]["content"]


# The budgets (§7.3).


def test_the_steps_are_never_passed_and_the_model_is_told_once_before_they_end() -> None:  # criterion 3
    model = Model(lambda body: LOOK if body.get("tool_choice") == "auto" else says("What there is."))
    _, kept = turned(model, profile(budget={"steps": 10}))
    assert [body.get("tool_choice") for body in model.sent] == ["auto"] * 9 + ["none"]  # after what else it found
    assert marks(kept) == [(8, "budget", {"budget": "steps"})]
    told = [body["messages"][-1]["content"] for body in model.sent]
    assert told[8].endswith(prompt.BUDGET) and not any(prompt.BUDGET in one for one in told[:8])
    assert kept.answer and kept.answer.partial
    model = Model(LOOK, LOOK, LOOK, LOOK, says("An answer."))
    _, kept = turned(model, profile(budget={"steps": 10, "notice": 0.2}))
    assert [mark[:2] for mark in marks(kept)] == [(2, "notice")]
    assert marks(kept)[0][2]["steps_left"] == 8 and "8 replies" in model.sent[2]["messages"][-1]["content"]
    assert kept.answer and not kept.answer.partial
    model = Model(*[LOOK] * 33, says("An answer."))  # a share that no binary fraction holds
    _, kept = turned(model, profile(budget={"steps": 40, "notice": 0.8}))
    assert marks(kept)[0][:2] == (32, "notice")


@pytest.mark.parametrize("budget", ["seconds", "tokens"])
def test_a_turn_whose_time_or_tokens_ended_writes_its_notes_and_answers(
    budget: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = itertools.count(0.0, 10.0)
    if budget == "seconds":
        monkeypatch.setattr(loop, "clock", lambda: next(now))
    model = Model(lambda body: LOOK if body.get("tool_choice") == "auto" else says("What there is."))
    _, kept = turned(model, profile(budget={budget: 100 if budget == "seconds" else 6000}))
    [last] = [mark for mark in marks(kept) if mark[1] == "budget"]
    assert last[2] == {"budget": budget} and len(model.sent) == last[0] + 2  # the notes and the answer
    assert (model.until[-1] > model.until[0]) == (budget == "seconds")  # past its time, a call has a minute more
    assert kept.answer and kept.answer.partial


def test_an_answer_in_place_of_the_notes_is_the_answer() -> None:
    model = Model(LOOK, says("An answer."))
    _, kept = turned(model, profile(budget={"steps": 3}))
    assert len(model.sent) == 2 and kept.answer == Answer(text="An answer.", partial=True)


def test_a_call_is_not_begun_once_the_turn_s_time_is_over(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(loop, "clock", lambda: now[0])

    def slow(path: str, body: dict[str, Any]) -> dict[str, Any]:
        now[0] += 60.0
        return found()

    model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(5)]), EMPTY, says("What there is."))
    _, kept = turned(model, profile(budget={"seconds": 100}, limits={"parallel": 1}), slow)
    steps = sorted((step for step in kept.rows if isinstance(step, ToolStep)), key=lambda step: step.seq)
    assert [step.error and step.error.code for step in steps] == [None, None, "not_run", "not_run", "not_run"]
    said = model.sent[1]["messages"][-1]["content"]
    assert said.endswith(prompt.BUDGET) and prompt.CROWDED not in said


@pytest.mark.parametrize(("seconds", "wait"), [(600, 30), (20, 20)])
def test_a_call_waits_for_a_description_no_longer_than_its_bound_and_the_turn(
    seconds: int, wait: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, waits, kept = loop.catalogue.run, list[float](), Kept()

    def waited(
        graph: Any, name: str, given: Any, corpus: str, reader: Any, bound: int, wait: float = 0, *of: Any
    ) -> Any:
        waits.append(wait)
        assert name == "map" or of == (kept.look,)  # a turn that is cancelled leaves the wait
        return run(graph, name, given, corpus, reader, bound, wait, *of)

    monkeypatch.setattr(loop, "clock", lambda: 0.0)
    monkeypatch.setattr(loop.catalogue, "run", waited)
    turned(
        Model(LOOK, says("An answer.")),
        profile(budget={"seconds": seconds}, limits={"describe_seconds": 30}),
        kept=kept,
    )
    assert waits == [0, wait]  # the first reads the map, which nothing writes


def test_a_model_whose_server_counts_no_tokens_runs_no_turn() -> None:
    model = Model(LOOK)

    def uncounted(body: dict[str, Any], until: float, piece: Any) -> dict[str, Any]:
        return model(body) | {"usage": {"prompt_tokens": 0, "completion_tokens": 0}}

    kept, client = Kept(), navigation.Navigation(graph(small))
    with pytest.raises(ApiError, match="counts no tokens") as failure:
        [*_] = loop.run(loop.Turn("q", "c", READER, "a@1", profile(), 200_000, MOST, uncounted, client, kept))
    assert (failure.value.code, failure.value.retryable, len(model.sent)) == ("upstream_error", False, 1)


# The hand-off (§7.4).


def test_a_context_past_its_size_is_left_after_the_reply_that_writes_the_notes() -> None:
    long = lambda path, body: found() if path == "search" else extract("word " * 3000)  # noqa: E731
    model = Model(*READS, LOOK, LOOK, says("An answer."))
    _, kept = turned(model, profile(context={"handoff_tokens": 20_000}), long)
    assert model.sent[2]["messages"][-1]["content"].endswith(prompt.HANDOFF)
    system, opened = model.sent[3]["messages"]  # nothing of the first context but what it opened with, and its calls
    said, log = opened["content"].split("\n\n# Your last calls\n\n")
    assert [system, {"role": "user", "content": said}] == model.sent[0]["messages"]
    assert [line.split(" ", 3)[3] for line in log.split("\n")] == [
        'search {"query":"q"}: not_run, the call was not run',
        *(f'read {{"refs":["chunk:1"],"around":{n}}}: 1 documents, 1 chunks, 15000 chars' for n in (2, 1)),
        "map {}: 2 nodes, 14 documents, 210 chunks",
    ]  # fmt: skip
    [mark] = marks(kept)
    assert mark[:2] == (3, "handoff") and mark[2]["tokens"] > 20_000
    [dropped] = [step for step in kept.rows if isinstance(step, ToolStep) and step.call == 3]
    assert (dropped.tool, dropped.outcome, dropped.error and dropped.error.code) == ("search", "error", "not_run")
    assert [step.outcome for step in kept.rows if step.call == 4 and isinstance(step, ToolStep)] == ["ok"]
    assert kept.answer and not kept.answer.partial


def test_a_hand_off_that_leaves_two_calls_goes_straight_to_the_answer() -> None:
    long = lambda path, body: extract("word " * 3000)  # noqa: E731
    model = Model(*READS, LOOK, says("An answer."))
    _, kept = turned(model, profile(context={"handoff_tokens": 20_000}, budget={"steps": 5, "notice": 1.0}), long)
    assert [body.get("tool_choice") for body in model.sent] == ["auto", "auto", "auto", None]
    assert [mark[1] for mark in marks(kept)] == ["budget"] and kept.answer and kept.answer.partial


# A step's calls (§7.6).


def test_the_results_of_a_step_share_its_bound_in_the_order_of_the_calls() -> None:
    long = lambda path, body: found(30) if path == "search" else extract("y" * body["max_chars"])  # noqa: E731
    given = profile("window-32k")
    model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(4)]), says("An answer."))
    turned(model, given, long, window=32_000)
    results = model.sent[1]["messages"][-4:]
    assert [one["tool_call_id"] for one in results] == ["t0", "t1", "t2", "t3"]
    assert all(900 < len(one["content"]) <= 1230 for one in results) and "make fewer calls" in results[0]["content"]
    model = Model(calls(("read", {"refs": ["chunk:1"]})), says("An answer."))  # alone it may take its own bound
    turned(model, profile(), lambda path, body: extract("y" * min(body["max_chars"], 30_000)))
    assert 12_000 < len(model.sent[1]["messages"][-1]["content"]) <= 40_000
    model = Model(LOOK, says("An answer."))  # and so may a listing, which is a smaller one
    turned(model, None, lambda path, body: found(100))
    assert 11_000 < len(model.sent[1]["messages"][-1]["content"]) <= 12_000


SCOPE = {"all": [{"mentions": ["entity:5"], "link": "any"}]}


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


def test_the_calls_of_a_step_run_together_and_each_has_its_own_result() -> None:
    second = threading.Event()

    def crossed(path: str, body: dict[str, Any]) -> dict[str, Any]:
        """The first call ends after the second."""
        first = body["query"] == "first"
        assert second.wait(10) if first else second.set() is None
        time.sleep(0.05 * first)
        return found(1 if first else 2)

    model = Model(calls(("search", {"query": "first"}), ("search", {"query": "second"})), says("An answer."))
    _, kept = turned(model, None, crossed)
    said = [one["content"].partition("\n\n")[0] for one in model.sent[1]["messages"][-2:]]
    assert [len(json.loads(one)["results"]) for one in said] == [1, 2]
    assert [(step.seq, step.counts["results"]) for step in kept.rows if isinstance(step, ToolStep)] == [(2, 2), (1, 1)]


def test_calls_past_the_room_of_a_step_are_not_run_and_the_model_is_told() -> None:
    given = profile("window-32k")
    model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(10)]), says("An answer."))
    _, kept = turned(model, given, lambda path, body: found(30), window=32_000)
    results = model.sent[1]["messages"][-10:]
    assert sum(len(json.dumps(one, ensure_ascii=False)) for one in results) <= given.limits.step_chars
    run = [one for one in results if not one["is_error"]]
    assert len(run) == 4 and results[:4] == run
    assert results[-1]["content"].endswith(prompt.CROWDED) and '"not_run"' in results[-2]["content"]
    assert [step.outcome for step in kept.rows if isinstance(step, ToolStep)] == ["ok"] * 4 + ["error"] * 6
    model = Model(calls(*[("read", {"refs": ["chunk:1"]})] * 25), says("An answer."))  # one, with all the room left
    turned(model, given, lambda path, body: extract("y" * body["max_chars"]), window=32_000)
    results = model.sent[1]["messages"][-25:]
    assert [one["is_error"] for one in results] == [False] + [True] * 24 and len(results[0]["content"]) > 1500
    took = sum(len(one["content"].removesuffix(prompt.CROWDED)) + loop.FRAME for one in results)
    assert took <= given.limits.step_chars - loop.OWN + 2  # the loop's own lines stand in what is kept for them


def test_the_size_of_a_context_counts_what_stands_around_each_result() -> None:
    """It is never under what the gateway counts for the next request, or a hand-off would come late."""

    def second(handoff: int) -> tuple[int, str]:
        """The tokens of the request after a step of many calls, and how it ends."""
        script, counts = Model(calls(*[("search", {"query": "q"})] * 36), says("An answer.")), list[int]()

        def counted(body: dict[str, Any], until: float, piece: Any) -> dict[str, Any]:
            answer = script(body, until, piece)
            counts.append(answer["usage"]["prompt_tokens"])
            wrote = round(len(json.dumps(answer["choices"][0]["message"])) / script.rate)
            return answer | {"usage": answer["usage"] | {"completion_tokens": wrote}}

        given, client = profile("window-32k", context={"handoff_tokens": handoff}), navigation.Navigation(graph(small))
        [*_] = loop.run(loop.Turn("q", "c", READER, "a@1", given, 32_000, MOST, counted, client, Kept()))
        return counts[1], script.sent[1]["messages"][-1]["content"]

    size, said = second(20_000)
    assert not said.endswith(prompt.HANDOFF)
    assert second(size - 1)[1].endswith(prompt.HANDOFF)


def test_a_reply_with_more_calls_than_a_step_can_answer_is_left_out_and_asked_for_again() -> None:
    many = lambda n: calls(*[("search", {"query": "q"})] * n)  # noqa: E731
    model = Model(many(37), many(36), says("An answer."))  # 5,400 characters, of which each takes 148 at the least
    _, kept = turned(model, profile("window-32k"), window=32_000)
    assert marks(kept) == [(1, "again", {"reason": "crowded"})]
    assert [m["content"] for m in model.sent[1]["messages"][2:]] == [prompt.CROWDED]
    assert len(model.sent[2]["messages"]) == 3 + 1 + 36
    assert len([step for step in kept.rows if isinstance(step, ToolStep)]) == 36


def test_a_call_that_cannot_be_made_is_a_result() -> None:
    deep = '{"query":' + "[" * 40 + "]" * 40 + "}"
    wrong = ("{", "[1]", "[" * 100_000, deep, '{"query": "q", "k": NaN}', '{"query": "q", "k": 1e999}', {})
    model = Model(calls(("look", {}), *(("search", given) for given in wrong)), says("An answer."))
    _, kept = turned(model)
    results = [json.loads(one["content"])["error"] for one in model.sent[1]["messages"][-8:]]
    assert [one["code"] for one in results] == ["unknown_tool"] + ["invalid_arguments"] * 7
    assert "the tools are search, read, " in results[0]["message"] and all(
        "JSON object" in one["message"] for one in results[1:-1]
    )
    steps = [step for step in kept.rows if isinstance(step, ToolStep)]
    assert sorted((step.seq, step.tool, step.outcome) for step in steps) == [
        (1, "look", "error"), *((n, "search", "error") for n in range(2, 9))
    ]  # fmt: skip
    for step in steps:  # what was no JSON object is shown as an empty one
        valid("agent", "ToolStep", step.model_dump(mode="json"))
        assert step.input == {}


def test_the_model_is_told_when_the_graph_moved_on() -> None:
    epochs = iter([3, 4, 4])
    model = Model(*(calls(("search", {"query": f"q{n}"})) for n in range(3)), says("An answer."))
    _, kept = turned(model, None, lambda path, body: found(basis=BASIS | {"epoch": next(epochs)}))
    assert marks(kept) == [(2, "basis", {"before": 3, "epoch": 4})] and kept.basis and kept.basis.epoch == 4
    told = [prompt.MOVED in body["messages"][-1]["content"] for body in model.sent]
    assert told == [False, False, True, False]
    epochs = iter([5, 4])  # of two results of a step, the newer
    model = Model(calls(("search", {"query": "a"}), ("search", {"query": "b"})), says("An answer."))
    _, kept = turned(model, None, lambda path, body: found(basis=BASIS | {"epoch": next(epochs)}))
    assert marks(kept) == [(1, "basis", {"before": 3, "epoch": 5})]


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
    said = loop.repeated(listed, ["chunk:2"], 1_000)
    assert "not read chunk:1, chunk:3, chunk:4, chunk:5, chunk:6, chunk:7, which" in said.content


def part(*chunks: int, left: int) -> dict[str, Any]:
    """Navigation's answer to a reading of a scope that holds these chunks and `left` more."""
    whole = extract("The text.")
    whole["extracts"] = [extract("The text.", chunk)["extracts"][0] for chunk in chunks]
    return whole | {"truncated": left > 0, "left": {"documents": left, "chunks": left}}


@pytest.mark.parametrize("given", [{}, {"refs": ["chunk:1"]}, {"refs": ["chunk:5"]}])  # read before, or made up
def test_a_scope_is_read_on_by_the_same_call_until_nothing_of_it_is_left(given: dict[str, Any]) -> None:
    sent, pages = list[dict[str, Any]](), iter([part(1, 2, left=2), part(3, left=1), part(4, left=0)])
    again = calls(("read", {"scope": SCOPE} | given))
    model = Model(calls(("read", {"scope": SCOPE})), *[again] * 3, says("An answer."))
    turned(model, None, lambda path, body: sent.append(body) or next(pages))
    above = [{"not": {"in": [f"chunk:{n}" for n in range(1, most)]}} for most in (3, 4)]
    assert [body["scope"]["all"][1:] for body in sent] == [[], above[:1], above[1:]]
    assert not any("refs" in body for body in sent)
    told = [body["messages"][-1]["content"] for body in model.sent[1:]]
    assert ["Not finished: 2 passages" in told[0], "Not finished: 1 passages" in told[1]] == [True, True]
    assert "Not finished" not in told[2] and prompt.REPEATED in told[3]


def test_a_scope_too_wide_to_be_read_to_its_end_is_read_on_too() -> None:
    sent, pages = list[dict[str, Any]](), iter([part(1, left=900), part(2, left=899)])
    model = Model(*[calls(("read", {"scope": SCOPE}))] * 2, says("An answer."))
    turned(model, None, lambda path, body: sent.append(body) or next(pages))
    assert len(sent) == 2 and "Narrow it" in model.sent[1]["messages"][-1]["content"]


def test_a_call_whose_result_was_cut_for_room_is_run_again_where_there_is_more() -> None:
    one = calls(("search", {"query": "q", "k": 50}))
    crowd = calls(*[("search", {"query": "q", "k": 50})], *[("search", {"query": f"q{n}"}) for n in range(5)])
    for first, then, times in ((crowd, one, 2), (one, crowd, 1)):
        sent, model = list[str](), Model(first, then, says("An answer."))
        turned(model, None, lambda path, body, sent=sent: sent.append(body["query"]) or found(50))
        assert sent.count("q") == times


def test_a_turn_opens_with_the_passages_nearest_to_its_question_and_to_the_one_before() -> None:
    sent = list[tuple[str, dict[str, Any]]]()

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        sent.append((path, body))
        return found(2) if path == "search" else part(1, 2, left=0) if "refs" in body else part(3, left=0)

    before = f"What is A{'?' * 1_990}"
    kept = Kept(earlier=[Earlier(before, "answered", None), Earlier("Before it?", "answered", None)])
    model = Model(calls(("read", {"scope": SCOPE})), says("It is so [chunk:2]."))
    turned(model, profile(context=NEAREST), answer, kept, question="And who, OR what, made it?")
    asked = f"{before}\nAnd who, or what, made it?"[
        -2_000:
    ]  # as much of the one before as one may hold, and one search
    assert [(path, body.get("query"), body.get("k"), body.get("refs"), body.get("around")) for path, body in sent] == [
        ("search", asked, 20, None, None),
        ("chunks:read", None, None, ["chunk:1", "chunk:2"], 0),
        ("chunks:read", None, None, None, 0),
    ]
    assert sent[2][1]["scope"]["all"][1:] == [{"not": {"in": ["chunk:1", "chunk:2"]}}]  # which stand in the opening
    first = model.sent[0]["messages"][1]["content"]
    title, line = "\n\n# The passages nearest to the question\n\n", f"\n\n{prompt.BEYOND}"
    assert catalogue.DATED not in first  # which is of what the model reads itself
    assert first.endswith(line) and first.split(title)[1].count('"The text."') == 2
    steps = [(step.tool, step.call) for step in kept.steps if isinstance(step, ToolStep)]
    assert steps == [("map", 0), ("search", 0), ("read", 0), ("read", 1)]
    assert kept.answer and [one.ref for one in kept.answer.citations] == ["chunk:2"] and kept.answer.grounded


@pytest.mark.parametrize(("room", "listed"), [(20_000, 0), (1_039, 2)])  # nothing found, and no room for a result
def test_a_turn_with_no_passage_to_open_with_is_told_of_none(room: int, listed: int) -> None:
    sent, model = list[str](), Model(says("An answer."))
    given = profile(context={"nearest_chars": room})
    _, kept = turned(model, given, lambda path, body: sent.append(path) or found(listed))
    first = model.sent[0]["messages"][1]["content"]
    assert sent == (["search"] if room > 2_000 else [])
    assert [step.tool for step in kept.steps if isinstance(step, ToolStep)] == ["map", *sent]  # and no call that fails
    assert "The passages nearest" not in first and prompt.BEYOND not in first


def test_a_turn_whose_opening_cannot_be_read_begins_without_it() -> None:
    def fails(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "search":
            return found()
        raise httpx.ReadTimeout("late")

    model = Model(says("An answer."))
    _, kept = turned(model, profile(context=NEAREST), fails)
    first = model.sent[0]["messages"][1]["content"]
    assert "The passages nearest" not in first and prompt.BEYOND not in first and kept.answer


def test_a_call_that_may_come_to_something_else_is_run_again() -> None:
    call, whole = ("search", '{"query": "q"}'), Result("{}")
    refused, cut = replace(whole, error={"code": "x", "message": ""}), replace(whole, more_from=5_000)
    told = lambda *had, bound=4_000: loop.answered([loop.Had(call, one) for one in had], call, bound)  # noqa: E731
    assert told(refused) is None  # which may hold after another
    assert told(whole) is whole and told(whole, refused) is whole
    assert (told(cut), told(cut, bound=5_000), told(cut, whole, bound=5_000)) == (cut, None, whole)
    assert told(replace(whole, more_from=0)) is None  # it goes on
    assert loop.answered([loop.Had(("describe", "{}"), whole)], ("describe", "{}"), 4_000) is None
    assert loop.answered([loop.Had(None, whole)], call, 4_000) is None  # the loop's own


def test_what_a_model_writes_is_kept_as_the_database_takes_it_and_no_longer_than_a_row_holds() -> None:
    model = Model(calls(("search", {"query": "a\0b\ud800"}), say="x\0" * 3000, think="y" * 5000), says("An answer."))
    given, kept = turned(model)
    assert not any("\0" in one.text for one in given if isinstance(one, TurnDelta))
    think, said, call = kept.rows
    assert isinstance(think, WordsStep) and isinstance(said, WordsStep) and isinstance(call, ToolStep)
    assert (len(think.text), len(said.text), "\0" in said.text) == (4000, 4000, False)
    assert call.input == {"query": "a\ufffdb?"} and call.outcome == "ok"  # and is so asked of the tool
    assert model.sent[1]["messages"][2]["content"] == "x\0" * 3000  # the history keeps it whole


def test_a_turn_that_was_stopped_begins_no_other_call() -> None:
    asked_of, kept = list[dict[str, Any]](), Kept()

    def stops(path: str, body: dict[str, Any]) -> dict[str, Any]:
        asked_of.append(body)
        kept.stop = kept.writes  # its reader cancels as the first call runs
        return found()

    model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(5)]), says("An answer."))
    with pytest.raises(Stopped):
        turned(model, profile(limits={"parallel": 1}), stops, kept)
    assert (len(asked_of), len(model.sent)) == (1, 1)


# The answer's sources (§7.5).

UNREAD, READ = says("A is so [chunk:9], and B [chunk:1]."), says("A is so [chunk:2], and B [chunk:1].")


def test_an_answer_whose_marks_hold_is_stored_as_it_is_with_its_sources_numbered() -> None:
    model = Model(LOOK, READ)
    _, kept = turned(model)
    answer = kept.answer
    assert answer and (answer.text, answer.grounded, answer.removed) == (READ["message"]["content"], True, 0)
    assert [(one.n, one.ref, one.chunk_id) for one in answer.citations] == [(1, "chunk:2", 2), (2, "chunk:1", 1)]
    assert len(model.sent) == 2 and marks(kept) == []


def test_an_answer_with_a_mark_that_fails_is_written_once_more() -> None:
    model = Model(LOOK, UNREAD, READ)
    given, kept = turned(model)
    assert kept.answer == given[-1] and given[-1].text == READ["message"]["content"] and given[-1].grounded
    assert marks(kept) == [(2, "repair", {"failed": 1})]
    _, before, last = model.sent
    assert last["messages"][: len(before["messages"])] == before["messages"] and last["tools"] == before["tools"]
    *_, answered, line = last["messages"]
    assert answered["content"] == UNREAD["message"]["content"] and line["role"] == "user"
    assert "not read: chunk:9." in line["content"] and "No tool can be called" in line["content"]
    assert asked(model)[-1] == ("none", 16_384)  # the answer may itself have needed the higher cap


def test_a_second_miss_is_stored_without_its_marks() -> None:
    model = Model(LOOK, UNREAD, says("A is so [chunk:9], or so [3]."))
    _, kept = turned(model)
    answer = kept.answer
    assert answer and (answer.text, answer.grounded, answer.removed) == ("A is so, or so.", False, 2)
    assert (answer.citations, len(model.sent)) == ([], 3)
    for marks_alone in ("[chunk:9]", "[chunk:2]."):
        _, kept = turned(Model(LOOK, UNREAD, says(marks_alone)))
        assert kept.answer and (kept.answer.text, kept.answer.removed) == ("A is so, and B [chunk:1].", 1)


def test_an_answer_is_not_lost_where_the_gateway_fails_its_repair() -> None:
    script = Model(LOOK, UNREAD)

    def failing(body: dict[str, Any], until: float, piece: Any) -> dict[str, Any]:
        if len(script.sent) == 2:
            raise JobFailed("upstream_error", "the model is out of reach", True)
        return script(body, until, piece)

    kept, client = Kept(), navigation.Navigation(graph(small))
    [*_] = loop.run(loop.Turn("q", "c", READER, "a@1", profile(), 200_000, MOST, failing, client, kept))
    answer = kept.answer
    assert answer and (answer.text, answer.grounded, answer.removed) == ("A is so, and B [chunk:1].", False, 1)
    assert kept.usage.calls == 2


@pytest.mark.parametrize("nothing", [CUT, EMPTY])
def test_a_repair_that_is_no_answer_is_asked_for_once_more_and_then_the_first_answer_is_kept(nothing: Reply) -> None:
    model = Model(LOOK, UNREAD, nothing, READ)
    _, kept = turned(model)
    assert kept.answer and kept.answer.grounded and asked(model)[2:] == [("none", 16_384)] * 2
    assert [code for _, code, _ in marks(kept)] == ["repair", "again"]

    model = Model(LOOK, UNREAD, nothing)
    _, kept = turned(model)
    answer = kept.answer
    assert answer and (answer.text, answer.grounded, answer.removed) == ("A is so, and B [chunk:1].", False, 1)
    assert len(model.sent) == 4 == kept.usage.calls


def test_an_answer_is_not_lost_where_its_repair_breaks_off_twice() -> None:
    _, kept = turned(model := Model(LOOK, UNREAD, BROKEN))
    assert len(model.sent) == 4 and kept.answer and kept.answer.text == "A is so, and B [chunk:1]."


def test_an_answer_at_a_budget_s_end_is_repaired_in_its_own_context_and_the_calls_stay_bounded() -> None:  # criterion 3
    script = [LOOK] * 4 + [CUT, UNREAD, EMPTY, UNREAD]  # of five steps two are kept: three replies, the notes, the end
    model = Model(*script)
    _, kept = turned(model, profile(budget={"steps": 5}))
    assert len(model.sent) == 5 + 3 and [choice for choice, _ in asked(model)[4:]] == ["none"] * 4
    _, first, again, last = model.sent[4:]
    assert again["messages"] == last["messages"] and again["messages"][: len(first["messages"])] == first["messages"]
    assert [m["role"] for m in again["messages"][len(first["messages"]) :]] == ["assistant", "user"]
    answer = kept.answer
    assert answer and (answer.partial, answer.grounded, answer.removed) == (True, False, 1)


def test_what_a_repair_is_told_of_is_bounded() -> None:
    model = Model(LOOK, says(" ".join(f"[chunk:{n}{'0' * 200}]" for n in range(9, 99))), READ)
    turned(model)
    said = model.sent[-1]["messages"][-1]["content"]
    assert len(said) + loop.FRAME <= REPAIR and "leave out" in said and "…" in said


# The window (§3.2).


@pytest.mark.parametrize("name", WINDOWS)
def test_each_shipped_profile_fits_its_window_with_the_tools_and_the_text_it_sends(name: str) -> None:
    given = Profile.model_validate(SHIPPED[name])
    assert given.unfit(WINDOWS[name], MOST, loop.fixed(given)) is None
    assert "footnote" in loop.system(given)  # an answer may hold none, and a note that is opened shows its own


@pytest.mark.parametrize("name", WINDOWS)
def test_each_shipped_profile_is_told_to_read_what_is_listed_and_to_give_the_newest_value_first(name: str) -> None:
    said = " ".join(loop.system(profile(name)).split())
    assert "state nothing from it but read the passage" in said and "how a passage begins" not in said
    assert "the first sentence of the answer gives the newest with its date" in said and "none of them current" in said


def test_a_text_that_a_corpus_was_asked_under_is_not_edited() -> None:
    said = prompt.system(1, profile("window-200k").tools)
    assert (
        hashlib.sha256(said.encode()).hexdigest() == "ccd87c65f38193e511f9b1230697e2bf0fd8f4680f4080f6122a6ef576501bc2"
    )


@pytest.mark.parametrize(
    ("rule", "window", "most", "changed"),
    [
        (1, 184_000, MOST, {}),
        (2, 200_000, MOST, {"context": {"handoff_tokens": 60_000}}),
        (2, 200_000, MOST, {"context": {"nearest_chars": 200_000}}),
        (3, 200_000, MOST, {"context": {"notes_chars": 400_000}}),
        (4, 200_000, 7_999, {}),
    ],
)
def test_a_profile_that_breaks_a_rule_is_told_which(rule: int, window: int, most: int, changed: Any) -> None:
    given = profile(**changed)
    said = given.unfit(window, most, loop.fixed(given))
    assert said and said["rule"] == rule and said["needs"] > said["holds"]


def test_the_answer_at_a_budget_s_end_is_counted_with_the_request_of_its_repair() -> None:
    given = profile(context={"notes_chars": 400_000})
    said = given.unfit(200_000, MOST, fixed := loop.fixed(given))
    asked = QUESTION + NOTE + given.context.index_chars + given.context.recall_chars + 400_000 + LOG_TAIL
    assert said and said["needs"] == round((fixed + asked + REPAIR) / 2.2 + 2 * given.limits.output_tokens)


@pytest.mark.parametrize("early", [False, True])
@pytest.mark.parametrize("name", WINDOWS)
def test_no_request_passes_the_window_whatever_the_model_asks_for(name: str, early: bool) -> None:  # criterion 6
    """`early`: the model answers where it was to write its notes, when its context is at its largest. The session is at
    every bound that it has."""
    given, window = Profile.model_validate(SHIPPED[name]), WINDOWS[name]
    rate = given.context.chars_per_token
    sizes = []

    def characters(body: dict[str, Any]) -> int:
        """What the model is sent: each text, and the JSON around it."""
        said = [len(m["content"]) + len(json.dumps(m | {"content": ""})) for m in body["messages"]]
        return sum(said) + len(json.dumps(body.get("tools", []), ensure_ascii=False))

    def greedy(body: dict[str, Any], until: float, piece: Any) -> dict[str, Any]:
        prompt_tokens = round(characters(body) / rate)
        sizes.append(prompt_tokens + body["max_tokens"])
        turn, most = len(sizes), body["max_tokens"] * rate - 400
        read = ("read", {"refs": ["chunk:1"], "max_chars": 10**6})
        if turn % 3 == 0:
            read = ("notes", {"command": "view", "path": "findings/n-0.md"})
        each = len(json.dumps(calls(read)["message"]["tool_calls"][0]))
        many = [1, 4, 30, round(most // each)][turn % 4]  # as many as a step answers, and as a reply can hold
        if body.get("tool_choice") != "auto" or (early and prompt.HANDOFF in body["messages"][-1]["content"]):
            reply = says("z" * round(most) + " [chunk:99]" * 30)
        else:
            reply = calls(*[read] * many, say="z" * round(most - many * each))
        cut = turn % 12 == 5 and not early  # never beside a reply of too many calls, which is none either
        reply = CUT if cut else reply
        message = {"role": "assistant"} | {k: v for k, v in reply["message"].items() if v is not None}
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": body["max_tokens"]}
        return {
            "model": "m",
            "choices": [{"message": message, "finish_reason": reply["finish_reason"]}],
            "usage": usage,
        }

    card = top(*(node(n) for n in range(1, 1000)))

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found(20) if path == "search" else extract("y" * body["max_chars"])

    kept, client = full(), navigation.Navigation(graph(answer, card))
    heavy = {"sources": [{"id": f"s{n}", "resource": "chunk:1"} for n in range(80)]}
    heavy |= {"scope": {"all": [{"mentions": ["entity:7"] * 170}]}}
    kept.held["findings/n-0.md"] = note("findings/n-0.md", "\n".join(f"| {n}[^s{n}] |" for n in range(80)), **heavy)
    turn = loop.Turn("q" * 2000, "c", READER, "a@1", given, window, MOST, greedy, client, kept)
    turn.notes.wrote = dict.fromkeys(kept.held)  # as if by this turn: what it is answered from holds as many as it may
    [*_] = loop.run(turn)
    told = [code for _, code, _ in marks(kept)]
    assert max(sizes) <= window and "repair" in told and ("handoff" in told) is not early
