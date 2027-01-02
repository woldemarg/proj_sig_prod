"""What the steps of recorded turns are counted as (tools/agent/steps.py; docs/plans/graph-exploration.md, N3.3)."""

import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import steps
from gatetest import HAIKU, SIZE, TOOK
from ig_agent.results import given

Json = dict[str, Any]
TIMES = {"started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:10Z"}


def ref(name: str, read: bool = False, title: str | None = None) -> Json:
    return {"ref": name, "read": read, "title": title, "document": None}


def tool(call: int, name: str = "search", *refs: Json, failed: str = "", **given: Any) -> Json:
    error = {"code": failed, "message": "m"} if failed else None
    row = {"kind": "tool", "call": call, "tool": name, "input": given, "error": error, "refs": [*refs], "counts": {}}
    return row | SIZE


def mark(call: int, code: str, **details: Any) -> Json:
    return {"kind": "mark", "call": call, "code": code, "details": details}


def turn(calls: int, *rows: Json, text: str = "") -> Json:
    usage = {"model": HAIKU, "calls": calls, "prompt_tokens": 1000 * calls}
    answer = {"text": text, "inclusions": [], "citations": []}
    kept = [row | {"seq": n} for n, row in enumerate(rows)]
    return {"steps": kept, "usage": usage, "agent_profile": "agent:window-64k@0", "answer": answer} | TIMES


def record(of: Json, *credited: set[str], name: str = "q", **asked: Any) -> Json:
    calls = [TOOK] * of["usage"]["calls"]
    asked = {"id": name, "family": "place"} | asked
    return {"asked": asked, "turn": of, "calls": calls, "credited": [*credited], "score": {"recall": None}}


def whole(*records: Json, planted: bool = False, model: str = HAIKU, name: str = "run/arm") -> steps.Pass:
    return steps.Pass(name, model, "window-64k", planted, [*records])


NEW, OLD = tool(1, "search", ref("chunk:1")), tool(2, "search", ref("chunk:1"))
LOOPS = {"path": "findings/read-1.md"}  # where the loop writes down what a context read


def test_a_context_holds_what_the_loop_read_for_it_and_not_what_the_loop_searched_for() -> None:
    own = [tool(0, "map"), tool(0, "search", ref("chunk:1"), ref("chunk:2")), tool(0, "read", ref("chunk:1", True))]
    again, beyond = tool(1, "search", ref("chunk:1")), tool(2, "search", ref("chunk:2"))
    first, second = steps.looked(turn(3, *own, again, beyond))
    assert (first.call, first.empty, first.running) == (1, True, 1)
    assert (second.call, second.empty, second.running) == (2, False, 0)  # the reading had no room for it


def test_the_empty_steps_are_counted_within_a_context_and_a_hand_off_begins_them_anew() -> None:
    notes = tool(3, "notes")
    of = turn(
        6, NEW, OLD, notes, tool(4, "search", failed="repeated"), mark(4, "handoff"), tool(5, "search", ref("chunk:1"))
    )
    assert [(one.call, one.empty, one.running) for one in steps.looked(of)] == [
        (1, False, 0), (2, True, 1), (3, None, 1), (4, True, 2), (5, False, 0),
    ]  # fmt: skip
    several = turn(2, NEW, tool(2, "search", failed="repeated"), tool(2, "facet"))
    assert [one.empty for one in steps.looked(several)] == [False, False]  # a call beside it answered


@pytest.mark.parametrize(
    ("later", "gone"),
    [
        ([mark(2, "budget")], True),
        ([mark(2, "notice"), mark(2, "budget")], True),
        ([mark(2, "basis"), mark(2, "budget")], True),
        ([tool(3, "notes", **LOOPS)] * 2 + [mark(3, "handoff")], True),  # the loop's notes of what the context read
        ([{"kind": "think", "call": 3}, tool(3, "notes", **LOOPS), mark(3, "handoff")], True),  # and its reasoning
        ([{"kind": "think", "call": 3}, mark(3, "budget")], True),  # no note came of them, and no step was left
        ([mark(2, "handoff")], True),
        ([], False),
        ([mark(2, "notice"), tool(3, "search")], False),
        ([tool(3, "notes"), tool(4, "search"), mark(4, "handoff")], False),  # the model's own notes, and a step more
        ([tool(3, "notes", **LOOPS), tool(4, "notes", **LOOPS), mark(4, "handoff")], False),  # its own, then the loop's
        ([tool(3, "notes", path="findings/a.md"), mark(3, "budget")], False),  # its own, as the budget ended
        ([mark(2, "again", reason="cut"), mark(3, "budget")], False),
    ],
)
def test_the_loop_left_a_context_after_a_step_where_a_hand_off_or_a_budget_s_end_follows_it(
    later: list[Json], gone: bool
) -> None:
    assert steps.looked(turn(4, NEW, OLD, *later))[1].left is gone


