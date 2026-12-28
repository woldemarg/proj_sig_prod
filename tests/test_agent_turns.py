"""A session's turns through the agent's API and database (13 §6, §7.3; plan A5.4): asking, the stream and what is
stored, a repeated key, what refuses a turn, a cancel, the lease, and the addresses that a turn reaches."""

import contextlib
import datetime as dt
import hashlib
import io
import json
import socket
import threading
import time
import uuid
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from agenttest import (
    BASIS,
    DOCUMENT,
    EMPTY,
    LOOK,
    Model,
    calls,
    extract,
    found,
    graph,
    pieces,
    profile,
    says,
    small,
    valid,
)
from fastapi.testclient import TestClient
from ig_agent import __main__ as agent
from ig_agent import loop, turns
from ig_agent.results import LEAST
from ig_agent.transcript import Usage
from ig_common.settings import SettingsError, load
from ingestiontest import READER
from loopback import serving
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import bind

pytestmark = needs_database
SESSIONS = "/v1/corpora/c/agent/sessions"
OTHER = READER | {"X-User-Id": "reader-2"}
STREAM = {"Accept": "text/event-stream"}
ROUTE = {"route": "agent", "capability": "chat", "provider": "p", "model": "m-1", "max_tokens": 16384}
ROUTES = {"routes": [ROUTE | {"context_tokens": 200_000}]}
Chat = Callable[[dict[str, Any]], dict[str, Any]]


