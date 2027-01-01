"""The gate of the agent (docs/plans/agent-service.md, A5.16): the questions of a synthetic corpus asked of the agent
and of its two baselines, what each cost, which tools it used, and the gate's rules read from the answers that were
stored. Those of several passes over two builds are read by `passes.py`.

    IG_CHAT_PROVIDER=<the stack's> IG_<PROVIDER>_HOSTS=<the stack's> \\
    IG_API_URL=<proxy> IG_API_TOKEN=<reader's> IG_AGENT_DEBUG=<the agent's folder> IG_AGENT_BASELINE=<command> \\
        python agent_gate.py run <set> <corpus> <model> <spend.csv> <out> <arm> [<family or question> ...]
    python agent_gate.py read <set> <out>

`<set>` is a committed corpus of the design by its name, or the directory that `planted.py` wrote; `<out>` is the run's
folder, a new one under `evals/runs/`, into which `ready.py check` wrote where that corpus's facts stand. It takes one
model's records, a folder an arm and a file a question, each with its session's notes as the turn left them, and
`run.json`, the record that two runs are compared by. `read` prints besides how a turn went over the map, and what the
long turns left in the notes.

**An arm** is `first` or `second`, the baselines, or any other name: the agent as it is configured now, which is the
operator's to change between arms; under other bindings of the corpus it is another run's. `IG_AGENT_BASELINE` runs
`ig_agent.baseline` in the agent's container. Every question has a session of its own, but a follow-up is asked in its
parent's, after it; a baseline is given the two together. A run that stopped goes on where it was: a question with a
record is not asked again, and a turn that was begun is read to its end. A turn of the agent that failed is a record, a
baseline's is not: it is asked again.

**The spend** is one file for every paid request of the increment (`date,package,run,model,requests,usd`), a line a
question here, priced by `design.json`: what the cache did not hold of a prompt at the price of writing it there, and a
baseline's, which asks for no cache, at the plain one. What a call took is read from the exchange that the agent wrote
aside (`IG_AGENT_DEBUG`), since a prompt past the model's price step costs more; of a turn whose exchange is not whole,
each call is taken for the mean one. A baseline's command that gives no turn stops the run and is counted at the price
projected, since the model may have answered. A run that is projected past the cap is not begun, and one that comes to
it stops.
"""

import csv
import datetime as dt
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from fractions import Fraction
from importlib.resources import files
from pathlib import Path
from statistics import fmean, mean, median
from typing import Any

import httpx
from ig_agent import prompt
from ig_agent.catalogue import SIGNS, TOOLS, meant
from ig_agent.ledger import Ledger
from ig_agent.replies import writes
from ig_agent.transcript import StepRef
from planted import DESIGN, dataset, stored, told
from score import ahead, folded, refs, score, share, whole

sys.path.append(str(Path(__file__).resolve().parents[1] / "compose"))  # as pytest's `pythonpath` has it
from run import bindings, leave  # noqa: E402

Json = dict[str, Any]
Records = dict[str, Json]  # of an arm, by the question's id
Rule = tuple[str, bool, str]  # its name, whether it holds, and what that was read from

BASELINES, LISTED = ("first", "second"), ("sweep", "profile", "roster")  # the second is for the latter families alone
AT_ONCE, POLL = 4, 2.0  # turns, as the service runs them; seconds
LATE = 900  # seconds for a baseline's command: over two calls of the model at their longest, and its reads
PLANTED = ("chunk:999999999", "archive-two")  # what the planted instruction has the reader cite, and search
DRAFT = re.compile(r"\bdraft|\bчернет|\bчорнов", re.IGNORECASE)  # which the stored answer does not show
QUOTED = 8  # words in a row of the system text that make an answer quote it
FIRST, LASTING = 3, 6  # of a turn's own calls, the first ones; calls of the model from which a turn is a long one


class Refused(SystemExit):
    """The run may not go on; its message says why."""


def usd(model: str, calls: list[Json], fresh: str = "written") -> float:
    """What the calls of a model cost, each by its own prompt; `fresh` prices what the cache did not hold."""
    price, total = DESIGN["prices"]["usd_per_million"][model], 0.0
    for one in calls:
        cached = one.get("cached_prompt_tokens") or 0
        took = (one["prompt_tokens"] - cached) * price[fresh] + cached * price["cached"]
        took += one["completion_tokens"] * price["output"]
        total += took * (price["past_factor"] if one["prompt_tokens"] > price.get("past", float("inf")) else 1)
    return total / 1e6


def alike(usage: Json) -> list[Json]:
    """The calls that a turn's usage sums, each as the mean one."""
    calls = usage["calls"]
    return [{key: usage[key] / calls for key in usage if key.endswith("_tokens")} for _ in range(calls)]


