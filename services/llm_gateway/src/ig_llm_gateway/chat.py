"""The chat adapter of the `anthropic` backend type (08 §6, PL-62): a chat request of the gateway's contract sent to
the provider's Messages API through its official SDK, and the provider's answer and failures in the gateway's terms.

Each backend has a client of its own, with the SDK's retries off: one attempt per backend (08 §7, rule 2). The SDK is
built on another HTTP library than the gateway's embeddings client, so the two share nothing. `temperature` is never
sent, since the model refuses a value other than its default; the route's effort and thinking mode are. Only text
reaches the caller: thinking blocks are dropped, whole or streamed. A request with tools is answered whole with the
model's calls and, as `replay`, its turn as the provider sent it, thinking included, which goes back as it came. The SDK
logs every request's body at debug level, so its logger is held at info: no body is logged (08 §4).
"""

import json
import logging
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass, field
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

from ig_llm_gateway.wire import CalledFunction, ChatMessage, Finish, Tool, ToolCall

Effort = Literal["low", "medium", "high", "xhigh", "max"]
Thinking = Literal["disabled", "adaptive"]
CONFIGURATION = {"authentication_error", "billing_error", "permission_error", "not_found_error"}  # 401, 402, 403, 404
INVALID = {"invalid_request_error", "request_too_large"}  # 400, 413
LENGTH = {"max_tokens", "model_context_window_exceeded"}  # thinking shares the cap, so text may not have come
STOP = {"end_turn", "stop_sequence"}  # a finished answer: any other stop with text did not finish (a pause, a tool)
SPENT = {"enforced_spend_limit_reached", "contract_spend_limit_reached"}  # requests fail until access resumes
CACHED: CacheControlEphemeralParam = {"type": "ephemeral"}
logging.getLogger("anthropic").setLevel(logging.INFO)


class Empty(ApiError):
    """A completion without text, which the route's next backend may give (08 §7, rule 3)."""

    def __init__(self, backend: str) -> None:
        super().__init__("content_rejected", f"backend {backend} answered no text")


@dataclass(frozen=True)
class Piece:
    """Text of the message `id` of `model`: the whole text, or a streamed part of it."""

    id: str
    model: str
    text: str


@dataclass(frozen=True)
class Answer(Piece):
    finish: Finish
    usage: dict[str, int]  # prompt_tokens, completion_tokens, total_tokens and, when reported, cached_prompt_tokens
    calls: list[ToolCall] = field(default_factory=list)
    replay: dict[str, Any] | None = None  # the provider's message of a finished turn, in a request with tools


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
        return ApiError("upstream_error", f"backend {backend} refused the gateway's key or model", retryable=False)
    if kind in INVALID or status in (400, 413):
        details = {"status": status} if status >= 400 else None  # an error inside a stream has the stream's 200
        return ApiError("invalid_request", f"backend {backend} rejected the request", details)
    if kind == "rate_limit_error" or status == 429:
        after = error.response.headers.get("Retry-After", "")
        spent = error.error_code in SPENT
        message = f"backend {backend} " + ("reached its spend limit" if spent else "is rate limiting")
        retry = {"Retry-After": after if after.isdigit() else "1"}
        return ApiError("rate_limited", message, retryable=not spent, headers=retry)
    return ApiError("upstream_error", f"backend {backend} failed")


def declined(backend: str) -> ApiError:
    return ApiError("content_rejected", f"the model of backend {backend} declined the request")


def ended(stop: str | None, text: bool, backend: str) -> Finish:
    """The finish of a message that stopped for `stop` with or without `text`: a refusal is `content_rejected`, and a
    completion without text that the cap did not cut is `Empty`."""
    if stop == "refusal":
        raise declined(backend)
    if stop not in LENGTH and not text:
        raise Empty(backend)
    return "stop" if stop in STOP else "length"


def counted(fresh: int, read: int | None, written: int | None, output: int) -> dict[str, int]:
    """The usage under the OpenAI names: cache reads and writes count in the prompt."""
    prompt = fresh + (read or 0) + (written or 0)
    usage = {"prompt_tokens": prompt, "completion_tokens": output, "total_tokens": prompt + output}
    return usage | ({"cached_prompt_tokens": read} if read is not None else {})


def read(message: Message) -> tuple[str, dict[str, int]]:
    """The text of `message`, and its usage."""
    text = "".join(block.text for block in message.content if block.type == "text")
    used = message.usage
    cached, written = used.cache_read_input_tokens, used.cache_creation_input_tokens
    return text, counted(used.input_tokens, cached, written, used.output_tokens)