def gateway(chat: Chat, routes: Any = ROUTES) -> httpx.Client:
    """The gateway's client over `chat`, whose answer it streams; an `ApiError`-like dict with a status refuses."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/routes":
            if callable(routes):
                routes()
                return httpx.Response(200, json=ROUTES)
            return routes if isinstance(routes, httpx.Response) else httpx.Response(200, json=routes)
        body = json.loads(request.content)
        assert body.pop("stream") and request.headers.get("X-Correlation-Id")
        answer = chat(body)
        if isinstance(answer, httpx.Response) or "status" in answer:
            return answer if isinstance(answer, httpx.Response) else httpx.Response(answer.pop("status"), json=answer)
        return httpx.Response(200, content=b"".join(streamed(answer)))

    return httpx.Client(base_url="http://g", transport=httpx.MockTransport(handle))


def streamed(answer: dict[str, Any]) -> list[bytes]:
    """The events in which the gateway gives a whole answer (08 §6)."""
    [choice] = answer["choices"]
    head = {key: value for key, value in answer.items() if key != "usage"} | {"object": "chat.completion.chunk"}
    chunks = [head | {"choices": [{"index": 0, "delta": delta}]} for delta in pieces(choice.get("message") or {})]
    chunks.append(head | {"choices": [choice | {"delta": {}}], "usage": answer["usage"]})
    if "message" in choice:
        for chunk in chunks:
            valid("llm-gateway", "ChatChunk", chunk)
    return [f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks] + [b"data: [DONE]\n\n"]


@contextlib.contextmanager
def served(
    url: str, chat: Chat, routes: Any = ROUTES, at_once: int = 4, lease: float = 120.0, answer: Any = small, **more: Any
) -> Iterator[TestClient]:
    keep, model = dt.timedelta(days=90), gateway(chat, routes)
    app = agent.create(role_url(url, "agent"), keep, model, graph(answer), at_once, lease, **more)
    with TestClient(app, headers=READER) as client:
        yield client
        for _ in range(at_once):  # every turn of the test is over before the database is dropped
            assert app.state.turns.slots.acquire(timeout=20)


@pytest.fixture
def session(url: str) -> str:
    """A session of corpus `c`, which binds the profile for the largest window."""
    bind(url, agent=profile().model_dump())
    query = "INSERT INTO agent.sessions (corpus_id, user_id) VALUES ('c', 'reader-1') RETURNING session_id"
    with connect(url, "agent") as conn:
        return str(conn.execute(query).fetchone()[0])  # type: ignore[index]


def asked(client: TestClient, session: str, question: str = "What is said of A?", **headers: str) -> httpx.Response:
    return client.post(f"{SESSIONS}/{session}/turns", json={"question": question}, headers=headers)


def begun(client: TestClient, session: str, question: str = "What is said of A?", **headers: str) -> str:
    answer = asked(client, session, question, **headers)
    assert answer.status_code == 202, answer.text
    valid("agent", "TurnAccepted", answer.json())
    return str(answer.json()["turn_id"])


def ended(client: TestClient, session: str, turn: str) -> dict[str, Any]:
    for _ in range(400):
        read = client.get(f"{SESSIONS}/{session}/turns/{turn}")
        assert read.status_code == 200, read.text
        if read.json()["state"] != "running":
            valid("agent", "Turn", read.json())
            return dict(read.json())
        time.sleep(0.05)
    raise AssertionError("the turn did not end")


def events(answer: httpx.Response) -> list[tuple[str, dict[str, Any]]]:
    assert answer.status_code == 200 and answer.headers["content-type"].startswith("text/event-stream"), answer.text
    told = []
    for block in answer.text.split("\n\n"):
        if block.startswith("event: "):
            name, data = block.split("\n")
            told.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return told


def ended_state(url: str, turn: str) -> str:
    [(state,)] = rows(url, "SELECT state FROM agent.turns WHERE turn_id = %s", turn)
    return str(state)


def refused(answer: httpx.Response, status: int, code: str) -> dict[str, Any]:
    error: dict[str, Any] = answer.json()["error"]
    assert (answer.status_code, error["code"]) == (status, code), answer.text
    return error


def test_a_turn_streams_the_rows_that_are_stored_and_a_repeated_key_gives_them_again(url: str, session: str) -> None:
    look = calls(("search", {"query": "alpha"}), ("search", {"query": "beta"}), say="I look.", think="Hm.")
    model = Model(look, says("Alpha is said [chunk:1]."))
    with served(url, model) as client:
        first = asked(client, session, **STREAM, **{"Idempotency-Key": "k"})
        every = events(first)
        schemas = {"turn": "Turn", "think": "WordsStep", "say": "WordsStep", "step": "ToolStep"}
        for name, data in every:
            valid("agent", (schemas | {"delta": "TurnDelta", "answer": "Answer", "done": "TurnEnd"})[name], data)
        told = [(name, data) for name, data in every if name != "delta"]
        names = [name for name, _ in told]
        assert names == ["turn", "step", "step", "think", "say", "step", "step", "step", "step", "answer", "done"]
        opened, end = told[0][1], told[-1][1]
        assert (opened["state"], opened["steps"], opened["answer"]) == ("running", [], None)
        assert opened["budget"] == {"steps": 40, "seconds": 1800, "tokens": 2_000_000}

        stored = ended(client, session, opened["turn_id"])
        rows_ = [data for name, data in told if name in schemas and name != "turn" and data.get("outcome") != "started"]
        assert sorted(rows_, key=lambda row: row["seq"]) == stored["steps"] and len(stored["steps"]) == 5
        assert stored["answer"] == dict(told)["answer"] and stored["state"] == end["state"] == "answered"
        assert (end["usage"], end["basis"], end["finished_at"]) == (stored["usage"], BASIS, stored["finished_at"])
        assert (stored["question"], stored["error"]) == ("What is said of A?", None)
        drafts = [(data["call"], data["kind"], data["text"]) for name, data in every if name == "delta"]
        assert drafts[:2] == [(1, "think", "Hm."), (1, "say", "I look.")]
        assert {draft[:2] for draft in drafts[2:]} == {(2, "say")}
        assert "".join(draft[2] for draft in drafts[2:]) == stored["answer"]["text"]
        order = [name for name, _ in every]
        assert order[3:7] == ["delta", "delta", "think", "say"] and order[-3:] == ["delta", "answer", "done"]

        again = events(asked(client, session, **STREAM, **{"Idempotency-Key": "k"}))
        assert [name for name, _ in again] == ["turn", "step", "think", "say", "step", "step", "answer", "done"]
        assert again[0][1] == stored | {"steps": []} and [data for _, data in again[1:-1]] == [
            *stored["steps"], stored["answer"]
        ]  # fmt: skip
        assert begun(client, session, **{"Idempotency-Key": "k"}) == opened["turn_id"] and len(model.sent) == 2
        refused(asked(client, session, "Another?", **{"Idempotency-Key": "k"}), 409, "conflict")

        ended(client, session, begun(client, session, question="And of B?"))
        seen = client.get(f"{SESSIONS}/{session}").json()
        valid("agent", "Session", seen)
        assert seen["title"] == "What is said of A?" and seen["last_turn_at"]
        assert [turn["question"] for turn in seen["turns"]] == ["What is said of A?", "And of B?"]
        assert (seen["turns"][0]["turn_id"], seen["turns"][0]["state"]) == (opened["turn_id"], "answered")
        assert 'ig_agent_turns_answered{corpus_id="c"} 2' in client.get("/metrics").text


def test_an_answer_cites_what_its_session_was_given_and_nothing_else(url: str, session: str) -> None:  # criterion 1
    def reads(path: str, body: dict[str, Any]) -> dict[str, Any]:
        return found() if path == "search" else extract("The text.", 2)

    cites = f"So it is [chunk:1, {DOCUMENT['ref']}]."
    reads_it, told = calls(("read", {"refs": ["chunk:2"]}), say="I read."), says("Read [chunk:2].")
    with served(url, Model(reads_it, told, told, LOOK, says(cites)), answer=reads) as client:
        ended(client, session, begun(client, session, "What does chunk:2 say?"))
        answer = ended(client, session, begun(client, session))["answer"]
        assert (answer["text"], answer["grounded"], answer["removed"]) == (cites, True, 0)
        told = [(one["ref"], one["title"], one["document"], one["chunk_id"]) for one in answer["citations"]]
        title, ref = DOCUMENT["title"], DOCUMENT["ref"]
        assert told == [("chunk:1", title, ref, 1), (ref, title, ref, 2)]  # the first read, in the turn before

        other = client.post(SESSIONS, json={}, headers={"Idempotency-Key": "s"}).json()["session_id"]
        turn = ended(client, other, begun(client, other))
        assert [step.get("code") for step in turn["steps"]] == [None, "repair"] and turn["usage"]["calls"] == 2
        answer = turn["answer"]
        assert (answer["text"], answer["citations"]) == ("So it is.", [])
        assert (answer["grounded"], answer["removed"]) == (False, 2)


NOTED = calls(("read", {"refs": ["chunk:1"]}), ("notes", {
    "command": "create", "path": "findings/t.md", "title": "Rows",
    "content": "| a[^s] |", "sources": [{"id": "s", "resource": "chunk:1"}],
}), say="I write it down.")  # fmt: skip
IN_ONE = "What does chunk:1 say of A?"  # and so it may be read at once


def test_a_session_keeps_its_notes_for_the_turn_after_and_for_its_reader(url: str, session: str) -> None:
    adds = calls(("notes", {"command": "insert", "path": "findings/t.md", "content": "| b |"}))
    first = says("So:\n\n[[findings/t.md]]")
    model = Model(NOTED, first, first, adds, says("Of B nothing more."))
    path = f"{SESSIONS}/{session}/workspace"
    with served(url, model) as client, served(url, model) as second:
        assert client.get(path).json() == {"notes": []}
        turn = begun(client, session, IN_ONE)
        answer = ended(client, session, turn)["answer"]
        copy = {"path": "findings/t.md", "under": "findings/t.md", "title": "Rows", "body": "| a[chunk:1] |"}
        assert (answer["inclusions"], answer["notes"], answer["grounded"]) == ([copy], ["findings/t.md"], True)
        assert [one["ref"] for one in answer["citations"]] == ["chunk:1"]

        ended(second, session, begun(second, session, "And of B?"))  # another replica of the service
        said = model.sent[3]["messages"][1]["content"]
        assert "- [Rows](findings/t.md): Rows" in said and f"Asked: {IN_ONE}" in said
        assert "[[findings/t.md]] (Rows)" in said and "Your last calls" not in said

        told = client.get(path)
        valid("agent", "Workspace", told.json())
        table, plan = told.json()["notes"]
        assert (plan["path"], plan["type"], plan["description"]) == ("plan.md", "plan", IN_ONE)
        assert (table["body"], table["status"], table["basis"]) == ("| a[chunk:1] |\n| b |", "stable", BASIS)
        assert table["sources"] == [{"id": "s", "resource": "chunk:1", "title": DOCUMENT["title"]}]
        seen = client.get(f"{SESSIONS}/{session}").json()
        valid("agent", "Session", seen)
        assert [note["path"] for note in seen["notes"]] == ["findings/t.md", "plan.md"]
        assert client.get(f"{SESSIONS}/{session}/turns/{turn}").json()["answer"]["inclusions"] == [copy]  # as it was

        packed = client.get(path, headers={"Accept": "application/zip"})
        assert packed.headers["content-type"] == "application/zip"
        files = zipfile.ZipFile(io.BytesIO(packed.content))
        assert sorted(files.namelist()) == ["findings/t.md", "index.md", "log.md", "plan.md"]
        assert files.read("findings/t.md").decode().endswith("| a[^s] |\n| b |\n\n[^s]: chunk:1\n")
        logged = [line.split(" ")[3] for line in files.read("log.md").decode().splitlines()]
        assert logged == ["notes", "map", "notes", "read", "map"]  # the newest first

        refused(client.get(path, headers=OTHER), 404, "not_found")
        refused(client.get(path.replace(session, str(uuid.uuid4()))), 404, "not_found")
        assert client.delete(f"{SESSIONS}/{session}").status_code == 204
        refused(client.get(path), 404, "not_found")
    assert rows(url, "SELECT count(*) FROM agent.notes") == [(0,)]


def test_a_session_knows_its_own_notes_turns_and_calls_alone(url: str, session: str) -> None:
    said = map(says, (*["The first."] * 3, "The second.", "Another's."))
    model = Model(NOTED, *said, *[EMPTY] * 4, says("The fourth."))  # two at a step, two at the answer
    with served(url, model) as client:
        other = str(client.post(SESSIONS, json={}).json()["session_id"])
        asked = ((session, IN_ONE), (session, "Two?"), (other, "Else?"), (session, "Three?"), (session, "Four?"))
        told = [ended(client, of, begun(client, of, question)) for of, question in asked]
        one, _, _, _, _, another, *_, four = (sent["messages"][1]["content"] for sent in model.sent)
        assert all("Earlier in this" not in said and "findings/" not in said for said in (one, another))
        assert f"Asked: Two?\n\nAnswered: The second.\n\nAsked too:\n- Three? (failed)\n- {IN_ONE} (answered)" in four
        before = rows(url, turns.EARLIER, session, told[-1]["turn_id"], 10)  # the last answer alone is read
        assert [(row[0], bool(row[2])) for row in before] == [("Three?", False), ("Two?", True), (IN_ONE, False)]
        packed = client.get(f"{SESSIONS}/{other}/workspace", headers={"Accept": "application/zip"})
    files = zipfile.ZipFile(io.BytesIO(packed.content))
    assert sorted(files.namelist()) == ["index.md", "log.md", "plan.md"]
    assert files.read("log.md").decode().count("\n") == 1  # its card alone


def test_a_note_is_kept_with_the_step_that_wrote_it_or_not_at_all(url: str, session: str) -> None:
    drops = calls(("notes", {"command": "rename", "path": "findings/t.md", "to": "findings/u.md"}))
    with served(url, Model(NOTED, drops, EMPTY)) as client:  # the turn fails, and its notes stay
        assert ended(client, session, begun(client, session, IN_ONE))["state"] == "failed"
        assert rows(url, "SELECT path FROM agent.notes ORDER BY path") == [("findings/u.md",), ("plan.md",)]
        with connect(url) as conn:
            conn.execute("REVOKE UPDATE ON agent.notes FROM agent")
    with served(url, Model(NOTED, says("An answer."))) as client:
        turn = ended(client, session, begun(client, session, IN_ONE))
        with connect(url) as conn:
            conn.execute("GRANT UPDATE ON agent.notes TO agent")
    assert turn["state"] == "failed" and [step.get("tool") for step in turn["steps"]] == ["map", None, "read"]
    assert rows(url, "SELECT count(*) FROM agent.notes") == [(2,)]


def test_a_question_is_one_reader_s_and_holds_what_can_be_sent(url: str, session: str) -> None:
    with served(url, Model(says("An answer."))) as client:
        turn = begun(client, session)
        ended(client, session, turn)
        other = str(uuid.uuid4())
        for method, path in (
            ("POST", f"{session}/turns"),
            ("GET", f"{session}/turns/{turn}"),
            ("POST", f"{session}/turns/{turn}:cancel"),
        ):
            body = {"question": "q"} if path.endswith("turns") else None
            refused(client.request(method, f"{SESSIONS}/{path}", json=body, headers=OTHER), 404, "not_found")
        refused(client.get(f"{SESSIONS}/{session}/turns/{other}"), 404, "not_found")
        refused(client.post(f"{SESSIONS}/{session}/turns/{other}:cancel"), 404, "not_found")
        for question in ("", "a\0b", "x" * 2001):
            refused(asked(client, session, question), 400, "invalid_request")
        path, headers = f"{SESSIONS}/{session}/turns", {"Content-Type": "application/json"}
        refused(client.post(path, content='{"question": "\\ud800"}', headers=headers), 400, "invalid_request")


def rebound(url: str, **config: Any) -> None:
    """The corpus binds this `agent` profile in the place of its own, or none."""
    with connect(url, "coordinator") as conn:
        conn.execute("DELETE FROM pipeline.corpus_profiles WHERE kind = 'agent'")
    if config:
        bind(url, agent=config)


def test_what_refuses_a_turn_leaves_nothing_and_holds_no_slot(url: str, session: str) -> None:
    model, fine = Model(says("An answer.")), profile().model_dump()
    down = httpx.Response(503, json={"error": {"code": "dependency_unavailable", "message": "m", "retryable": False}})
    for routes, name in (({"routes": []}, "agent"), ({"routes": [ROUTE]}, "agent"), (down, None)):
        with served(url, model, routes, at_once=1) as client:
            error = refused(asked(client, session), 503, "dependency_unavailable")
            assert error.get("details") == (name and {"route": name})
    with served(url, model, {"routes": [ROUTE | {"context_tokens": 64_000}]}, at_once=1) as client:
        error = refused(asked(client, session), 409, "conflict")
        assert (error["details"]["rule"], error["details"]["holds"]) == (1, 64_000)
    with served(url, model, at_once=1) as client:
        rebound(url)
        assert refused(asked(client, session), 409, "conflict")["details"] == {"kind": "agent"}
        rebound(url, **fine | {"tools": ["search", "map"], "prompt": {"version": 9}})
        assert refused(asked(client, session), 409, "conflict")["details"]["keys"] == ["prompt.version", "tools"]
        rebound(url, **fine | {"context": fine["context"] | {"card_chars": 2 * LEAST - 1}})  # less than any form of it
        assert refused(asked(client, session), 409, "conflict")["details"]["keys"] == ["context.card_chars"]
        rebound(url, **fine | {"tools": ["search", "read"]})  # nothing would carry a turn into a fresh context
        assert refused(asked(client, session), 409, "conflict")["details"]["keys"] == ["tools"]
        rebound(url, **fine)
        with connect(url) as conn:  # a turn that has its place, and is not kept
            conn.execute("REVOKE UPDATE ON agent.idempotency_keys FROM agent")
            assert asked(client, session, **{"Idempotency-Key": "k"}).status_code >= 500
            conn.execute("GRANT UPDATE ON agent.idempotency_keys TO agent")
        ended(client, session, begun(client, session))
    assert rows(url, "SELECT state FROM agent.turns") == [("answered",)]


class Slow(httpx.SyncByteStream):
    """The gateway's stream of an answer, which waits before its last piece until it is let go, or is closed."""

    def __init__(self, *script: Any) -> None:
        self.model, self.go, self.closed, self.given = Model(*script), threading.Event(), threading.Event(), 0

    def __call__(self, body: dict[str, Any]) -> httpx.Response | dict[str, Any]:
        answer = self.model(body)
        self.chunks = streamed(answer)
        return answer if answer["choices"][0]["message"].get("tool_calls") else httpx.Response(200, stream=self)

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self.chunks:
            self.given += 1
            assert self.given < len(self.chunks) - 2 or self.go.wait(20)
            yield chunk

    def close(self) -> None:
        self.closed.set()


