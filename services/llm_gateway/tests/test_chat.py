"""The LLM gateway's chat on an `anthropic` backend (08 §6, §7, §10 criteria 1, 2, 4, 5 and 6 on chat; PL-62), against
the stub's Messages API over a loopback socket: the adapter is the provider's own SDK client, so it is tested on the
wire it speaks."""

import asyncio
import concurrent.futures
import json
import logging
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import httpx
import httpx2
import pydantic
import pytest
import yaml
from anthropic.types import Message
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_common.http import ApiError
from ig_llm_gateway import api, stub
from ig_llm_gateway import chat as adapter
from ig_llm_gateway.answers import Answer, Empty, Piece
from jsonschema import Draft202012Validator
from loopback import serving
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ENVIRON = {
    "IG_TOKEN_DESCRIPTION": "t-description",
    "IG_TOKEN_INGESTION": "t-ingestion",
    "IG_KEY_FIRST": "k1",
    "IG_KEY_SECOND": "k2",
    "IG_KEY_EMBEDDINGS": "k3",
}
AS_DESCRIPTION = {"Authorization": "Bearer t-description", "X-Caller": "description"}
ASK = {"model": "summary", "messages": [{"role": "user", "content": "three words here"}], "max_tokens": 50}
STREAM = ASK | {"stream": True}
REJECTED = "error:400:invalid_request_error"
CREDIT = "Your credit balance is too low to access the API. Please go to Plans & Billing."
LIMIT = "You have reached your specified API usage limits. You will regain access on 2027-01-01 at 00:00 UTC."
WORKSPACE_LIMIT = LIMIT.replace("specified", "specified workspace")
CONTRACT = Path(__file__).parents[3] / "docs" / "ssd" / "contracts" / "llm-gateway.openapi.yaml"
SCHEMAS = Resource.from_contents(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")), DRAFT202012)


def valid(schema: str, document: Any) -> None:
    """Raises unless `document` is a `schema` of the gateway's contract."""
    registry: Registry = Registry().with_resource("urn:gateway", SCHEMAS)
    Draft202012Validator({"$ref": f"urn:gateway#/components/schemas/{schema}"}, registry=registry).validate(document)


def read(stream: str) -> list[tuple[str | None, Any]]:
    """The events of an event-stream body, `(name, data)`, the data parsed as JSON but `[DONE]`."""
    events = []
    for block in filter(None, stream.split("\n\n")):
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append(
            (fields.get("event"), fields["data"] if fields["data"] == "[DONE]" else json.loads(fields["data"]))
        )
    return events


@pytest.fixture(scope="module")
def provider() -> Iterator[tuple[str, FastAPI]]:
    """The stub on a free loopback port: its address and its app, whose `state.asked` holds the requests it got."""
    app = stub.create(3)
    with serving(app) as url:
        yield url, app


def config(url: str, **route: Any) -> dict[str, Any]:
    """Route `summary` on backend `first` for `description`, `second` another backend of the stub; `route` overrides."""
    return {
        "backends": {
            "first": {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY_FIRST"},
            "second": {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY_SECOND"},
            "embeddings": {"type": "openai", "base_url": f"{url}/v1", "key_variable": "IG_KEY_EMBEDDINGS"},
        },
        "callers": {"description": "IG_TOKEN_DESCRIPTION", "ingestion": "IG_TOKEN_INGESTION"},
        "routes": {
            "summary": {
                "capability": "chat",
                "backend": "first",
                "model": "stub",
                "timeouts": {"connect": 2, "read": 1, "write": 2, "pool": 2},
                "max_concurrency": 2,
                "max_tokens": 1000,
                "effort": "low",
                "thinking": "disabled",
                "callers": ["description"],
            }
            | route,
            "emb": {
                "capability": "embeddings",
                "backend": "embeddings",
                "model": "m",
                "timeouts": {"connect": 2, "read": 2, "write": 2, "pool": 2},
                "max_concurrency": 2,
                "dimensions": 3,
                "normalize": True,
                "max_batch": 4,
                "callers": ["ingestion", "description"],
            },
        },
    }


@pytest.fixture
def chat(provider: tuple[str, FastAPI]) -> Iterator[Any]:
    """`ask(body, **route)`: a gateway's answer on `config(url, **route)` and the requests that reached the stub."""
    url, app = provider

    def ask(body: dict[str, Any] = ASK, **route: Any) -> tuple[Any, list[dict[str, Any]]]:
        gateway = api.create(api.Config.model_validate(config(url, **route)), ENVIRON, 4096)
        with TestClient(gateway) as client:
            app.state.asked.clear()
            response = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=body)
            return response, list(app.state.asked)

    yield ask


def error(response: Any) -> tuple[int, str, bool]:
    body = response.json()["error"]
    return response.status_code, body["code"], body["retryable"]


def test_a_completion_comes_from_one_messages_request_in_the_providers_terms(chat: Any) -> None:
    messages = [
        {"role": "system", "content": "one"},
        {"role": "user", "content": "two words"},
        {"role": "assistant", "content": "three"},
        {"role": "system", "content": "four five"},
        {"role": "user", "content": "six"},
    ]
    response, asked = chat(ASK | {"messages": messages, "temperature": 0.2})
    assert response.status_code == 200
    [sent] = asked
    assert sent["system"] == "one\n\nfour five"  # joined in their order
    assert sent["messages"] == [
        {"role": "user", "content": "two words"},
        {"role": "assistant", "content": "three"},
        {"role": "user", "content": "six"},
    ]
    assert (sent["model"], sent["max_tokens"]) == ("stub", 50)
    assert (sent["thinking"], sent["output_config"]) == ({"type": "disabled"}, {"effort": "low"})
    assert "temperature" not in sent  # the model refuses a value other than its default
    body = response.json()
    assert (body["object"], body["route"], body["provider"], body["model"]) == (
        "chat.completion",
        "summary",
        "first",
        "stub",
    )
    assert body["choices"] == [
        {"index": 0, "message": {"role": "assistant", "content": "An answer to 7 words."}, "finish_reason": "stop"}
    ]
    assert body["usage"] == {"prompt_tokens": 7, "completion_tokens": 5, "total_tokens": 12, "cached_prompt_tokens": 0}


@pytest.mark.parametrize("thinking", ["adaptive", "disabled"])
def test_a_request_without_reasoning_goes_at_the_least_effort_that_every_model_takes(chat: Any, thinking: str) -> None:
    response, [sent] = chat(ASK | {"effort": "none"}, thinking=thinking, effort="high")
    assert (sent["thinking"], sent["output_config"]) == ({"type": thinking}, {"effort": "low"})
    assert response.status_code == 200 and chat(ASK | {"effort": "low"})[0].status_code == 400


def test_the_route_s_adaptive_thinking_is_sent_and_only_text_reaches_the_caller(chat: Any) -> None:
    response, [sent] = chat(model="think", thinking="adaptive", effort="medium")
    assert (sent["thinking"], sent["output_config"]) == ({"type": "adaptive"}, {"effort": "medium"})
    body = response.json()
    assert (body["choices"][0]["message"]["content"], body["choices"][0]["finish_reason"]) == (
        "An answer to 3 words.",
        "stop",
    )
    assert body["usage"]["completion_tokens"] == stub.THINKING + 5  # thinking counts as output


@pytest.mark.parametrize(
    ("model", "cap", "text"),
    [("stub", 2, "An answer"), ("think", stub.THINKING + 1, "An"), ("think", stub.THINKING - 1, "")],
)
def test_an_answer_the_cap_cut_is_length_also_when_no_text_came(chat: Any, model: str, cap: int, text: str) -> None:
    response, asked = chat(ASK | {"max_tokens": cap}, model=model)
    assert (response.status_code, len(asked)) == (200, 1)
    [choice] = response.json()["choices"]
    assert (choice["message"]["content"], choice["finish_reason"]) == (text, "length")


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("refuse", (422, "content_rejected", False)),
        ("empty", (422, "content_rejected", False)),  # no fallback left
        ("error:400:invalid_request_error", (400, "invalid_request", False)),
        (f"{REJECTED}::{CREDIT}", (502, "upstream_error", False)),  # an account without credit, as a 402 is
        (f"{REJECTED}::{LIMIT}", (429, "rate_limited", False)),  # a limit the account's owner set, as the provider's is
        (f"{REJECTED}::{WORKSPACE_LIMIT}", (429, "rate_limited", False)),
        (f"{REJECTED}::messages.0: {CREDIT} {LIMIT}", (400, "invalid_request", False)),  # quoted from the request
        ("error:413:request_too_large", (400, "invalid_request", False)),
        ("error:401:authentication_error", (502, "upstream_error", False)),  # the gateway's configuration
        ("error:402:billing_error", (502, "upstream_error", False)),
        ("error:403:permission_error", (502, "upstream_error", False)),
        ("error:404:not_found_error", (502, "upstream_error", False)),
        ("error:429:rate_limit_error", (429, "rate_limited", True)),
        ("error:429:rate_limit_error:enforced_spend_limit_reached", (429, "rate_limited", False)),
        ("error:429:rate_limit_error:contract_spend_limit_reached", (429, "rate_limited", False)),
        ("error:500:api_error", (502, "upstream_error", True)),
        ("error:529:overloaded_error", (502, "upstream_error", True)),
        ("error:504:timeout_error", (504, "upstream_timeout", True)),
        ("error:413:", (400, "invalid_request", False)),  # a status without the provider's type, as a proxy answers
        ("error:401:", (502, "upstream_error", False)),
        ("error:429:", (429, "rate_limited", True)),
        ("error:504:", (504, "upstream_timeout", True)),
        ("slow", (504, "upstream_timeout", True)),  # past the route's read timeout
        ("shapeless", (502, "upstream_error", True)),  # the SDK checks no shape
        ("plain", (502, "upstream_error", True)),
    ],
)
def test_a_provider_answer_maps_to_its_error_after_exactly_one_attempt(
    chat: Any, model: str, expected: tuple[int, str, bool]
) -> None:  # the table of 08 §6, and acceptance criterion 6
    response, asked = chat(model=model)
    assert (error(response), len(asked)) == (expected, 1)


