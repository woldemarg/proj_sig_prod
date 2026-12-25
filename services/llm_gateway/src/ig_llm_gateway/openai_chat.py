"""The chat adapter of the `openai` backend type (08 §6): a chat request of the gateway's contract sent to a server that
speaks the OpenAI chat API, whole, streamed or with tools, over the gateway's own HTTP client.

The contract is in that API's shape, so a request goes out field for field, `temperature` included. What the shape has
no place for is not sent: a route's `effort` and `thinking`, and a tool result's `is_error`, whose content says it. A
turn goes back as the message object the server sent, every field of it, so a server's own field, such as its reasoning,
returns to it. A tool is not marked strict: which servers enforce a schema differs, and the caller checks the arguments.
ponytail: a turn with tools is one plain request, so the route's read timeout bounds the whole turn; read as a stream,
its calls put together from their parts, when a server's turns outlast it.
"""

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

import httpx
from ig_common.http import ApiError

from ig_llm_gateway.chat import Answer, Empty, Piece, declined, shapeless
from ig_llm_gateway.wire import CalledFunction, ChatRequest, Finish, ToolCall


@dataclass(frozen=True)
class Server:
    """Backend `name`: its address, its key and the route's timeouts, behind the gateway's client."""

    client: httpx.AsyncClient
    name: str
    base_url: str
    key: str
    timeouts: dict[str, float]

    def request(self, body: dict[str, Any]) -> dict[str, Any]:
        """The arguments of one request with `body`."""
        return {
            "method": "POST",
            "url": f"{self.base_url}/chat/completions",
            "json": body,
            "headers": {"Authorization": f"Bearer {self.key}"},
            "timeout": httpx.Timeout(**self.timeouts),
        }


def failure(response: httpx.Response, backend: str) -> ApiError:
    """The error of 08 §6 for an OpenAI-compatible server's answer that is not a success."""
    status = response.status_code
    if status == 429:
        after = response.headers.get("Retry-After", "")
        retry = {"Retry-After": after if after.isdigit() else "1"}
        return ApiError("rate_limited", f"backend {backend} is rate limiting", headers=retry)
    if status == 408:
        return ApiError("upstream_timeout", f"backend {backend} timed out")
    if status in (401, 403):
        return ApiError("upstream_error", f"backend {backend} refused the gateway's key", retryable=False)
    if 400 <= status < 500:
        return ApiError("invalid_request", f"backend {backend} rejected the request", {"status": status})
    return ApiError("upstream_error", f"backend {backend} failed")


def unreached(error: httpx.RequestError, backend: str) -> ApiError:
    """The error of 08 §6 for a request that got no whole answer."""
    if isinstance(error, httpx.TimeoutException):
        return ApiError("upstream_timeout", f"backend {backend} did not answer in time")
    return ApiError("upstream_error", f"backend {backend} could not be reached or broke off the request")


def translated(model: str, request: ChatRequest) -> dict[str, Any]:
    """The body for `request`, which `ChatRequest.refusal` lets pass, on the server's `model`."""
    messages = [
        message.replay
        if message.role == "assistant" and message.replay
        else message.model_dump(exclude_none=True, exclude={"is_error", "replay"})
        for message in request.messages
    ]
    body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": request.max_tokens}
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if request.tools:
        tools = [tool.model_dump(exclude={"function": {"strict"}}) for tool in request.tools]
        body |= {"tools": tools, "tool_choice": request.tool_choice}
    return body


def counted(usage: dict[str, Any] | None) -> dict[str, int]:
    """A server's usage under the contract's names; a server may report none."""
    usage = usage or {}
    prompt, output = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    counts = {"prompt_tokens": prompt, "completion_tokens": output, "total_tokens": prompt + output}
    return counts | ({"cached_prompt_tokens": int(cached)} if cached is not None else {})


def headed(answer: dict[str, Any], model: str) -> tuple[str, str]:
    """The id of an answer, or of a part of a streamed one, and the model that gave it: `model` where it names none."""
    return str(answer["id"]), str(answer.get("model") or model)


