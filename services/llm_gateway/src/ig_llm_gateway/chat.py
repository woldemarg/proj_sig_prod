"""The chat adapter of the `anthropic` backend type (08 §6, PL-62): a chat request of the gateway's contract sent to
the provider's Messages API through its official SDK, and the provider's answer and failures in the gateway's terms.

Each backend has a client of its own, with the SDK's retries off: one attempt per backend (08 §7, rule 2). The SDK is
built on another HTTP library than the gateway's own client, so the two share nothing. `temperature` is never
sent, since the model refuses a value other than its default; the route's effort and thinking mode are. Of a request
without tools only text reaches the caller: thinking blocks are dropped, whole or streamed. One with tools is answered
whole with the model's calls, what the provider shows of its thinking as `reasoning` and, as `replay`, its turn as the
provider sent it, thinking included, which goes back as it came. The SDK logs every request's body at debug level, so
its logger is held at info: no body is logged (08 §4).
"""

import json
import logging
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

import anthropic
from anthropic.types import (
    CacheControlEphemeralParam,
    Message,
    MessageParam,
    RawMessageDeltaEvent,
    ThinkingConfigParam,
    ToolParam,
    ToolResultBlockParam,
)
from ig_common.http import ApiError

from ig_llm_gateway.answers import Answer, Piece, finished, limited, misconfigured, shapeless, turned
from ig_llm_gateway.wire import CalledFunction, ChatMessage, Tool, ToolCall

Effort = Literal["low", "medium", "high", "xhigh", "max"]
Thinking = Literal["disabled", "adaptive"]
CONFIGURATION = {"authentication_error", "billing_error", "permission_error", "not_found_error"}  # 401, 402, 403, 404
INVALID = {"invalid_request_error", "request_too_large"}  # 400, 413
STOPS = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",  # thinking shares the cap, so text may not have come
    "model_context_window_exceeded": "length",
    "refusal": "content_filter",
    "tool_use": "tool_calls",
}
SPENT = {"enforced_spend_limit_reached", "contract_spend_limit_reached"}  # requests fail until access resumes
CACHED: CacheControlEphemeralParam = {"type": "ephemeral"}
logging.getLogger("anthropic").setLevel(logging.INFO)


def client(base_url: str, key: str) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=key, base_url=base_url, max_retries=0)


def translated(messages: Sequence[ChatMessage]) -> tuple[str, list[MessageParam]]:
    """The provider's `system` parameter and messages for a request's, which `ChatRequest.refusal` lets pass: the
    `system` messages joined in their order, a turn with its `replay` as that, the results of a turn's calls, which are
    the messages after it, as one message in the calls' order, the others as they come."""
    system = "\n\n".join(message.content for message in messages if message.role == "system")
    rest: list[MessageParam] = []
    for at, message in enumerate(messages, 1):
        if message.role == "user":
            rest.append({"role": "user", "content": message.content})
        elif message.role == "assistant":
            rest.append(cast(MessageParam, message.replay or {"role": "assistant", "content": message.content}))
            if calls := [call.id for call in message.tool_calls or []]:
                results: dict[str, ToolResultBlockParam] = {
                    result.tool_call_id: {
                        "type": "tool_result",
                        "tool_use_id": result.tool_call_id,
                        "content": result.content,
                        "is_error": result.is_error,
                    }
                    for result in messages[at : at + len(calls)]
                    if result.role == "tool"
                }
                rest.append({"role": "user", "content": [results[call] for call in calls]})
    return system, rest


def offered(tools: list[Tool]) -> list[ToolParam]:
    """The provider's form of `tools`. It holds the arguments of a strict one to a part of its schema; the SDK moves the
    rest, a length or a maximum, into the descriptions, and the caller checks the arguments again."""
    out: list[ToolParam] = []
    for function in (tool.function for tool in tools):
        schema = function.parameters
        try:
            if function.strict:
                schema = anthropic.transform_schema(schema)
        except (ValueError, TypeError, AttributeError, AssertionError) as error:  # what it cannot express, or no schema
            message = f"the schema of tool {function.name} cannot be enforced: {error}"
            raise ApiError("invalid_request", message) from None
        out.append(
            {
                "name": function.name,
                "description": function.description,
                "input_schema": schema,
                "strict": function.strict,
            }
        )
    return out


def failure(error: anthropic.APIError, backend: str) -> ApiError:
    """The error of 08 §6 for the SDK's `error`, by the provider's error type, then by status: an error inside a stream
    carries no useful status."""
    if isinstance(error, anthropic.APITimeoutError):  # a subclass of the connection error
        return ApiError("upstream_timeout", f"backend {backend} did not answer in time")
    if isinstance(error, anthropic.APIConnectionError):
        return ApiError("upstream_error", f"backend {backend} could not be reached")
    if not isinstance(error, anthropic.APIStatusError):
        return shapeless(backend)
    kind, status = error.type, error.status_code
    if kind == "timeout_error" or status == 504:
        return ApiError("upstream_timeout", f"backend {backend} timed out")
    if kind in CONFIGURATION or status in (401, 402, 403, 404):  # the gateway's configuration, not the request
        return misconfigured(backend)
    if kind in INVALID or status in (400, 413):
        details = {"status": status} if status >= 400 else None  # an error inside a stream has the stream's 200
        return ApiError("invalid_request", f"backend {backend} rejected the request", details)
    if kind == "rate_limit_error" or status == 429:
        return limited(backend, error.response.headers.get("Retry-After"), error.error_code in SPENT)
    return ApiError("upstream_error", f"backend {backend} failed")


