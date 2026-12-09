"""The LLM gateway's chat on an `anthropic` backend (08 §6, §7, §10 criteria 1, 2, 4, 5 and 6 on chat; PL-62), against
the stub's Messages API over a loopback socket: the adapter is the provider's own SDK client, so it is tested on the
wire it speaks."""

import json
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pydantic
import pytest
import uvicorn
from anthropic.types import Message
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_llm_gateway import api, stub
from ig_llm_gateway import chat as adapter

ENVIRON = {
    "IG_TOKEN_DESCRIPTION": "t-description",
    "IG_TOKEN_INGESTION": "t-ingestion",
    "IG_KEY_FIRST": "k1",
    "IG_KEY_SECOND": "k2",
    "IG_KEY_EMBEDDINGS": "k3",
}
AS_DESCRIPTION = {"Authorization": "Bearer t-description", "X-Caller": "description"}
ASK = {"model": "summary", "messages": [{"role": "user", "content": "three words here"}], "max_tokens": 50}


@pytest.fixture(scope="module")
def provider() -> Iterator[tuple[str, FastAPI]]:
    """The stub on a free loopback port: its address and its app, whose `state.asked` holds the requests it got."""
    app = stub.create(3)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}", app
    server.should_exit = True
    thread.join(10)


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
        ("error:413:request_too_large", (400, "invalid_request", False)),
        ("error:401:authentication_error", (502, "upstream_error", False)),  # the gateway's configuration
        ("error:402:billing_error", (502, "upstream_error", False)),
        ("error:403:permission_error", (502, "upstream_error", False)),
        ("error:404:not_found_error", (502, "upstream_error", False)),
        ("error:429:rate_limit_error", (429, "rate_limited", True)),
        ("error:429:rate_limit_error:enforced_spend_limit_reached", (429, "rate_limited", False)),
        ("error:500:api_error", (502, "upstream_error", True)),
        ("error:529:overloaded_error", (502, "upstream_error", True)),
        ("error:504:timeout_error", (504, "upstream_timeout", True)),
        ("error:413:", (400, "invalid_request", False)),  # a status without the provider's type, as a proxy answers
        ("error:401:", (502, "upstream_error", False)),
        ("error:429:", (429, "rate_limited", True)),
        ("error:504:", (504, "upstream_timeout", True)),
        ("slow", (504, "upstream_timeout", True)),  # past the route's read timeout
    ],
)
def test_a_provider_answer_maps_to_its_error_after_exactly_one_attempt(
    chat: Any, model: str, expected: tuple[int, str, bool]
) -> None:  # the table of 08 §6, and acceptance criterion 6
    response, asked = chat(model=model)
    assert (error(response), len(asked)) == (expected, 1)


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("invalid_request_error", ("invalid_request", None)),  # None: the code's own (10 §7)
        ("request_too_large", ("invalid_request", None)),
        ("authentication_error", ("upstream_error", False)),
        ("rate_limit_error", ("rate_limited", True)),
        ("timeout_error", ("upstream_timeout", None)),
        ("overloaded_error", ("upstream_error", None)),
    ],
)
def test_an_error_inside_a_stream_maps_by_its_type_alone(kind: str, expected: tuple[str, bool | None]) -> None:
    response = httpx2.Response(200, request=httpx2.Request("POST", "http://provider/v1/messages"))  # the stream's
    body = {"type": "error", "error": {"type": kind, "message": "the provider's error"}}
    mapped = adapter.failure(anthropic.APIStatusError("an error event", response=response, body=body), "first")
    assert (mapped.code, mapped.retryable) == expected


def test_cached_input_counts_in_the_prompt_and_its_reads_are_reported() -> None:  # the stub caches nothing
    usage = {"input_tokens": 10, "output_tokens": 3, "cache_read_input_tokens": 5, "cache_creation_input_tokens": 2}
    message = Message.model_validate(
        {"id": "m", "type": "message", "role": "assistant", "model": "stub", "stop_reason": "end_turn", "usage": usage}
        | {"content": [{"type": "text", "text": "An answer."}]}
    )
    expected = {"prompt_tokens": 17, "completion_tokens": 3, "total_tokens": 20, "cached_prompt_tokens": 5}
    assert adapter.answered(message, "first").usage == expected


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


@pytest.mark.parametrize("failing", ["error:500:api_error", "slow", "empty"])
def test_the_fallback_answers_after_a_failure_before_any_output_and_is_named(chat: Any, failing: str) -> None:
    response, asked = chat(model=failing, fallback=[{"backend": "second", "model": "stub"}])  # acceptance criterion 4
    assert response.status_code == 200
    assert [sent["model"] for sent in asked] == [failing, "stub"]  # one attempt per backend
    assert (response.json()["provider"], response.json()["model"]) == ("second", "stub")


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
        ({"stream": True}, "does not stream"),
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
    assert app.state.asked == []


def test_the_gateway_is_ready_with_a_chat_route_whose_key_the_provider_refuses(provider: Any) -> None:
    url, app = provider
    routes = config(url, model="error:401:authentication_error")
    with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 4096)) as client:
        app.state.asked.clear()
        ready = client.get("/ready")
        assert app.state.asked == []  # a chat route has no start-up probe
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
    assert routes[0] == {"route": "summary", "capability": "chat", "provider": "first", "model": "stub"}


@pytest.mark.parametrize(
    ("route", "refusal"),
    [
        ({"backend": "embeddings"}, "needs a backend of type anthropic"),
        ({"fallback": [{"backend": "nope", "model": "m"}]}, "unknown backend nope"),
        ({"thinking": "disabled", "effort": "max"}, "disabled up to effort high"),
        ({"dimensions": 3}, "Extra inputs are not permitted"),
    ],
)
def test_a_chat_route_the_provider_or_the_file_cannot_serve_is_refused(route: dict[str, Any], refusal: str) -> None:
    with pytest.raises(pydantic.ValidationError, match=refusal):
        api.Config.model_validate(config("http://unused", **route))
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


@pytest.mark.parametrize("path", sorted((Path(__file__).parents[3] / "deploy" / "compose").glob("gateway*.json")))
def test_every_routes_file_of_the_compose_project_loads(path: Path) -> None:
    named = set(api.VARIABLE.findall(path.read_text(encoding="utf-8")))
    raw = json.loads(path.read_text(encoding="utf-8"))
    named |= {backend["key_variable"] for backend in raw["backends"].values()} | set(raw["callers"].values())
    assert api.load(path, {name: f"value-{name}" for name in named}).routes
