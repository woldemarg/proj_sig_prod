"""Helpers of the description service's job tests: the default profiles, a corpus's texts and vectors, one
job of a type by a description worker with the process's own handlers, planted summaries, and the gateway's chat
route faked as its contract says."""

import datetime as dt
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import anyio.to_thread
import httpx
import numpy as np
import yaml
from contracts import validate
from entitytest import bound, settle
from fastapi import FastAPI
from graphtest import ABSOLUTE, run, schedule, sealed, write
from ig_analytics import run as analytics
from ig_common import gateway
from ig_common.profiles import profile_set
from ig_common.worker import Handler, Worker
from ig_coordinator.rules import EPOCH
from ig_description import communities, concepts, generate, passport, summaries
from ig_description.__main__ import HANDLERS
from ig_description.generator import Generator
from ig_graph import epochs
from jsonschema import Draft202012Validator
from pgtest import connect, role_url, rows
from pipelinetest import bind, envelope, publish
from psycopg.types.json import Jsonb

[PASSPORT, SOURCED_PROFILE] = profile_set("ig_description")
SOURCED: dict[str, Any] = SOURCED_PROFILE["config"]  # the prompt's version 3
# the default before it, of version 2, which a corpus bound to it keeps
SUMMARY: dict[str, Any] = json.loads(Path(__file__).with_name("summary_v2.json").read_text(encoding="utf-8"))
LEASE, COOLDOWN = dt.timedelta(minutes=5), dt.timedelta(hours=1)
REJECTED = httpx.Response(422, json={"error": {"code": "content_rejected", "message": "declined", "retryable": False}})
CONFIG: dict[str, Any] = PASSPORT["config"]
SIZE = CONFIG["sketch"]["size"]
[DEMO] = [p for p in profile_set("ig_analytics") if p["name"] == "demo"]
REPUBLISH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, through_change_seq, growth_run,
                          structural_profile, counts, thresholds, job_id)
SELECT corpus_id, epoch + 1, 'consolidation', through_batch_seq, through_change_seq, growth_run, structural_profile,
       counts, thresholds, gen_random_uuid()
FROM graph.epochs ORDER BY epoch DESC LIMIT 1
RETURNING epoch, through_batch_seq, growth_run
"""


def texts(key: str, other: str = "") -> list[str]:
    """Six chunks that each name the document's two names; with `other`, the last names another document's too."""
    found = [f"Ada {key}ito met Bo {key}und near the {key}lake on day {i}." for i in range(6)]
    if other:
        found[-1] += f" Ada {other}ito came too."
    return found


def scattered(seed: int) -> np.ndarray:
    """Six unit rows in five random directions: a concept each, the first one with the last row as a second member."""
    x = np.random.default_rng(seed).normal(size=(6, 32))
    x[5] = x[0]
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


def grown(url: str, documents: int = 3, named: bool = True, **profiles: str | dict[str, Any]) -> dict[str, str]:
    """Corpus `c` with both layers, the default passport profile (unless `profiles` names another) and `profiles` bound,
    epoch 1 published over `documents` documents of five directions each, their texts in lower case unless `named` (so
    that the stub extracts no name), and its jobs queued; the bound profiles' ids by kind."""
    bound(url, structural=ABSOLUTE)
    ids = bind(url, name="d", **({"passport": dict(CONFIG)} | profiles))
    given = [texts("ABCD"[n - 1], "B" if n == 3 else "") for n in range(1, documents + 1)]
    write(url, *((f"d{n}", scattered(n), t if named else [x.lower() for x in t]) for n, t in enumerate(given, 1)))
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    return ids


def planted(url: str, changes: dict[str, str], *statements: tuple[str, Any], scheduled: bool = True) -> int:
    """The graph changed by `statements`, then published as the next epoch with `changes`, and, if `scheduled`, its
    jobs queued; the epoch."""
    with connect(url) as admin:
        for statement, params in statements:
            admin.execute(statement, params)
        [(epoch, through, growth_run)] = admin.execute(REPUBLISH).fetchall()
        for node, change in changes.items():
            admin.execute("INSERT INTO graph.epoch_changes VALUES ('c', %s, %s, %s)", (epoch, node, change))
    payload = {"epoch": epoch, "cause": "consolidation", "through_batch_seq": through, "growth_run": growth_run}
    payload |= {"counts": {}, "changed_concepts": len(changes), "changed_entities": 0}
    publish(url, envelope(EPOCH, f"epoch:{epoch}", payload))
    if scheduled:
        schedule(url)
    return int(epoch)


