"""An answer that comes before the look is done (docs/agent/04 §7.2): the loop says what is left, by the parts of the
question and by what the graph has of the things that the turn looked for, and takes the answer where nothing is."""

from collections.abc import Callable
from typing import Any

import pytest
from agenttest import (
    BASIS,
    BROKEN,
    EMPTY,
    READER,
    READS,
    Model,
    calls,
    extract,
    found,
    graph,
    marks,
    part,
    profile,
    says,
    turned,
)
from ig_agent import navigation, prompt
from ig_agent.profile import Profile
from ig_agent.transcript import TurnDelta
from ig_agent.unread import MOST, WHOLE, sought, unread
from ig_common.http import ApiError

LOOKS = {"look_on": True, "rewrite": False}
NAMED = calls(("search", {"query": "A OR B"}))
DRAFT, ALL = says("Of A [chunk:1]."), says("None.")
Answer = Callable[[str, dict[str, Any]], dict[str, Any]]


def on(**changed: Any) -> Profile:
    return profile(context=LOOKS | changed.pop("context", {}), **changed)


def entity(number: int, name: str, match: str = "exact") -> dict[str, Any]:
    one = {"ref": f"entity:{number}", "name": name, "label": "place", "match": match, "chunks": None}
    return (
        one
        | dict.fromkeys(("mention_degree", "name_degree"), 9)
        | {
            "anchor_status": "pending",
            "status": "active",
            "redirect": None,
        }
    )


def having(known: dict[str, int], sent: list[tuple[str, Any]] | None = None, match: str = "exact") -> Answer:
    """Navigation that knows these names, each an entity by its place that so many passages mention. A passage's number
    begins with its entity's: `chunk:200` is the first that mentions `entity:2`."""
    names = [*known]

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if sent is not None:
            sent.append((path, body))
        if path == "search":
            return found()
        if path == "entities:search":
            items = [entity(names.index(body["name"]) + 1, body["name"], match)] if body["name"] in names else []
            return {"items": items, "total": len(items), "truncated": False, "basis": BASIS}
        if "scope" not in body:
            return extract("The text.")
        [of, *less] = body["scope"]["all"]
        number = int(of["mentions"][0][7:])
        gone = {ref for one in less for ref in one["not"]["in"]}
        left = [n for n in range(100 * number, 100 * number + known[names[number - 1]]) if f"chunk:{n}" not in gone]
        size = {"chunks": len(left), "documents": len(left)}
        return part(*left[:1], left=len(left[1:])) | {"scope_size": size, "resolved": []}

    return answer


def of(answer: Answer) -> navigation.Navigation:
    return navigation.Navigation(graph(answer))


def last(model: Model, sent: int) -> str:
    return str(model.sent[sent]["messages"][-1]["content"])


def test_what_a_call_looks_for_is_its_names_and_the_entities_of_its_scope() -> None:
    scope = {"all": [{"mentions": ["entity:5", "entity:6"]}, {"not": {"in": ["chunk:1"]}}]}
    assert [*sought("search", {"query": " A  OR B OR A", "scope": scope})] == ["A", "B", "entity:5", "entity:6"]
    assert [*sought("find_entities", {"name": "A"})] == ["A"]
    assert [*sought("read", {"scope": scope, "query": "A"})] == ["entity:5", "entity:6"]
    assert [*sought("read", {"refs": ["chunk:1"]})] == [*sought("search", {})] == []


def test_the_passages_on_a_thing_that_the_turn_was_not_given_are_counted() -> None:
    graph = of(having({"A": 3, "B": 1, "C": WHOLE + 1, "D": WHOLE}))
    left = unread(graph, "c", READER, ["A", "B", "C", "D", "Unknown", "entity:1"], ["chunk:100", "chunk:200"])
    # of B there is no other, of C more than are read one by one; and a thing looked for twice is one
    assert left == {"entity:4": ("D", WHOLE), "entity:1": ("A", 2)}
    assert unread(graph, "c", READER, ["A", "D"], [], told=["entity:4"]) == {"entity:1": ("A", 3)}
    assert unread(of(having({"A": 3}, match="prefix")), "c", READER, ["A"], []) == {}  # another name than was asked
    many = {f"N{n}": n + 1 for n in range(MOST + 3)}
    assert [one for one, _ in unread(of(having(many)), "c", READER, many, []).values()] == [*reversed(many)][:MOST]


def test_what_navigation_does_not_answer_for_is_left_out() -> None:
    def fails(at: str) -> Answer:
        def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
            if path == at:
                raise ApiError("dependency_unavailable", "gone")
            return having({"A": 3})(path, body)

        return answer

    for at in ("entities:search", "chunks:read"):
        assert unread(of(fails(at)), "c", READER, ["A"], []) == {}


def test_an_answer_that_leaves_something_out_goes_back_with_what_is_left() -> None:
    model = Model(NAMED, DRAFT, says("- who keeps B\n\n- when"), says("Of A and of B [chunk:1] [chunk:2]."))
    given, kept = turned(model, on(), having({"A": 3}), question="Who keeps A and B, and when?")
    [_, before, check, back] = model.sent
    # a request of its own: the question and the draft, no tools, no reasoning, and nothing of it is shown
    assert [one["role"] for one in check["messages"]] == ["system", "user"] and "tools" not in check
    assert check["messages"][0]["content"] == prompt.CHECKING and check["effort"] == "none"
    assert last(model, 2) == prompt.CHECK.format(question="Who keeps A and B, and when?", draft="Of A [chunk:1].")
    assert {one.call for one in given if isinstance(one, TurnDelta)} == {2, 4}
    parts = prompt.LACKING.format(parts="- who keeps B\n- when")
    things = prompt.MENTIONED.format(things="- A, entity:1: 3", ref="entity:1")
    assert last(model, 3) == prompt.UNFINISHED.format(left=f"{parts}\n\n{things}")
    assert back["messages"][:-1] == [*before["messages"], {"role": "assistant", "content": "Of A [chunk:1]."}]
    assert marks(kept) == [(3, "again", {"reason": "unfinished"})] and kept.usage.calls == 4
    assert kept.answer and kept.answer.text.startswith("Of A and of B")


