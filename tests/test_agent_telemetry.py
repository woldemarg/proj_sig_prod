"""How the model of a recorded turn worked with its tools (tools/agent/telemetry.py; docs/plans/graph-navigation.md,
N4.1)."""

import json
from typing import Any

import pytest
import telemetry
from test_agent_arms import COLD, OTHER, PAPER, PARENT, TOLD, ref, text, tool, within

Json = dict[str, Any]
THIRD = "document:00000000-0000-0000-0000-000000000003"


def turned(*rows: Json, said: str = "", family: str = "place") -> Json:
    steps = [row | {"seq": n} for n, row in enumerate(rows)]
    return {"asked": {"family": family}, "turn": {"steps": steps, "answer": {"text": said, "inclusions": []}}}


def fruits(*rows: Json, said: str = "") -> list[int]:
    return telemetry.fruitful(turned(*rows, said=said))


def test_a_call_names_the_references_of_its_input_but_those_that_a_clause_leaves_out() -> None:
    scope = {"all": [{"in": [COLD, PAPER]}, {"mentions": ["entity:4"], "link": "any"}, {"not": {"in": [TOLD]}}]}
    assert telemetry.asks({"scope": scope, "from": "chunk:5", "query": "concept:x and chunk:6"}) == {
        COLD, PAPER, "entity:4", "chunk:5",
    }  # fmt: skip
    assert telemetry.asks({"refs": ["chunk:1", PAPER], "around": 0, "node_ref": PARENT}) == {"chunk:1", PAPER, PARENT}


def test_a_call_is_read_as_the_service_read_it() -> None:
    named, written = telemetry.named, json.dumps({"all": [{"in": [COLD]}]})
    assert named(tool(2, "search", query="q", scope=written)) == {COLD}  # a text, which the service sets right
    assert named(tool(2, "read", refs="chunk:1, chunk:2")) == {"chunk:1", "chunk:2"}  # as `read` splits it
    assert named(tool(2, "read", refs=["chunk:1, chunk:2", "[chunk:7]"])) == {"chunk:1", "chunk:2", "chunk:7"}
    assert named(tool(2, "other", path=PAPER)) == {PAPER}  # a tool that the catalogue has not
    assert named(tool(2, "search", scope={"all": [{"in": [COLD]}]})) == {COLD}  # refused: it has no query


def test_a_call_over_the_graph_comes_to_something_where_a_later_call_reads_by_what_it_gave() -> None:
    lists, reads = tool(1, "find_nodes", ref(COLD), query="q"), tool(2, "read", text(1), **within(COLD))
    assert fruits(lists, reads) == [0]
    again = tool(2, "find_nodes", ref(COLD), ref(TOLD), query="q")
    assert fruits(lists, again, tool(3, "read", text(1), **within(COLD))) == [0, 1]  # both gave it
    assert fruits(tool(0, "map", ref(COLD)), lists, reads) == [1]  # though the opening had named the node
    assert fruits(lists, reads | {"call": 1}) == []  # written before the list was seen
    assert fruits(tool(0, "read", text(1)), lists, reads) == []  # which the turn had
    assert fruits(tool(0, "read", text(1)), lists, tool(2, "read", text(1), text(2), **within(COLD))) == [1]
    count = tool(2, "facet", text(1), by="chunk", **within(COLD))  # the one of these that gives text
    assert fruits(lists, count) == [0] == fruits(lists, count, said="So [chunk:1].")  # cited, and led to nothing
    passages = tool(1, "find_nodes", ref(COLD), text(1), query="q")
    assert fruits(passages, said="So [chunk:1].") == [] and fruits(passages, reads, said="So [chunk:1].") == []
    assert fruits(passages, tool(2, "read", text(1), text(2), refs=["chunk:1"])) == [0]
    assert fruits(tool(0, "map", ref(COLD)), reads) == []  # the loop's own call is none of the model's
    assert fruits(lists | {"error": {"code": "upstream_timeout"}}, reads) == []


