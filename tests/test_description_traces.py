"""What a generation leaves in MLflow (06 §9, 11 §7): one trace of its own for each text written, whoever asked for it
and whatever it was written for, with the calls the model was given and the correlation id of its request or its job;
and the same texts when MLflow refuses all of it."""

import datetime as dt
import time
import uuid
from collections.abc import Iterator

import pytest
from descriptiontest import JSON, REJECTED, USAGE, Chat, communities_of, generator, prepared, row
from graphtest import schedule
from ig_common import tracing
from pgtest import needs_database, rows
from test_description_climb import ANSWER, CLIMBED, bound, cold, opened
from test_description_prewarm import job_id, prewarmed
from tracetest import Server, traced

pytestmark = needs_database
REQUEST = str(uuid.uuid4())
SHORT = ("Title: One subject\nLinks:\n", "stop")  # without a text: repaired


@pytest.fixture
def server() -> Iterator[Server]:
    with traced() as server:
        yield server


def test_a_domain_asked_for_leaves_a_trace_of_its_own_for_each_text_written_for_it(
    url: str, growth: str, server: Server
) -> None:
    domain, communities, topics = cold(url)
    chat = Chat(SHORT, ANSWER, REJECTED, *[ANSWER] * 40)
    with opened(generator(url, chat, concurrency=1)) as ask:
        streamed = JSON | {"Accept": "text/event-stream", "X-Correlation-Id": REQUEST}
        assert "event: summary" in ask(domain, streamed).text
    assert tracing.drained(5)
    tags = {key: server.tags(key) for key in server.traces}
    assert sorted(one["node_ref"] for one in tags.values()) == sorted([domain, *communities, *topics])
    told = {"corpus_id": "c", "origin": "on_demand", "correlation_id": REQUEST, "profile": bound(url)}
    read = {node: basis for node, basis in rows(url, "SELECT node_ref, basis FROM description.passports")}
    for key, one in tags.items():
        basis = {name: str(value) for name, value in read[one["node_ref"]].items()}  # a concept's names no run
        kind = one["node_ref"].split(":")[0]
        assert one.items() >= (told | basis | {"kind": kind, "prompt_version": "3"}).items()
        calls = [(1, "chat")] * (2 if "repaired" in one else 1)
        assert server.tree(key) == [(0, "description"), *calls]
        assert one["state"] == row(url, one["node_ref"])["state"]
    [repaired] = [key for key, one in tags.items() if "repaired" in one]
    first, second = sorted((s for s in server.spans[repaired] if s.parent), key=lambda span: span.start)
    assert first.given["messages"] == chat.bodies[0]["messages"] and second.given == chat.bodies[1]
    assert first.gave == {"choices": [{"message": {"role": "assistant", "content": SHORT[0]}, "finish_reason": "stop"}]}
    [refused] = [key for key, one in tags.items() if one["state"] == "failed"]
    assert tags[refused]["reason"] == "content_rejected" and all(span.failed for span in server.spans[refused])
    [own] = [key for key, one in tags.items() if one["node_ref"] == domain]  # the streamed one, whole
    root, call = sorted(server.spans[own], key=lambda span: span.start)
    assert (root.given["node"], root.gave) == (domain, {"state": "fresh"})
    assert call.gave["choices"][0]["message"]["content"] == ANSWER[0]
    assert call.attributes["mlflow.chat.tokenUsage"]["total_tokens"] == USAGE["total_tokens"]


def test_a_generation_whose_claim_was_taken_over_says_so_in_its_trace(url: str, growth: str, server: Server) -> None:
    node, profile, token = prepared(url)
    made = generator(url, Chat(ANSWER))
    before = token._replace(until=token.until - dt.timedelta(minutes=1))  # the claim it had
    assert made.generated("c", node, before, profile, "on_demand") is None
    assert tracing.drained(5)
    [key] = server.traces
    assert server.tags(key)["state"] == "lost" and not any(span.failed for span in server.spans[key])


@pytest.mark.parametrize("mlflow", ["answers", "refuses", "hangs"])
def test_the_prewarm_writes_the_same_texts_whatever_mlflow_does_with_their_traces(
    url: str, growth: str, server: Server, mlflow: str
) -> None:
    nodes = [node for node, _, _ in communities_of(url, summary=CLIMBED)]
    schedule(url)
    if mlflow == "refuses":
        server.refuse |= {"traces"}
    server.hang = 60.0 if mlflow == "hangs" else 0.0
    began = time.monotonic()
    assert prewarmed(url, generator(url, Chat(*[ANSWER] * 40)))
    answers = mlflow == "answers"
    assert tracing.drained(5) if mlflow != "hangs" else time.monotonic() - began < 5  # one write's time-out
    written = [node for (node,) in rows(url, "SELECT node_ref FROM description.summaries WHERE state = 'fresh'")]
    assert set(written) >= set(nodes)
    [(job,)] = rows(url, "SELECT correlation_id::text FROM pipeline.jobs WHERE job_id = %s", job_id(url))
    assert sorted(server.tags(key)["node_ref"] for key in server.traces) == (sorted(written) if answers else [])
    for key in server.traces:
        assert server.tags(key).items() >= {"origin": "prewarm", "correlation_id": job, "state": "fresh"}.items()
