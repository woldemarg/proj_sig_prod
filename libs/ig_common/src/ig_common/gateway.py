"""A client of the LLM gateway (08 §6, §7), shared by its callers: requests as a caller with its service token, the
route check of an embedding profile (ING-9; 07 §8, 08 §8), the vectors of passages or a query, and a chat completion
streamed, a turn with tools among them."""

import contextlib
import json
import time
from collections.abc import Callable, Generator
from typing import Any

import httpx
from pydantic import BaseModel

from ig_common import tracing
from ig_common.worker import JobFailed

PAUSE, MAX_PAUSE = 0.5, 30.0  # seconds before a gateway request is sent again inside a job, doubling

Call = Callable[..., dict[str, Any]]  # the gateway's answer to (method, path, body)


class Embedding(BaseModel):
    """An embedding profile (02 §3.2). A prefix it leaves out is empty, as the gateway reports a route without one."""

    route: str
    expected_model: str
    dimensions: int
    normalise: bool
    query_prefix: str = ""
    passage_prefix: str = ""
    centring: str
    storage: str

    @property
    def embeddable(self) -> bool:
        """Whether vectors are embedded under it: not the journal import's running mean, and in full precision."""
        return (self.centring, self.storage) == ("none", "full")


def client(
    url: str, token: str, caller: str, transport: httpx.BaseTransport | None = None, timeout: float = 90.0
) -> httpx.Client:
    """A client of the LLM gateway at `url`, as `caller` with its service token (08 §6). A request not answered within
    `timeout` seconds fails retryably, and the connection closes (08 §7): a search's deadline is its timeout."""
    headers = {"Authorization": f"Bearer {token}", "X-Caller": caller}
    limit = httpx.Timeout(timeout, connect=min(5.0, timeout))
    return httpx.Client(base_url=url, headers=headers, timeout=limit, transport=transport)


def check_route(call: Call, profile: Embedding) -> dict[str, Any]:
    """ING-9: the gateway's route that reports the model, dimension, normalisation and prefixes of the embedding
    profile. Its `max_batch`, if it has one, bounds a request (08 §7)."""
    expected = {
        "route": profile.route,
        "capability": "embeddings",
        "model": profile.expected_model,
        "dimensions": profile.dimensions,
        "normalize": profile.normalise,
        "query_prefix": profile.query_prefix,
        "passage_prefix": profile.passage_prefix,
    }
    routes: list[dict[str, Any]] = call("GET", "/v1/routes")["routes"]
    for route in routes:
        if {name: route.get(name) for name in expected} == expected:
            return route
    raise JobFailed("profile_mismatch", f"route {profile.route} does not report the embedding profile", False)


def vectors(call: Call, profile: Embedding, texts: list[str], input_type: str = "passage") -> list[list[float]]:
    """The vectors of `texts`, passages or (`input_type = query`) queries."""
    answer = call("POST", "/v1/embeddings", {"model": profile.route, "input": texts, "input_type": input_type})
    found = [item["embedding"] for item in sorted(answer["data"], key=lambda item: item["index"])]
    if len(found) != len(texts) or any(len(vector) != profile.dimensions for vector in found):
        raise JobFailed("profile_mismatch", "the gateway's vectors do not have the profile's dimension", False)
    return found


def vectors_or_none(
    call: Call, profile: Embedding, texts: list[str], input_type: str = "passage"
) -> list[list[float] | None]:
    """The vectors of `texts` as `vectors` gives them, None for one that the provider refuses by itself (a firewall
    before the model server reads the bodies): a request that is refused is halved down to it. Before the first halving
    the provider is asked for a text that says nothing, and where it refuses that too, as with a wrong key, that is
    raised: two requests."""
    answers = False

    def halved(some: list[str]) -> list[list[float] | None]:
        nonlocal answers
        try:
            return [*vectors(call, profile, some, input_type)]
        except JobFailed as failure:
            if failure.code != "upstream_error" or failure.retryable:
                raise
        if not answers:
            vectors(call, profile, ["a"], input_type)
            answers = True
        half = len(some) // 2
        return halved(some[:half]) + halved(some[half:]) if half else [None]

    return halved(texts)


