"""What a turn leaves in MLflow (docs/agent/07 §2, 11 §7): one trace, with the graph's steps in their order, under them
the calls of the model as the gateway got and gave them, and of the tools with what the model read of them; whatever
ends the turn; and the same turn when MLflow has none of it."""

import contextlib
import json
import threading
from collections.abc import Iterator
from typing import Any

import pytest
from agenttest import BASIS, EMPTY, LOOK, READS, SHIPPED, Model, calls, extract, profile, says, small
from ig_agent import loop, prompt, turns
from ig_agent.traced import node
from ig_agent.transcript import Basis, Usage
from ig_common import tracing
from pgtest import connect, needs_database, rows
from test_agent_turns import SESSIONS, begun, ended, rebound, served, session  # noqa: F401
from tracetest import KIND, Server, Span, traced

pytestmark = needs_database
MADE = ("turn_id", "session_id", "started_at", "finished_at", "at", "duration_ms")  # what no two turns share


@pytest.fixture
def server() -> Iterator[Server]:
    with traced(turns.Stopped) as server:
        yield server


def another(url: str) -> str:
    with connect(url, "agent") as conn:
        query = "INSERT INTO agent.sessions (corpus_id, user_id) VALUES ('c', 'reader-1') RETURNING session_id"
        return str(conn.execute(query).fetchone()[0])  # type: ignore[index]


def spans(server: Server, trace: str, kind: str) -> list[Span]:
    """The trace's spans of that kind, in the order they began."""
    assert tracing.drained(5)
    return sorted((s for s in server.spans[trace] if s.attributes.get(KIND) == kind), key=lambda span: span.start)


def bare(message: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in message.items() if name != "replay"}