def test_each_call_of_the_model_is_told_by_the_turn_s_rows() -> None:
    plain = turn(5, NEW, OLD, mark(4, "again", reason="draft"))
    assert steps.roles(plain) == ["step", "step", "answer", "check of a draft", "second writing"]
    back = [NEW, mark(3, "again", reason="unfinished"), tool(4), mark(5, "again", reason="draft")]
    back += [mark(6, "again", reason="draft"), mark(7, "repair"), mark(8, "again", reason="cut")]
    assert steps.roles(turn(9, *back)) == [
        "step", "answer", "check of a draft", "step after a send-back", "answer",  # the second was not checked
        "second writing", "second writing", "repair", "repair",
    ]  # fmt: skip
    handed = [NEW, tool(2, "notes", **LOOPS), mark(2, "handoff"), tool(3, "notes"), tool(4)]
    handed += [mark(5, "again", reason="empty")]
    assert steps.roles(turn(6, *handed)) == ["step", "findings", "step", "step", "reply not kept", "answer"]
    once_more = [NEW, mark(2, "again", reason="draft"), mark(3, "again", reason="cut")]  # the second writing was cut
    assert steps.roles(turn(4, *once_more)) == ["step", "answer", "second writing", "second writing"]
    broken = [NEW, mark(2, "again", reason="broken"), tool(2)]  # a reply that broke off is the same call, asked again
    assert steps.roles(turn(3, *broken)) == ["step", "step", "answer"]
    assert steps.roles(turn(2, NEW, mark(2, "again", reason="broken"))) == ["step", "answer"]
    own = [NEW, tool(2, "notes", **LOOPS), tool(3)]  # the model's own note at such a path, and the loop leaves nothing
    assert steps.roles(turn(4, *own)) == ["step", "step", "step", "answer"]
    refused = [NEW, mark(1, "again", reason="empty")]  # of the request after a step: the step stands
    assert steps.roles(turn(2, *refused)) == ["step", "answer"]


def test_a_draft_that_is_sent_back_is_no_reply_that_was_cut_and_the_steps_after_it_all_say_so() -> None:
    looked_on = [NEW, mark(3, "again", reason="unfinished"), tool(4), tool(5)]
    assert steps.roles(turn(6, *looked_on)) == [
        "step", "answer", "check of a draft", "step after a send-back", "step after a send-back", "answer",
    ]  # fmt: skip
    rewritten = [NEW, mark(3, "again", reason="draft"), mark(5, "again", reason="unfinished"), tool(6)]
    assert steps.roles(turn(7, *rewritten)) == [
        "step", "answer", "check of a draft", "second writing", "check of a draft",  # the second writing's own check
        "step after a send-back", "answer",
    ]  # fmt: skip
    at_once = [NEW, mark(2, "again", reason="draft"), mark(3, "again", reason="unfinished"), tool(4)]
    assert steps.roles(turn(5, *at_once)) == ["step", "answer", "second writing", "step after a send-back", "answer"]


