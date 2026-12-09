"""The summary endpoint (06 §6.1; plan WP8.5, decision 25), served on a loopback port, against a gateway that answers
as its contract says: each state's answer in JSON and as a stream, navigation's service token, a corpus without a
summary profile, the events' order, a repaired or a failed generation, a waiting stream, a reader that leaves, a node
that is not `active` (06 §10 criterion 3), and the gateway out of reach."""

import contextlib
import datetime as dt
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from descriptiontest import (
    ANSWER,
    BODY,
    COOLDOWN,
    JSON,
    LEASE,
    TOKEN,
    Chat,
    parsed,
    ready,
    row,
    serving,
    settled,
    shape,
)
from ig_common import gateway
from ig_description import __main__ as description
from ig_description import api
from pgtest import connect, needs_database, role_url
from psycopg.types.json import Jsonb

STREAM = JSON | {"Accept": "text/event-stream"}
REJECTED = httpx.Response(422, json={"error": {"code": "content_rejected", "message": "declined", "retryable": False}})
FAILED = {"code": "content_rejected", "message": "the answer failed validation twice", "retryable": False}
PLANT = """
INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, basis, summary_profile, generated_at,
                                   error, generating_until)
VALUES ('c', %(node)s, %(state)s, %(title)s, %(text)s, '[]', %(basis)s, %(profile)s,
        CASE WHEN %(text)s::text IS NULL THEN NULL ELSE clock_timestamp() END, %(error)s, clock_timestamp() + %(until)s)
"""


def plant(
    url: str,
    node: str,
    state: str,
    profile: str,
    text: bool = True,
    error: dict[str, Any] | None = None,
    until: dt.timedelta | None = None,
) -> None:
    """A summary row of `node` in `state` under `profile`, with the earlier text `Old` unless `text` is false."""
    given = {"node": node, "state": state, "profile": profile, "until": until, "error": Jsonb(error) if error else None}
    given |= {"title": "Old", "text": "The earlier text."} if text else {"title": None, "text": None}
    with connect(url, "description") as conn:
        conn.execute(PLANT, given | {"basis": Jsonb({"epoch": 1}) if text else None})


@contextlib.contextmanager
def opened(
    url: str, answer: Callable[[httpx.Request], httpx.Response], cooldown: dt.timedelta = COOLDOWN, **given: Any
) -> Iterator[httpx.Client]:
    """The description API served with a gateway that answers by `answer`: a client of it."""
    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(answer))
    lease = given.get("lease", LEASE)
    generator = api.Generator(role_url(url, "description"), client, 5.0, lease, cooldown, TOKEN.encode())
    app = description.create(role_url(url, "description"), generator)
    with serving(app) as address, httpx.Client(base_url=address, timeout=30) as caller:
        yield caller


def path(node: str) -> str:
    return f"/v1/corpora/c/nodes/{node}/summary"


GENERATED = ["summary", "delta", "summary", "done"]  # a stream that opens with the earlier text
FIRST = ["meta", "delta", "summary", "done"]  # one that opens without text
HELD = ["summary", "done"]  # the text the row holds, and no generation
# case: the row planted (state, its text, another profile than the bound one), `refresh`, the API's settings; the JSON
# answer (status, state, the summary's title); the stream's events; whether a generation runs
CASES: dict[str, tuple[Any, ...]] = {
    "absent": (None, False, {}, (202, "generating", None), FIRST, True),
    "fresh": (("fresh", True, False), False, {}, (200, "fresh", "Old"), HELD, False),
    "fresh with refresh": (("fresh", True, False), True, {}, (200, "fresh", "Old"), GENERATED, True),
    "stale": (("stale", True, False), False, {}, (200, "stale", "Old"), GENERATED, True),
    "fresh of another profile": (("fresh", True, True), False, {}, (200, "stale", "Old"), GENERATED, True),
    "stale without text": (("stale", False, False), False, {}, (202, "generating", None), FIRST, True),
    "failed after its cool-down": (
        ("failed", True, False), False, {"cooldown": dt.timedelta(0)}, (200, "generating", "Old"), GENERATED, True
    ),
    "failed within its cool-down": (("failed", True, False), False, {}, (200, "failed", "Old"), HELD, False),
    "failed, no text": (("failed", False, False), False, {}, (422, None, None), ["meta", "error"], False),
}  # fmt: skip