def answered(message: Message, backend: str) -> Answer:
    """`message` in the gateway's terms."""
    text, usage = read(message)
    return Answer(message.id, message.model, text, ended(message.stop_reason, bool(text), backend), usage)


def turned(message: Message, backend: str) -> Answer:
    """`message`, a turn of a request with tools, in the gateway's terms: its text, its calls and its replay. One that
    the cap cut, which may be inside a call, has its text alone; a finished one may have none of them. A stop this
    adapter does not know, or none, is a turn that did not finish: an upstream error, which the caller may retry."""
    stop = message.stop_reason
    if stop == "refusal":
        raise declined(backend)
    if stop != "tool_use" and stop not in STOP | LENGTH:
        raise ApiError("upstream_error", f"the turn of backend {backend} did not finish: {stop}")
    text, usage = read(message)
    if stop in LENGTH:
        return Answer(message.id, message.model, text, "length", usage)
    calls = [
        ToolCall(
            id=block.id,
            type="function",
            function=CalledFunction(name=block.name, arguments=json.dumps(block.input, ensure_ascii=False)),
        )
        for block in message.content
        if block.type == "tool_use"
    ]
    if bool(calls) != (stop == "tool_use"):
        raise shapeless(backend)
    blocks = [block.to_dict(warnings=False) for block in message.content]  # a warning would print the model's words
    replay = {"role": "assistant", "content": blocks} if text or calls else None
    return Answer(message.id, message.model, text, "tool_calls" if calls else "stop", usage, calls, replay)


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
        next one of a loop begins with it, and up to the system text, which a change of `choice` leaves standing."""
        mode: ThinkingConfigParam = {"type": "adaptive"} if self.thinking == "adaptive" else {"type": "disabled"}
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


def shapeless(backend: str) -> ApiError:
    return ApiError("upstream_error", f"backend {backend} answered in another shape")


async def complete(sdk: anthropic.AsyncAnthropic, backend: str, call: Call) -> Answer:
    """One attempt at `call` on `backend`; with tools it is read as a stream, so that a long turn does not wait on a
    silent connection. The SDK does not check an answer's shape: a body that is no JSON, or JSON without a message's
    fields, fails here as `upstream_error`."""
    try:
        if call.tools:
            async with sdk.messages.stream(**call.arguments()) as events:
                return turned(await events.get_final_message(), backend)
        return answered(await sdk.messages.create(**call.arguments()), backend)
    except anthropic.APIError as error:
        raise failure(error, backend) from None
    except ValueError, LookupError, AttributeError, TypeError, AssertionError, RuntimeError:  # what the SDK trips on
        raise shapeless(backend) from None


async def streamed(sdk: anthropic.AsyncAnthropic, backend: str, call: Call) -> AsyncGenerator[Piece]:
    """One streamed attempt at `call` on `backend`: each text delta as it comes, then the closing `Answer` with the
    finish and the usage, its text empty. It fails as `complete` does, also after text came: an error event, a broken,
    shapeless or unfinished stream, a refusal. Closing it closes the provider's stream."""
    begun: Message | None = None
    stopped: RawMessageDeltaEvent | None = None
    text = False
    try:
        async with await sdk.messages.create(**call.arguments(), stream=True) as events:
            async for event in events:
                if event.type == "message_start":
                    begun = event.message
                elif event.type == "message_delta":
                    stopped = event  # its usage is cumulative
                elif event.type == "content_block_delta" and event.delta.type == "text_delta" and event.delta.text:
                    if begun is None:
                        raise shapeless(backend)
                    text = True
                    yield Piece(begun.id, begun.model, event.delta.text)
    except anthropic.APIError as error:
        raise failure(error, backend) from None
    except ValueError, AttributeError, TypeError:
        raise shapeless(backend) from None
    if begun is None or stopped is None:
        raise ApiError("upstream_error", f"the stream of backend {backend} ended before its message did")
    start, end = begun.usage, stopped.usage  # the end's input counts, where given, are the final ones

    def last(name: str) -> Any:
        return getattr(start, name) if getattr(end, name) is None else getattr(end, name)

    usage = counted(
        last("input_tokens"), last("cache_read_input_tokens"), last("cache_creation_input_tokens"), end.output_tokens
    )
    yield Answer(begun.id, begun.model, "", ended(stopped.delta.stop_reason, text, backend), usage)


def falls_back(error: ApiError) -> bool:
    """Whether the route's next backend is tried after `error` (08 §7, rule 3): never on a refusal or a rejected
    request."""
    return isinstance(error, Empty) or error.code in ("upstream_error", "upstream_timeout")