def test_a_thing_that_a_scope_named_is_told_of_by_the_name_that_a_result_gave_it() -> None:
    lists = calls(("facet", {"by": "entity"}))
    model = Model(lists, calls(("read", {"scope": {"all": [{"mentions": ["entity:1"]}]}})), DRAFT, ALL, DRAFT)
    known = having({"A": 3})

    def answer(path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path != "chunks:facet":
            return known(path, body)
        item = {"ref": "entity:1", "name": "A", "label": "place", "chunks": 3, "of_item": 3}
        size = {"scope_size": {"chunks": 3, "documents": 3}, "resolved": []}
        return {"by": "entity", "items": [item], "total": 1, "truncated": False, "basis": BASIS} | size

    turned(model, on(), answer)
    assert "- A, entity:1: 2" in last(model, 4)


def test_an_answer_that_leaves_nothing_out_stands() -> None:
    cut = says("- who keeps B", "length")  # a check that does not come to its end says nothing
    for check, sent in ((ALL, 3), (says("- none"), 3), (says("NONE"), 3), (cut, 3), (EMPTY, 3), (BROKEN, 4)):
        _, kept = turned(model := Model(NAMED, DRAFT, check), on(), having({}))
        assert kept.answer and kept.answer.text.startswith("Of A") and len(model.sent) == sent
        assert [reason for _, _, reason in marks(kept)] == [{"reason": "broken"}] * (sent - 3)  # it goes once more
    _, kept = turned(model := Model(NAMED, DRAFT), profile(context={"rewrite": False}), having({"A": 3}))
    assert kept.answer and len(model.sent) == 2  # a profile that does not say so has no such look


def test_a_thing_is_told_of_once_and_the_parts_as_long_as_they_become_fewer() -> None:
    two, one = says("- who\n- when"), says("- when")
    more = calls(("search", {"query": "B"}))
    model = Model(NAMED, DRAFT, two, more, DRAFT, one, READS[0], DRAFT, one)
    _, kept = turned(model, on(), having({"A": 3, "B": 2}))
    told = [str(body["messages"][-1]["content"]) for body in model.sent if "tools" in body]
    back = [one for one in told if "not taken as the answer" in one]
    assert ["- A, entity:1: 3" in one for one in back] == [True, False]
    assert ["- B, entity:2: 2" in one for one in back] == [True, False] and "- who" not in back[1]
    assert len(model.sent) == 9 and kept.answer and len(marks(kept)) == 2


@pytest.mark.parametrize(
    ("second", "stands"),
    [
        ("Of A and of B [chunk:1] [chunk:2].", "Of A and of B"),
        ("I will look for B.", "Of A "),
        ("B [chunk:9].", "Of A "),
    ],
)
def test_where_nothing_is_called_after_that_the_better_of_the_two_stands(second: str, stands: str) -> None:
    _, kept = turned(Model(NAMED, DRAFT, ALL, says(second)), on(), having({"A": 3}))
    assert kept.answer and kept.answer.text.startswith(stands)


def test_a_look_that_goes_on_is_written_from_all_that_it_read() -> None:
    model = Model(NAMED, DRAFT, ALL, READS[0], says("Of A, more [chunk:1]."), ALL, says("The answer [chunk:1]."))
    _, kept = turned(model, on(context={"rewrite": True}), having({"A": 3}))
    assert [reason for _, _, reason in marks(kept)] == [{"reason": "unfinished"}, {"reason": "draft"}]
    assert "Of A, more" in last(model, 6) and kept.answer and kept.answer.text.startswith("The answer")


def test_a_budget_that_is_spent_takes_the_answer_as_it_is() -> None:
    for steps, sent in ((4, 2), (5, 3), (6, 4)):  # no call is left for the check; for the look after it; for neither
        model = Model(NAMED, DRAFT, ALL, says("I look for more."))
        _, kept = turned(model, on(budget={"steps": steps}), having({"A": 3}))
        assert (len(model.sent), kept.usage.calls) == (sent, sent) and kept.answer and not kept.answer.partial


def test_a_context_that_has_no_room_for_that_is_left_and_the_next_one_is_told() -> None:
    script = (NAMED, DRAFT, ALL, says("- A [chunk:1]"), DRAFT, ALL, says("Of A, more [chunk:1]."))
    turned(probe := Model(*script), on(), having({"A": 3}))
    room = probe(probe.sent[1])["usage"]["prompt_tokens"] + 20  # which the draft passes
    _, kept = turned(model := Model(*script), on(context={"handoff_tokens": room}), having({"A": 3}))
    assert [code for _, code, _ in marks(kept)] == ["again", "handoff", "again"]
    assert "- A, entity:1: 3" in last(model, 6) and kept.answer and kept.answer.text.startswith("Of A, more")