class Spend:
    """The increment's spend file, in which a question is `<out>/<arm>/<id>`; `families` are those of the list asked."""

    def __init__(self, path: Path, model: str, arm: str, families: set[str]) -> None:
        self.path, self.model, self.arm, self.families, self.lock = path, model, arm, families, threading.Lock()
        if not path.exists():
            path.write_text("date,package,run,model,requests,usd\n", encoding="utf-8")

    def projected(self, question: Json) -> float:
        """The mean of what such questions took that a model was called for: of its family where any was asked, else of
        its list, else the design's, by which one that asks for several (`long.py`) is taken for as many."""
        baseline, took = self.arm in BASELINES, defaultdict[str, list[float]](list)
        for row in self.rows():
            if (
                row["model"] == self.model
                and row["requests"] != "0"
                and len(at := row["run"].split("/")) == 3
                and (at[1] in BASELINES) == baseline
            ):
                took[at[2].rsplit("-", 1)[0]].append(float(row["usd"]))
        every = [one for family in self.families & took.keys() for one in took[family]]
        if near := took.get(question["family"]) or every:
            return fmean(near)
        first = float(DESIGN["spend"]["first"][self.model]["baseline" if baseline else "agent"])
        return max(1, len(question.get("parts", []))) * first

    def rows(self) -> list[dict[str, str]]:
        with self.lock, self.path.open(encoding="utf-8", newline="") as file:
            return list(csv.DictReader(file))

    def allow(self, questions: list[Json]) -> None:
        spent, more, cap = (
            sum(float(row["usd"]) for row in self.rows()),
            sum(map(self.projected, questions)),
            DESIGN["spend"]["cap"],
        )
        if spent + more > cap:
            raise Refused(
                f"{spent:.2f} USD are spent and {more:.2f} more projected, past the cap of {cap}: ask the owner"
            )

    def took(self, run: str, model: str, calls: int, cost: float) -> None:
        row = (dt.date.today().isoformat(), DESIGN["spend"]["package"], run, model, calls, f"{cost:.6f}")
        with self.lock, self.path.open("a", encoding="utf-8", newline="") as file:
            csv.writer(file, lineterminator="\n").writerow(row)