def request(
    client: httpx.Client,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    deadline: float = 0.0,
    bounded: bool = False,
    before: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """The gateway's answer; its error, as the error model gives it (10 §7), raised as a `JobFailed`. A retryable
    failure is sent again after a pause, doubling, while the pause ends before `deadline` (`time.monotonic`). When
    `bounded`, the deadline bounds the whole call: each attempt is given what is left of it, none starts after it,
    and a gateway silent past it is `upstream_timeout`. `before` is called before each attempt; what it raises ends the
    call."""

    def attempt() -> dict[str, Any]:
        return _attempt(client, method, path, body, headers, _left(deadline) if bounded else None)

    return _persistent(attempt, deadline, before)


def _persistent(
    attempt: Callable[[], dict[str, Any]],
    deadline: float,
    before: Callable[[], None],
    over: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """What `attempt` gives, made again after a retryable failure and a pause, doubling, while the pause ends before
    `deadline` and it is not `over`; `before` is called before each."""
    pause = PAUSE
    while True:
        before()
        try:
            return attempt()
        except JobFailed as failure:
            if over() or not failure.retryable or time.monotonic() + pause > deadline:
                raise
            tracing.retried(failure.code)
        time.sleep(pause)
        pause = min(2 * pause, MAX_PAUSE)


def _left(deadline: float) -> float:
    """The seconds left before `deadline`, or `upstream_timeout` when none are."""
    if (left := deadline - time.monotonic()) <= 0:
        raise JobFailed("upstream_timeout", "the call's deadline passed before the gateway answered", retryable=True)
    return left


def _attempt(
    client: httpx.Client,
    method: str,
    path: str,
    body: dict[str, Any] | None,
    headers: dict[str, str] | None,
    timeout: float | None = None,
) -> dict[str, Any]:
    try:
        limit = httpx.USE_CLIENT_DEFAULT if timeout is None else timeout
        response = client.request(method, path, json=body, headers=headers, timeout=limit)
    except httpx.HTTPError as failure:
        if isinstance(failure, httpx.ReadTimeout):  # connected, and silent past the deadline or the client's timeout
            raise JobFailed("upstream_timeout", "the gateway did not answer in time", retryable=True) from None
        message = f"the gateway could not be reached: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    if response.is_success:
        answer: dict[str, Any] = response.json()
        return answer
    raise _failure(response, method, path)


def _failure(response: httpx.Response, method: str, path: str) -> JobFailed:
    try:
        error = response.json()["error"]
        code, retryable = str(error["code"]), bool(error["retryable"])
    except ValueError, KeyError, TypeError:
        code, retryable = "upstream_error", response.status_code >= 500
    return JobFailed(code, f"the gateway answered {response.status_code} to {method} {path}", retryable)


def turn(
    client: httpx.Client,
    body: dict[str, Any],
    piece: Callable[[dict[str, Any]], None],
    deadline: float,
    headers: dict[str, str] | None = None,
    *,
    bounded: bool = False,
    before: Callable[[], None] = lambda: None,
) -> dict[str, Any]:
    """The gateway's answer to `body`, streamed (08 §6): each chunk's `delta` that shows a text or a reasoning passed to
    `piece` as it comes, and at the end the closing chunk, which holds the finish reason, the usage and the whole turn,
    that of a request without tools made of its pieces. A failure before anything was shown is the gateway's error, and
    after it the `error` event's; a stream that ends before its closing chunk, or holds an unreadable one, is
    `upstream_error`; each is raised as a `JobFailed`. A retryable one is sent again, as `request` does, until something
    was shown. When `bounded`, no attempt starts after
    `deadline`, a stream still open at its next line after it is `upstream_timeout`, and so is one silent for as long as
    was left when the attempt began; otherwise the client's timeout bounds a silence, such as the one in which a model
    writes its calls. `before` is called before each attempt; what it or `piece` raises ends the call and closes the
    stream."""
    shown = False

    def attempt() -> dict[str, Any]:
        nonlocal shown
        said = ""
        with contextlib.closing(_chunks(client, body, headers, deadline if bounded else None)) as chunks:
            for delta, closing in chunks:
                if delta.get("content") or delta.get("reasoning"):
                    shown = True
                    said += delta.get("content") or ""
                    piece(delta)
                if closing:
                    closing["choices"][0].setdefault("message", {"role": "assistant", "content": said})
                    return closing
        raise JobFailed("upstream_error", "the gateway's stream ended before its last chunk", retryable=True)

    return _persistent(attempt, deadline, before, lambda: shown)


def _chunks(
    client: httpx.Client, body: dict[str, Any], headers: dict[str, str] | None, until: float | None
) -> Generator[tuple[dict[str, Any], dict[str, Any] | None]]:
    """Each chunk's `delta` of one attempt, and the chunk itself where it closes the answer. What fails in the reading
    is raised as a `JobFailed`; what its reader raises does not pass through here."""
    name, path = None, "/v1/chat/completions"
    try:
        limit = httpx.USE_CLIENT_DEFAULT if until is None else _left(until)
        with client.stream("POST", path, json=body | {"stream": True}, headers=headers, timeout=limit) as response:
            if not response.is_success:
                response.read()
                raise _failure(response, "POST", path)
            for line in response.iter_lines():
                if until is not None and time.monotonic() > until:
                    raise JobFailed("upstream_timeout", "the gateway's stream outlasted the call's deadline", True)
                if line.startswith("event:"):
                    name = line.removeprefix("event:").strip()
                elif line.startswith("data:"):
                    data = line.removeprefix("data:").strip()
                    if name == "error":
                        error = json.loads(data)["error"]
                        raise JobFailed(str(error["code"]), str(error["message"]), bool(error["retryable"]))
                    if data == "[DONE]":
                        return
                    chunk = json.loads(data)
                    [choice] = chunk["choices"]
                    yield dict(choice["delta"]), chunk if choice.get("finish_reason") and chunk["usage"] else None
                elif not line:
                    name = None
    except httpx.ReadTimeout:
        raise JobFailed("upstream_timeout", "the gateway's stream was silent for too long", True) from None
    except httpx.HTTPError as failure:
        message = f"the gateway's stream failed: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    except ValueError, KeyError, TypeError, AttributeError:  # a chunk that is not one, as `_failure` reads a body
        raise JobFailed("upstream_error", "the gateway's stream held an unreadable chunk", retryable=True) from None
