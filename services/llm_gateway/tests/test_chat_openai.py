"""The gateway's chat on an `openai` backend (08 §6), against the stub's OpenAI chat API over a loopback socket: what is
sent, whole and streamed answers, rounds of tools with each turn returned as the server sent it, and the errors."""

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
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


def routed(url: str, **route: Any) -> dict[str, Any]:
    """A routes file whose route `agent` is served by backend `first`, the stub at `url` as an OpenAI-compatible server;
    `second` is the stub as the other provider."""
    return {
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


@pytest.fixture
def ask(server: tuple[str, FastAPI]) -> Ask:
    """`ask(body, **route)`: a gateway's answer to `body` on the routes of `routed`, and the requests that reached the
    stub."""
    url, app = server

    def asked(body: dict[str, Any] = ASK, **route: Any) -> tuple[Any, list[dict[str, Any]]]:
        with TestClient(api.create(api.Config.model_validate(routed(url, **route)), ENVIRON, 65536)) as client:
            app.state.asked.clear()
            return client.post("/v1/chat/completions", headers=AS_AGENT, json=body), list(app.state.asked)

    return asked


def error(response: Any) -> tuple[int, str, bool]:
    body = response.json()["error"]
    return response.status_code, body["code"], body["retryable"]


def test_a_text_chat_goes_out_as_it_came_and_only_the_contract_s_fields_come_back(ask: Ask) -> None:
    response, [sent] = ask(ASK | {"temperature": 0})
    assert sent == ASK | {"model": "agent", "max_tokens": 50, "temperature": 0, "reasoning_effort": "low"}
    body = response.json()
    assert (body["model"], body["provider"], body["route"]) == ("agent", "first", "agent")
    message = {"role": "assistant", "content": "An answer to 4 words."}  # the server's own field stays behind
    assert body["choices"] == [{"index": 0, "message": message, "finish_reason": "stop"}]
    assert body["usage"] == {"prompt_tokens": 4, "completion_tokens": 5, "total_tokens": 9, "cached_prompt_tokens": 0}

    response, [sent] = ask(ASK | {"max_tokens": 2})
    [choice] = response.json()["choices"]
    assert "temperature" not in sent
    assert (choice["message"]["content"], choice["finish_reason"]) == ("An answer", "length")


@pytest.mark.parametrize(
    ("route", "sent"),
    [
        ({"effort": "low"}, "low"),
        ({"effort": "medium"}, "medium"),
        ({"effort": "max"}, "high"),  # the levels above it are not every server's
        ({"effort": "high", "thinking": "disabled"}, None),
    ],
)
def test_a_route_that_thinks_says_how_much(ask: Ask, route: dict[str, str], sent: str | None) -> None:
    for body in (ASK, ASK | {"tools": TOOLS}):
        _, [request] = ask(body, **route)
        assert request.get("reasoning_effort") == sent and "effort" not in request
        _, [request] = ask(body | {"effort": "none"}, **route)  # to a server that is told of it at all
        assert request.get("reasoning_effort") == (sent and "none")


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
    assert turns[0]["message"]["content"] and turns[2]["message"]["content"]
    assert {turn["message"]["reasoning"] for turn in turns} == {"A thought."}
    assert json.loads(turns[0]["message"]["tool_calls"][0]["function"]["arguments"]) == {"word": "stub"}

    assert (sent[0]["tools"], sent[0]["tool_choice"]) == (TOOLS, "auto")  # as they came, and not marked strict
    answered = [stub.completion(request) for request in sent[:2]]
    given = [answer["choices"][0]["message"] for answer in answered if isinstance(answer, dict)]
    assert given[0]["reasoning"] and given[0]["tool_calls"]  # with a field of the server's own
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


def test_a_streamed_turn_with_tools_is_its_closing_chunk_alone(ask: Ask) -> None:
    body = ASK | {"tools": TOOLS}
    (whole, [one]), (response, [two]) = ask(body), ask(body | {"stream": True})
    assert one == two and "stream" not in one
    closing, done = response.text.split("\n\n")[:-1]
    chunk = json.loads(closing.removeprefix("data: "))
    [choice] = whole.json()["choices"]
    assert (chunk["choices"], done) == ([choice | {"delta": {"role": "assistant"}}], "data: [DONE]")
    assert chunk["usage"] == whole.json()["usage"]


@pytest.mark.parametrize(
    ("model", "expected", "falls_back"),
    [
        ("refuse", (422, "content_rejected", False), False),
        ("empty", (422, "content_rejected", False), True),
        ("error:400:bad", (400, "invalid_request", False), False),
        ("error:401:key", (502, "upstream_error", False), True),
        ("error:402:pay", (502, "upstream_error", False), True),
        ("error:404:model", (502, "upstream_error", False), True),  # the gateway's configuration, not the request
        ("error:408:late", (504, "upstream_timeout", True), True),
        ("error:504:late", (504, "upstream_timeout", True), True),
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


def test_neither_the_key_nor_a_text_reaches_the_log_and_the_server_gets_both(
    server: tuple[str, FastAPI], ask: Ask, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    said = [{"role": "user", "content": "confidential-a"}]
    response, [sent] = ask(ASK | {"messages": said})
    assert response.status_code == 200 and sent["messages"] == said
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "chat route=agent" in logged and not any(word in logged for word in ("confidential", "An answer", "k1"))
    assert not {record.name.partition(".")[0] for record in caplog.records} & {"httpx", "httpcore"}


def test_a_caller_that_leaves_a_stream_closes_the_server_s(server: tuple[str, FastAPI]) -> None:  # rule 5 of 08 §7
    url, app = server  # it pauses after its first word until its reader leaves
    gateway = api.create(api.Config.model_validate(routed(url, model="pause")), ENVIRON, 65536)
    app.state.left.clear()
    with serving(gateway) as address, httpx.Client(base_url=address, timeout=5) as client:
        with client.stream("POST", "/v1/chat/completions", headers=AS_AGENT, json=ASK | {"stream": True}) as response:
            next(response.iter_lines())
        assert app.state.left.wait(5)
        deadline, metrics = time.monotonic() + 5, ""
        while "cancelled" not in metrics and time.monotonic() < deadline:
            metrics = client.get("/metrics").text
    assert 'ig_gateway_requests_total{route="agent",caller="agent",outcome="cancelled"} 1' in metrics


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
        server = openai_chat.Server(client, "first", "http://server/v1", "k1", timeouts, {})
        if not stream:
            return await openai_chat.complete(server, {"model": "m", "tools": TOOLS, "max_tokens": 100})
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
        ("length", {"content": "Some", "tool_calls": [{"index": 0}]}, "length"),  # cut in the middle of a call
        ("content_filter", {"tool_calls": [CALL]}, "content_rejected"),
        ("stop", {"refusal": "No."}, "content_rejected"),  # the API's own field for it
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


@pytest.mark.parametrize(("tokens", "end"), [(99, "tool_calls"), (100, "length"), (101, "length")])
def test_a_turn_of_calls_that_took_the_whole_cap_was_cut_whatever_the_server_says(tokens: int, end: str) -> None:
    call = CALL | {"function": {"name": "list", "arguments": '{"scope": {"all": [{"any": [{"any": ['}}
    choice = {"index": 0, "message": {"role": "assistant", "tool_calls": [call]}, "finish_reason": "tool_calls"}
    whole = {"id": "a", "choices": [choice], "usage": {"prompt_tokens": 7, "completion_tokens": tokens}}
    given = asyncio.run(answer(lambda request: httpx.Response(200, json=whole)))
    assert (given.finish, len(given.calls)) == (end, int(end == "tool_calls"))


def test_the_input_that_a_server_read_from_its_cache_is_counted() -> None:
    usage = {"prompt_tokens": 7, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 5}}
    assert openai_chat.counted(usage) == {
        "prompt_tokens": 7,
        "completion_tokens": 3,
        "total_tokens": 10,
        "cached_prompt_tokens": 5,
    }


@pytest.mark.parametrize(
    ("shown", "reasoning"),
    [
        ({"reasoning": "A thought."}, "A thought."),
        ({"reasoning_content": "A thought."}, "A thought."),  # as other servers name it
        ({"reasoning": "", "reasoning_content": "A thought."}, "A thought."),
        ({"reasoning": None}, ""),
        ({"reasoning": {"text": "A thought."}}, ""),  # another shape shows nothing, and fails nothing
        ({}, ""),
    ],
)
@pytest.mark.parametrize("stop", ["tool_calls", "length"])
def test_a_server_s_own_field_of_reasoning_is_the_turn_s(stop: str, shown: dict[str, Any], reasoning: str) -> None:
    given = asyncio.run(answer(said(stop, {"tool_calls": [CALL]} | shown)))
    assert (given.finish, given.reasoning) == (stop, reasoning)


@pytest.mark.parametrize("stream", [False, True])
def test_a_server_gets_the_request_s_correlation_id_and_trace_context(stream: bool) -> None:
    gone: list[httpx.Request] = []

    def keeping(request: httpx.Request) -> httpx.Response:
        gone.append(request)
        text = part("Some text.") + part(stop="stop") + DONE
        return httpx.Response(200, text=text) if stream else said("stop", {"content": "Some text."})(request)

    config = api.Config.model_validate(routed("http://server"))
    trace = {"traceparent": f"00-{'a' * 32}-{'b' * 16}-01", "X-Correlation-Id": str(uuid.uuid4())}
    with TestClient(api.create(config, ENVIRON, 65536, httpx.MockTransport(keeping))) as client:
        response = client.post("/v1/chat/completions", headers=AS_AGENT | trace, json=ASK | {"stream": stream})
    assert response.status_code == 200, response.text
    [sent] = gone
    assert {name: sent.headers[name] for name in trace} == trace and sent.headers["Authorization"] == "Bearer k1"


def test_the_key_goes_in_the_request_s_header_and_an_empty_list_of_calls_does_not_go(ask: Ask) -> None:
    keys: list[str] = []

    def keeping(request: httpx.Request) -> httpx.Response:
        keys.append(request.headers["Authorization"])
        return said("stop", {"content": "Some text."})(request)

    asyncio.run(answer(keeping))
    assert keys == ["Bearer k1"]
    turn = {"role": "assistant", "content": "Four.", "tool_calls": [], "reasoning": "A thought."}  # for a reader
    history = [*ASK["messages"], turn, ASK["messages"][1]]
    _, [sent] = ask(ASK | {"messages": history})
    assert sent["messages"][2] == {"role": "assistant", "content": "Four."}


def test_an_answer_that_names_no_model_is_of_the_one_asked() -> None:
    choice = {"index": 0, "message": {"role": "assistant", "content": "Some text."}, "finish_reason": "stop"}
    given = asyncio.run(answer(lambda request: httpx.Response(200, json={"id": "a", "choices": [choice]})))
    assert given.model == "m"


# A server's event stream.


def part(text: str | None = None, stop: str | None = None, **more: Any) -> str:
    """An event with a part of the text, or the finish; what lies outside ASCII is not escaped, as many servers do."""
    choice = {"index": 0, "delta": {} if text is None else {"content": text}, "finish_reason": stop}
    return f"data: {json.dumps({'id': 'a', 'model': 'm', 'choices': [choice]} | more, ensure_ascii=False)}\n\n"


USED = {"usage": {"prompt_tokens": 2, "completion_tokens": 3}}
DONE = "data: [DONE]\n\n"


@pytest.mark.parametrize(
    "sent",
    [
        part("Some") + part(" text", "stop") + part(**USED, choices=[]) + DONE,
        part("Some") + part(" text") + part(stop="stop", **USED),  # no [DONE]
        part("Some")
        + part(" text", "stop")
        + part("", **USED)
        + DONE,  # a choice in the usage chunk, without the finish
        part("Some", **USED) + part(" text", "stop", usage=None) + DONE,  # a later chunk without the usage
        (part("Some") + part(" text", "stop", **USED) + DONE).replace("\n", "\r\n"),
        ": waiting\n\n" + part("Some").replace("data: ", "data:") + "data:\n\n" + part(" text", "stop", **USED) + DONE,
        part("Some", error=None)
        + part(" text", "stop")
        + 'data: {"usage": {"prompt_tokens": 2, "completion_tokens": 3}}',
        part("Some") + part(" text", "stop", **USED) + DONE + "data: what comes after the end\n\n",
    ],
)
def test_a_stream_is_read_as_servers_differ_in_writing_it(sent: str) -> None:
    *texts, last = asyncio.run(answer(lambda request: httpx.Response(200, text=sent), stream=True))
    assert ("".join(piece.text for piece in texts), last.finish) == ("Some text", "stop")
    assert last.usage == {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5}
    assert {(piece.id, piece.model) for piece in [*texts, last]} == {("a", "m")}


ODD = "a\u2028b\u2029c\u0085d"  # ends of a line to some readers, and plain characters of a JSON string


def test_a_character_that_ends_a_line_elsewhere_ends_no_event() -> None:
    """From the server to the gateway's caller, who reads the stream line by line."""
    sent = part(ODD) + part(stop="stop", **USED) + DONE
    piece, _ = asyncio.run(answer(lambda request: httpx.Response(200, text=sent), stream=True))
    assert piece.text == ODD
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=sent))
    gateway = api.create(api.Config.model_validate(routed("http://server")), ENVIRON, 65536, transport)
    with (
        TestClient(gateway) as client,
        client.stream("POST", "/v1/chat/completions", headers=AS_AGENT, json=ASK | {"stream": True}) as response,
    ):
        first = next(response.iter_lines())
    assert json.loads(first.removeprefix("data: "))["choices"][0]["delta"]["content"] == ODD


@pytest.mark.parametrize(
    ("sent", "code"),
    [
        (part("Some") + DONE, "upstream_error"),  # no finish
        (DONE, "upstream_error"),
        (part("Some") + 'data: {"error": {"message": "x"}}\n\n', "upstream_error"),
        (part("Some") + part(stop="stop", error={"message": "x"}) + DONE, "upstream_error"),
        (part("Some") + "data: what is this\n\n", "upstream_error"),
        (part("Some") + part(stop="stop", usage="none") + DONE, "upstream_error"),
        (part("Some") + part(stop="stop", usage={"prompt_tokens": "many"}) + DONE, "upstream_error"),
        (part(choices=[{"index": 0, "delta": {"refusal": "No."}}]) + part(stop="stop") + DONE, "content_rejected"),
    ],
)
def test_a_stream_that_fails_or_ends_before_its_message_does_gives_no_answer(sent: str, code: str) -> None:
    with pytest.raises(ApiError) as failed:
        asyncio.run(answer(lambda request: httpx.Response(200, text=sent), stream=True))
    assert failed.value.code == code


@pytest.mark.parametrize(
    ("named", "order"),
    [("one", ["one"]), (" one , two,", ["one", "two"]), ("", None), (" , ", None)],
)
def test_a_backend_that_names_hosts_is_asked_for_those_alone(
    server: tuple[str, FastAPI], named: str, order: list[str] | None
) -> None:
    url, app = server
    config = routed(url)
    config["backends"]["first"]["hosts_variable"] = "IG_HOSTS"
    app.state.asked.clear()
    with TestClient(api.create(api.Config.model_validate(config), ENVIRON | {"IG_HOSTS": named}, 1 << 20)) as client:
        for body in (ASK, ASK | {"stream": True}, ASK | {"tools": TOOLS}):
            assert client.post("/v1/chat/completions", headers=AS_AGENT, json=body).status_code == 200
    wanted = {"provider": {"order": order, "allow_fallbacks": False}} if order else {}
    assert [{k: v for k, v in sent.items() if k == "provider"} for sent in app.state.asked] == [wanted] * 3


def test_a_fallback_is_asked_for_the_hosts_of_its_own_backend(server: tuple[str, FastAPI]) -> None:
    url, app = server
    config = routed(url, fallback=[{"backend": "third", "model": "agent"}])
    config["backends"]["third"] = config["backends"]["first"] | {"hosts_variable": "IG_HOSTS_THIRD"}
    config["backends"]["first"] |= {"base_url": "http://127.0.0.1:9/v1", "hosts_variable": "IG_HOSTS"}  # it is away
    environ = ENVIRON | {"IG_HOSTS": "one", "IG_HOSTS_THIRD": "three"}
    app.state.asked.clear()
    with TestClient(api.create(api.Config.model_validate(config), environ, 1 << 20)) as client:
        assert client.post("/v1/chat/completions", headers=AS_AGENT, json=ASK).status_code == 200
    assert [sent["provider"]["order"] for sent in app.state.asked] == [["three"]]


def test_hosts_are_named_for_a_server_that_can_be_asked_for_them() -> None:
    config = routed("http://nowhere")
    config["backends"]["second"]["hosts_variable"] = "IG_HOSTS"
    with pytest.raises(ValueError, match="only an openai backend"):  # else a pin would be taken and never sent
        api.Config.model_validate(config)


@pytest.mark.parametrize("named", ["IG_HOST", "one", "${IG_HOSTS}"])  # a slip, and a value in place of the name
def test_a_hosts_variable_that_is_not_there_stops_the_start(tmp_path: Path, named: str) -> None:
    config = routed("http://nowhere")
    config["backends"]["first"]["hosts_variable"] = named  # looked up and found empty, it would pin nothing
    file = tmp_path / "routes.json"
    file.write_text(json.dumps(config), encoding="utf-8")
    environ = ENVIRON | {"IG_HOSTS": "one,two"}
    with pytest.raises(SystemExit, match=f"{re.escape(named)} is not set"):
        api.create(api.load(file, environ), environ, 1 << 20)