def generator(
    url: str, chat: Any, concurrency: int = 4, cooldown: dt.timedelta = COOLDOWN, lease: dt.timedelta = LEASE
) -> Generator:
    """Description's generations, their gateway answering by `chat`, each within five seconds."""
    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(chat))
    return Generator(role_url(url, "description"), client, 5.0, lease, cooldown, TOKEN.encode(), concurrency)


def detected(url: str, handler: Handler | None = None, keep: int = 3) -> bool:
    """One run's job, if one is claimable, by an analytics worker that validates its jobs and events."""
    handlers = {analytics.JOB: handler or analytics.handler(30, keep)}
    with Worker(role_url(url, "analytics"), "analytics", handlers, validate=validate) as worker:
        return worker.run_once()


def described(url: str, job_type: str = concepts.JOB) -> bool:
    """One job of `job_type`, if one is claimable, by a description worker that validates its jobs and events."""
    with Worker(role_url(url, "description"), "description", {job_type: HANDLERS[job_type]}, validate=validate) as w:
        return w.run_once()


def key(node: str) -> int:
    """A node reference's id."""
    return int(node.split(":")[1])


def summary(url: str, node: str, members: list[int], state: str = "fresh", shift: float = 0.2) -> None:
    """A summary of `node` written over `members`, under a summary profile of `stale_shift` `shift`."""
    with connect(url, "coordinator") as conn:
        config = Jsonb({"stale_shift": shift})
        [(profile,)] = conn.execute("SELECT pipeline.register_profile('summary', 's', %s)", (config,)).fetchall()
    with connect(url, "description") as conn:
        conn.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, members_sketch,"
            " summary_profile) VALUES ('c', %s, %s, 'T', 'x', '[]', %s::bigint[], %s)",
            (node, state, passport.sketch(members, SIZE), profile),
        )


def states(url: str) -> dict[str, str]:
    return dict(rows(url, "SELECT node_ref, state FROM description.summaries"))


_contract = yaml.safe_load((Path(__file__).parents[1] / "docs/ssd/contracts/llm-gateway.openapi.yaml").read_text())
CHAT_REQUEST, CHAT_RESPONSE, CHAT_CHUNK = (
    Draft202012Validator({"$ref": f"#/components/schemas/{name}", "components": _contract["components"]})
    for name in ("ChatRequest", "ChatResponse", "ChatChunk")
)
BODY = (
    "The passages share one subject, e.g. its parts, i.e. the whole, approx. 3 of them, etc.\n"
    "Links between them are many. They say more of it than of anything else.\n\n"
)
ANSWER = f"{BODY}Title: One subject\nLinks: 1\n"
USAGE = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}


