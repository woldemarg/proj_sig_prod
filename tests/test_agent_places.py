"""Whether the map can place a question (tools/agent/places.py), over a map of three communities without a service."""

from typing import Any

import httpx
import pytest
from places import NAMELESS, Json, Placed, share, shares

HOLDS = {"community:1": range(5), "community:2": range(5, 7), "community:3": range(7, 10)}  # of ten passages
NEAR = (5, 6, 7, 0)  # nearest to whatever is asked


class Map(Placed):
    """A map of one domain, whose tools answer from the two tables above, two passages a page."""

    def asked(self, name: str, **given: Any) -> Json:
        if name == "map":
            return {"nodes": [{"ref": one} for one in (HOLDS if "parent" in given else ("community:9",))]}
        if name == "find_nodes":
            return {"nodes": [{"ref": "community:3"}][: given["limit"]]}
        if name == "search":
            return {"results": [{"ref": f"chunk:{one}"} for one in NEAR]}
        ((node,),) = (one["in"] for one in given["scope"]["all"])
        held, at = HOLDS[node], int(given.get("cursor", 0))
        page = {"items": [{"ref": f"chunk:{one}"} for one in held[at : at + 2]]}
        return page | ({"next_cursor": str(at + 2)} if at + 2 < len(held) else {})


@pytest.fixture
def placed() -> Map:
    return Map(httpx.Client(), "corpus", 2)


def test_a_node_is_read_to_its_last_page_and_the_largest_stand_first(placed: Map) -> None:
    assert placed.chunks("community:1") == {f"chunk:{one}" for one in range(5)}
    assert placed.largest() == ["community:1", "community:3", "community:2"]


def test_of_the_nearest_passages_the_node_that_holds_the_most_leads_and_of_two_the_larger(placed: Map) -> None:
    assert placed.nearest("what is told", placed.largest()) == ["community:2", "community:1"]
    placed.held["community:1"] = {"chunk:1"}  # none of the nearest, so there is one node less to lead
    assert placed.nearest("what is told", ["community:1", "community:2"]) == ["community:2"]


def test_a_planted_sentence_is_held_by_any_of_the_references_that_give_it() -> None:
    assert share([{"chunk:1", "document:8"}, {"chunk:2"}], {"chunk:1", "chunk:3"}) == 0.5


def test_each_way_is_told_with_what_its_nodes_hold_of_the_corpus(placed: Map) -> None:
    where = {"f1": {"chunk:5"}, "f2": {"chunk:9"}}
    named = {"family": "sweep", "by": "type", "language": "en", "question": "Which?", "items": [{"facts": ["f1"]}]}
    subject = named | {"by": "subject", "items": [{"facts": ["f1"]}, {"facts": ["f1", "f2"]}]}
    overview = {"family": "overview", "language": "en", "question": "What?", "items": [{"facts": []}]}
    assert shares(placed, [named, subject, overview], where) == {
        ("sweep", "en"): [[0, 0.3, 1, 0.7, 0, 0.8, 0, 0.3]],
        (NAMELESS, "en"): [[0.5, 0.3, 0.5, 0.7, 0.5, 0.8, 0.5, 0.3]],
    }
