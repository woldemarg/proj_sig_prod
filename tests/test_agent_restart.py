"""A context that is left (docs/agent/04 §7.4): what was read in it is written down by the loop, whatever the model asks
for at that moment, and the next one goes on from there; and so does the answer at a budget's end."""

import json
from typing import Any

import pytest
from agenttest import (
    BASIS,
    BROKEN,
    CUT,
    EMPTY,
    LOOK,
    MOST,
    READS,
    SCOPE,
    SHIPPED,
    WINDOWS,
    Model,
    calls,
    extract,
    found,
    full,
    marks,
    note,
    part,
    profile,
    says,
    turned,
)
from ig_agent import catalogue, held, loop, prompt
from ig_agent.ledger import Ledger
from ig_agent.opening import closing, noting, reopening
from ig_agent.profile import NOTE, Profile
from ig_agent.results import Result
from ig_agent.transcript import Answer, Basis, Earlier, StepRef, ToolStep
from ig_agent.workspace import Workspace
from ig_common.worker import JobFailed

SMALL = {  # two readings of `long` pass it
    "context": {"handoff_tokens": 20_000},
    "limits": {"output_tokens": 1000, "step_chars": 16_000},
}
FOUND = "- A: what it is [chunk:1]\n- B: made up [chunk:9]"
KEPT = "- A: what it is [chunk:1]\n- B: made up (no source holds)"  # less the mark that names nothing


def long(path: str, body: dict[str, Any]) -> dict[str, Any]:
    return found() if path == "search" else extract("word " * 2600, int(body["refs"][0][6:]))


def said(model: Model, sent: int) -> str:
    return str(model.sent[sent]["messages"][-1]["content"])


def noted(kept: Any) -> list[ToolStep]:
    return [step for step in kept.rows if isinstance(step, ToolStep) and step.tool == "notes"]