def counted(fresh: int, read: int | None, written: int | None, output: int) -> dict[str, int]:
    """The usage under the OpenAI names: cache reads and writes count in the prompt."""
    prompt = fresh + (read or 0) + (written or 0)
    usage = {"prompt_tokens": prompt, "completion_tokens": output, "total_tokens": prompt + output}
    return usage | ({"cached_prompt_tokens": read} if read is not None else {})


def stopped(reason: str | None) -> str | None:
    """A provider's stop reason in the words of `answers`."""
    return STOPS.get(reason or "", reason)


def answered(message: Message, backend: str, tools: bool) -> Answer:
    """`message`, the whole answer to a request with `tools` or without, in the gateway's terms."""
    text = "".join(block.text for block in message.content if block.type == "text")
    thoughts = [block.thinking for block in message.content if block.type == "thinking" and block.thinking]
    said = Piece(message.id, message.model, text, reasoning="\n\n".join(thoughts))
    stop, used = stopped(message.stop_reason), message.usage
    cached, written = used.cache_read_input_tokens, used.cache_creation_input_tokens
    usage = counted(used.input_tokens, cached, written, used.output_tokens)
    if not tools:
        return Answer(said.id, said.model, said.text, finished(stop, bool(said.text), backend), usage)
    calls = (
        ToolCall(
            id=block.id,
            type="function",
            function=CalledFunction(name=block.name, arguments=json.dumps(block.input, ensure_ascii=False)),
        )
        for block in message.content
        if block.type == "tool_use"
    )
    blocks = [block.to_dict(warnings=False) for block in message.content]  # a warning would print the model's words
    return turned(said, stop, usage, calls, {"role": "assistant", "content": blocks}, backend)


@dataclass(frozen=True)
class Call:
    """What one attempt sends: the route's provider model, effort, thinking mode and timeouts, and the request's
    `system` text, messages, `max_tokens` and tools with their choice."""

    model: str
    effort: Effort
    thinking: Thinking
    timeouts: dict[str, float]
    system: str
    messages: list[MessageParam]
    max_tokens: int
    tools: list[ToolParam]
    choice: Literal["auto", "none"]

    def arguments(self) -> dict[str, Any]:
        """The SDK's arguments. With tools the provider is asked to cache the request up to its last block, since the
        next one of a loop begins with it, and up to the system text, which a change of `choice` leaves standing; and to
        show a summary of the thinking, which it otherwise leaves empty and bills the same."""
        mode: ThinkingConfigParam = {"type": "disabled"}
        if self.thinking == "adaptive":
            mode = {"type": "adaptive", "display": "summarized"} if self.tools else {"type": "adaptive"}
        sent = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": self.messages,
            "system": self.system or anthropic.omit,
            "thinking": mode,
            "output_config": {"effort": self.effort},
            "timeout": anthropic.Timeout(**self.timeouts),
        }
        if self.tools:
            sent |= {"tools": self.tools, "tool_choice": {"type": self.choice}, "cache_control": CACHED}
            if self.system:
                sent["system"] = [{"type": "text", "text": self.system, "cache_control": CACHED}]
        return sent


async def complete(sdk: anthropic.AsyncAnthropic, backend: str, call: Call) -> Answer:
    """One attempt at `call` on `backend`; with tools it is read as a stream, so that a long turn does not wait on a
    silent connection. The SDK does not check an answer's shape: a body that is no JSON, or JSON without a message's
    fields, fails here as `upstream_error`."""
    try:
        if call.tools:
            async with sdk.messages.stream(**call.arguments()) as events:
                return answered(await events.get_final_message(), backend, tools=True)
        return answered(await sdk.messages.create(**call.arguments()), backend, tools=False)
    except anthropic.APIError as error:
        raise failure(error, backend) from None
    except ValueError, LookupError, AttributeError, TypeError, AssertionError:  # what the SDK trips on
        raise shapeless(backend) from None


async def streamed(sdk: anthropic.AsyncAnthropic, backend: str, call: Call) -> AsyncGenerator[Piece]:
    """One streamed attempt at `call` on `backend`: each text delta as it comes, then the closing `Answer` with the
    finish and the usage, its text empty. It fails as `complete` does, also after text came: an error event, a broken,
    shapeless or unfinished stream, a refusal. Closing it closes the provider's stream."""
    begun: Message | None = None
    end: RawMessageDeltaEvent | None = None
    text = False
    try:
        async with await sdk.messages.create(**call.arguments(), stream=True) as events:
            async for event in events:
                if event.type == "message_start":
                    begun = event.message
                elif event.type == "message_delta":
                    end = event  # its usage is cumulative
                elif event.type == "content_block_delta" and event.delta.type == "text_delta" and event.delta.text:
                    if begun is None:
                        raise shapeless(backend)
                    text = True
                    yield Piece(begun.id, begun.model, event.delta.text)
    except anthropic.APIError as error:
        raise failure(error, backend) from None
    except ValueError, AttributeError, TypeError:
        raise shapeless(backend) from None
    if begun is None or end is None:
        raise ApiError("upstream_error", f"the stream of backend {backend} ended before its message did")
    start, final = begun.usage, end.usage  # the end's input counts, where given, are the final ones

    def last(name: str) -> Any:
        return getattr(start, name) if getattr(final, name) is None else getattr(final, name)

    usage = counted(
        last("input_tokens"), last("cache_read_input_tokens"), last("cache_creation_input_tokens"), final.output_tokens
    )
    yield Answer(begun.id, begun.model, "", finished(stopped(end.delta.stop_reason), text, backend), usage)