def test_the_request_that_the_loop_makes_as_it_leaves_a_context_is_its_findings_with_a_note_or_without() -> None:
    unnoted = [NEW, mark(2, "handoff"), tool(3)]
    assert steps.roles(turn(4, *unnoted)) == ["step", "findings", "step", "answer"]
    nothing_read = [NEW, mark(1, "handoff"), tool(2)]  # the context had nothing to note: no request was made
    assert steps.roles(turn(3, *nothing_read)) == ["step", "step", "answer"]
    ended = [NEW, tool(2, "notes", **LOOPS), mark(2, "budget")]  # a hand-off that left no step for a context more
    assert steps.roles(turn(3, *ended)) == ["step", "findings", "answer"]
    own = [NEW, tool(2, "notes", path="findings/a.md"), mark(2, "budget")]  # the model's notes as the budget ended
    assert steps.roles(turn(3, *own)) == ["step", "step", "answer"]
    cut = [NEW, mark(1, "again", reason="cut"), mark(1, "handoff")]  # a reply not kept, and the context left after it
    assert steps.roles(turn(1, *cut[1:])) == ["reply not kept"]


def test_after_a_budget_s_end_the_notes_are_the_loop_s_and_the_calls_without_a_row_its_findings_and_the_answer() -> (
    None
):
    noted = [NEW, mark(1, "budget"), tool(2, "notes", **LOOPS), mark(3, "again", reason="cut"), mark(4, "repair")]
    assert steps.roles(turn(5, *noted)) == ["step", "findings", "reply not kept", "answer", "repair"]
    assert steps.roles(turn(3, NEW, mark(1, "budget"))) == ["step", "findings", "answer"]  # they wrote no note
    assert steps.roles(turn(2, NEW, mark(1, "budget"))) == ["step", "answer"]  # the context had nothing to note
    written = [NEW, mark(1, "budget"), mark(2, "again", reason="draft")]  # nor here: the answer, and it once more
    assert steps.roles(turn(3, *written)) == ["step", "answer", "second writing"]
    cut = [NEW, mark(1, "budget"), mark(3, "again", reason="cut")]  # findings without a note, and an answer cut
    assert steps.roles(turn(4, *cut)) == ["step", "findings", "reply not kept", "answer"]
    twice = [NEW, mark(2, "again", reason="empty"), mark(3, "again", reason="nothing"), tool(4, "notes", **LOOPS)]
    assert steps.roles(turn(5, *twice)) == ["step", "reply not kept", "reply not kept", "findings", "answer"]
    asked_again = [NEW, mark(1, "budget"), mark(2, "again", reason="cut")]  # the findings were cut, and came after it
    assert steps.roles(turn(4, *asked_again)) == ["step", "reply not kept", "findings", "answer"]


def test_the_calls_of_a_pass_are_summed_by_what_they_were_with_their_prompts_and_their_cost() -> None:
    of = turn(5, NEW, OLD, mark(4, "again", reason="draft"))
    own = [TOOK | {"prompt_tokens": tokens} for tokens in (3000, 3000, 2000, 1000, 1000)]
    rows, turns = steps.spent(whole(record(of) | {"calls": own}, record(of)))  # the other has the mean call alone
    assert turns == 1 and rows[0][:5] == ["step", 4, "40%", "2.0", "60%"]
    assert [row[:2] for row in rows[1:]] == [["answer", 2], ["check of a draft", 2], ["second writing", 2]]
    assert [row[4] for row in rows[1:]] == ["20%", "10%", "10%"]
    rows, turns = steps.spent(whole(record(of), record(turn(1))))
    assert turns == 1 and [row[4:] for row in rows] == [["0%", "0%"], ["100%", "100%"], ["0%", "0%"], ["0%", "0%"]]
    assert steps.spent(whole(record(of)))[0][0][4:] == ["", ""]


def test_a_listed_node_is_followed_to_its_description_its_scope_and_its_first_passage() -> None:
    nodes = [ref("concept:1", title="alp, bet, gam"), ref("concept:2", title="A title, with a comma")]
    nodes += [ref("concept:3", title="Of three"), ref("community:9")]
    within = {"scope": {"all": [{"in": ["concept:2"]}]}}
    rows = [tool(1, "find_nodes", *nodes), tool(1, "describe", node_ref="concept:3")]  # written in the same reply
    rows += [tool(2, "describe", ref("concept:1"), node_ref="concept:1")]
    rows += [tool(3, "facet", by="document", **within), tool(5, "read", ref("chunk:4", True), **within)]
    rows += [tool(6, "find_nodes", ref("concept:1", title="alp, bet, gam"), parent="community:9")]
    one = whole(record(turn(7, *rows)))
    assert steps.entered(one) == [3, 1, 1, 1, 1, "4 over 1"]  # each once a turn; one by its terms; the third dropped
    assert steps.entered(one, beside=True) == [1, 0, 0, 1, 0, ""]  # the community that the nodes were asked of
    refused = [tool(1, "find_nodes", *nodes, failed="invalid_arguments"), tool(0, "find_nodes", *nodes)]
    assert steps.entered(whole(record(turn(1, *refused)))) == [0, 0, 0, 0, 0, ""]  # nor the loop's own