@pytest.mark.parametrize(
    ("kind", "said", "expected"),
    [
        ("invalid_request_error", "the provider's error", ("invalid_request", None)),  # None: the code's own (10 §7)
        ("invalid_request_error", CREDIT, ("upstream_error", False)),
        ("invalid_request_error", LIMIT, ("rate_limited", False)),
        ("request_too_large", "the provider's error", ("invalid_request", None)),
        ("authentication_error", "the provider's error", ("upstream_error", False)),
        ("rate_limit_error", "the provider's error", ("rate_limited", True)),
        ("timeout_error", "the provider's error", ("upstream_timeout", None)),
        ("overloaded_error", "the provider's error", ("upstream_error", None)),
    ],
)
def test_an_error_inside_a_stream_maps_without_its_status(
    kind: str, said: str, expected: tuple[str, bool | None]
) -> None:
    response = httpx2.Response(200, request=httpx2.Request("POST", "http://provider/v1/messages"))  # the stream's
    body = {"type": "error", "error": {"type": kind, "message": said}}
    mapped = adapter.failure(anthropic.APIStatusError("an error event", response=response, body=body), "first")
    assert (mapped.code, mapped.retryable, mapped.details) == (*expected, None)  # no status: the stream's is 200


def provided(stop: str, text: str, **usage: int) -> Message:
    """A provider's message, for what the stub never answers."""
    used = {"input_tokens": 10, "output_tokens": 3} | usage
    content = [{"type": "text", "text": text}] if text else []
    message = {"id": "m", "type": "message", "role": "assistant", "model": "stub", "stop_reason": stop, "usage": used}
    return Message.model_validate(message | {"content": content})


