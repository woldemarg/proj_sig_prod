"""The chat adapter of the `openai` backend type (08 §6): a chat request of the gateway's contract sent to a server that
speaks the OpenAI chat API, whole, streamed or with tools, over the gateway's own HTTP client.

The contract is in that API's shape, so a request goes out field for field, `temperature` included. A route whose
`thinking` is on has its `effort` sent as `reasoning_effort`, or `none` where the request says so; one with it off
sends nothing of either, since servers differ in how they are told so. A tool result's `is_error` has no place in the
shape, and its content says it. A turn goes back as the message object the server sent, every field of it, so a server's
own field, such as its reasoning, returns to it; that one is also the turn's `reasoning`, for a reader. A tool is not
marked strict: which servers enforce a schema differs, and the caller checks the arguments. A router that passes a model
on to several hosts is told which may serve it, in order, and no other: hosts differ in speed, window and tool calling.
ponytail: a turn with tools is one plain request, so the route's read timeout bounds the whole turn; read as a stream,
its calls put together from their parts, when a server's turns outlast it.
"""

import json
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
from ig_common.http import ApiError

from ig_llm_gateway.answers import Answer, Piece, declined, failure, finished, shapeless, turned, unreached
from ig_llm_gateway.wire import CalledFunction, ChatRequest, ToolCall


@dataclass(frozen=True)
class Server:
    """Backend `name`: its address, its key and the route's timeouts, behind the gateway's client."""

    client: httpx.AsyncClient
    name: str
    base_url: str
    key: str
    timeouts: dict[str, float]
    headers: dict[str, str]  # the correlation id and the trace context of the gateway's own caller

    def request(self, body: dict[str, Any]) -> dict[str, Any]:
        """The arguments of one request with `body`."""
        return {
            "method": "POST",
            "url": f"{self.base_url}/chat/completions",
            "json": body,
            "headers": self.headers | {"Authorization": f"Bearer {self.key}"},
            "timeout": httpx.Timeout(**self.timeouts),
        }


def translated(
    model: str, request: ChatRequest, effort: str | None = None, hosts: Sequence[str] = ()
) -> dict[str, Any]:
    """The body for `request`, which `ChatRequest.refusal` lets pass, on the server's `model`: a turn of calls has its
    `replay` to go as. `effort` is that of a route whose thinking is on; `hosts` are a router's that may serve it."""
    messages = [
        message.replay
        if message.role == "assistant" and message.replay
        else message.model_dump(exclude_none=True, exclude={"is_error", "replay", "reasoning", "tool_calls"})
        for message in request.messages
    ]
    body: dict[str, Any] = {"model": model, "messages": messages, "max_tokens": request.max_tokens}
    if request.temperature is not None:
        body["temperature"] = request.temperature
    if effort:  # the levels above `high` are not every server's
        body["reasoning_effort"] = request.effort or ("high" if effort in ("xhigh", "max") else effort)
    if request.tools:
        tools = [tool.model_dump(exclude={"function": {"strict"}}) for tool in request.tools]
        body |= {"tools": tools, "tool_choice": request.tool_choice}
    if hosts:  # with none, nothing is said: a server that is no router has no such field
        body["provider"] = {"order": hosts, "allow_fallbacks": False}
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


def spoken(part: dict[str, Any], backend: str) -> str:
    """The text of a message or of a streamed part of one; a refusal has a field of its own there."""
    if part.get("refusal"):
        raise declined(backend)
    text = part.get("content") or ""
    if not isinstance(text, str):
        raise TypeError("the content is no text")
    return text


def reasoned(message: dict[str, Any]) -> str:
    """What a server shows of its model's reasoning, in the field it has for it: the API itself names none."""
    shown = message.get("reasoning") or message.get("reasoning_content")
    return shown if isinstance(shown, str) else ""


def answered(answer: dict[str, Any], body: dict[str, Any], backend: str) -> Answer:
    """The server's whole `answer` in the gateway's terms, to the request `body`, with tools or without. Some servers
    end a turn with `tool_calls` where the cap cut it inside a call, which the count of its tokens tells."""
    [choice] = answer["choices"]
    message, stop, usage = choice["message"], choice.get("finish_reason"), counted(answer.get("usage"))
    said = Piece(*headed(answer, body["model"]), spoken(message, backend), reasoning=reasoned(message))
    if "tools" not in body:
        return Answer(said.id, said.model, said.text, finished(stop, bool(said.text), backend), usage)
    calls = (
        ToolCall(
            id=call["id"],
            type="function",
            function=CalledFunction(name=call["function"]["name"], arguments=call["function"]["arguments"]),
        )
        for call in message.get("tool_calls") or []
    )
    cut = stop == "tool_calls" and usage["completion_tokens"] >= body["max_tokens"]
    return turned(said, "length" if cut else stop, usage, calls, message, backend)


async def complete(server: Server, body: dict[str, Any]) -> Answer:
    """One attempt at `body` on `server`; an answer without a completion's fields is `upstream_error`."""
    try:
        response = await server.client.request(**server.request(body))
        if not response.is_success:
            raise failure(response, server.name)
        return answered(response.json(), body, server.name)
    except httpx.RequestError as error:
        raise unreached(error, server.name) from None
    except ValueError, KeyError, TypeError, AttributeError:  # no JSON, or JSON of another shape
        raise shapeless(server.name) from None


async def lines(response: httpx.Response) -> AsyncGenerator[str]:
    """The lines of an event stream. The client's own reader also ends a line at U+2028 and its like, which a server may
    leave unescaped inside a chunk."""
    rest = ""
    async for part in response.aiter_text():
        *whole, rest = (rest + part).split("\n")
        for line in whole:
            yield line
    yield rest


async def streamed(server: Server, body: dict[str, Any]) -> AsyncGenerator[Piece]:
    """One streamed attempt at `body` on `server`: each text delta as it comes, then the closing `Answer` with the
    finish and the usage; with tools that `Answer` alone, whole. Closing it closes the server's stream."""
    if "tools" in body:
        yield await complete(server, body)
        return
    sent = body | {"stream": True, "stream_options": {"include_usage": True}}
    text, stop, usage, last = False, None, None, None
    try:
        async with server.client.stream(**server.request(sent)) as response:
            if not response.is_success:
                raise failure(response, server.name)
            async for line in lines(response):
                data = line.removeprefix("data:").strip()
                if data == line.strip() or not data:  # another field, a comment, or an event's end
                    continue
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise ApiError("upstream_error", f"backend {server.name} failed")
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:  # none in the chunk of the usage
                    last, stop = headed(chunk, body["model"]), choice.get("finish_reason") or stop
                    if piece := spoken(choice.get("delta") or {}, server.name):
                        text = True
                        yield Piece(*last, piece)
        if last is None or stop is None:
            raise ApiError("upstream_error", f"the stream of backend {server.name} ended before its message did")
        end = Answer(*last, "", finished(stop, text, server.name), counted(usage))
    except httpx.RequestError as error:
        raise unreached(error, server.name) from None
    except ValueError, KeyError, TypeError, AttributeError:
        raise shapeless(server.name) from None
    yield end