def test_a_cancel_closes_the_gateway_s_stream_at_its_next_piece_and_keeps_nothing_of_the_reply(
    url: str, session: str
) -> None:
    slow, told = Slow(LOOK, says("Alpha is said [chunk:1].", think="So.")), list[tuple[str, dict[str, Any]]]()
    with served(url, slow) as client:
        reader = threading.Thread(target=lambda: told.extend(events(asked(client, session, **STREAM))))
        reader.start()
        turn = running(client, 2)
        assert client.post(f"{SESSIONS}/{session}/turns/{turn}:cancel").json()["state"] == "cancelled"
        reader.join(20)
        assert not reader.is_alive() and not slow.closed.is_set()  # nothing has come of it since
        slow.go.set()
        assert slow.closed.wait(20) and slow.given == len(slow.chunks) - 2  # the end of the reply was not read
        stored = ended(client, session, turn)
    assert [name for name, _ in told[-2:]] == ["delta", "done"] and told[-1][1]["state"] == "cancelled"
    assert (stored["state"], stored["answer"], stored["usage"]["calls"]) == ("cancelled", None, 1)
    assert [step["kind"] for step in stored["steps"]] == ["tool", "tool"]


def test_the_exchange_with_the_model_is_written_aside_for_the_corpora_named_alone(
    url: str, session: str, tmp_path: Path
) -> None:
    model = Model(LOOK, says("Alpha, «α», is said [chunk:1]."))
    refused = {"status": 422, "error": {"code": "content_rejected", "message": "m", "retryable": False}}

    def written(turn: str) -> list[tuple[str, Any]]:
        lines = (tmp_path / f"{turn}.jsonl").read_text("utf-8").splitlines()
        return [one for line in lines for one in json.loads(line).items()]

    with served(url, lambda body: model(body) if len(model.sent) < 2 else dict(refused), debug={"c": tmp_path}) as at:
        turn = begun(at, session)
        usage = ended(at, session, turn)["usage"]
        told = written(turn)
        assert [name for name, _ in told] == ["request", "reply"] * 2
        assert [said for name, said in told if name == "request"] == model.sent
        assert sum(said["usage"]["prompt_tokens"] for _, said in told[1::2]) == usage["prompt_tokens"]
        assert told[-1][1]["choices"][0]["message"]["content"] == "Alpha, «α», is said [chunk:1]."
        turn = begun(at, session)
        assert ended(at, session, turn)["state"] == "failed"
        assert [name for name, _ in written(turn)] == ["request"]  # what was asked is there, and no reply
    with served(url, Model(LOOK, says("Alpha.")), debug={"another": tmp_path}) as at:
        ended(at, session, begun(at, session))
    assert len([*tmp_path.iterdir()]) == 2


