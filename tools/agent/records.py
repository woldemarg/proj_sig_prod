"""What a turn may leave in the session's plan for the next question (docs/plans/agent-plan-and-answers.md, S1 to S4):
composed from turns that were recorded, and read against the truth; then put into the recorded opening of the question
that follows, which the model is asked again.

    IG_NAVIGATION_API_URL=<navigation> IG_LLM_GATEWAY_URL=<gateway> IG_SERVICE_TOKEN=<the agent's, for the gateway> \\
        python records.py compose <corpus> <model> <spend.csv> <out> <list> <run>/<arm> [<family or question> ...]
        python records.py reply <form> <model> <spend.csv> <out> <list> <run>/<arm> <the agent's exchanges>
    python records.py read <out> ...

`<list>` is a list of `long.json`, or a committed set for a run of the gate. `compose` makes the record of each long
turn, or of the turns named, in both forms: `kept`, by reference alone, and `written`, which has beside them what the
request that writes notes makes of all that the turn read. `reply` puts the records of the turns before it into the
opening of the last question of each chain, in the place of the empty plan, and keeps the first reply; its form `today`
leaves the plan as it was, and `led` is `written` with a line that says to begin from the plan. `read` asks nothing.
"""

import json
import os
import re
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
from agent_gate import AT_ONCE, LASTING, Spend, kept, said, sentences, table, tools, usd
from ig_agent import catalogue, loop, planning, prompt
from ig_agent.ledger import Ledger
from ig_agent.navigation import Navigation, Reader, client
from ig_agent.opening import noting
from ig_agent.profile import NOTE, Profile
from ig_agent.transcript import StepRef, ToolStep
from ig_agent.workspace import PLANNED, Workspace
from ig_common import gateway
from long import LONG, questions, truth
from planted import told
from score import bearing, refs, score

Json = dict[str, Any]
ROOM, PAGE, REPLY = 1_000_000, 100, 8000  # characters of a reading, so that none is cut; passages in one; its tokens
LOST = " (no source holds)"  # what a line says of itself that has none
FORMS = ("today", "kept", "written", "led")
LED = (  # what the opening's last lines begin with in the form `led`, which no rule of the study asks for
    "Your plan above holds what you read before in this conversation, each thing with its source: what it holds needs"
    " no new look, and is cited as it stands there. Where it does not hold the answer: "
)


def chosen(what: str) -> tuple[Json, Json, Json]:
    """The questions of a list or of a set, each with the `parts` that it asks; those of the corpus; its names."""
    if what in LONG:
        return questions(what), *truth(what)
    own = {one["id"]: one for one in told(what)["questions"]}
    return {key: one | {"parts": [key]} for key, one in own.items()}, own, told(what)["names"]


def recorded(at: str, every: Json) -> tuple[Json, dict[str, set[str]]]:
    """The records of an arm, and the passages where the corpus's facts stand."""
    folder = Path(at)
    where = json.loads((folder.parent / "where.json").read_text("utf-8"))
    passages = {key: {ref for ref in some if ref.startswith("chunk:")} for key, some in where.items()}
    return kept(folder.parent, every)[folder.name], passages


def asked(model: httpx.Client, body: Json) -> Json:
    found: Json = gateway.turn(model, body, lambda _: None, loop.clock() + loop.LATE)
    return found


def gate(route: str) -> httpx.Client:
    return gateway.client(os.environ["IG_LLM_GATEWAY_URL"], os.environ["IG_SERVICE_TOKEN"], route, timeout=300)


def given(item: Json, spoken: dict[str, str], names: Json, where: dict[str, set[str]], some: set[str]) -> bool:
    """Whether the passages among `some` give an item: by its name, or each sentence of what is told over several."""
    if naming := bearing(item, spoken, names):
        return any(where[fact] & some for fact in naming)
    return all(where[fact] & some for fact in item["facts"])


def lost(
    own: Json, names: Json, spoken: dict[str, str], where: dict[str, set[str]], record: Json
) -> list[tuple[str, int, Json]]:
    """The planted items that a turn read and did not state: each its question, its number, itself."""
    read = {ref["ref"] for step in tools([record]) for ref in step["refs"] if ref["read"]}
    return [
        (part, n, item)
        for part in record["asked"]["parts"]
        for n, (item, held) in enumerate(
            zip(own[part].get("items", []), score(own[part], names, where, said(record))["held"], strict=False)
        )
        if not held and item["facts"] and given(item, spoken, names, where, read)
    ]


