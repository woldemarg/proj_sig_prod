"""Inner gate 1 of the agent on the Compose project (plan A5.5; the rules: docs/reports/agent-service.md), run on the
host once the first run's walk has loaded its corpus, whose agent's model is the gateway's stub:

    uv run --no-project --with httpx python tools/compose/first_run.py
    uv run --no-project --with httpx python tools/compose/agent.py

- The administrator binds the corpus to the service's profile for the largest window, beside its other profiles.
- A reader opens a session, asks, and reads the turn's stream to its end: the turn is answered, it opens with the top of
  the map, the model's first call finds passages, and every call that began has ended.
- Its answer cites a passage that a search gave it, and nothing was taken out of it.
- Its answer comes in pieces before it is given whole. It is the draft: that cites the one passage that the model read,
  so after the check of what it leaves out, a call too, nothing is written again.
- The turn read again holds the rows, the answer and the usage of the stream.
- The same key gives the same turn and its events again.
- A second question's turn is cancelled while it runs, and has no answer.
- The session lists both; deleted, it is not found.
- Each of the two baselines that the agent is held against answers the same question in the agent's container.

`IG_AGENT_CORPUS` names another corpus, whose map is served. A failed check exits non-zero.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from typing import Any

import first_run
import httpx
from first_run import API, ROOT, TOKENS

CORPUS = os.environ.get("IG_AGENT_CORPUS", first_run.CORPUS)
PROFILES = ROOT / "services" / "agent" / "src" / "ig_agent" / "profiles.json"
PROFILE, QUESTION = "window-200k", "What do the documents say, and where?"
ROWS = ("think", "say", "step", "mark")
CANCELS = 10  # questions asked at most until a cancel finds its turn running: the stub answers within a second


def call(role: str, method: str, path: str, status: int = 200, **kwargs: Any) -> Any:
    headers = {"Authorization": f"Bearer {TOKENS[role]}"} | kwargs.pop("headers", {})
    answer = httpx.request(method, f"{API}{path}", headers=headers, timeout=130, **kwargs)
    assert answer.status_code == status, (method, path, answer.status_code, answer.text)
    stream = answer.headers.get("content-type", "").startswith("text/event-stream")
    return answer.text if stream or not answer.content else answer.json()


def bound() -> None:
    [record] = [one for one in call("reader", "GET", "/corpora")["items"] if one["corpus_id"] == CORPUS]
    [offered] = [one for one in json.loads(PROFILES.read_text(encoding="utf-8")) if one["name"] == PROFILE]
    profile = call("admin", "POST", "/profiles", 201, json=offered)["profile_id"]  # the one that the service registered
    profiles = record["profiles"] | {"agent": profile}
    call("admin", "PUT", f"/corpora/{CORPUS}", json={"title": record["title"], "profiles": profiles})


def told(stream: str) -> list[tuple[str, dict[str, Any]]]:
    """The events of a stream, each its name and its data."""
    blocks = [block.split("\n") for block in stream.split("\n\n") if block.startswith("event: ")]
    return [(name.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for name, data in blocks]


def retrieved() -> None:
    """The baselines (`ig_agent.baseline`), run as the gate runs them: the stub cites nothing where it has no tools."""
    steps = {"first": ["search"], "second": ["find_nodes", "search"]}
    command = [*first_run.COMPOSE, "exec", "-T", "agent", "python", "-m", "ig_agent.baseline", CORPUS]
    for name, tools in steps.items():
        line = json.dumps({"question": QUESTION, "second": name == "second"})
        done = subprocess.run(command, input=line, stdout=subprocess.PIPE, encoding="utf-8", check=True)
        turn = json.loads(done.stdout)
        called = [step["tool"] for step in turn["steps"]]
        assert called[: len(tools)] == tools and {*called[len(tools) :]} == {"read"}, called
        assert (turn["state"], turn["usage"]["calls"]) == ("answered", 1) and turn["answer"]["text"], turn
    print("answered by both baselines")


def main() -> int:
    bound()
    sessions = f"/corpora/{CORPUS}/agent/sessions"
    session = f"{sessions}/{call('reader', 'POST', sessions, 201)['session_id']}"
    asked: dict[str, Any] = {"json": {"question": QUESTION}, "headers": {"Idempotency-Key": str(uuid.uuid4())}}
    asked["headers"]["Accept"] = "text/event-stream"
    started = time.monotonic()
    every = told(call("reader", "POST", f"{session}/turns", **asked))
    took = time.monotonic() - started
    events = [(name, data) for name, data in every if name != "delta"]
    names = [name for name, _ in events]
    assert names[0] == "turn" and names[-2:] == ["answer", "done"] and set(names[1:-2]) <= set(ROWS), names
    turn = f"{session}/turns/{events[0][1]['turn_id']}"
    stored = call("reader", "GET", turn)
    rows = [data for name, data in events if name in ROWS and data.get("outcome") != "started"]
    begun = [data["seq"] for name, data in events if data.get("outcome") == "started"]
    calls = [row for row in stored["steps"] if row["kind"] == "tool"]
    assert sorted(rows, key=lambda row: row["seq"]) == stored["steps"], "the stream's rows are not the stored ones"
    assert sorted(begun) == [row["seq"] for row in calls], calls
    for row, tool, counted in zip(calls, ("map", "search"), ("nodes", "results"), strict=False):
        assert (row["tool"], row["outcome"]) == (tool, "ok") and row["counts"][counted] > 0 and row["refs"], row
    assert (stored["state"], stored["answer"]) == ("answered", events[-2][1]) and stored["answer"]["text"], stored
    assert (stored["usage"], stored["basis"]) == (events[-1][1]["usage"], events[-1][1]["basis"]), stored
    given = {ref["ref"]: ref for row in calls for ref in row["refs"]}
    [cited] = stored["answer"]["citations"]
    assert stored["answer"]["grounded"] and stored["answer"]["removed"] == 0, stored["answer"]
    assert given[cited["ref"]]["read"] and cited["ref"] == f"chunk:{cited['chunk_id']}" and cited["title"], cited
    model = stored["usage"]["calls"]
    said = dict[int, list[str]]()  # the pieces of what each call wrote
    for data in (data for name, data in every if name == "delta" and data["kind"] == "say"):
        said.setdefault(data["call"], []).append(data["text"])
    [draft] = [number for number, pieces in said.items() if "".join(pieces) == stored["answer"]["text"]]
    assert len(said[draft]) > 1 and draft == max(said) < model, (model, said)
    print(f"answered in {took:.1f} s: {model} model calls, {len(rows)} rows, {len(calls)} of them tool calls")
    print("calls: " + ", ".join(f"{row['tool']} {(row['error'] or {'code': 'ok'})['code']}" for row in calls))

    again = told(call("reader", "POST", f"{session}/turns", **asked))
    assert again[0][1]["turn_id"] == stored["turn_id"] and [data for _, data in again[1:-2]] == stored["steps"], again

    state, attempts = "", 0
    while state != "cancelled":
        attempts += 1
        assert attempts <= CANCELS, "no cancel found its turn running"
        second = call("reader", "POST", f"{session}/turns", 202, json={"question": QUESTION})["turn_id"]
        state = call("reader", "POST", f"{session}/turns/{second}:cancel", 202)["state"]
    ended = call("reader", "GET", f"{session}/turns/{second}")
    assert (ended["state"], ended["answer"], ended["error"]) == ("cancelled", None, None), ended
    print(f"cancelled at attempt {attempts}, with {ended['usage']['calls']} model calls made")

    listed = call("reader", "GET", session)["turns"]
    assert len(listed) == attempts + 1 and listed[0]["state"] == "answered", listed
    call("reader", "DELETE", session, 204)
    call("reader", "GET", session, 404)
    call("reader", "GET", turn, 404)
    print("the session is deleted, and its turns with it")
    retrieved()
    return 0


if __name__ == "__main__":
    sys.exit(main())