@needs_database
@pytest.mark.parametrize("stream", [False, True], ids=["json", "stream"])
@pytest.mark.parametrize("case", CASES)
def test_each_state_answers_as_06_6_1_says_and_every_generation_closes_with_its_stored_summary(
    url: str, growth: str, case: str, stream: bool
) -> None:
    planted, refresh, given, answer, events, generates = CASES[case]
    node, profile = ready(url)
    assert profile is not None
    if planted is not None:
        state, text, other = planted
        plant(url, node, state, "summary:other@0" if other else profile, text, FAILED if state == "failed" else None)
    chat = Chat((ANSWER, "stop"))
    with opened(url, chat, **given) as caller:
        got = caller.post(path(node), headers=STREAM if stream else JSON, json={"refresh": refresh})
        stored = settled(url, node)
    assert got.status_code == (200 if stream else answer[0])
    if stream:
        found = parsed(got.text)
        assert shape(found) == events
        if found[0][0] == "summary":  # the text the stream opens with, under the state the JSON answer gives
            assert (found[0][1]["title"], found[0][1]["state"]) == ("Old", answer[1])
        if generates:
            closing = found[-2][1]
            assert (closing["title"], closing["text"], closing["state"]) == ("One subject", BODY.strip(), "fresh")
            assert "".join(data["text"] for name, data in found if name == "delta") == BODY
    elif answer[0] == 422:
        error = got.json()["error"]
        assert (error["code"], error["retryable"]) == ("content_rejected", False)
        assert error["details"]["passport"]["basis"]["epoch"] == 1
    else:
        body = got.json()
        assert (body["state"], (body["summary"] or {}).get("title")) == answer[1:]
        assert body["passport"]["basis"]["epoch"] == 1 and body["node_ref"] == node
    assert [body.get("stream", False) for body in chat.bodies] == [stream] * int(generates)  # JSON asks whole
    kept = None if planted is None else (planted[0], "Old" if planted[1] else None)
    assert (stored["state"], stored["title"]) == (("fresh", "One subject") if generates else kept)


@needs_database
def test_a_call_without_navigation_s_token_or_name_is_refused(url: str, growth: str) -> None:
    node, _ = ready(url)
    with opened(url, Chat()) as caller:
        for headers, code in [
            ({"X-Caller": "navigation"}, "unauthenticated"),
            ({"Authorization": "Bearer wrong", "X-Caller": "navigation"}, "unauthenticated"),
            ({"Authorization": f"Bearer {TOKEN}"}, "invalid_request"),
            ({"Authorization": f"Bearer {TOKEN}", "X-Caller": "ingestion"}, "invalid_request"),
        ]:
            assert caller.post(path(node), headers=headers).json()["error"]["code"] == code
        assert caller.post(path("chunk:1"), headers=JSON).json()["error"]["code"] == "invalid_request"
    with serving(description.create(role_url(url, "description"))) as address:  # no token configured
        assert httpx.post(address + path(node), headers=JSON).json()["error"]["code"] == "unauthenticated"
        assert httpx.post(address + path(node), headers={"X-Caller": "navigation"}).status_code == 401
    assert row_count(url) == 0


@needs_database
def test_a_stored_error_is_answered_by_its_code_and_an_unlisted_code_as_upstream_error(url: str, growth: str) -> None:
    node, profile = ready(url)
    assert profile is not None
    with opened(url, Chat()) as caller:
        answers = []
        for code in ("rate_limited", "unlisted"):
            with connect(url, "description") as conn:
                conn.execute("DELETE FROM description.summaries")
            plant(url, node, "failed", profile, text=False, error={"code": code, "message": "m", "retryable": True})
            answers.append(caller.post(path(node), headers=JSON))
    assert [(a.status_code, a.json()["error"]["code"]) for a in answers] == [
        (429, "rate_limited"),
        (502, "upstream_error"),
    ]


