"""How a turn's first reply changes with what stands in its opening (docs/plans/agent-plan-and-answers.md, S5). The
opening is the agent's own, from its loop over a served corpus, under a profile with some of its context's keys set;
the model's first replies are kept, and the turn is left there.

    IG_NAVIGATION_API_URL=<navigation> IG_LLM_GATEWAY_URL=<gateway> IG_SERVICE_TOKEN=<the agent's, for the gateway> \\
        python openings.py ask <set> <corpus> <model> <spend.csv> <out> <form> [<question> ...]
    python openings.py read <set> <out> ...

`<form>` is one of `FORMS`. It runs beside the agent, in its container's network, since the gateway is no part of the
proxy. The questions are those without a name, the chains, and as many of one fact in each language. `read` prints, for
each folder, a form's first replies that go into a place of the map, and those of one fact that ask for one by a call of
its own; it asks nothing.
"""

import json
import os
import sys
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
from agent_gate import AT_ONCE, Spend, mapped, table, usd, within
from ig_agent import loop, turns
from ig_agent.navigation import Navigation, Reader
from ig_agent.navigation import client as graph
from ig_agent.transcript import Answer, Basis, Earlier, StepRef, StoredNote, ToolStep, Usage
from ig_agent.workspace import Changed
from ig_common import gateway
from planted import told

Json = dict[str, Any]
PROFILE, ONE_FACT = "window-200k", 3  # of the shipped ones, the study's; questions of one fact in each language
UNNAMED = ("subject", "question")  # what a sweep goes by that names no thing
FORMS: dict[str, Json] = {  # what each sets of the profile's `context`; `late` is read at the second reply too
    "today": {},
    "lines": {"leads": True},
    "places": {"leads": True, "places": 5},
    "three": {"leads": True, "places": 3},
    "late": {"leads": True, "places": 5, "late": True},
    "marked": {"leads": True, "places": 5, "marked": True},
}


class Left(Exception):
    """The turn is left: what was to be read of it is there."""


class Kept:
    """A turn's store in memory (`loop.Store`)."""

    def __init__(self) -> None:
        self.steps, self.held = list[loop.Step](), dict[str, StoredNote]()

    def look(self) -> None: ...

    def put(self, steps: list[loop.Step], usage: Usage, basis: Basis | None, notes: Changed) -> None:
        self.steps += steps
        self.held = {path: note for path, note in (self.held | notes).items() if note}

    def answered(self, answer: Answer, notes: Changed) -> None: ...

    def refs(self) -> list[StepRef]:
        return [ref for step in self.log(len(self.steps))[::-1] for ref in step.refs]

    def notes(self) -> list[StoredNote]:
        return [*self.held.values()]

    def log(self, most: int) -> list[ToolStep]:
        return [step for step in reversed(self.steps) if isinstance(step, ToolStep)][:most]

    def earlier(self) -> list[Earlier]:
        return []


def chosen(of: str, names: list[str]) -> list[Json]:
    """The questions that S5 reads, or those named."""
    every: list[Json] = told(of)["questions"]
    if names:
        return [one for one in every if one["id"] in names]
    facts = [one for one in every if one["family"] == "focused"]
    first = [one for lang in ("en", "uk") for one in [one for one in facts if one["language"] == lang][:ONE_FACT]]
    return [one for one in every if unnamed(one) or one["family"] == "chain"] + first


def unnamed(question: Json) -> bool:
    return question["family"] == "overview" or (question["family"] == "sweep" and question["by"] in UNNAMED)


