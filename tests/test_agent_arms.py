"""What two builds of the agent are read by from their passes (tools/agent/arms.py; docs/plans/graph-exploration.md,
N3.6)."""

import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import arms
import pytest
from agent_gate import Refused
from gatetest import HAIKU, SIZE, SONNET
from steps import Pass

Json = dict[str, Any]
TIMES = {"started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:10Z"}
PAPER, OTHER = "document:00000000-0000-0000-0000-000000000001", "document:00000000-0000-0000-0000-000000000002"
COLD, TOLD, PARENT = "concept:1", "concept:2", "community:9"


def ref(name: str, read: bool = False, title: str | None = None, document: str | None = None) -> Json:
    return {"ref": name, "read": read, "title": title, "document": document}


def text(chunk: int, document: str = PAPER) -> Json:
    """A passage whose text a call gave."""
    return ref(f"chunk:{chunk}", True, "t", document)


def tool(call: int, of: str, *refs: Json, failed: str = "", **given: Any) -> Json:
    error = {"code": failed, "message": "m"} if failed else None
    row = {"kind": "tool", "call": call, "tool": of, "input": given, "error": error, "refs": [*refs], "counts": {}}
    return row | SIZE


def within(*refs: str, **more: Any) -> Json:
    return {"scope": {"all": [{"in": [*refs]}, more] if more else [{"in": [*refs]}]}}


def record(*rows: Json, name: str = "q", sentences: set[str] | None = None, calls: int = 4, **more: Any) -> Json:
    usage = {"model": HAIKU, "calls": calls, "prompt_tokens": 1000 * calls, "completion_tokens": 100}
    turn = {"steps": [row | {"seq": n} for n, row in enumerate(rows)], "usage": usage, "answer": None} | TIMES
    asked = {"id": name, "family": "place", "question": "Which papers tell of Kestrel?"}
    return {"asked": asked, "turn": turn, "sentences": sentences, "shown": {}, "usd": 0.01} | more


def took(*rows: Json, described: tuple[str, ...] = (TOLD, PARENT), **more: Any) -> set[str]:
    return arms.ways(record(*rows, **more), {*described})


LIST = tool(1, "find_nodes", ref(COLD, title="a, b, c"), ref(TOLD, title="Glass"), ref(PARENT), query="q")
CARDS = tool(1, "find_nodes", ref(COLD, title="a, b, c"), ref("chunk:7", document=PAPER), query="q")


def test_a_scope_that_is_written_as_a_text_names_its_nodes_too() -> None:
    assert took(LIST, tool(2, "search", text(1), query="q", scope=json.dumps({"all": [{"in": [PARENT]}]}))) == {
        "a listed node"
    }


def test_a_passage_is_new_by_its_document_or_where_sentences_are_planted_by_being_one_that_was_not_read() -> None:
    before = [tool(1, "search", text(1), ref("chunk:2", document=OTHER))]
    assert not arms.fresh(tool(2, "read", text(3)), before, None)  # another passage of a document that was read
    assert arms.fresh(tool(2, "read", text(2, OTHER)), before, None)  # which was only listed
    assert not arms.fresh(tool(2, "facet", ref("chunk:4", document=OTHER)), before, None)  # and gives no text
    assert arms.fresh(tool(2, "read", text(3)), before, {"chunk:3"})
    assert not arms.fresh(tool(2, "read", text(1)), before, {"chunk:1"})  # read before
    assert not arms.fresh(tool(2, "read", text(3), text(5, OTHER)), before, {"chunk:9"})  # none of the subject
    assert not arms.fresh(tool(2, "read", text(2, OTHER)), before, set())  # planted, and no passage holds it


