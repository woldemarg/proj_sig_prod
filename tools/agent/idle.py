"""Whether a step of a look gave its context anything (docs/plans/graph-exploration.md, N3.3): read from the
references that the results of its calls gave, as a turn's record stores them (`StepRef` of the agent's contract), and
never from the answer. `steps.py` counts recorded turns by it. Nothing in the service calls it: by that count no rule
that would end a look was taken, so only the stored form of a step is read here."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, NamedTuple

PASSED = "notes"  # what a step wrote down is no look: a step of it alone neither adds to the empty ones nor ends them


class Called(NamedTuple):
    """A call of a tool, as a step keeps it: whether it was refused, and what it referred to."""

    tool: str
    failed: bool
    refs: Sequence[Mapping[str, Any]]  # each a `StepRef` of the agent's contract


def stored(step: Mapping[str, Any]) -> Called:
    """A step of a tool as a turn's record keeps it."""
    return Called(step["tool"], bool(step["error"]), step["refs"])


def passages(call: Called, whole: bool = False) -> set[str]:
    """The passages that a call named; `whole`, those whose text it gave, which a reading does and no listing."""
    if whole and call.tool != "read":
        return set()
    return {one["ref"] for one in call.refs if one["ref"].startswith("chunk:") and (one["read"] or not whole)}


def empty(step: Sequence[Called], before: Iterable[Called]) -> bool | None:
    """Whether each call of a step was refused, or was a search that listed only passages which the calls `before` it
    in the context had named, or a reading that gave no text which they had not. None for a step of the notes alone.
    The calls of one step run at once, so each is held against what stood before the step.
    ponytail: a passage longer than a result, read on from where it was cut, counts as read at its first part."""
    looked = [call for call in step if call.tool != PASSED]
    if not looked:
        return None
    held = [*before]
    named, read = (set[str]().union(*(passages(one, whole) for one in held)) for whole in (False, True))

    def nothing(call: Called) -> bool:
        if call.failed:
            return True
        if call.tool == "search":
            return passages(call) <= named
        return call.tool == "read" and passages(call, whole=True) <= read  # another tool that answers gave something

    return all(map(nothing, looked))


def after(running: int, gave: bool | None) -> int:
    """How many steps running were empty once one is over that `empty` says `gave` of."""
    return running if gave is None else running + 1 if gave else 0