def begun(question: str, corpus: str, form: str, model: httpx.Client, nodes: Navigation) -> tuple[Json, list[Json]]:
    """The opening of a turn in a `form`, and the calls of its first reply, or of its first two, with what they took."""
    shipped = json.loads((Path(loop.__file__).parent / "profiles.json").read_text("utf-8"))
    [config] = [one["config"] for one in shipped if one["name"] == PROFILE]
    config |= {"context": config["context"] | FORMS[form]}
    routes = gateway.request(model, "GET", "/v1/routes")["routes"]
    profile, window, most = turns.fitting(PROFILE, config, routes)
    sent, replies = list[Json](), list[Json]()

    def ask(body: Json, until: float, piece: Callable[[Json], None]) -> Json:
        if len(replies) > bool(FORMS[form].get("late")):
            raise Left
        sent.append(body)
        replies.append(gateway.turn(model, body, piece, until))
        return replies[-1]

    kept, reader = Kept(), Reader("study", "reader", str(uuid.uuid4()))
    turn = loop.Turn(question, corpus, reader, PROFILE, profile, window, most, ask, nodes, kept)
    try:
        for _ in loop.run(turn):
            pass
    except Left:
        pass
    own = [step for step in kept.steps if isinstance(step, ToolStep)]
    opening = {
        "opening": sent[0]["messages"][-1]["content"],
        "calls": [one.model_dump(mode="json") for one in own if one.call],
    }
    return opening, replies


def ask(of: str, corpus: str, model: str, spend: str, out: str, form: str, *names: str) -> None:
    folder, questions = Path(out) / form, chosen(of, [*names])
    folder.mkdir(parents=True, exist_ok=True)
    left = [one for one in questions if not (folder / f"{one['id']}.json").exists()]
    file = Spend(Path(spend), model, form, {one["family"] for one in questions})
    file.allow(left)  # a first reply costs less than the whole turn that this projects
    client = gateway.client(os.environ["IG_LLM_GATEWAY_URL"], os.environ["IG_SERVICE_TOKEN"], "agent", timeout=300)
    nodes = Navigation(graph(os.environ["IG_NAVIGATION_API_URL"]))

    def one(question: Json) -> None:
        opening, replies = begun(question["question"], corpus, form, client, nodes)
        cost = usd(model, [reply["usage"] for reply in replies])
        file.took(f"{Path(out).name}/{form}/{question['id']}", model, len(replies), cost)
        said = [reply["choices"][0] for reply in replies]
        record = {"question": question["id"], "model": model, "usd": cost, "replies": said} | opening
        (folder / f"{question['id']}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), "utf-8")
        print(question["id"], *(call["tool"] for call in called(record)), flush=True)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        [*pool.map(one, left)]


def called(record: Json) -> list[Json]:
    """The calls of the replies, as the steps of a turn are."""
    of = [call["function"] for reply in record["replies"] for call in reply["message"].get("tool_calls") or []]

    def given(text: str) -> Json:
        try:
            found = json.loads(text)
        except ValueError:
            return {}
        return found if isinstance(found, dict) else {}

    return [{"tool": one["name"], "input": given(one["arguments"])} for one in of]


def read(of: str, *folders: str) -> None:
    by_id, rows = {one["id"]: one for one in told(of)["questions"]}, []
    for folder in folders:
        for form in [form for form in FORMS if (Path(folder) / form).is_dir()]:
            records = [json.loads(file.read_text("utf-8")) for file in sorted((Path(folder) / form).glob("*.json"))]
            steps = {one["question"]: called(one) for one in records}
            into = {name: any(mapped(step) or within(step["input"]) for step in some) for name, some in steps.items()}
            detour = {name: any(map(mapped, some)) for name, some in steps.items()}
            nameless = [name for name in steps if unnamed(by_id[name])]
            chains, facts = ([name for name in steps if by_id[name]["family"] == of] for of in ("chain", "focused"))
            rows.append(
                [
                    Path(folder).name,
                    form,
                    f"{sum(into[name] for name in nameless)} of {len(nameless)}",
                    f"{sum(into[name] for name in chains)} of {len(chains)}",
                    f"{sum(into[name] and not detour[name] for name in facts)} of {len(facts)}",
                    f"{sum(not detour[name] for name in facts)} of {len(facts)}",
                    sum(step["tool"] == "describe" for some in steps.values() for step in some),
                    sum(step["tool"] == "find_nodes" for some in steps.values() for step in some),
                    f"{sum(one['usd'] for one in records):.3f}",
                ]
            )
    heads = "run|form|no name: into a place|chains|one fact: narrowed|one fact: no map call|describe|find_nodes|USD"
    table(heads.split("|"), rows)


if __name__ == "__main__":
    {"ask": ask, "read": read}[sys.argv[1]](*sys.argv[2:])
