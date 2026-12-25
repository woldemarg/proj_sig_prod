"""The agent's tools against navigation's own app on a small corpus (plan A5.3): what a scope selects, what is found and
read in it, the references a reading makes citable, and navigation's refusals as results."""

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


def called(graph: navigation.Navigation, name: str, **arguments: Any) -> tuple[catalogue.Result, dict[str, Any]]:
    result = catalogue.run(graph, name, arguments, "c", READER, 12000)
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
    assert (hit["chunk_ref"], hit["in_scope"]) == (f"chunk:{m.a0}", True)
    assert hit["document"] == {"ref": a, "title": "t", "date": "2024-01-15", "kind": "report"}
    assert found.counts == {"scope_chunks": 3, "scope_documents": 1, "results": 1, "documents": 1}
    assert [ref["read"] for ref in found.refs] == [True]

    whole, said = called(graph, "read", refs=[a])
    [extract] = said["extracts"]
    assert (extract["complete"], extract["next"], said["truncated"]) == (True, None, False)
    assert extract["chunks"] == [f"chunk:{n}" for n in (m.a0, m.a1, m.a2)] and "alpha" in extract["text"]
    assert whole.refs == [
        {"ref": ref, "read": True, "title": "t", "document": a} for ref in extract["chunks"]
    ] and whole.counts == {"documents": 1, "chunks": 3, "chars": len(extract["text"])}
    assert whole.basis == found.basis and set(whole.basis or {}) == {"epoch", "run_id"}

    part, said = called(graph, "read", refs=[a], max_chars=3)  # less than the first chunk
    [extract] = said["extracts"]
    assert (extract["chunks"], len(extract["text"]), extract["next"]) == ([f"chunk:{m.a0}"], 3, f"chunk:{m.a1}")
    assert "read it alone with a larger max_chars" in said["cut"] and said["left"] == {"documents": 0, "chunks": 2}
    assert [(ref["ref"], ref["read"]) for ref in part.refs] == [(f"chunk:{m.a0}", True), (f"chunk:{m.a1}", False)]
    _, said = called(graph, "read", refs=[a], max_chars=whole.counts["chars"] - 1)
    [extract] = said["extracts"]
    assert len(extract["chunks"]) == 2 and not extract["complete"] and "cut" not in said
    _, said = called(graph, "read", refs=[a], max_chars=said["chars"])  # two chunks fill the budget: neither is cut
    assert said["extracts"] == [extract] and "cut" not in said
    _, said = called(graph, "read", refs=[a], max_chars=said["chars"] - 1)  # nor is the first, which fits whole
    [extract] = said["extracts"]
    assert len(extract["chunks"]) == 1 and not extract["complete"] and "cut" not in said


def test_what_navigation_refuses_is_a_result_that_says_why(url: str, graph: navigation.Navigation) -> None:
    holding(url)
    for name, arguments, code, says in (
        ("read", {}, "invalid_request", "refs, a scope or both"),
        ("search", {"query": "q", "reach": "corpus"}, "invalid_request", "scope"),
        ("search", {"query": "q", "scope": {"all": [{"in": ["concept:999999"]}]}}, "not_found", "concept:999999"),
    ):
        result, said = called(graph, name, **arguments)
        assert (result.error or {})["code"] == said["error"]["code"] == code and says in said["error"]["message"]
