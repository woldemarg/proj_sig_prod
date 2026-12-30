"""The rules by which a change of the tools is read from two passes of the agent (tools/agent/paired.py)."""

import json
from pathlib import Path
from typing import Any

import paired
import pytest
from agent_gate import Refused

Json = dict[str, Any]


def record(part: int = 0, of: int = 10, refs: tuple[str, ...] = (), usd: float = 0.01, **asked: Any) -> Json:
    """A turn that called one tool for each of `refs`, which stated so much of what was asked."""
    steps = [{"kind": "tool", "tool": "search", "refs": [{"ref": one, "read": True}]} for one in refs]
    return {"asked": asked, "turn": {"steps": steps}, "score": {"recall": [part, of]}, "usd": usd}


def swept(now: list[int], was: list[int], by: str = "subject") -> list[paired.Pair]:
    return [(record(a, by=by), record(b, by=by)) for a, b in zip(was, now, strict=True)]


def test_a_gain_is_one_that_chance_gives_on_fewer_than_one_in_twenty_ways() -> None:
    name, holds, said = paired.unnamed(swept([3] * 5, [1] * 5))  # one way of 32
    assert (name, holds) == ("1 gain", True) and "5 sweeps 0.100 to 0.300, +0.200, p 0.0312" in said
    assert not paired.unnamed(swept([3] * 4, [1] * 4))[1]  # one of 16
    assert not paired.unnamed(swept([1] * 5, [3] * 5))[1]
    _, holds, said = paired.unnamed(swept([9] * 5 + [0] * 4, [0] * 5 + [1] * 4))  # the mean decides, and no count
    assert holds and "ahead on 5 of 9 that differ, p 0.5000" in said
    _, holds, said = paired.unnamed(swept([3] * 5, [1] * 5) + swept([9], [0], "question"))
    assert holds and "6 sweeps" in said and "by a subject 0.100 to 0.300" in said


def test_what_names_a_thing_may_fall_by_as_much_as_passes_do_and_no_rule_of_the_gate_may_be_lost() -> None:
    held, missed = ("1 rule", True, ""), ("1 rule", False, "")
    level = swept([97], [100], "profile")
    for was, now in level:
        now["score"]["recall"][1] = was["score"]["recall"][1] = 100
    assert paired.harmless(level, [(held, held), (missed, missed), (missed, held)])[1]  # 0.03 exactly
    assert paired.harmless(level, [(held, missed)]) == ("3 harmless", False, "1 questions -0.030; rules lost: 1 rule")
    level[0][1]["score"]["recall"][0] = 96
    assert not paired.harmless(level, [(held, held)])[1]


@pytest.mark.parametrize(
    ("calls", "usd", "holds"), [(5, 0.0499, True), (6, 0.04, False), (4, 0.051, False), (1, 0.01, True)]
)
def test_a_question_may_cost_a_quarter_more_in_calls_and_in_money(calls: int, usd: float, holds: bool) -> None:
    pairs = [(record(refs=("a",) * 4, usd=0.04), record(refs=("a",) * calls, usd=usd))] * 3
    name, held, said = paired.cost(pairs)
    assert (name, held) == ("4 cost", holds) and said.startswith(
        f"tool calls 4.0 to {calls}.0, USD 0.0400 to {usd:.4f}"
    )


def test_a_cost_of_exactly_a_quarter_more_holds_whatever_the_number_of_questions() -> None:
    pairs = [(record(refs=("a",) * (1 + (n < 30))), record(refs=("a",) * (1 + (n < 59)))) for n in range(86)]
    assert paired.cost(pairs)[1:] == (True, "tool calls 1.3 to 1.7, USD 0.0100 to 0.0100 a question")  # 116 and 145
    pairs[85] = pairs[85][0], pairs[0][1]
    assert not paired.cost(pairs)[1]  # 116 and 146


def test_a_real_corpus_is_cited_no_less_and_no_further_from_its_subject() -> None:
    def marks(documents: int, inside: tuple[int, int]) -> Json:
        return {"score": {"documents": documents, "inside": list(inside)}}

    def read(was: Json, now: Json, n: int = 5) -> tuple[bool, str]:
        return paired.real([(was, now)] * n)[1:]

    assert read(marks(9, (8, 20)), marks(9, (7, 20)))[0]  # 0.05 exactly, which floats miss
    assert not read(marks(9, (16, 20)), marks(9, (14, 20)))[0]
    holds, said = read(marks(9, (16, 20)), marks(8, (16, 20)))
    assert not holds and "documents cited 9.0 to 8.0, behind by p 0.0312" in said
    assert read(marks(9, (16, 20)), marks(8, (16, 20)), 4)[0]  # one way of 16 is no rule
    none = [(marks(9, (16, 20)), marks(0, (0, 0))), (marks(9, (16, 20)), marks(9, (16, 20)))]
    assert "marks inside 0.80 to 0.80" in paired.real(none)[2]  # an answer that marks nothing has no share