def pages(*parts: tuple[int, ...]) -> Any:
    """Navigation that gives these `parts` of a scope in turn, two of which pass `SMALL`, and what it was sent."""

    def given(path: str, body: dict[str, Any]) -> dict[str, Any]:
        sent.append(body)
        more = part(*parts[len(sent) - 1], left=2)
        for one in more["extracts"]:
            one["text"] = "word " * (2600 // len(more["extracts"]))
        return more

    sent = list[dict[str, Any]]()
    return given, sent


def test_a_model_that_writes_no_note_goes_on_from_what_it_read() -> None:
    model = Model(*READS, says(FOUND), LOOK, says("A is so [chunk:1]."))
    _, kept = turned(model, profile(**SMALL), long)
    assert [one.get("effort") for one in model.sent] == [None, None, "none", None, None]
    system, asked = model.sent[2]["messages"]
    assert system["content"] == prompt.NOTING and "tools" not in model.sent[2]
    assert model.sent[2]["max_tokens"] == MOST  # it holds what a whole context gave
    assert asked["content"].startswith("The question:\n\nWhat is said of A?")
    assert asked["content"].endswith(prompt.NOTE_DOWN) and asked["content"].count("[chunk:1] word word") == 1

    [step] = noted(kept)
    assert (step.call, step.outcome, step.input["path"]) == (3, "ok", "findings/read-1.md")
    kept_note = kept.held["findings/read-1.md"]
    assert kept_note.body == KEPT and [one.resource for one in kept_note.sources] == ["chunk:1"]
    assert (kept_note.title, kept_note.basis) == ("Read for: What is said of A?", Basis.model_validate(BASIS))

    system, opened = model.sent[3]["messages"]  # nothing of the first context but what it opened with, and its calls
    assert system == model.sent[0]["messages"][0] and opened["content"].endswith(prompt.RESUMED)
    assert json.dumps(KEPT)[1:-1] in opened["content"] and "word word" not in opened["content"]
    log = opened["content"].split("# Your last calls\n\n")[1].split("\n\n")[0].split("\n")
    assert [line.split(" ", 3)[3] for line in log] == [
        f'`notes {{"command":"create","path":"findings/read-1.md"}}`: {len(KEPT)} chars, 1 sources',
        *(f'`read {{"refs":["chunk:1"],"around":{n}}}`: 1 documents, 1 chunks, 13000 chars' for n in (2, 1)),
        "`map {}`: 2 nodes, 2 cards, 14 documents, 210 chunks",
    ]
    [mark] = marks(kept)
    assert mark[:2] == (3, "handoff") and mark[2]["tokens"] > 20_000
    assert kept.answer and not kept.answer.partial and kept.answer.notes == ["findings/read-1.md"]
    assert [one.ref for one in kept.answer.citations] == ["chunk:1"]


def test_a_scope_is_read_on_after_a_restart_from_where_it_was_left() -> None:
    given, sent = pages((1, 2), (3,), (4,))
    again = calls(("read", {"scope": SCOPE}))
    model = Model(again, again, says("- A [chunk:1]"), again, says("An answer [chunk:1]."))
    turned(model, profile(**SMALL), given)
    less = lambda most: [{"not": {"in": [f"chunk:{n}" for n in range(1, most)]}}]  # noqa: E731
    assert [one["scope"]["all"][1:] for one in sent] == [[], less(3), less(4)]
    assert model.sent[2]["effort"] == "none" and "effort" not in model.sent[3]  # the third is of another context


def test_what_could_not_be_written_down_is_read_again() -> None:
    for lost in (EMPTY, BROKEN, CUT):
        turn = profile(**SMALL)
        model = Model(*READS, lost, READS[0], says("A [chunk:1]."), says("A [chunk:1]."))
        if lost is BROKEN:
            model.script = (*READS, lost, lost, *model.script[3:])
        _, kept = turned(model, turn, long)
        assert kept.answer and kept.answer.text == "A [chunk:1]."
        assert len(noted(kept)) == (lost is CUT)  # as far as it came
        assert kept.usage.calls == len(model.sent) - (lost is BROKEN)  # it is a call as any other
        given, sent = pages((1, 2), (3,), (1, 2))
        again = calls(("read", {"scope": SCOPE}))
        script = [again, again, lost, *([lost] if lost is BROKEN else []), again, says("A [chunk:1].")]
        turned(Model(*script), turn, given)
        assert sent[2]["scope"] == SCOPE and len(sent) == 3  # none of it is passed over


def test_what_the_notes_refuse_is_read_again_too(monkeypatch: pytest.MonkeyPatch) -> None:
    no = Result('{"error":1}', error={"code": "conflict", "message": ""})
    monkeypatch.setattr(Workspace, "run", lambda *_: no)
    given, sent = pages((1, 2), (3,), (1, 2))
    again = calls(("read", {"scope": SCOPE}))
    _, kept = turned(Model(again, again, says(FOUND), again, says("A [chunk:1].")), profile(**SMALL), given)
    assert [one.outcome for one in noted(kept)] == ["error"] and sent[2]["scope"] == SCOPE


def test_a_request_for_notes_stays_in_the_window() -> None:
    model = Model(*READS, says(FOUND), says("A is so [chunk:1]."))
    turned(model, profile(**SMALL), long, window=40_000, most=40_000)
    asks = model.sent[2]
    assert MOST < asks["max_tokens"] <= 40_000 - len(json.dumps(asks["messages"])) / 2.2


def test_a_reply_that_was_nothing_before_a_restart_is_not_counted_after_it() -> None:
    def dense(body: dict[str, Any]) -> Any:
        model.rate = 0.5  # the server counts more tokens than the loop reckoned with
        return CUT

    def usual(body: dict[str, Any]) -> Any:
        model.rate = 2.2
        return says(FOUND)

    model = Model(READS[0], dense, usual, CUT, says("A is so [chunk:1]."))
    _, kept = turned(model, profile(**SMALL), long)
    assert [code for _, code, _ in marks(kept)] == ["again", "handoff", "again"]
    assert kept.answer and kept.answer.text == "A is so [chunk:1]."


def test_a_budget_s_end_is_answered_from_what_was_read_and_what_was_written_of_it() -> None:
    model = Model(LOOK, READS[0], says("- A: from it [chunk:1]"), says("A is so [chunk:1]."))
    _, kept = turned(model, profile(budget={"steps": 4}))
    assert [one.get("effort") for one in model.sent] == [None, None, "none", None]
    assert "- A: from it [chunk:1]" in said(model, 3) and "[chunk:1] The text." in said(model, 3)
    whole = prompt.WHOLE.format(what="your notes and the passages", keeping=", and say what is missing in it")
    assert whole in said(model, 3)
    assert kept.answer and kept.answer.partial and kept.usage.calls == 4


def test_a_restart_that_leaves_two_calls_goes_straight_to_the_answer() -> None:
    model = Model(*READS, says(FOUND), says("An answer."))
    _, kept = turned(model, profile(**SMALL, budget={"steps": 5, "notice": 1.0}), long)
    assert len(model.sent) == 4 and [mark[1] for mark in marks(kept)] == ["budget"]
    assert kept.answer and kept.answer.partial


def test_an_answer_after_a_restart_is_written_from_the_notes_and_the_passages() -> None:
    then, draft = calls(("read", {"refs": ["chunk:2"]})), says("A [chunk:1]. I will look for B.")
    model = Model(*READS, says(FOUND), then, draft, says("A [chunk:1], B [chunk:2]."))
    _, kept = turned(model, profile(**SMALL), long, question="What is said of A, and in chunk:2?")
    assert [mark[1] for mark in marks(kept)] == ["handoff", "again"] and len(model.sent) == 6
    assert json.dumps(KEPT)[1:-1] in said(model, 5) and "[chunk:2] word" in said(model, 5)
    assert "[chunk:1] word" not in said(model, 5)
    assert kept.answer and [one.ref for one in kept.answer.citations] == ["chunk:1", "chunk:2"]


def test_an_answer_given_as_a_context_begins_is_written_from_all_the_notes_of_the_turn() -> None:
    def longer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found() if path == "search" else extract("word " * 2800, 1)

    notes = [says("\n".join(f"- {n}.{at} {'a' * 80} [chunk:1]" for at in range(70))) for n in (1, 2, 3)]
    script = [one for note in notes for one in (*READS, note)]
    model = Model(*script, says("Of 3 [chunk:1]."), says("Of all [chunk:1]."))
    given = profile(**SMALL | {"context": {"handoff_tokens": 22_000}})
    _, kept = turned(model, given, longer)
    assert "- 3.69 aa" in said(model, 9) and "- 1.0 aa" not in said(model, 9)  # what the draft was an answer to
    asked = said(model, 10)
    assert all(f"- {n}.{at} aa" in asked for n in (1, 2, 3) for at in (0, 69))
    assert "# Your draft of the answer\n\nOf 3 [chunk:1]." in asked
    assert prompt.WHOLE.format(what="your notes", keeping=prompt.DRAFTED) in asked
    assert "The passages that you have read" not in asked and kept.answer and kept.answer.text == "Of all [chunk:1]."


def test_an_answer_of_a_context_that_was_never_left_is_not_written_from_notes() -> None:
    own = [
        ("notes", {"command": "create", "path": f"findings/{n}.md", "title": n, "content": f"{n} [chunk:1]"})
        for n in "ab"
    ]
    _, kept = turned(model := Model(LOOK, calls(*own), says("Of A [chunk:1].")), profile(), long)
    assert len(model.sent) == 3 and {"findings/a.md", "findings/b.md"} < {*kept.held}
    turned(model := Model(LOOK, says("Nothing.")), profile(), long)  # nor is one of a turn that has none
    assert len(model.sent) == 2


@pytest.mark.parametrize("name", WINDOWS)
def test_where_the_notes_outgrow_the_answer_those_of_the_first_contexts_stand_in_it(name: str) -> None:
    context = Profile.model_validate(SHIPPED[name]).context
    made = [note(f"findings/read-{n}.md", f"- {n} {'a' * 4000} [chunk:1]") for n in range(1, 60)]
    space = Workspace([*made, note("plan.md", "P")], "agent:a@1")
    space.wrote = dict.fromkeys(one.path for one in made)
    asked = closing("q", space, [], [], context, "The passages of the last.")
    shown = [n for n in range(1, 60) if f"- {n} aa" in asked]
    assert shown == [*range(1, len(shown) + 1)] and 3 < len(shown) < 59  # the passages of the last stand there too
    assert "findings/read-59.md" in asked.split("Not shown: ")[1]


def test_a_server_that_takes_no_request_without_reasoning_is_asked_with_it() -> None:
    def refuses(body: dict[str, Any]) -> Any:
        assert body["effort"] == "none"
        raise JobFailed("invalid_request", "no such effort", retryable=False)

    _, kept = turned(model := Model(CUT, refuses, says("A is so.")))  # a step
    assert [one.get("effort") for one in model.sent] == [None, "none", None] and kept.usage.calls == 2
    assert model.sent[2] == {key: value for key, value in model.sent[1].items() if key != "effort"}
    model = Model(*READS, refuses, says(FOUND), LOOK, says("A [chunk:1]."), says("A is so [chunk:1]."))
    _, kept = turned(model, profile(**SMALL), long)  # the notes
    assert [step.outcome for step in noted(kept)] == ["ok"] and kept.answer
    with pytest.raises(JobFailed):  # one that asks for reasoning and is refused is not sent again
        turned(model := Model(lambda body: refuses({"effort": "none"})))
    assert len(model.sent) == 1
    model = Model(LOOK, READS[0], refuses, says(FOUND), CUT, refuses, says("A is so [chunk:1]."))
    _, kept = turned(model, profile(budget={"steps": 4}))  # an answer
    assert kept.answer and kept.answer.text == "A is so [chunk:1]."


def test_a_line_that_comes_again_and_again_is_kept_once() -> None:
    marks_of, rows = "thought\n" * 2579, "| a | b |\n| a | b |\n\n- A [chunk:1]\n- B\n- B\n- B\n- B of it"
    _, kept = turned(Model(*READS, says(f"{marks_of}{FOUND}"), says(f"{marks_of}{rows}")), profile(**SMALL), long)
    assert [note.body for path, note in kept.held.items() if path != "plan.md"] == [f"thought\n{KEPT}"]
    once = "| a | b |\n| a | b |\n\n- A [chunk:1]\n- B\n- B of it"  # twice is no round, and three times is one
    assert kept.answer and kept.answer.text == f"thought\n{once}"


def test_what_is_written_down_is_what_the_tools_gave_and_not_where_they_found_it() -> None:
    def had(tool: str, content: str, **more: Any) -> held.Had:
        return held.Had((tool, "{}"), Result(content, **more))

    text = extract("One.", 1)["extracts"]
    read = Result("{}", extracts=[catalogue.by_chunk(one) for one in text])
    refused = had("facet", '{"error":1}', error={"code": "x", "message": ""})
    of = text[0]["document"]
    shown = [{"document": of, "text": {"chunk:1": "O… and more"}}, {"document": of, "text": {"chunk:2": "T…"}}]
    searched = had("search", '{"results":1}', excerpts=shown)
    given = held.material([held.Had(None, read), searched, had("facet", '{"counts":2}'), refused])
    assert "\n[chunk:1] One.\n[chunk:2] T…\n" in given and "O…" not in given  # of one that was read, the whole
    assert given.endswith('## `facet {}`\n{"counts":2}') and "results" not in given
    assert held.material([had("search", "{}")]) == ""
    parts = [{"document": of, "text": {"chunk:2": text}} for text in ("T is…", "…made of W", "T is…")]
    twice = held.material([had("search", "{}", excerpts=parts[:2]), had("search", "{}", excerpts=parts[2:])])
    assert "\n[chunk:2] T is… …made of W" in twice  # two searches show two parts of one


def test_what_a_search_showed_is_written_down_too_and_nothing_is_asked_for_where_nothing_came() -> None:
    model = Model(LOOK, LOOK, says("- A: what it is [chunk:2]"), says("An answer."))
    _, kept = turned(model, profile(budget={"steps": 4}))
    assert "[chunk:2] Snippet 2." in said(model, 2) and '"snippet"' not in said(model, 2)
    assert kept.held["findings/read-1.md"].body == "- A: what it is [chunk:2]"  # it may be cited
    model = Model(LOOK, LOOK, says("Nothing is said of A."), says("An answer."))
    one = turned(model, profile(budget={"steps": 4}))[1].held["findings/read-1.md"]
    assert one.body == "Nothing is said of A." and one.scope and str(one.scope).count("chunk:") == 2
    model = Model(LOOK, LOOK, says("An answer."))
    turned(model, profile(budget={"steps": 4}), lambda path, body: found(0))
    assert len(model.sent) == 3 and not any(one.get("effort") for one in model.sent)


def test_a_turn_that_never_writes_down_what_it_read_or_found_ends_by_its_budget() -> None:
    def looks(body: dict[str, Any], found_alone: bool) -> Any:
        if body.get("tool_choice") != "auto":
            return EMPTY if "effort" in body else says("Nothing.")
        n = len(model.sent)
        around = {"refs": ["chunk:1"], "around": 1 + n % 2}
        return calls(("search", {"query": f"q{n}"}) if found_alone else ("read", around))

    def much(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found(20) if path == "search" else long(path, body)

    for found_alone, room, answer in (
        (False, 12_000, much),
        (True, 12_000, much),
        (True, 1000, lambda path, body: found(0)),  # with nothing to write down no call is counted for it
    ):  # a context is left at each look
        model = Model(lambda body, alone=found_alone: looks(body, alone))
        _, kept = turned(model, profile(context={"handoff_tokens": room}, budget={"steps": 20}), answer)
        assert len(model.sent) == kept.usage.calls <= 20 and kept.answer and kept.answer.text == "Nothing."
        assert [code for _, code, _ in marks(kept)].count("handoff") >= 8
        assert said(model, 2).endswith(prompt.UNNOTED)  # which no note stands above


def gathered(text: str, read: list[str], *notes: Any, most: int = NOTE, fits: bool = True) -> list[dict[str, Any]]:
    ledger = Ledger(StepRef(ref=ref, read=True, title="T", document=None) for ref in read)
    space = Workspace([note("plan.md", "P"), *notes], "agent:a@1")
    made = []
    for one in space.gathered("Which\n\x02 are there?", text, read, ledger, most):
        assert space.run(one, ledger, None, list, 1000).error is None or not fits
        made.append(one)
    return made


def test_a_text_longer_than_a_note_is_kept_in_several_that_go_on_from_each_other() -> None:
    row = f"- {'a' * 90} [chunk:1]"
    made = gathered("\n".join([row] * 200), ["chunk:1"], note("findings/read-1.md", "A [chunk:1]."))
    assert [one["path"] for one in made] == [f"findings/read-{n}.md" for n in (2, 3, 4)]
    assert [one.get("continues") for one in made] == [None, "findings/read-2.md", "findings/read-3.md"]
    assert sum(one["content"].count(row) for one in made) == 200 and all(len(one["content"]) <= NOTE for one in made)
    assert all(len(one["content"]) <= 1000 for one in gathered("\n".join([row] * 50), ["chunk:1"], most=900))
    [whole] = gathered(f"{'b' * 9000} [chunk:1]", ["chunk:1"])  # a line that no note holds is cut
    assert len(whole["content"]) < NOTE


def test_a_block_that_a_text_repeats_is_kept_once() -> None:
    round_of = "\n\n".join(f"## T, {n}\nNothing of it." for n in range(9))  # a line may stand again, in another block
    [one] = gathered("\n\n".join(["## T\nA [chunk:1].", *[round_of] * 200]), ["chunk:1"])
    assert one["content"] == f"## T\nA [chunk:1].\n\n{round_of}\n\n## T, 0\nNothing of it."
    apart = (
        "## T\n\nA [chunk:1].\n\n## U\n\nB [chunk:1].\n\n## T\n\n- It was stopped [chunk:1].\n\n## V\n\nB [chunk:1]."
    )
    assert gathered(apart, ["chunk:1"])[0]["content"] == apart  # a title of two documents, a line said of two things


def test_that_nothing_was_found_is_kept_with_what_was_looked_through() -> None:
    [one] = gathered("No passage tells of it.", ["chunk:1", "chunk:2"])
    assert one["scope"] == {"all": [{"in": ["chunk:1", "chunk:2"]}]}
    assert "scope" not in gathered("A [chunk:2].", ["chunk:1", "chunk:2"])[0] and gathered(" \n", ["chunk:1"]) == []
    [one] = gathered("A [chunk:2] and [chunk:9].\nB [chunk:9].", ["chunk:2"])
    assert one["content"] == "A [chunk:2] and.\nB. (no source holds)"  # which a line says that has no other
    [one] = gathered("Nothing is said of it.", [f"chunk:{10**7 + n}" for n in range(300)])
    assert len(one["scope"]["all"][0]["in"]) == 100  # as many as the scope that a note may keep has room for


def test_the_oldest_note_of_the_loop_gives_way_where_a_session_has_as_many_as_it_may() -> None:
    old = [note(f"findings/read-{n}.md", "A [chunk:1].", status="draft" if n > 1 else "stable") for n in (3, 1, 2)]
    old = [one.model_copy(update={"updated_at": one.updated_at.replace(year=2000 + n)}) for n, one in enumerate(old)]
    held = [*old, *(note(f"findings/n-{n}.md", "A [chunk:1].") for n in range(196))]
    [gone, made] = gathered("B [chunk:1].", ["chunk:1"], *held)  # with the plan they are 200
    assert gone == {"command": "delete", "path": "findings/read-3.md"} and made["path"] == "findings/read-4.md"
    last = [old[1], *(note(f"findings/n-{n}.md", "A [chunk:1].") for n in range(198))]  # an answer used that one
    assert gathered("B [chunk:1].", ["chunk:1"], *last) == []
    full = Workspace([note("plan.md", "P"), old[0], *last[1:]], "agent:a@1")
    full.wrote = {old[0].path: None}  # nor does one of this turn give way
    assert [*full.gathered("q", "B [chunk:1].", ["chunk:1"], Ledger([]), NOTE)] == []
    held = [note(f"findings/n-{n}.md", "A [chunk:1].") for n in range(198)]
    assert [one["command"] for one in gathered("B [chunk:1].", ["chunk:1"], *held)] == ["create"]


@pytest.mark.parametrize(
    ("spare", "others", "gone"), [(3, 196, 3), (3, 194, 1), (3, 193, 0), (2, 197, None), (1, 198, None)]
)
def test_old_notes_give_way_only_where_the_whole_text_is_kept(spare: int, others: int, gone: int | None) -> None:
    rows = "\n".join([f"- {'a' * 90} [chunk:1]"] * 200)  # of three notes
    old = [note(f"findings/read-{n}.md", "A [chunk:1].") for n in range(1, spare + 1)]
    held = [*old, *(note(f"findings/n-{n}.md", "A [chunk:1].") for n in range(others))]  # and the plan
    made = [(one["command"], one["path"]) for one in gathered(rows, ["chunk:1"], *held)]
    if gone is None:
        assert made == []
    else:
        lost = [("delete", one.path) for one in sorted(old, key=lambda one: one.updated_at)][:gone]
        assert made == [*lost, *(("create", f"findings/read-{n}.md") for n in (4, 5, 6))]


def test_what_the_loop_writes_is_kept_as_the_database_takes_it() -> None:
    [one] = gathered("A\0 is so [chunk:1].", ["chunk:1"])
    assert one["title"] == "Read for: Which are there?"
    space = Workspace([note("plan.md", "P")], "agent:a@1")
    space.run(one, Ledger([StepRef(ref="chunk:1", read=True, title="T", document=None)]), None, list, 1000)
    assert space.notes["findings/read-1.md"].body == "A\ufffd is so [chunk:1]."


@pytest.mark.parametrize("name", WINDOWS)
def test_of_a_long_text_a_context_that_goes_on_is_shown_the_last_part_and_told_of_the_rest(name: str) -> None:
    given = Profile.model_validate(SHIPPED[name])
    turn = loop.Turn("q", "c", None, "a@1", given, WINDOWS[name], 8192, None, None, full())  # type: ignore[arg-type]
    made = gathered("\n".join([f"- {'a' * 90} [chunk:1]"] * 200), ["chunk:1"], most=turn.room // 6)
    space = Workspace([note(one["path"], one["content"]) for one in made] + [note("plan.md", "p" * 2000)], "agent:a@1")
    space.wrote = dict.fromkeys(one["path"] for one in made)
    before = [Earlier("q" * 200, "answered", Answer(text="a" * 9000))]
    opened = reopening("q" * 200, "", space, before, [], given.context, turn.room)
    shown = [one["path"] for one in made if json.dumps(one["content"])[1:-1] in opened]
    assert shown and shown == [one["path"] for one in made][-len(shown) :]
    assert all(one["path"] in opened.split("Not shown: ")[1] for one in made[: -len(shown)])


@pytest.mark.parametrize("name", WINDOWS)
def test_a_context_that_goes_on_holds_the_notes_and_a_step_beside_them(name: str) -> None:
    given = Profile.model_validate(SHIPPED[name])
    store = full()
    space = Workspace(store.notes(), "agent:a@1")
    space.wrote = dict.fromkeys(space.notes)
    most = loop.Turn("q", "c", None, "a@1", given, WINDOWS[name], 8192, None, None, store).room  # type: ignore[arg-type]
    limits, rate = given.limits, given.context.chars_per_token
    beside = loop.fixed(given) + len(prompt.RESUMED) + limits.step_chars + limits.output_tokens * rate
    assert most + beside <= given.context.handoff_tokens * rate  # with a step and a reply it is not left at once
    card = "c" * (given.context.card_chars - 100)
    opened = reopening("q" * 2000, card, space, store.earlier(), [], given.context, most)
    assert len(opened) <= most and 0 < len(opened) - opened.index("# Your notes\n") <= most // 2  # the rest to read in
    few = Workspace([note("plan.md", "P"), note("findings/a.md", "A [chunk:1].")], "agent:a@1")
    few.wrote = dict.fromkeys(few.notes)
    opened = reopening("q", card, few, [], [], given.context, most)
    assert "A [chunk:1]." in opened and card in opened and len(opened) <= most


def test_the_notes_of_a_question_that_follows_another_are_written_with_it() -> None:
    before = [Earlier("Which are there?", "answered", Answer(text="A and B."))]
    text = noting("And the second?", before, "[chunk:1] One.", profile().context)
    assert "Question 1: Which are there?" in text and "[chunk:1] One." in text
