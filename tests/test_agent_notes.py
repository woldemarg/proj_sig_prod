"""The notes in the agent's loop (docs/agent/03 §8, 04 §7.4, §7.5; plan A5.7): what a context opens with, what a
hand-off and a budget's end carry, and what an answer includes."""

import json

import pytest
from agenttest import (
    BASIS,
    EMPTY,
    LOOK,
    WINDOWS,
    Kept,
    Model,
    calls,
    extract,
    found,
    full,
    marks,
    note,
    profile,
    says,
    turned,
)  # fmt: skip
from ig_agent import loop, prompt
from ig_agent.opening import Earlier, closing, opening
from ig_agent.profile import LOG_TAIL, NOTE, QUESTION
from ig_agent.transcript import Answer, Basis, Inclusion, StoredNote, ToolStep
from ig_agent.workspace import Workspace
from ig_common.http import ApiError

BRIEF = {"steps": 3}  # a step, the reply that writes the notes, the answer
WRITE = ("notes", {"command": "create", "path": "findings/t.md", "title": "T", "description": "The table.",
                   "body": "| a [chunk:1] |"})  # fmt: skip
TABLE = "Here it is:\n\n[[findings/t.md]]"


def earlier(*notes: StoredNote, before: list[Earlier] | None = None) -> Kept:
    """The store of a turn whose session has these notes and turns."""
    kept = Kept(earlier=before)
    kept.held = {one.path: one for one in notes}
    return kept


def first(model: Model, sent: int = 0) -> str:
    return str(model.sent[sent]["messages"][1]["content"])


def outcomes(kept: Kept) -> list[tuple[str, str]]:
    return [(step.tool, step.outcome) for step in kept.steps if isinstance(step, ToolStep)]


def test_a_turn_opens_with_the_plan_the_index_and_what_was_asked_before() -> None:
    model = Model(says("An answer."))
    _, kept = turned(model)
    assert [*kept.held] == ["plan.md"] and kept.held["plan.md"].generated.by == "agent:agent@1"
    assert "- [Plan](plan.md): What is said of A?" in first(model) and "## Left to look at" in first(model)
    assert "Earlier" not in first(model) and "last calls" not in first(model)

    table = [Inclusion(path="findings/t.md", under="findings/t.md", title="Of rows", body="| a |")]
    before = [
        Earlier("Why did it fail?", "failed", None),
        Earlier("And the second?", "answered", Answer(text=f"The second is B [chunk:1].\n\n{TABLE}", inclusions=table)),
        Earlier("Which are there?", "answered", Answer(text="A and B.")),
    ]
    model = Model(says("An answer."))
    turned(model, kept=earlier(*kept.held.values(), before=before), question="And the third of those?")
    said = first(model)
    assert said.startswith("The question:\n\nAnd the third of those?\n\n# Your notes, index.md")
    assert "Asked: And the second?\n\nAnswered: The second is B [chunk:1]." in said
    assert "[[findings/t.md]] (Of rows)" in said and "| a |" not in said  # as its mark, with the note's title
    assert said.endswith("Asked too:\n- Why did it fail? (failed)\n- Which are there? (answered)")


def test_a_note_may_cite_what_the_same_reply_reads() -> None:
    first_note = ("notes", WRITE[1] | {"path": "findings/a.md", "body": "A [chunk:2]."})
    script = calls(first_note, WRITE, ("read", {"refs": ["chunk:1"]}))
    _, kept = turned(Model(script, says("An answer.")))
    assert sorted(outcomes(kept)) == [("notes", "error"), ("notes", "ok"), ("read", "ok")]
    assert [*kept.held] == ["plan.md", "findings/t.md"] and kept.held["findings/t.md"].basis == Basis(**BASIS)
    [refusal] = [step.error for step in kept.steps if isinstance(step, ToolStep) and step.error]
    assert "not read: chunk:2" in refusal.message


def test_a_hand_off_goes_on_from_the_notes() -> None:
    long = lambda path, body: found() if path == "search" else extract("word " * 3000)  # noqa: E731
    reads = calls(("read", {"refs": ["chunk:1"]}))
    model = Model(reads, reads, calls(WRITE, ("search", {"query": "q"})), says(TABLE))
    _, kept = turned(model, profile(context={"handoff_tokens": 16_000}), long)
    assert outcomes(kept) == [("read", "ok"), ("read", "ok"), ("notes", "ok"), ("search", "error")]
    said = first(model, 3)
    assert "- [T](findings/t.md): The table." in said
    assert 'notes {"command":"create","path":"findings/t.md"}: 15 chars, 1 sources' in said  # not what it wrote
    answer = kept.answer
    assert answer and [(one.path, one.body) for one in answer.inclusions] == [("findings/t.md", "| a [chunk:1] |")]
    assert [one.ref for one in answer.citations] == ["chunk:1"] and answer.grounded and not answer.partial
    assert answer.notes == ["findings/t.md"] and kept.held["findings/t.md"].status == "stable"


