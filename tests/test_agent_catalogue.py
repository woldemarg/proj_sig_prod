"""The agent's tools against navigation's own app on a small corpus (plan A5.3, A5.8): what a scope selects, what is
found, counted and read in it, the references a reading makes citable, the nodes of the map, and navigation's refusals
as results."""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from ig_agent import catalogue, navigation
from navigationtest import client
from pgtest import needs_database, rows
from scopetest import holding

pytestmark = needs_database
READER = navigation.Reader("reader-1", "reader", str(uuid.uuid4()))


@pytest.fixture
def graph(url: str) -> Iterator[navigation.Navigation]:
    with client(url) as served:
        yield navigation.Navigation(served)


def called(graph: navigation.Navigation, tool: str, /, **arguments: Any) -> tuple[catalogue.Result, dict[str, Any]]:
    result = catalogue.run(graph, tool, arguments, "c", READER, 12000)
    return result, json.loads(result.content)


def test_a_search_gives_a_chunk_by_its_snippet_and_a_reading_whole_and_both_can_be_cited(
    url: str, graph: navigation.Navigation
) -> None:
    m = holding(url)
    [(a,)] = rows(url, "SELECT 'document:' || document_id FROM ingestion.documents WHERE external_id = 'a'")
    scope = {"all": [{"in": [a]}]}
    found, said = called(graph, "search", query="alpha", scope=scope, k=1)
    assert said["scope_size"] == {"chunks": 3, "documents": 1} and said["mode_used"] == "lexical"
    [hit] = said["results"]
    assert (hit["ref"], hit["in_scope"]) == (f"chunk:{m.a0}", True)
    assert hit["document"] == {"ref": a, "title": "t", "date": "2024-01-15", "kind": "report"}
    assert found.counts == {"scope_chunks": 3, "scope_documents": 1, "results": 1, "documents": 1}
    assert [ref["read"] for ref in found.refs] == [True]

    whole, said = called(graph, "read", refs=[a])
    [extract] = said["extracts"]
    assert (extract["complete"], extract["next"], said["truncated"]) == (True, None, False)
    assert [*extract["text"]] == [f"chunk:{n}" for n in (m.a0, m.a1, m.a2)]
    assert "alpha" in "".join(extract["text"].values())
    assert whole.refs == [
        {"ref": ref, "read": True, "title": "t", "document": a} for ref in extract["text"]
    ] and whole.counts == {"documents": 1, "chunks": 3, "chars": len("".join(extract["text"].values()))}
    assert whole.basis == found.basis and set(whole.basis or {}) == {"epoch", "run_id"}

    part, said = called(graph, "read", refs=[a], max_chars=3)  # less than the first chunk
    [extract] = said["extracts"]
    [(ref, text)] = extract["text"].items()
    assert (ref, len(text), extract["next"]) == (f"chunk:{m.a0}", 3, f"chunk:{m.a1}")
    assert "read it alone with a larger max_chars" in said["cut"] and said["left"] == {"documents": 0, "chunks": 2}
    assert [(ref["ref"], ref["read"]) for ref in part.refs] == [(f"chunk:{m.a0}", True), (f"chunk:{m.a1}", False)]
    _, said = called(graph, "read", refs=[a], max_chars=whole.counts["chars"] - 1)
    [extract] = said["extracts"]
    assert len(extract["text"]) == 2 and not extract["complete"] and "cut" not in said
    _, said = called(graph, "read", refs=[a], max_chars=said["chars"])  # two chunks fill the budget: neither is cut
    assert said["extracts"] == [extract] and "cut" not in said
    _, said = called(graph, "read", refs=[a], max_chars=said["chars"] - 1)  # nor is the first, which fits whole
    [extract] = said["extracts"]
    assert len(extract["text"]) == 1 and not extract["complete"] and "cut" not in said


def test_a_scope_is_read_on_past_the_passages_that_navigation_no_longer_holds(
    url: str, graph: navigation.Navigation
) -> None:
    m = holding(url)
    [(a,)] = rows(url, "SELECT 'document:' || document_id FROM ingestion.documents WHERE external_id = 'a'")
    had = [f"chunk:{n}" for n in (m.b1, m.a0, m.elsewhere)]  # one retired, and one of another corpus
    left = catalogue.run(graph, "read", {"scope": {"all": [{"in": [a]}]}}, "c", READER, 12000, had=had)
    assert not left.error and left.chunks() == [f"chunk:{m.a1}", f"chunk:{m.a2}"]


def test_what_navigation_refuses_is_a_result_that_says_why(url: str, graph: navigation.Navigation) -> None:
    holding(url)
    for name, arguments, code, says in (
        ("read", {}, "invalid_request", "refs, a scope or both"),
        ("search", {"query": "q", "scope": {"all": [{"in": ["concept:999999"]}]}}, "not_found", "concept:999999"),
    ):
        result, said = called(graph, name, **arguments)
        assert (result.error or {})["code"] == said["error"]["code"] == code and says in said["error"]["message"]