class Chat:
    """The gateway's chat route: `answers` in order, each a text and its finish reason, or a response; every request
    and answer held to the gateway's contract."""

    def __init__(self, *answers: tuple[str, str] | httpx.Response) -> None:
        self.answers = list(answers)
        self.bodies: list[dict[str, Any]] = []
        self.correlations: list[str | None] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions" and request.headers["X-Caller"] == "description"
        body = json.loads(request.content)
        CHAT_REQUEST.validate(body)
        self.bodies.append(body)
        self.correlations.append(request.headers.get("X-Correlation-Id"))
        answer = self.answers.pop(0)
        if isinstance(answer, httpx.Response):
            return answer
        text, finish = answer
        head = {"id": "x", "created": 0, "model": "m", "route": "summary", "provider": "stub"}
        if body.get("stream"):  # a chunk per 7 characters, the finish and the usage in the last one
            pieces = [{"index": 0, "delta": {"content": text[i : i + 7]}} for i in range(0, len(text), 7)]
            pieces.append({"index": 0, "delta": {}, "finish_reason": finish})
            chunks = [head | {"object": "chat.completion.chunk", "choices": [p]} for p in pieces]
            chunks[-1]["usage"] = USAGE
            for chunk in chunks:
                CHAT_CHUNK.validate(chunk)
            sse = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})
        choice = {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": finish}
        response = head | {"object": "chat.completion", "choices": [choice], "usage": USAGE}
        CHAT_RESPONSE.validate(response)
        return httpx.Response(200, json=response)


def asked(chat: Chat) -> generate.Ask:
    """The calls of one generation, a repair's included, within a minute: a deadline as short as the first pause failed
    the repair on a loaded host. A test that must see a retryable failure sent once sets the pause past it."""
    client = gateway.client("http://gateway", "token", "description", httpx.MockTransport(chat))
    return generate.asked(client, deadline=time.monotonic() + 60)


def ready(url: str, config: dict[str, Any] | None = SUMMARY) -> tuple[str, str | None]:
    """Corpus `c` grown with its concept passports and `config` bound as its summary profile (none when None): the
    concept with the most related concepts, and the profile's id."""
    ids = grown(url, **({} if config is None else {"summary": dict(config)}))
    assert described(url)
    [(node,)] = rows(
        url,
        "SELECT 'concept:' || c FROM graph_api.concept_related_v1, unnest(array[concept_lo, concept_hi]) c"
        " GROUP BY c ORDER BY count(*) DESC, c LIMIT 1",
    )
    return node, ids.get("summary")


def prepared(url: str, config: dict[str, Any] = SUMMARY) -> tuple[str, tuple[str, dict[str, Any]], dt.datetime]:
    """`ready`, and the node claimed: the node, the profile (its id and configuration) and the claim's token."""
    node, profile = ready(url, config)
    assert profile is not None
    with connect(url, "description") as conn:
        token = summaries.claim(conn, "c", node, profile, LEASE, COOLDOWN)
    assert token is not None
    return node, (profile, config), token


def communities_of(url: str, **profiles: dict[str, Any]) -> list[tuple[str, list[str], list[str]]]:
    """Corpus `c` grown to a run with its community passports: each community, its bridges by weight and its children
    by size (a level-1 community's concepts by member count), as node references."""
    grown(url, 4, analytics=dict(DEMO["config"]), **profiles)
    for step in (detected, described):
        assert step(url)
        schedule(url)
    assert described(url, communities.JOB)
    [(run,)] = rows(url, "SELECT run_id FROM analytics_api.runs_v1 WHERE current")
    nodes = rows(
        url, "SELECT community_id, level, parent_id, size FROM analytics_api.communities_v1 WHERE run_id = %s", run
    )
    edges = rows(
        url, "SELECT community_lo, community_hi, weight FROM analytics_api.community_edges_v1 WHERE run_id = %s", run
    )
    members = rows(
        url,
        "SELECT m.community_id, m.concept_id, c.member_count FROM analytics_api.community_members_v1 m"
        " JOIN graph_api.concepts_v1 c USING (concept_id) WHERE m.run_id = %s",
        run,
    )
    found = []
    for community, _, _, _ in nodes:
        bridges = sorted((-w, hi if lo == community else lo) for lo, hi, w in edges if community in (lo, hi))
        children = sorted((-size, c, "community") for c, _, parent, size in nodes if parent == community)
        children += sorted((-n, c, "concept") for k, c, n in members if k == community)
        parts = [f"{kind}:{c}" for _, c, kind in children]
        found.append((f"community:{community}", [f"community:{c}" for _, c in bridges], parts))
    return found


def limited(app: FastAPI, threads: int) -> Callable[..., Awaitable[None]]:
    """`app` on a server that runs its synchronous work on `threads` worker threads at most (anyio's default is 40)."""

    async def served(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] == "lifespan":  # in the server's event loop, whose limiter it is
            anyio.to_thread.current_default_thread_limiter().total_tokens = threads
        await app(scope, receive, send)

    return served


def row(url: str, node: str) -> dict[str, Any]:
    [found] = rows(url, "SELECT to_jsonb(s) FROM description.summaries s WHERE node_ref = %s", node)
    return dict(found[0])


# navigation's service token, and the headers of its calls of the description API
TOKEN = "navigation-token"
JSON = {"Authorization": f"Bearer {TOKEN}", "X-Caller": "navigation"}


def parsed(text: str) -> list[tuple[str, Any]]:
    """A stream's events, its comments aside: each one's name and data."""
    found = []
    for block in text.split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if line.strip(":"))
        if fields:
            found.append((fields["event"], json.loads(fields["data"])))
    return found


def shape(events: list[tuple[str, Any]]) -> list[str]:
    """The events' names, a run of `delta` events as one."""
    names: list[str] = []
    for name, _ in events:
        if not (name == "delta" and names[-1:] == ["delta"]):
            names.append(name)
    return names


def settled(url: str, node: str) -> dict[str, Any]:
    """The node's row once it has left `generating`."""
    deadline = time.monotonic() + 60  # with its parts' own, under `generate`
    while (found := row(url, node))["state"] == "generating":
        assert time.monotonic() < deadline, "the generation did not end"
        time.sleep(0.05)
    return found