def test_the_debug_switch_names_a_folder_and_the_corpora(tmp_path: Path) -> None:
    given = {"IG_DATABASE_URL": "u", "IG_NAVIGATION_API_URL": "n", "IG_LLM_GATEWAY_URL": "g", "IG_SERVICE_TOKEN": "t"}
    named = {"IG_AGENT_DEBUG_CORPORA": "one, two,"}
    assert load(agent.Settings, given).debug == load(agent.Settings, given | named).debug == {}
    folder = {"IG_AGENT_DEBUG": str(tmp_path)}
    assert load(agent.Settings, given | folder).debug == {}
    assert load(agent.Settings, given | folder | named).debug == {"one": tmp_path, "two": tmp_path}
    with pytest.raises(SettingsError, match="IG_AGENT_DEBUG is invalid"):
        load(agent.Settings, given | {"IG_AGENT_DEBUG": str(tmp_path / "none")})


def running(client: TestClient, calls: int) -> str:
    """The one turn that runs, once some of the reply to its call of that number was shown."""
    for _ in range(400):
        for turn, one in [*client.app.state.turns.running.items()]:  # type: ignore[attr-defined]
            if any(event.startswith("event: delta") and f'"call":{calls},' in event for event in one.events):
                return str(turn)
        time.sleep(0.05)
    raise AssertionError("nothing was shown")


