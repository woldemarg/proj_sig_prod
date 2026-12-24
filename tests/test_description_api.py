"""The summary endpoint (06 §6.1; plan WP8.5, decision 25), served on a loopback port, against a gateway that answers
as its contract says: each state's answer in JSON and as a stream, navigation's service token, a corpus without a
summary profile, the events' order, a repaired or a failed generation, a waiting stream, a reader that leaves, a node
that is not `active` (06 §10 criterion 3), and the gateway out of reach."""

import contextlib
import datetime as dt
import threading
import time
import uuid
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
    REJECTED,
    TOKEN,
    Chat,
    generator,
    limited,
    parsed,
    ready,
    row,
    settled,
    shape,
)
from ig_common import settings
from ig_description import __main__ as description
from ig_description import api
from loopback import serving
from navigationtest import planted as communities
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import logged_events
from psycopg.types.json import Jsonb

STREAM = JSON | {"Accept": "text/event-stream"}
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
    """The description API served with a gateway that answers by `answer`: a client of it. `concurrency` bounds the
    generations, `threads` the server's worker threads."""
    made = generator(url, answer, given.get("concurrency", 4), cooldown, given.get("lease", LEASE))
    app = description.create(role_url(url, "description"), made)
    served = limited(app, given["threads"]) if "threads" in given else app
    with serving(served) as address, httpx.Client(base_url=address, timeout=30) as caller:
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
def test_what_stood_for_a_source_is_answered_under_the_contract_s_name(url: str, growth: str) -> None:
    node, profile = ready(url)
    assert profile is not None
    plant(url, node, "fresh", profile)
    given = [{"ref": "concept:7", "title": "One", "share": 0.5, "as": "passport"}]
    with connect(url, "description") as conn:
        conn.execute("UPDATE description.summaries SET sources = %s", (Jsonb(given),))
    with opened(url, Chat()) as caller:
        whole = caller.post(path(node), headers=JSON, json={}).json()["summary"]["sources"]
        streamed = parsed(caller.post(path(node), headers=STREAM, json={}).text)[0][1]["sources"]
    assert [{k: v for k, v in s.items() if v is not None} for s in whole] == given == streamed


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
def test_a_stored_error_is_answered_by_its_code_when_a_generation_s_outcome_and_any_other_as_upstream_error(
    url: str, growth: str
) -> None:
    node, profile = ready(url)
    assert profile is not None
    with opened(url, Chat()) as caller:
        answers = []
        for code in ("rate_limited", "unlisted", "unauthenticated", "forbidden"):  # the last two: description's call
            with connect(url, "description") as conn:
                conn.execute("DELETE FROM description.summaries")
            plant(url, node, "failed", profile, text=False, error={"code": code, "message": "m", "retryable": True})
            answers.append(caller.post(path(node), headers=JSON))
    assert [(a.status_code, a.json()["error"]["code"]) for a in answers] == [
        (429, "rate_limited"),
        (502, "upstream_error"),
        (502, "upstream_error"),
        (502, "upstream_error"),
    ]
    assert all(a.json()["error"]["retryable"] for a in answers)


@needs_database
def test_a_stream_sends_a_busy_gateway_s_refusal_again_before_any_text(url: str, growth: str) -> None:
    node, _ = ready(url)
    busy = httpx.Response(429, json={"error": {"code": "rate_limited", "message": "busy", "retryable": True}})
    chat = Chat(busy, (ANSWER, "stop"))
    with opened(url, chat) as caller:
        found = parsed(caller.post(path(node), headers=STREAM).text)
    assert shape(found) == FIRST and len(chat.bodies) == 2
    assert row(url, node)["state"] == "fresh"


def broken(request: httpx.Request) -> httpx.Response:
    raise RuntimeError("a fault of the generation's own")


def unreadable(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="data: {not json\n\n", headers={"Content-Type": "text/event-stream"})


@needs_database
@pytest.mark.parametrize("answer", [broken, unreadable], ids=["fault", "unreadable chunk"])
def test_a_generation_that_breaks_records_its_failure_at_once_and_its_stream_ends(
    url: str, growth: str, answer: Callable[[httpx.Request], httpx.Response]
) -> None:
    node, _ = ready(url)
    with opened(url, answer) as caller:
        started = time.monotonic()
        found = parsed(caller.post(path(node), headers=STREAM).text)
        took = time.monotonic() - started
    stored = row(url, node)
    assert shape(found) == ["meta", "error"] and found[-1][1]["error"]["code"] == "upstream_error"
    assert stored["state"] == "failed" and stored["error"]["retryable"] and took < 10  # not the claim's five minutes