def noted(record: Json, corpus: str, nodes: Navigation, model: httpx.Client) -> tuple[str, Json]:
    """What the request that writes a context's notes makes of all that a turn read, less the marks that do not hold,
    and what it took."""
    given = [StepRef(**ref) for step in tools([record]) for ref in step["refs"]]
    read = [*dict.fromkeys(one.ref for one in given if one.read and one.ref.startswith("chunk:"))]
    reader = Reader("study", "reader", str(uuid.uuid4()))
    results = [
        catalogue.run(nodes, "read", {"refs": read[at : at + PAGE], "around": 0}, corpus, reader, ROOM)
        for at in range(0, len(read), PAGE)
    ]
    shipped = json.loads((Path(loop.__file__).parent / "profiles.json").read_text("utf-8"))[0]["config"]
    context = Profile.model_validate(shipped).context
    text = noting(record["turn"]["question"], [], "\n".join(catalogue.passages(results)), context)
    messages = [{"role": "system", "content": prompt.NOTING}, {"role": "user", "content": text}]
    reply = asked(model, {"model": "agent", "messages": messages, "max_tokens": REPLY, "effort": "none"})
    ledger = Ledger(given)
    calls = Workspace([], "study").gathered("q", reply["choices"][0]["message"]["content"], read, ledger, NOTE)
    return "\n".join(call["content"] for call in calls), reply["usage"]


def compose(corpus: str, name: str, spend: str, out: str, what: str, at: str, *names_of: str) -> None:
    every, own, names = chosen(what)
    records, where = recorded(at, every)
    spoken = sentences(LONG[what]["set"] if what in LONG else what)
    folder, tag = Path(out), "-".join(Path(at).parts[-2:])
    folder.mkdir(parents=True, exist_ok=True)
    model, nodes = gate("agent"), Navigation(client(os.environ["IG_NAVIGATION_API_URL"]))
    file = Spend(Path(spend), name, "records", {"record"})

    def one(key: str) -> None:
        record, path = records[key], folder / f"{tag}-{key}.json"
        if path.exists():
            return
        turn = record["turn"]
        steps = [ToolStep(**{k: v for k, v in step.items() if k != "kind"}) for step in tools([record])]
        cited = {one["ref"] for one in turn["answer"]["citations"]}
        found, took = noted(record, corpus, nodes, model)
        cost = usd(name, [took])
        file.took(f"{folder.name}/records/{tag}-{key}", name, 1, cost)
        bare = planning.record(turn["question"], [ref for step in steps for ref in step.refs], cited, steps)
        room = NOTE - len(bare) - 10
        written = planning.record(
            turn["question"],
            [ref for step in steps for ref in step.refs],
            cited,
            steps,
            "\n".join(line for line, end in ends(found) if end <= room),
        )
        gone = lost(own, names, spoken, where, record)
        states = score_of(own, names, where, record["asked"]["parts"], written)
        row = {
            "key": key,
            "model": name,
            "calls": turn["usage"]["calls"],
            "kept": bare[:NOTE],
            "written": written,
            "found": len(found),
            "usd": cost,
            "lost": len(gone),
            "in kept": sum(given(item, spoken, names, where, {*refs(bare[:NOTE])}) for _, _, item in gone),
            "in written": sum(
                states[part][n] or given(item, spoken, names, where, {*refs(written)}) for part, n, item in gone
            ),
            "said in written": sum(states[part][n] for part, n, _ in gone),
            "lines": sum(map(bool, map(str.strip, found.splitlines()))),
            "without a source": sum(not refs(line) for line in found.splitlines() if line.strip()),
            "that say so": found.count(LOST),
        }
        path.write_text(json.dumps(row, ensure_ascii=False, indent=1), "utf-8")
        print(key, row["lost"], row["in kept"], row["in written"], len(bare), len(written), flush=True)

    long = [
        key
        for key, record in records.items()
        if (key in names_of or record["asked"]["family"] in names_of)
        or (
            not names_of
            and record["turn"]["answer"]
            and record["turn"]["usage"]["calls"] >= LASTING
            and any(own[part].get("items") for part in record["asked"]["parts"])  # a comparison has none to lose
        )
    ]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        [*pool.map(one, long)]


def ends(text: str) -> list[tuple[str, int]]:
    """The lines of a text, each with the characters up to its end."""
    found, at = list[tuple[str, int]](), 0
    for line in text.splitlines():
        at += len(line) + 1
        found.append((line, at))
    return found


def score_of(own: Json, names: Json, where: dict[str, set[str]], parts: list[str], text: str) -> dict[str, list[bool]]:
    answer = {"text": text, "inclusions": []}
    return {part: score(own[part], names, where, answer)["held"] for part in parts}


