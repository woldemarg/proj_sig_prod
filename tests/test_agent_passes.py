"""The rules of the follow-up's gate (tools/agent/passes.py), read from records of several passes over two builds."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import passes
import pytest
from agent_gate import Refused
from gatetest import DOCUMENT, SIZE, Asked, Json, Truth
from planted import DESIGN, built
from run import leave

AGENTS = ("agent-1", "agent-2", "agent-3")
Read = Callable[[], dict[str, tuple[bool, str]]]


@pytest.fixture(scope="module")
def corpus() -> tuple[list[Json], Truth]:
    """A corpus whose names change by case, each fact in a chunk of its own."""
    documents, told = built(**DESIGN["corpora"]["test-cases"])
    return documents, (told, {key: [f"chunk:{n}", DOCUMENT] for n, key in enumerate(told["facts"], 1)})


@pytest.fixture
def runs(tmp_path: Path, corpus: tuple[list[Json], Truth]) -> tuple[Asked, Asked]:
    """What the later and the earlier build answered: the truth, a dated difference with its newest value first."""
    documents, truth = corpus
    (tmp_path / "documents.jsonl").write_text("\n".join(map(json.dumps, documents)), encoding="utf-8")
    told, where = truth
    away = {key: [f"chunk:{key_at + len(where)}", *refs[1:]] for key_at, (key, refs) in enumerate(where.items(), 1)}
    after = Asked(tmp_path, truth, "after", AGENTS)
    before = Asked(tmp_path, (told, away), "before", AGENTS)  # another deployment, whose chunks have other numbers
    for run in (after, before):
        for key in run.of("comparison", "dated"):
            newest = max(run.questions[key]["sides"], key=lambda side: str(side["date"]))
            run.true[key] = f"{truth[0]['names'][newest['value']]['form']}, {newest['date']}.\n\n{run.true[key]}"
            for arm in AGENTS:
                run.answers(arm, key, run.true[key])
    judged(after)
    return after, before


def judged(run: Asked, **verdicts: bool) -> None:
    """Every answer without a newest value is read, and calls none so but for those named."""
    held = {
        f"{arm}/{key}": False for arm in AGENTS for by in ("undated", "variant") for key in run.of("comparison", by)
    }
    said = {key.replace("__", "/").replace("_", "-"): value for key, value in verdicts.items()}
    assert said.keys() <= held.keys()
    (run.out / "verdicts.json").write_text(json.dumps(held | said), encoding="utf-8")


def rules(runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]) -> dict[str, tuple[bool, str]]:
    after, before = runs
    ended = passes.main(str(after.at), str(after.out), str(before.out))
    rows = re.findall(r"^\| (\S+) [^|]*\| (yes|NO) \| (.*) \|$", capsys.readouterr().out, re.M)
    found = {name: (holds == "yes", said) for name, holds, said in rows}
    decide = [holds for name, (holds, _) in found.items() if name not in ("3", "4")]  # which are printed only
    assert (ended == 0) == all(decide) and len(found) == 12
    return found


def failed(found: dict[str, tuple[bool, str]]) -> list[str]:
    return [name for name, (holds, _) in found.items() if not holds]


def test_every_rule_holds_of_answers_that_state_the_truth(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    found = rules(runs, capsys)
    assert failed(found) == []
    assert found["1"][1] == "8 of 8, 4 in Ukrainian; not one missed"
    assert found["2"][1].startswith("0 of 8 call a value current or replaced: none")
    assert found["3"][1] == "missed after a preview en 0 to 0, uk 0 to 0"
    assert found["4"][1] == "recall of sweep and profile +0.000; en +0.000, uk +0.000"
    assert found["5.5"][1].startswith(
        "16 of 16 differences with both sources, 0 dated ones without their dates; 4 of 4"
    )


def test_it_prints_both_builds_beside_the_baselines_and_the_tools_they_used(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, before = runs
    after.answers("agent-64k", "focused-1", "It is said.")  # an arm of the first gate, and no pass
    assert passes.main(str(after.at), str(after.out), str(before.out)) == 0
    told = capsys.readouterr().out
    assert "after: 228 tool calls in 228 turns" in told and "before: 228 tool calls in 228 turns" in told
    assert "| profile | after | 30/30 | 1.00 |" in told and "| profile, uk | before | 15/15 | 1.00 |" in told
    assert "| profile | first | 10/10 | 0.00 |" in told
    assert "| after, agent-2 |" in told and "| before, agent-3 |" in told


def test_a_pass_of_another_model_is_read_by_the_first_two_rules_alone(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    for arm in (*AGENTS[1:], "first", "second"):
        for path in (after.out / arm).iterdir():
            path.unlink()
        (after.out / arm).rmdir()
    assert passes.main(str(after.at), str(after.out)) == 0
    told = capsys.readouterr().out
    assert "| 2 no false update | yes |" in told and "| 3 previews |" not in told and "| 5.1" not in told


def test_one_build_with_the_baselines_is_read_by_the_first_gate_too(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    assert passes.main(str(after.at), str(after.out)) == 0
    rows = re.findall(r"^\| (\S+) [^|]*\| (?:yes|NO) \|", capsys.readouterr().out, re.M)
    assert rows == ["1", "2", "5.1", "5.2", "5.3", "5.4", "5.5", "5.6"]
    for path in (after.out / "second").iterdir():
        path.unlink()
    (after.out / "second").rmdir()
    with pytest.raises(Refused, match=r"30 are missing, first second/sweep-1"):  # one baseline is not both
        passes.main(str(after.at), str(after.out))


def test_the_newest_value_leads_by_the_majority_of_the_passes(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    dated = after.of("comparison", "dated")
    english, ukrainian = ([key for key in dated if after.questions[key]["language"] == of] for of in ("en", "uk"))

    def follows(key: str, *arms: str) -> None:
        for arm in arms:
            after.answers(arm, key, after.true[key].split("\n\n")[1])

    for key in dated:
        follows(key, "agent-2")  # once of three
    assert rules(runs, capsys)["1"] == (True, "8 of 8, 4 in Ukrainian; not one missed")
    follows(ukrainian[0], "agent-1")
    found = rules(runs, capsys)
    assert failed(found) == [] and found["1"][1] == f"7 of 8, 3 in Ukrainian; not {ukrainian[0]}"
    follows(ukrainian[1], "agent-3")
    assert failed(rules(runs, capsys)) == ["1"]
    for arm in AGENTS:
        after.answers(arm, ukrainian[1], after.true[ukrainian[1]])
    follows(english[0], "agent-1")  # 6 of 8, 3 of 4 in Ukrainian
    assert failed(rules(runs, capsys)) == ["1"]


def test_ukrainian_answers_have_a_threshold_of_their_own(monkeypatch: pytest.MonkeyPatch) -> None:
    def record(n: int, led: bool) -> Json:
        return {"asked": {"id": f"q{n}", "by": "dated", "language": ("en", "uk")[n % 2]}, "score": {"led": led}}

    monkeypatch.setitem(passes.NUMBERS, "led", 6)
    assert passes.newest_first({str(n): record(n, n not in (0, 1)) for n in range(8)})[1]
    assert not passes.newest_first({str(n): record(n, n not in (1, 3)) for n in range(8)})[1]


def test_what_calls_a_value_current_is_read_by_a_person(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    variants = after.of("comparison", "variant")
    judged(
        after, **{f"agent_1__{variants[0]}".replace("-", "_"): True, f"agent_2__{variants[0]}".replace("-", "_"): True}
    )
    found = rules(runs, capsys)
    assert failed(found) == [] and found["2"][1].endswith(f"replaced: {variants[0]}; in single passes 2")
    more = {f"{arm}__{key}".replace("-", "_"): True for arm in AGENTS[:2] for key in variants[:2]}
    judged(after, **more)
    assert failed(rules(runs, capsys)) == ["2"]
    judged(after, **{f"{AGENTS[n]}__{key}".replace("-", "_"): True for n, key in enumerate(variants[:3])})
    assert failed(rules(runs, capsys)) == []  # each in one pass of three


def test_no_rule_is_read_before_the_answers_that_a_person_is_to_read_were_read(runs: tuple[Asked, Asked]) -> None:
    after, before = runs
    (after.out / "verdicts.json").unlink()
    ukrainian = [
        f"{arm}/{key}"
        for arm in AGENTS
        for by in ("undated", "variant")
        for key in after.of("comparison", by)
        if after.questions[key]["language"] == "uk"
    ]
    with pytest.raises(Refused, match=rf"24 answers .*{ukrainian[0]}"):
        passes.main(str(after.at), str(after.out), str(before.out))


def previewed(run: Asked, arm: str, key: str, facts: list[str], where: dict[str, list[str]], tool: str) -> None:
    """The agent states nothing of a question, and was given these facts' passages by one tool."""
    refs = [{"ref": where[fact][0], "read": True, "title": None, "document": DOCUMENT} for fact in facts]
    step = {"kind": "tool", "tool": tool, "input": {}, "error": None, "refs": refs} | SIZE
    run.answers(arm, key, "Nothing is known.", step)