def test_cached_input_counts_in_the_prompt_and_its_reads_are_reported() -> None:
    message = provided("end_turn", "An answer.", cache_read_input_tokens=5, cache_creation_input_tokens=2)
    expected = {"prompt_tokens": 17, "completion_tokens": 3, "total_tokens": 20, "cached_prompt_tokens": 5}
    assert adapter.answered(message, "first", tools=False).usage == expected


@pytest.mark.parametrize(
    ("stop", "text", "finish"),
    [
        ("stop_sequence", "An answer", "stop"),
        ("model_context_window_exceeded", "", "length"),
        ("pause_turn", "An answer", "length"),  # a turn that did not finish
        ("tool_use", "An answer", "length"),
    ],
)
def test_a_stop_sequence_is_a_stop_and_a_full_context_window_or_an_unfinished_turn_a_length(
    stop: str, text: str, finish: str
) -> None:
    assert adapter.answered(provided(stop, text), "first", tools=False).finish == finish


def test_an_unfinished_turn_without_text_is_an_empty_completion() -> None:
    with pytest.raises(Empty):
        adapter.answered(provided("pause_turn", ""), "first", tools=False)


def test_a_provider_429_reaches_the_caller_as_429_with_retry_after(chat: Any) -> None:  # acceptance criterion 2
    response, _ = chat(model="error:429:rate_limit_error")
    assert (response.status_code, response.headers["Retry-After"]) == (429, "7")


def test_a_provider_that_cannot_be_reached_is_an_upstream_error() -> None:
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{closed.getsockname()[1]}"  # a port nothing listens on once it is closed
    routes = config(url, timeouts={"connect": 30, "read": 1, "write": 1, "pool": 1})  # refused, not timed out
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        response = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK)
    assert error(response) == (502, "upstream_error", True)


@pytest.mark.parametrize("failing", ["error:500:api_error", f"{REJECTED}::{CREDIT}", "slow", "empty", "shapeless"])
def test_the_fallback_answers_after_a_failure_before_any_output_and_is_named(chat: Any, failing: str) -> None:
    response, asked = chat(model=failing, fallback=[{"backend": "second", "model": "stub"}])  # acceptance criterion 4
    assert response.status_code == 200
    assert [sent["model"] for sent in asked] == [failing, "stub"]  # one attempt per backend
    assert (response.json()["provider"], response.json()["model"]) == ("second", "stub")


def test_a_fallback_s_answer_is_logged_as_its_own_and_the_failure_counted_by_backend(
    provider: Any, caplog: pytest.LogCaptureFixture
) -> None:  # 08 §4
    url, _ = provider
    caplog.set_level(logging.INFO)
    routes = config(url, model="error:500:api_error", fallback=[{"backend": "second", "model": "stub"}])
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        assert client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK).status_code == 200
        metrics = client.get("/metrics").text.splitlines()
    [line] = [record for record in caplog.records if record.getMessage().startswith("chat ")]
    [warning] = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert "provider=second model=stub outcome=ok" in line.getMessage()
    assert warning.correlation_id == line.correlation_id
    assert 'ig_gateway_upstream_errors_total{backend="first",outcome="upstream_error"} 1' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


def test_no_message_text_reaches_the_log(provider: Any, caplog: pytest.LogCaptureFixture) -> None:  # 08 §4
    url, _ = provider
    caplog.set_level(logging.DEBUG)  # where the SDK logs a request's body
    messages = [{"role": "system", "content": "confidential-a"}, {"role": "user", "content": "confidential-b"}]
    with TestClient(api.create(api.Config.model_validate(config(url)), ENVIRON, 4096)) as client:
        assert client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK | {"messages": messages}).is_success
    logged = " ".join(record.getMessage() for record in caplog.records)
    libraries = {record.name.partition(".")[0] for record in caplog.records}
    assert not libraries & {"httpx", "httpcore", "httpx2", "httpcore2"}  # they name the provider's address (11 §4)
    assert "chat route=summary" in logged and "confidential" not in logged and "An answer" not in logged


