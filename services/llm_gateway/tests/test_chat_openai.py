"""The gateway's chat on an `openai` backend (08 §6), against the stub's OpenAI chat API over a loopback socket: what is
sent, whole and streamed answers, rounds of tools with each turn returned as the server sent it, and the errors."""

import asyncio
import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_common.http import ApiError
from ig_llm_gateway import api, openai_chat, stub
from loopback import serving

ENVIRON = {"IG_TOKEN_AGENT": "t-agent", "IG_KEY_FIRST": "k1", "IG_KEY_SECOND": "k2"}
AS_AGENT = {"Authorization": "Bearer t-agent", "X-Caller": "agent"}
ASK: dict[str, Any] = {
    "model": "agent",
    "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "How many?"}],
    "max_tokens": 50,
}
PARAMETERS = {"type": "object", "properties": {"word": {"type": "string", "minLength": 1}}, "required": ["word"]}
TOOLS = [
    {"type": "function", "function": {"name": name, "description": f"What {name} does.", "parameters": PARAMETERS}}
    for name in ("count", "list")
]
Ask = Callable[..., tuple[Any, list[dict[str, Any]]]]


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, FastAPI]]:
    app = stub.create(3)
    with serving(app) as url:
        yield url, app


@pytest.fixture
def ask(server: tuple[str, FastAPI]) -> Ask:
    """`ask(body, **route)`: a gateway's answer to `body` on route `agent`, whose backend `first` is the stub as an
    OpenAI-compatible server and `second` as the other provider, and the requests that reached the stub."""
    url, app = server

    def asked(body: dict[str, Any] = ASK, **route: Any) -> tuple[Any, list[dict[str, Any]]]:
        routes = {
            "backends": {
                "first": {"type": "openai", "base_url": f"{url}/v1", "key_variable": "IG_KEY_FIRST"},
                "second": {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY_SECOND"},
            },
            "callers": {"agent": "IG_TOKEN_AGENT"},
            "routes": {
                "agent": {
                    "capability": "chat",
                    "backend": "first",
                    "model": "agent",
                    "timeouts": {"connect": 2, "read": 1, "write": 2, "pool": 2},
                    "max_concurrency": 2,
                    "max_tokens": 1000,
                    "context_tokens": 9000,
                    "effort": "low",
                    "thinking": "adaptive",
                    "callers": ["agent"],
                }
                | route
            },
        }
        with TestClient(api.create(api.Config.model_validate(routes), ENVIRON, 65536)) as client:
            app.state.asked.clear()
            return client.post("/v1/chat/completions", headers=AS_AGENT, json=body), list(app.state.asked)

    return asked


def error(response: Any) -> tuple[int, str, bool]:
    body = response.json()["error"]
    return response.status_code, body["code"], body["retryable"]


def test_a_text_chat_goes_out_as_it_came_and_only_the_contract_s_fields_come_back(ask: Ask) -> None:
    response, [sent] = ask(ASK | {"temperature": 0.2})
    assert sent == {"model": "agent", "messages": ASK["messages"], "max_tokens": 50, "temperature": 0.2}
    body = response.json()
    assert (body["model"], body["provider"], body["route"]) == ("agent", "first", "agent")
    message = {"role": "assistant", "content": "An answer to 4 words."}  # the server's own field stays behind
    assert body["choices"] == [{"index": 0, "message": message, "finish_reason": "stop"}]
    assert body["usage"] == {"prompt_tokens": 4, "completion_tokens": 5, "total_tokens": 9, "cached_prompt_tokens": 0}

    response, [sent] = ask(ASK | {"max_tokens": 2})
    [choice] = response.json()["choices"]
    assert "temperature" not in sent
    assert (choice["message"]["content"], choice["finish_reason"]) == ("An answer", "length")


def test_two_rounds_of_tools_end_in_text_and_every_turn_goes_back_as_the_server_sent_it(ask: Ask) -> None:
    history, turns, sent = list(ASK["messages"]), [], []
    for _ in range(3):
        response, [request] = ask(ASK | {"messages": history, "tools": TOOLS})
        assert response.status_code == 200, response.text
        [choice] = response.json()["choices"]
        turns.append(choice)
        sent.append(request)
        calls = choice["message"].get("tool_calls", [])
        results = [{"role": "tool", "tool_call_id": call["id"], "content": "3", "is_error": True} for call in calls]
        history = [*history, choice["message"], *results]
    assert [turn["finish_reason"] for turn in turns] == ["tool_calls", "tool_calls", "stop"]
    named = [[call["function"]["name"] for call in turn["message"].get("tool_calls", [])] for turn in turns]
    assert named == [["count"], ["count", "list"], []]
    assert turns[0]["message"]["content"] == "" and turns[2]["message"]["content"]
    assert json.loads(turns[0]["message"]["tool_calls"][0]["function"]["arguments"]) == {"word": "stub"}

    assert (sent[0]["tools"], sent[0]["tool_choice"]) == (TOOLS, "auto")  # as they came, and not marked strict
    answered = [stub.completion(request) for request in sent[:2]]
    given = [answer["choices"][0]["message"] for answer in answered if isinstance(answer, dict)]
    assert given[0]["reasoning"] and given[0]["content"] is None  # a field of the server's own, and a null
    [first, result, second, *results] = sent[2]["messages"][2:]
    assert [first, second] == given
    assert result == {"role": "tool", "tool_call_id": first["tool_calls"][0]["id"], "content": "3"}
    assert [result["tool_call_id"] for result in results] == [call["id"] for call in second["tool_calls"]]
    assert sent[2]["messages"][: len(sent[1]["messages"])] == sent[1]["messages"]

    strict = [tool | {"function": tool["function"] | {"strict": True}} for tool in TOOLS]
    response, [none] = ask(ASK | {"tools": strict, "tool_choice": "none"})
    assert (none["tools"], none["tool_choice"]) == (TOOLS, "none")
    assert response.json()["choices"][0]["finish_reason"] == "stop"


def test_a_stream_is_the_whole_answer_in_parts_with_the_usage_asked_for_and_last(ask: Ask) -> None:
    whole, _ = ask()
    response, [sent] = ask(ASK | {"stream": True})
    assert (sent["stream"], sent["stream_options"]) == (True, {"include_usage": True})
    *chunks, done = [block.removeprefix("data: ") for block in filter(None, response.text.split("\n\n"))]
    parts = [json.loads(chunk) for chunk in chunks]
    texts = [part["choices"][0]["delta"].get("content", "") for part in parts]
    assert (len(texts), "".join(texts)) == (6, whole.json()["choices"][0]["message"]["content"])
    assert (parts[-1]["choices"][0]["finish_reason"], parts[-1]["usage"]) == ("stop", whole.json()["usage"])
    assert (done, {part["id"] for part in parts}) == ("[DONE]", {parts[0]["id"]})


@pytest.mark.parametrize(
    ("model", "expected", "falls_back"),
    [
        ("refuse", (422, "content_rejected", False), False),
        ("empty", (422, "content_rejected", False), True),
        ("error:400:bad", (400, "invalid_request", False), False),
        ("error:401:key", (502, "upstream_error", False), True),
        ("error:408:late", (504, "upstream_timeout", True), True),
        ("error:429:rate", (429, "rate_limited", True), False),
        ("error:500:api", (502, "upstream_error", True), True),
        ("slow", (504, "upstream_timeout", True), True),
        ("shapeless", (502, "upstream_error", True), True),
        ("plain", (502, "upstream_error", True), True),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
def test_a_server_s_failure_maps_to_its_error_and_only_a_text_chat_falls_back(
    ask: Ask, model: str, expected: tuple[int, str, bool], falls_back: bool, stream: bool
) -> None:  # the table of 08 §6, and rule 3 of §7
    body, fallback = ASK | {"stream": stream}, [{"backend": "second", "model": "stub"}]
    response, asked = ask(body, model=model)
    assert (error(response), len(asked)) == (expected, 1)
    assert response.headers.get("Retry-After") == ("7" if expected[0] == 429 else None)
    response, asked = ask(body, model=model, fallback=fallback)
    assert (response.status_code, len(asked)) == ((200, 2) if falls_back else (expected[0], 1))
    response, asked = ask(ASK | {"tools": TOOLS}, model=model, fallback=fallback)
    assert len(asked) == 1 and (response.status_code == 200 if model == "empty" else error(response) == expected)


@pytest.mark.parametrize(
    ("model", "code"), [("break", "upstream_error"), ("fail", "upstream_error"), ("late-refusal", "content_rejected")]
)
def test_a_stream_that_fails_after_its_first_text_ends_in_an_error_event(ask: Ask, model: str, code: str) -> None:
    response, asked = ask(ASK | {"stream": True}, model=model, fallback=[{"backend": "second", "model": "stub"}])
    first, *_, last = [block for block in response.text.split("\n\n") if block]
    assert (response.status_code, len(asked)) == (200, 1)
    assert json.loads(first.removeprefix("data: "))["choices"][0]["delta"]["content"] == "An"
    name, data = last.split("\n")
    assert (name, json.loads(data.removeprefix("data: "))["error"]["code"]) == ("event: error", code)
    assert "[DONE]" not in response.text


def test_a_server_that_cannot_be_reached_is_an_upstream_error() -> None:
    def away(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no address", request=request)

    with pytest.raises(ApiError) as failed:
        asyncio.run(answer(away))
    assert (failed.value.code, "no address" in failed.value.message) == ("upstream_error", False)


CALL = {"id": "call-1", "type": "function", "index": 0, "function": {"name": "list", "arguments": "{}"}}


async def answer(handler: Callable[[httpx.Request], httpx.Response], stream: bool = False) -> Any:
    """The adapter's answer from a server that is `handler`, to a request with tools or to a streamed text."""
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        timeouts = {"connect": 1, "read": 1, "write": 1, "pool": 1}
        server = openai_chat.Server(client, "first", "http://server/v1", "k1", timeouts)
        if not stream:
            return await openai_chat.complete(server, {"model": "m", "tools": TOOLS})
        return [piece async for piece in openai_chat.streamed(server, {"model": "m"})]


def said(stop: str | None, message: dict[str, Any]) -> Callable[[httpx.Request], httpx.Response]:
    """A server that answers `message`, stopped for `stop`, and reports no usage."""
    choice = {"index": 0, "message": {"role": "assistant", "content": None} | message, "finish_reason": stop}
    return lambda request: httpx.Response(200, json={"id": "a", "model": "m", "choices": [choice]})


@pytest.mark.parametrize(
    ("stop", "message", "end"),
    [
        ("tool_calls", {"tool_calls": [CALL]}, "tool_calls"),
        ("stop", {"tool_calls": [CALL]}, "tool_calls"),  # as some servers end a turn of calls
        ("stop", {"content": "Some text.", "tool_calls": []}, "stop"),
        ("length", {"content": "Some", "tool_calls": [CALL]}, "length"),
        ("content_filter", {"tool_calls": [CALL]}, "content_rejected"),
        ("stop", {}, "stop"),  # an empty turn is no refusal, and has nothing to send back
        ("tool_calls", {"content": "Some text."}, "upstream_error"),
        (None, {"tool_calls": [CALL]}, "upstream_error"),
        ("another", {"content": "Some text."}, "upstream_error"),
        ("tool_calls", {"tool_calls": [CALL | {"function": {"name": "list", "arguments": {}}}]}, "upstream_error"),
        ("stop", {"content": [{"type": "text", "text": "Some text."}]}, "upstream_error"),
    ],
)
def test_every_way_a_turn_with_tools_stops_is_mapped_and_only_a_finished_one_gives_calls_or_a_replay(
    stop: str | None, message: dict[str, Any], end: str
) -> None:
    if end in ("content_rejected", "upstream_error"):
        with pytest.raises(ApiError) as failed:
            asyncio.run(answer(said(stop, message)))
        assert failed.value.code == end
        return
    given = asyncio.run(answer(said(stop, message)))
    assert (given.finish, given.text) == (end, message.get("content", ""))
    assert [call.id for call in given.calls] == (["call-1"] if end == "tool_calls" else [])
    whole = {"role": "assistant", "content": None} | message
    assert given.replay == (None if end == "length" or not message else whole)
    assert given.usage == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


@pytest.mark.parametrize("missing", ["finish", "all"])
def test_a_stream_that_ends_before_its_message_does_is_an_upstream_error(missing: str) -> None:
    part = {"id": "a", "model": "m", "choices": [{"index": 0, "delta": {"content": "Some"}, "finish_reason": None}]}
    sent = "" if missing == "all" else f"data: {json.dumps(part)}\n\n"
    with pytest.raises(ApiError) as failed:
        asyncio.run(answer(lambda request: httpx.Response(200, text=sent + "data: [DONE]\n\n"), stream=True))
    assert failed.value.code == "upstream_error"