def test_a_cold_node_is_one_described_without_a_text_whose_scope_or_passages_then_give_a_new_passage() -> None:
    told = tool(2, "describe", ref(COLD, title="a"), ref("chunk:7"), ref(OTHER), node_ref=COLD)
    assert took(LIST, told, tool(3, "search", text(1), **within(COLD))) == {"a cold node", "a listed node"}
    assert took(LIST, told, tool(3, "read", text(7), refs=["chunk:7"])) == {"a cold node"}
    assert took(LIST, told, tool(3, "read", text(8, OTHER), **within(OTHER))) == {"a cold node"}  # its source
    assert took(LIST, told, tool(3, "search", text(7), query="q")) == set()  # a search that names none of them
    same = tool(2, "search", text(1), **within(COLD))  # written before the description was there
    assert took(LIST, told, same) == {"a listed node"}
    refused = tool(2, "describe", node_ref=COLD, failed="not_found")
    assert took(LIST, refused, tool(3, "read", text(1), **within(COLD))) == {"a listed node"}
    seen = tool(1, "facet", ref("chunk:5", document=OTHER), by="chunk")  # named before the description named it
    again = tool(2, "describe", ref(COLD), ref("chunk:5"), ref("entity:4", title="Osprey Mill"), node_ref=COLD)
    assert took(seen, again, tool(3, "read", text(5, OTHER), refs=["chunk:5"])) == set()
    its = tool(3, "search", text(1), scope={"all": [{"mentions": ["entity:4"]}]})
    assert took(again, its) == set()  # an entity of a description is no passage of it
    known = tool(2, "describe", ref(TOLD, True, "Glass"), ref("chunk:7"), node_ref=TOLD)
    assert took(LIST, known, tool(3, "read", text(7), refs=["chunk:7"])) == {"a listed node"}  # it had a text


def test_a_way_is_taken_only_by_a_call_that_reads_a_passage_which_the_context_had_not() -> None:
    told = tool(2, "describe", ref(COLD), ref("chunk:7"), node_ref=COLD)
    held = tool(1, "search", text(7), query="q")
    assert took(held, told, tool(3, "read", text(7), refs=["chunk:7"])) == set()
    assert took(held, told, tool(3, "read", text(8), **within(COLD))) == set()  # of a document that it held
    assert took(held, told, tool(3, "read", text(8), **within(COLD)), sentences={"chunk:8"}) == {"a cold node"}
    assert took(held, told, tool(3, "read", text(8, OTHER), **within(COLD)), sentences={"chunk:9"}) == set()
    assert took(told, tool(3, "facet", ref("chunk:8", document=OTHER), **within(COLD))) == set()  # no text of it


def test_a_listed_node_is_the_one_that_a_list_named_or_the_community_beside_it() -> None:
    assert took(LIST, tool(2, "search", text(1), **within(PARENT))) == {"a listed node"}
    assert took(LIST, tool(2, "search", text(1), **within(COLD))) == {"a listed node"}
    first = tool(0, "map", ref(PARENT, True, "Trades"))
    assert took(first, LIST, tool(2, "search", text(1), **within(PARENT))) == set()  # the map had named it


def test_a_card_s_passage_is_one_that_a_list_of_nodes_was_the_first_to_name_or_its_document() -> None:
    assert took(CARDS, tool(2, "read", text(7), refs=["chunk:7"])) == {"a card's passage"}
    assert took(CARDS, tool(2, "read", text(8), **within(PAPER))) == {"a card's passage"}  # the document, read on
    assert took(CARDS, tool(1, "read", text(7), refs=["chunk:7"])) == set()  # of the same step
    seen = tool(1, "facet", ref(PAPER), by="document")
    again = tool(2, "find_nodes", ref("chunk:7", document=PAPER), query="q")
    assert took(seen, again, tool(3, "read", text(7), **within(PAPER))) == set()  # a facet had named the document
    assert took(seen, again, tool(3, "read", text(7), refs=["chunk:7"])) == {"a card's passage"}


def test_a_card_s_entity_is_one_found_by_a_name_that_a_list_of_nodes_showed_first() -> None:
    found = tool(2, "find_entities", ref("entity:4", title="Osprey Mill"), name="osprey mill")
    by_it = tool(3, "search", text(1), scope={"all": [{"mentions": ["entity:4"]}]})
    shown = {"shown": {"0": ["OSPREY MILL", "Kestrel"]}}
    assert took(CARDS | {"call": 1}, found, by_it, **shown) == {"a card's entity"}
    assert took(CARDS, found, by_it) == set()  # no name of the list is known
    assert took(CARDS, found, by_it, shown={"1": ["Osprey Mill"]}) == set()  # another call's names
    late = tool(3, "find_nodes", ref(COLD), query="q")
    assert took(found, late, tool(4, "search", text(1), scope={"all": [{"mentions": ["entity:4"]}]}),
                shown={"1": ["Osprey Mill"]}) == set()  # found before the list showed it  # fmt: skip
    assert took(found, CARDS | {"call": 2}, by_it, shown={"1": ["Osprey Mill"]}) == set()  # in the list's own step
    asked = tool(2, "find_entities", ref("entity:5", title="Kestrel"), name="Kestrel")
    in_it = tool(3, "search", text(1), scope={"all": [{"mentions": ["entity:5"]}]})
    assert took(CARDS, asked, in_it, **shown) == set()  # the question names it


