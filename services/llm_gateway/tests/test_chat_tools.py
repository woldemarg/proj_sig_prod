"""Tool calling in the gateway's chat (08 §6; docs/agent/04 §6.3): rounds of calls and results through the provider's
SDK against the stub's scripted model `agent`, what a request with tools sends, and what it refuses."""

import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, get_args

import anthropic
import httpx2
import pytest
import yaml
from anthropic.types import Message, StopReason
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_common.http import ApiError
from ig_llm_gateway import api, chat, stub
from jsonschema import Draft202012Validator
from loopback import serving
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ENVIRON = {"IG_TOKEN_AGENT": "t-agent", "IG_KEY_FIRST": "k1", "IG_KEY_SECOND": "k2"}
AS_AGENT = {"Authorization": "Bearer t-agent", "X-Caller": "agent"}
CONTRACT = Path(__file__).parents[3] / "docs" / "ssd" / "contracts" / "llm-gateway.openapi.yaml"
SCHEMAS = Resource.from_contents(yaml.safe_load(CONTRACT.read_text(encoding="utf-8")), DRAFT202012)
COUNT = {
    "type": "object",
    "properties": {
        "word": {"type": "string", "minLength": 1},
        "limit": {"type": "integer", "minimum": 1, "maximum": 9},
        "order": {"oneOf": [{"const": "name"}, {"const": "number"}]},
    },
    "required": ["word", "order"],
}


def tool(name: str, parameters: dict[str, Any]) -> dict[str, Any]:
    function = {"name": name, "description": f"What {name} does.", "parameters": parameters}
    return {"type": "function", "function": function}


TOOLS = [tool("count", COUNT), tool("list", {"type": "object", "properties": {}})]
ASK: dict[str, Any] = {
    "model": "agent",
    "messages": [{"role": "system", "content": "Use the tools."}, {"role": "user", "content": "How many?"}],
    "max_tokens": 500,
    "tools": TOOLS,
}
Ask = Callable[..., tuple[Any, list[dict[str, Any]]]]


def valid(schema: str, document: Any) -> None:
    """Raises unless `document` is a `schema` of the gateway's contract."""
    registry: Registry = Registry().with_resource("urn:gateway", SCHEMAS)
    Draft202012Validator({"$ref": f"urn:gateway#/components/schemas/{schema}"}, registry=registry).validate(document)