@needs_database
def test_an_on_demand_summary_appends_its_event_and_a_failed_one_none_and_each_call_carries_its_correlation_id(
    url: str, growth: str
) -> None:
    node, profile = ready(url)
    correlation, streamed = str(uuid.uuid4()), str(uuid.uuid4())
    chat = Chat((ANSWER, "stop"), REJECTED)
    with opened(url, chat) as caller:
        assert caller.post(path(node), headers=JSON | {"X-Correlation-Id": correlation}).status_code == 202
        settled(url, node)
        stream = STREAM | {"X-Correlation-Id": streamed}
        assert caller.post(path(node), headers=stream, json={"refresh": True}).status_code == 200
        assert settled(url, node)["state"] == "failed"
    assert chat.correlations == [correlation, streamed]  # each request's, on its gateway call (10 §2)
    [event] = [e for e in logged_events(url) if e["event_type"] == "description.summaries.generated.v1"]
    assert event["payload"] == {"origin": "on_demand", "count": 1, "summary_profile": profile, "node_refs": [node]}
    assert (event["subject"], event["correlation_id"], event["producer"]) == (
        f"node:{node}",
        correlation,
        "description",
    )


@needs_database
def test_generations_run_at_most_their_concurrency_at_once(url: str, growth: str) -> None:
    ready(url)
    nodes = [
        n
        for (n,) in rows(
            url,
            "SELECT 'concept:' || c FROM graph_api.concept_related_v1, unnest(array[concept_lo, concept_hi]) c"
            " GROUP BY c ORDER BY count(*) DESC, c LIMIT 3",
        )
    ]
    chat, lock, running, most = Chat(*[(ANSWER, "stop")] * 3), threading.Lock(), [0], [0]

    def answer(request: httpx.Request) -> httpx.Response:
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.3)
        with lock:
            running[0] -= 1
            return chat(request)

    with opened(url, answer, concurrency=1) as caller:
        assert [caller.post(path(n), headers=JSON).status_code for n in nodes] == [202] * 3
        assert [settled(url, n)["state"] for n in nodes] == ["fresh"] * 3
    assert most[0] == 1


@needs_database
def test_open_streams_hold_no_worker_thread_so_the_other_routes_answer(url: str, growth: str) -> None:
    node, profile = ready(url)
    assert profile is not None
    plant(url, node, "generating", profile, text=False, until=dt.timedelta(seconds=30))
    with opened(url, Chat(), threads=1) as caller, contextlib.ExitStack() as streams:
        kept = []  # each stream's lines, which close it when they are dropped
        for _ in range(3):  # one worker thread: a stream that held it while it waits would starve the rest
            kept.append(
                streams.enter_context(caller.stream("POST", path(node), headers=STREAM, timeout=5)).iter_lines()
            )
            assert next(kept[-1]).startswith("event: meta")
        time.sleep(2 * api.POLL)  # each stream has polled the row
        assert caller.get("/health", timeout=5).status_code == 200


def test_a_claim_must_outlast_the_deadline_that_bounds_its_generation() -> None:
    given = {"IG_DATABASE_URL": "postgresql://h/d", "IG_DESCRIPTION_NAVIGATION_TOKEN": "t", "IG_LLM_GATEWAY_URL": "g"}
    given |= {"IG_SERVICE_TOKEN": "s"}
    assert settings.load(description.Settings, given).description_generating_lease == 120
    with pytest.raises(settings.SettingsError, match="IG_DESCRIPTION_GENERATING_LEASE"):
        settings.load(description.Settings, given | {"IG_DESCRIPTION_GENERATING_LEASE": "60"})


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
    "stale": (  # the passport moved while the model wrote (06 §7.5): the stored text still closes the stream
        "UPDATE description.summaries SET state = 'stale', title = 'New', text = 'The new text.', links = '[]',"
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
    else:
        assert found[-2][1]["state"] == outcome


class Slow:
    """A gateway whose streamed answer comes a chunk every 0.1 s, within the deadline the generation has."""

    def __init__(self) -> None:
        self.chat = Chat((ANSWER, "stop"))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = self.chat(request)
        blocks = [block + b"\n\n" for block in answer.content.split(b"\n\n") if block]

        def slowly() -> Iterator[bytes]:
            for block in blocks:
                time.sleep(0.1)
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


@needs_database
def test_a_community_a_later_run_merged_is_not_found_with_its_successor(url: str, growth: str) -> None:
    ready(url)  # 06 §6.1: a community's status is its identity's, whatever run the served map shows
    [(one,), (two,)] = rows(url, "SELECT concept_id FROM graph.concepts ORDER BY concept_id LIMIT 2")
    _, ids = communities(url, 1, {"t": {"a": [one], "b": [two]}})
    later, _ = communities(url, 2, {})
    with connect(url) as admin:
        merged = (later, [ids["a"], ids["b"]], [ids["b"]])
        admin.execute("INSERT INTO analytics.lineage VALUES (%s, 0, 1, 'merge', %s, %s, NULL)", merged)
        admin.execute("UPDATE analytics.communities SET status = 'merged' WHERE community_id = %s", (ids["a"],))
    with opened(url, Chat()) as caller:
        for headers in (JSON, STREAM):
            error = caller.post(path(f"community:{ids['a']}"), headers=headers).json()["error"]
            assert (error["code"], error["details"]) == ("not_found", {"successors": [f"community:{ids['b']}"]})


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