def test_a_linked_node_is_one_that_a_description_alone_named_and_what_its_own_description_names() -> None:
    told = tool(1, "describe", ref(TOLD, True), ref("concept:5", title="Kilns"), node_ref=TOLD)
    assert took(told, tool(2, "search", text(1), **within("concept:5"))) == {"a linked node"}
    assert took(told, tool(2, "search", text(1), **within(TOLD))) == set()  # the node itself is no link of its own
    next_ = tool(2, "describe", ref("concept:5", True), ref("chunk:7"), node_ref="concept:5")
    assert took(told, next_, tool(3, "read", text(7), refs=["chunk:7"]), described=(TOLD, "concept:5")) == {
        "a linked node"
    }
    assert took(told, next_, tool(3, "read", text(7), refs=["chunk:7"])) == {"a linked node", "a cold node"}
    assert took(told, next_, described=(TOLD, "concept:5")) == set()  # a text of a node is no passage of a document
    assert took(LIST, told | {"call": 2}, tool(3, "search", text(1), **within(COLD))) == {"a listed node"}
    early = tool(2, "search", text(1), **within("concept:5"))  # before the node's own description
    assert took(told, early, next_ | {"call": 3}) == {"a linked node"}


def whole(*records: Json, name: str = "s/agent", planted: bool = False, model: str = HAIKU) -> Pass:
    return Pass(name, model, "window-64k", planted, [*records])


def cold(name: str) -> Json:
    """A turn that takes the way of a cold node."""
    told = tool(2, "describe", ref(COLD), node_ref=COLD)
    return record(LIST, told, tool(3, "search", text(1), **within(COLD)), name=name)


def plain(name: str) -> Json:
    return record(LIST, tool(2, "search", text(1), **within(PARENT)), name=name)


@pytest.mark.parametrize(
    ("counted", "before", "read"),
    [(3, 2, "holds"), (3, 3, "in part"), (2, 0, "in part"), (1, 5, "in part"), (0, 0, "nothing"), (6, 5, "holds")],
)
def test_a_screening_holds_at_three_counted_turns_that_are_more_than_were_recorded(
    counted: int, before: int, read: str
) -> None:
    assert arms.reading(counted, before) == read


def test_the_turns_of_a_pass_are_counted_by_way_and_once_where_any_counted_way_was_taken() -> None:
    one = whole(cold("a"), cold("b"), plain("c"), record(name="d"))
    assert arms.taken(one, {TOLD, PARENT}) == {
        "turns": 4, "counted": 2, "a cold node": 2, "a listed node": 3,
    }  # fmt: skip
    assert arms.taken(one, {TOLD, PARENT}, {"a", "c"}) == {
        "turns": 2,
        "counted": 1,
        "a cold node": 1,
        "a listed node": 2,
    }
    assert arms.taken(one, {COLD, TOLD, PARENT})["counted"] == 0  # every node had a text
    told = tool(1, "describe", ref(TOLD, True), ref("concept:5"), node_ref=TOLD)
    linked = whole(record(told, tool(2, "search", text(1), **within("concept:5"))))
    assert arms.taken(linked, {TOLD, "concept:5"}) == {"turns": 1, "counted": 1, "a linked node": 1}