def config(url: str, **route: Any) -> dict[str, Any]:
    """Route `agent` on the stub's model `agent` behind backend `first`; `route` overrides its fields."""
    return {
        "backends": {
            "first": {"type": "anthropic", "base_url": url, "key_variable": "IG_KEY_FIRST"},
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


@pytest.fixture(scope="module")
def provider() -> Iterator[tuple[str, FastAPI]]:
    app = stub.create(3)
    with serving(app) as url:
        yield url, app


@pytest.fixture
def ask(provider: tuple[str, FastAPI]) -> Ask:
    """`ask(body, **route)`: a gateway's answer to `body` and the requests that reached the stub."""
    url, app = provider

    def asked(body: dict[str, Any] = ASK, **route: Any) -> tuple[Any, list[dict[str, Any]]]:
        valid("ChatRequest", body)
        with TestClient(api.create(api.Config.model_validate(config(url, **route)), ENVIRON, 65536)) as client:
            app.state.asked.clear()
            return client.post("/v1/chat/completions", headers=AS_AGENT, json=body), list(app.state.asked)

    return asked


def turn(response: Any) -> tuple[dict[str, Any], str]:
    """An answer's message and why it ended."""
    assert response.status_code == 200, response.text
    valid("ChatResponse", response.json())
    [choice] = response.json()["choices"]
    return choice["message"], choice["finish_reason"]


def streamed(response: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """What a streamed answer shows of the turn as it comes, and its closing chunk."""
    assert (response.status_code, response.headers["Content-Type"].split(";")[0]) == (200, "text/event-stream")
    *chunks, done = [
        json.loads(line[6:]) if line != "data: [DONE]" else None for line in response.text.split("\n\n")[:-1]
    ]
    for chunk in chunks:
        valid("ChatChunk", chunk)
    assert done is None and not any("message" in chunk["choices"][0] for chunk in chunks[:-1])
    return [chunk["choices"][0]["delta"] for chunk in chunks], chunks[-1]


def results(message: dict[str, Any], **fields: Any) -> list[dict[str, Any]]:
    """A `tool` message per call of the turn `message`."""
    return [
        {"role": "tool", "tool_call_id": call["id"], "content": f"result {i}"} | fields
        for i, call in enumerate(message["tool_calls"])
    ]


def test_two_rounds_of_tools_end_in_text_and_every_turn_goes_back_to_the_provider_as_it_came(
    ask: Ask, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    response, [first] = ask()
    one, finish = turn(response)
    assert (finish, one["content"], len(one["tool_calls"])) == ("tool_calls", "A look at what is there.", 1)
    [call] = one["tool_calls"]
    assert (call["function"]["name"], json.loads(call["function"]["arguments"])) == (
        "count",
        {"word": "stub", "order": "name"},
    )

    history = [*ASK["messages"], one, *results(one, is_error=True)]
    response, [second] = ask(ASK | {"messages": history})
    two, finish = turn(response)
    assert (finish, [call["function"]["name"] for call in two["tool_calls"]]) == ("tool_calls", ["count", "list"])

    history += [two, *reversed(results(two)), {"role": "user", "content": "Answer now."}]
    response, [third] = ask(ASK | {"messages": history})
    last, finish = turn(response)
    assert finish == "stop" and last["content"] and "tool_calls" not in last and last["replay"]
    assert {message["reasoning"] for message in (one, two, last)} == {"A thought."}  # sent back in `one` and `two`

    def blocks(sent: dict[str, Any]) -> list[dict[str, Any]]:
        answered = stub.message(sent)
        assert isinstance(answered, dict)
        return list(answered["content"])  # what the provider answered to `sent`

    begun = len(second["messages"])
    assert (third["messages"][:begun], third["tools"], third["system"]) == (
        second["messages"],
        second["tools"],
        second["system"],
    )  # each request begins with the one before it, which is what the provider's cache reads
    question, *rest = third["messages"]
    assert question == {"role": "user", "content": "How many?"}
    assert [message["role"] for message in rest] == ["assistant", "user", "assistant", "user", "user"]
    assert [rest[0]["content"], rest[2]["content"]] == [blocks(first), blocks(second)]
    thinking, _, used = rest[0]["content"]
    assert thinking["type"] == "thinking"  # the turn's thinking is part of what goes back
    assert list(used["input"]) == ["word", "order"]  # in the order the model wrote them
    [failed] = rest[1]["content"]
    assert failed == {"type": "tool_result", "tool_use_id": call["id"], "content": "result 0", "is_error": True}
    assert [result["tool_use_id"] for result in rest[3]["content"]] == [c["id"] for c in two["tool_calls"]]
    assert [result["content"] for result in rest[3]["content"]] == ["result 0", "result 1"]  # in the calls' order
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "chat route=agent" in logged
    assert not any(text in logged for text in ("result 0", "How many", "A thought", "A look at"))


def test_a_streamed_turn_shows_its_words_as_they_come_and_closes_with_what_it_is_whole(ask: Ask) -> None:
    history = ASK["messages"]
    for end in ("tool_calls", "tool_calls", "stop"):
        body = ASK | {"messages": history}
        (whole, [one]), (parts, [two]) = ask(body), ask(body | {"stream": True})
        message, finish = turn(whole)
        shown, closing = streamed(parts)
        assert closing["choices"] == [{"index": 0, "delta": {}, "message": message, "finish_reason": finish}]
        assert one == two and finish == end and closing["usage"] == whole.json()["usage"]
        assert shown[0] == {"role": "assistant", "reasoning": "A thought."}
        words = [delta["content"] for delta in shown[1:-1]]
        assert len(words) > 3 and "".join(words) == message["content"]
        history = [*history, message, *(results(message) if finish == "tool_calls" else [])]


def test_a_streamed_turn_that_fails_after_its_first_words_ends_in_an_error_event(ask: Ask) -> None:
    for model, code in (("break", "upstream_error"), ("fail", "upstream_error"), ("late-refusal", "content_rejected")):
        response, asked = ask(ASK | {"stream": True}, model=model)
        *_, (name, said) = [block.split("\ndata: ") for block in response.text.split("\n\n")[:-1]]
        assert (name, json.loads(said)["error"]["code"], len(asked)) == ("event: error", code, 1)


@pytest.mark.parametrize("stream", [False, True])
def test_a_recorded_exchange_with_the_provider_is_sent_and_returned_as_it_was(
    stream: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorded = json.loads(Path(__file__).with_name("recorded_rounds.json").read_text(encoding="utf-8"))
    question, *rest = recorded["messages"]  # as the provider was last sent them; its answers are the events
    answers, sent = iter(recorded["answers"]), []

    def provider(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content)["messages"])
        events = [one for event in next(answers) for one in (event, *empty(event))]
        lines = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
        return httpx2.Response(200, text=lines, headers={"content-type": "text/event-stream"})

    def empty(event: dict[str, Any]) -> list[dict[str, Any]]:  # a piece of no text, as the recorded thinking has
        if event.get("content_block", {}).get("type") != "text":
            return []
        return [{"type": "content_block_delta", "index": event["index"], "delta": {"type": "text_delta", "text": ""}}]

    def played(base_url: str, key: str) -> anthropic.AsyncAnthropic:
        carried = httpx2.AsyncClient(transport=httpx2.MockTransport(provider))
        return anthropic.AsyncAnthropic(api_key=key, base_url=base_url, max_retries=0, http_client=carried)

    monkeypatch.setattr(chat, "client", played)
    history, ends, usage = [question], [], []
    with TestClient(api.create(api.Config.model_validate(config("http://p")), ENVIRON, 65536)) as client:
        for results in [*rest[1::2], None]:
            body = ASK | {"messages": history, "stream": stream}
            response = client.post("/v1/chat/completions", headers=AS_AGENT, json=body)
            shown, answer = streamed(response) if stream else ([], response.json())
            assert all(
                delta.get("content") for delta in shown[:-1]
            )  # nothing is shown before there is something to show
            [choice], message = answer["choices"], answer["choices"][0]["message"]
            ends.append((choice["finish_reason"], len(message.get("tool_calls", []))))
            usage.append(answer["usage"])
            history += [message]
            for result in results["content"] if results else []:
                answer = {"tool_call_id": result["tool_use_id"], "content": result["content"]}
                history += [{"role": "tool", "is_error": result["is_error"]} | answer]
    assert sent == [recorded["messages"][:end] for end in (1, 3, 5)]
    assert ends == [("tool_calls", 1), ("tool_calls", 2), ("stop", 0)] and "Paper 20" in message["content"]
    assert [used["cached_prompt_tokens"] for used in usage] == [0, 13255, usage[1]["prompt_tokens"] - 2]
    assert not any("reasoning" in message for message in history)  # the provider was not asked to show it


def test_a_request_with_tools_sends_them_strict_with_their_choice_and_marks_what_the_provider_caches(ask: Ask) -> None:
    _, [sent] = ask()
    count, listed = sent["tools"]
    assert (count["name"], count["description"], count["strict"], listed["strict"]) == (
        "count",
        "What count does.",
        True,
        True,
    )
    schema = count["input_schema"]
    assert schema["required"] == ["word", "order"] and schema["additionalProperties"] is False
    assert schema["properties"]["order"] == {"anyOf": [{"const": "name"}, {"const": "number"}]}
    assert schema["properties"]["word"] == {"type": "string", "description": "{minLength: 1}"}  # the model may read it
    assert sent["tool_choice"] == {"type": "auto"}
    assert sent["thinking"] == {"type": "adaptive", "display": "summarized"}  # the reasoning is for a reader
    marker = {"type": "ephemeral"}
    assert sent["cache_control"] == marker  # the history, up to the last block
    assert sent["system"] == [{"type": "text", "text": "Use the tools.", "cache_control": marker}]  # with `none` too

    _, [bare] = ask(ASK | {"messages": [MORE]})
    assert "system" not in bare  # an empty text has no block to mark

    response, [plain] = ask({k: v for k, v in ASK.items() if k != "tools"})
    assert plain["system"] == "Use the tools."
    assert plain["thinking"] == {"type": "adaptive"} and "reasoning" not in turn(response)[0]
    assert not {"tools", "tool_choice", "cache_control"} & plain.keys()  # a text chat is sent as it was


def test_the_script_s_text_cites_the_first_chunk_its_results_name(ask: Ask) -> None:
    """What a test of the agent's citations rests on."""
    found = [RESULTS[0] | {"content": "document:7 chunk:12"}, RESULTS[1] | {"content": "chunk:3"}]
    asked = [{"role": role, "content": "Cite as in [chunk:9]."} for role in ("system", "user")]
    message, _ = turn(ask(ASK | {"messages": [*asked, TURN, *found], "tool_choice": "none"})[0])
    assert message["content"].endswith("It rests on one passage [chunk:12].")


def test_a_route_that_does_not_think_asks_for_no_reasoning_and_gets_none(ask: Ask) -> None:
    response, [sent] = ask(thinking="disabled")
    assert sent["thinking"] == {"type": "disabled"} and "reasoning" not in turn(response)[0]


def test_no_tool_choice_answers_in_text_and_still_sends_the_tools(ask: Ask) -> None:
    response, [sent] = ask(ASK | {"tool_choice": "none"})
    message, finish = turn(response)
    assert (finish, "tool_calls" in message, len(sent["tools"])) == ("stop", False, 2)
    assert sent["tool_choice"] == {"type": "none"}


TURN = {
    "role": "assistant",
    "content": "",
    "tool_calls": [
        {"id": f"call-{i}", "type": "function", "function": {"name": "list", "arguments": "{}"}} for i in (1, 2)
    ],
    "replay": {"role": "assistant", "content": []},
}
SAID = {"role": "assistant", "content": "a", "replay": TURN["replay"]}  # a turn in text, of a request with tools
RESULTS = results(TURN)
MORE = {"role": "user", "content": "More."}


@pytest.mark.parametrize(
    ("change", "refusal"),
    [
        ({"messages": [MORE, TURN, RESULTS[0]]}, "call call-2 is not answered"),
        ({"messages": [MORE, TURN, RESULTS[0], MORE]}, "call call-2 is not answered"),
        ({"messages": [MORE, TURN, RESULTS[0], MORE, RESULTS[1]]}, "call call-2 is not answered"),
        ({"messages": [MORE, TURN, *RESULTS, RESULTS[1]]}, "no call call-2 waits for an answer"),
        ({"messages": [MORE, TURN, RESULTS[0], RESULTS[1] | {"tool_call_id": "call-3"}]}, "no call call-3 waits"),
        ({"messages": [MORE, RESULTS[0]]}, "no call call-1 waits for an answer"),
        ({"messages": [MORE, {k: v for k, v in TURN.items() if k != "replay"}, *RESULTS]}, "goes back with its replay"),
        ({"messages": [MORE, TURN, *RESULTS], "tools": []}, "a history of tool calls needs its tools"),
        ({"messages": [MORE, SAID, MORE], "tools": []}, "a history of tool calls needs its tools"),
        ({"messages": [MORE, RESULTS[0], MORE], "tools": []}, "a history of tool calls needs its tools"),
        ({"messages": [MORE, {**TURN, "replay": {}}, *RESULTS]}, "goes back with its replay"),
        ({"messages": [MORE, TURN, *RESULTS, {"role": "system", "content": "s"}]}, "system messages come before"),
        ({"messages": [MORE, {"role": "assistant", "content": "a"}]}, "ends with a user"),
        ({"tools": [tool("odd", {"type": "object", "properties": {"a": {}}})]}, "the schema of tool odd"),
        ({"tools": [tool("odd", {"type": ["object", "null"]})]}, "the schema of tool odd"),
        ({"tools": [tool("odd", {"type": "object", "properties": 5})]}, "the schema of tool odd"),
        ({"tools": [tool("odd", {"type": "object", "properties": {"a": 5}})]}, "the schema of tool odd"),
    ],
)
def test_a_history_or_a_tool_the_provider_would_refuse_is_invalid_and_reaches_no_provider(
    ask: Ask, change: dict[str, Any], refusal: str
) -> None:
    response, asked = ask(ASK | change)
    assert (response.status_code, response.json()["error"]["code"], asked) == (400, "invalid_request", [])
    assert refusal in response.json()["error"]["message"]


def test_a_tool_the_caller_does_not_want_strict_goes_with_its_schema_as_it_is(ask: Ask) -> None:
    loose = {"type": "object", "properties": {"a": {}}, "maxProperties": 3}
    named = tool("odd", loose)
    _, [sent] = ask(ASK | {"tools": [TOOLS[0], named | {"function": named["function"] | {"strict": False}}]})
    assert [(t["strict"], t["input_schema"] == loose) for t in sent["tools"]] == [(True, False), (False, True)]


def test_a_finished_turn_may_be_empty_and_has_nothing_to_send_back(ask: Ask) -> None:
    """The caller asks on: a retry would answer the same, and the turn is not refused content."""
    message, finish = turn(ask(model="empty")[0])
    assert (finish, message) == ("stop", {"role": "assistant", "content": ""})
    thought = chat.answered(provided("end_turn", "thinking"), "first", tools=True)
    assert (thought.finish, thought.text, thought.replay) == ("stop", "", None)


def test_what_the_provider_shows_of_a_turn_s_reasoning_is_its_reasoning_however_the_turn_ends() -> None:
    def thought(text: str) -> dict[str, Any]:
        return {"type": "thinking", "thinking": text, "signature": "s"}

    kept = {"type": "redacted_thinking", "data": "d"}
    message = provided("tool_use", "text", "tool_use")
    message.content[:0] = Message.construct(content=[thought("One."), thought(""), kept, thought("Two.")]).content
    for stop in ("tool_use", "max_tokens"):
        message.stop_reason = stop
        assert chat.answered(message, "first", tools=True).reasoning == "One.\n\nTwo."
    assert chat.answered(provided("end_turn", "thinking", "text"), "first", tools=True).reasoning == ""


@pytest.mark.parametrize(("failing", "status"), [("error:500:api_error", 502), ("break", 502)])
def test_a_request_with_tools_is_the_route_s_own_backend_s_to_answer(ask: Ask, failing: str, status: int) -> None:
    fallback = [{"backend": "second", "model": "agent"}]
    response, asked = ask(model=failing, fallback=fallback)
    assert (response.status_code, len(asked)) == (status, 1)  # a turn belongs to the model that wrote it
    response, asked = ask({k: v for k, v in ASK.items() if k != "tools"}, model="empty", fallback=fallback)
    assert (response.status_code, len(asked)) == (200, 2)


BLOCKS: dict[str, dict[str, Any]] = {
    "thinking": {"type": "thinking", "thinking": "", "signature": "s"},
    "text": {"type": "text", "text": "Some text.", "citations": None},  # a null of the provider's is part of the turn
    "tool_use": {"type": "tool_use", "id": "call-1", "name": "list", "input": {"é": 1.5, "a": None}},
}


def provided(stop: str | None, *types: str) -> Message:
    """A provider's message that stopped for `stop`, with a block of each of `types`."""
    message = {"id": "m", "type": "message", "role": "assistant", "model": "agent", "stop_reason": stop}
    usage = {"input_tokens": 10, "output_tokens": 3}
    return Message.construct(**message, usage=usage, content=[BLOCKS[name] for name in types])  # type: ignore[arg-type]


ENDS: dict[str | None, str] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "model_context_window_exceeded": "length",
    "tool_use": "tool_calls",
    "refusal": "content_rejected",
    "pause_turn": "upstream_error",  # of a tool the provider runs, which the gateway never sends
    "schema_enforcement_failed": "upstream_error",  # the arguments never fitted the schema: asked again, they may
    None: "upstream_error",  # the stream ended before its message did
}


def test_every_way_a_turn_with_tools_stops_is_mapped_and_only_a_finished_one_gives_calls_or_a_replay() -> None:
    assert set(get_args(StopReason)) < set(ENDS)
    for stop, end in ENDS.items():
        message = provided(stop, *(("text", "tool_use") if end != "stop" else ("text",)))
        if end in ("content_rejected", "upstream_error"):
            with pytest.raises(ApiError) as failed:
                chat.answered(message, "first", tools=True)
            assert (failed.value.code, failed.value.retryable) == (end, None), stop  # None: the code's own (10 §7)
            continue
        answer = chat.answered(message, "first", tools=True)
        assert (answer.finish, answer.text) == (end, "Some text."), stop
        assert bool(answer.calls) == (end == "tool_calls")
        whole = {"role": "assistant", "content": [BLOCKS["text"], *([BLOCKS["tool_use"]] if answer.calls else [])]}
        assert answer.replay == (None if end == "length" else whole)  # one cut in the middle of a call cannot go back
    [call] = chat.answered(provided("tool_use", "tool_use"), "first", tools=True).calls
    assert call.function.arguments == '{"é": 1.5, "a": null}'


def test_a_turn_s_calls_tell_it_and_one_that_stopped_for_a_call_it_lacks_did_not_finish() -> None:
    assert chat.answered(provided("end_turn", "text", "tool_use"), "first", tools=True).finish == "tool_calls"
    with pytest.raises(ApiError) as failed:
        chat.answered(provided("tool_use", "text"), "first", tools=True)
    assert failed.value.code == "upstream_error"


def test_a_call_whose_input_is_no_object_prints_nothing_of_it(recwarn: pytest.WarningsRecorder) -> None:
    odd = provided("tool_use", "tool_use")
    odd.content[0].input = [1, 2]  # type: ignore[union-attr, assignment]
    [call] = chat.answered(odd, "first", tools=True).calls  # the caller's check refuses it
    assert call.function.arguments == "[1, 2]" and not recwarn.list


@pytest.mark.parametrize(
    "kept",
    [(), ("message_start", "content_block_delta", "message_delta", "message_stop"), ("message_delta", "message_stop")],
)
def test_a_stream_the_sdk_cannot_put_together_is_an_upstream_error(
    ask: Ask, monkeypatch: pytest.MonkeyPatch, kept: tuple[str, ...]
) -> None:
    """No event at all, a part of a block that never began, and an end without a beginning."""
    events = stub.events
    monkeypatch.setattr(stub, "events", lambda answer: [event for event in events(answer) if event[0] in kept])
    response, _ = ask()
    assert (response.status_code, response.json()["error"]["code"]) == (502, "upstream_error")
