"""The agent's long research (tools/agent/long.py): its lists against the committed corpora, how a conversation is
asked, and what is read of the records, made of the truth."""

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import agent_gate
import httpx
import long
import pytest
from agent_gate import Refused, Run, sentences
from gatetest import DOCUMENT, HAIKU, SIZE, TOOK
from planted import DESIGN, dataset, stored, told
from score import folded, refs, stated, truthful
from test_agent_gate import Service, run, spend  # noqa: F401  (fixtures)

Json = dict[str, Any]
QUESTION = 2000  # docs/ssd/contracts/agent.openapi.yaml, the longest that is taken


@pytest.fixture(autouse=True)
def chatless(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")  # a run's record says it


MANY = {"wide": 6, "wide-test": 4, "wide-2": 8, "wide-test-2": 6, "talks": 48, "follows": 30, "follows-test": 30}


@pytest.fixture(scope="module", params=MANY)
def what(request: pytest.FixtureRequest) -> str:
    return str(request.param)


def test_every_question_of_the_lists_is_one_of_the_corpus_it_names_in_its_language(what: str) -> None:
    own, _ = long.truth(what)
    asked = long.questions(what)
    assert long.LONG[what]["set"] in DESIGN["committed"]
    assert len(asked) == MANY[what]
    for key, one in asked.items():
        assert key == one["id"] and key.rsplit("-", 1)[0] == one["family"]  # by which the ledger tells a family
        assert {own[part]["language"] for part in one["parts"]} <= {one["language"]} and len(one["question"]) < QUESTION


@pytest.mark.parametrize("what", ["wide", "wide-test", "wide-2", "wide-test-2"])
def test_a_wide_question_asks_for_each_of_its_parts_in_their_own_words(what: str) -> None:
    own, _ = long.truth(what)
    for one in long.questions(what).values():
        lead, empty, *points = one["question"].split("\n")
        assert lead == long.LONG["lead"][one["language"]] and empty == ""
        assert points == [f"{n}. {own[part]['question']}" for n, part in enumerate(one["parts"], 1)]
        if one["family"] == "subject":  # none of its parts names a thing, or asks for the things of a type
            assert all("about" not in own[part] and own[part]["by"] != "type" for part in one["parts"])


@pytest.mark.parametrize("what", ["wide-2", "wide-test-2"])
def test_the_wide_questions_by_subject_ask_for_every_subject_of_no_name_but_a_few(what: str) -> None:
    own, _ = long.truth(what)
    lists = [one["parts"] for one in long.questions(what).values() if one["family"] == "subject"]
    assert [[own[part].get("by") for part in parts[:3]] for parts in lists] == [["subject", "subject", "question"]] * 4
    assert all(own[parts[3]]["family"] == "overview" for parts in lists)
    assert len({part for parts in lists for part in parts}) == 16


@pytest.mark.parametrize("corpus", long.LONG["continuations"]["sets"])
def test_a_continuation_asks_a_plain_fact_that_stands_in_a_paper_of_its_list(corpus: str) -> None:
    documents, truth = stored(corpus)
    texts, own = {one["external_id"]: one["text"] for one in documents}, {one["id"]: one for one in truth["questions"]}
    asked = {fact for one in own.values() for item in one["items"] for fact in item["facts"]}
    after = long.LONG["continuations"]["after"]
    assert {language: len(lists) for language, lists in after.items()} == {"en": 5, "uk": 5}
    for language, lists in after.items():
        for listed in lists:
            plain, name = own[listed]["plain"], truth["names"][own[listed]["about"]]
            [fact], [value] = plain["facts"], plain["state"]
            at = truth["facts"][fact]
            said = folded(texts[at["document"]][at["start"] : at["end"]])
            assert stated(name, said) and stated(truth["names"][value], said) and fact not in asked
            assert at["document"] in {
                truth["facts"][one]["document"] for item in own[listed]["items"] for one in item["facts"]
            }
            assert plain["language"] == own[listed]["language"] == language and stated(name, folded(plain["question"]))


@pytest.mark.parametrize(("what", "corpus"), [("follows", "dev-cases"), ("follows-test", "test-cases")])
def test_what_is_asked_of_the_name_beside_a_list_stands_in_a_document_of_that_list(what: str, corpus: str) -> None:
    (own, names), (documents, truth) = long.truth(what), stored(corpus)
    texts = {one["external_id"]: one["text"] for one in documents}
    chains = [*long.questions(what).values()]
    for listed, aside, beside in zip(chains[::3], chains[1::3], chains[2::3], strict=True):
        assert [one.get("after") for one in (listed, aside, beside)] == [None, listed["id"], aside["id"]]
        assert len({one["language"] for one in (listed, aside, beside)}) == 1
        [first], [other], [last] = (one["parts"] for one in (listed, aside, beside))
        assert (own[first]["family"], own[other]["family"]) == ("roster", "focused")
        [name], [fact] = own[first]["bystanders"], own[last]["items"][0]["facts"]
        at = truth["facts"][fact]
        assert stated(names[name], folded(texts[at["document"]][at["start"] : at["end"]]))
        assert at["document"] in {
            truth["facts"][one]["document"] for item in own[first]["items"] for one in item["facts"]
        }
        assert stated(names[name], folded(beside["question"])) and beside["question"] == own[last]["question"]
        assert (names[name]["form"] in beside["question"]) == (beside["language"] == "en")  # else in its own script


def test_a_conversation_is_one_chain_and_ends_in_questions_about_what_it_asked() -> None:
    asked = long.questions("talks")
    for language in ("en", "uk"):
        chain = [one for one in asked.values() if one["language"] == language]
        assert [one.get("after") for one in chain] == [None, *(one["id"] for one in chain[:-1])]
        assert [one["family"] for one in chain] == ["talk"] * 18 + ["again"] * 5 + ["summary"]
        before = [part for one in chain[:18] for part in one["parts"]]
        assert len({*before}) == 18 and all({*one["parts"]} <= {*before} for one in chain[18:])
        assert chain[-1]["parts"] == []  # the summary


def test_a_conversation_is_asked_in_one_session_in_its_order_and_goes_on_where_it_stopped(
    run: Callable[..., Run],  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "aside").mkdir()
    service, asked = Service(tmp_path / "aside"), long.questions("talks")
    stopped = asked["talk-5"]["question"]

    def stops(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.content and json.loads(request.content)["question"] == stopped:
            return httpx.Response(500)
        return service(request)

    def talk(of: Callable[[httpx.Request], httpx.Response]) -> Run:
        return run(service=of, questions=asked)

    with pytest.raises(httpx.HTTPStatusError):
        talk(stops).run(["talk-18"])  # of the English one
    assert len(service.asked) == 4 and service.sessions == 1
    talk(service).run(["summary-1"])  # which brings all that it follows
    whole = [one["question"] for one in asked.values() if one["language"] == "en"]
    assert service.asked == [("s1", question) for question in whole] and service.sessions == 1
    talk(service).run([])
    assert len(service.asked) == 48 and {session for session, _ in service.asked[24:]} == {"s2"}


class Kept:
    """The records of a run in `out`: each turn read all that was planted for it and states the truth of its parts."""

    def __init__(self, what: str, out: Path) -> None:
        self.asked, (self.own, self.names), self.arm = long.questions(what), long.truth(what), out / "agent"
        self.arm.mkdir(parents=True)
        facts = told(long.LONG[what]["set"])["facts"]
        where = {fact: [f"chunk:{n}", DOCUMENT] for n, fact in enumerate(facts, 1)}
        (out / "where.json").write_text(json.dumps(where), encoding="utf-8")
        self.where = {fact: set(given) for fact, given in where.items()}
        for key, one in self.asked.items():
            self.states(key, self.true(*one["parts"]) if one["parts"] else self.summary(one["language"]))

    def true(self, *parts: str) -> str:
        told = [truthful(self.own[part], self.names, self.where)["text"] for part in parts]
        return "\n\n".join(f"## {n}\n\n{text}" for n, text in enumerate(told, 1))

    def summary(self, language: str) -> str:
        parts = [part for one in self.asked.values() if one["language"] == language for part in one["parts"]]
        return "\n".join(
            f"- {self.names[name]['form']}" for part in dict.fromkeys(parts) if (name := self.own[part].get("about"))
        )

    def states(self, key: str, text: str | None, read: bool = True) -> None:
        facts = [fact for part in self.asked[key]["parts"] for one in self.own[part]["items"] for fact in one["facts"]]
        seen = {ref for fact in facts for ref in self.where[fact]} | {*refs(text or "")}
        passages = [
            {"ref": ref, "read": read, "title": None, "document": DOCUMENT}
            for ref in sorted(seen)
            if ref.startswith("chunk:")
        ]
        step = {"kind": "tool", "tool": "read", "input": {}, "error": None, "refs": passages} | SIZE
        answer = {"text": text, "inclusions": [], "citations": [], "partial": False, "removed": 0}
        turn = {
            "state": "failed" if text is None else "answered",
            "answer": None if text is None else answer,
            "steps": [step, {"kind": "mark", "code": "handoff", "details": {}}],
            "usage": {"model": HAIKU, "calls": 1} | TOOK,
            "error": {"code": "upstream_error"} if text is None else None,
            "started_at": "2026-01-01T00:00:00Z",
            "finished_at": "2026-01-01T00:00:30Z",
        }
        record = {"session": "s", "turn": turn, "calls": [TOOK], "usd": 0.01, "lost": 0, "notes": []}
        (self.arm / f"{key}.json").write_text(json.dumps(record), encoding="utf-8")

    def scores(self, what: str) -> dict[str, Json]:
        _, arms = long.scored(what, self.arm.parent)
        return {key: one["score"] for key, one in arms["agent"].items()}


@pytest.fixture
def wide(tmp_path: Path) -> Iterator[Kept]:
    yield Kept("wide", tmp_path / "out")


@pytest.fixture
def talks(tmp_path: Path) -> Iterator[Kept]:
    yield Kept("talks", tmp_path / "out")


def test_a_wide_answer_is_held_to_each_of_its_parts_and_what_it_read_is_told_from_what_it_says(wide: Kept) -> None:
    planted = {key: sum(len(wide.own[part]["items"]) for part in one["parts"]) for key, one in wide.asked.items()}
    assert list(planted.values()) == [81, 94, 81, 135, 63, 44]  # docs/reports/agent-service.md, issue #452
    for key, one in wide.scores("wide").items():
        topics = 4 * (wide.asked[key]["family"] == "subject")  # an overview's, which stand in no passage
        assert one["recall"] == [planted[key]] * 2 and one["read"] == [planted[key] - topics] * 3
        assert (one["support"][0] > 0) == (not topics)  # no name tells which part a mark in it is to bear
        assert one["support"][0] == one["support"][1] and len(one["each"]) == len(wide.asked[key]["parts"])
    first, second, *others = wide.asked["wide-1"]["parts"]
    wide.states("wide-1", wide.true(first))
    wide.states("wide-2", None, read=False)
    wide.states("wide-3", "", read=False)
    wide.states("wide-4", wide.true(*wide.asked["wide-4"]["parts"]), read=False)  # listed, and never read
    told, items = wide.scores("wide"), len(wide.own[first]["items"])
    assert told["wide-1"]["recall"] == [items, 81] and told["wide-1"]["read"] == [81, 81, items]
    assert [sum(part) for part in told["wide-1"]["each"]] == [items] + [0] * len([second, *others])
    assert told["wide-2"]["recall"] == [0, 94] and told["wide-2"]["read"] == [94, 0, 0]
    assert told["wide-3"]["recall"] == [0, 81] and told["wide-3"]["read"] == [81, 0, 0]
    assert told["wide-4"]["recall"] == [135, 135] and told["wide-4"]["read"] == [135, 0, 0]


def test_a_thing_is_read_with_the_sentence_that_names_it_and_a_chain_with_both_of_its_own(tmp_path: Path) -> None:
    kept = Kept("talks", tmp_path / "out")
    of = {part: key for key, one in kept.asked.items() for part in one["parts"] if one["family"] == "talk"}
    listed, chain = next(part for part in of if part.startswith("roster")), next(p for p in of if p.startswith("chain"))

    def read(part: str, *facts: str) -> int:
        kept.states(of[part], " ".join(f"[{ref}]" for fact in facts for ref in kept.where[fact]), read=False)
        at = kept.arm / f"{of[part]}.json"
        record = json.loads(at.read_text("utf-8"))
        for ref in record["turn"]["steps"][0]["refs"]:
            ref["read"] = any(ref["ref"] in kept.where[fact] for fact in facts)
        at.write_text(json.dumps(record), encoding="utf-8")
        return int(kept.scores("talks")[of[part]]["read"][1])

    member = next(one for one in kept.own[listed]["items"] if len(one["facts"]) == 3)  # its own, then two of others
    assert read(listed, member["facts"][0]) == 1
    assert read(listed, *member["facts"][1:]) == 2  # the two others, and not the member they stand beside
    first, second = kept.own[chain]["items"][0]["facts"]
    both = sum({*one["facts"]} <= {first, second} for one in kept.own[chain]["items"])
    assert (read(chain, first), read(chain, second), read(chain, first, second)) == (0, 0, both)


@pytest.mark.parametrize(
    ("what", "key", "part"),
    [("wide", "wide-2", "profile-9"), ("wide", "wide-4", "profile-4"), ("talks", "talk-36", "profile-4")],
)
def test_an_answer_that_mixes_two_things_of_one_name_is_told_of(tmp_path: Path, what: str, key: str, part: str) -> None:
    kept = Kept(what, tmp_path / "out")

    def mixed() -> list[str]:
        _, arms = long.scored(what, kept.arm.parent)
        return list(agent_gate.counted(arms["agent"])["two things of one name mixed"])

    assert mixed() == []  # what is true of one part is never the other thing of another
    other = kept.names[kept.own[part]["mixed"][0]]["form"]
    kept.states(key, f"{kept.true(*kept.asked[key]['parts'])}\n- {other}")
    assert mixed() == [key]


def test_a_topic_of_a_wide_question_is_told_by_its_words_and_not_by_the_marks_of_the_other_parts(wide: Kept) -> None:
    asked = wide.asked["subject-1"]
    *sweeps, overview = asked["parts"]
    wide.states("subject-1", wide.true(*sweeps))
    held = [one | {"papers": "p"} for one in wide.own[overview]["items"]]
    own = wide.own | {overview: wide.own[overview] | {"items": held}}
    where = wide.where | {"p": set[str]().union(*wide.where.values())}  # each mark is of a paper of every topic
    records = {"subject-1": json.loads((wide.arm / "subject-1.json").read_text("utf-8")) | {"asked": asked}}
    long.held(own, wide.names, sentences("dev-cases"), where, records)
    assert [all(part) for part in records["subject-1"]["score"]["each"]] == [True] * len(sweeps) + [False]
    assert not any(records["subject-1"]["score"]["each"][-1])


def test_what_a_name_has_to_do_with_a_thing_is_held_to_its_source(tmp_path: Path) -> None:
    kept = Kept("follows", tmp_path / "out")
    assert all(one["recall"][0] == one["recall"][1] > 0 for one in kept.scores("follows").values())
    [last] = kept.asked["beside-1"]["parts"]
    [passage, document] = sorted(kept.where[kept.own[last]["items"][0]["facts"][0]])
    for text, held in (
        (f"It has nothing to do with it [{passage}].", 1),
        (f"It sent greetings [{document}].", 1),
        ("It has nothing to do with it.", 0),
        ("It is one of its makers [chunk:999000].", 0),
    ):
        kept.states("beside-1", text)
        told = kept.scores("follows")["beside-1"]
        assert told["recall"] == [held, 1] and told["support"] == [0, 0]  # what else it cites is not held to this one


def test_a_call_that_was_stored_as_an_answer_states_nothing_of_any_part(wide: Kept) -> None:
    wide.states("wide-1", wide.true(*wide.asked["wide-1"]["parts"]) + '\n\nread({"refs": ["chunk:1"]})')
    told = wide.scores("wide")
    assert told["wide-1"]["recall"] == [0, 81] and told["wide-1"]["read"] == [81, 81, 0]
    assert told["wide-2"]["recall"] == [94, 94]


def test_a_question_about_the_conversation_is_held_to_what_that_conversation_had_told(talks: Kept) -> None:
    assert all(one["recall"][0] == one["recall"][1] > 0 for one in talks.scores("talks").values() if one["recall"])
    first = talks.asked["talk-1"]["parts"][0]
    lines = talks.true(first).splitlines()
    talks.states("talk-1", "\n".join(lines[:-2]))  # it left two things out, which is no fault of the memory
    whole = talks.scores("talks")
    items = len(talks.own[first]["items"])
    assert whole["talk-1"]["recall"] == [items - 2, items] and whole["again-1"]["recall"] == [items - 2] * 2
    talks.states("again-1", "\n".join(lines[:4]))  # the heading, an empty line and two things
    talks.states("talk-19", None)
    told = talks.scores("talks")
    assert told["again-1"]["recall"] == [2, items - 2]
    assert told["again-6"]["recall"] is None  # nothing was told that it could say again
    [one] = told["summary-1"]["each"]
    assert len(one) == 14 and all(one)  # of the things with a name, of its own conversation alone
    talks.states("summary-2", talks.summary("en"))
    assert talks.scores("talks")["summary-2"]["recall"] == [0, 14]


def test_what_a_turn_cites_may_have_been_read_anywhere_before_it_in_the_conversation(talks: Kept) -> None:
    _, arms = long.scored("talks", talks.arm.parent)
    assert agent_gate.ungrounded(talks.asked, arms["agent"]) == []
    seen = talks.true(*talks.asked["talk-1"]["parts"])
    talks.states("again-5", seen, read=False)
    talks.states("again-10", seen, read=False)  # the other conversation read it
    _, arms = long.scored("talks", talks.arm.parent)
    assert agent_gate.ungrounded(talks.asked, arms["agent"]) == ["again-10"]


def test_the_tables_are_printed_and_kept_in_the_run_s_record(
    wide: Kept, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    wide.states("wide-4", None, read=False)
    agent_gate.leave(tmp_path / "out", suite="agent-wide")
    assert long.main("read", "wide", str(tmp_path / "out")) == 0
    told = capsys.readouterr().out
    parts = "profile-1 roster-1 profile-5 roster-3 profile-7 roster-5"
    [row] = [line for line in told.splitlines() if line.startswith("| wide-1 |")]
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1:3] == [parts, "answered"] and cells[4:] == ["81/81", "81/81", "1", "1", "0.0100"]
    assert cells[3] == ", ".join(
        f"{len(wide.own[part]['items'])}/{len(wide.own[part]['items'])}" for part in parts.split()
    )
    assert "| wide | agent | 3/4 | 0.75 |" in told and "| wide, uk | agent | 1/2 | 0.50 |" in told
    assert "| wide | agent | 391 | 256 | 256 |" in told and "| questions asked | 6 of 6 |" in told
    assert "| subject | agent | 99 | 99 | 99 |" in told
    assert "| subject | agent | 2/2 | 1.00 |  | 1.0 |" in told  # no mark in it is judged, which is no support of 0
    assert "| wide | agent | 4 | 0 | 0 | 0 | 0.0 |" in told and "| long turns, by what they left | none |" in told
    assert "| answers that cite what was not read | none |" in told
    assert "agent: 6 tool calls in 6 turns" in told
    record = json.loads((tmp_path / "out" / "run.json").read_text("utf-8"))
    recalls = {"wide": {"en": 1.0, "uk": 0.5}, "subject": {"en": 1.0, "uk": 1.0}}
    assert record["metrics"]["arms"]["agent"]["recall"] == recalls and record["usd"] == 0.06
    found = {"planted": 391, "read": 256, "stated of the read": 256}
    assert record["metrics"]["passages"]["agent"]["wide"] == found


def test_it_is_asked_as_the_gate_is_of_the_corpus_that_the_list_names(
    run: Callable[..., Run],  # noqa: F811
    spend: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "aside").mkdir()
    service = Service(tmp_path / "aside")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/corpora/c":
            return httpx.Response(200, json={"corpus_id": "c", "profiles": {"growth": "growth:g@1"}})
        return service(request)

    run(service=answer)
    out = tmp_path / "wide"
    assert long.main("run", "wide", "c", HAIKU, str(spend), str(out), "agent", "wide-4") == 0
    record = json.loads((out / "run.json").read_text("utf-8"))
    assert (record["suite"], record["dataset"]) == ("agent-wide", dataset("dev-cases"))
    assert [question for _, question in service.asked] == [long.questions("wide")["wide-4"]["question"]]
    with pytest.raises(Refused, match="first is a baseline's name"):
        long.main("run", "wide", "c", HAIKU, str(spend), str(out), "first")


def test_a_question_of_many_is_projected_as_many_until_one_of_its_list_was_asked(
    run: Callable[..., Run],  # noqa: F811
    spend: Path,  # noqa: F811
) -> None:
    def wrote(row: str, price: float) -> None:
        with spend.open("a", encoding="utf-8") as file:
            file.write(f"2026-01-01,E1,{row},{HAIKU},2,{price}\n")

    lists, first = {what: long.questions(what) for what in ("wide", "talks")}, DESIGN["spend"]["first"][HAIKU]["agent"]
    wide, talks = (run(questions=questions).spend.projected for questions in lists.values())
    gate = run().spend.projected
    six, five, summary = lists["wide"]["wide-1"], lists["wide"]["wide-4"], lists["talks"]["summary-1"]
    assert (wide(six), wide(five)) == (pytest.approx(6 * first), pytest.approx(5 * first))
    assert talks(summary) == first  # one question, though it names no part
    wrote("dev/agent/sweep-2", 0.5)
    assert wide(six) == pytest.approx(6 * first)  # a question of the gate tells nothing of it
    wrote("wide/agent/wide-1", 1.25)
    assert wide(five) == 1.25 and talks(summary) == first  # in the other language too, and not a conversation's
    assert gate({"family": "roster"}) == 0.5  # nor the gate's
    wrote("talks/agent/talk-3", 0.02)
    assert talks(summary) == talks(lists["talks"]["again-5"]) == 0.02


def test_a_conversation_that_another_model_answered_in_is_begun_again(
    run: Callable[..., Run],  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "aside").mkdir()
    service, asked = Service(tmp_path / "aside"), long.questions("talks")
    run(service=service, questions=asked).run(["talk-3"])
    service.model = "another-model"
    with pytest.raises(Refused, match="another-model answered"):
        run(service=service, questions=asked).run(["talk-5"])
    service.model = HAIKU
    run(service=service, questions=asked).run(["talk-5"])
    assert [session for session, _ in service.asked] == ["s1"] * 4 + ["s2"] * 5


def test_what_fails_in_one_conversation_stops_the_other(
    run: Callable[..., Run],  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "aside").mkdir()
    service, asked = Service(tmp_path / "aside"), long.questions("talks")
    first, second, failed = asked["talk-1"]["question"], asked["talk-19"]["question"], threading.Event()

    def answer(request: httpx.Request) -> httpx.Response:
        question = json.loads(request.content or b"{}").get("question")
        if question == first:
            failed.set()
            return httpx.Response(500)
        if question == second:
            assert failed.wait(10)
            time.sleep(0.2)  # the runner has seen it by then
        return service(request)

    with pytest.raises(httpx.HTTPStatusError):
        run(service=answer, questions=asked).run([])
    assert [question for _, question in service.asked] == [second]  # of 24


def test_a_turn_that_failed_is_a_record_and_the_conversation_goes_on(
    run: Callable[..., Run],  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "aside").mkdir()
    asked = long.questions("talks")
    run(service=Service(tmp_path / "aside", replies=0), questions=asked).run(["talk-2"])
    service = Service(tmp_path / "aside")
    run(service=service, questions=asked).run(["talk-3"])
    assert [question for _, question in service.asked] == [asked["talk-3"]["question"]]
