"""What a reply of the model is and how a message goes back to it (docs/agent/04 §7.2), without the turn that it
belongs to."""

from typing import Any

from ig_agent import catalogue, workspace
from ig_agent.results import Result
from ig_agent.transcript import Usage

Message = dict[str, Any]
NOTES = {"notes": workspace.tool()}  # the one tool that is not over the graph
writes = catalogue.writes(catalogue.definitions([*catalogue.TOOLS, *NOTES], NOTES))  # whether a text writes out a call


def answers(reply: Message) -> bool:
    """Whether the reply ended by itself with a text, and none that writes out a call."""
    return bool(reply["finish_reason"] == "stop" and reply["content"].strip() and not writes(reply["content"]))


def nothing(reply: Message) -> bool:
    """Whether the reply neither answers nor calls."""
    return not answers(reply) and not reply.get("tool_calls")


def why(reply: Message) -> str:
    """Why a reply is nothing: the cap cut it, it calls for more than a step can answer, it wrote a call as text, or it
    is empty."""
    ended = "written" if writes(reply["content"]) else "empty"
    return {"length": "cut", "crowded": "crowded"}.get(reply["finish_reason"], ended)


def counted(usage: Usage, told: dict[str, Any]) -> Usage:
    """`usage` with a call of the model, as the gateway answered it."""
    took = told["usage"]
    return Usage(
        model=told["model"],
        calls=usage.calls + 1,
        prompt_tokens=usage.prompt_tokens + took["prompt_tokens"],
        cached_prompt_tokens=usage.cached_prompt_tokens + (took.get("cached_prompt_tokens") or 0),
        completion_tokens=usage.completion_tokens + took["completion_tokens"],
    )


def worded(text: str) -> Message:
    """A `text` as a reply that came to its end."""
    return {"role": "assistant", "content": text, "finish_reason": "stop"}


def back(reply: Message) -> Message:
    """A reply as it goes back: as it came, but for the reasoning, which is a reader's."""
    return {key: reply[key] for key in ("role", "content", "tool_calls", "replay") if reply.get(key) is not None}


def parsed(call: Message) -> dict[str, Any] | None:
    """A call's arguments as they are kept, or None where they are no JSON object that can be."""
    given = catalogue.meaning(call["function"]["arguments"])
    return given if isinstance(given, dict) else None


def of_notes(call: Message) -> bool:
    return bool(call["function"]["name"] == "notes")


def looked(history: list[Message]) -> bool:
    """Whether the model has looked for anything itself, beyond what the turn opened with."""
    return any(not of_notes(call) for one in history for call in one.get("tool_calls") or [])


def called(call: Message) -> tuple[str, Any]:
    """The tool that a call names, and its arguments, as the text they are where they are no object."""
    return call["function"]["name"], parsed(call) or call["function"]["arguments"]


def told(call: Message, result: Result) -> Message:
    failed = result.error is not None
    return {"role": "tool", "tool_call_id": call["id"], "content": result.message(), "is_error": failed}


def ending(messages: list[Message], said: str) -> list[Message]:
    """`said` after the last of the `messages`: a message of its own after the results would teach the model to end its
    turn there (§6.3)."""
    if messages and messages[-1]["role"] == "tool":
        return [*messages[:-1], messages[-1] | {"content": f"{messages[-1]['content']}\n\n{said}"}]
    return [*messages, {"role": "user", "content": said}]