@pytest.mark.parametrize("body", [ASK, STREAM])
@pytest.mark.parametrize(
    ("model", "told"),
    [
        (f"{REJECTED}::{CREDIT}", f"status=400 type=invalid_request_error code=None request=req_stub: {CREDIT}"),
        (f"{REJECTED}::{LIMIT}", f"status=400 type=invalid_request_error code=None request=req_stub: {LIMIT}"),
        (
            "error:404:not_found_error::model: no-such-model",
            "status=404 type=not_found_error code=None request=req_stub: model: no-such-model",
        ),
        (
            f"error:429:rate_limit_error:enforced_spend_limit_reached:{LIMIT}",
            f"status=429 type=rate_limit_error code=enforced_spend_limit_reached request=req_stub: {LIMIT}",
        ),
        (  # one about the request may quote it, one about the key the key: the position alone, or nothing
            f"{REJECTED}::messages.1.content.0: 'confidential' is no value",
            "status=400 type=invalid_request_error code=None request=req_stub: messages.1.content.0",
        ),
        (
            f"{REJECTED}:organization_on_hold:confidential",
            "status=400 type=invalid_request_error code=organization_on_hold request=req_stub: withheld",
        ),
        (
            "error:401:authentication_error::the key confidential is unknown",
            "status=401 type=authentication_error code=None request=req_stub: withheld",
        ),
        ("error:422:::confidential", "status=422 type= code=None request=req_stub: withheld"),  # as a proxy answers
    ],
)
def test_a_refused_request_is_logged_with_the_provider_s_reason_and_nothing_that_may_quote_it(
    provider: Any, caplog: pytest.LogCaptureFixture, body: dict[str, Any], model: str, told: str
) -> None:  # 08 §4
    url, _ = provider
    caplog.set_level(logging.INFO)
    with TestClient(api.create(api.Config.model_validate(config(url, model=model)), ENVIRON, 4096)) as client:
        response = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=body)
    [warning] = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert warning.getMessage() == f"backend first answered with an error: {told}"
    assert warning.correlation_id == response.json()["error"]["correlation_id"]


def test_a_chat_route_at_its_concurrency_limit_answers_429_without_reaching_a_provider(provider: Any) -> None:
    url, app = provider
    routes = config(url, model="slow", max_concurrency=1)
    with (
        TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client,
        concurrent.futures.ThreadPoolExecutor(1) as pool,
    ):
        app.state.asked.clear()
        first = pool.submit(client.post, "/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK)
        deadline = time.monotonic() + 5
        while not app.state.asked and time.monotonic() < deadline:  # the first request is with the provider
            time.sleep(0.01)
        second = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK)
        malformed = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK | {"max_tokens": 1001})
        asked = len(app.state.asked)
        assert error(first.result(timeout=30)) == (504, "upstream_timeout", True)
        metrics = client.get("/metrics").text.splitlines()
    assert (error(second), second.headers["Retry-After"], asked) == ((429, "rate_limited", True), "1", 1)
    assert error(malformed) == (400, "invalid_request", False)  # the limit is checked last: no retry for it
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


def scope(body: bytes) -> dict[str, Any]:
    """The ASGI scope of a chat completion of `body` from `description`, to call the gateway's app without a server."""
    headers = AS_DESCRIPTION | {"Content-Type": "application/json", "Content-Length": str(len(body))}
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "root_path": "",
        "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
        "client": ("caller", 1),
        "server": ("gateway", 80),
    }


async def metrics_of(gateway: FastAPI) -> list[str]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway), base_url="http://gateway") as client:
        return (await client.get("/metrics")).text.splitlines()


def test_a_caller_that_leaves_ends_its_request_and_frees_its_place(provider: Any) -> None:  # rule 5 of 08 §7
    url, app = provider
    gateway = api.create(api.Config.model_validate(config(url, model="slow")), ENVIRON, 4096)
    body = json.dumps(ASK).encode()

    async def scenario() -> list[str]:
        incoming = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive() -> dict[str, Any]:
            if incoming:
                return incoming.pop()
            while not app.state.asked:  # the caller leaves once the provider has the request
                await asyncio.sleep(0.01)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            pass

        app.state.asked.clear()
        await asyncio.wait_for(gateway(scope(body), receive, send), 0.9)  # before the route's read timeout
        return await metrics_of(gateway)

    metrics = asyncio.run(scenario())
    assert 'ig_gateway_requests_total{route="summary",caller="description",outcome="cancelled"} 1' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


@pytest.mark.parametrize(
    ("failing", "expected"),
    [
        ("refuse", (422, "content_rejected", False)),
        ("error:400:invalid_request_error", (400, "invalid_request", False)),
        ("error:429:rate_limit_error", (429, "rate_limited", True)),
    ],
)
def test_a_refusal_a_rejected_request_or_a_rate_limit_is_not_tried_again_elsewhere(
    chat: Any, failing: str, expected: tuple[int, str, bool]
) -> None:
    response, asked = chat(model=failing, fallback=[{"backend": "second", "model": "stub"}])
    assert (error(response), [sent["model"] for sent in asked]) == (expected, [failing])


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]}, "ends with a user"),
        ({"messages": [{"role": "system", "content": "a"}]}, "ends with a user"),
        ({"max_tokens": None}, "needs max_tokens"),
        ({"max_tokens": 1001}, "max_tokens up to 1000"),  # the route's cap (08 §4)
        ({"max_tokens": 1001, "stream": True}, "max_tokens up to 1000"),  # a plain error: nothing streamed yet
        ({"model": "emb"}, "serves embeddings"),
    ],
)
def test_a_request_the_provider_would_refuse_is_invalid_and_reaches_no_provider(
    chat: Any, change: dict[str, Any], refusal: str
) -> None:
    response, asked = chat({k: v for k, v in (ASK | change).items() if v is not None})
    assert (error(response), asked) == ((400, "invalid_request", False), [])
    assert refusal in response.json()["error"]["message"]