def test_a_screening_is_held_against_the_recorded_pass_of_the_same_model_and_questions_that_counts_most(
    capsys: pytest.CaptureFixture[str],
) -> None:
    now = whole(cold("a"), cold("b"), cold("c"), plain("d"))
    few = whole(cold("a"), plain("b"), cold("e"), name="n2/first")
    more = whole(cold("a"), cold("b"), cold("c"), name="n2/second")
    other = whole(cold("a"), cold("b"), cold("c"), name="n2/other", model=SONNET)
    sweeps = whole(cold("a"), cold("b"), cold("c"), name="n2/sweeps", planted=True)
    assert arms.screened({TOLD, PARENT}, [now], [few, other, sweeps]) == {HAIKU: "holds"}
    printed = capsys.readouterr().out
    assert "| s/agent | claude-haiku-5-5 | labelled | 4 | 3 | 0 | 0 | 0 | 4 | 3 | holds |" in printed
    assert "| n2/first | claude-haiku-5-5 | labelled | 2 | 1 | 0 | 0 | 0 | 2 | 1 |  |" in printed  # of a, b alone
    assert "n2/other" not in printed and "n2/sweeps" not in printed
    assert arms.screened({TOLD, PARENT}, [now], [few, more]) == {HAIKU: "in part"}
    none = whole(plain("a"), name="s/g", model=SONNET)
    assert arms.screened({TOLD, PARENT}, [now, none], []) == {HAIKU: "holds", SONNET: "nothing"}
    both = whole(plain("a"), name="s/sweeps", planted=True)
    assert arms.screened({TOLD, PARENT}, [both, now], []) == {HAIKU: "holds"}  # by one of its kinds of questions
    with pytest.raises(Refused, match="one profile"):
        arms.screened({TOLD, PARENT}, [now], [Pass("n2/wide", HAIKU, "window-200k", False, [])])


def scored(name: str, calls: int = 4, documents: int = 0, inside: tuple[int, int] = (1, 1), **asked: Any) -> Json:
    one = record(name=name, calls=calls, score={"documents": documents, "inside": [*inside], "recall": None})
    one["asked"] |= asked
    return one


def planted(name: str, part: int, family: str = "sweep", calls: int = 4, support: tuple[int, int] = (1, 1)) -> Json:
    one = record(name=name, calls=calls, score={"recall": [part, 10], "support": [*support]})
    one["asked"] |= {"family": family, "by": "subject"}
    return one


def built(before: list[list[Json]], now: list[list[Json]], planted: bool = False, model: str = HAIKU) -> list[Pass]:
    """The passes of two builds over one kind of questions."""
    named = [(f"p/before-{n}", some) for n, some in enumerate(before, 1)]
    named += [(f"p/now-{n}", some) for n, some in enumerate(now, 1)]
    return [whole(*some, name=name, planted=planted, model=model) for name, some in named]


def test_a_question_has_the_mean_of_the_passes_that_asked_it_and_is_paired_where_both_builds_asked_it() -> None:
    before = [[scored("a", documents=2), scored("b", documents=4)], [scored("a", documents=3)]]
    now = [[scored("a", documents=5), scored("c", documents=9)], [scored("a", documents=6)]]
    builds = arms.builds(built(before, now))
    assert arms.sides(builds[HAIKU, False], lambda one: one["score"]["documents"]) == [
        (Fraction(11, 2), Fraction(5, 2))
    ]


def test_passes_are_told_by_their_build_and_those_of_another_name_or_profile_are_refused() -> None:
    with pytest.raises(Refused, match="neither"):
        arms.builds([whole(name="p/agent")])
    other = Pass("p/now", HAIKU, "window-200k", False, [])
    with pytest.raises(Refused, match="one profile"):
        arms.builds([whole(name="p/before"), other])


def lifelong(was: list[int], now: list[int], **more: Any) -> dict[str, list[Pass]]:
    before = [[scored(f"q{n}", documents=count) for n, count in enumerate(was)]]
    after = [[scored(f"q{n}", documents=count, **more) for n, count in enumerate(now)]]
    return arms.builds(built(before, after))[HAIKU, False]


