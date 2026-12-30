"""The traces' check (`tools/compose/traces.py`): a turn and a description that this process traced are read back in the
form that MLflow gives them and agree with the rows they are of; and each fault is named, with what it was found in."""

import datetime as dt
import json
from collections import Counter
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import traces
from agenttest import Model, calls, profile, says
from descriptiontest import Chat, generator, prepared
from ig_agent import turns
from ig_common import tracing
from pgtest import connect, needs_database, rows
from pipelinetest import bind
from test_agent_turns import begun, ended, served
from test_description_climb import ANSWER
from traces import Trace, Turn
from tracetest import Server, traced

PROJECTS = {"turn": "agent", "description": "node-descriptions"}
NAMES = {"given": traces.INPUTS, "gave": traces.OUTPUTS, "model": traces.MODEL, "tokens": traces.TOKENS}
USED = {"kvlist_value": {"values": [{"key": "total_tokens", "value": {"int_value": "7"}}]}}


def reading(server: Server) -> httpx.Client:
    """MLflow's API over what `server` was sent: each kind of trace in its project, one on a page."""

    def answer(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        if name := asked.get("experiment_name"):
            known = 200 if server.sent else 404
            return httpx.Response(known, json={"experiment": {"experiment_id": name}})
        if trace := asked.get("trace_id", "").removeprefix("tr-"):
            stored, info = server.sent[trace], server.traces[trace]
            if not stored:
                return httpx.Response(500)
            if len(stored) != traces.counted(info) and "allow_partial" not in asked:
                return httpx.Response(404)
            return httpx.Response(200, json={"trace": {"spans": stored}})
        given = json.loads(request.content)
        project = given["locations"][0]["mlflow_experiment"]["experiment_id"]
        found = [one for one in server.traces.values() if PROJECTS[one["tags"]["mlflow.traceName"]] == project]
        found = [one for one in found if given["filter"] == f"tags.corpus_id = '{one['tags']['corpus_id']}'"]
        n = int(given["page_token"] or 0)
        more = {"next_page_token": str(n + 1)} if n + 1 < len(found) else {}
        return httpx.Response(200, json={"traces": found[n : n + 1]} | more)

    return httpx.Client(base_url="http://mlflow/api/", transport=httpx.MockTransport(answer))


@pytest.fixture
def server() -> Iterator[Server]:
    with traced(turns.Stopped) as server:
        yield server


@needs_database
def test_what_was_traced_agrees_with_the_rows(
    url: str,
    growth: str,
    server: Server,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    node, summary, token = prepared(url)
    bind(url, agent=profile().model_dump())
    with connect(url, "agent") as conn:
        query = "INSERT INTO agent.sessions (corpus_id, user_id) VALUES ('c', 'reader-1') RETURNING session_id::text"
        [session] = conn.execute(query).fetchone() or []
    look = calls(("search", {"query": "q"}), ("search", {"query": "r"}), ("a passage", {}))
    with served(url, Model(look, says("Alpha [chunk:1]."), says("Alpha [chunk:1]."))) as client:
        asked = [ended(client, session, begun(client, session))["turn_id"] for _ in range(2)]
    [(cause,)] = rows(url, "SELECT correlation_id::text FROM agent.turns ORDER BY started_at LIMIT 1")
    assert generator(url, Chat(ANSWER)).generated("c", node, token, summary, "on_demand", None, cause) == "fresh"
    assert tracing.drained(5)

    found = traces.read(url, reading(server), "c", 14)
    assert found["faults"] == {} and found["turns"] == found["traces of turns"] == {"answered": 2}
    assert (found["descriptions"], found["traces of descriptions"]) == (1, {"on_demand, fresh": 1})
    assert found["of them caused by a turn"] == 1
    assert found["tools"] == {
        "map": {"calls": 2, "turns": 2, "failed": {}},
        "search": {"calls": 2, "turns": 1, "failed": {}},
        "(no such tool)": {"calls": 1, "turns": 1, "failed": {"unknown_tool": 1}},
    }
    spent = {key: n for key, n in found["tokens"].items() if key.endswith("total_tokens")}
    assert spent.keys() == {"agent, m-1, total_tokens", "node-descriptions, m, total_tokens"} and all(spent.values())
    assert traces.read(url, reading(server), "other", 14)["traces of turns"] == {}
    lost = {"a turn without its one trace": asked, "a description without the trace of its writing": [node]}
    assert traces.read(url, reading(Server()), "c", 14)["faults"] == lost  # MLflow has not made the projects

    monkeypatch.setenv("IG_ADMIN_DATABASE_URL", url)
    clients, asked_at = iter([reading(server), reading(Server()), reading(Server()), reading(server)]), list[str]()

    def client(base_url: str, timeout: float) -> httpx.Client:
        asked_at.append(base_url)
        return next(clients)

    monkeypatch.setattr(httpx, "Client", client)
    assert traces.main("c") == 0 and "search            2 calls,  40%, in 1 turns; 0% failed" in capsys.readouterr().out
    assert traces.main("c") == 1 and asked[0] in capsys.readouterr().out
    monkeypatch.setenv("IG_MLFLOW_PORT", "18090")
    monkeypatch.setenv("IG_TRACE_DAYS", "0")
    with pytest.raises(SystemExit, match="nothing is known of a corpus `c`"):  # of no day
        traces.main("c")
    assert asked_at == [*["http://127.0.0.1:8090/api/"] * 2, "http://127.0.0.1:18090/api/"]

    of_node, *of_turns = sorted(server.traces, key=lambda one: server.traces[one]["tags"]["mlflow.traceName"])
    server.sent[of_node].pop()  # the root, which ends last
    server.sent[of_turns[0]].clear()
    faults = traces.read(url, next(clients), "c", 14)["faults"]
    assert faults["node-descriptions: a step is missing"] == [f"tr-{of_node}"]
    assert "node-descriptions: no model call" not in faults  # what is stored of it is read
    assert faults["agent: a step is missing"] == [f"tr-{of_turns[0]}"]

    with connect(url, "agent") as conn:
        conn.execute("UPDATE agent.turns SET started_at = now() - interval '15 days' WHERE turn_id = %s", (asked[0],))
        running = """UPDATE agent.turns SET state = 'running', finished_at = NULL, answer = NULL,
            running_until = now() + %s * interval '1 minute' WHERE turn_id = %s"""
        conn.execute(running, (1, asked[1]))
        assert traces.stored(url, "c", 14)[0] == {}
        assert [*traces.stored(url, "c", 16)[0]] == [asked[0]] and traces.stored(url, "c", 0) == ({}, [])
        conn.execute(running, (-1, asked[1]))
        assert [*traces.stored(url, "c", 14)[0]] == [asked[1]]  # the process that ran it has died
    with connect(url, "description") as conn:  # its trace, begun before, may have been deleted by now
        conn.execute(
            "UPDATE description.summaries SET generated_at = now() - interval '14 days' + interval '30 minutes'"
        )
    assert traces.stored(url, "c", 14)[1] == [] and [node for node, _ in traces.stored(url, "c", 15)[1]] == [node]


def span(name: str, kind: str, parent: str | None = "root", **changed: Any) -> dict[str, Any]:
    """A span as MLflow gives it: `changed` are its attributes, one that is None left out, but for the `code` by which
    it failed and the `type` of what was raised."""
    code, raised = changed.pop("code", None), changed.pop("type", "Exception")
    held: dict[str, Any] = {traces.KIND: {"string_value": kind}}
    held |= {traces.INPUTS: {"string_value": "q"}, traces.OUTPUTS: {"string_value": "a"}}
    if name == "chat":
        held |= {traces.MODEL: {"string_value": "m"}, traces.TOKENS: USED}
    held |= {NAMES.get(key, key): value for key, value in changed.items()}
    said = {"exception.message": code, "exception.type": raised}
    event = {"attributes": [{"key": key, "value": {"string_value": value}} for key, value in said.items()]}
    return {
        "span_id": name,
        "name": name,
        "attributes": [{"key": key, "value": value} for key, value in held.items() if value is not None],
        "status": {"code": "STATUS_CODE_ERROR"} if code else {},
        **({"parent_span_id": parent} if parent else {}),
        **({"events": [event]} if code else {}),
    }


ROOT, CHAT, TOOL = span("root", "UNKNOWN", None), span("chat", "CHAT_MODEL"), span("search", "TOOL")
INFO = {"trace_id": "tr-1", "request_time": "2026-01-01T10:00:00.500Z", "execution_duration": "60.250s"}
STOPPED = {"state": {"string_value": "cancelled"}, "gave": None}
NOTHING = "`search` without its input or output"


@pytest.mark.parametrize(
    ("spans", "tags", "faults"),
    [
        ([ROOT, CHAT, TOOL], {}, []),
        ([ROOT, CHAT, TOOL], {"turn_id": None, "model": None}, ["no tag `model`", "no tag `turn_id`"]),
        ([ROOT, CHAT, TOOL], {"node_ref": None, "epoch": None}, ["no tag `epoch`", "no tag `node_ref`"]),
        ([ROOT, TOOL], {}, ["no model call"]),
        ([ROOT, CHAT, span("search", "TOOL", given=None)], {}, [NOTHING]),
        ([ROOT, CHAT, span("a passage", "TOOL", given=None)], {}, ["`(no such tool)` without its input or output"]),
        ([ROOT, CHAT, span("notes", "TOOL", given=None)], {}, ["`notes` without its input or output"]),
        ([ROOT, CHAT, span("search", "TOOL", gave=None)], {}, [NOTHING]),
        ([ROOT, CHAT, span("search", "TOOL", gave=None, code="not_found: no")], {}, []),
        ([ROOT, span("chat", "CHAT_MODEL", model=None)], {}, ["`chat` without its model or tokens"]),
        ([ROOT, span("chat", "CHAT_MODEL", tokens=None)], {}, ["`chat` without its model or tokens"]),
        # what a turn that was stopped or failed had not come to is no fault, and what it was given is there
        ([span("root", "UNKNOWN", None, **STOPPED)], {"state": "cancelled", "model": None}, []),
        ([ROOT, span("chat", "CHAT_MODEL", model=None, tokens=None, **STOPPED)], {"state": "cancelled"}, []),
        ([span("root", "UNKNOWN", None, gave=None, code="upstream_error: no")], {"state": "failed", "model": None}, []),
        ([span("root", "UNKNOWN", None)], {"state": "lost", "node_ref": "n", "model": None}, []),
        ([ROOT, span("search", "TOOL", given=None, **STOPPED)], {"state": "cancelled"}, [NOTHING]),
    ],
)  # fmt: skip
def test_a_trace_says_what_it_lacks(spans: list[dict[str, Any]], tags: dict[str, Any], faults: list[str]) -> None:
    project = "node-descriptions" if "node_ref" in tags else "agent"
    held = {name: "1" for name in traces.TAGS[project]} | {"state": "answered"} | tags
    info = INFO | {"tags": {name: value for name, value in held.items() if value is not None}}
    info["trace_metadata"] = {"mlflow.trace.session": "s", "mlflow.trace.sizeStats": f'{{"num_spans": {len(spans)}}}'}
    made = traces.summary(project, info, spans)
    assert made.faults == faults and made.session == "s"
    assert traces.summary(project, info, spans[1:]).faults.count("a step is missing") == 1


def test_a_failure_is_told_by_its_code_and_never_by_the_text_of_an_exception() -> None:
    assert traces.failure(TOOL) is None
    assert traces.failure(span("search", "TOOL", code="not_found: nothing of it")) == "not_found"
    assert traces.failure(span("search", "TOOL", code="alpha: a passage", type="KeyError")) == "error"
    assert traces.failure(span("search", "TOOL", code="x") | {"events": []}) == "error"


ROW = Turn("answered", "s", "2", None, model_calls=2, tool_calls=1)
BEGUN = dt.datetime(2026, 1, 1, 10, tzinfo=dt.UTC)
TAGS = {"turn_id": "t", "state": "answered", "epoch": "2"}
TRACE = Trace("tr-1", BEGUN, BEGUN + dt.timedelta(minutes=1), TAGS, "s", [("map", None)], 2, Counter(), [])
OTHER, LACKING = "a turn in another state or session", "a turn that lacks a model call"
READ = "a turn on another state of the graph"


def told(state: str, **changed: Any) -> Trace:
    return TRACE._replace(tags=TRACE.tags | {"state": state}, **changed)


@pytest.mark.parametrize(
    ("row", "of_agent", "faults"),
    [
        (ROW, [TRACE], []),
        (ROW, [], ["a turn without its one trace"]),
        (ROW, [TRACE, TRACE], ["a turn without its one trace"]),
        (ROW, [TRACE._replace(session="other")], [OTHER]),
        (ROW, [told("cancelled")], [OTHER]),
        (ROW._replace(state="failed"), [TRACE], [OTHER]),
        (ROW._replace(state="failed"), [told("cancelled")], []),  # by its lease
        (ROW._replace(state="cancelled"), [told("failed")], []),  # it was failing as it was stopped
        (ROW._replace(epoch="1"), [TRACE], [READ]),
        (ROW._replace(run_id="r"), [TRACE], [READ]),
        (ROW, [TRACE._replace(tools=[])], ["a turn with other tool calls"]),
        (ROW, [TRACE._replace(model_calls=1)], [LACKING]),
        (ROW, [TRACE._replace(model_calls=3)], []),  # an answer that broke off was asked for once more
        (ROW._replace(state="cancelled", epoch="1"), [told("cancelled", tools=[], model_calls=0)], []),
    ],
)
def test_the_traces_of_turns_are_held_against_their_rows(row: Turn, of_agent: list[Trace], faults: list[str]) -> None:
    assert [*traces.turn_faults({"t": row}, of_agent)] == [(fault, "t") for fault in faults]
    assert [*traces.turn_faults({}, of_agent)] == []  # its session was deleted


def test_a_description_is_known_by_the_trace_of_this_writing_of_it() -> None:
    def missing(at: float, **tags: str) -> list[str]:
        trace = TRACE._replace(tags={"node_ref": "concept:1", "state": "fresh"} | tags)
        return [
            node for _, node in traces.description_faults([("concept:1", BEGUN + dt.timedelta(seconds=at))], [trace])
        ]

    assert missing(30) == missing(30, state="stale") == missing(-0.5) == missing(60.5) == []
    assert missing(-2) == missing(62) == ["concept:1"]  # an earlier or a later writing of the same node
    assert (
        missing(30, state="lost") == missing(30, state="failed") == missing(30, node_ref="concept:2") == ["concept:1"]
    )


def test_a_trace_is_as_long_as_mlflow_says() -> None:
    made = traces.summary("agent", INFO | {"tags": {}, "trace_metadata": {}}, [ROOT])
    assert (made.begun, made.ended) == (BEGUN + dt.timedelta(seconds=0.5), BEGUN + dt.timedelta(seconds=60.75))
