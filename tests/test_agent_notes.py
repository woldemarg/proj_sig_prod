"""The notes in the agent's loop (docs/agent/03 §8, 04 §7.4, §7.5; plan A5.7): what a context opens with, what a
hand-off and a budget's end carry, and what an answer includes."""

import json
from typing import Any

import pytest
from agenttest import (
    BASIS,
    BROKEN,
    EMPTY,
    LOOK,
    READS,
    WINDOWS,
    Kept,
    Model,
    Reply,
    calls,
    extract,
    full,
    marks,
    note,
    profile,
    says,
    turned,
)  # fmt: skip
from ig_agent import catalogue, loop, prompt, workspace
from ig_agent.ledger import Ledger
from ig_agent.opening import TITLED, closing, noting, opening, recalled, reopening
from ig_agent.profile import LOG_TAIL, NOTE, QUESTION
from ig_agent.transcript import Answer, Basis, Citation, Earlier, Inclusion, StepRef, StoredNote, ToolStep
from ig_agent.workspace import MOST, Workspace
from ig_common.worker import JobFailed

BRIEF = {"steps": 3}  # a step, what it read written down, the answer
WRITE = ("notes", {"command": "create", "path": "findings/t.md", "title": "T",
                   "content": "| a [chunk:1] |"})  # fmt: skip
TABLE = "Here it is:\n\n[[findings/t.md]]"


def earlier(*notes: StoredNote, before: list[Earlier] | None = None) -> Kept:
    """The store of a turn whose session has these notes and turns."""
    kept = Kept(earlier=before)
    kept.held = {one.path: one for one in notes}
    return kept


def first(model: Model, sent: int = 0) -> str:
    return str(model.sent[sent]["messages"][1]["content"])


def results(model: Model, sent: int) -> list[Any]:
    """What the calls of the last reply before a request gave."""
    said = model.sent[sent]["messages"]
    last = max(n for n, one in enumerate(said) if one["role"] == "assistant")
    return [json.loads(one["content"]) for one in said[last + 1 :] if one["role"] == "tool"]


def outcomes(kept: Kept) -> list[tuple[str, str]]:
    return [(step.tool, step.outcome) for step in kept.rows if isinstance(step, ToolStep)]