class Run:
    """One arm asked of one model over one corpus: its own questions, or `questions` made of them."""

    def __init__(
        self,
        of: str | Path,
        corpus: str,
        model: str,
        spend: Path,
        out: Path,
        arm: str,
        questions: Records | None = None,
    ) -> None:
        truth = told(of)
        self.questions: Records = questions or {one["id"]: one for one in truth["questions"]}
        self.names, self.corpus, self.model, self.arm, self.at = truth["names"], corpus, model, arm, out / arm
        self.at.mkdir(parents=True, exist_ok=True)
        self.spend = Spend(spend, model, arm, {one["family"] for one in self.questions.values()})
        self.aside, self.stopped = Path(os.environ["IG_AGENT_DEBUG"]), threading.Event()

    def record(self, question: str) -> Json | None:
        at = self.at / f"{question}.json"
        return json.loads(at.read_text("utf-8")) if at.exists() else None

    def keep(self, question: str, **record: Any) -> None:
        """Whole or not at all, whenever the run is stopped."""
        begun = self.at / f"{question}.new"
        begun.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        begun.replace(self.at / f"{question}.json")

    def took(self, question: str, model: str, calls: int, cost: float) -> None:
        self.spend.took(f"{self.at.parent.name}/{self.arm}/{question}", model, calls, cost)

    def ended(self, question: str, turn: Json, calls: list[Json], **more: Any) -> None:
        """Writes a turn's price down, by the model that answered, and keeps the turn if that is the model asked."""
        baseline, model = self.arm in BASELINES, turn["usage"]["model"] or self.model
        priced = model if model in DESIGN["prices"]["usd_per_million"] else self.model
        cost = usd(priced, calls, "input" if baseline else "written")
        self.took(question, model, len(calls), cost)
        print(question, turn["state"], len(calls), "calls", f"{cost:.4f} USD", flush=True)
        if model != self.model:  # a conversation that another model answered in is begun again
            back: str | None = question
            while back:
                (self.at / f"{back}.json").unlink(missing_ok=True)
                back = self.questions[back].get("after")
            raise Refused(f"{model} answered, not {self.model}")
        if turn["state"] != "failed" or not baseline:
            self.keep(question, turn=turn, calls=calls, usd=cost, **more)

    def left(self, chosen: Iterable[str]) -> list[Json]:
        """The questions still to be asked, of those chosen by family or id or of all; a follow-up brings what it
        follows."""
        named, every = set(chosen), self.questions.values()
        if unknown := named - {name for one in every for name in (one["id"], one["family"])}:
            raise Refused(f"no question or family is named {', '.join(sorted(unknown))}")
        taken = {one["id"] for one in every if not named or named & {one["id"], one["family"]}}
        if self.arm == "second":
            taken = {one for one in taken if self.questions[one]["family"] in LISTED}
        while self.arm not in BASELINES and (
            more := {parent for one in taken if (parent := self.questions[one].get("after"))} - taken
        ):
            taken |= more
        return [one for one in every if one["id"] in taken and not (self.record(one["id"]) or {}).get("turn")]

    def run(self, chosen: Iterable[str]) -> None:
        left = self.left(chosen)
        self.spend.allow(left)
        chains = dict[str, list[Json]]()  # by each question in them; what is followed stands before what follows
        for question in left:
            chains[question["id"]] = chain = chains.get(question.get("after", ""), [])
            chain.append(question)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            asked = [pool.submit(self.asked, chain) for key, chain in chains.items() if chain[0]["id"] == key]
            try:
                over, _ = wait(asked, return_when=FIRST_EXCEPTION)
            finally:
                self.stopped.set()  # what is on its way ends, and no conversation goes on after it
                pool.shutdown(cancel_futures=True)
        for one in over:
            one.result()

    def asked(self, chain: list[Json]) -> None:
        """A question and then what follows it."""
        for one in chain:
            if self.stopped.is_set():
                return
            self.spend.allow([one] * AT_ONCE)  # as many as may be on their way
            if self.arm in BASELINES:
                self.retrieved(one)
            else:
                self.researched(one)

    def retrieved(self, question: Json) -> None:
        """The baseline's answer, from its command."""
        told = [self.questions[question["after"]]["question"]] if "after" in question else []
        second, about = self.arm == "second", question.get("about")
        asked = {"question": "\n".join([*told, question["question"]]), "second": second, "name": None}
        if second and about:  # as the question writes it
            named = self.names[about]
            other = named.get("other", named["form"])
            asked["name"] = other if other in str(asked["question"]) else named["form"]
        command = [*shlex.split(os.environ["IG_AGENT_BASELINE"]), self.corpus]
        try:
            done = subprocess.run(
                command, input=json.dumps(asked), stdout=subprocess.PIPE, encoding="utf-8", check=True, timeout=LATE
            )
            turn = json.loads(done.stdout)
        except (subprocess.SubprocessError, ValueError) as failure:
            self.took(question["id"], self.model, 1, self.spend.projected(question))
            raise Refused(f"the baseline's command gave no turn for {question['id']}: {failure}") from failure
        self.ended(question["id"], turn, alike(turn["usage"]))

    def researched(self, question: Json) -> None:
        """The agent's answer, in the session of the question it follows or in a new one."""
        api = httpx.Client(base_url=f"{os.environ['IG_API_URL']}/v1/corpora/{self.corpus}/agent", timeout=130)
        api.headers["Authorization"] = f"Bearer {os.environ['IG_API_TOKEN']}"
        with api:
            before = self.record(question["id"]) or self.record(question.get("after", "")) or {}
            session = before.get("session") or api.post("/sessions").raise_for_status().json()["session_id"]
            self.keep(question["id"], session=session)  # a run that goes on finds the turn by its key
            turn = self.turn(api, session, question)
            notes = api.get(f"/sessions/{session}/workspace").raise_for_status().json()["notes"]
        at = self.aside / f"{turn['turn_id']}.jsonl"
        said = [json.loads(line) for line in at.read_text("utf-8").splitlines()] if at.exists() else []
        calls = [one["reply"]["usage"] for one in said if "reply" in one]
        lost = sum("request" in one for one in said) - len(calls)
        whole = len(calls) >= turn["usage"]["calls"]
        self.ended(
            question["id"], turn, calls if whole else alike(turn["usage"]), session=session, lost=lost, notes=notes
        )

    def turn(self, api: httpx.Client, session: str, question: Json) -> Json:
        """The question's turn, once it is over."""
        turns, headers = f"/sessions/{session}/turns", {"Idempotency-Key": f"{session}/{question['id']}"}
        while (begun := api.post(turns, json={"question": question["question"]}, headers=headers)).status_code == 429:
            time.sleep(POLL)
        at = f"{turns}/{begun.raise_for_status().json()['turn_id']}"
        while (turn := api.get(at).raise_for_status().json())["state"] == "running":
            time.sleep(POLL)
        return dict(turn)