def test_a_chat_route_is_no_embeddings_route_and_an_unknown_one_is_not_found(chat: Any, provider: Any) -> None:
    url, app = provider
    with TestClient(api.create(api.Config.model_validate(config(url)), ENVIRON, 4096)) as client:
        app.state.asked.clear()
        wrong = client.post(
            "/v1/embeddings", headers=AS_DESCRIPTION, json={"model": "summary", "input": "a", "input_type": "query"}
        )
        unknown = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK | {"model": "nope"})
        other = client.post(
            "/v1/chat/completions", headers={"Authorization": "Bearer t-ingestion", "X-Caller": "ingestion"}, json=ASK
        )
    assert (error(wrong), error(unknown), error(other)) == (
        (400, "invalid_request", False),
        (404, "not_found", False),  # acceptance criterion 1
        (403, "forbidden", False),
    )
    assert not app.state.asked


def test_the_gateway_is_ready_with_a_chat_route_whose_key_the_provider_refuses(provider: Any) -> None:
    url, app = provider
    routes = config(url, model="error:401:authentication_error")
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        app.state.asked.clear()
        ready = client.get("/ready")
        assert not app.state.asked  # a chat route has no start-up probe
        response = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK)
    assert (ready.status_code, error(response)) == (200, (502, "upstream_error", False))


def test_the_token_usage_of_a_completion_is_in_its_response_and_in_the_metrics(provider: Any) -> None:  # criterion 5
    url, _ = provider
    with TestClient(api.create(api.Config.model_validate(config(url)), ENVIRON, 4096)) as client:
        used = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=ASK).json()["usage"]["total_tokens"]
        metrics = client.get("/metrics").text.splitlines()
    assert f'ig_gateway_tokens_total{{route="summary",caller="description"}} {used}' in metrics
    assert 'ig_gateway_requests_total{route="summary",caller="description",outcome="ok"} 1' in metrics


def test_a_chat_route_says_what_it_resolves_to(provider: Any) -> None:
    url, _ = provider
    with TestClient(api.create(api.Config.model_validate(config(url)), ENVIRON, 4096)) as client:
        routes = client.get("/v1/routes", headers=AS_DESCRIPTION).json()["routes"]
    assert routes[0] == {
        "route": "summary",
        "capability": "chat",
        "provider": "first",
        "model": "stub",
        "max_tokens": 1000,
    }


def test_an_agent_s_route_says_its_model_s_window_and_answers_the_agent(provider: Any) -> None:  # docs/agent/04 §6.3
    url, _ = provider
    routes = config(url, callers=["agent"], context_tokens=9000)
    routes["callers"]["agent"] = "IG_TOKEN_AGENT"
    environ = ENVIRON | {"IG_TOKEN_AGENT": "t-agent"}
    as_agent = {"Authorization": "Bearer t-agent", "X-Caller": "agent"}
    with TestClient(api.create(api.Config.model_validate(routes), environ, 4096)) as client:
        [listed] = client.get("/v1/routes", headers=as_agent).json()["routes"]
        answered = client.post("/v1/chat/completions", headers=as_agent, json=ASK)
    valid("Route", listed)
    assert (listed["max_tokens"], listed["context_tokens"], answered.status_code) == (1000, 9000, 200)


@pytest.mark.parametrize(
    ("route", "refusal"),
    [
        ({"fallback": [{"backend": "nope", "model": "m"}]}, "unknown backend nope"),
        ({"thinking": "disabled", "effort": "max"}, "disabled up to effort high"),
        ({"dimensions": 3}, "Extra inputs are not permitted"),
        ({"callers": ["description", "agent"]}, "a route for agent needs context_tokens"),
        ({"context_tokens": 0}, "greater than or equal to 1"),
    ],
)
def test_a_chat_route_the_provider_or_the_file_cannot_serve_is_refused(route: dict[str, Any], refusal: str) -> None:
    with pytest.raises(pydantic.ValidationError, match=refusal):
        api.Config.model_validate(config("http://unused", **route))
    routes = config("http://unused")
    routes["backends"]["first"]["type"] = "vertex"
    with pytest.raises(pydantic.ValidationError, match="needs a backend of type anthropic or openai"):
        api.Config.model_validate(routes)
    routes = config("http://unused")
    routes["routes"]["emb"]["backend"] = "first"
    with pytest.raises(pydantic.ValidationError, match="needs a backend of type openai"):
        api.Config.model_validate(routes)