def test_quality_is_ahead_or_behind_by_the_exact_paired_test_and_behind_by_the_marks_inside_too() -> None:
    ahead, behind, said = arms.quality(lifelong([1] * 5, [3] * 5), False)  # one way of 32
    assert (ahead, behind) == (True, False) and "5 questions 1.00 to 3.00, ahead p 0.0312" in said
    assert arms.quality(lifelong([1] * 4, [3] * 4), False)[:2] == (False, False)  # one of 16
    assert arms.quality(lifelong([3] * 5, [1] * 5), False)[:2] == (False, True)
    ahead, behind, said = arms.quality(lifelong([1] * 5, [3] * 5, inside=(94, 100)), False)
    assert (ahead, behind) == (True, True) and "marks inside 1.00 to 0.94" in said
    assert not arms.quality(lifelong([1] * 5, [3] * 5, inside=(95, 100)), False)[1]  # 0.05 exactly
    assert not arms.quality(lifelong([1] * 5, [3] * 5, inside=(0, 0)), False)[1]  # answers that mark nothing


def test_the_quality_of_planted_questions_is_the_recall_of_the_sweeps_that_name_nothing() -> None:
    named = planted("n", 0) | {"asked": {"id": "n", "family": "sweep", "by": "name"}}
    one_fact = planted("f", 0, family="focused")
    before = [[planted(f"s{n}", 1) for n in range(5)] + [planted("n", 9) | {"asked": named["asked"]}]]
    before[0].append(planted("f", 9, family="focused"))
    now = [[planted(f"s{n}", 3) for n in range(5)] + [named, one_fact]]
    ahead, behind, said = arms.quality(arms.builds(built(before, now, planted=True))[HAIKU, True], True)
    assert (ahead, behind) == (True, False) and said.startswith("5 questions 0.10 to 0.30")
    worse = [[planted(f"s{n}", 3, support=(94, 100)) for n in range(5)]]
    ahead, behind, said = arms.quality(arms.builds(built(before, worse, planted=True))[HAIKU, True], True)
    assert (ahead, behind) == (True, True) and said.endswith("marks inside 1.00 to 0.94")
    level = [[planted(f"s{n}", 3, support=(95, 100)) for n in range(5)]]
    assert not arms.quality(arms.builds(built(before, level, planted=True))[HAIKU, True], True)[1]


def test_economy_holds_where_the_median_of_the_model_s_calls_falls_by_15_in_100_and_the_tokens_do_not_rise() -> None:
    def of(was: list[int], now: list[int]) -> tuple[bool, str]:
        before, after = ([[scored(f"q{n}", calls=calls) for n, calls in enumerate(side)]] for side in (was, now))
        return arms.economy(arms.builds(built(before, after))[HAIKU, False])

    said = "the median of the model's calls 20.0 to 17.0, tokens a turn 26.8 to 13.1 thousand"
    assert of([20, 20, 40], [17, 17, 5]) == (True, said)
    assert not of([20, 20, 40], [18, 18, 5])[0]  # a fall of a tenth
    assert not of([20, 20, 4], [17, 17, 40])[0]  # the tokens rose


def test_one_fact_is_harmed_by_a_recall_three_hundredths_lower_or_calls_a_tenth_more() -> None:
    def of(part: int, calls: int) -> tuple[bool, str]:
        before = [[planted(f"f{n}", 100, "focused", 10) for n in range(2)]]
        after = [[planted("f0", part, "focused", calls), planted("f1", 100, "follow-up", 10)]]
        for one in (one for some in (before, after) for one in some[0]):
            one["score"]["recall"][1] = 100
        return arms.harmless(arms.builds(built(before, after, planted=True))[HAIKU, True])

    assert of(94, 12) == (True, "2 questions, recall 1.000 to 0.970, the model's calls 10.0 to 11.0")
    assert not of(93, 12)[0]
    assert not of(100, 13)[0]
    sweeps = arms.builds(built([[planted("s", 1)]], [[planted("s", 1)]], planted=True))[HAIKU, True]
    assert arms.harmless(sweeps) == (None, "no question of one fact was asked")