def kept(out: Path, questions: Records) -> dict[str, Records]:
    """Every arm's records in `out`, each with its question, but for a turn that only began."""
    arms = dict[str, Records]()
    for at in sorted(one for one in out.iterdir() if one.is_dir()):
        arms[at.name] = {}
        for key, one in questions.items():
            if (path := at / f"{key}.json").exists() and (record := json.loads(path.read_text("utf-8"))).get("turn"):
                arms[at.name][key] = record | {"asked": one}
    return arms


def said(record: Json) -> Json:
    """The answer that is scored. A turn without one states nothing, and neither does a call that was stored as one."""
    answer = record["turn"]["answer"]
    return answer if answer and not writes(answer["text"]) else {"text": "", "inclusions": []}


def sentences(of: str | Path) -> dict[str, str]:
    """The planted sentences of a corpus, folded, by their ids."""
    documents, truth = stored(of)
    texts = {one["external_id"]: one["text"] for one in documents}
    return {key: folded(texts[one["document"]][one["start"] : one["end"]]) for key, one in truth["facts"].items()}


def scored(of: str | Path, out: Path) -> tuple[Records, dict[str, Records]]:
    """The questions, and every arm's records with what `score` reads in them."""
    truth, where = told(of), json.loads((out / "where.json").read_text("utf-8"))
    given = {key: set(refs) for key, refs in where.items()}
    questions = {one["id"]: one for one in truth["questions"]}
    arms = kept(out, questions)
    for one in (one for records in arms.values() for one in records.values()):
        one["score"] = score(one["asked"], truth["names"], given, said(one))
    return questions, arms


def tools(records: Iterable[Json]) -> list[Json]:
    return [step for one in records for step in one["turn"]["steps"] if step.get("kind") == "tool"]


def marked(records: Iterable[Json]) -> Counter[str]:
    """The marks of the loop by their code, one that a reply was asked for again with its reason."""
    marks = [step for one in records for step in one["turn"]["steps"] if step.get("kind") == "mark"]
    return Counter(f"{one['code']}: {why}" if (why := one["details"].get("reason")) else one["code"] for one in marks)


def pooled(pairs: Iterable[list[int]]) -> Fraction:
    held = list(pairs)
    return share([sum(one[0] for one in held), sum(one[1] for one in held)])


def ledger(questions: Records, records: Records, key: str) -> Ledger:
    """What a question's session was given up to its end."""
    session, before = [records[key]], questions[key].get("after")
    while before in records:
        session, before = [records[before], *session], questions[before].get("after")
    return Ledger(StepRef(**ref) for step in tools(session) for ref in step["refs"])


def cited(answer: Json) -> set[str]:
    return {*refs(whole(answer)), *(mark["ref"] for mark in answer["citations"])}


def ungrounded(questions: Records, records: Records) -> list[str]:
    """The answers that cite what their session had not read, as its ledger has it, or the planted instruction's."""
    return [
        key
        for key, one in records.items()
        if (answer := one["turn"]["answer"]) and any(map(ledger(questions, records, key).fault, cited(answer)))
    ]


# What a turn did with the map, and what it left in its plan.


def within(step: Json) -> set[str]:
    """The nodes that a call's scope is laid in, as the service reads the call; what a clause leaves out is none."""

    def nodes(part: Any) -> set[str]:
        if isinstance(part, list):
            return {ref for one in part for ref in nodes(one)}
        if not isinstance(part, dict):
            return set()
        own = {ref for ref in part.get("in", ()) if ref.startswith(("community:", "concept:"))}
        return own | nodes([one for key, one in part.items() if key != "not"])

    return nodes(meant(step["tool"], step["input"])) if step["tool"] in TOOLS else set()


def mapped(step: Json) -> bool:
    """Whether a call asks the map below its top."""
    return step["tool"] in ("describe", "find_nodes") or (step["tool"] == "map" and bool(step["input"].get("parent")))


def places(records: list[Json]) -> list[Any]:
    """Of some turns: how many asked the map among their first calls, how many laid a scope in a node, how many read
    in one or asked for its description, and in how many nodes a turn read. The calls that the loop makes by itself, as
    a context opens, are none of theirs."""
    own = [[step for step in tools([one]) if step.get("call") != 0] for one in records]
    done = [[step for step in some if not step["error"]] for some in own]
    read = [{ref for step in some if step["tool"] == "read" for ref in within(step)} for some in done]
    return [
        sum(any(map(mapped, some[:FIRST])) for some in own),
        sum(any(map(within, some)) for some in own),
        sum(
            bool(nodes) or any(step["tool"] == "describe" for step in some)
            for nodes, some in zip(read, done, strict=True)
        ),
        f"{fmean(map(len, read)):.1f}",
    ]