def test_a_budget_s_end_is_answered_from_the_notes_written_and_those_opened() -> None:
    held = note("findings/old.md", "Of an earlier turn[^s].", sources=[{"id": "s", "resource": "chunk:1"}])
    other = note("findings/other.md", "Which this turn did not open.", scope={"all": []})
    opens = ("notes", {"command": "view", "path": "findings/old.md"})
    model = Model(calls(opens, ("read", {"refs": ["chunk:1"]})), calls(WRITE), says("From them [chunk:1]."))
    _, kept = turned(model, profile(budget=BRIEF), kept=earlier(held, other))
    said = first(model, 2)
    assert said.endswith(prompt.ANSWER) and said.count('"body":') == 2 and "did not open" not in said
    assert said.index("| a [chunk:1] |") < said.index("Of an earlier turn[^s].")
    assert '"footnotes":{"^s":"chunk:1"}' in said  # an answer cites it by what it stands for
    assert "(findings/other.md)" in said  # in the index
    answer = kept.answer
    assert answer and answer.partial and answer.notes == ["findings/t.md", "findings/old.md"]


def test_a_turn_that_gives_no_answer_keeps_its_notes() -> None:
    kept = Kept()
    with pytest.raises(ApiError, match="no answer twice"):
        turned(Model(calls(("read", {"refs": ["chunk:1"]})), calls(WRITE), EMPTY), profile(budget=BRIEF), kept=kept)
    assert [*kept.held] == ["plan.md", "findings/t.md"] and kept.answer is None


def test_the_mark_of_a_note_that_is_not_there_is_repaired_and_then_taken_out() -> None:
    reads, wrong = calls(("read", {"refs": ["chunk:1"]}), WRITE), TABLE.replace("t.md", "none.md")
    model = Model(reads, says(wrong), says(TABLE))
    _, kept = turned(model)
    assert "no note to include: findings/none.md" in model.sent[-1]["messages"][-1]["content"]
    assert kept.answer and kept.answer.text == TABLE and kept.answer.grounded and len(kept.answer.inclusions) == 1
    _, kept = turned(Model(reads, says(wrong), says(wrong)))
    answer = kept.answer
    assert answer and (answer.text.strip(), answer.grounded, answer.removed) == ("Here it is:", False, 1)
    assert not answer.inclusions and marks(kept) == [(2, "repair", {"failed": 1})]


def test_the_model_is_told_when_the_graph_moved_on_since_its_notes() -> None:
    old = note("findings/t.md", "A [chunk:1].", basis=Basis(epoch=2, run_id=None))
    for held, told in ((earlier(old), True), (earlier(note("findings/t.md", "A.", basis=Basis(**BASIS))), False)):
        model = Model(LOOK, says("An answer."))
        _, kept = turned(model, kept=held)
        assert (prompt.MOVED in model.sent[1]["messages"][-1]["content"]) == told
        assert marks(kept) == ([(1, "basis", {"before": 2, "epoch": 3})] if told else [])


# What the window's rules count (§3.2).


@pytest.mark.parametrize("name", WINDOWS)
def test_no_part_of_an_opening_passes_what_the_rules_count_for_it(name: str) -> None:
    context, held = profile(name).context, full()
    space, before = Workspace(held.notes(), "agent:a@1"), held.earlier()
    space.wrote = dict.fromkeys(space.notes)
    log = [ToolStep(seq=n, call=1, tool="search", input={"query": "q" * 900}, outcome="ok") for n in range(10)]
    asked, near = QUESTION + NOTE + context.index_chars + context.recall_chars, 1500  # `near`: a line that did not fit
    said = opening("q" * QUESTION, space, before, log, context)
    assert asked < len(said) + near and len(said) <= asked + LOG_TAIL + loop.WORDS
    said = closing("q" * QUESTION, space, before, context)
    assert context.notes_chars - NOTE < len(said) - asked + near
    assert len(said) <= asked + context.notes_chars + loop.WORDS
    parts = said.split("\n\n# ")
    assert [one.partition("\n")[0] for one in parts[1:]] == [
        "Your notes, index.md", "Your plan, plan.md", "Earlier in this conversation", "Your notes",
    ]  # fmt: skip
    recalled = parts[3]
    assert "… (cut)\n\nAnswered: aaa" in recalled and recalled.count("… (cut)") >= 2
    assert context.recall_chars // 2 - 100 < recalled.count("a") - 10 <= context.recall_chars // 2


def test_earlier_turns_that_do_not_fit_are_left_out_the_oldest_first() -> None:
    context = profile("window-32k").context
    before = [Earlier(f"Question {n} {'x' * 100}", "cancelled", None) for n in range(40)]
    said = opening("q", Workspace([note("plan.md", "P")], ""), before, [], context).split(
        "# Earlier in this conversation\n\n"
    )[1]
    assert len(said) <= context.recall_chars and "Question 0 " in said and "Question 39 " not in said
    assert said.count("(cancelled)") == said.count("Question ") > 10


def test_the_tools_that_are_sent_are_the_profile_s() -> None:
    model = Model(says("An answer."))
    turned(model)
    sent = [one["function"] for one in model.sent[0]["tools"]]
    assert [(one["name"], one["strict"]) for one in sent] == [(name, False) for name in ("search", "read", "notes")]
    assert json.dumps(sent).count('"$defs"') == 1  # the grammar of a scope stands in the first