def test_a_reader_that_leaves_in_the_middle_of_an_answer_finds_the_turn_whole(url: str, session: str) -> None:
    slow, keep = Slow(LOOK, says("Alpha is said [chunk:1].")), dt.timedelta(days=90)
    app = agent.create(role_url(url, "agent"), keep, gateway(slow), graph(small), 4, 120.0)
    path = f"{SESSIONS}/{session}/turns"
    with serving(app) as address, httpx.Client(base_url=address, headers=READER, timeout=20) as client:
        with client.stream("POST", path, json={"question": "What is said of A?"}, headers=STREAM) as got:
            lines = got.iter_lines()
            opened = json.loads(next(line for line in lines if line.startswith("data: ")).removeprefix("data: "))
            while not next(lines).startswith("event: delta"):
                pass
        slow.go.set()
        for _ in range(400):
            if (stored := client.get(f"{path}/{opened['turn_id']}").json())["state"] != "running":
                break
            time.sleep(0.05)
    assert (stored["state"], stored["answer"]["text"]) == ("answered", "Alpha is said [chunk:1].")
    assert [step["tool"] for step in stored["steps"]] == ["map", "search"]


class Held:
    """A model that waits in its first call until it is let go."""

    def __init__(self, *script: Any) -> None:
        self.inside, self.go, self.model = threading.Event(), threading.Event(), Model(*script)

    def __call__(self, body: dict[str, Any]) -> dict[str, Any]:
        self.inside.set()
        assert self.go.wait(20)
        return self.model(body)


def test_a_session_runs_one_turn_and_the_service_as_many_as_it_allows(url: str, session: str) -> None:
    held = Held(says("An answer."))
    with served(url, held, at_once=1) as client:
        turn = begun(client, session)
        assert held.inside.wait(20)
        assert refused(asked(client, session), 409, "conflict")["details"] == {"turn_id": turn}
        second = client.post(SESSIONS).json()["session_id"]
        assert refused(asked(client, second), 429, "rate_limited")["retryable"]
        assert client.get(f"{SESSIONS}/{second}").json()["turns"] == []
        held.go.set()
        assert ended(client, session, turn)["state"] == "answered"