def spoken(part: dict[str, Any]) -> str:
    """The text of a message or of a streamed part of one."""
    text = part.get("content") or ""
    if not isinstance(text, str):
        raise TypeError("the content is no text")
    return text


def ended(stop: str | None, text: bool, backend: str) -> Finish:
    """The finish of a message that stopped for `stop`, by the rules of `chat.ended`."""
    if stop == "content_filter":
        raise declined(backend)
    if stop != "length" and not text:
        raise Empty(backend)
    return "stop" if stop == "stop" else "length"


def answered(answer: dict[str, Any], model: str, backend: str) -> Answer:
    """The server's whole `answer` in the gateway's terms."""
    [choice] = answer["choices"]
    text, stop = spoken(choice["message"]), choice.get("finish_reason")
    return Answer(*headed(answer, model), text, ended(stop, bool(text), backend), counted(answer.get("usage")))


def turned(answer: dict[str, Any], model: str, backend: str) -> Answer:
    """The server's `answer` to a request with tools, by the rules of `chat.turned`. Some servers stop a turn of calls
    with `stop`, so its calls tell it."""
    [choice] = answer["choices"]
    message, stop = choice["message"], choice.get("finish_reason")
    text, usage = spoken(message), counted(answer.get("usage"))
    if stop == "content_filter":
        raise declined(backend)
    if stop == "length":
        return Answer(*headed(answer, model), text, "length", usage)
    calls = [
        ToolCall(
            id=call["id"],
            type="function",
            function=CalledFunction(name=call["function"]["name"], arguments=call["function"]["arguments"]),
        )
        for call in message.get("tool_calls") or []
    ]
    if stop != "stop" and not (calls and stop == "tool_calls"):
        raise ApiError("upstream_error", f"the turn of backend {backend} did not finish: {stop}")
    replay = message if text or calls else None
    return Answer(*headed(answer, model), text, "tool_calls" if calls else "stop", usage, calls, replay)


async def complete(server: Server, body: dict[str, Any]) -> Answer:
    """One attempt at `body` on `server`; an answer without a completion's fields is `upstream_error`."""
    try:
        response = await server.client.request(**server.request(body))
        if not response.is_success:
            raise failure(response, server.name)
        return (turned if "tools" in body else answered)(response.json(), body["model"], server.name)
    except httpx.RequestError as error:
        raise unreached(error, server.name) from None
    except ValueError, KeyError, TypeError, AttributeError:  # no JSON, or JSON of another shape
        raise shapeless(server.name) from None


async def streamed(server: Server, body: dict[str, Any]) -> AsyncGenerator[Piece]:
    """One streamed attempt at `body` on `server`: each text delta as it comes, then the closing `Answer` with the
    finish and the usage, its text empty, as `chat.streamed` gives them. Closing it closes the server's stream."""
    sent = body | {"stream": True, "stream_options": {"include_usage": True}}
    text, stop, usage, last = False, None, None, None
    try:
        async with server.client.stream(**server.request(sent)) as response:
            if not response.is_success:
                raise failure(response, server.name)
            async for line in response.aiter_lines():
                if not line.startswith("data:") or line.removeprefix("data:").strip() == "[DONE]":
                    continue
                chunk = json.loads(line.removeprefix("data:"))
                if "error" in chunk:
                    raise ApiError("upstream_error", f"backend {server.name} failed")
                last = headed(chunk, body["model"])
                usage = chunk.get("usage") or usage
                for choice in chunk["choices"]:  # none in the chunk of the usage
                    stop = choice.get("finish_reason") or stop
                    if piece := spoken(choice.get("delta") or {}):
                        text = True
                        yield Piece(*last, piece)
    except httpx.RequestError as error:
        raise unreached(error, server.name) from None
    except ValueError, KeyError, TypeError, AttributeError:
        raise shapeless(server.name) from None
    if last is None or stop is None:
        raise ApiError("upstream_error", f"the stream of backend {server.name} ended before its message did")
    yield Answer(*last, "", ended(stop, text, server.name), counted(usage))
