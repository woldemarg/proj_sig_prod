"""What the stack's MLflow holds of a corpus, read over its API and held against the stack's own rows (11 §7). Each
turn that has ended is one trace, with its state, its session, the state of the graph that it read, its model calls and
its tool calls; each stored description has the trace of its writing; and no trace lacks a step, nor a step what it was
given or what it gave.

    IG_ADMIN_DATABASE_URL=<administrator> uv run python tools/compose/traces.py <corpus>

Prints counts, how the agent used its tools, and each fault with the ids of the turns, nodes or traces it was found in;
no text, and it changes nothing. Exits 1 where there is a fault. A trace is missing by design where MLflow was down or
tracing was off, and where a service was stopped in the middle; that of a turn which its reader has just stopped comes
when the model call under way ends. Rows older than `IG_TRACE_DAYS` are left out, since their traces are deleted.
`IG_MLFLOW_PORT` is the port that Compose publishes MLflow on.
"""

import datetime as dt
import json
import os
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from typing import Any, NamedTuple

import httpx
import psycopg
from ig_agent.catalogue import TOOLS

type Json = dict[str, Any]
type Written = tuple[str, dt.datetime]  # a description's node, and when its text was stored
type Fault = tuple[str, str]  # what is wrong, and with which turn, node or trace

TURNS = """
SELECT turn_id::text, t.state, session_id::text, basis->>'epoch', basis->>'run_id', (usage->>'calls')::int, (
    SELECT count(*) FROM agent.steps s WHERE s.turn_id = t.turn_id AND step->>'kind' = 'tool'
) FROM agent.turns t JOIN agent.sessions USING (session_id)
WHERE corpus_id = %s AND (t.state <> 'running' OR running_until < now()) AND started_at > now() - %s * interval '1 day'
"""
# a trace is deleted by its beginning, which is before its text is stored: the hour is for a long writing
WRITTEN = """
SELECT node_ref, generated_at FROM description_api.summaries_v1
WHERE corpus_id = %s AND text IS NOT NULL AND generated_at > now() - %s * interval '1 day' + interval '1 hour'
"""
BOTH = {"profile", "prompt_version", "model", "correlation_id"}  # the tags of every trace
TAGS = {"agent": BOTH | {"turn_id"}, "node-descriptions": BOTH | {"node_ref", "kind", "origin", "epoch"}}
INPUTS, OUTPUTS, KIND = "mlflow.spanInputs", "mlflow.spanOutputs", "mlflow.spanType"
MODEL, TOKENS = "mlflow.llm.model", "mlflow.chat.tokenUsage"
SLACK = dt.timedelta(seconds=1)  # between the clocks of the database and of a service


class Turn(NamedTuple):
    """A turn as its rows have it."""

    state: str
    session: str
    epoch: str | None
    run_id: str | None
    model_calls: int
    tool_calls: int


class Trace(NamedTuple):
    """What is kept of a trace, whose texts may take megabytes."""

    id: str
    begun: dt.datetime
    ended: dt.datetime
    tags: dict[str, str]
    session: str | None
    tools: list[tuple[str, str | None]]  # each call's tool, and the code of its failure
    model_calls: int
    tokens: Counter[str]  # by the model and the kind of token
    faults: list[str]


def attributes(pairs: list[Json]) -> Json:
    """A span's attributes by name, out of OpenTelemetry's form. There a null has no value; a list is left as it is."""
    found = {}
    for pair in pairs:
        [(form, value)] = (pair.get("value") or {"": None}).items()
        found[pair["key"]] = attributes(value.get("values", [])) if form == "kvlist_value" else value
    return found


def failure(span: Json) -> str | None:
    """The code by which a step failed; `error` where it ended by an exception, whose text may quote what it read."""
    if span["status"].get("code") != "STATUS_CODE_ERROR":
        return None
    said = [attributes(event["attributes"]) for event in span.get("events", [])]
    if said and said[0]["exception.type"] == "Exception":  # `Span.failed` was given a text, `<code>: <message>`
        return str(said[0]["exception.message"]).partition(":")[0]
    return "error"


def counted(info: Json) -> int | None:
    """How many steps a trace had by the count of the service that sent it."""
    count: int | None = json.loads(info["trace_metadata"].get("mlflow.trace.sizeStats", "{}")).get("num_spans")
    return count