def test_a_variable_of_the_routes_file_is_its_value_and_an_unset_one_refuses_the_start(tmp_path: Path) -> None:
    routes = config("${IG_TEST_CHAT_URL}", model="${IG_TEST_CHAT_MODEL}")
    path = tmp_path / "routes.json"
    path.write_text(json.dumps(routes), encoding="utf-8")
    loaded = api.load(path, {"IG_TEST_CHAT_URL": "http://provider", "IG_TEST_CHAT_MODEL": '{"a": 1}'})
    assert loaded.backends["first"].base_url == "http://provider"
    assert loaded.routes["summary"].model == '{"a": 1}'  # a value stays a value
    with pytest.raises(SystemExit, match="IG_TEST_CHAT_MODEL is not set") as refused:
        api.load(path, {"IG_TEST_CHAT_URL": "http://provider", "IG_TEST_CHAT_MODEL": " "})
    assert "provider" not in str(refused.value)


def test_a_variable_s_name_is_never_expanded_so_a_slip_cannot_print_a_key(tmp_path: Path) -> None:
    routes = config("http://provider")
    routes["backends"]["first"]["key_variable"] = "${IG_KEY_FIRST}"  # the value where its name belongs
    path = tmp_path / "routes.json"
    path.write_text(json.dumps(routes), encoding="utf-8")
    with pytest.raises(SystemExit, match=r"\$\{IG_KEY_FIRST\} is not set") as refused:
        api.create(api.load(path, ENVIRON), ENVIRON, 4096)
    assert ENVIRON["IG_KEY_FIRST"] not in str(refused.value)


@pytest.mark.parametrize("path", sorted((Path(__file__).parents[3] / "deploy" / "compose").glob("gateway*.json")))
def test_every_routes_file_of_the_compose_project_loads(path: Path) -> None:
    named = set(api.VARIABLE.findall(path.read_text(encoding="utf-8")))
    raw = json.loads(path.read_text(encoding="utf-8"))
    named |= {backend["key_variable"] for backend in raw["backends"].values()} | set(raw["callers"].values())
    values = {name: f"value-{name}" for name in named} | {"IG_AGENT_CONTEXT_TOKENS": "200000"}
    routes = api.load(path, values).routes
    assert routes and all(route.context_tokens == 200000 for name, route in routes.items() if name == "agent")


def test_a_stream_is_the_completion_in_chunks_of_the_contract_with_the_usage_last_then_done(chat: Any) -> None:
    whole, _ = chat(model="think", thinking="adaptive")
    response, asked = chat(STREAM, model="think", thinking="adaptive")
    assert (response.status_code, response.headers["Content-Type"].split(";")[0]) == (200, "text/event-stream")
    assert (len(asked), asked[0]["stream"]) == (1, True)
    *chunks, done = read(response.text)
    assert done == (None, "[DONE]")
    for name, chunk in chunks:
        assert name is None
        valid("ChatChunk", chunk)
    assert [chunk["choices"][0]["delta"].get("role") for _, chunk in chunks] == ["assistant"] + [None] * (
        len(chunks) - 1
    )
    text = "".join(chunk["choices"][0]["delta"].get("content", "") for _, chunk in chunks)
    assert text == whole.json()["choices"][0]["message"]["content"]  # the thinking deltas never reach the caller
    assert len(chunks) > 2  # a chunk per word as the provider sent it, and the closing one
    *body, (_, last) = chunks
    assert all("usage" not in chunk and "finish_reason" not in chunk["choices"][0] for _, chunk in body)
    assert (last["choices"][0]["finish_reason"], last["usage"]) == ("stop", whole.json()["usage"])
    named = {(c["id"], c["model"], c["route"], c["provider"], c["created"]) for _, c in chunks}
    assert named == {(chunks[0][1]["id"], "think", "summary", "first", chunks[0][1]["created"])}
    assert chunks[0][1]["id"].startswith("msg_")  # the provider's message


def test_the_provider_s_recorded_stream_passes_the_gateway_as_the_provider_answered_it(chat: Any) -> None:
    response, _ = chat(STREAM, model="recorded")  # the smoke's request, replayed by the stub (08 §10)
    *chunks, done = read(response.text)
    for _, chunk in chunks:
        valid("ChatChunk", chunk)
    text = "".join(chunk["choices"][0]["delta"].get("content", "") for _, chunk in chunks)
    *_, (_, last) = chunks
    assert (text, last["choices"][0]["finish_reason"], done) == (
        "one, two, three, four, five",
        "stop",
        (None, "[DONE]"),
    )
    assert last["usage"] == {
        "prompt_tokens": 28,
        "completion_tokens": 11,
        "total_tokens": 39,
        "cached_prompt_tokens": 0,
    }
    assert {(chunk["id"], chunk["model"]) for _, chunk in chunks} == {("msg_recorded", "claude-haiku-5-5")}