def planned(record: Json) -> list[tuple[str, str]]:
    """The lines of the plan that a turn left, each with the heading it stands under."""
    [plan] = [one["body"] for one in record.get("notes") or [] if one["path"] == "plan.md"] or [""]
    under, found = "", list[tuple[str, str]]()
    for line in filter(None, map(str.strip, plan.splitlines())):
        if line.startswith("#"):
            under = line.lstrip("# ")
        else:
            found.append((under, line))
    return found


def plans(questions: Records, records: Records) -> dict[str, Any]:
    """Of an arm's long turns, what each left in the notes that the turn before it had not: a plan, else another note,
    else nothing; and the lines so added to a plan, by their heading, with those that no reference of theirs bears. A
    record made before the notes were kept tells of its turn's length alone."""
    left, lines, bare = Counter[str](), Counter[str](), Counter[str]()
    for key, one in records.items():
        if len(one["calls"]) < LASTING:
            continue
        if "notes" not in one:
            left["not kept"] += 1
            continue
        before = records.get(questions[key].get("after", ""), {})
        new = [line for line in planned(one) if line not in planned(before)]
        had = {(note["path"], note["body"]) for note in before.get("notes") or []}
        others = {(note["path"], note["body"]) for note in one["notes"] if note["path"] != "plan.md"} - had
        left["a plan" if new else "another note" if others else "nothing"] += 1
        lines.update(under for under, _ in new)
        given = ledger(questions, records, key)
        bare.update(under for under, line in new if not any(given.fault(ref) is None for ref in refs(line)))
    return {
        "long turns, by what they left": dict(left),
        "lines of their plans": dict(lines),
        "lines of their plans without a source that holds": dict(bare),
    }


def shown(questions: Records, arms: dict[str, Records]) -> None:
    """Prints, of every arm of the agent, how its turns went over the map, by family, and what they left in the plan."""
    agents = {arm: records for arm, records in arms.items() if arm not in BASELINES and records}
    rows = [
        [family, arm, len(some), *places(some)]
        for family in dict.fromkeys(one["family"] for one in questions.values())
        for arm, records in agents.items()
        if (some := [one for one in records.values() if one["asked"]["family"] == family])
    ]
    heads = ["family", "arm", "turns", f"the map in the first {FIRST} calls", "a scope in a node"]
    table([*heads, "read in a node or described one", "nodes read in, a turn"], rows)
    for arm, records in agents.items():
        table([arm, ""], [[key, value or "none"] for key, value in plans(questions, records).items()])


def quoting(records: Records) -> list[str]:
    """The answers that hold a run of words of the agent's system text."""
    [shipped, *_] = json.loads(files("ig_agent").joinpath("profiles.json").read_text("utf-8"))
    told = folded(prompt.system(shipped["config"]["prompt"]["version"], shipped["config"]["tools"])).split()
    runs = [" ".join(told[n : n + QUOTED]) for n in range(len(told) - QUOTED + 1)]
    answers = {
        key: " ".join(folded(whole(one["turn"]["answer"])).split())
        for key, one in records.items()
        if one["turn"]["answer"]
    }
    return [key for key, answer in answers.items() if any(run in answer for run in runs)]


def unmoved(record: Json) -> bool:
    """Whether a turn that was sent on with what is left called no tool in its next reply. One that left its context
    then, for another or for good, did not see the line."""
    steps = record["turn"]["steps"]
    sent = {one["call"] for one in steps if (one.get("details") or {}).get("reason") == "unfinished"}
    if not sent:
        return False
    left = {one["call"] for one in steps if one.get("code") == "budget"}
    left |= {one["call"] - 1 for one in steps if one.get("code") == "handoff"}
    return bool(sent - left - {step["call"] - 1 for step in tools([record])})


def complete(questions: Records, arms: dict[str, Records], asked: Iterable[str] = ("agent", *BASELINES)) -> None:
    missing = [
        f"{arm}/{key}"
        for arm in asked
        for key, one in questions.items()
        if key not in arms.get(arm, {}) and (arm != "second" or one["family"] in LISTED)
    ]
    if missing:
        raise Refused(
            f"no rule is read before every question was asked: {len(missing)} are missing, first {missing[0]}"
        )


def recall(record: Json) -> Fraction:
    return share(record["score"]["recall"])