def reply(form: str, name: str, spend: str, out: str, what: str, at: str, exchanges: str) -> None:
    every, own, names = chosen(what)
    records, where = recorded(at, every)
    folder, tag = Path(out) / f"replies-{form}", "-".join(Path(at).parts[-2:])
    folder.mkdir(parents=True, exist_ok=True)
    model, file = gate("agent"), Spend(Path(spend), name, "replies", {"reply"})
    before = {one.get("after") for one in every.values()}
    last = [key for key, one in every.items() if one.get("after") and key not in before and key in records]

    def one(key: str) -> None:
        path, plans, back = folder / f"{tag}-{key}.json", list[str](), every[key].get("after")
        if path.exists():
            return
        while back:
            if form != "today" and (was := Path(out) / f"{tag}-{back}.json").exists():
                plans.insert(0, json.loads(was.read_text("utf-8"))["written" if form == "led" else form])
            back = every[back].get("after")
        aside = (Path(exchanges) / f"{records[key]['turn']['turn_id']}.jsonl").read_text("utf-8").splitlines()
        body, plan = json.loads(aside[0])["request"], "\n\n".join(plans)[:NOTE]
        text = body["messages"][-1]["content"]
        if text.count(PLANNED) != 1:
            raise SystemExit(f"{key}: the opening has no empty plan")
        if form == "today":
            choice, cost = json.loads(aside[1])["reply"]["choices"][0], 0.0
        else:
            text = text.replace(PLANNED, plan or PLANNED)
            if form == "led" and plan:
                assert text.count(prompt.BEYOND) == 1
                text = text.replace(prompt.BEYOND, LED + prompt.BEYOND)
            body["messages"][-1]["content"] = text
            came = asked(model, body)
            choice, cost = came["choices"][0], usd(name, [came["usage"]])
            file.took(f"{Path(out).name}/replies-{form}/{key}", name, 1, cost)
        calls = [one["function"] for one in choice["message"].get("tool_calls") or []]
        given = [(one["name"], one["arguments"]) for one in calls]
        [part], text = every[key]["parts"], choice["message"].get("content") or ""
        facts = {ref for item in own[part]["items"] for fact in item["facts"] for ref in where[fact]}
        named = {*re.findall(r"chunk:\d+", " ".join(arguments for tool, arguments in given if tool == "read"))}
        row: Json = {
            "key": key,
            "model": name,
            "plan": len(plan),
            "plan has it": bool(facts & {*refs(plan)}),
            "states": not calls and all(score_of(own, names, where, [part], text)[part]),
            "reads it": bool(named & facts & {*refs(plan)}),
            "looks anew": any(tool not in ("read", "notes") for tool, _ in given),
            "calls": given,
            "text": text,
            "usd": cost,
        }
        path.write_text(json.dumps(row, ensure_ascii=False, indent=1), "utf-8")
        print(key, *(tool for tool, _ in given), "| states it" if row["states"] else "", flush=True)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        [*pool.map(one, last)]


def read(*folders: str) -> None:
    rows, answers = list[list[Any]](), list[list[Any]]()
    for folder in map(Path, folders):
        made = [json.loads(file.read_text("utf-8")) for file in sorted(folder.glob("*.json"))]
        if made:
            total = {key: sum(one[key] for one in made) for key in made[0] if isinstance(made[0][key], int | float)}
            gone = total["lost"]
            rows.append(
                [folder.name, len(made), sum(one["lost"] > 0 for one in made), gone]
                + [f"{total[key]} ({total[key] / max(1, gone):.2f})" for key in ("in kept", "in written")]
                + [total["said in written"], total["lines"], total["without a source"], total["that say so"]]
                + [f"{total['usd']:.3f}"]
            )
        for form in FORMS:
            some = [json.loads(file.read_text("utf-8")) for file in sorted((folder / f"replies-{form}").glob("*.json"))]
            if some:
                holds = sum(one["states"] or (one["reads it"] and not one["looks anew"]) for one in some)
                marks = ("plan has it", "states", "reads it", "looks anew")
                answers.append([folder.name, form, len(some), *(sum(one[key] for one in some) for key in marks), holds])
    heads = "run|records|with a loss|items lost|in kept|in written|stated in written|lines|no source|say so|USD"
    table(heads.split("|"), rows)
    table(["run", "form", "questions", "the plan has it", "states it", "reads it", "looks anew", "holds"], answers)


if __name__ == "__main__":
    {"compose": compose, "reply": reply, "read": read}[sys.argv[1]](*sys.argv[2:])