def test_a_stream_cut_before_any_text_is_one_closing_chunk_with_length_and_the_usage(chat: Any) -> None:
    response, _ = chat(STREAM | {"max_tokens": stub.THINKING - 1}, model="think")
    [(_, chunk), done] = read(response.text)
    valid("ChatChunk", chunk)
    assert chunk["choices"] == [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": "length"}]
    assert (chunk["usage"]["completion_tokens"], done) == (stub.THINKING - 1, (None, "[DONE]"))


@pytest.mark.parametrize(
    ("failing", "expected", "falls_back"),
    [
        ("error:500:api_error", (502, "upstream_error", True), True),
        ("fail-first", (502, "upstream_error", True), True),  # an error event before any text
        ("empty", (422, "content_rejected", False), True),
        ("slow", (504, "upstream_timeout", True), True),
        ("refuse", (422, "content_rejected", False), False),
        ("error:429:rate_limit_error", (429, "rate_limited", True), False),
    ],
)
def test_a_failure_before_the_first_text_is_a_plain_error_and_the_fallback_may_answer(
    chat: Any, failing: str, expected: tuple[int, str, bool], falls_back: bool
) -> None:  # 08 §6, §7 rule 3
    response, asked = chat(STREAM, model=failing)
    assert (error(response), len(asked)) == (expected, 1)
    response, asked = chat(STREAM, model=failing, fallback=[{"backend": "second", "model": "stub"}])
    if falls_back:
        assert [sent["model"] for sent in asked] == [failing, "stub"]
        assert {chunk["provider"] for name, chunk in read(response.text)[:-1]} == {"second"}
    else:
        assert (error(response), len(asked)) == (expected, 1)


@pytest.mark.parametrize(
    ("failing", "code"),
    [("break", "upstream_error"), ("fail", "upstream_error"), ("late-refusal", "content_rejected")],
)
def test_a_failure_after_the_first_chunk_is_an_error_event_without_done_and_no_fallback(
    provider: Any, failing: str, code: str
) -> None:
    url, app = provider
    routes = config(url, model=failing, fallback=[{"backend": "second", "model": "stub"}])
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        app.state.asked.clear()
        response = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=STREAM)
        asked, metrics = list(app.state.asked), client.get("/metrics").text.splitlines()
    assert f'ig_gateway_upstream_errors_total{{backend="first",outcome="{code}"}} 1' in metrics  # 08 §4
    events = read(response.text)
    assert (response.status_code, len(asked)) == (200, 1)  # too late for the next backend
    (_, first), *_, (name, failure) = events
    assert (first["choices"][0]["delta"], name) == ({"role": "assistant", "content": "An"}, "error")
    valid("ErrorResponse", failure)
    assert (failure["error"]["code"], failure["error"]["correlation_id"]) == (
        code,
        response.headers["X-Correlation-Id"],
    )
    assert (None, "[DONE]") not in events


def test_a_stream_is_logged_as_the_backend_that_answered_and_counted_with_its_time_to_first_token(
    provider: Any, caplog: pytest.LogCaptureFixture
) -> None:  # 08 §4
    url, _ = provider
    caplog.set_level(logging.INFO)
    routes = config(url, model="fail-first", fallback=[{"backend": "second", "model": "stub"}])
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        used = read(client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=STREAM).text)[-2][1]["usage"]
        failed = client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=STREAM | {"max_tokens": 1001})
        metrics = client.get("/metrics").text.splitlines()
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith("chat ")]
    assert "provider=second model=stub outcome=ok" in lines[0] and f"tokens={used['total_tokens']}" in lines[0]
    told = "backend first answered with an error: status=200 type=overloaded_error code=None request=None: withheld"
    assert told in caplog.messages  # an error inside a stream, which has the stream's status
    assert (error(failed), "outcome=invalid_request" in lines[1]) == ((400, "invalid_request", False), True)
    assert 'ig_gateway_first_tokens_total{route="summary",caller="description"} 1' in metrics
    [seconds] = [line for line in metrics if line.startswith("ig_gateway_first_token_seconds_total{")]
    assert 0 < float(seconds.split()[-1]) < 5
    assert f'ig_gateway_tokens_total{{route="summary",caller="description"}} {used["total_tokens"]}' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


TOOL = {"name": "list", "description": "What there is.", "parameters": {"type": "object", "properties": {}}}


@pytest.mark.parametrize("more", [{}, {"tools": [{"type": "function", "function": TOOL}]}])
def test_a_stream_s_first_chunk_comes_as_the_text_does_and_a_caller_that_leaves_ends_the_upstream_call(
    provider: Any, more: dict[str, Any]
) -> None:  # rule 5 of 08 §7; the provider pauses after its first word until its reader leaves
    url, app = provider
    routes = config(url, model="pause", timeouts={"connect": 2, "read": 10, "write": 2, "pool": 2})
    gateway = api.create(api.Config.model_validate(routes), ENVIRON, 4096)
    app.state.left.clear()
    with serving(gateway) as address, httpx.Client(base_url=address, timeout=5) as client:
        with client.stream("POST", "/v1/chat/completions", headers=AS_DESCRIPTION, json=STREAM | more) as response:
            first = next(response.iter_lines())  # while the provider waits
        assert app.state.left.wait(5)  # the gateway closed the provider's stream
        deadline, metrics = time.monotonic() + 5, ""
        while "cancelled" not in metrics and time.monotonic() < deadline:
            metrics = client.get("/metrics").text
    assert json.loads(first.removeprefix("data: "))["choices"][0]["delta"] == {"role": "assistant", "content": "An"}
    assert 'ig_gateway_requests_total{route="summary",caller="description",outcome="cancelled"} 1' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


