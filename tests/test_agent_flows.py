"""The script that carries the agent's flows out without a model (tools/agent/flows.py), over answers made up here."""

import json
from typing import Any

import flows
import pytest
from agenttest import SHIPPED
from ig_agent.loop import FRAME, NOT_RUN, OWN
from ig_agent.profile import Profile
from ig_agent.results import LEAST, Result, failed


class Graph:
    """The catalogue's answers by tool, each a list that is given in turn; what was asked, with its bound."""

    def __init__(self, **answers: Any) -> None:
        self.answers, self.asked = answers, list[tuple[str, dict[str, Any], int]]()

    def __call__(self, name: str, arguments: dict[str, Any], bound: int) -> Result:
        self.asked.append((name, arguments, bound))
        answer = self.answers[name].pop(0) if isinstance(self.answers[name], list) else self.answers[name]
        return answer if isinstance(answer, Result) else Result(json.dumps(answer))


@pytest.fixture
def profile() -> Profile:
    return Profile.model_validate(SHIPPED["window-64k"])


def test_a_clause_of_words_takes_their_beginnings_and_a_part_is_known_by_its_form() -> None:
    assert flows.words("The motors of 12 small pumps") == ["moto", "smal", "pump"]
    said = "The unit takes a KX-4 and a Bellows. Then a KX-4 goes, and the Motor goes."
    assert flows.designations([said], but="the motor") == ["KX-4", "Bellows"]


def test_the_calls_of_a_step_share_its_bound_and_those_it_does_not_hold_are_asked_again(profile: Profile) -> None:
    graph, limits = Graph(search={"results": []}, read={"extracts": []}), profile.limits
    walk, read = flows.Walk(graph, profile), ("read", {"refs": ["chunk:1"]})
    walk.step(("search", {"query": "a"}), read)
    walk.step(*[read] * 3)
    bounds, room = [bound for _, _, bound in graph.asked], limits.step_chars - OWN
    assert sorted(bounds[:2]) == sorted([limits.result_chars, min(limits.read_chars, room // 2 - FRAME)])
    assert bounds[2:] == [room // 3 - FRAME] * 3 and walk.steps == 2
    small = flows.Walk(graph := Graph(read={"extracts": []}), Profile.model_validate(SHIPPED["window-32k"]))
    assert len(small.step(*[read] * 8)) == 8 and small.steps == 2
    room, bounds = small.limits.step_chars - OWN, [bound for _, _, bound in graph.asked]
    assert bounds[:4] == [(room - 8 * FRAME - 4 * len(NOT_RUN.content)) // 4] * 4 and min(bounds) >= LEAST


def test_a_name_is_taken_by_the_entities_that_carry_it(profile: Profile) -> None:
    listed = [{"ref": "entity:1", "match": "prefix"}, {"ref": "entity:2", "match": "exact"}]
    walk = flows.Walk(Graph(find_entities=[{"entities": listed}, {"entities": listed[:1]}, {"entities": []}]), profile)
    assert flows.forms(walk, "A") == (["entity:2"], [])
    assert flows.forms(walk, "A") == (["entity:1"], [])
    with pytest.raises(flows.Stuck, match="no entity"):
        flows.forms(walk, "A")


def test_a_follow_up_ends_with_a_text_unless_the_first_turn_read_all_there_is(profile: Profile) -> None:
    def walked(*results: str) -> None:
        graph = Graph(
            map={"nodes": []},
            find_entities={"entities": [{"ref": "entity:1", "match": "exact"}]},
            facet={"items": [{"ref": "community:1"}]},
            read=[{"extracts": [{"text": {"chunk:1": "T"}}]}, {"extracts": []}],
            search={"results": [{"ref": ref} for ref in results]},
        )
        flows.follow_up(flows.Walk(graph, profile), ("A", "Part"))
        assert graph.asked[-1][1]["scope"]["all"][-1] == {"not": {"in": ["chunk:1"]}}

    walked()
    with pytest.raises(flows.Stuck, match="no text"):
        walked("chunk:2")


@pytest.mark.parametrize(
    ("read", "held", "said"),
    [
        ({"extracts": [{"text": {"chunk:1": "T"}}]}, True, "focused: 1/1, 2, 4, 0, 0"),
        ({"extracts": [{"text": {"chunk:1": "T" * 100_000}}]}, False, "focused: 1/1, 2, 4, 0, 0"),  # past its bound
        ({"cut": "0 of 1 extracts fit", "extracts": []}, False, "{'no text': 1}"),
        (failed("invalid_arguments", "refs: no such reference", 1000), False, "{'invalid_arguments': 1}"),
        (failed("timeout", "too long", 1000), False, "{'timeout': 1}"),
    ],
)
def test_a_walk_holds_where_it_ends_with_a_text(
    profile: Profile,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    read: Any,
    held: bool,
    said: str,
) -> None:
    graph = Graph(map={"nodes": []}, search={"results": [{"ref": "chunk:1"}]}, read=read, facet={"items": []})
    monkeypatch.setattr(flows, "flows", lambda of: {"focused": (flows.focused, ["a subject"])})
    assert flows.walked(profile, lambda one: flows.Walk(graph, one), flows.Subjects([], [], [], [])) is held
    printed = capsys.readouterr().out
    assert said in printed and "a subject" not in printed