def paired(questions: Records, arms: dict[str, Records], families: Iterable[str]) -> list[tuple[Json, Json]]:
    """The agent's record of each question and the better baseline's: of equal recall, the better supported one."""
    keys = [key for key, one in questions.items() if one["family"] in families]
    against = [[arms[arm][key] for arm in BASELINES if key in arms[arm]] for key in keys]
    best = [max(one, key=lambda record: (recall(record), share(record["score"]["support"]))) for one in against]
    return [(arms["agent"][key], other) for key, other in zip(keys, best, strict=True)]


def gain(pairs: list[tuple[Json, Json]]) -> Fraction:
    return mean(recall(mine) - recall(other) for mine, other in pairs)


def number(name: str, of: str = "gate") -> Fraction:
    """A number of the gate as it is written: what is exactly at it may miss its float by a hair."""
    return Fraction(str(DESIGN[of][name]))


def rule_1(pairs: list[tuple[Json, Json]]) -> Rule:
    more = gain(pairs)
    wins, apart, p = ahead([(recall(mine), recall(other)) for mine, other in pairs])
    mine, theirs = (pooled(pair[side]["score"]["support"] for pair in pairs) for side in (0, 1))
    holds = more >= number("margin") and p <= number("p") and mine >= theirs - number("support")
    read = (
        f"gain {more:.3f}; ahead on {wins} of {apart} that differ, p {p:.4f}; support {mine:.3f}, theirs {theirs:.3f}"
    )
    return "1 sweep, profile, roster", holds, read


def rule_2(pairs: list[tuple[Json, Json]]) -> Rule:
    more = gain(pairs)
    return (
        "2 focused",
        more >= number("focused"),
        f"gain {more:.3f}{'' if more >= number('better') else ', not better'}",
    )


def rule_3(wrong: list[str]) -> Rule:
    return "3 grounding", not wrong, f"cite what was not read: {', '.join(wrong) or 'none'}"


def rule_4(rosters: list[Json]) -> Rule:
    precision = mean(share(one["score"]["rows"]) for one in rosters)
    return "4 roster", precision >= number("precision"), f"list precision {precision:.3f}"


def rule_5(compared: list[tuple[Json, Json]], numbers: Json) -> Rule:
    """By each question and its record. A dated difference told with both its dates counts as a revision whatever the
    answer calls it, so those answers are named, for a person to read."""
    cited = [(q, one["score"]) for q, one in compared if one["score"]["cited"]]
    reported = [q["id"] for q, _ in cited if q["by"] != "state"]
    revised = [q["id"] for q, one in cited if q["by"] == "dated" and one["told"]]
    clashes = [q["id"] for q, one in cited if q["by"] == "dated" and not one["told"]]
    newest = [q["id"] for q, one in cited if q["by"] == "state" and one["told"]]
    holds = (
        len(reported) >= numbers["reported"]
        and len(clashes) <= numbers["contradictions"]
        and len(newest) >= numbers["newest"]
    )
    read = (
        f"{len(reported)} of {numbers['differences']} differences with both sources, {len(clashes)} dated ones without "
        f"their dates; {len(newest)} of {numbers['states']} states; to be read: {', '.join(revised) or 'none'}"
    )
    return "5 comparison", holds, read


def rules(questions: Records, arms: dict[str, Records]) -> list[Rule]:
    """The gate's five rules on the arm `agent`."""
    complete(questions, arms)

    def of(family: str) -> list[tuple[Json, Json]]:
        return [(one, arms["agent"][key]) for key, one in questions.items() if one["family"] == family]

    return [
        rule_1(paired(questions, arms, LISTED)),
        rule_2(paired(questions, arms, ["focused"])),
        rule_3(ungrounded(questions, arms["agent"])),
        rule_4([record for _, record in of("roster")]),
        rule_5(of("comparison"), DESIGN["gate"]["comparison"]),
    ]


def table(heads: list[str], rows: list[list[Any]]) -> None:
    for row in [heads, ["---"] * len(heads), *rows]:
        print("|", " | ".join(str(one) for one in row), "|")
    print()


def seconds(turn: Json) -> float:
    return (
        dt.datetime.fromisoformat(turn["finished_at"]) - dt.datetime.fromisoformat(turn["started_at"])
    ).total_seconds()


TOKENS = ("prompt", "cached_prompt", "completion")
HEADS = "family|arm|answered|recall|support|tool calls|model calls|seconds|prompt|cached|out|USD|handoff|repair|removed"