def test_a_turn_opens_with_the_index_and_what_was_asked_before_and_with_no_plan_that_is_empty() -> None:
    model = Model(says("An answer."))
    _, kept = turned(model)
    assert [*kept.held] == ["plan.md"] and kept.held["plan.md"].generated.by == "agent:agent@1"
    assert "plan.md" not in first(model) and "# Your notes, index.md" not in first(model)
    assert "Earlier" not in first(model) and "last calls" not in first(model)

    table = [Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| a |")]
    before = [
        Earlier("Which are there?", "answered", Answer(text="A and B.")),
        Earlier("And the second?", "answered", Answer(text=f"The second is B [chunk:1].\n\n{TABLE}", inclusions=table)),
        Earlier("Why did it fail?", "failed", None),
    ]
    model = Model(says("An answer."))
    held = [*kept.held.values(), note("findings/t.md", "T")]
    turned(model, kept=earlier(*held, before=before), question="And the third of those?")
    said = first(model)
    assert said.startswith("The question:\n\nAnd the third of those?\n\n# The top of the map\n\n{")
    assert said.index("# The top of the map") < said.index("# Your notes, index.md")
    first_ = "Question 1: Which are there?\n\nAnswer 1: A and B."  # in the order they were asked
    last = "Question 2: And the second?\n\nAnswer 2: The second is B [chunk:1]."
    assert f"{prompt.EARLIER}{prompt.OPENED}\n\n3. Why did it fail? (failed)\n\n{first_}\n\n{last}" in said
    assert "Here it is:\n\n\n\n| a |" in said and "(Of rows)" not in said  # with the table that it included


@pytest.mark.parametrize("last", [False, True])
def test_an_answer_before_is_shown_with_its_tables_where_it_fits_so_and_else_with_their_marks(last: bool) -> None:
    table = [Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| a |\n" * 100)]
    turns = [Earlier("Which?", "answered", Answer(text=TABLE, inclusions=table))]
    turns += [] if last else [Earlier("And then?", "answered", Answer(text="B."))]
    said = {most: recalled(turns, most) for most in range(600, 2000)}
    least = next(most for most, one in said.items() if one.count("| a |") == 100)
    for most, one in said.items():
        assert (one.count("| a |") == 100) is (most >= least) and "(cut)" not in one and len(one) <= most
        assert ("[[findings/t.md]] (Of rows)" in one) is (most < least)
    assert least == len(said[least]) + 80 > 600  # all that is left but the line of the rest


def test_a_table_takes_no_room_from_an_answer_before_it() -> None:
    table = [Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| a |\n" * 100)]
    turns = [Earlier("First?", "answered", Answer(text="A" * 500))]
    turns += [Earlier("Which?", "answered", Answer(text=TABLE, inclusions=table))]
    turns += [Earlier("Then?", "answered", Answer(text="C" * 500))]
    for most in range(1500, 2500, 10):
        said = recalled(turns, most)
        assert "A" * 500 in said and "C" * 500 in said
    assert "[[findings/t.md]] (Of rows)" in recalled(turns, 1500) and said.count("| a |") == 100


def test_the_room_that_the_answers_leave_goes_to_the_last_table_first() -> None:
    tables = {n: [Inclusion(path="findings/t.md", under="findings/t.md", title="T", body=n * 600)] for n in "xyz"}
    turns = [Earlier("Which?", "answered", Answer(text=TABLE, inclusions=table)) for table in tables.values()]
    shown = []
    for most in range(700, 3000, 10):
        said = recalled(turns, most)
        assert len(said) <= most
        shown.append("".join(n for n in tables if n * 600 in said))
    assert [*dict.fromkeys(shown)] == ["", "z", "yz", "xyz"]


def test_what_was_answered_before_is_a_note_to_read_alone() -> None:
    table = [Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| a |")]
    before = [
        Earlier("Which are there?", "answered", Answer(text="# Them\n\nA and B [chunk:1].")),
        Earlier("Why did it fail?", "failed", None),
        Earlier("And the\nthird?", "answered", Answer(text=f"The third is C.\n\n{TABLE}", inclusions=table)),
    ]
    view = lambda path: ("notes", {"command": "view", "path": path})  # noqa: E731
    change = ("notes", {"command": "str_replace", "path": "answers/1.md", "old": "A", "new": "C"})
    model = Model(
        calls(view("answers/1.md"), view("answers/3.md"), view("answers/2.md"), view("index.md")),
        calls(("notes", {"command": "search", "query": "THIRD"}), change),
        says("An answer."),
    )
    _, kept = turned(model, kept=earlier(before=before))
    assert "## answers" not in str(model.sent[0]["messages"])  # a context lists them apart
    one, three, two, index = results(model, 1)
    assert one == {
        "path": "answers/1.md", "title": "Which are there?", "status": "stable",
        "content": "# Them\n\nA and B [chunk:1].",
    }  # fmt: skip
    assert three["title"] == "And the third?" and three["content"].endswith("Here it is:\n\n\n\n| a |\n\n")
    assert two["error"]["code"] == "not_found"  # it has no answer
    assert index["content"].endswith(
        "## answers\n- [Which are there?](answers/1.md): Which are there?\n"
        "- [And the third?](answers/3.md): The third is C."
    )
    hit, refusal = results(model, 2)
    assert [one["path"] for one in hit["notes"]] == ["answers/3.md"]
    assert "is only read" in refusal["error"]["message"] and [*kept.held] == ["plan.md"]


def test_an_earlier_answer_is_named_by_its_question_and_a_search_gives_the_notes_before_it() -> None:
    cites = [Citation(n=1, ref="chunk:1", title="T", document=None, chunk_id=1)]
    before = [Earlier("Which are there?", "answered", Answer(text="A and B [chunk:1].", citations=cites))]
    model = Model(
        calls(("notes", WRITE[1] | {"content": "A alone [chunk:1]."}), ("read", {"refs": ["chunk:1"]})),
        calls(("notes", {"command": "search", "query": "a"})),
        says("As told in [[answers/1.md]], A is there [chunk:1].\n\n| A | [answers/1.md] |\n\nNot answers/2.md."),
    )
    _, kept = turned(model, kept=earlier(before=before))
    [hits] = results(model, 2)
    assert [one["path"] for one in hits["notes"]][-1] == "answers/1.md" and len(hits["notes"]) > 1
    answer = kept.answer
    assert answer and answer.grounded and not answer.inclusions  # a reader's list of notes has no such path
    assert answer.text == (
        'As told in "Which are there?", A is there [chunk:1].\n\n| A | "Which are there?" |\n\nNot answers/2.md.'
    )


def test_an_answer_does_not_hold_the_earlier_ones_again() -> None:
    before = [Earlier("Which are there?", "answered", Answer(text="A and B [chunk:1]."))]
    reads = calls(("read", {"refs": ["chunk:1"]}))
    marked = says("A [chunk:1]. As before:\n\n[[answers/1.md]]")
    model = Model(reads, marked, marked, says("A and B [chunk:1]."))  # as it ends its look, and as it writes again
    _, kept = turned(model, kept=earlier(before=before))
    asked = model.sent[-1]["messages"][-1]["content"]
    assert f"{workspace.TOLD}: answers/1.md" in asked  # or each would hold all of those before it, twice as much
    assert kept.answer and kept.answer.text == "A and B [chunk:1]." and not kept.answer.inclusions


def test_an_earlier_answer_has_the_tables_that_it_included() -> None:
    cites = [Citation(n=1, ref="chunk:1", title="T", document=None, chunk_id=1)]
    table = Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| A | [chunk:1] |")
    text = "They are:\n\n[[findings/t.md]]\n\nNo more."
    before = [Earlier("Which are there?", "answered", Answer(text=text, citations=cites, inclusions=[table]))]
    views = calls(("notes", {"command": "view", "path": "answers/1.md"}))
    turned(model := Model(views, says("A.")), kept=earlier(before=before))
    assert results(model, 1)[0]["content"] == "They are:\n\n\n\n| A | [chunk:1] |\n\n\n\nNo more."


def test_under_version_3_an_empty_plan_is_not_shown_until_a_line_stands_in_it() -> None:
    views = calls(("notes", {"command": "view"}), ("notes", {"command": "search", "query": "found"}))
    writes = calls(("notes", {"command": "insert", "path": "plan.md", "line": 1, "content": "- x is so [chunk:1]"}))
    for version, shown in ((1, True), (2, True), (3, False)):
        given = profile(prompt={"version": version})
        _, kept = turned(model := Model(views, READS[0], writes, views, says("A.")), given)
        line, listed = "- [Plan](plan.md)", [results(model, n)[0]["content"] for n in (1, 4)]
        assert [("# Your plan, plan.md" in first(model)), (line in first(model)), (line in listed[0])] == [shown] * 3
        assert line in listed[1]
        found = [[one["path"] for one in results(model, n)[1]["notes"]] for n in (1, 4)]
        assert found == [["plan.md"] * shown, ["plan.md"]]
        turned(after := Model(says("A.")), given, kept=kept)  # the session's next turn
        assert "- x is so [chunk:1]" in first(after) and line in first(after)


@pytest.mark.parametrize(
    ("body", "shown"), [("## Found\n\n###### Left", False), ("## Found\n\n#tag", True), ("####### x", True)]
)
def test_a_heading_alone_is_no_line_of_a_plan(body: str, shown: bool) -> None:
    space = Workspace([note("plan.md", "P").model_copy(update={"body": body})], "", keeps_plan=False)
    assert (space.plan() == body, "plan.md" in space.index()) == (shown, shown)


def test_a_draft_is_said_to_be_the_model_s_own_where_there_is_one() -> None:
    space, context = Workspace([note("plan.md", "P")], ""), profile().context
    alone, beside = (closing("q", space, [], [], context, "[chunk:1] A.", draft) for draft in ("", "A is so."))
    assert "The reader has not seen the draft" in beside and "The reader" not in alone


def test_a_request_without_tools_is_not_told_of_one() -> None:
    before = [Earlier("Which are there?", "answered", Answer(text="A and B."))]
    context = profile().context
    for said in (
        closing("q", Workspace([note("plan.md", "P")], ""), before, [], context),
        noting("q", before, "T", context),
    ):
        assert prompt.EARLIER in said and prompt.OPENED not in said


@pytest.mark.parametrize("command", ["insert", "delete", "rename", "deprecate", "create"])
def test_no_command_changes_an_earlier_answer(command: str) -> None:
    more = {
        "insert": {"line": 0, "content": "B"},
        "rename": {"to": "findings/a.md"},
        "deprecate": {"reason": "B"},
        "create": {"title": "T", "content": "B [chunk:1]."},
    }
    space = Workspace([note("plan.md", "P")], "", [Earlier("Which?", "answered", Answer(text="A."))])
    ledger = Ledger([StepRef(ref="chunk:1", read=True, title="T", document=None)])
    done = space.run({"command": command, "path": "answers/1.md"} | more.get(command, {}), ledger, None, list, 1000)
    assert done.error and space.answers["answers/1.md"].body == "A." and [*space.notes] == ["plan.md"]
    assert command == "create" or "is only read" in done.content


def test_an_answer_is_written_beside_the_earlier_ones_that_the_turn_opened() -> None:
    before = [Earlier(f"Question {n}?", "answered", Answer(text=f"Answer of {n} {'x' * 3000}.")) for n in range(1, 4)]
    space = Workspace([note("plan.md", "P")], "", before)
    space.run({"command": "view", "path": "answers/1.md"}, Ledger([]), None, list, 9000)
    said = closing("q", space, before, [], profile("window-32k").context).split("# Your notes\n\n")[1]
    assert '"answers/1.md"' in said and "Answer of 1 " in said and "Answer of 2 " not in said


def test_a_note_may_cite_what_the_same_reply_reads() -> None:
    first_note = ("notes", WRITE[1] | {"path": "findings/a.md", "content": "A [chunk:2]."})
    script = calls(first_note, WRITE, ("read", {"refs": ["chunk:1"]}))
    _, kept = turned(Model(script, says("An answer.")))
    assert sorted(outcomes(kept)) == [("notes", "error"), ("notes", "ok"), ("read", "ok")]
    assert [*kept.held] == ["plan.md", "findings/t.md"] and kept.held["findings/t.md"].basis == Basis(**BASIS)
    [refusal] = [step.error for step in kept.steps if isinstance(step, ToolStep) and step.error]
    assert "not read: chunk:2" in refusal.message


def test_a_context_that_reads_a_second_time_with_nothing_written_down_is_told_so_once() -> None:
    reads = calls(("read", {"refs": ["chunk:1"]}))
    said = lambda model: [str(body["messages"][-1]["content"]).endswith(prompt.KEEP) for body in model.sent]  # noqa: E731
    turned(model := Model(reads, LOOK, reads, LOOK, reads, says("An answer [chunk:1].")))
    assert said(model) == [False, False, False, True, False, False, False]
    turned(model := Model(reads, calls(WRITE), reads, says("An answer [chunk:1].")))
    assert not any(said(model))
    turned(model := Model(reads, calls(("read", {"refs": ["chunk:1"]}), WRITE), says("An answer [chunk:1].")))
    assert not any(said(model))
    plan = calls(
        ("read", {"refs": ["chunk:1"]}),
        ("notes", {"command": "str_replace", "path": "plan.md", "old": "## Found", "new": "## Found\n\nSome."}),
    )
    refused = calls(("read", {"refs": ["chunk:1"]}), ("notes", {"command": "create", "path": "a"}))
    for idle in (
        plan,
        refused,
        calls(("read", {"refs": ["chunk:1"]}), ("notes", {"command": "view", "path": "plan.md"})),
    ):
        turned(model := Model(reads, idle, says("An answer [chunk:1].")))  # nothing of what was read is in the notes
        assert said(model) == [False, False, True, False]
    turned(model := Model(reads, reads, says("An answer [chunk:1].")), profile(budget={"steps": 5, "notice": 0.3}))
    assert said(model)[2] and "Left for this question" in model.sent[2]["messages"][-1]["content"]  # both are said
    turned(
        model := Model(reads, reads, says("A [chunk:1]."), says("An answer [chunk:1].")), profile(budget={"steps": 4})
    )
    assert not any(said(model))


def test_a_context_goes_on_from_the_notes_of_the_model_too() -> None:
    long = lambda path, body: extract("word " * 2600)  # noqa: E731
    model = Model(READS[0], calls(WRITE), READS[1], says("- B [chunk:1]"), says(TABLE))
    small = {"context": {"handoff_tokens": 20_000}, "limits": {"output_tokens": 1000, "step_chars": 16_000}}
    _, kept = turned(model, profile(**small), long)
    assert outcomes(kept) == [("read", "ok"), ("notes", "ok"), ("read", "ok"), ("notes", "ok")]
    said = first(model, 4)
    assert "- [T](findings/t.md): T" in said and "| a [chunk:1] |" in said and "- B [chunk:1]" in said
    assert '`notes {"command":"create","path":"findings/t.md"}`: 15 chars, 1 sources' in said  # not what it wrote
    answer = kept.answer
    assert answer and [(one.path, one.body) for one in answer.inclusions] == [("findings/t.md", "| a [chunk:1] |")]
    assert [one.ref for one in answer.citations] == ["chunk:1"] and answer.grounded and not answer.partial
    assert answer.notes == ["findings/t.md", "findings/read-1.md"] and kept.held["findings/t.md"].status == "stable"


def test_a_budget_s_end_is_answered_from_the_notes_written_and_those_opened() -> None:
    held = note("findings/old.md", "Of an earlier turn[^s].", sources=[{"id": "s", "resource": "chunk:1"}])
    other = note("findings/other.md", "Which this turn did not open.", scope={"all": []})
    opens = ("notes", {"command": "view", "path": "findings/old.md"})
    model = Model(calls(opens, ("read", {"refs": ["chunk:1"]})), says("- A [chunk:1]"), says("From them [chunk:1]."))
    _, kept = turned(model, profile(budget=BRIEF), kept=earlier(held, other))
    said = first(model, 2)
    assert said.endswith(catalogue.DATED) and said.count('"content":') == 2 and "did not open" not in said
    assert said.index("- A [chunk:1]") < said.index("Of an earlier turn[^s].")
    assert '"footnotes":{"^s":"chunk:1"}' in said  # an answer cites it by what it stands for
    assert "(findings/other.md)" in said  # in the index
    answer = kept.answer
    assert answer and answer.partial and answer.notes == ["findings/read-1.md", "findings/old.md"]


def test_what_is_written_down_is_asked_for_again_where_it_breaks_off() -> None:
    reads = calls(("read", {"refs": ["chunk:1"]}))
    _, kept = turned(Model(reads, BROKEN, says("A [chunk:1]."), says("So it is [chunk:1].")), profile(budget=BRIEF))
    assert kept.answer and kept.answer.grounded and kept.answer.notes == ["findings/read-1.md"]


def test_a_note_is_written_though_the_turn_s_time_is_over(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [0.0]
    monkeypatch.setattr(loop, "clock", lambda: now[0])

    def late(body: dict[str, Any]) -> Reply:
        now[0] += 10_000
        return calls(WRITE, ("search", {"query": "q"}))

    reads, down = calls(("read", {"refs": ["chunk:1"]})), says("- A [chunk:1]")
    _, kept = turned(Model(reads, late, down, says("From them [chunk:1].")))
    assert outcomes(kept) == [("read", "ok"), ("search", "error"), ("notes", "ok"), ("notes", "ok")]
    assert kept.answer and kept.answer.partial


def test_a_model_that_only_writes_notes_is_not_told_that_it_was_given_passages() -> None:
    turned(model := Model(calls(WRITE), calls(WRITE), says("An answer.")))
    assert len(model.sent) == 3 and not any(prompt.BEYOND in json.dumps(body) for body in model.sent)


def test_a_turn_that_gives_no_answer_keeps_its_notes() -> None:
    kept = Kept()
    with pytest.raises(JobFailed, match="answered no text"):
        turned(Model(READS[0], says("A [chunk:1]."), EMPTY), profile(budget=BRIEF), kept=kept)
    assert [*kept.held] == ["plan.md", "findings/read-1.md"] and kept.answer is None


def test_a_reference_that_an_answer_leaves_bare_is_a_source_of_it_and_is_held_to_the_rule() -> None:
    reads = calls(("read", {"refs": ["chunk:1"]}))
    _, kept = turned(Model(reads, says("It is A (chunk:1).")))
    answer = kept.answer
    assert answer and answer.text == "It is A ([chunk:1])." and [one.ref for one in answer.citations] == ["chunk:1"]
    wrong = says("It is A (chunk:1) or B (chunk:9).")
    model = Model(reads, wrong, wrong, says("It is A [chunk:1]."))  # the draft, the answer and its repair
    turned(model)
    assert "not read: chunk:9" in model.sent[-1]["messages"][-1]["content"]


def test_the_mark_of_a_note_that_is_not_there_is_repaired_and_then_taken_out() -> None:
    reads, wrong = calls(("read", {"refs": ["chunk:1"]}), WRITE), "Here it is [chunk:1]:\n\n[[findings/none.md]]"
    model = Model(reads, says("A draft."), says(wrong), says(TABLE))
    _, kept = turned(model)
    assert "no note to include: findings/none.md" in model.sent[-1]["messages"][-1]["content"]
    assert kept.answer and kept.answer.text == TABLE and kept.answer.grounded and len(kept.answer.inclusions) == 1
    _, kept = turned(Model(reads, says("A draft."), says(wrong), says(wrong)))
    answer = kept.answer
    assert answer and (answer.text.strip(), answer.grounded, answer.removed) == ("Here it is [chunk:1]:", False, 1)
    assert not answer.inclusions and marks(kept)[1:] == [(3, "repair", {"failed": 1})]
    _, kept = turned(
        Model(reads, says("A draft."), says(f"{TABLE}\n\nAnd C [chunk:9]."), says("[chunk:1]"))
    )  # the marks alone came back
    assert kept.answer and kept.answer.text.startswith(TABLE) and len(kept.answer.inclusions) == 1


def test_an_answer_is_kept_whose_mark_of_a_missing_note_stood_beside_a_failed_source() -> None:
    wrong = "The answer [chunk:1].\n\n[[findings/none.md]] [chunk:999]"
    _, kept = turned(Model(calls(("read", {"refs": ["chunk:1"]})), says(wrong), says(wrong)))
    answer = kept.answer
    assert answer and (answer.text.strip(), answer.grounded, answer.removed) == ("The answer [chunk:1].", False, 2)


def test_a_write_that_was_refused_at_the_turn_s_end_is_told_to_its_answer() -> None:
    unread = ("notes", WRITE[1] | {"path": "findings/u.md", "content": "| a [chunk:9] |"})
    model = Model(LOOK, calls(WRITE, unread), says("- a [chunk:1]"), says("Nothing was read."))
    turned(model, profile(budget={"steps": 4}))
    said = first(model, 3)
    assert "# Your last calls\n\n- 20" in said and "unread, not read: chunk:9" in said and '"query":"q"' in said


def test_an_answer_includes_a_table_as_long_as_a_workspace_holds() -> None:
    names = [f"findings/n-{n}.md" for n in range(MOST - 1)]
    row = "| a [chunk:1] |\n"
    chain = [note(name, row * (NOTE // len(row)), continues=before, sources=[{"id": "chunk:1", "resource": "chunk:1"}])
             for name, before in zip(names, [None, *names], strict=False)]  # fmt: skip
    events, kept = turned(
        Model(calls(("read", {"refs": ["chunk:1"]})), says(f"All:\n[[{names[0]}]]")), kept=earlier(*chain)
    )
    answer = kept.answer
    assert answer and answer == events[-1] and [one.path for one in answer.inclusions] == names
    assert sum(len(one.body) for one in answer.inclusions) > 1_500_000 and answer.grounded
    assert [one.ref for one in answer.citations] == ["chunk:1"]


def test_the_model_is_told_when_the_graph_moved_on_since_its_notes() -> None:
    old = note("findings/t.md", "A [chunk:1].", basis=Basis(epoch=2, run_id=None))
    new = note("findings/u.md", "A.", basis=Basis(**BASIS))  # the newest basis among the notes counts
    for held, told in ((earlier(old), True), (earlier(new, old), False)):
        model = Model(LOOK, says("An answer."))
        _, kept = turned(model, kept=held)
        assert first(model).endswith(prompt.MOVED) == told  # the card tells of it
        assert prompt.MOVED not in model.sent[1]["messages"][-1]["content"]
        assert marks(kept) == ([(0, "basis", {"before": 2, "epoch": 3})] if told else [])


# What the window's rules count (§3.2).


@pytest.mark.parametrize("name", WINDOWS)
def test_no_part_of_an_opening_passes_what_the_rules_count_for_it(name: str) -> None:
    context, held = profile(name).context, full()
    space, before = Workspace(held.notes(), "agent:a@1"), held.earlier()
    space.wrote = dict.fromkeys(space.notes)
    log = [ToolStep(seq=n, call=1, tool="search", input={"query": "q" * 900}, outcome="ok") for n in range(10)]
    assert reopening("q", "", space, [], log, context, 40_000).count("search {") == 2  # each a whole line
    scope = {"all": [{"mentions": [f"entity:{n}" for n in range(20)]}, {"text": ["the end of it"]}]}
    asks = [ToolStep(seq=1, call=1, tool="read", input={"scope": scope}, outcome="ok")]
    assert "the end of it" in reopening("q", "", space, [], asks, context, 40_000)  # to be asked for again as it was
    asked, near = QUESTION + NOTE + context.index_chars + context.recall_chars, 1500  # `near`: a line that did not fit
    said = opening("q" * QUESTION, "c" * (context.card_chars - TITLED), "", space, before, context)
    assert asked + context.card_chars < len(said) + near + LOG_TAIL
    assert len(said) <= asked + context.card_chars + LOG_TAIL + loop.WORDS
    said = closing("q" * QUESTION, space, before, log, context)
    assert context.notes_chars - NOTE < len(said) - asked - LOG_TAIL + near
    assert len(said) <= asked + LOG_TAIL + context.notes_chars + loop.WORDS
    parts = said.split("\n\n# ")
    assert [one.partition("\n")[0] for one in parts[1:]] == [
        "Your notes, index.md", "Your plan, plan.md", "Earlier in this conversation", "Your last calls", "Your notes",
    ]  # fmt: skip
    assert "Not shown: findings/n-" in parts[-1] and "(cut)" not in parts[-1]  # each note that is shown is whole
    before = parts[3]
    asks = "q" * QUESTION if context.recall_chars // 4 >= QUESTION else "… (cut)"
    assert f"{asks}\n\nAnswer 100: aaa" in before and "Question 99: " not in before  # which would not be whole
    answer = before.split("Answer 100: ")[1]
    assert context.recall_chars // 2 - 100 < answer.count("a") <= context.recall_chars // 2


def test_the_answers_before_are_shown_whole_as_many_as_fit_the_last_first() -> None:
    sizes, asks = (300, 900, 200, 2000, 100, 3000), {n: f"Q{n}{'?' * 60}" for n in range(1, 7)}
    turns = [Earlier(asks[n], "answered", Answer(text=f"{n}" * size)) for n, size in enumerate(sizes, 1)]
    told = {n: f"Question {n}: {asks[n]}\n\nAnswer {n}: {str(n) * size}" for n, size in enumerate(sizes, 1)}
    for most in range(1500, 9500, 50):
        said = recalled(turns, most, prompt.OPENED)
        listed, whole = [n for n in asks if f"{n}. {asks[n]}" in said], [n for n in told if told[n] in said]
        assert len(said) <= most and f"Question 6: {asks[6]}\n\nAnswer 6: 666" in said
        assert ("(cut)" in said) is (6 not in whole)  # the last alone is cut, at half of what they may hold,
        assert 6 in whole or most - len(said) < sizes[5] - most // 2 + 90  # and only where the others leave no more
        assert sorted({*listed, *whole, 6}) == [*asks] and not {*listed} & {*whole, 6}
        assert all(most - len(said) < sizes[n - 1] + 110 for n in listed)  # one that is not here has no room
        assert all(sizes[one - 1] < sizes[n - 1] for n in listed for one in whole if one < n)  # but for a shorter one
    assert whole == [*asks]


def test_earlier_turns_that_do_not_fit_are_left_out_the_oldest_first() -> None:
    context = profile("window-32k").context
    before = [Earlier(f"Question {n} {'x' * 100}", "cancelled", None) for n in range(1, 41)]
    said = opening("q", "", "", Workspace([note("plan.md", "P")], ""), before, context).split(
        "# Earlier in this conversation\n\n"
    )[1]
    assert len(said) <= context.recall_chars and "40. Question 40 " in said and "1. Question 1 " not in said
    listed = [int(line.partition(".")[0]) for line in said.split("\n") if line.endswith("(cancelled)")]
    assert listed == [*range(41 - len(listed), 41)] and len(listed) > 10
    assert f"\n\n({40 - len(listed)} earlier ones are left out here)\n" in said


@pytest.mark.parametrize("name", WINDOWS)
def test_the_tools_and_the_text_that_are_sent_are_the_profile_s(name: str) -> None:
    given = profile(name)
    model = Model(says("An answer."))
    turned(model, given, window=WINDOWS[name])
    sent = [one["function"] for one in model.sent[0]["tools"]]
    strict = {"map", "describe", "find_nodes", "neighbors"}  # those without a scope (§6.3)
    assert [(one["name"], one["strict"]) for one in sent] == [(tool, tool in strict) for tool in given.tools]
    assert json.dumps(sent).count('"$defs"') == 1  # the grammar of a scope stands in the first
    head = model.sent[0]["messages"][0]["content"] + json.dumps(model.sent[0]["tools"], ensure_ascii=False)
    assert loop.fixed(given) == len(head) + loop.WORDS  # what the rules count before a context's parts
    every = {*catalogue.TOOLS} - {"search", "read"}  # words as well as names
    assert {tool for tool in every if f"`{tool}`" in model.sent[0]["messages"][0]["content"]} <= {*given.tools}