def test_a_description_comes_to_something_by_its_node_too_and_an_entity_s_search_by_its_mentions() -> None:
    lists, told = tool(1, "find_nodes", ref(COLD), query="q"), tool(2, "describe", ref(PAPER), node_ref=COLD)
    reads = tool(3, "read", text(1), **within(COLD))
    assert fruits(lists, told, reads) == [0, 1] and fruits(lists, told, tool(3, "read", text(1), refs=[PAPER])) == [1]
    beside = tool(2, "neighbors", ref(TOLD), node_ref=COLD)
    assert fruits(lists, beside, reads) == [0]  # which told nothing of the node that it was asked of
    of = {"scope": {"all": [{"mentions": ["entity:4"]}]}}
    assert fruits(tool(1, "find_entities", ref("entity:4"), name="A"), tool(2, "search", text(1), query="q", **of)) == [
        0
    ]


def test_a_search_comes_to_something_where_the_answer_or_a_note_cites_what_it_was_the_first_to_give() -> None:
    finds, reads = (
        tool(1, "search", text(1), ref("chunk:2"), query="q"),
        tool(2, "read", text(1), text(2, OTHER), refs=[]),
    )
    assert fruits(finds, reads, said="So [chunk:1].") == [0] and fruits(finds, reads, said="So [chunk:2].") == [1]
    assert fruits(finds, reads, said=f"So [{OTHER}].") == [1] and fruits(finds, reads, said="So [chunk:7].") == []
    assert fruits(tool(1, "search", ref("chunk:2"), query="q"), tool(2, "read", text(2), refs=["chunk:2"])) == []
    notes = tool(3, "notes", command="create", path="findings/a.md", content="It is so [chunk:1].")
    assert fruits(finds, reads, notes) == [0] and fruits(finds, reads, notes | {"input": {"content": 5}}) == []
    changed = {"command": "str_replace", "path": "findings/a.md", "old": "so", "new": "so [chunk:1]"}
    assert fruits(finds, reads, tool(3, "notes", **changed)) == [0]


def test_the_notes_that_the_loop_writes_are_no_calls_of_the_model() -> None:
    loops = {"path": "findings/read-1.md"}
    wrote, looks = tool(2, "notes", command="create", **loops), tool(3, "notes", command="view", **loops)
    mine = tool(3, "notes", command="create", path="findings/mine.md")
    assert telemetry.own([tool(0, "map"), wrote, looks, mine]) == [looks, mine]


def test_a_cited_document_is_told_by_what_first_gave_it() -> None:
    def by(*rows: Json, said: str) -> dict[str, int]:
        return dict(telemetry.reached(turned(*rows, said=said)))

    finds = tool(1, "search", text(1), ref("chunk:3", document=OTHER), query="q")
    into = tool(2, "read", text(1), text(3, OTHER), text(5, THIRD), **within(COLD))
    assert by(finds, into, said="[chunk:1] [chunk:3] [chunk:5]") == {"plain": 1, "graph": 2}  # by who gave the text
    assert by(finds, into, said=f"[chunk:5] [{THIRD}]") == {"graph": 1}  # a document, by whatever it is named
    assert by(tool(0, "search", text(1)), finds, said="[chunk:1]") == {"opening": 1}
    assert by(tool(1, "find_nodes", ref("chunk:1", document=PAPER), query="q"), into, said="[chunk:1]") == {"graph": 1}
    bare = tool(1, "find_nodes", ref("chunk:1"), query="q")  # a card that had no room for the document's title
    plain = tool(2, "read", text(1), refs=["chunk:1"])
    assert by(bare, plain, said="[chunk:1]") == by(bare, plain, said=f"[{PAPER}]") == {"graph": 1}
    of = {"scope": {"all": [{"mentions": ["entity:4"]}]}}
    assert by(tool(1, "facet", ref(PAPER), by="document", **of), said=f"[{PAPER}]") == {"entity": 1}
    both = {"scope": {"all": [{"mentions": ["entity:4"]}, {"in": [COLD]}]}}
    assert by(tool(1, "read", text(1), **both), said="[chunk:1]") == {"graph": 1}
    assert by(finds, said=f"[{THIRD}] [concept:1]") == {"session": 1}  # a node is no document