def incomplete(project: str, tags: dict[str, str], spans: list[Json]) -> Iterator[str]:
    """What the steps of a trace lack; of one that was stopped or failed, or whose node another took over, only what it
    had come to."""
    if tags.get("state") not in ("cancelled", "failed", "lost"):
        yield from (f"no tag `{name}`" for name in sorted(TAGS[project] - tags.keys()))
        if not any(span["attributes"].get(KIND) == "CHAT_MODEL" for span in spans):
            yield "no model call"
    for span in spans:
        given, name = span["attributes"], span["name"]
        ended = not failure(span) and given.get("state") != "cancelled"
        if given.get(INPUTS) is None or (ended and given.get(OUTPUTS) is None):
            yield f"`{name}` without its input or output"
        if name == "chat" and ended and not (given.get(MODEL) and given.get(TOKENS)):
            yield "`chat` without its model or tokens"


def summary(project: str, info: Json, spans: list[Json]) -> Trace:
    """A trace out of MLflow's account of it and its `spans`."""
    spans = [span | {"attributes": attributes(span["attributes"])} for span in spans]
    of_kind = defaultdict[str | None, list[Json]](list)
    for span in spans:
        of_kind[span["attributes"].get(KIND)].append(span)
    for span in of_kind["TOOL"]:
        if span["name"] not in {*TOOLS, "notes"}:  # a name that the model made up is its text
            span["name"] = "(no such tool)"
    begun, lasted = dt.datetime.fromisoformat(info["request_time"]), float(info["execution_duration"].rstrip("s"))
    tokens = Counter[str]()
    for chat in (span["attributes"] for span in of_kind["CHAT_MODEL"]):
        tokens.update({f"{chat.get(MODEL)}, {kind}": int(n) for kind, n in (chat.get(TOKENS) or {}).items()})
    return Trace(
        info["trace_id"],
        begun,
        begun + dt.timedelta(seconds=lasted),
        info["tags"],
        info["trace_metadata"].get("mlflow.trace.session"),
        [(span["name"], failure(span)) for span in of_kind["TOOL"]],
        len(of_kind["CHAT_MODEL"]),
        tokens,
        [*incomplete(project, info["tags"], spans), *["a step is missing"] * (len(spans) != counted(info))],
    )


def traces(mlflow: httpx.Client, project: str, corpus: str) -> Iterator[Trace]:
    found = mlflow.get("2.0/mlflow/experiments/get-by-name", params={"experiment_name": project})
    if found.status_code == 404:  # nothing was traced there yet
        return
    place = {"experiment_id": found.raise_for_status().json()["experiment"]["experiment_id"]}
    request: Json = {"locations": [{"type": "MLFLOW_EXPERIMENT", "mlflow_experiment": place}], "max_results": 100}
    request |= {"filter": f"tags.corpus_id = '{corpus}'", "page_token": None}
    while request["page_token"] != "":
        page = mlflow.post("3.0/mlflow/traces/search", json=request).raise_for_status().json()
        for info in page.get("traces", []):
            # one that lacks a step is given only as a part, and one that lacks them all is an error
            whole = mlflow.get("3.0/mlflow/traces/get", params={"trace_id": info["trace_id"], "allow_partial": "true"})
            yield summary(project, info, whole.json()["trace"].get("spans", []) if whole.is_success else [])
        request["page_token"] = page.get("next_page_token", "")


def turn_faults(turns: dict[str, Turn], traced: list[Trace]) -> Iterator[Fault]:
    """Where the traces of the agent and its rows do not agree."""
    seen = Counter(trace.tags.get("turn_id") for trace in traced)
    yield from (("a turn without its one trace", turn) for turn in turns if seen[turn] != 1)
    for trace in traced:
        state, name = trace.tags.get("state"), trace.tags.get("turn_id", "")
        if (turn := turns.get(name)) is None:  # its session was deleted
            continue
        # one that fails while it is stopped, or ends by its lease, is `failed` in one and `cancelled` in the other
        if trace.session != turn.session or (state != turn.state and "answered" in (state, turn.state)):
            yield "a turn in another state or session", name
        if turn.state != "answered":  # its row was closed while it still ran
            continue
        if (trace.tags.get("epoch"), trace.tags.get("run_id")) != (turn.epoch, turn.run_id):
            yield "a turn on another state of the graph", name
        if len(trace.tools) != turn.tool_calls:
            yield "a turn with other tool calls", name
        if trace.model_calls < turn.model_calls:  # more is right: an answer that broke off is asked for once more
            yield "a turn that lacks a model call", name


