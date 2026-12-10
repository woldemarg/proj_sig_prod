"""A node's summary relayed by navigation to the description API (07 §6.1, 06 §6.1; plan WP8.5): with navigation's
service token and the request's correlation id, a JSON answer and a stream as description gave them, its refusals too;
with description out of reach, or refusing navigation's token, the summary is `dependency_unavailable` while node
details answer; open streams hold no worker thread; a stored summary changes the node's validator, which the map shares
(07 §6.1)."""

import contextlib
import uuid
from collections.abc import Iterator

import httpx
from descriptiontest import ANSWER, COOLDOWN, JSON, LEASE, TOKEN, Chat, limited, parsed, ready, serving, settled, shape
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_common import gateway
from ig_description import __main__ as description
from ig_description import api as described
from ig_description import summaries
from ig_navigation import api
from ingestiontest import READER
from pgtest import connect, needs_database, role_url


@contextlib.contextmanager
def described_at(url: str, chat: Chat) -> Iterator[str]:
    """A served description API whose gateway answers by `chat`: its address."""
    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(chat))
    generator = described.Generator(role_url(url, "description"), client, 5.0, LEASE, COOLDOWN, TOKEN.encode())
    with serving(description.create(role_url(url, "description"), generator)) as address:
        yield address


def navigation(url: str, address: str, token: str = TOKEN) -> FastAPI:
    """Navigation's API, relaying a summary to the description API at `address` with `token`."""
    relay = httpx.AsyncClient(base_url=address, headers=JSON | {"Authorization": f"Bearer {token}"}, timeout=30)
    return api.create(role_url(url, "navigation_reader"), 50, 50, 5.0, description=relay)


@contextlib.contextmanager
def relayed(url: str, chat: Chat, token: str = TOKEN) -> Iterator[TestClient]:
    """Navigation's API, relaying to a served description API whose gateway answers by `chat`: a reader's client."""
    with described_at(url, chat) as address, TestClient(navigation(url, address, token), headers=READER) as reader:
        yield reader


@needs_database
def test_a_summary_is_relayed_with_navigation_s_token_and_comes_back_as_description_gave_it(
    url: str, growth: str
) -> None:
    node, _ = ready(url)
    with relayed(url, Chat((ANSWER, "stop"))) as reader:
        first = reader.post(f"/v1/corpora/c/nodes/{node}/summary")
        settled(url, node)
        streamed = reader.post(f"/v1/corpora/c/nodes/{node}/summary", headers={"Accept": "text/event-stream"})
        correlation = str(uuid.uuid4())
        unknown = reader.post("/v1/corpora/c/nodes/concept:999999/summary", headers={"X-Correlation-Id": correlation})
        anonymous = reader.post(f"/v1/corpora/c/nodes/{node}/summary", headers={"X-User-Id": "", "X-User-Roles": ""})
    assert (first.status_code, first.json()["state"]) == (202, "generating")
    assert streamed.headers["content-type"].startswith("text/event-stream")
    assert shape(parsed(streamed.text)) == ["summary", "done"] and parsed(streamed.text)[0][1]["state"] == "fresh"
    assert (unknown.status_code, unknown.json()["error"]["correlation_id"]) == (404, correlation)
    assert anonymous.json()["error"]["code"] == "unauthenticated"


@needs_database
def test_description_s_refusal_comes_back_as_it_came_and_its_refusal_of_navigation_s_token_is_unavailable(
    url: str, growth: str
) -> None:
    node, _ = ready(url, None)  # no summary profile: description's `conflict`
    with relayed(url, Chat()) as reader:
        conflict = reader.post(f"/v1/corpora/c/nodes/{node}/summary")
    with relayed(url, Chat(), token="another") as reader:
        refused = reader.post(f"/v1/corpora/c/nodes/{node}/summary")
    assert (conflict.status_code, conflict.json()["error"]["code"]) == (409, "conflict")
    assert (refused.status_code, refused.json()["error"]["code"]) == (503, "dependency_unavailable")


@needs_database
def test_with_description_out_of_reach_node_details_answer_and_the_summary_is_dependency_unavailable(
    url: str, growth: str
) -> None:
    node, _ = ready(url)
    with TestClient(navigation(url, "http://127.0.0.1:9"), headers=READER) as reader:
        summary = reader.post(f"/v1/corpora/c/nodes/{node}/summary")
        details = reader.get(f"/v1/corpora/c/nodes/{node}")
    assert (summary.status_code, summary.json()["error"]["code"]) == (503, "dependency_unavailable")
    assert details.status_code == 200 and details.json()["passport"] is not None


@needs_database
def test_open_relayed_streams_hold_no_worker_thread_so_node_details_answer(url: str, growth: str) -> None:
    node, profile = ready(url)
    assert profile is not None
    with connect(url, "description") as conn:  # another caller's generation: each stream waits on the row
        assert summaries.claim(conn, "c", node, profile, LEASE, COOLDOWN) is not None
    with (
        described_at(url, Chat()) as address,
        serving(limited(navigation(url, address), 1)) as served,
        httpx.Client(base_url=served, headers=READER, timeout=5) as reader,
        contextlib.ExitStack() as streams,
    ):
        kept = []  # each stream's lines, which close it when they are dropped
        for _ in range(3):  # one worker thread: a stream that held it while it waits would starve the rest
            sent = reader.stream("POST", f"/v1/corpora/c/nodes/{node}/summary", headers={"Accept": "text/event-stream"})
            kept.append(streams.enter_context(sent).iter_lines())
            assert next(kept[-1]).startswith("event: meta")
        assert reader.get(f"/v1/corpora/c/nodes/{node}").status_code == 200


@needs_database
def test_a_stored_summary_changes_the_node_s_validator(url: str, growth: str) -> None:
    node, _ = ready(url)
    with relayed(url, Chat((ANSWER, "stop"))) as reader:
        before = reader.get(f"/v1/corpora/c/nodes/{node}")
        assert reader.post(f"/v1/corpora/c/nodes/{node}/summary").status_code == 202
        settled(url, node)
        after = reader.get(f"/v1/corpora/c/nodes/{node}", headers={"If-None-Match": before.headers["ETag"]})
    assert before.json()["summary"] is None
    assert after.status_code == 200 and after.headers["ETag"] != before.headers["ETag"]
    assert after.json()["summary"]["title"] == "One subject"