def test_a_document_on_a_card_is_the_graph_s_only_where_a_call_goes_by_the_card() -> None:
    def by(*rows: Json, said: str = "[chunk:1]") -> dict[str, int]:
        return dict(telemetry.reached(turned(*rows, said=said)))

    card = tool(1, "find_nodes", ref(COLD), ref("chunk:1", document=PAPER), query="q")
    finds = tool(2, "search", text(1), query="p")
    assert by(card, finds) == {"plain": 1}  # nothing used it
    assert by(card, tool(2, "read", text(1), refs=["chunk:1"])) == {"graph": 1}
    assert by(card, tool(2, "read", text(2), refs=[PAPER]), said="[chunk:2]") == {"graph": 1}  # by the document
    assert by(card, tool(1, "read", text(1), refs=["chunk:1"])) == {"plain": 1}  # written before the card was seen
    bare = tool(1, "describe", ref("chunk:1"), node_ref=COLD)  # a description names a passage without its document
    assert by(bare, tool(2, "read", text(1), refs=["chunk:1"])) == {"graph": 1}
    listed = tool(1, "search", ref("chunk:1", document=PAPER), query="q")
    later, reads = card | {"call": 2}, tool(3, "read", text(1), refs=["chunk:1"])
    assert by(listed, later, reads) == {"plain": 1}  # a search had named it first
    assert by(listed, tool(2, "read", text(1), refs=["chunk:1"], **within(COLD))) == {"graph": 1}  # but a node is named
    both = tool(2, "read", text(1), text(3, OTHER), refs=["chunk:1", "chunk:3"])
    other = tool(1, "search", ref("chunk:3", document=OTHER), query="q")
    assert by(card, other, both, said="[chunk:1] [chunk:3]") == {"graph": 1, "plain": 1}  # each by its own reference
    of = {"scope": {"all": [{"mentions": ["entity:4"]}]}}
    facet = tool(1, "facet", ref(PAPER), by="document", **of)
    assert by(facet, tool(2, "read", text(1), refs=[PAPER])) == {"entity": 1}
    assert by(card, said=f"[{PAPER}]") == {"graph": 1}  # cited by its name, with no text of it


def test_the_tools_are_printed_by_the_families_of_the_questions(capsys: pytest.CaptureFixture[str]) -> None:
    lists, reads = tool(1, "find_nodes", ref(COLD), query="q"), tool(2, "read", text(1), **within(COLD))
    bad, same = tool(3, "read", failed="invalid_arguments"), tool(3, "read", failed="repeated")
    one = turned(tool(0, "map"), lists, reads, bad, same, same, said="So [chunk:1].", family="focused")
    two, wide = turned(said="So.", family="follow-up"), turned(tool(1, "notes"), family="overview")
    telemetry.printed({"a": [one, two, wide], "b": [two]})
    said = capsys.readouterr().out
    assert "| a | one fact | 2 | find_nodes | 50% | 0.5 | 0% | 0% | 100% |  |" in said
    assert "| a | one fact | 2 | read | 50% | 2.0 | 25% | 50% | 25% |  |" in said and "| map |" not in said
    assert "| a | overview | 1 | notes | 100% | 1.0 | 0% | 0% |  |  |" in said
    assert "| a | one fact | 2 | 0.5 | 0% | 0% | 100% | 0% | 0% |" in said and "| b | one fact | 1 | 0.0 |" in said


def test_a_list_of_nodes_with_few_cards_is_told_by_the_cards_that_it_had_room_for() -> None:
    def few(*counts: dict[str, int]) -> str:
        [row] = telemetry.rows([turned(*(tool(1, "find_nodes", query="q") | {"counts": one} for one in counts))])
        return str(row[-1])

    assert few({"nodes": 25, "cards": 8}, {"nodes": 25, "cards": 7}) == "50%"
    assert few({"nodes": 3, "cards": 3}) == "0%" and few({"nodes": 3, "cards": 2}) == "100%"
    assert few({"nodes": 25}) == "" and few({"nodes": 25}, {"nodes": 9, "cards": 0}) == "100%"  # as before the cards