def test_readers_of_streams_hold_no_connection_of_the_database(
    url: str, session: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "POOL_SIZE", 2)
    held, key, told = Held(says("An answer.")), {"Idempotency-Key": "k"}, list[str]()
    with served(url, held) as client:
        turn = begun(client, session, **key)
        assert held.inside.wait(20)
        read = lambda: told.append(events(asked(client, session, **STREAM, **key))[-1][0])  # noqa: E731
        readers = [threading.Thread(target=read) for _ in range(4)]
        for reader in readers:
            reader.start()
        time.sleep(0.5)
        assert client.get(f"{SESSIONS}/{session}/turns/{turn}").json()["state"] == "running"
        held.go.set()
        assert ended(client, session, turn)["state"] == "answered"
        for reader in readers:
            reader.join(20)
    assert told == ["done"] * 4


def test_a_gateway_that_is_slow_with_its_routes_holds_no_connection_either(
    url: str, session: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent, "POOL_SIZE", 1)
    inside, go = threading.Event(), threading.Event()
    with served(url, Model(says("An answer.")), lambda: (inside.set(), go.wait(20))) as client:
        told: list[str] = []
        reader = threading.Thread(target=lambda: told.append(begun(client, session)))
        reader.start()
        assert inside.wait(20) and client.get(f"{SESSIONS}/{session}").json()["turns"] == []
        go.set()
        reader.join(20)
        assert ended(client, session, told[0])["state"] == "answered"


def test_a_repeated_key_joins_the_turn_as_it_runs(url: str, session: str) -> None:
    held, key, told = Held(LOOK, says("An answer.")), {"Idempotency-Key": "k"}, list[tuple[str, dict[str, Any]]]()
    with served(url, held) as client:
        begun(client, session, **key)
        assert held.inside.wait(20)
        reader = threading.Thread(target=lambda: told.extend(events(asked(client, session, **STREAM, **key))))
        reader.start()
        held.go.set()
        reader.join(20)
    assert [(name, data.get("outcome")) for name, data in told[1:3]] == [("step", "started"), ("step", "ok")]


def test_a_cancelled_turn_stops_before_its_next_call_and_keeps_its_steps(url: str, session: str) -> None:
    held = Held(LOOK, says("An answer."))
    with served(url, held) as client:
        turn = begun(client, session)
        assert held.inside.wait(20)
        state = client.post(f"{SESSIONS}/{session}/turns/{turn}:cancel")
        valid("agent", "TurnState", state.json())
        assert (state.status_code, state.json()["state"]) == (202, "cancelled")
        held.go.set()
    assert len(held.model.sent) == 1
    with served(url, held.model) as client:
        stored = ended(client, session, turn)
        assert (stored["state"], stored["answer"], stored["error"]) == ("cancelled", None, None)
        assert [step["tool"] for step in stored["steps"]] == ["map"]  # what was there before the call
        assert client.post(f"{SESSIONS}/{session}/turns/{turn}:cancel").json()["state"] == "cancelled"  # as it is
        done = ended(client, session, begun(client, session))
        cancelled = client.post(f"{SESSIONS}/{session}/turns/{done['turn_id']}:cancel")
        assert cancelled.json()["state"] == "answered"


def test_a_cancelled_turn_does_not_go_on_asking_a_gateway_that_refused_it(url: str, session: str) -> None:
    refusals, seen = list[dict[str, Any]](), threading.Event()

    def busy(body: dict[str, Any]) -> dict[str, Any]:
        refusals.append(body)
        seen.set()
        return {"status": 429, "error": {"code": "rate_limited", "message": "m", "retryable": True}}

    with served(url, busy, at_once=1) as client:
        turn = begun(client, session)
        assert seen.wait(20)
        client.post(f"{SESSIONS}/{session}/turns/{turn}:cancel")
        before = len(refusals)
    assert len(refusals) <= before + 1 and ended_state(url, turn) == "cancelled"  # one may have been on its way


def test_the_reader_of_a_stream_is_told_of_a_cancel_and_of_a_deleted_session_at_once(url: str, session: str) -> None:
    held = Held(says("An answer."))
    with served(url, held) as client:
        for end, last in ((":cancel", ("done", "cancelled")), (None, ("error", "not_found"))):
            held.go.clear()
            held.inside.clear()
            told: list[tuple[str, dict[str, Any]]] = []
            reader = threading.Thread(target=lambda told=told: told.extend(events(asked(client, session, **STREAM))))
            reader.start()
            assert held.inside.wait(20)
            [(turn,)] = rows(url, "SELECT turn_id FROM agent.turns WHERE state = 'running'")
            if end:
                assert client.post(f"{SESSIONS}/{session}/turns/{turn}{end}").status_code == 202
            else:
                assert client.delete(f"{SESSIONS}/{session}").status_code == 204
            reader.join(20)  # the call in flight has not returned
            assert not reader.is_alive()
            held.go.set()
            name, data = told[-1]
            assert (name, data["state"] if name == "done" else data["error"]["code"]) == last


def test_a_session_is_deleted_while_its_turn_waits_to_write_a_note(url: str, session: str) -> None:
    held = Held(NOTED, says("An answer."))
    with served(url, held) as client:
        begun(client, session)
        assert held.inside.wait(20)
        with connect(url) as conn, conn.transaction():
            conn.execute(
                "SELECT FROM agent.sessions WHERE session_id = %s FOR UPDATE", (session,)
            )  # a deletion's first
            held.go.set()
            for _ in range(200):
                if rows(url, "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'") == [(1,)]:
                    break
                time.sleep(0.05)
            time.sleep(1.5)  # past the server's check of the one who waits, so that a cycle would end the deletion
            conn.execute("DELETE FROM agent.sessions WHERE session_id = %s", (session,))
    assert rows(url, "SELECT count(*) FROM agent.turns") == [(0,)]