def row_count(url: str) -> int:
    with connect(url) as conn:
        [(count,)] = conn.execute("SELECT count(*) FROM description.summaries").fetchall()
    return int(count)


@needs_database
def test_a_corpus_without_a_summary_profile_is_conflict_for_a_node_to_generate_and_answers_a_held_summary(
    url: str, growth: str
) -> None:
    node, profile = ready(url, None)
    assert profile is None
    with opened(url, Chat()) as caller:
        assert caller.post(path(node), headers=JSON).json()["error"]["code"] == "conflict"
        plant(url, node, "stale", "summary:other@0")
        held = caller.post(path(node), headers=STREAM)
    assert shape(parsed(held.text)) == ["summary", "done"] and parsed(held.text)[0][1]["state"] == "stale"


@needs_database
@pytest.mark.parametrize(
    ("answers", "events", "state"),
    [
        ([("Not a summary.", "stop"), (ANSWER, "stop")], ["meta", "delta", "summary", "done"], "fresh"),
        ([("Not a summary.", "stop"), ("Still not.", "stop")], ["meta", "delta", "error"], "failed"),
    ],
    ids=["repaired", "failed twice"],
)
def test_after_a_failed_validation_the_reader_holds_the_repaired_text_or_none(
    url: str, growth: str, answers: list[tuple[str, str]], events: list[str], state: str
) -> None:
    node, _ = ready(url)
    with opened(url, Chat(*answers)) as caller:
        found = parsed(caller.post(path(node), headers=STREAM).text)
    assert shape(found) == events and settled(url, node)["state"] == state
    if state == "fresh":
        assert found[-2][1]["text"] == BODY.strip()
    else:
        assert found[-1][1]["error"]["code"] == "content_rejected" and row(url, node)["text"] is None


@needs_database
def test_after_a_failed_regeneration_of_a_stale_summary_the_row_and_the_reader_keep_the_stale_text(
    url: str, growth: str
) -> None:
    node, profile = ready(url)
    assert profile is not None
    plant(url, node, "stale", profile)
    with opened(url, Chat(REJECTED, REJECTED)) as caller:
        found = parsed(caller.post(path(node), headers=STREAM).text)
        stored = settled(url, node)
        again = caller.post(path(node), headers=JSON).json()
    assert shape(found) == ["summary", "error"]
    assert (found[0][1]["text"], found[1][1]["error"]["code"]) == ("The earlier text.", "content_rejected")
    assert (stored["state"], stored["text"]) == ("failed", "The earlier text.")
    assert (again["state"], again["summary"]["text"]) == ("failed", "The earlier text.")


OUTCOMES = {
    "fresh": (
        "UPDATE description.summaries SET state = 'fresh', title = 'New', text = 'The new text.', links = '[]',"
        " basis = '{\"epoch\": 1}', generated_at = clock_timestamp(), generating_until = NULL",
        ["meta", "summary", "done"],
    ),
    "failed": (
        "UPDATE description.summaries SET state = 'failed', generating_until = NULL,"
        ' error = \'{"code": "upstream_error", "message": "the provider failed", "retryable": true}\'',
        ["meta", "error"],
    ),
    "closed": ("UPDATE description.summaries SET state = 'closed', generating_until = NULL", ["meta", "error"]),
    "expired": (None, ["meta", "error"]),
}


@needs_database
@pytest.mark.parametrize("outcome", OUTCOMES)
def test_a_waiting_stream_ends_as_soon_as_the_row_leaves_generating(url: str, growth: str, outcome: str) -> None:
    node, profile = ready(url)
    assert profile is not None
    plant(url, node, "generating", profile, text=False, until=dt.timedelta(seconds=3))
    statement, events = OUTCOMES[outcome]

    def finish() -> None:
        time.sleep(1)
        with connect(url, "description") as conn:
            conn.execute(statement)

    if statement is not None:
        threading.Thread(target=finish).start()
    with opened(url, Chat()) as caller:
        assert caller.post(path(node), headers=JSON).status_code == 202
        started = time.monotonic()
        found = parsed(caller.post(path(node), headers=STREAM).text)
        took = time.monotonic() - started
    assert shape(found) == events
    assert took < (3 if statement is None else 1) + api.POLL + 0.5  # the stream ends at the next read
    if events[-1] == "error":
        code = {"failed": "upstream_error", "closed": "not_found", "expired": "upstream_timeout"}[outcome]
        assert found[-1][1]["error"]["code"] == code