def test_a_community_that_a_card_names_is_beside_the_nodes_as_one_that_a_line_names_is() -> None:
    """The references that the tool's own result leaves in the record: a card says what its community is called."""
    above = {"ref": "community:9", "title": "A community", "state": "fresh"}
    card = {"ref": "concept:1", "title": "alp, bet, gam", "community": above, "domain": "community:7"}
    line = {"ref": "concept:2", "title": "A title", "community": "community:8"}
    one = whole(record(turn(2, tool(1, "find_nodes", *given([card, line])))))
    assert steps.entered(one)[:2] == [2, 1] and steps.entered(one, beside=True)[:2] == [3, 0]


def test_the_empty_steps_of_a_pass_are_counted_by_why_and_the_runs_of_them_by_turn() -> None:
    refused = tool(3, "read", failed="invalid_arguments")
    rows = [NEW, OLD, refused, refused | {"call": 4}, tool(5, "read", ref("chunk:1", True)), tool(5, "search")]
    rows += [
        tool(6, "read", ref("chunk:1", True)),
        tool(7, "read", ref("chunk:1", True)),
        tool(7, "search", failed="x"),
        tool(8, "read", failed="x"),  # another tool refused than in the step before
        tool(9, "search", ref("chunk:5", True)),  # with its snippet, which is no reading
    ]
    long, short = record(turn(10, *rows, text="It holds [chunk:9].")), record(turn(2, NEW), family="sweep")
    row, families = steps.emptied(whole(long, short))
    # ten steps; six empty: listed before, refused twice, and after a reading of what was only listed: read before,
    # then that beside a refusal, then a refusal. Three of them running, twice, and one refusal that follows the same
    assert row == [10, 6, "60%", 3, 1, 1, 1, 1, 1, 0, 1, "1/1"]
    assert families == {"place": 6, "sweep": 0}


def stopping(*later: Json, calls: int = 9, text: str = "") -> Json:
    """A turn whose second and third steps are empty, and what comes after them."""
    return turn(calls, NEW, OLD, OLD | {"call": 3}, *later, text=text)


def test_a_look_that_ends_after_so_many_empty_steps_saves_the_calls_after_them_less_those_of_its_ending() -> None:
    late = tool(4, "search", ref("chunk:7"))
    given = [{"chunk:1", "document:a"}, {"chunk:7"}, {"chunk:8"}, {"chunk:7", "chunk:1"}]
    one = record(stopping(late), *given, items=[1, 2, 3, 4])
    assert steps.stopped(one, 2) == (9 - 3 - 2, 1, Fraction(1, 4))  # the second alone: what no tool gave is not lost
    assert steps.stopped(one, 3) is None
    assert steps.stopped(record(stopping(late), {"chunk:7"}), 2) == (4, 1, 0)  # no planted item: no recall
    assert steps.stopped(record(stopping(calls=4)), 2) == (-1, 0, 0)  # the ending takes more than the turn did
    named = turn(9, NEW, OLD, tool(3, "read", ref("chunk:9")), late)  # the last empty step names it, without its text
    assert steps.stopped(record(named, {"chunk:9"}), 2) == (4, 0, 0)


def test_a_step_after_which_the_loop_left_the_context_ends_no_look() -> None:
    handed = stopping(mark(3, "handoff"), tool(4, "search", failed="repeated"), tool(5, "search", failed="repeated"))
    assert steps.stopped(record(handed), 2) == (9 - 5 - 2, 0, 0)  # counted anew after it
    assert steps.stopped(record(stopping(mark(3, "budget"))), 2) is None