def test_a_deleted_session_lets_go_its_own_readers_alone(url: str, session: str) -> None:
    held = Held(says("An answer."))
    with served(url, held) as client:
        other = client.post(SESSIONS).json()["session_id"]
        told: list[tuple[str, dict[str, Any]]] = []
        reader = threading.Thread(target=lambda: told.extend(events(asked(client, session, **STREAM))))
        reader.start()
        assert held.inside.wait(20)
        begun(client, other)
        assert client.delete(f"{SESSIONS}/{other}").status_code == 204
        reader.join(0.5)
        assert reader.is_alive()
        held.go.set()
        reader.join(20)
    assert [name for name, _ in told[-2:]] == ["answer", "done"]


@pytest.mark.parametrize(
    ("script", "code", "reason", "retryable"),
    [
        ([{"status": 401, "error": {"code": "unauthenticated", "message": "m", "retryable": False}}],
         "internal_error", None, False),  # the service's own token, and nothing of the reader's
        ([LOOK, *[EMPTY] * 5], "upstream_error", {"reason": "no_answer"}, True),
        ([LOOK, {"status": 422, "error": {"code": "content_rejected", "message": "m", "retryable": False}}],
         "content_rejected", None, False),
        ([LOOK, {"choices": [{"finish_reason": "stop"}], "usage": {"prompt_tokens": 1}}], "internal_error", None, True),
    ],
)  # fmt: skip
def test_a_failed_turn_says_why_and_keeps_its_steps(
    url: str, session: str, script: list[Any], code: str, reason: Any, retryable: bool
) -> None:
    model = Model(*(one for one in script if "message" in one))
    replies = iter(script)

    def chat(body: dict[str, Any]) -> dict[str, Any]:
        reply = next(replies)
        return model(body) if "message" in reply else dict(reply)

    with served(url, chat) as client:
        name, data = events(asked(client, session, **STREAM))[-1]
        [turn] = client.get(f"{SESSIONS}/{session}").json()["turns"]
        stored = ended(client, session, turn["turn_id"])
    assert name == "error" and data["error"] == stored["error"]
    error = data["error"]
    assert (error["code"], error.get("details"), error["retryable"]) == (code, reason, retryable)
    tools = [step["tool"] for step in stored["steps"] if step["kind"] == "tool"]
    assert stored["state"] == "failed" and tools == ["map", *(["search"] if LOOK in script else [])]