class Slow:
    """A gateway whose streamed answer comes a chunk every 0.2 s: the requests it got in `heard`."""

    def __init__(self) -> None:
        self.chat = Chat((ANSWER, "stop"))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = self.chat(request)
        blocks = [block + b"\n\n" for block in answer.content.split(b"\n\n") if block]

        def slowly() -> Iterator[bytes]:
            for block in blocks:
                time.sleep(0.2)
                yield block

        return httpx.Response(200, content=slowly(), headers={"Content-Type": "text/event-stream"})


@needs_database
def test_a_reader_that_leaves_does_not_lose_the_summary(url: str, growth: str) -> None:
    node, _ = ready(url)
    with opened(url, Slow()) as caller:
        with caller.stream("POST", path(node), headers=STREAM) as got:
            lines = got.iter_lines()
            while not next(lines).startswith("event: delta"):  # the reader leaves at the first body text
                pass
        stored = settled(url, node)
    assert (stored["state"], stored["title"], stored["text"]) == ("fresh", "One subject", BODY.strip())


@needs_database
def test_a_node_that_is_not_active_is_not_found_with_its_successors_whatever_its_row_holds(
    url: str, growth: str
) -> None:  # 06 §10 criterion 3
    node, profile = ready(url)
    assert profile is not None
    plant(url, node, "closed", profile)
    with opened(url, Chat()) as caller:  # a closed summary of an active node is no current summary either
        assert caller.post(path(node), headers=JSON).json()["error"]["code"] == "not_found"
    with connect(url, "description") as conn:
        conn.execute("UPDATE description.summaries SET state = 'fresh'")
    old = int(node.split(":")[1])
    with connect(url) as conn:
        [(other,)] = conn.execute("SELECT min(concept_id) FROM graph.concepts WHERE concept_id <> %s", (old,))
        conn.execute(
            "UPDATE graph.concepts SET status = 'merged', redirect_to = %s WHERE concept_id = %s", (other, old)
        )
        conn.execute(
            "INSERT INTO graph.concept_redirects (from_concept_id, to_concept_id, kind, epoch)"
            " VALUES (%s, %s, 'merge', 1)",
            (old, other),
        )
    with opened(url, Chat()) as caller:
        for headers in (JSON, STREAM):
            error = caller.post(path(node), headers=headers).json()["error"]
            assert (error["code"], error["details"]) == ("not_found", {"successors": [f"concept:{other}"]})
        assert caller.post(path("concept:999999"), headers=JSON).json()["error"]["code"] == "not_found"


def unreachable(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("the gateway is stopped")


@needs_database
def test_with_the_gateway_stopped_a_stale_text_is_served_and_a_missing_one_is_dependency_unavailable(
    url: str, growth: str
) -> None:
    node, profile = ready(url)
    assert profile is not None
    with opened(url, unreachable) as caller:
        missing = parsed(caller.post(path(node), headers=STREAM).text)
        settled(url, node)
        after = caller.post(path(node), headers=JSON)
        with connect(url, "description") as conn:
            conn.execute("DELETE FROM description.summaries")
        plant(url, node, "stale", profile)
        stale = caller.post(path(node), headers=JSON).json()
        settled(url, node)
    assert shape(missing) == ["meta", "error"] and missing[-1][1]["error"]["code"] == "dependency_unavailable"
    error = after.json()["error"]
    assert (after.status_code, error["code"], error["retryable"]) == (503, "dependency_unavailable", True)
    assert error["details"]["passport"]["basis"]["epoch"] == 1
    assert (stale["state"], stale["summary"]["text"]) == ("stale", "The earlier text.")
    assert row(url, node)["text"] == "The earlier text."