def passed(saved: int, lost: int, recall: int = 0, model: str = HAIKU, planted: bool = False) -> steps.Pass:
    """A pass of 100 calls of the model, of which so many are saved; of 100 things credited so many are lost; and of
    100 planted items so many."""
    items = [1] * 100 if planted else None
    ended = stopping(tool(4, "search", ref("chunk:7")), calls=3 + 2 + saved)
    given = [{"chunk:7"}] * (recall if planted else lost) + [{"chunk:1"}] * (100 - (recall if planted else lost))
    rest = turn(100 - ended["usage"]["calls"], NEW)
    return whole(record(ended, *given, items=items), record(rest, name="r", items=items), model=model, planted=planted)


def test_a_number_of_empty_steps_holds_by_the_calls_saved_and_what_is_lost_at_their_bounds() -> None:
    assert steps.cost([passed(10, 2)], 2) == [
        (HAIKU, "labelled", 2, 1, 100, 10, Fraction(1, 10), 100, 2, Fraction(1, 50), 0)
    ]
    wide = record(stopping(tool(4, "search", ref("chunk:7")), calls=50), name="w", family="overview")
    alone = whole(*passed(10, 2).records, wide)  # a research question is credited with nothing, and is left out
    assert steps.cost([alone], 2) == steps.cost([passed(10, 2)], 2)
    made_up = record(turn(3, NEW), name="w", family="overview", items=[1])  # a family of the made-up corpora too
    assert steps.cost([whole(made_up, planted=True)], 2)[0].turns == 1
    judged = passed(0, 0, 2, planted=True).records  # two turns of 100 items each, and one of a question without items
    [mixed] = steps.cost([whole(*judged, record(turn(1, NEW), name="s"), planted=True)], 2)
    assert (mixed.turns, mixed.recall) == (3, Fraction(1, 100))  # the mean of the turns that have items
    assert steps.holds(steps.cost([passed(10, 2)], 2))
    assert not steps.holds(steps.cost([passed(9, 2)], 2)) and not steps.holds(steps.cost([passed(10, 3)], 2))
    other = passed(0, 0, model="another")
    assert steps.holds(steps.cost([passed(10, 2), other], 2))  # the calls of one model fall
    assert not steps.holds(steps.cost([passed(10, 2), passed(0, 3, model="another")], 2))  # and each loses little
    assert steps.holds(steps.cost([passed(10, 2), passed(0, 0, 2, planted=True)], 2))  # a hundredth: two of 200 items
    assert not steps.holds(steps.cost([passed(10, 2), passed(0, 0, 3, planted=True)], 2))
    assert not steps.holds(steps.cost([passed(0, 0, 0, planted=True)], 2))  # no turn of the corpus with labels


def test_the_smallest_number_that_holds_where_it_is_chosen_is_taken_if_it_holds_where_it_is_checked() -> None:
    three = stopping(OLD | {"call": 4}, tool(5, "search", ref("chunk:7")), calls=30)  # three running, 24 saved of 30
    assert steps.taken([passed(10, 2)], [passed(10, 2)]) == (2, {2: [True, True], 3: [False, False], 4: [False, False]})
    assert steps.taken([passed(10, 2)], [passed(9, 2)])[0] is None
    assert steps.taken([passed(9, 2)], [passed(10, 2)])[0] is None  # where it is checked alone
    between = stopping(tool(4, "read", ref("chunk:9")), tool(5, "search", ref("chunk:7")), calls=30)
    checked = whole(record(between, {"chunk:9"}))  # what it is credited with is named by the third empty step
    k, held = steps.taken([whole(record(three))], [checked])
    assert (k, held[2], held[3]) == (None, [True, False], [True, True])  # the runs it is checked on choose nothing
    k, held = steps.taken([whole(record(three))], [whole(record(three)), passed(0, 0)])
    assert (k, held[2], held[3]) == (2, [True, True], [True, True])
    late = whole(record(three, {"chunk:7"}))  # all that it is credited with came after the second empty step
    assert steps.taken([late], [late])[0] is None


