"""What a turn's trace shows beside the calls of its model (docs/agent/07 §2): each step of the graph in short, and each
call of a tool with what the model reads of it. Without an open trace nothing is kept (`ig_common.tracing`)."""

import functools
from collections.abc import Callable
from typing import Any

from ig_common import tracing
from langgraph.types import Command, Overwrite

from ig_agent.results import Result

ELSEWHERE = {"card", "draft", "failed", "had", "history", "reply", "usage"}  # of a change: in short, or in the calls


def node[**P, C](step: Callable[P, C]) -> Callable[P, C]:
    """A step of the graph, which takes its state and gives a change of it or a command. The state is never shown
    whole: its texts stand in the calls under the step."""

    @functools.wraps(step)
    def run(*given: P.args, **named: P.kwargs) -> C:
        with tracing.span(step.__name__, "CHAIN", lambda: begins(given[0])) as span:
            change = step(*given, **named)
            span.gave(lambda: decided(change))
            return change

    return run


def begins(state: Any) -> dict[str, Any]:
    """What a step starts from: the sizes of its context, the calls made, and those of its flags that are set."""
    sizes = {"messages": len(state["history"]), "results": len(state["had"]), "tokens": state["size"]}
    flags = {name: state[name] for name in ("last", "missed", "offered", "lacking") if state[name]}
    return sizes | {"calls": state["usage"].calls} | flags


def decided(change: Any) -> dict[str, Any]:
    """What a step changes: the reply it goes on with, the lines that the loop sends of its own, and what is short as it
    is. A line that the loop puts at the end of a tool's result is read in the next request."""
    if isinstance(change, Command):
        return {"goto": change.goto} | decided(change.update or {})
    said = {name: value for name, value in change.items() if name not in ELSEWHERE}
    if "reply" in change:
        said["reply"] = tracing.shown(change["reply"])
    lines = change.get("history", [])
    if not isinstance(lines, Overwrite) and (own := [one["content"] for one in lines if one["role"] == "user"]):
        said["said"] = own
    return said


def tool[**P, R: (Result, tuple[Result, int])](
    called: Callable[..., tuple[str, Any]],
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """For what runs a tool: `called`, given the same, names it and its arguments. The step is open while the tool runs,
    and is not made where the call's row is: a call that was under way when its turn was stopped, or that raised, has no
    row that says how it ended, and its step does."""

    def around(run: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(run)
        def ran(*given: P.args, **named: P.kwargs) -> R:
            name, asked = called(*given, **named)
            with tracing.span(name, "TOOL", asked) as span:
                made = run(*given, **named)
                result = made[0] if isinstance(made, tuple) else made
                span.gave(result.message)
                if result.error:
                    span.failed("{code}: {message}".format(**result.error))
                return made

        return ran

    return around
