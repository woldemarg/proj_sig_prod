"""A chat answer in the gateway's terms, whichever backend type gave it (08 §6): its parts, the one rule of how it
ends, and the errors the adapters share.

An adapter names a message's stop in the contract's words (`stop`, `length`, `content_filter`, `tool_calls`) and leaves
one that has no word there, or none, as the provider gave it: that message did not finish.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import httpx
from ig_common.http import ApiError

from ig_llm_gateway.wire import AssistantMessage, Finish, ToolCall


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
    reasoning: str = field(default="", kw_only=True)  # what the provider shows of it, in a request with tools


@dataclass(frozen=True)
class Answer(Piece):
    finish: Finish
    usage: dict[str, int]  # prompt_tokens, completion_tokens, total_tokens and, when reported, cached_prompt_tokens
    calls: list[ToolCall] = field(default_factory=list)
    replay: dict[str, Any] | None = None  # the provider's message of a finished turn, in a request with tools

    def message(self) -> AssistantMessage:
        return AssistantMessage(
            role="assistant",
            content=self.text,
            tool_calls=self.calls or None,
            replay=self.replay,
            reasoning=self.reasoning or None,
        )


def finished(stop: str | None, text: bool, backend: str) -> Finish:
    """The finish of a completion that stopped for `stop` with or without `text`: a refusal is `content_rejected`, one
    without text that the cap did not cut is `Empty`, and one with text that did not finish was cut."""
    if stop == "content_filter":
        raise declined(backend)
    if stop != "length" and not text:
        raise Empty(backend)
    return "stop" if stop == "stop" else "length"


def turned(
    said: Piece,
    stop: str | None,
    usage: dict[str, int],
    calls: Iterable[ToolCall],
    message: dict[str, Any],
    backend: str,
) -> Answer:
    """The turn `said` of a request with tools, which stopped for `stop`: with its `calls` and, as the replay, the
    provider's `message`. One that the cap cut has its words alone, and its calls are not read, since the cut may be
    inside one. A finished one may be empty, and has nothing to send back; its calls tell a turn of calls, which some
    servers end with `stop`. One that did not finish is an upstream error, which the caller may retry."""
    if stop == "content_filter":
        raise declined(backend)
    if stop == "length":
        return Answer(said.id, said.model, said.text, "length", usage, reasoning=said.reasoning)
    made = list(calls)
    if stop != "stop" and not (made and stop == "tool_calls"):
        raise ApiError("upstream_error", f"the turn of backend {backend} did not finish: {stop}")
    replay = message if said.text or made else None
    finish: Finish = "tool_calls" if made else "stop"
    return Answer(said.id, said.model, said.text, finish, usage, made, replay, reasoning=said.reasoning)


def falls_back(error: ApiError) -> bool:
    """Whether the route's next backend is tried after `error` (08 §7, rule 3): never on a refusal or a rejected
    request."""
    return isinstance(error, Empty) or error.code in ("upstream_error", "upstream_timeout")


def declined(backend: str) -> ApiError:
    return ApiError("content_rejected", f"the model of backend {backend} declined the request")


def shapeless(backend: str) -> ApiError:
    return ApiError("upstream_error", f"backend {backend} answered in another shape")


def misconfigured(backend: str) -> ApiError:
    """The gateway's configuration is at fault, not the caller's request: the same request fails again."""
    return ApiError("upstream_error", f"backend {backend} refused the gateway's key, account or model", retryable=False)


def limited(backend: str, after: str | None, spent: bool = False) -> ApiError:
    """A provider's 429, whose `Retry-After` is `after`; one for a limit already `spent` fails until it is raised."""
    message = f"backend {backend} " + ("reached its spend limit" if spent else "is rate limiting")
    retry = {"Retry-After": after if after and after.isdigit() else "1"}
    return ApiError("rate_limited", message, retryable=not spent, headers=retry)


def failure(response: httpx.Response, backend: str) -> ApiError:
    """The error of 08 §6 for a server's answer that is not a success, by its status alone."""
    status = response.status_code
    if status == 429:
        return limited(backend, response.headers.get("Retry-After"))
    if status in (408, 504):
        return ApiError("upstream_timeout", f"backend {backend} timed out")
    if status in (401, 402, 403, 404):
        return misconfigured(backend)
    if 400 <= status < 500:
        return ApiError("invalid_request", f"backend {backend} rejected the request", {"status": status})
    return ApiError("upstream_error", f"backend {backend} failed")


def unreached(error: httpx.RequestError, backend: str) -> ApiError:
    """The error of 08 §6 for a request that got no whole answer."""
    if isinstance(error, httpx.TimeoutException):
        return ApiError("upstream_timeout", f"backend {backend} did not answer in time")
    return ApiError("upstream_error", f"backend {backend} could not be reached or broke off the request")