def description_faults(written: Iterable[Written], traced: list[Trace]) -> Iterator[Fault]:
    """A node's text may be written anew on the same state of the graph, so its trace is the one it was stored in."""
    ended = [trace for trace in traced if trace.tags.get("state") in ("fresh", "stale")]
    for node, at in written:
        of_node = (trace for trace in ended if trace.tags.get("node_ref") == node)
        if not any(trace.begun - SLACK <= at <= trace.ended + SLACK for trace in of_node):
            yield "a description without the trace of its writing", node


def tool_use(traced: list[Trace]) -> dict[str, Json]:
    """Of each tool, the most used one first: its calls, the turns they were in, and its failures by their code."""
    calls = [(tool, trace.id, code) for trace in traced for tool, code in trace.tools]
    return {
        tool: {
            "calls": n,
            "turns": len({turn for name, turn, _ in calls if name == tool}),
            "failed": dict(Counter(code for name, _, code in calls if name == tool and code)),
        }
        for tool, n in Counter(tool for tool, *_ in calls).most_common()
    }


def stored(url: str, corpus: str, days: int) -> tuple[dict[str, Turn], list[Written]]:
    """The turns and the descriptions of the last `days`, as the stack's rows have them."""
    with psycopg.connect(url, autocommit=True) as conn:
        turns = {turn: Turn(*rest) for turn, *rest in conn.execute(TURNS, (corpus, days))}
        return turns, [(node, at) for node, at in conn.execute(WRITTEN, (corpus, days))]


def read(url: str, mlflow: httpx.Client, corpus: str, days: int) -> Json:
    turns, written = stored(url, corpus, days)
    held = {project: [*traces(mlflow, project, corpus)] for project in TAGS}
    of_turns, of_descriptions = held["agent"], held["node-descriptions"]
    faults, tokens = defaultdict[str, list[str]](list), Counter[str]()
    for project, some in held.items():
        for trace in some:
            tokens.update({f"{project}, {kind}": n for kind, n in trace.tokens.items()})
            for fault in trace.faults:
                faults[f"{project}: {fault}"].append(trace.id)
    for fault, name in (*turn_faults(turns, of_turns), *description_faults(written, of_descriptions)):
        faults[fault].append(name)
    causes = {trace.tags.get("correlation_id") for trace in of_turns}
    return {
        "turns": dict(Counter(turn.state for turn in turns.values())),
        "traces of turns": dict(Counter(trace.tags.get("state") for trace in of_turns)),
        "descriptions": len(written),
        "traces of descriptions": dict(
            Counter(f"{trace.tags.get('origin')}, {trace.tags.get('state')}" for trace in of_descriptions)
        ),
        "of them caused by a turn": sum(trace.tags.get("correlation_id") in causes for trace in of_descriptions),
        "tokens": dict(tokens),
        "tools": tool_use(of_turns),
        "faults": dict(faults),
    }


def main(corpus: str) -> int:
    port, days = os.environ.get("IG_MLFLOW_PORT") or "8090", int(os.environ.get("IG_TRACE_DAYS") or 14)
    with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", timeout=60) as mlflow:
        found = read(os.environ["IG_ADMIN_DATABASE_URL"], mlflow, corpus, days)
    if not any(found.values()):
        sys.exit(f"nothing is known of a corpus `{corpus}`")
    tools = found.pop("tools")
    print(json.dumps(found, indent=2))
    every = sum(one["calls"] for one in tools.values())
    for name, one in tools.items():
        share = sum(one["failed"].values()) / one["calls"]
        used = f"{one['calls']:4} calls, {one['calls'] / every:4.0%}, in {one['turns']} turns"
        print(f"{name:14} {used}; {share:.0%} failed", *one["failed"].items())
    return int(bool(found["faults"]))


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
