"""A client of the LLM gateway (08 §6, §7), shared by its callers: requests as a caller with its service token, the
route check of an embedding profile (ING-9; 07 §8, 08 §8), the vectors of passages or a query, and a chat completion
streamed."""

import json
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel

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


def request(
    client: httpx.Client,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    deadline: float = 0.0,
) -> dict[str, Any]:
    """The gateway's answer; its error, as the error model gives it (10 §7), raised as a `JobFailed`. A retryable
    failure is sent again after a pause, doubling, while the pause ends before `deadline` (`time.monotonic`)."""
    pause = PAUSE
    while True:
        try:
            return _attempt(client, method, path, body, headers)
        except JobFailed as failure:
            if not failure.retryable or time.monotonic() + pause > deadline:
                raise
        time.sleep(pause)
        pause = min(2 * pause, MAX_PAUSE)


def _attempt(
    client: httpx.Client, method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str] | None
) -> dict[str, Any]:
    try:
        response = client.request(method, path, json=body, headers=headers)
    except httpx.HTTPError as failure:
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
    except (ValueError, KeyError, TypeError):
        code, retryable = "upstream_error", response.status_code >= 500
    return JobFailed(code, f"the gateway answered {response.status_code} to {method} {path}", retryable)


def streamed(
    client: httpx.Client, body: dict[str, Any], piece: Callable[[str], None]
) -> tuple[str, str, dict[str, int]]:
    """The gateway's chat completion of `body`, streamed (08 §6): each chunk's text passed to `piece` as it comes; the
    whole text, the finish reason and the usage of the last chunk. One attempt: a failure before the first chunk is the
    gateway's error, after it the `error` event's, and a stream that ends before its last chunk is `upstream_error`;
    each is raised as a `JobFailed`."""
    texts: list[str] = []
    finish, usage, name = None, None, None
    try:
        with client.stream("POST", "/v1/chat/completions", json=body | {"stream": True}) as response:
            if not response.is_success:
                response.read()
                raise _failure(response, "POST", "/v1/chat/completions")
            for line in response.iter_lines():
                if line.startswith("event:"):
                    name = line.removeprefix("event:").strip()
                elif line.startswith("data:"):
                    data = line.removeprefix("data:").strip()
                    if name == "error":
                        error = json.loads(data)["error"]
                        raise JobFailed(str(error["code"]), str(error["message"]), bool(error["retryable"]))
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    for choice in chunk["choices"]:
                        if text := choice["delta"].get("content"):
                            texts.append(text)
                            piece(text)
                        finish = choice.get("finish_reason") or finish
                    usage = chunk.get("usage") or usage
                elif not line:
                    name = None
    except httpx.HTTPError as failure:
        message = f"the gateway's stream failed: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    if finish is None or usage is None:
        raise JobFailed("upstream_error", "the gateway's stream ended before its last chunk", retryable=True)
    return "".join(texts), finish, usage
