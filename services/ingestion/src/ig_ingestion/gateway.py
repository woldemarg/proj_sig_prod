"""The ingestion worker's client of the LLM gateway (08 §6, §7): requests as caller `ingestion`, the route check of
ING-9, the passages' vectors, and the worker's `/ready`."""

import functools
import time
from collections.abc import Callable
from typing import Any

import httpx
import psycopg
from ig_common.worker import JobFailed
from pydantic import BaseModel, ValidationError

PAUSE, MAX_PAUSE = 0.5, 30.0  # seconds before a gateway request is sent again inside a job, doubling

Call = Callable[..., dict[str, Any]]  # the gateway's answer to (method, path, body)
BOUND = """
SELECT DISTINCT p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE b.kind = 'embedding'
"""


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
        """Whether this worker embeds under it: not the journal import's running mean, and in full precision."""
        return (self.centring, self.storage) == ("none", "full")


def client(url: str, token: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A client of the LLM gateway at `url`, as caller `ingestion` with its service token (08 §6)."""
    headers = {"Authorization": f"Bearer {token}", "X-Caller": "ingestion"}
    return httpx.Client(base_url=url, headers=headers, timeout=httpx.Timeout(90, connect=5), transport=transport)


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


def vectors(call: Call, profile: Embedding, texts: list[str]) -> list[list[float]]:
    """The passages' vectors."""
    answer = call("POST", "/v1/embeddings", {"model": profile.route, "input": texts, "input_type": "passage"})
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
    try:
        error = response.json()["error"]
        code, retryable = str(error["code"]), bool(error["retryable"])
    except (ValueError, KeyError, TypeError):
        code, retryable = "upstream_error", response.status_code >= 500
    raise JobFailed(code, f"the gateway answered {response.status_code} to {method} {path}", retryable)


def routes_ready(url: str, client: httpx.Client) -> Callable[[], bool]:
    """The worker's `/ready` (02 §9; criterion 6 of 02 §10): true once the gateway's routes report every embedding
    profile bound to a corpus that this worker embeds under, and from then on. While none is bound, true whenever the
    gateway answers. Each job checks its own profile again."""
    passed = False

    def ready() -> bool:
        nonlocal passed
        if passed:
            return True
        call = functools.partial(request, client)  # one request each
        with psycopg.connect(url) as conn:
            configs = [config for (config,) in conn.execute(BOUND)]
        try:
            profiles = [profile for profile in map(Embedding.model_validate, configs) if profile.embeddable]
            if not profiles:
                call("GET", "/v1/routes")
                return True
            for profile in profiles:
                check_route(call, profile)
        except (JobFailed, ValidationError):
            return False
        passed = True
        return True

    return ready
