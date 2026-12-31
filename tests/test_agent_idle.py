"""Whether a step of a look gave its context anything (tools/agent/idle.py; docs/plans/graph-exploration.md, N3.3)."""

from typing import Any

import pytest
from idle import Called, after, empty, stored


def ref(number: int, read: bool = False) -> dict[str, Any]:
    return {"ref": f"chunk:{number}", "read": read, "title": None, "document": "document:1"}


def call(tool: str, *refs: dict[str, Any], failed: bool = False) -> Called:
    return Called(tool, failed, refs)


LISTED = call("search", ref(1, read=True), ref(2))  # the first with its snippet, which is no reading of it
READ = call("read", ref(3, read=True))
HELD = [LISTED, READ]
REFUSED = call("search", failed=True)


@pytest.mark.parametrize(
    ("step", "says"),
    [
        ([REFUSED], True),
        ([call("read", failed=True), call("find_nodes", failed=True)], True),
        ([call("search", ref(1), ref(3))], True),  # each of them the context was listed, by a search or by a reading
        ([call("search")], True),  # it found nothing
        ([call("search", ref(1), ref(4))], False),
        ([call("read", ref(3, read=True))], True),
        ([call("read", ref(3), ref(4))], True),  # named, and no text of them given: all of a scope was read before
        ([call("read", ref(1, read=True))], False),  # its snippet alone was held
        ([call("read", ref(3, read=True), ref(5, read=True))], False),
        ([call("search", ref(1)), call("read", ref(3, read=True)), REFUSED], True),
        ([call("search", ref(1)), call("read", ref(4, read=True))], False),
        ([call("search", ref(1), {"ref": "entity:9", "read": False, "title": "A name", "document": None})], True),
    ],
)
def test_a_step_is_empty_when_each_call_of_it_was_refused_or_gave_the_passages_that_the_context_held(
    step: list[Called], says: bool
) -> None:
    assert empty(step, HELD) is says


@pytest.mark.parametrize("tool", ["facet", "map", "describe", "find_nodes", "find_entities", "neighbors"])
def test_a_call_of_another_tool_that_answers_is_never_empty(tool: str) -> None:
    assert empty([call(tool)], HELD) is False
    assert empty([call(tool, ref(1)), REFUSED, call("search", ref(1))], HELD) is False
    assert empty([call(tool, failed=True), REFUSED], HELD) is True


def test_a_step_of_the_notes_alone_is_passed_over_and_beside_other_calls_the_notes_say_nothing() -> None:
    notes = call("notes")
    assert empty([notes, notes], HELD) is None
    assert empty([call("notes", failed=True)], HELD) is None
    assert empty([notes, REFUSED], HELD) is True
    assert empty([notes, call("search", ref(9))], HELD) is False


def test_the_calls_of_one_step_are_held_against_what_stood_before_it_and_not_against_each_other() -> None:
    twice = [call("search", ref(7)), call("search", ref(7))]
    assert empty(twice, HELD) is False
    assert empty(twice, [*HELD, *twice]) is True


def test_the_empty_steps_are_counted_while_they_run_and_a_step_of_the_notes_neither_adds_nor_ends_them() -> None:
    new, old, notes = [call("search", ref(8))], [call("search", ref(1))], [call("notes")]
    assert after(0, empty(old, HELD)) == 1
    assert after(2, empty(old, HELD)) == 3
    assert after(2, empty(notes, HELD)) == 2
    assert after(2, empty(new, HELD)) == 0
    assert after(0, empty(new, [])) == 0 and after(0, empty(old, [])) == 0  # a context that holds nothing yet


def test_a_stored_step_is_read_as_the_call_that_it_was() -> None:
    kept = {"kind": "tool", "tool": "read", "error": None, "refs": [ref(3, read=True)], "outcome": "ok"}
    assert stored(kept) == Called("read", False, [ref(3, read=True)])
    refused = kept | {"tool": "search", "error": {"code": "repeated", "message": "…"}, "refs": [], "outcome": "error"}
    assert stored(refused) == Called("search", True, [])
    assert empty([stored(refused)], [stored(kept)]) is True and empty([stored(kept)], [stored(kept)]) is True