def test_a_turn_that_the_database_does_not_keep_fails_and_its_words_reach_no_log(
    url: str, session: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuses(*_: Any) -> None:
        raise psycopg.DataError("invalid input: a word of the corpus")

    monkeypatch.setattr(turns.Kept, "put", refuses)
    with served(url, Model(LOOK)) as client:
        name, data = events(asked(client, session, **STREAM))[-1]
        assert (name, data["error"]["code"], data["error"]["retryable"]) == ("error", "internal_error", True)
        monkeypatch.setattr(turns.Kept, "failed", refuses)  # nor that it failed
        name, data = events(asked(client, session, **STREAM))[-1]
        assert name == "error" and "was not kept" in data["error"]["message"]
    assert caplog.text.count("DataError") == 3 and "a word of the corpus" not in caplog.text


def test_a_gateway_out_of_reach_for_the_turn_s_time_ends_it_and_it_may_be_asked_again(
    url: str, session: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(loop, "LATE", 0.0)
    fine = profile().model_dump()
    rebound(url, **fine | {"budget": fine["budget"] | {"seconds": 1}})
    down = {"status": 503, "error": {"code": "dependency_unavailable", "message": "m", "retryable": True}}
    with served(url, lambda body: dict(down)) as client:
        error = ended(client, session, begun(client, session))["error"]
    assert (error["code"], error["retryable"]) == ("dependency_unavailable", True)


def test_an_answer_is_kept_where_the_gateway_refuses_its_repair(url: str, session: str) -> None:
    refused = {"status": 422, "error": {"code": "content_rejected", "message": "m", "retryable": False}}
    model = Model(LOOK, says("A is so [chunk:1], and B [chunk:77]."))
    with served(url, lambda body: dict(refused) if len(model.sent) == 2 else model(body)) as client:
        turn = ended(client, session, begun(client, session))
    answer = turn["answer"]
    assert (turn["state"], answer["grounded"], answer["removed"]) == ("answered", False, 1)
    assert answer["text"] == "A is so [chunk:1], and B."


# The lease.


def test_a_step_that_waits_longer_than_the_lease_is_not_taken_for_dead(url: str, session: str) -> None:
    def slow(body: dict[str, Any]) -> dict[str, Any]:
        time.sleep(1.5)
        return Model(says("An answer."))(body)

    with served(url, slow, lease=0.5) as client:
        turn = begun(client, session)
        time.sleep(1.0)
        assert client.get(f"{SESSIONS}/{session}").json()["turns"][0]["state"] == "running"
        assert ended(client, session, turn)["state"] == "answered"


def test_a_turn_far_past_its_time_loses_its_lease(url: str, session: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(turns, "CALLS_AFTER", -10)  # as if all of its time had passed
    held, told = Held(LOOK, says("An answer.")), list[tuple[str, dict[str, Any]]]()
    with served(url, held, lease=3) as client:  # long enough for the turn to come to its first call
        reader = threading.Thread(target=lambda: told.extend(events(asked(client, session, **STREAM))))
        reader.start()
        assert held.inside.wait(20)
        reader.join(20)  # its thread has not returned
        assert told[-1][0] == "error" and told[-1][1]["error"]["details"] == {"reason": "interrupted"}
        stored = ended(client, session, told[0][1]["turn_id"])
        assert (stored["state"], stored["error"]["details"]) == ("failed", {"reason": "interrupted"})
        held.go.set()
    assert rows(url, "SELECT seq FROM agent.steps") == [(0,)] and len(held.model.sent) == 1  # and writes no more


def test_a_turn_whose_process_stopped_is_ended_by_the_next_request_on_its_session(url: str, session: str) -> None:
    query = (
        "INSERT INTO agent.turns (session_id, question, agent_profile, usage, correlation_id, running_until)"
        " SELECT %s, 'q', profile_id, %s::jsonb, gen_random_uuid(), now() + %s FROM pipeline_api.corpus_profiles_v1"
        " WHERE kind = 'agent' RETURNING turn_id"
    )

    def left(until: str) -> str:
        with connect(url, "agent") as conn:
            values = (session, Usage().model_dump_json(), dt.timedelta(seconds=float(until)))
            return str(conn.execute(query, values).fetchone()[0])  # type: ignore[index]

    with served(url, Model(says("An answer."))) as client:
        for read in (f"{SESSIONS}/{session}", None):
            turn = left("-1")
            if read:
                assert client.get(read).json()["turns"][-1]["state"] == "failed"
            stored = ended(client, session, turn)
            assert stored["error"]["code"] == "internal_error" and stored["error"]["retryable"]
            assert stored["error"]["details"] == {"reason": "interrupted"} and stored["finished_at"]
        left("-1")
        assert ended(client, session, begun(client, session))["state"] == "answered"
        alive = left("60")  # another process runs it: it is waited for, and told of to the end
        told: list[tuple[str, dict[str, Any]]] = []
        key = {"Idempotency-Key": "k"}
        with connect(url, "agent") as conn:
            conn.execute(
                "INSERT INTO agent.idempotency_keys (key, fingerprint, response) VALUES ('k', %s, %s::jsonb)",
                (fingerprint(session), json.dumps({"turn_id": alive})),
            )
        reader = threading.Thread(target=lambda: told.extend(events(asked(client, session, **STREAM, **key))))
        reader.start()
        with connect(url, "agent") as conn:
            step = {"seq": 1, "call": 1, "kind": "say", "at": "2026-01-01T00:00:00Z", "text": "second"}
            conn.execute("INSERT INTO agent.steps VALUES (%s, 1, %s::jsonb)", (alive, json.dumps(step)))
            kept = lambda: client.app.state.turns._stored(uuid.UUID(session), uuid.UUID(alive))  # type: ignore[attr-defined]  # noqa: E731
            assert kept() == (False, [])  # the row before it has not ended
            conn.execute(
                "INSERT INTO agent.steps VALUES (%s, 0, %s::jsonb)",
                (alive, json.dumps(step | {"seq": 0, "text": "first"})),
            )
            over, so_far = kept()
            assert not over and len(so_far) == 2
            conn.execute(
                "UPDATE agent.turns SET state = 'answered', finished_at = now(), answer = %s::jsonb WHERE turn_id = %s",
                (json.dumps(answer("Done.")), alive),
            )
        reader.join(20)
        assert [name for name, _ in told] == ["turn", "say", "say", "answer", "done"]
        assert [data["text"] for _, data in told[1:4]] == ["first", "second", "Done."]


def answer(text: str) -> dict[str, Any]:
    empty: dict[str, Any] = {"citations": [], "inclusions": [], "notes": [], "removed": 0}
    return {"text": text, "grounded": True, "partial": False} | empty


def fingerprint(session: str) -> str:
    asked_ = {"ask_question": ["c", session], "question": "What is said of A?"}
    return hashlib.sha256(json.dumps(["reader-1", asked_], sort_keys=True, default=str).encode()).hexdigest()


def test_a_quiet_stream_says_a_comment(url: str, session: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(turns.http, "QUIET", 0.2)

    def slow(body: dict[str, Any]) -> dict[str, Any]:
        time.sleep(1.0)
        return Model(says("An answer."))(body)

    with served(url, slow) as client:
        said = asked(client, session, **STREAM).text
    assert 2 <= said.count("\n\n:\n\n") + said.count(":\n\n:\n\n") <= 6


def test_a_turn_reaches_no_address_but_the_database_s_navigation_s_and_the_gateway_s(
    url: str, session: str, monkeypatch: pytest.MonkeyPatch
) -> None:  # criterion 7: navigation and the gateway are answered in the process, so any other connection is seen
    tried: list[Any] = []
    connect_, resolve = socket.socket.connect, socket.getaddrinfo
    monkeypatch.setattr(socket.socket, "connect", lambda s, address: (tried.append(address), connect_(s, address))[1])
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: (tried.append(host), resolve(host, *a, **k))[1])
    with served(url, Model(LOOK, calls(("read", {"refs": ["chunk:1"]})), says("An answer."))) as client:
        assert ended(client, session, begun(client, session))["state"] == "answered"
    hosts = {one[0] if isinstance(one, tuple) else one for one in tried}
    assert hosts <= {"127.0.0.1", "::1", "localhost"}  # the database's
