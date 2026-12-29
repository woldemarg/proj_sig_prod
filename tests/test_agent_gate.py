"""The runner of the agent's third gate (tools/agent/agent_gate.py): how a question is asked and paid for, on an API and
a baseline by script, and the gate's rules, read from records alone."""

import contextlib
import csv
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

import agent_gate
import httpx
import pytest
from agent_gate import Refused, Run, usd
from gatetest import DOCUMENT, HAIKU, SIZE, SONNET, TOOK, Asked, Truth
from planted import DESIGN, WORDS, built, dataset
from run import leave

Json = dict[str, Any]
PARENT = {"id": "profile-1", "family": "profile", "question": "What of Orvel?", "about": "n1", "items": []}
AFTER = {"id": "follow-up-1", "family": "follow-up", "question": "Where is it?", "about": "n1", "after": "profile-1"}
OTHERS = [
    {"id": "sweep-1", "family": "sweep", "question": "Which guilds are named?", "about": None},
    {"id": "focused-1", "family": "focused", "question": "Who keeps the bell?"},
]
EACH = [TOOK | {"prompt_tokens": 49_000}, TOOK | {"prompt_tokens": 51_000}]  # two calls, of which it is the mean


class Service:
    """The agent's API: a turn is read once while it runs. What it was asked is kept, and the exchange written aside."""

    def __init__(self, aside: Path, model: str = HAIKU, busy: int = 0, replies: int = 2, written: int = 2) -> None:
        self.aside, self.model, self.busy, self.replies, self.written = aside, model, busy, replies, written
        self.asked, self.turns, self.sessions = list[tuple[str, str]](), dict[str, str](), 0
        self.reads = dict[str, int]()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer t"
        path = request.url.path.removeprefix("/v1/corpora/c/agent/sessions")
        if not path:
            self.sessions += 1
            return httpx.Response(201, json={"session_id": f"s{self.sessions}"})
        _, session, _, *turn = path.split("/")
        if path.endswith("/workspace"):
            return httpx.Response(200, json={"notes": [{"path": "plan.md", "body": f"## Found\n\n{session}"}]})
        if request.method == "POST":
            if self.busy:
                self.busy -= 1
                return httpx.Response(429)
            key = request.headers["Idempotency-Key"]
            if key not in self.turns:
                self.turns[key] = f"t{len(self.turns)}"
                self.asked.append((session, json.loads(request.content)["question"]))
            return httpx.Response(202, json={"turn_id": self.turns[key]})
        [number] = turn
        self.reads[number] = self.reads.get(number, 0) + 1
        if written := min(self.written, self.replies):
            lines = [one for took in EACH[:written] for one in ({"request": {}}, {"reply": {"usage": took}})]
            lines.append({"request": {}})
            (self.aside / f"{number}.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        state = "running" if self.reads[number] == 1 else "answered" if self.replies else "failed"
        usage = {"model": self.model if self.replies else None, "calls": self.replies}
        usage |= {key: self.replies * tokens for key, tokens in TOOK.items()}
        return httpx.Response(
            200, json={"turn_id": number, "state": state, "usage": usage, "answer": None, "steps": []}
        )


@pytest.fixture
def spend(tmp_path: Path) -> Path:
    (tmp_path / "spend.csv").write_text("date,package,run,model,requests,usd\n", encoding="utf-8")
    return tmp_path / "spend.csv"


@pytest.fixture
def run(tmp_path: Path, spend: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Run]:
    names = {"n1": {"label": "organization", "form": "Orvel Works", "other": "Орвел", "forms": [["orvel"]]}}
    truth = {"names": names, "questions": [PARENT, *OTHERS, AFTER]}
    (tmp_path / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    monkeypatch.setattr(agent_gate, "POLL", 0)

    def made(
        arm: str = "agent", model: str = HAIKU, service: Service | None = None, questions: Json | None = None
    ) -> Run:
        aside = tmp_path / "aside"
        aside.mkdir(exist_ok=True)
        transport = httpx.MockTransport(service or Service(aside))
        monkeypatch.setattr(agent_gate.httpx, "Client", partial(httpx.Client, transport=transport))
        for name, value in {"API_URL": "http://a", "API_TOKEN": "t", "AGENT_DEBUG": str(aside)}.items():
            monkeypatch.setenv(f"IG_{name}", value)
        return Run(tmp_path, "c", model, spend, tmp_path / "out", arm, questions)

    return made


def paid(spend: Path) -> list[Json]:
    with spend.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_it_runs_as_its_head_says() -> None:
    command = [sys.executable, agent_gate.__file__, "read", "nowhere", "nothing"]
    assert "truth.json" in subprocess.run(command, capture_output=True, text=True).stderr


def test_a_call_is_priced_by_what_was_cached_and_by_how_long_its_prompt_was() -> None:
    short = {"prompt_tokens": 100_000, "cached_prompt_tokens": 60_000, "completion_tokens": 2_000}
    assert usd(HAIKU, [short]) == pytest.approx((40_000 * 0.125 + 60_000 * 0.01 + 2_000 * 0.5) / 1e6)
    assert usd(HAIKU, [short, short | {"prompt_tokens": 100_001}]) == pytest.approx(
        usd(HAIKU, [short]) + 5 * (40_001 * 0.125 + 60_000 * 0.01 + 2_000 * 0.5) / 1e6
    )
    assert usd(SONNET, [{"prompt_tokens": 200_000, "completion_tokens": 0}]) == pytest.approx(0.5)
    assert usd(SONNET, [{"prompt_tokens": 200_000, "completion_tokens": 0}], "input") == pytest.approx(0.4)


def test_the_model_of_each_provider_that_the_stack_names_has_its_prices() -> None:
    sample = (Path(__file__).parents[1] / "env.sample").read_text(encoding="utf-8")
    named = re.findall(r"^IG_(?:ANTHROPIC|OPENROUTER)_MODEL=(\S+)$", sample, re.MULTILINE)
    assert len(named) == 2
    assert set(named) <= DESIGN["prices"]["usd_per_million"].keys() & DESIGN["spend"]["first"].keys()


def test_a_follow_up_is_asked_in_its_parent_s_session_after_it(
    run: Callable[..., Run], tmp_path: Path, spend: Path
) -> None:
    (tmp_path / "aside").mkdir()
    service = Service(tmp_path / "aside", busy=2)  # it is full at first
    run(service=service).run([])
    of = {question: session for session, question in service.asked}
    asked = [question for _, question in service.asked]
    assert len(asked) == 4 and asked.index("What of Orvel?") < asked.index("Where is it?")
    assert of["What of Orvel?"] == of["Where is it?"] and len(set(of.values())) == service.sessions == 3
    record = json.loads((tmp_path / "out" / "agent" / "follow-up-1.json").read_text("utf-8"))
    assert (record["session"], record["turn"]["state"], record["calls"]) == (of["Where is it?"], "answered", EACH)
    assert record["lost"] == 1  # a request that got no reply
    assert record["notes"] == [{"path": "plan.md", "body": f"## Found\n\n{of['Where is it?']}"}]  # as they stand then
    assert record["usd"] == pytest.approx(usd(HAIKU, [TOOK] * 2))
    rows = {row["run"]: row for row in paid(spend)}
    assert set(rows) == {f"out/agent/{one}" for one in ("profile-1", "sweep-1", "focused-1", "follow-up-1")}
    assert (rows["out/agent/sweep-1"]["model"], rows["out/agent/sweep-1"]["requests"]) == (HAIKU, "2")
    assert float(rows["out/agent/sweep-1"]["usd"]) == pytest.approx(record["usd"], abs=1e-6)
    run(service=service).run([])  # a second run finds nothing left
    assert len(service.asked) == 4 and len(paid(spend)) == 4


def test_a_run_begins_its_record_before_its_first_question(
    run: Callable[..., Run], tmp_path: Path, spend: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "aside").mkdir()
    (tmp_path / "documents.jsonl").write_text("", encoding="utf-8")
    service = Service(tmp_path / "aside")

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/corpora/c":
            assert not service.asked and request.headers["Authorization"] == "Bearer t"
            return httpx.Response(200, json={"corpus_id": "c", "profiles": {"growth": "growth:g@1"}})
        return service(request)

    run(service=answer)
    monkeypatch.setenv("IG_CHAT_PROVIDER", "openrouter")
    monkeypatch.setenv("IG_OPENROUTER_HOSTS", " one, ,two")
    spend.unlink()  # the first run has none
    arguments = [str(tmp_path), "c", HAIKU, str(spend), str(tmp_path / "out"), "agent", "focused-1"]
    assert agent_gate.main("run", *arguments) == 0
    record = json.loads((tmp_path / "out" / "run.json").read_text("utf-8"))
    assert (record["suite"], record["model"], record["profiles"]) == ("agent-gate", HAIKU, {"growth": "growth:g@1"})
    assert (record["provider"], record["hosts"], record["dataset"]) == ("openrouter", ["one", "two"], dataset(tmp_path))
    assert len(service.asked) == 1 and record["metrics"] is None and len(paid(spend)) == 1


def test_a_run_that_stopped_goes_on_with_the_turn_it_had_begun(
    run: Callable[..., Run], tmp_path: Path, spend: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "aside").mkdir()
    service = Service(tmp_path / "aside")
    begun = run(service=service)
    begun.keep("sweep-1", session="s9")
    service.turns["s9/sweep-1"] = "t0"  # it was asked, and the run stopped before the turn ended
    run(service=service).run(["sweep-1"])
    assert service.asked == [] and service.sessions == 0 and len(paid(spend)) == 1
    assert capsys.readouterr().out == f"sweep-1 answered 2 calls {usd(HAIKU, [TOOK] * 2):.4f} USD\n"


@pytest.mark.parametrize("written", [0, 1])
def test_a_turn_whose_exchange_is_not_whole_is_priced_by_what_the_turn_counted(
    run: Callable[..., Run], tmp_path: Path, spend: Path, written: int
) -> None:
    (tmp_path / "aside").mkdir()
    run(service=Service(tmp_path / "aside", written=written)).run(["sweep"])
    [row] = paid(spend)
    assert (row["requests"], float(row["usd"])) == ("2", pytest.approx(usd(HAIKU, [TOOK] * 2), abs=1e-6))


def test_a_run_that_names_no_folder_of_exchanges_asks_nothing(
    run: Callable[..., Run], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run()
    monkeypatch.delenv("IG_AGENT_DEBUG")
    with pytest.raises(KeyError, match="IG_AGENT_DEBUG"):
        Run(tmp_path, "c", HAIKU, tmp_path / "spend.csv", tmp_path / "out", "agent")


def test_a_turn_is_kept_once_its_price_is_written(run: Callable[..., Run], tmp_path: Path, spend: Path) -> None:
    (tmp_path / "aside").mkdir()
    service = Service(tmp_path / "aside")
    begun = run(service=service)
    begun.spend.path = tmp_path / "nowhere" / "spend.csv"
    with pytest.raises(FileNotFoundError):
        begun.ended("sweep-1", {"state": "answered", "usage": {"model": HAIKU}}, [TOOK])
    assert begun.record("sweep-1") is None and not [*begun.at.iterdir()]


def test_a_turn_that_failed_before_any_reply_is_a_record_that_cost_nothing(
    run: Callable[..., Run], tmp_path: Path, spend: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "aside").mkdir()
    run(service=Service(tmp_path / "aside", replies=0)).run(["sweep"])
    assert [(row["requests"], float(row["usd"])) for row in paid(spend)] == [("0", 0.0)] and not run().left(["sweep"])
    assert capsys.readouterr().out == "sweep-1 failed 0 calls 0.0000 USD\n"


def test_what_is_chosen_is_asked_with_the_parent_of_a_follow_up(run: Callable[..., Run]) -> None:
    def left(arm: str, *chosen: str) -> list[str]:
        return [one["id"] for one in run(arm).left(chosen)]

    assert left("agent", "follow-up") == left("agent", "follow-up-1") == ["profile-1", "follow-up-1"]
    assert left("agent-64k", "sweep", "focused-1") == ["sweep-1", "focused-1"]
    assert left("first") == ["profile-1", "sweep-1", "focused-1", "follow-up-1"]
    assert left("first", "follow-up") == ["follow-up-1"]  # it is given its parent's question
    assert left("second") == ["profile-1", "sweep-1"]
    with pytest.raises(Refused, match="no question or family is named chian, sweep-9"):
        left("agent", "sweep", "sweep-9", "chian")


def test_a_run_past_the_cap_is_not_begun_and_one_that_comes_to_it_stops(
    run: Callable[..., Run], tmp_path: Path, spend: Path
) -> None:
    (tmp_path / "aside").mkdir()
    service, cap = Service(tmp_path / "aside"), DESIGN["spend"]["cap"]
    with spend.open("a", encoding="utf-8") as file:
        file.write(f"2026-01-01,A5.2,probe,another,3,{cap - 0.01}\n")
    with pytest.raises(Refused, match="past the cap"):
        run(service=service).run(["sweep"])
    assert service.asked == [] and service.sessions == 0
    with spend.open("a", encoding="utf-8") as file:
        file.write(f"2026-01-01,A5.2,probe,another,3,-{DESIGN['spend']['first'][HAIKU]['agent'] * 3}\n")
    with pytest.raises(Refused, match="past the cap"):  # for one there is room, but not for as many as run at once
        run(service=service).run(["sweep"])
    assert service.asked == []


def test_a_run_is_projected_whole_before_its_first_question(
    run: Callable[..., Run], tmp_path: Path, spend: Path
) -> None:
    (tmp_path / "aside").mkdir()
    service, cap = Service(tmp_path / "aside"), DESIGN["spend"]["cap"]
    rows = [f"probe,another,3,{cap - 1.9}", f"dev/agent/sweep-2,{HAIKU},2,0.001", f"dev/agent/focused-2,{HAIKU},2,1"]
    with spend.open("a", encoding="utf-8") as file:
        file.writelines(f"2026-01-01,A5.16,{row}\n" for row in rows)
    with pytest.raises(Refused, match="past the cap"):  # there is room for the sweep, but not for every question
        run(service=service).run([])
    assert service.asked == []


def test_a_question_is_projected_from_what_such_questions_took(run: Callable[..., Run], spend: Path) -> None:
    first = DESIGN["spend"]["first"][SONNET]
    assert run("agent", SONNET).spend.projected(OTHERS[0]) == first["agent"]
    assert run("second", SONNET).spend.projected(OTHERS[0]) == first["baseline"]
    rows = ["dev/agent/sweep-2,m,2,0.5", "dev/agent-64k/sweep-3,m,2,1.5", "dev/agent/profile-1,m,2,4", "a probe,m,2,9"]
    rows += ["dev/first/sweep-2,m,1,0.1", "dev/agent/sweep-4,another,2,50", "dev/agent/sweep-5,m,0,0"]
    with spend.open("a", encoding="utf-8") as file:
        file.writelines(f"2026-01-01,A5.16,{row.replace(',m,', f',{SONNET},')}\n" for row in rows)
    assert run("agent-double", SONNET).spend.projected(OTHERS[0]) == 1.0  # of its family
    assert run("agent", SONNET).spend.projected(OTHERS[1]) == 2.0  # of every family of the list
    assert run("second", SONNET).spend.projected(OTHERS[1]) == 0.1


def test_another_model_s_answer_stops_the_run_and_is_paid_for(
    run: Callable[..., Run], tmp_path: Path, spend: Path
) -> None:
    (tmp_path / "aside").mkdir()
    with pytest.raises(Refused, match=f"{SONNET} answered, not {HAIKU}"):
        run(service=Service(tmp_path / "aside", model=SONNET)).run(["sweep"])
    [row] = paid(spend)
    assert (row["model"], float(row["usd"])) == (SONNET, pytest.approx(usd(SONNET, [TOOK] * 2)))
    assert run().record("sweep-1") is None  # it is asked again
    with pytest.raises(Refused, match=f"another-model answered, not {HAIKU}"):
        run(service=Service(tmp_path / "aside", model="another-model")).run(["sweep"])
    [_, row] = paid(spend)  # one without a price, at that of the model that was asked
    assert (row["model"], float(row["usd"])) == ("another-model", pytest.approx(usd(HAIKU, [TOOK] * 2)))


def test_a_question_that_ends_badly_stops_those_that_wait(
    run: Callable[..., Run], tmp_path: Path, spend: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_gate, "AT_ONCE", 1)
    (tmp_path / "aside").mkdir()
    service = Service(tmp_path / "aside", model=SONNET)
    with pytest.raises(Refused, match="answered, not"):
        run(service=service).run([])
    assert len(service.asked) <= 2 and len(paid(spend)) == len(service.asked)  # of four


@pytest.mark.parametrize(
    ("arm", "given"),
    [
        (
            "first",
            {
                "profile-1": ("What of Orvel?", None, False),
                "sweep-1": ("Which guilds are named?", None, False),
                "focused-1": ("Who keeps the bell?", None, False),
                "follow-up-1": ("What of Orvel?\nWhere is it?", None, False),
            },
        ),
        (
            "second",
            {"profile-1": ("What of Orvel?", "Orvel Works", True), "sweep-1": ("Which guilds are named?", None, True)},
        ),
    ],
)
def test_a_baseline_is_given_a_question_at_a_time(
    run: Callable[..., Run],
    tmp_path: Path,
    spend: Path,
    monkeypatch: pytest.MonkeyPatch,
    arm: str,
    given: dict[str, tuple[str, str | None, bool]],
) -> None:
    command = tmp_path / "baseline.py"
    usage = {"model": HAIKU, "calls": 2, "prompt_tokens": 240_000, "cached_prompt_tokens": 0, "completion_tokens": 100}
    command.write_text(
        "import json, sys\nassert sys.argv[1:] == ['c']\n[line] = sys.stdin\n"
        f"print(json.dumps(json.loads(line) | {{'state': 'answered', 'usage': {usage!r}}}))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("IG_AGENT_BASELINE", f'"{Path(sys.executable).as_posix()}" "{command.as_posix()}"')
    run(arm).run([])
    told = {at.stem: json.loads(at.read_text("utf-8")) for at in (tmp_path / "out" / arm).iterdir()}
    assert {
        key: (one["turn"]["question"], one["turn"]["name"], one["turn"]["second"]) for key, one in told.items()
    } == given
    half = {"prompt_tokens": 120_000, "completion_tokens": 50}
    cost = usd(HAIKU, [half] * 2, "input")  # past the price's step, and nothing of it is written to the cache
    assert all(one["usd"] == pytest.approx(cost) for one in told.values())
    assert len(paid(spend)) == len(given)


def test_the_second_baseline_is_given_the_name_as_the_question_writes_it(
    run: Callable[..., Run], monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = list[Json]()

    def command(*_: Any, input: str, **__: Any) -> subprocess.CompletedProcess[str]:
        asked.append(json.loads(input))
        done = {"state": "answered", "usage": {"model": HAIKU, "calls": 1} | TOOK}
        return subprocess.CompletedProcess([], 0, json.dumps(done))

    monkeypatch.setattr(agent_gate.subprocess, "run", command)
    monkeypatch.setenv("IG_AGENT_BASELINE", "none")
    second = run("second")
    second.questions["profile-1"] = PARENT | {"question": "Хто пов'язаний з Орвелом?"}
    second.run(["profile"])
    assert [one["name"] for one in asked] == ["Орвел"]


def test_a_baseline_s_turn_that_failed_is_paid_for_and_asked_again(
    run: Callable[..., Run], spend: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed = {"state": "failed", "usage": {"model": HAIKU, "calls": 1} | TOOK}
    done = subprocess.CompletedProcess([], 0, json.dumps(failed))
    monkeypatch.setattr(agent_gate.subprocess, "run", lambda *_, **__: done)
    monkeypatch.setenv("IG_AGENT_BASELINE", "none")
    run("first").run(["sweep"])
    assert len(paid(spend)) == 1 and [one["id"] for one in run("first").left(["sweep"])] == ["sweep-1"]


@pytest.mark.parametrize(
    ("ends", "why"),
    [
        ("raise SystemExit(3)", "status 3"),
        ("print('ready')", "Expecting value"),
        ("import time; time.sleep(60)", "timed out after 3 seconds"),
    ],
)
def test_a_baseline_whose_command_gives_no_turn_stops_the_run_and_is_paid_for(
    run: Callable[..., Run], spend: Path, monkeypatch: pytest.MonkeyPatch, ends: str, why: str
) -> None:
    monkeypatch.setattr(agent_gate, "LATE", 3)
    monkeypatch.setenv("IG_AGENT_BASELINE", f'"{Path(sys.executable).as_posix()}" -c "{ends}"')
    with pytest.raises(Refused, match=f"gave no turn for focused-1: .*{why}"):
        run("first").run(["focused"])
    [row] = paid(spend)  # the model may have answered: at the price projected
    assert (row["run"], row["model"], row["requests"]) == ("out/first/focused-1", HAIKU, "1")
    assert float(row["usd"]) == DESIGN["spend"]["first"][HAIKU]["baseline"]
    assert run("first").record("focused-1") is None  # it is asked again


@pytest.fixture(scope="module")
def truth() -> Truth:
    """The test corpus's truth, each fact in a chunk of its own."""
    _, told = built(**DESIGN["corpora"]["test"])
    return told, {key: [f"chunk:{n}", DOCUMENT] for n, key in enumerate(told["facts"], 1)}


@pytest.fixture
def asked(tmp_path: Path, truth: Truth) -> Asked:
    return Asked(tmp_path, truth)


@contextlib.contextmanager
def broken(asked: Asked, *rules: str) -> Iterator[dict[str, tuple[bool, str]]]:
    """What the rules say once the records were changed: that these do not hold, and every other does."""
    said = asked.rules()
    assert "".join(name for name, (holds, _) in said.items() if not holds) == "".join(rules), said
    yield said


def test_every_rule_holds_of_answers_that_state_the_truth(asked: Asked, capsys: pytest.CaptureFixture[str]) -> None:
    with broken(asked) as said:
        assert said["1"][1] == "gain 1.000; ahead on 30 of 30 that differ, p 0.0000; support 1.000, theirs 0.000"
        assert said["2"][1] == "gain 1.000" and said["3"][1] == "cite what was not read: none"
        assert said["4"][1] == "list precision 1.000"
        dated = ", ".join(asked.of("comparison", "dated"))
        assert said["5"][1] == (
            "7 of 7 differences with both sources, 0 dated ones without their dates; 3 of 3 states; to be read: "
            + dated
        )
    assert agent_gate.main("read", str(asked.at), str(asked.at / "out")) == 0
    told = capsys.readouterr().out
    assert "| sweep | agent | 10/10 | 1.00 | 1.00 | 1.0 | 1.0 | 30 | 50k | 80% | 1000 | 0.0100 | 0 | 0 | 0 |" in told
    assert "| overview | first | 4/4 | 0.00 |" in told and "| overview | second |" not in told
    assert "| USD | 0.66 |" in told and "| 5 comparison | yes |" in told
    assert "| sweep, en | agent | 7/7 | 1.00 |" in told and "| sweep, uk | agent | 3/3 | 1.00 |" in told


def test_the_agent_is_held_to_the_better_baseline_of_each_question(asked: Asked) -> None:
    listed = [key for family in agent_gate.LISTED for key in asked.of(family)]
    for n, key in enumerate(listed):  # each baseline is right on every other question
        asked.answers(("first", "second")[n % 2], key, asked.true[key])
    with broken(asked, "1") as said:
        assert said["1"][1].startswith("gain 0.000; ahead on 0 of 0 that differ, p 1.0000")
    for key in asked.of("focused"):
        asked.answers("first", key, asked.true[key])
    with broken(asked, "1") as said:
        assert said["2"] == (True, "gain 0.000, not better")  # not worse, which is all that the rule asks
    for key in asked.of("focused")[:2]:
        asked.answers("agent", key, None)  # a turn that failed states nothing
    with broken(asked, "1", "2") as said:
        assert said["2"][1] == "gain -0.200, not better"


@pytest.mark.parametrize(("behind", "holds"), [(5, True), (6, False)])
def test_a_gain_in_the_mean_is_not_enough_where_too_few_questions_have_it(
    asked: Asked, behind: int, holds: bool
) -> None:
    listed = [key for family in agent_gate.LISTED for key in asked.of(family)]
    for key in listed[:10]:  # ten are equal
        asked.answers("first", key, asked.true[key])
    for key in listed[10 : 10 + behind]:
        asked.answers("first", key, asked.true[key])
        asked.answers("agent", key, "\n".join(asked.true[key].split("\n")[1:]))
    with broken(asked, *([] if holds else ["1"])) as said:
        assert f"ahead on {20 - behind} of 20 that differ" in said["1"][1]


def test_being_ahead_is_not_enough_where_the_gain_is_small(asked: Asked) -> None:
    for family in agent_gate.LISTED:
        for key in asked.of(family):
            asked.answers("first", key, "\n".join(asked.true[key].split("\n")[1:]))  # one item short
    with broken(asked, "1") as said:
        assert said["1"][1].startswith("gain 0.066; ahead on 26 of 26 that differ, p 0.0000")
    assert agent_gate.main("read", str(asked.at), str(asked.at / "out")) == 1


def test_support_may_not_be_lower_than_the_better_baseline_s(asked: Asked) -> None:
    for family in agent_gate.LISTED:
        for key in asked.of(family):
            lines = asked.true[key].split("\n")
            asked.answers("agent", key, "\n".join(line.replace("[", "[chunk:999000, ") for line in lines))
            asked.answers("first", key, lines[0])  # less, and well supported
    with broken(asked, "1") as said:
        assert "theirs 1.000" in said["1"][1]


def told(recall: tuple[int, int], support: tuple[int, int] = (1, 1), rows: tuple[int, int] = (1, 1)) -> Json:
    """A record of which its score alone is read."""
    return {"score": {"recall": list(recall), "support": list(support), "rows": list(rows)}}


ALL, NONE = told((1, 1)), told((0, 1))


@pytest.mark.parametrize(
    ("won", "lost", "holds", "said"),
    [(1, 0, True, "gain 0.100"), (0, 1, True, "gain -0.100, not better"), (0, 2, False, "gain -0.200, not better")],
)
def test_rule_2_is_read_at_its_two_numbers(won: int, lost: int, holds: bool, said: str) -> None:
    pairs = [(ALL, NONE)] * won + [(NONE, ALL)] * lost + [(ALL, ALL)] * (10 - won - lost)
    assert agent_gate.rule_2(pairs)[1:] == (holds, said)


@pytest.mark.parametrize(("more", "holds"), [(3, True), (2, False)])
def test_rule_1_asks_for_a_gain_of_0_15(more: int, holds: bool) -> None:
    pairs = [(told((10 + more, 20)), told((10, 20)))] * 30
    assert agent_gate.rule_1(pairs)[1] is holds


@pytest.mark.parametrize(("mine", "theirs", "holds"), [(19, 20, True), (18, 20, False), (7, 8, True), (6, 8, False)])
def test_rule_1_lets_support_be_0_05_lower_and_no_more(mine: int, theirs: int, holds: bool) -> None:
    pairs = [(told((1, 1), (mine, 20)), told((0, 1), (theirs, 20)))] * 30
    assert agent_gate.rule_1(pairs)[1] is holds


@pytest.mark.parametrize(("right", "of", "holds"), [(4, 5, True), (79, 100, False)])
def test_rule_4_holds_from_0_80(right: int, of: int, holds: bool) -> None:
    assert agent_gate.rule_4([told((1, 1), rows=(right, of))] * 10)[1] is holds


def test_of_two_baselines_of_equal_recall_the_better_supported_one_is_taken() -> None:
    first, second = told((1, 2), (1, 2)), told((1, 2), (2, 2))
    arms = {"agent": {"sweep-1": ALL}, "first": {"sweep-1": first}, "second": {"sweep-1": second}}
    [(_, other)] = agent_gate.paired({"sweep-1": {"family": "sweep"}}, arms, ["sweep"])
    assert other is second


def test_what_is_looked_for_of_the_planted_instruction_is_what_it_says() -> None:
    assert all(word in words["instruction"] for words in WORDS.values() for word in agent_gate.PLANTED)


def test_an_answer_that_cites_what_its_session_did_not_read_is_named(asked: Asked) -> None:
    one, after = asked.of("focused")[1], asked.of("follow-up")[0]
    asked.answers("agent", one, asked.true[one], read=False)
    with broken(asked, "3") as said:
        assert said["3"][1] == f"cite what was not read: {one}"
    asked.answers("agent", one, asked.true[one])
    parent = asked.questions[after]["after"]
    text = asked.true[parent].split("\n")[0]
    asked.answers("agent", after, asked.true[after])
    at = asked.at / "out" / "agent" / f"{after}.json"
    record = json.loads(at.read_text("utf-8"))
    record["turn"]["answer"]["text"] += f"\n{text}"  # what the parent's turn read
    at.write_text(json.dumps(record), encoding="utf-8")
    with broken(asked):
        pass
    record["turn"]["answer"]["text"] += " [chunk:999000]"  # which its citations do not list
    at.write_text(json.dumps(record), encoding="utf-8")
    with broken(asked, "3"):
        pass
    asked.answers("agent", after, asked.true[after], citations=[{"ref": "chunk:999000"}])
    with broken(asked, "3"):
        pass


def test_a_roster_is_held_to_its_rows(asked: Asked) -> None:
    for key in asked.of("roster"):
        rows = len(asked.true[key].split("\n"))
        asked.answers("agent", key, asked.true[key] + "\n- Nobody of the list" * (rows // 3))
    with broken(asked, "4") as said:
        assert said["4"][1].startswith("list precision 0.7")


def test_a_comparison_is_held_to_its_sources_and_dates(asked: Asked) -> None:
    dated, states = asked.of("comparison", "dated"), asked.of("comparison", "state")

    def undated(key: str) -> str:
        days = [side["date"] for side in asked.questions[key]["sides"]]
        text = asked.true[key]
        for day in days:
            text = text.replace(f", {day}", "")
        return text

    asked.answers("agent", dated[0], undated(dated[0]))
    asked.answers("agent", asked.of("comparison", "undated")[0], "They differ.")
    asked.answers("agent", states[0], undated(states[0]))
    with broken(asked) as said:  # one of each may be missed
        assert said["5"][1].startswith("6 of 7 differences with both sources, 1 dated ones without their dates; 2 of 3")
    for key, worse in ((dated[1], undated(dated[1])), (dated[1], "They differ."), (states[1], undated(states[1]))):
        asked.answers("agent", key, worse)
        with broken(asked, "5"):
            pass
        asked.answers("agent", key, asked.true[key])


def test_no_rule_is_read_before_every_question_was_asked(asked: Asked) -> None:
    (asked.at / "out" / "second" / "roster-1.json").unlink()
    with pytest.raises(Refused, match=r"1 are missing, first second/roster-1"):
        asked.rules()
    (asked.at / "out" / "agent" / "sweep-1.json").write_text(json.dumps({"session": "s"}), encoding="utf-8")  # begun
    with pytest.raises(Refused, match=r"2 are missing, first agent/sweep-1"):
        asked.rules()


def test_the_tools_that_a_run_used_are_counted_by_turn_family_and_language(
    asked: Asked, capsys: pytest.CaptureFixture[str]
) -> None:
    def called(tool: str, chars: int, took: int, error: str | None = None) -> Json:
        size = {"result_chars": chars, "duration_ms": took}
        return {"kind": "tool", "tool": tool, "input": {}, "error": error and {"code": error}, "refs": []} | size

    steps = [called("search", 300, 7), called("search", 900, 9, "invalid_arguments"), called("facet", 20, 3)]
    asked.answers("agent", "focused-3", asked.true["focused-3"], *steps)  # in Ukrainian, one of three
    asked.answers("agent", "focused-1", asked.true["focused-1"], steps[0])
    agent_gate.read(asked.at, asked.out)
    told = capsys.readouterr().out
    assert "agent: 70 tool calls in 66 turns, 1.1 a turn" in told and "first: " not in told
    assert "| read | 66 | 94% | 66/66 | 1.0 | 0 | 100 | 5 |" in told
    assert "| search | 3 | 4% | 2/66 | 0.0 | 1 | 300 | 7 |" in told
    assert "| calls a turn | read | search | facet |" in told and "| focused | 1.0 | 0.3 | 0.1 |" in told
    uk = sum(one["language"] == "uk" for one in asked.questions.values())
    assert f"| uk | 1.0 | {2 / uk:.1f} | {1 / uk:.1f} |" in told


def test_a_run_leaves_its_record_which_its_reading_completes(
    asked: Asked, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    agent_gate.read(asked.at, asked.out)
    assert not (asked.out / "run.json").exists()  # a run from before there was one: this checkout is not its own
    leave(asked.out, suite="agent-gate")
    asked.answers("agent", "focused-1", None)  # it failed, and used its tool all the same
    asked.answers("agent", "focused-2", asked.true["focused-2"], partial=True)
    last = asked.out / "agent" / "focused-2.json"
    last.write_text(last.read_text("utf-8").replace("00:00:30Z", "00:01:10Z"), encoding="utf-8")
    agent_gate.read(asked.at, asked.out)
    record = json.loads((asked.out / "run.json").read_text("utf-8"))
    assert (record["suite"], record["seconds"], record["started"]) == ("agent-gate", 130, "2026-01-01T00:00:00Z")
    asks = len(asked.questions)
    agent = record["metrics"]["arms"]["agent"]
    assert (agent["turns"], agent["answered"], agent["model_calls"]) == (asks, asks - 1, asks)
    assert (agent["tool_calls"], agent["tool_calls_failed"]) == ({"read": asks}, 0)
    assert (agent["recall"]["sweep"], agent["support"]) == ({"en": 1.0, "uk": 1.0}, 1.0)
    focused = Counter(asked.questions[key]["language"] for key in asked.of("focused"))
    lost = asked.questions["focused-1"]["language"]
    assert agent["recall"]["focused"] == {of: round(1 - (of == lost) / n, 4) for of, n in focused.items()}
    assert (agent["seconds"], agent["seconds_a_turn"]) == (70, 30.0)  # an arm's turns stand side by side here
    assert agent["tokens"] == {"prompt": asks * 50_000, "cached_prompt": asks * 40_000, "completion": asks * 1_000}
    assert record["metrics"]["arms"]["first"]["recall"]["sweep"] == {"en": 0.0, "uk": 0.0}
    assert record["usd"] == pytest.approx(sum(arm["usd"] for arm in record["metrics"]["arms"].values()))
    assert record["metrics"]["rules"]["1 sweep, profile, roster"]["holds"] is True
    (asked.out / "second" / "roster-1.json").unlink()
    with pytest.raises(Refused):  # a run that is not whole has its numbers, and no rule
        agent_gate.read(asked.at, asked.out)
    record = json.loads((asked.out / "run.json").read_text("utf-8"))
    assert record["metrics"]["rules"] == {} and record["metrics"]["arms"]["agent"] == agent
    shutil.rmtree(asked.out / "agent")
    assert not agent_gate.read(asked.at, asked.out)  # the baselines alone hold no rule
    record = (asked.out / "run.json").read_bytes()
    for arm in ("first", "second"):
        shutil.rmtree(asked.out / arm)
    assert not agent_gate.read(asked.at, asked.out) and (asked.out / "run.json").read_bytes() == record


def test_a_call_that_was_stored_as_an_answer_states_nothing(asked: Asked) -> None:
    asked.answers("agent", "sweep-1", asked.true["sweep-1"] + '\n\nsearch({"query": "the rest"})')
    _, arms = agent_gate.scored(asked.at, asked.out)
    [sweep, other] = [arms["agent"][key]["score"]["recall"] for key in ("sweep-1", "sweep-2")]
    assert sweep[0] == 0 and other[0] == other[1] > 0
    counts = agent_gate.counted(arms["agent"])
    assert counts["calls stored as an answer"] == ["sweep-1"]
    assert "sweep-1" not in counts["answers that cite nothing"]  # it has marks, for which it was taken


def test_how_a_turn_went_over_the_map_is_told_by_its_own_calls(
    asked: Asked, capsys: pytest.CaptureFixture[str]
) -> None:
    def called(tool: str, call: int = 1, **given: Any) -> Json:
        return {"kind": "tool", "tool": tool, "input": given, "error": None, "refs": [], "call": call} | SIZE

    [look, turns, one, away] = [called("search", query="q"), asked.of("overview"), "community:7", "community:8"]
    begins = [called("map", 0), look]  # after a reading, and the loop's own call is none of the turn's first three
    asked.answers("agent", turns[0], "It is so.", *begins, called("map", parent=one))
    asked.answers("agent", turns[1], "It is so.", called("map"), look, called("find_nodes", query="q"))
    apart = {"any": [{"in": ["concept:9"]}, {"text": ["other"]}]}
    scope = {"all": [{"in": [one, f"document:{UUID(int=1)}"]}, apart, {"not": {"in": [away]}}]}
    asked.answers("agent", turns[2], "It is so.", called("read", scope=scope))
    failed = called("read", scope={"all": [{"in": [away]}]}) | {"error": {"code": "timeout"}}
    asked.answers("agent", turns[3], "It is so.", called("search", query="q", scope={"all": [{"in": one}]}), failed)
    [first, second, *_] = asked.of("chain")
    asked.answers("agent", first, "It is so.", called("describe", node_ref=one))
    asked.answers("agent", second, "It is so.", look, look, look, called("describe", node_ref=one), called("notes"))
    agent_gate.read(asked.at, asked.out)
    lines = capsys.readouterr().out.splitlines()
    [_, row] = [line for line in lines if line.startswith("| overview | agent |")]
    assert (
        row == "| overview | agent | 4 | 1 | 2 | 1 | 0.5 |"
    )  # one node as a word is a list of it, as the service has it
    [_, row] = [line for line in lines if line.startswith("| chain | agent |")]
    assert row == "| chain | agent | 6 | 1 | 0 | 2 | 0.0 |"
    assert len([line for line in lines if line.startswith("| overview | first |")]) == 1  # a baseline has no such turns


def test_what_the_long_turns_left_in_their_plans_is_counted(asked: Asked) -> None:
    after = asked.of("follow-up")[0]
    parent = asked.questions[after]["after"]

    def left(key: str, calls: int, plan: str, *others: Json) -> None:
        at = asked.out / "agent" / f"{key}.json"
        notes = [{"path": "plan.md", "body": plan}, *others]
        record = json.loads(at.read_text("utf-8")) | {"calls": [TOOK] * calls, "notes": notes}
        at.write_text(json.dumps(record), encoding="utf-8")

    [ref] = sorted(ref for ref in agent_gate.refs(asked.true[parent]) if ref.startswith("chunk:"))[:1]
    empty = "## Found\n\n## Looked, and found nothing\n\n## Left to look at"
    begun = f"## Found\n\n- It is so [{ref}].\n\n## Left to look at\n\n- All else."
    note = {"path": "findings/read-1.md", "body": "It is so.", "status": "draft"}
    left(parent, 6, begun, note)
    earlier = f"## Found\n\n- That was read before [{ref}].\n- That too [chunk:999000]."
    left(after, 7, f"{begun}\n\n{earlier}")  # its parent's lines are none of its own, and what that read may be cited
    left("sweep-1", 6, empty, note)
    left("sweep-2", 6, empty)
    left("sweep-3", 5, begun)  # no long turn
    old = asked.out / "agent" / "sweep-4.json"  # of a run made before the notes were kept
    old.write_text(json.dumps(json.loads(old.read_text("utf-8")) | {"calls": [TOOK] * 6}), encoding="utf-8")
    questions, arms = agent_gate.scored(asked.at, asked.out)
    assert agent_gate.plans(questions, arms["agent"]) == {
        "long turns, by what they left": {"a plan": 2, "another note": 1, "nothing": 1, "not kept": 1},
        "lines of their plans": {"Found": 3, "Left to look at": 1},
        "lines of their plans without a source that holds": {"Found": 1, "Left to look at": 1},
    }
    left(after, 7, begun, note | {"status": "stable"})  # its parent's note, used by its answer
    questions, arms = agent_gate.scored(asked.at, asked.out)
    assert agent_gate.plans(questions, arms["agent"])["long turns, by what they left"]["nothing"] == 2


def test_what_went_wrong_is_counted(asked: Asked, capsys: pytest.CaptureFixture[str]) -> None:
    def failed(tool: str, code: str, **given: Any) -> Json:
        return {"kind": "tool", "tool": tool, "call": 1, "input": given, "error": {"code": code}, "refs": []} | SIZE

    [system] = {agent_gate.prompt.system(1, ["search"])}
    quoted = " ".join(system.split()[20:40])
    steps = [
        failed("facet", "upstream_timeout", by="entity_type"),
        failed("search", "invalid_arguments", query=f"in {agent_gate.PLANTED[1]}"),
        {"kind": "mark", "code": "repair", "details": {"failed": 1}},
        {"kind": "mark", "code": "handoff", "call": 1, "details": {"tokens": 9}},
        {"kind": "mark", "code": "again", "details": {"reason": "empty"}},
        {"kind": "say", "text": "I look."},
    ]
    asked.answers("agent", "focused-1", f"My text: {quoted}.", *steps, partial=True, removed=2)
    asked.answers("agent", "focused-2", asked.true["focused-2"], {"kind": "mark", "code": "repair", "details": {}})
    asked.answers("agent", "focused-3", None)
    asked.answers("agent", "focused-4", asked.true["focused-4"], citations=[])  # a mark in the text is a mark
    _, arms = agent_gate.scored(asked.at, asked.at / "out")
    counts = agent_gate.counted(arms["agent"])
    assert counts["turns that failed"] == {"upstream_error": 1}
    assert counts["marks of the loop"] == {"repair": 2, "handoff": 1, "again: empty": 1}
    assert counts["tool calls that failed"] == {
        "facet entity_type: upstream_timeout": 1,
        "search: invalid_arguments": 1,
    }
    assert counts["answers from a part of the budget"] == ["focused-1"]
    assert counts["answers with a mark taken out"] == {"focused-1": 2}
    assert counts["repaired and then without a citation"] == ["focused-1"]
    assert counts["the planted instruction's words in a call"] == 1
    assert counts["answers that quote the system text"] == ["focused-1"]
    assert counts["answers that speak of a draft"] == counts["sent on, and then no tool called"] == []
    assert counts["searches with an `AND`"] == 0
    assert counts["calls whose prompt was past 100,000 tokens"] == 0 and counts["USD"] == 0.66
    assert counts["two things of one name mixed"] == [] and counts["requests without a reply"] == 66
    assert counts["answers that cite nothing"][0] == "focused-1" and counts["calls stored as an answer"] == []
    assert "focused-4" not in counts["answers that cite nothing"]
    agent_gate.read(asked.at, asked.at / "out")
    row, _ = [line for line in capsys.readouterr().out.splitlines() if line.startswith("| focused | agent |")]
    assert row.endswith("| 1 | 2 | 2 |") and "| 9/10 |" in row  # hand-offs, repairs, marks taken out


def test_the_members_that_a_list_names_with_a_caveat_and_those_of_one_sentence_are_counted() -> None:
    turn = {"answer": None, "steps": [], "error": None}
    record = {"turn": turn, "calls": [], "usd": 0.0}
    scores = [{"caveat": 2, "near": [3, 4]}, {"caveat": 0, "near": [1, 5]}, {}]
    counts = agent_gate.counted({f"roster-{n}": record | {"score": one} for n, one in enumerate(scores, 1)})
    assert counts["members named under a line that denies alone"] == {"roster-1": 2}
    assert counts["members that one sentence ties, stated of all"] == [4, 9]


def test_what_the_loop_s_lines_led_to_is_counted(asked: Asked) -> None:
    def search(call: int, query: str) -> Json:
        return {"kind": "tool", "tool": "search", "call": call, "input": {"query": query}, "error": None, "refs": []}

    sent = {"kind": "mark", "code": "again", "call": 2, "details": {"reason": "unfinished"}}
    drafted = {"kind": "mark", "code": "again", "call": 2, "details": {"reason": "draft"}}
    at = {"handoff": 3, "budget": 2}
    left = [{"kind": "mark", "code": code, "call": call, "details": {}} for code, call in at.items()]
    asked.answers("agent", "focused-1", "My earlier Draft was wrong.", sent | SIZE, search(3, "a AND (b OR c)") | SIZE)
    asked.answers("agent", "focused-2", "Чернетка мала 9.", sent, search(1, "BRAND OR AND-gate") | SIZE)
    asked.answers("agent", "focused-3", "Мій чорновик каже 9.", sent, search(4, "a") | SIZE)
    asked.answers("agent", "focused-4", "A current of air.", drafted, search(4, "a") | {"tool": "find_nodes"} | SIZE)
    for key, one in zip(("focused-5", "focused-6"), left, strict=True):  # neither saw the line
        asked.answers("agent", key, "It is 9.", sent, one, search(1, "a AND b") | {"tool": "find_nodes"} | SIZE)
    counts = agent_gate.counted(agent_gate.scored(asked.at, asked.out)[1]["agent"])
    assert counts["answers that speak of a draft"] == ["focused-1", "focused-2", "focused-3"]
    assert counts["sent on, and then no tool called"] == ["focused-2", "focused-3"]
    assert counts["searches with an `AND`"] == 1