def test_two_passes_of_one_build_differ_a_question_by_their_calls_their_prompts_and_their_recall() -> None:
    def one(calls: int, recall: list[int] | None, name: str) -> Json:
        return record(turn(calls, NEW), name=name) | {"score": {"recall": recall}}

    first = whole(one(4, [1, 4], "a"), one(8, None, "b"), one(9, [1, 2], "c"), name="one")
    second = whole(one(6, [3, 4], "a"), one(8, None, "b"), name="two")
    assert steps.apart(first, second) == [
        "one, two",
        2,
        "1.00, at most 2.00",
        "1.00, at most 2.00",
        "0.50, at most 0.50",
    ]


def test_an_answer_is_credited_with_the_documents_of_its_rubrics_that_it_cites_and_the_items_that_it_states() -> None:
    where = {
        "d-a": {"document:a", "chunk:1"},
        "d-b": {"chunk:2"},
        "d-c": {"chunk:3"},
        "f1": {"chunk:4"},
        "f2": {"chunk:5"},
    }
    papers = {"x": ["d-a", "d-b", "d-gone"], "y": ["d-c"]}
    cites = record(turn(1, text="One [chunk:1]. Another [chunk:3][chunk:9]."), rubrics=["x"])
    assert steps.credited(cites, papers, where) == [{"document:a", "chunk:1"}]  # `y` is no rubric of its question
    states = record(turn(1), items=[{"facts": ["f1"]}, {"facts": ["f1", "f2"]}, {"facts": ["f2"]}])
    states["score"] = {"held": [False, True, True]}
    assert steps.credited(states, {}, where) == [{"chunk:4", "chunk:5"}, {"chunk:5"}]


def test_the_runs_are_read_from_their_folders_and_the_tables_end_with_what_is_taken(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    question = {"id": "place-1", "family": "place", "language": "en", "question": "Which?", "rubrics": ["x"]}
    truth = {"names": {}, "facts": {}, "questions": [question], "papers": {"x": ["d-a", "d-b"]}}
    late = [
        tool(4, "search", ref("chunk:7")),
        tool(0, "find_nodes"),
        tool(5, "find_nodes", ref("concept:1", title="A")),
    ]
    for name, text in (("held", "It is so [chunk:1]."), ("lost", "It is so [chunk:1][chunk:7].")):
        out = tmp_path / name / "off"
        out.mkdir(parents=True)
        (out.parent / "run.json").write_text(
            json.dumps({"suite": "agent-labelled", "dataset": {"name": name}}), "utf-8"
        )
        (out.parent / "truth.json").write_text(json.dumps(truth), "utf-8")
        (out.parent / "where.json").write_text(json.dumps({"d-a": ["chunk:1"], "d-b": ["chunk:7"]}), "utf-8")
        of = stopping(*late, calls=30, text=text) | {"state": "answered"}
        (out / "place-1.json").write_text(json.dumps({"turn": of, "calls": [TOOK] * 30, "usd": 0.1}), "utf-8")
        (out.parent / "second").mkdir()  # an arm without a turn, and a baseline's, which has no profile
        (out.parent / "first").mkdir()
        plain = {key: value for key, value in of.items() if key != "agent_profile"} | {"steps": []}
        (out.parent / "first" / "place-1.json").write_text(json.dumps({"turn": plain, "calls": [TOOK]}), "utf-8")
    held, lost = str(tmp_path / "held"), str(tmp_path / "lost")
    assert steps.main([held, "--checked", held, "--counted", lost, "--twice", held, lost]) == 0
    said = capsys.readouterr().out
    assert "| held/off | claude-haiku-5-5 | window-64k | 1 | 30.0 | 6.0 | 1 | 0% |" in said
    assert "| D, 2 empty steps running, chosen on. model |" in said and "taken: 2" in said
    assert "| claude-haiku-5-5 | labelled | 1 | 1 | 30 | 25 | 0.833 | 1 | 0 | 0.000 | 0.000 |" in said
    assert said.count("| lost/off |") == 8 and ", beside." not in said  # in the tables A to C, and of the tools
    assert "| held/off | place | 1 | find_nodes | 100% | 1.0 | 0% | 0% | 0% |  |" in said
    assert "| held/off, lost/off | 1 | 0.00, at most 0.00 |" in said
    assert steps.main([held, "--checked", lost]) == 1 and "taken: none" in capsys.readouterr().out
    assert steps.main([held]) == 1  # held nowhere but where it was chosen