def test_the_cards_go_for_merging_where_one_fact_is_unharmed_on_every_model_and_none_is_behind(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def passes(model: str, now: int, fact: int = 10, calls: int = 4, inside: int = 1) -> list[Pass]:
        life = built([[scored(f"q{n}", documents=1) for n in range(5)]] * 2,
                     [[scored(f"q{n}", calls, now, (inside, 1)) for n in range(5)]] * 2, model=model)  # fmt: skip
        facts = built([[planted("f", 10, "focused")]], [[planted("f", fact, "focused")]], planted=True, model=model)
        return life + facts

    assert arms.paired(passes(HAIKU, 3) + passes(SONNET, 1))
    printed = capsys.readouterr().out
    assert "| Q, quality | yes | ahead on claude-haiku-5-5" in printed
    assert "| E, economy | NO |" in printed and "| H, one fact unharmed | yes |" in printed
    assert "| p/before-1 | claude-haiku-5-5 | labelled | before | 5 | 4.0 |" in printed
    assert not arms.paired(passes(HAIKU, 3) + passes(SONNET, 0))  # the other model is behind
    assert "| Q, quality | NO |" in capsys.readouterr().out
    assert not arms.paired(passes(HAIKU, 3) + passes(SONNET, 1, fact=9))
    assert not arms.paired(passes(HAIKU, 3)[:4])  # one fact was not asked: nothing says it is unharmed
    capsys.readouterr()
    assert arms.paired(passes(HAIKU, 1, calls=3) + passes(SONNET, 1))
    assert "| E, economy | yes | fewer calls on claude-haiku-5-5" in capsys.readouterr().out
    assert not arms.paired(passes(HAIKU, 1, calls=3) + passes(SONNET, 0))
    assert "| E, economy | NO |" in capsys.readouterr().out  # the other model is behind
    assert not arms.paired(passes(HAIKU, 3, inside=0) + passes(SONNET, 1))  # ahead, and behind by its own marks
    assert "| Q, quality | yes |" in capsys.readouterr().out  # for which the other model alone is looked at
    assert not arms.paired(built([[scored("q")]], []))  # one build alone: no rule is read
    assert "| E |" not in capsys.readouterr().out


def test_the_passes_of_a_run_come_with_the_planted_passages_and_the_names_that_its_lists_showed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = {"id": "s", "family": "sweep", "by": "subject", "question": "?", "items": [{"facts": ["f1", "f2"]}]}
    one = record(name="s") | {"asked": asked}
    monkeypatch.setattr(arms.steps, "passes", lambda out: [whole(one, name=f"{out.name}/now", planted=True)])
    (tmp_path / "where.json").write_text(json.dumps({"f1": ["chunk:1", PAPER], "f2": ["chunk:2"], "f3": ["chunk:3"]}))
    [read] = arms.passes(tmp_path)
    assert read.records[0]["sentences"] == {"chunk:1", "chunk:2"} and read.records[0]["shown"] == {}
    (tmp_path / "names.json").write_text(json.dumps({"before": {}, "now": {"s": {"3": ["Osprey Mill"]}}}))
    assert arms.passes(tmp_path)[0].records[0]["shown"] == {"3": ["Osprey Mill"]}
    monkeypatch.setattr(arms.steps, "passes", lambda out: [whole(record(name="s"), name="l/off")])
    assert arms.passes(tmp_path)[0].records[0]["sentences"] is None


def research(name: str, parts: int, documents: int, family: str = "overview", calls: int = 4) -> Json:
    one = scored(name, calls=calls, documents=documents, inside=(0, 9), family=family)
    one["score"] |= {"parts": [parts, 4]}
    return one


def test_what_research_questions_confirm_is_printed_by_build_and_decides_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = [scored(f"q{n}", documents=2) for n in range(5)]
    wide = [research("o", 1, 3), research("m", 4, 8, "multi-branch")]
    fewer = [research("o", 3, 1, calls=90), research("m", 2, 0, "multi-branch", calls=90)]
    found = arms.builds(built([before + wide], [before + fewer]))
    assert arms.breadth(found) == [
        [HAIKU, "overview", 1, "0.25 to 0.75", "3.00 to 1.00"],
        [HAIKU, "multi-branch", 1, "1.00 to 0.50", "8.00 to 0.00"],
    ]
    [quality, economy] = arms.verdicts(found)[0]
    assert quality[4].startswith("5 questions 2.00 to 2.00") and "calls 4.0 to 4.0" in economy[4]
    one = arms.builds(built([[scored("q", calls=10), *wide]], [[scored("q", calls=4), *fewer]]))[HAIKU, False]
    assert arms.economy(one)[0]  # by the one question of a place, whatever the others took
    assert arms.verdicts(arms.builds(built([wide], [fewer])))[0] == [
        [HAIKU, "labelled", "Q", False, "none of them was asked"]
    ]
    facts = built([[planted("f", 9, "focused")]], [[planted("f", 9, "focused")]], planted=True)
    assert arms.paired(built([before + wide], [before + fewer]) + facts)  # the cards still go for merging
    said = capsys.readouterr().out
    assert f"| {HAIKU} | overview | 1 | 0.25 to 0.75 | 3.00 to 1.00 |" in said
    assert f"| {HAIKU} labelled now | overview | 1 | 0.0 |" in said  # its tools' table, by the build
    assert arms.paired(built([before], [before]) + facts) and "research" not in capsys.readouterr().out
    of_planted = [planted("f", 9, "focused"), planted("w", 5, "overview")]  # a family of the made-up corpora too
    assert arms.paired(built([of_planted, of_planted], [of_planted, of_planted], planted=True))
    said = capsys.readouterr().out
    assert "research" not in said and f"| {HAIKU} planted now | overview | 2 |" in said


def test_a_pass_is_printed_with_what_a_turn_took_and_the_model_s_own_calls_of_the_tools_over_the_map() -> None:
    one = record(tool(0, "map"), LIST, tool(2, "find_nodes"), tool(2, "describe", node_ref=COLD), calls=6)
    assert arms.spent(whole(one, record(calls=2), name="p/now-2")) == [
        "p/now-2", HAIKU, "labelled", "now", 2, "4.0", "4.1", "0.0100", "10", "0.0", "1.0", "0.5", "0.0",
    ]  # fmt: skip


def test_the_readings_end_with_0_where_a_model_took_a_way_and_where_the_cards_go_for_merging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    life, fact = built([[scored("q")]], [[scored("q")]]), [[planted("f", 9, "focused")]]
    runs = {
        "took": [whole(cold("a"), name="s/now")],
        "none": [whole(plain("a"), name="s/now")],
        "was": [whole(cold("a"), cold("b"), name="n2/first")],
        "level": life + built(fact, fact, True),
        "harmed": life + built(fact, [[planted("f", 1, "focused")]], True),
    }
    monkeypatch.setattr(arms, "passes", lambda out: runs[out.name])
    (tmp_path / "described.json").write_text(json.dumps([TOLD, PARENT]))
    described, at = str(tmp_path / "described.json"), lambda name: str(tmp_path / name)
    assert arms.main(["screened", described, at("took")]) == 0
    assert f"| {HAIKU} | in part |" in capsys.readouterr().out
    assert arms.main(["screened", described, at("none"), at("none")]) == 1
    assert arms.main(["screened", described, at("took"), "--recorded", at("was")]) == 0  # in part, and held against it
    assert "| n2/first | claude-haiku-5-5 | labelled | 1 | 1 |" in capsys.readouterr().out
    (tmp_path / "described.json").write_text(json.dumps([COLD, TOLD, PARENT]))
    assert arms.main(["screened", described, at("took")]) == 1  # the node had a text: no way is counted
    assert arms.main(["paired", at("level")]) == 0
    assert arms.main(["paired", at("harmed")]) == 1


def test_the_rules_come_as_they_are_read_on_each_model_and_as_they_stand_over_the_models() -> None:
    life = built([[scored(f"q{n}", documents=1) for n in range(5)]], [[scored(f"q{n}", 3, 3) for n in range(5)]])
    facts = built([[planted("f", 10, "focused")]], [[planted("f", 10, "focused")]], planted=True)
    rows, told = arms.verdicts(arms.builds(life + facts))
    assert [row[:4] for row in rows] == [
        [HAIKU, "labelled", "Q", True], [HAIKU, "labelled", "E", True], [HAIKU, "planted", "Q", False],
        [HAIKU, "planted", "H", True],
    ]  # fmt: skip
    assert {name: holds for name, (holds, _) in told.items()} == {
        "Q, quality": True, "E, economy": True, "H, one fact unharmed": True, "the cards go for merging": True,
    }  # fmt: skip
    assert told["Q, quality"][1] == "ahead on claude-haiku-5-5; behind: none"