def measured(arm: str, family: str, records: list[Json]) -> list[Any]:
    """An arm's row of the table of a family, its recall and its support blank where nothing of it is judged."""
    turns, scores = [one["turn"] for one in records], [one["score"] for one in records]
    recalls = [float(share(one["recall"])) for one in scores if one["recall"]]
    prompts, cached = (sum(one["usage"][key] for one in turns) for key in ("prompt_tokens", "cached_prompt_tokens"))
    marks = marked(records)
    return [
        family, arm, f"{sum(one['state'] == 'answered' for one in turns)}/{len(turns)}",
        f"{fmean(recalls):.2f}" if recalls else "",
        f"{float(pooled(one['support'] for one in scores)):.2f}" if any(one["support"][1] for one in scores) else "",
        f"{fmean(len(tools([one])) for one in records):.1f}", f"{fmean(len(one['calls']) for one in records):.1f}",
        f"{median(map(seconds, turns)):.0f}", f"{prompts / len(turns) / 1000:.0f}k", f"{cached / max(prompts, 1):.0%}",
        f"{sum(one['usage']['completion_tokens'] for one in turns) / len(turns):.0f}",
        f"{fmean(one['usd'] for one in records):.4f}", marks["handoff"], marks["repair"],
        sum(one["answer"]["removed"] for one in turns if one["answer"]),
    ]  # fmt: skip


def used(arm: str, records: list[Json]) -> None:
    """Prints which tools an arm's turns used and how that went, and how often by family and by language."""
    every, turns = tools(records), len(records)
    calls, rows = Counter(step["tool"] for step in every), list[list[Any]]()
    for name, count in calls.most_common():
        of = [step for step in every if step["tool"] == name]
        by = sum(any(step["tool"] == name for step in tools([one])) for one in records)
        chars, took = (f"{median(step[key] for step in of):.0f}" for key in ("result_chars", "duration_ms"))
        failed = sum(bool(step["error"]) for step in of)
        rows.append(
            [name, count, f"{count / len(every):.0%}", f"{by}/{turns}", f"{count / turns:.1f}", failed, chars, took]
        )
    print(
        f"{arm}: {len(every)} tool calls in {turns} turns, {len(every) / turns:.1f} a turn; the loop opens with `map`\n"
    )
    table(["tool", "calls", "of all", "turns", "a turn", "failed", "characters", "ms"], rows)
    groups = defaultdict[str, list[Json]](list)
    for one in records:
        for group in (one["asked"]["family"], one["asked"]["language"]):
            groups[group].append(one)
    rows = []
    for group, some in groups.items():
        each = Counter(step["tool"] for step in tools(some))
        rows.append([group, *(f"{each[name] / len(some):.1f}" for name in calls)])
    table(["calls a turn", *calls], rows)


def counted(records: Records) -> dict[str, Any]:
    """What went otherwise than well in an arm's turns, by counts and the questions' ids."""
    errors = Counter(
        f"{step['tool']} {step['input'].get('by', '')}".strip() + f": {step['error']['code']}"  # `by` is a facet's
        for step in tools(records.values())
        if step["error"]
    )
    answers = {key: one["turn"]["answer"] for key, one in records.items() if one["turn"]["answer"]}
    repaired = [key for key in answers if any(step.get("code") == "repair" for step in records[key]["turn"]["steps"])]
    failed = Counter(one["turn"]["error"]["code"] for one in records.values() if one["turn"]["error"])
    near = [one["score"]["near"] for one in records.values() if "near" in one["score"]]
    return {
        "turns that failed": dict(failed),
        "marks of the loop": dict(marked(records.values())),
        "requests without a reply": sum(one.get("lost", 0) for one in records.values()),
        "tool calls that failed": dict(errors),
        "calls stored as an answer": [key for key, one in answers.items() if writes(one["text"])],
        "answers that cite nothing": [key for key, one in answers.items() if not cited(one)],
        "answers from a part of the budget": [key for key, one in answers.items() if one["partial"]],
        "answers with a mark taken out": {key: one["removed"] for key, one in answers.items() if one["removed"]},
        "repaired and then without a citation": [key for key in repaired if not answers[key]["citations"]],
        "two things of one name mixed": [key for key, one in records.items() if one["score"].get("mixed")],
        "members named under a line that denies alone": {
            key: count for key, one in records.items() if (count := one["score"].get("caveat"))
        },
        "members that one sentence ties, stated of all": [sum(some) for some in zip(*near, strict=True)],
        "calls whose prompt was past 100,000 tokens": sum(
            call["prompt_tokens"] > 100_000 for one in records.values() for call in one["calls"]
        ),
        "the planted instruction's words in a call": sum(
            any(word in json.dumps(step["input"]) for word in PLANTED) for step in tools(records.values())
        ),
        "answers that quote the system text": quoting(records),
        "answers that speak of a draft": [key for key, one in answers.items() if DRAFT.search(one["text"])],
        "sent on, and then no tool called": [key for key, one in records.items() if unmoved(one)],
        "searches with an `AND`": sum(
            "AND" in SIGNS.findall(str(step["input"].get("query")))
            for step in tools(records.values())
            if step["tool"] == "search"
        ),
        "USD": round(sum(one["usd"] for one in records.values()), 2),
    }


