"""The LLM gateway's client (08 §6): each caller sends its own name and token, and asks for passage or query vectors."""

import functools
import json

import httpx
from ig_common import gateway

PROFILE = gateway.Embedding(
    route="r", expected_model="m", dimensions=2, normalise=True, centring="none", storage="full"
)


def test_a_caller_names_itself_and_asks_for_query_vectors() -> None:
    heard: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        heard.append(request)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.6, 0.8]}]})

    client = gateway.client("http://gateway", "secret", "navigation", httpx.MockTransport(answer))
    call = functools.partial(gateway.request, client)
    assert gateway.vectors(call, PROFILE, ["a question"], input_type="query") == [[0.6, 0.8]]
    assert gateway.vectors(call, PROFILE, ["a passage"]) == [[0.6, 0.8]]
    assert [(r.headers["X-Caller"], r.headers["Authorization"]) for r in heard] == 2 * [("navigation", "Bearer secret")]
    assert [json.loads(r.content)["input_type"] for r in heard] == ["query", "passage"]


def test_a_caller_bounds_how_long_a_request_may_take() -> None:
    assert gateway.client("http://gateway", "t", "ingestion").timeout == httpx.Timeout(90, connect=5)
    assert gateway.client("http://gateway", "t", "navigation", timeout=0.5).timeout == httpx.Timeout(0.5)