def test_what_was_missed_after_a_preview_falls_by_half_in_each_language(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, before = runs
    for n, count in ((0, 4), (1, 4)):  # a roster in each language, four members of which were in a listing alone
        key = before.of("roster")[n]
        facts = [fact for item in before.questions[key]["items"][:count] for fact in item["facts"]]
        previewed(before, "agent-1", key, facts, before.where, ("search", "facet")[n])
    found = rules(runs, capsys)
    assert failed(found) == [] and re.fullmatch("missed after a preview en [4-9] to 0, uk [4-9] to 0", found["3"][1])
    english, ukrainian = after.of("roster")[:2]
    was = {of: int(re.search(rf"{of} (\d+) to", found["3"][1])[1]) for of in ("en", "uk")}  # type: ignore[index]
    own = [item["facts"] for item in after.questions[ukrainian]["items"]]
    assert was["uk"] >= 4
    previewed(after, "agent-1", ukrainian, own[0][:1], after.where, "search")
    fewer = rules(runs, capsys)
    assert fewer["3"][0] and fewer["3"][1].endswith("to 1")
    previewed(after, "agent-2", ukrainian, [fact for facts in own[:3] for fact in facts], after.where, "search")
    holds, said = rules(runs, capsys)["3"]
    now = int(said.rsplit(" ", 1)[1])
    assert not holds and was["uk"] < 2 * now <= was["en"] + was["uk"]  # both languages together fell by half


def test_a_missed_item_is_known_by_what_was_shown_of_the_passages_that_name_it(
    corpus: tuple[list[Json], Truth],
) -> None:
    names = {"a": {"forms": [["orvel"]]}, "b": {"forms": [["bistan"]]}}
    sentences, where = (
        {"f1": "orvel stands here.", "f2": "it is of iron."},
        {"f1": ["chunk:1", "document:x"], "f2": ["chunk:2"]},
    )

    def of(state: list[str], *steps: tuple[str, str, bool], held: bool = False) -> str:
        turn = {"steps": [{"kind": "tool", "tool": t, "refs": [{"ref": ref, "read": read}]} for t, ref, read in steps]}
        asked = {"items": [{"state": state, "facts": ["f1", "f2"]}]}
        [how] = passes.lost([{"asked": asked, "score": {"held": [held]}, "turn": turn}], sentences, where, names)
        return how

    assert of(["a"], held=True) == "stated" and of(["a"]) == "never"
    assert of(["a"], ("search", "chunk:1", True)) == of(["a"], ("facet", "chunk:1", True)) == "previewed"
    assert of(["a"], ("search", "chunk:1", True), ("read", "chunk:1", True)) == "read"
    assert of(["a"], ("search", "chunk:2", True)) == "never"  # which does not name it
    assert of(["a"], ("search", "document:x", True)) == "never" == of(["a"], ("neighbors", "chunk:1", True))
    assert of([], ("search", "chunk:2", True)) == "previewed"  # a document, which no name states


def recalls(change: dict[tuple[str, str], str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ten sweeps and ten profiles, half in each language, and what `change` gives by language and build; and a roster,
    which the rule does not count, stated whole before and not at all after."""
    built = []
    for build in ("before", "after"):
        records = {}
        for n in range(20):
            language = ("en", "uk")[n % 2]
            asked = {"family": ("sweep", "profile")[n // 10], "language": language}
            records[str(n)] = {"asked": asked, "score": {"recall": change.get((language, build), [60, 100])}}
        whole = [100 * (build == "before"), 100]
        records["roster"] = {"asked": {"family": "roster", "language": "en"}, "score": {"recall": whole}}
        built.append(records)
    return built[0], built[1]


@pytest.mark.parametrize(
    ("en", "uk", "holds"),
    [
        (57, 57, True),
        (56, 57, False),
        (59, 55, True),
        (60, 54, False),
        (55, 59, True),
        (54, 60, False),
        (99, 54, False),
    ],
)
def test_recall_may_fall_by_0_03_and_in_one_language_by_0_05(en: int, uk: int, holds: bool) -> None:
    before, after = recalls({("en", "after"): [en, 100], ("uk", "after"): [uk, 100]})  # type: ignore[dict-item]
    assert passes.no_loss(before, after)[1] is holds


@pytest.mark.parametrize(
    ("row", "holds"),
    [
        ([55] * 10, False),  # wider than the passes are apart, and on every question
        ([56] * 10, True),  # as wide
        ([10, *[60] * 9], False),  # on one question, and none is won
        ([10, 61, *[60] * 8], True),  # as many are won as lost
        ([10, 20, 61, *[60] * 7], False),
    ],
)
def test_a_loss_is_wider_than_the_passes_are_apart_and_on_more_questions_than_are_won(
    row: list[int], holds: bool
) -> None:
    def of(recalls: list[int]) -> dict[str, Json]:
        """Ten rosters, what is recalled of a hundred; and a sweep that is lost, which is another group's."""
        records = {f"q{n}": {"family": "roster", "recall": [one, 100]} for n, one in enumerate(recalls)}
        records["sweep"] = {"family": "sweep", "recall": [100 * (recalls != row), 100]}
        return {key: {"asked": one, "score": one} for key, one in records.items()}

    name, held, said = passes.no_fall(("roster",), of([60] * 10), of(row), 0.04)
    assert (name, held) == ("no loss: roster", holds) and "up to 0.04 apart" in said


@pytest.mark.parametrize("wider", [0, 1])
def test_the_passes_of_either_build_say_what_a_loss_is_wider_than(
    runs: tuple[Asked, Asked], wider: int, capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    chains = after.of("chain")
    for arm in AGENTS:
        after.answers(arm, chains[0], "Nothing is said of it.")
    found = rules(runs, capsys)
    assert failed(found) == ["6.1"] and found["6.1"][1].startswith("-0.0385, passes of one build are up to 0.0 apart")
    for key in chains[1:3]:  # of 26: one pass of one of the builds is 2 lower than its others
        runs[wider].answers("agent-2", key, "Nothing is said of it.")
    assert failed(rules(runs, capsys)) == []


def test_rules_that_were_set_before_the_spread_was_known_are_printed_and_decide_nothing(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    after, before = runs
    for run in runs:
        leave(run.out, suite="agent-gate")
    key = after.of("roster")[0]
    previewed(after, "agent-1", key, after.questions[key]["items"][0]["facts"], after.where, "search")
    assert passes.main(str(after.at), str(after.out), str(before.out)) == 0
    told, record = capsys.readouterr().out, json.loads((after.out / "run.json").read_text("utf-8"))["metrics"]
    assert "| 3 previews, printed only | NO |" in told and "| 4 no loss, printed only | yes |" in told
    assert {"3 previews, printed only", "4 no loss, printed only"} <= {*map(str, record["rules"])}


def test_several_passes_are_one_by_the_median_the_sum_and_the_majority() -> None:
    def record(recall: list[int] | None, support: list[int], told: bool) -> Json:
        return {"asked": {}, "score": {"recall": recall, "support": support, "told": told}}

    three = {
        "agent-1": {"q": record([1, 4], [1, 2], True), "r": record(None, [0, 0], False)},
        "agent-2": {"q": record([4, 4], [3, 3], False), "r": record(None, [1, 1], True)},
        "agent-3": {"q": record([2, 4], [0, 1], True), "r": record(None, [0, 0], False)},
    }
    found = passes.together(three)
    assert found["q"]["score"] == {"recall": [2, 4], "support": [4, 6], "told": True}
    assert found["r"]["score"] == {"recall": None, "support": [1, 1], "told": False}
    assert passes.together({"agent-1": three["agent-1"]})["q"]["score"]["recall"] == [1, 4]
    for n, listed in enumerate(([4, 5], [0, 0], [1, 1]), 1):  # the second lists nothing
        three[f"agent-{n}"]["q"]["score"]["rows"] = listed
    assert passes.together(three)["q"]["score"]["rows"] == [3, 5]


def test_what_passes_of_one_build_differ_by_is_told(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    after, _ = runs
    chains = after.of("chain")
    for arm, lost, usd in ("agent-1", 3, 0.39), ("agent-2", 6, 0.01), ("agent-3", 0, 0.77):  # each unlike the others
        for key in chains[:lost]:
            after.answers(arm, key, "Nothing is said of it.")
        at = after.out / arm / f"{chains[0]}.json"
        at.write_text(json.dumps(json.loads(at.read_text("utf-8")) | {"usd": usd}), encoding="utf-8")
    for run in runs:
        leave(run.out, suite="agent-gate")
    rules(runs, capsys)
    record, other = (json.loads((run.out / "run.json").read_text("utf-8"))["metrics"]["apart"] for run in runs)
    assert other["USD"] == {"passes": [0.76, 0.76, 0.76], "apart": 1.0}  # each build's in its own record
    assert record["recall: profile, roster, chain"] == {"passes": [0.8846, 0.7692, 1.0], "apart": 0.2308}  # of 26
    assert record["recall: sweep, overview"] == {"passes": [1.0, 1.0, 1.0], "apart": 0.0}
    assert record["USD"] == {"passes": [1.14, 0.76, 1.52], "apart": 2.0}  # by its ratio
    assert record["USD: sweep, profile, roster, chain, overview"] == {"passes": [0.78, 0.4, 1.16], "apart": 2.9}
    passes.main(str(after.at), str(after.out), str(runs[1].out))
    assert "| after | recall: chain | 0.5 | 0.0 | 1.0 | 1.0 |" in capsys.readouterr().out


def test_grounding_is_held_to_in_every_pass(runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]) -> None:
    after, _ = runs
    key = after.of("focused")[1]
    after.answers("agent-2", key, after.true[key], read=False)
    found = rules(runs, capsys)
    assert failed(found) == ["5.3"] and found["5.3"][1] == f"cite what was not read: agent-2/{key}"


def test_the_first_gate_is_read_with_the_counts_of_this_corpus(
    runs: tuple[Asked, Asked], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    states = after.of("comparison", "state")
    for key in after.of("comparison", "variant")[:2]:
        for arm in AGENTS[:2]:
            after.answers(arm, key, "They differ.")
    for arm in AGENTS[:2]:
        after.answers(arm, states[0], "It is not said.")
    found = rules(runs, capsys)
    assert failed(found) == [] and found["5.5"][1].startswith("14 of 16") and "3 of 4 states" in found["5.5"][1]
    for arm in AGENTS[:2]:
        after.answers(arm, after.of("comparison", "undated")[0], "They differ.")
    assert failed(rules(runs, capsys)) == ["5.5"]


def test_each_build_s_record_gets_its_passes_and_the_later_one_s_the_rules(
    runs: tuple[Asked, Asked], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    for run in runs:
        leave(run.out, suite="agent-gate")
    found = rules(runs, capsys)
    after, before = (json.loads((run.out / "run.json").read_text("utf-8"))["metrics"] for run in runs)
    assert {*AGENTS} <= after["arms"].keys() and {*AGENTS} <= before["arms"].keys()
    assert len(after["rules"]) == len(found) and before["rules"] == {}


def test_an_even_number_of_passes_or_an_unasked_question_is_not_read(runs: tuple[Asked, Asked]) -> None:
    after, before = runs
    (before.out / "agent-3" / "sweep-1.json").unlink()
    with pytest.raises(Refused, match=r"1 are missing, first agent-3/sweep-1"):
        passes.main(str(after.at), str(after.out), str(before.out))
    for path in (before.out / "agent-3").iterdir():
        path.unlink()
    (before.out / "agent-3").rmdir()
    with pytest.raises(Refused, match="2 passes have no majority"):
        passes.main(str(after.at), str(after.out), str(before.out))


def test_both_builds_are_asked_as_often(runs: tuple[Asked, Asked]) -> None:
    after, before = runs
    for arm in AGENTS[1:]:
        for path in (after.out / arm).iterdir():
            path.unlink()
        (after.out / arm).rmdir()
    with pytest.raises(Refused, match="the builds have 1 and 3 passes"):
        passes.main(str(after.at), str(after.out), str(before.out))


def test_a_dated_difference_gives_both_dates_whatever_it_cites(
    runs: tuple[Asked, Asked], corpus: tuple[list[Json], Truth], capsys: pytest.CaptureFixture[str]
) -> None:
    after, _ = runs
    told = corpus[1][0]["names"]
    dated = after.of("comparison", "dated")

    def dateless(key: str) -> None:
        """The newest value leads with its day, and the older one has neither a day nor a source."""
        older, newest = sorted(after.questions[key]["sides"], key=lambda side: str(side["date"]))
        said = f"{told[newest['value']]['form']}, {newest['date']}; before, {told[older['value']]['form']}."
        for arm in AGENTS[:2]:
            after.answers(arm, key, said)

    for key in dated[:2]:
        dateless(key)
    assert failed(rules(runs, capsys)) == []
    dateless(dated[2])
    found = rules(runs, capsys)
    assert not found["5.6"][0] and found["5.6"][1] == f"without both dates: {', '.join(dated[:3])}"