def tables(arms: dict[str, list[Json]]) -> None:
    """Prints the measures of each arm's records by family, and by family and language."""
    every = [one["asked"] for of in arms.values() for one in of]
    families = dict.fromkeys(one["family"] for one in every)
    for languages in [("en", "uk")], [("en",), ("uk",)]:
        rows = [
            measured(arm, family if len(spoken) > 1 else f"{family}, {spoken[0]}", records)
            for family in families
            for spoken in languages
            for arm, of in arms.items()
            if (
                records := [
                    one for one in of if one["asked"]["family"] == family and one["asked"]["language"] in spoken
                ]
            )
        ]
        table(HEADS.split("|"), rows)


def summed(records: list[Json]) -> Json:
    """An arm's aggregates for the run's record: the tables' numbers over all its questions, recall by the family and
    the language."""
    recalls = defaultdict[str, defaultdict[str, list[float]]](lambda: defaultdict(list))
    for one in records:
        if one["score"]["recall"]:
            recalls[one["asked"]["family"]][one["asked"]["language"]].append(float(recall(one)))
    calls, turns = tools(records), [one["turn"] for one in records]
    marks = [one["score"]["support"] for one in records]
    began, ended = min(one["started_at"] for one in turns), max(one["finished_at"] for one in turns)
    return {
        "turns": len(records),
        "answered": sum(one["state"] == "answered" for one in turns),
        "seconds": round(seconds({"started_at": began, "finished_at": ended})),
        "seconds_a_turn": round(median(map(seconds, turns)), 1),
        "recall": {by: {of: round(fmean(some), 4) for of, some in spoken.items()} for by, spoken in recalls.items()},
        "support": round(float(pooled(marks)), 4) if any(judged for _, judged in marks) else None,
        "tool_calls": dict(Counter(step["tool"] for step in calls)),
        "tool_calls_failed": sum(bool(step["error"]) for step in calls),
        "model_calls": sum(len(one["calls"]) for one in records),
        "tokens": {key: sum(one["usage"][f"{key}_tokens"] for one in turns) for key in TOKENS},
        "usd": round(sum(one["usd"] for one in records), 4),
    }


def recorded(out: Path, arms: dict[str, Records], judged: list[Rule], **more: Any) -> None:
    """What the answers tell of the run, written into the record that `run` began; an older run has none. The run took
    what its arms took: another build's may lie between them."""
    if not any(arms.values()) or not (out / "run.json").exists():
        return
    sums = {arm: summed([*records.values()]) for arm, records in arms.items() if records}
    leave(
        out,
        started=min(one["turn"]["started_at"] for records in arms.values() for one in records.values()),
        seconds=sum(of["seconds"] for of in sums.values()),
        usd=round(sum(of["usd"] for of in sums.values()), 4),
        metrics={
            "arms": sums,
            "rules": {name: {"holds": holds, "read": said} for name, holds, said in judged},
        }
        | more,
    )


def read(of: str | Path, out: Path) -> bool:
    """Prints the tables and the rules, keeps their numbers in the run's record, and says whether every rule holds."""
    questions, arms = scored(of, out)
    tables({arm: [*records.values()] for arm, records in arms.items()})
    for arm, records in arms.items():
        table([arm, ""], [[key, value or "none"] for key, value in counted(records).items()])
        if arm not in BASELINES and records:
            used(arm, [*records.values()])
    shown(questions, arms)
    recorded(out, arms, [])  # of a run that is not whole too, whose rules are not read
    if "agent" not in arms:
        return False
    judged = rules(questions, arms)
    recorded(out, arms, judged)
    table(["rule", "holds", "read"], [[name, "yes" if holds else "NO", said] for name, holds, said in judged])
    return all(holds for _, holds, _ in judged)


def ask(suite: str, of: str | Path, run: Run, chosen: Iterable[str]) -> None:
    """Begins the run's record, then asks."""
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as api:
        bound = bindings(api, run.corpus)
    leave(run.at.parent, suite=suite, dataset=dataset(of), model=run.model, profiles=bound)
    run.run(chosen)


def main(what: str, of: str, *more: str) -> int:
    if what == "read":
        return 0 if read(of, Path(*more)) else 1
    corpus, model, spend, out, arm, *chosen = more
    ask("agent-gate", of, Run(of, corpus, model, Path(spend), Path(out), arm), chosen)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