def test_a_caller_that_leaves_before_the_first_chunk_ends_the_stream_at_once(provider: Any) -> None:
    url, _ = provider  # the provider answers after two seconds
    routes = config(url, model="slow", timeouts={"connect": 2, "read": 10, "write": 2, "pool": 2})
    gateway = api.create(api.Config.model_validate(routes), ENVIRON, 4096)
    with serving(gateway) as address, httpx.Client(base_url=address, timeout=5) as client:
        with pytest.raises(httpx.ReadTimeout):
            client.post("/v1/chat/completions", headers=AS_DESCRIPTION, json=STREAM, timeout=0.3)
        deadline, metrics = time.monotonic() + 1, ""  # well before the provider's answer
        while "cancelled" not in metrics and time.monotonic() < deadline:
            metrics = client.get("/metrics").text
    assert 'ig_gateway_requests_total{route="summary",caller="description",outcome="cancelled"} 1' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


def test_a_stream_whose_handler_is_stopped_before_the_first_chunk_ends_its_upstream_call(provider: Any) -> None:
    url, app = provider  # the provider answers after two seconds; a server that stops cancels its handlers
    routes = config(url, model="slow", timeouts={"connect": 2, "read": 10, "write": 2, "pool": 2})
    gateway = api.create(api.Config.model_validate(routes), ENVIRON, 4096)
    body = json.dumps(STREAM).encode()

    async def scenario() -> list[str]:
        incoming = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive() -> dict[str, Any]:
            if incoming:
                return incoming.pop()
            await asyncio.Event().wait()  # the caller stays
            raise AssertionError

        async def send(message: dict[str, Any]) -> None:
            pass

        app.state.asked.clear()
        handler = asyncio.ensure_future(gateway(scope(body), receive, send))
        while not app.state.asked:
            await asyncio.sleep(0.01)
        handler.cancel()
        await asyncio.wait((handler,))
        deadline, metrics = time.monotonic() + 1, []  # well before the provider's answer
        while 'ig_gateway_in_flight{route="summary"} 0' not in metrics and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
            metrics = await metrics_of(gateway)
        return metrics

    metrics = asyncio.run(scenario())
    assert 'ig_gateway_requests_total{route="summary",caller="description",outcome="cancelled"} 1' in metrics
    assert 'ig_gateway_in_flight{route="summary"} 0' in metrics


def pieces(events: list[dict[str, Any]]) -> list[Piece]:
    """What the adapter gives of a provider's stream that is `events`, for what the stub never sends."""
    sent = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
    answer = httpx2.Response(200, text=sent, headers={"content-type": "text/event-stream"})
    carried = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: answer))
    sdk = anthropic.AsyncAnthropic(api_key="k", base_url="http://p", max_retries=0, http_client=carried)
    call = adapter.Call(
        "m", "low", "disabled", {"connect": 1, "read": 1, "write": 1, "pool": 1}, "", [], 10, [], "auto", "c"
    )

    async def streamed() -> list[Piece]:
        return [piece async for piece in adapter.streamed(sdk, "first", call)]

    return asyncio.run(streamed())


def test_a_thinking_that_the_provider_shows_unasked_is_no_piece_of_a_stream_without_tools() -> None:
    asked = {"model": "think", "max_tokens": 90, "messages": [{"role": "user", "content": "a b c"}]}
    answer = stub.message(asked | {"thinking": {"type": "adaptive", "display": "summarized"}})
    assert isinstance(answer, dict)
    assert any(data.get("delta", {}).get("thinking") for _, data in stub.events(answer))
    *shown, last = pieces([data for _, data in stub.events(answer)])
    assert shown and all(piece.text and not piece.reasoning for piece in shown) and isinstance(last, Answer)


def test_a_stream_s_usage_takes_the_input_counts_its_end_reports_and_else_those_of_its_start() -> None:
    answer = stub.message({"model": "m", "max_tokens": 10, "messages": [{"role": "user", "content": "a b c"}]})
    assert isinstance(answer, dict)
    sent = [data for _, data in stub.events(answer)]
    *_, last = pieces(sent)
    assert isinstance(last, Answer)
    assert last.usage == {"prompt_tokens": 3, "completion_tokens": 5, "total_tokens": 8, "cached_prompt_tokens": 0}
    sent[-2]["usage"] |= {"input_tokens": 4, "cache_read_input_tokens": 2}  # the message_delta's
    *_, last = pieces(sent)
    assert isinstance(last, Answer)
    assert last.usage == {"prompt_tokens": 6, "completion_tokens": 5, "total_tokens": 11, "cached_prompt_tokens": 2}


@pytest.mark.parametrize("cut", ["no start", "no stop"])
def test_a_stream_without_its_message_s_start_or_stop_is_an_upstream_error(cut: str) -> None:
    answer = stub.message({"model": "m", "max_tokens": 10, "messages": [{"role": "user", "content": "a b c"}]})
    assert isinstance(answer, dict)
    sent = [data for _, data in stub.events(answer)]
    with pytest.raises(ApiError) as failed:
        pieces(sent[1:] if cut == "no start" else sent[:-2])
    assert failed.value.code == "upstream_error"


@pytest.mark.parametrize("name", ["", "missing.json"])
def test_a_routes_path_that_is_no_file_says_what_chooses_it(tmp_path: Path, name: str) -> None:
    """Docker mounts a folder where a file of a mistaken name was asked for."""
    with pytest.raises(SystemExit) as refused:
        api.load(tmp_path / name, {})
    said = str(refused.value)
    assert "IG_EMBEDDER" in said and "IG_CHAT_PROVIDER" in said and "`anthropic` or `openrouter`" in said