def test_a_sentence_is_returned_by_a_passage_of_any_tool_and_counted_by_its_words() -> None:
    where = {"f1": ["chunk:1", "document:d"], "f2": ["chunk:2"], "f3": ["chunk:3", "chunk:4"]}
    items = [{"facts": [one]} for one in where]
    one = record(refs=("chunk:4", "document:d", "chunk:2"), items=items)
    one["score"]["held"] = [True, False, True]
    one["turn"]["steps"][0]["refs"].append({"ref": "chunk:1", "read": False})  # named, and not shown
    assert paired.told([one, one], {"f1"}, where) == {
        "share a word, all": 2, "share a word, returned": 0, "share a word, cited": 2,
        "share none, all": 4, "share none, returned": 4, "share none, cited": 2,
    }  # fmt: skip


def test_the_questions_are_held_together_by_their_ids_the_earlier_first() -> None:
    before, after = ({key: record(n, key=key) for key in ("a", "b")} for n in (1, 2))
    found = paired.both(before, after, lambda asked: asked["key"] == "b")
    assert found == [(before["b"], after["b"])]


def test_two_passes_are_read_each_as_what_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole of it over a set of ten questions, in which every wrong turn of a side or a family shows."""
    asked = {f"s{n}": ("sweep", "subject") for n in range(4)} | {
        "q": ("sweep", "question"), "t": ("sweep", "type"),
        "p": ("profile", ""), "r": ("roster", ""), "c": ("chain", ""), "o": ("overview", ""),
    }  # fmt: skip
    questions = {
        key: {
            "id": key,
            "family": family,
            "by": by,
            "question": "Where do ships go?",
            "items": [{"facts": ["f1"]}, {"facts": ["f2"]}],
        }
        for key, (family, by) in asked.items()
    }

    def arms(part: int, refs: tuple[str, ...], held: list[bool], others: int) -> dict[str, Any]:
        parts = {"p": 5, "r": 5, "c": 5, "t": others, "o": others}
        made = {key: record(parts.get(key, part), refs=refs, **one) for key, one in questions.items()}
        for one in made.values():
            one["score"]["held"] = held
        return {arm: made for arm in ("agent", "first", "second")}

    passes = {
        "before": arms(1, ("chunk:1",), [False, False], 9),
        "after": arms(3, ("chunk:12",), [False, True], 0),
    }
    lifelong = {"was": 1, "now": 2}
    for name, chunks in ("before", ("chunk:1", "chunk:2")), ("after", ("chunk:11", "chunk:12")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "where.json").write_text(json.dumps({f"f{n}": [one] for n, one in enumerate(chunks, 1)}))
    for name in ("before", "after", "was", "now"):
        (tmp_path / name).mkdir(exist_ok=True)
        (tmp_path / name / "run.json").write_text(json.dumps({"model": "one"}))
    monkeypatch.setattr(paired, "sentences", lambda of: {"f1": "ships sail north.", "f2": "a keel lay dry."})
    monkeypatch.setattr(paired, "scored", lambda of, out: (questions, passes[out.name]))
    monkeypatch.setattr(
        paired, "rules", lambda _, of: [("1 rule", of is passes["after"], f"{of['agent']['q']['score']}")]
    )

    def marks(out: Path) -> tuple[Any, Any]:
        one = {"score": {"documents": lifelong[out.name], "inside": [1, 2]}, "asked": {}}
        return dict.fromkeys("abcde"), {"off": dict.fromkeys("abcde" if lifelong[out.name] else "abcd", one)}

    monkeypatch.setattr(paired.labelled, "scored", marks)
    outs = [str(tmp_path / name) for name in ("before", "after", "was", "now")]
    assert paired.main("a-set", *outs) == 0
    said = capsys.readouterr().out
    for line in (
        "| before | 4 | 4 | 0 | 4 | 0 | 0 |",
        "| after | 4 | 0 | 0 | 4 | 4 | 4 |",
        "| 1 gain | yes | 5 sweeps 0.100 to 0.300, +0.200, p 0.0312;",
        "| 3 harmless | yes | 3 questions +0.000; rules lost: none |",
        "| 4 cost | yes | tool calls 1.0 to 1.0,",
        "| 5 real corpus | yes | 5 questions, documents cited 1.0 to 2.0, behind by p 1.0000; marks inside 0.50",
        "| 1 rule | {'recall': [1, 10], 'held': [False, False]} | {'recall': [3, 10], 'held': [False, True]} |",
    ):
        assert line in said
    (tmp_path / "was" / "run.json").write_text(json.dumps({"model": "another"}))
    with pytest.raises(Refused, match="not of one model: one, one, another, one"):  # which would hide a loss
        paired.main("a-set", *outs)
    (tmp_path / "was" / "run.json").write_text(json.dumps({"model": "one"}))
    lifelong["was"] = 3
    assert paired.main("a-set", *outs) == 1  # one rule that is missed is enough
    lifelong["now"] = 0
    with pytest.raises(Refused, match="off/e"):
        paired.main("a-set", *outs)