def test_the_map_and_its_nodes_come_as_the_corpus_has_them(url: str, graph: navigation.Navigation) -> None:
    m = holding(url)
    t1, t2, m1, m2 = (f"community:{n}" for n in (m.t1, m.t2, m.m1, m.m2))
    k1, k2 = (f"concept:{n}" for n in (m.k1, m.k2))
    result, said = called(graph, "map")
    assert (said["corpus"]["documents"], said["corpus"]["chunks"], said["corpus"]["entity_types"]) == (8, 10, [])
    assert said["corpus"]["dated"] == {"documents": 2, "from": "2024-01-15", "to": "2024-02-30"}
    assert [one["ref"] for one in said["nodes"]] == [t1, t2] == [one["ref"] for one in result.refs]
    assert said["borders"] == [{"between": [t1, t2], "weight": 0.1}] and set(result.basis or {}) == {"epoch", "run_id"}
    _, said = called(graph, "map", parent=t1)
    assert said["nodes"] == [
        {"ref": m1, "size": 4, "title": "A title", "terms": ["t"], "state": "fresh"},
        {"ref": m2, "size": 2, "state": "absent"},
    ]

    result, said = called(graph, "describe", node_ref=m1)  # its text, though this process reaches no description API
    assert (said["title"], said["text"], said["terms"], said["parent"]) == ("A title", "A text.", ["t"], t1)
    assert "why" not in said and result.counts == {"chars": 7, "sources": 0}
    _, said = called(graph, "describe", node_ref=t1)
    assert (said["state"], "text" in said) == ("absent", False) and "description service" in said["why"]
    _, said = called(graph, "describe", node_ref=f"concept:{m.k5}")
    assert (said["status"], said["became"]) == ("split", [k2, f"concept:{m.k3}"])

    above, over = {"ref": m1, "title": "A title", "state": "fresh"}, {"ref": t1, "state": "absent"}
    for level, first in (  # by words, and so without passages
        (0, {"ref": k1, "title": "t", "size": 3, "state": "absent", "community": above, "domain": t1}),
        (1, above | {"size": 4, "domain": over, "concepts": 1}),
        (2, {"ref": t1, "size": 6, "state": "absent", "concepts": 1}),
    ):
        _, said = called(graph, "find_nodes", query="t", level=level)
        assert said["mode_used"] == "lexical" and said["total"] == len(said["nodes"]) == 1
        assert {key: value for key, value in said["nodes"][0].items() if key not in ("score", "terms")} == first
    _, said = called(graph, "find_nodes", query="t", parent=t2)
    assert said["nodes"] == []

    for node, relation, near in (
        (k1, "RELATED_TO", {"ref": k2, "size": 1, "state": "absent", "weight": 0.7, "community": above}),
        (m1, "BRIDGES", {"ref": m2, "size": 2, "state": "absent", "weight": 0.3, "domain": over}),
        (f"entity:{m.ada}", "CO_MENTIONED", {"ref": f"entity:{m.bo}", "title": "Bo", "size": 3}),
    ):
        _, said = called(graph, "neighbors", node_ref=node)
        assert (said["relation"], said["nodes"][0]) == (relation, near)


def test_entities_are_found_by_name_and_a_scope_is_counted_to_its_end(url: str, graph: navigation.Navigation) -> None:
    m = holding(url)
    ada, scope = f"entity:{m.ada}", {"all": [{"in": [f"concept:{m.k1}"]}]}
    _, said = called(graph, "find_entities", name="Ada", scope=scope)
    [one] = said["entities"]
    assert (one["ref"], one["match"], one["chunks"], one["mention_degree"]) == (ada, "exact", 2, 2)
    assert said["scope_size"] == {"chunks": 4, "documents": 2}
    _, said = called(graph, "find_entities", name="Old")
    assert (said["entities"][0]["status"], said["entities"][0]["became"]) == ("merged", [ada])

    whole = {"document": 8, "concept": 3, "community": 1, "entity": 4, "label": 3, "chunk": 10}
    for by, total in whole.items():
        refs, cursor = [], None
        while True:
            result, said = called(graph, "facet", by=by, limit=3, **({"cursor": cursor} if cursor else {}))
            assert said["total"] == result.counts["total"] == total and len(said["items"]) == result.counts["items"]
            refs += [one.get("ref", one.get("label")) for one in said["items"]]
            if not (cursor := said.get("next_cursor")):
                break
        assert len(refs) == len({*refs}) == total, by
    _, said = called(graph, "facet", by="document", scope={"all": [{"mentions": [ada], "link": "any"}]})
    assert [(one["chunks"], one["of_item"]) for one in said["items"]] == [(2, 0.667), (1, 1.0)]
