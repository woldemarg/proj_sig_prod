"""The LLM gateway's client (08 §6): each caller sends its own name and token, asks for passage or query vectors, and
streams a chat completion."""

import functools
import json
from typing import Any

import httpx
import pytest
from ig_common import gateway
from ig_common.worker import JobFailed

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


def chunk(content: str | None = None, finish: str | None = None, usage: dict[str, int] | None = None) -> str:
    delta = {} if content is None else {"content": content}
    body = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m", "route": "summary"}
    body |= {"provider": "stub", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body | ({'usage': usage} if usage else {}))}\n\n"


USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
FAILED = 'event: error\ndata: {"error": {"code": "upstream_error", "message": "cut", "retryable": true}}\n\n'


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        (
            httpx.Response(200, text=chunk("Hel") + chunk("lo.") + chunk(None, "stop", USAGE) + "data: [DONE]\n\n"),
            ("Hello.", "stop", USAGE),
        ),
        (httpx.Response(200, text=chunk(None, "length", USAGE) + "data: [DONE]\n\n"), ("", "length", USAGE)),
        (httpx.Response(200, text=chunk("Hel") + FAILED), ("upstream_error", True)),
        (httpx.Response(200, text=chunk("Hel") + chunk("lo.")), ("upstream_error", True)),  # no last chunk
        (
            httpx.Response(422, json={"error": {"code": "content_rejected", "message": "no", "retryable": False}}),
            ("content_rejected", False),
        ),
        (httpx.Response(502, text="not JSON"), ("upstream_error", True)),
    ],
)
def test_a_streamed_completion_passes_its_text_as_it_comes_and_raises_a_failure_before_or_after_it(
    answer: httpx.Response, found: tuple[Any, ...]
) -> None:
    heard: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        heard.append(json.loads(request.content))
        return answer

    pieces: list[str] = []
    client = gateway.client("http://gateway", "secret", "description", httpx.MockTransport(respond))
    try:
        assert gateway.streamed(client, {"model": "summary", "messages": []}, pieces.append) == found
        assert "".join(pieces) == found[0]
    except JobFailed as failure:
        assert (failure.code, failure.retryable) == found
    assert [body["stream"] for body in heard] == [True]  # one attempt


def test_a_streamed_completion_that_cannot_reach_the_gateway_is_dependency_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = gateway.client("http://gateway", "secret", "description", httpx.MockTransport(refuse))
    with pytest.raises(JobFailed) as raised:
        gateway.streamed(client, {"model": "summary", "messages": []}, print)
    assert (raised.value.code, raised.value.retryable) == ("dependency_unavailable", True)