def test_a_turn_is_one_trace_of_its_steps_its_calls_of_the_model_and_its_tools(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    together = threading.Barrier(4)

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "search":
            together.wait(20)
        return small(path, body)

    look = calls(*[("search", {"query": f"q{n}"}) for n in range(4)], say="I look.\n" * 3, think="Where?")
    model = Model(look, says("Alpha [chunk:99]."), says("Alpha [chunk:1]."))  # a mark that does not hold
    with served(url, model, answer=answer) as client:
        turn = ended(client, session, begun(client, session, "Що сталося?"))
    assert tracing.drained(5)
    [key] = server.traces
    assert server.tree(key) == [
        (0, "turn"),
        *((1, "opened"), (2, "map")),
        *((1, "model"), (2, "chat")),
        *((1, "tools"), *[(2, "search")] * 4),
        *((1, "model"), (2, "chat"), (1, "complete"), (1, "check")),
        *((1, "repair"), (2, "chat"), (1, "check")),
    ]
    [(correlation,)] = rows(url, "SELECT correlation_id::text FROM agent.turns")
    told = {"corpus_id": "c", "turn_id": turn["turn_id"], "profile": turn["agent_profile"]}
    told |= {"prompt_version": str(profile().prompt.version), "correlation_id": correlation}
    told |= {"model": "m-1", "state": "answered"}
    assert server.tags(key) == told | {name: str(value) for name, value in BASIS.items()}
    assert server.traces[key]["trace_metadata"]["mlflow.trace.session"] == session
    [root] = [span for span in server.spans[key] if not span.parent]
    assert (root.given, root.gave, root.failed) == ("Що сталося?", turn["answer"], False)

    chats = spans(server, key, "CHAT_MODEL")
    shown = [body | {"messages": [bare(one) for one in body["messages"]]} for body in model.sent]
    assert [chat.given for chat in chats] == shown and shown != model.sent  # the gateway gets a turn's `replay`
    [choice] = chats[0].gave["choices"]
    assert choice["message"] == bare({"role": "assistant"} | look["message"])  # its reasoning too, and each line

    tools = {span.given["query"]: span for span in spans(server, key, "TOOL") if span.name == "search"}
    read = [one["content"] for one in model.sent[1]["messages"] if one["role"] == "tool"]
    assert [tools[f"q{n}"].gave for n in range(3)] == read[:3] and read[3].startswith(tools["q3"].gave)
    steps = spans(server, key, "CHAIN")
    assert all(len(json.dumps([step.given, step.gave])) < 1000 for step in steps)  # the texts are under them
    assert steps[1].gave["reply"]["content"] == "I look.\n"  # the loop goes on with a line said three times as one
    size = steps[2].gave["size"]  # which the tools' step leaves
    assert size and steps[3].given == {"messages": 6, "results": 4, "tokens": size, "calls": 1}
    assert {*steps[3].gave} == {"reply", "size", "cap", "missed"}  # what it used is under it, call by call
    check, last = [step.gave for step in steps if step.name == "check"]
    assert (check["goto"], last["goto"]) == ("repair", "__end__") and {*check} == {"goto"}
    assert "replay" not in json.dumps([[span.given, span.gave] for span in server.spans[key]])


def test_a_step_says_what_it_decided_and_what_the_loop_told_the_model(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    rebound(url, **profile("window-32k").model_dump())
    model = Model(EMPTY, READS[0], says("- Alpha is said [chunk:1]."), says("Alpha [chunk:1]."))

    def chat(body: dict[str, Any]) -> dict[str, Any]:
        answer = model(body)
        if len(model.sent) == 2:  # the context is all but full when the reading is asked for
            answer["usage"]["prompt_tokens"] = 19_000
        return answer

    with served(url, chat, answer=lambda path, body: extract("word " * 800)) as client:
        turn = ended(client, session, begun(client, session, "What does chunk:1 say?"))
    assert turn["state"] == "answered" and tracing.drained(5)
    [key] = server.traces
    steps = [name for depth, name in server.tree(key) if depth == 1]
    assert steps[:7] == ["opened", "model", "again", "model", "tools", "findings", "opened"]
    first, again, second, tools, findings = spans(server, key, "CHAIN")[1:6]
    assert first.gave["reply"]["finish_reason"] == "stop" and first.given["messages"] == 1
    assert again.gave["said"] == [prompt.EMPTY] and "missed" not in again.given
    assert second.gave["reply"]["tool_calls"][0]["function"]["name"] == "read" and second.given["missed"] is True
    assert (tools.gave["last"], findings.given["last"]) == ("handoff", "handoff")
    assert not any("said" in step.gave for step in (first, second, tools))  # what others say is under them
    [note] = [span for span in spans(server, key, "TOOL") if span.name == "notes"]  # which the loop itself wrote
    assert "Alpha is said" in json.dumps(note.given) and not note.failed


def test_a_step_is_told_in_short_and_one_that_cannot_be_told_is_run_all_the_same(server: Server) -> None:
    basis = Basis.model_validate(BASIS)

    def rewrite(state: Any) -> dict[str, Any]:
        return {"draft": "Alpha. " * 500, "basis": basis, "followed": frozenset({"Alpha"})}

    def broken(state: Any) -> Any:
        return None

    begun = {"history": [], "had": [], "size": 5, "usage": Usage(), "last": "", "missed": False, "offered": False}
    begun |= {"lacking": 0}
    with tracing.root("turn", "q"):
        node(rewrite)(begun)
        assert node(rewrite)({})["basis"] is basis and node(broken)(begun) is None
    assert tracing.drained(5)
    [key] = server.traces
    told, untold = spans(server, key, "CHAIN")
    assert told.gave == {"basis": basis.model_dump(mode="json"), "followed": ["Alpha"]}
    assert (untold.name, untold.gave) == ("broken", None)


def test_a_trace_stays_open_for_as_long_as_a_turn_may_run() -> None:
    most = max(one["budget"]["seconds"] for one in SHIPPED.values()) + turns.CALLS_AFTER * (turns.CALL + loop.LATE)
    assert int(tracing.MLFLOW["MLFLOW_TRACE_BUFFER_TTL_SECONDS"]) > most


def test_two_turns_at_once_are_two_traces_that_share_nothing(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    together, sessions = threading.Barrier(2), {session: "alpha", another(url): "beta"}

    def chat(body: dict[str, Any]) -> dict[str, Any]:
        word = next(one for one in sessions.values() if one in json.dumps(body["messages"]))
        asks = body["messages"][-1]["role"] == "user"
        return Model(calls(("search", {"query": word})) if asks else says(f"Of {word} [chunk:1]."))(body)

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        together.wait(20)
        return small(path, body)

    with served(url, chat, answer=answer) as client:
        begins = {one: begun(client, one, f"What of {word}?") for one, word in sessions.items()}
        for one, turn in begins.items():
            assert ended(client, one, turn)["state"] == "answered"
    assert tracing.drained(5)
    found = {server.traces[key]["trace_metadata"]["mlflow.trace.session"]: key for key in server.traces}
    assert found.keys() == sessions.keys()
    for one, word in sessions.items():
        assert server.tags(found[one])["turn_id"] == begins[one]
        [other] = {*sessions.values()} - {word}
        texts = json.dumps([[span.given, span.gave] for span in server.spans[found[one]]])
        assert word in texts and other not in texts


def test_a_turn_cancelled_while_its_tools_run_is_one_trace_that_says_so(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    inside, go = threading.Semaphore(0), threading.Event()

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        inside.release()
        assert go.wait(20)
        return small(path, body)

    with served(url, Model(calls(*[("search", {"query": f"q{n}"}) for n in range(6)])), answer=answer) as client:
        turn = begun(client, session)
        assert all(inside.acquire(timeout=20) for _ in range(4))
        assert client.post(f"{SESSIONS}/{session}/turns/{turn}:cancel").json()["state"] == "cancelled"
        go.set()
    assert tracing.drained(5)
    [key] = server.traces
    assert server.tags(key)["state"] == "cancelled" and not any(span.failed for span in server.spans[key])
    assert [name for depth, name in server.tree(key) if depth == 1] == ["opened", "model", "tools"]
    [tools] = [span for span in server.spans[key] if span.name == "tools"]
    assert tools.attributes["state"] == "cancelled"


def test_a_tool_that_fails_is_marked_and_so_is_a_turn_that_does_and_not_the_one_for_the_other(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    script = [calls(("nosuch", {"a": 1}), ("search", "{"), ("search", {"query": "q"})), says("Alpha [chunk:1].")]
    with served(url, Model(*script)) as client:
        assert ended(client, session, begun(client, session))["state"] == "answered"
    with served(url, Model(LOOK, *[EMPTY] * 5)) as client:
        assert ended(client, session, begun(client, session))["state"] == "failed"
    ours = {"status": 401, "error": {"code": "unauthenticated", "message": "m", "retryable": False}}
    with served(url, lambda _: dict(ours)) as client:  # the row says `internal_error`: it is nothing of the reader's
        assert ended(client, session, begun(client, session))["error"]["code"] == "internal_error"
    assert tracing.drained(5)
    of = {server.tags(key).get("reason", "answered"): key for key in server.traces}
    assert {*of} == {"answered", "upstream_error", "unauthenticated"}
    assert {(span.name, span.failed) for span in spans(server, of["answered"], "TOOL")} == {
        ("map", False), ("nosuch", True), ("search", True), ("search", False)
    }  # fmt: skip
    unknown, unread = [span for span in spans(server, of["answered"], "TOOL") if span.failed]
    assert (unknown.given, unread.given) == ({"a": 1}, "{")
    assert unread.error == "invalid_arguments: the arguments are not a JSON object"
    [root] = [span for span in server.spans[of["answered"]] if not span.parent]
    [fallen] = [span for span in server.spans[of["upstream_error"]] if not span.parent]
    assert (root.failed, fallen.failed) == (False, True) and server.tags(of["upstream_error"])["state"] == "failed"


def test_a_call_that_a_step_has_no_room_for_is_in_the_trace_as_it_is_in_the_rows(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    rebound(url, **profile("window-32k").model_dump())
    model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(6)]), says("Alpha [chunk:1]."))
    with served(url, model) as client:
        turn = ended(client, session, begun(client, session))
    assert turn["state"] == "answered" and tracing.drained(5)
    [key] = server.traces
    asked = [span for span in spans(server, key, "TOOL") if span.name == "search"]
    kept = [step for step in turn["steps"] if step["kind"] == "tool" and step["tool"] == "search"]
    assert len(asked) == len(kept) == 6 and {span.given["query"] for span in asked} == {f"q{n}" for n in range(6)}
    assert [span.error for span in asked if span.failed] == ["not_run: the call was not run"] * 2


def test_a_turn_is_tagged_with_the_graph_that_it_read_last(
    url: str,
    session: str,  # noqa: F811
    server: Server,
) -> None:
    later = BASIS | {"epoch": BASIS["epoch"] + 1}

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return small(path, body) | ({"basis": later} if body.get("query") == "q2" else {})

    model = Model(calls(("search", {"query": "q1"})), calls(("search", {"query": "q2"})), says("Alpha [chunk:1]."))
    with served(url, model, answer=answer) as client:
        turn = ended(client, session, begun(client, session))
    assert turn["basis"]["epoch"] == later["epoch"] and tracing.drained(5)
    [key] = server.traces
    assert server.tags(key)["epoch"] == str(later["epoch"])


def test_a_turn_that_began_before_mlflow_answered_leaves_no_pieces(url: str, session: str) -> None:  # noqa: F811
    servers, model = list[Server](), Model(LOOK, says("Alpha [chunk:1]."))
    with contextlib.ExitStack() as later:

        def chat(body: dict[str, Any]) -> dict[str, Any]:
            if not servers:
                servers.append(later.enter_context(traced(turns.Stopped)))
            return model(body)

        with served(url, chat) as client:
            assert ended(client, session, begun(client, session))["state"] == "answered"
            assert tracing.drained(5) and not servers[0].spans and not servers[0].traces
            ended(client, session, begun(client, session))
        assert tracing.drained(5) and len(servers[0].traces) == len(servers[0].spans) == 1


def test_a_turn_is_the_same_whatever_mlflow_does_with_its_trace(url: str, session: str) -> None:  # noqa: F811
    def told() -> tuple[Any, Any]:
        model = Model(calls(*[("search", {"query": f"q{n}"}) for n in range(3)]), LOOK, says("Alpha [chunk:1]."))
        with served(url, model) as client:
            one = another(url)
            turn = ended(client, one, begun(client, one))
        steps = [{name: value for name, value in step.items() if name not in MADE} for step in turn["steps"]]
        ends = {name: value for name, value in turn.items() if name not in (*MADE, "steps")}
        return ends | {"steps": sorted(steps, key=lambda step: step["seq"])}, model.sent

    off = told()
    with traced(turns.Stopped) as server:
        on = told()
        assert tracing.drained(5) and len(server.traces) == 1
        server.refuse |= {"traces"}
        refused = told()
    assert off == on == refused
