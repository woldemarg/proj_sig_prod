"""A node's source documents (plan demo-l4-l2, L4.1, L4.2; 07 §6.1, PL-108): `documents.RANKED` and its route on the
small graph of `navigationtest.corpus`, with memberships added so that two documents share the nodes. A document's
share is the membership weights of its current chunks in the node over those of all the node's current chunks; a
community sums its concepts in the served run, a concept the active growth run no longer holds left out; each document
names its chunk of highest summed weight and the node's part of it; the cover and the limit bound the list, `total`
counts every document with a share; its plan reads through indexes. A chunk answers its place in its section's text."""

from types import SimpleNamespace
from typing import Any

import pytest
from ig_common import documents
from ingestiontest import READER
from navigationtest import C, client, corpus, planned, shared
from pgtest import connect, needs_database
from psycopg.rows import dict_row

pytestmark = needs_database


def ranked(url: str, m: SimpleNamespace, kind: str, number: int, cover: float = 1.0, limit: int = 10) -> list[Any]:
    """The statement's rows as (external id, chunks, share, chunk, total, the node's part of the document)."""
    named = {"corpus": "c", "run": m.r1, "type": kind, "id": number, "cover": cover, "limit": limit}
    with connect(url, "navigation_reader") as conn:
        rows = conn.cursor(row_factory=dict_row).execute(documents.RANKED, named).fetchall()
    keys = ("external_id", "chunks", "share", "chunk_id", "total", "document_share")
    return [tuple(pytest.approx(r[k]) if k.endswith("share") else r[k] for k in keys) for r in rows]


def test_a_concept_ranks_its_documents_by_the_weights_of_their_current_chunks(url: str) -> None:
    m = shared(url)
    k1 = [("a", 3, 1.9 / 2.5, m.a0, 2, 1.9 / 3.45), ("b", 1, 0.6 / 2.5, m.b0, 2, 0.6 / 0.9)]
    assert ranked(url, m, "concept", m.k1) == k1
    assert ranked(url, m, "concept", m.k2) == [("a", 2, 1.0, m.a1, 1, 1.25 / 3.45)]


def test_each_document_counts_its_current_chunks_whether_or_not_they_are_in_the_node(url: str) -> None:
    m = shared(url)
    named = {"corpus": "c", "run": m.r1, "type": "concept", "id": m.k2, "cover": 1, "limit": 10}
    with connect(url) as admin:
        admin.execute("DELETE FROM graph.chunk_concepts WHERE chunk_id = %s", (m.a2,))  # in no concept, and current
    with connect(url, "description") as conn:  # which a topic's description reads (06 §7.5)
        found = conn.cursor(row_factory=dict_row).execute(documents.RANKED, named).fetchall()
        assert [(r["external_id"], r["chunks"], r["current_chunks"]) for r in found] == [("a", 2, 3)]
        found = conn.cursor(row_factory=dict_row).execute(documents.RANKED, named | {"id": m.k1}).fetchall()
    assert [(r["external_id"], r["chunks"], r["current_chunks"]) for r in found] == [("a", 2, 3), ("b", 1, 1)]


def test_a_community_sums_its_concepts_in_the_served_run_and_a_domain_its_childrens(url: str) -> None:
    m = shared(url)
    # a1 is the heaviest chunk of `a` in m1 by its weights summed (0.5 + 0.85), though a0 holds the heaviest one (0.9)
    m1 = [("a", 3, 3.15 / 3.75, m.a1, 2, 3.15 / 3.45), ("b", 1, 0.6 / 3.75, m.b0, 2, 0.6 / 0.9)]
    assert ranked(url, m, "community", m.m1) == m1
    assert ranked(url, m, "community", m.t1) == [
        ("a", 3, 3.45 / 4.35, m.a1, 2, 1.0),
        ("b", 1, 0.9 / 4.35, m.b0, 2, 1.0),
    ]


def test_the_cover_keeps_the_document_that_crosses_it_and_the_limit_cuts_the_rest(url: str) -> None:
    m = shared(url)
    assert [(r[0], r[4]) for r in ranked(url, m, "concept", m.k1, cover=0.75)] == [("a", 2)]  # a holds 0.76
    assert [r[0] for r in ranked(url, m, "concept", m.k1, cover=0.77)] == ["a", "b"]  # b crosses 0.77
    assert [(r[0], r[4]) for r in ranked(url, m, "community", m.m1, limit=1)] == [("a", 2)]


def test_the_cover_is_reached_when_the_shares_before_a_document_equal_it(url: str) -> None:
    m = shared(url)
    with connect(url) as admin:  # k1: a 0.5 (a0), b 0.5 (b0); halves exact in binary
        admin.execute(
            "UPDATE graph.chunk_concepts SET weight = 0.5 WHERE chunk_id = %s AND concept_id = %s", (m.a0, m.k1)
        )
        admin.execute(
            "DELETE FROM graph.chunk_concepts WHERE chunk_id IN (%s, %s) AND concept_id = %s", (m.a1, m.a2, m.k1)
        )
        admin.execute(
            "UPDATE graph.chunk_concepts SET weight = 0.5 WHERE chunk_id = %s AND concept_id = %s", (m.b0, m.k1)
        )
    assert [(r[2], r[4]) for r in ranked(url, m, "concept", m.k1, cover=0.5)] == [(0.5, 2)]


def test_tied_documents_and_tied_chunks_come_in_the_order_of_their_ids_each_time(url: str) -> None:
    m = shared(url)
    first = sorted(["a", "b"], key=lambda name: str(getattr(m, f"doc_{name}")))
    assert [r[0] for r in ranked(url, m, "concept", m.k3)] == first
    assert [r[0] for r in ranked(url, m, "concept", m.k3, limit=1)] == first[:1]
    with connect(url) as admin:  # a0, a1 and a2 all weigh 0.5 in k1
        admin.execute(
            "UPDATE graph.chunk_concepts SET weight = 0.5 WHERE chunk_id = %s AND concept_id = %s", (m.a0, m.k1)
        )
    assert ranked(url, m, "concept", m.k1)[0][3] == min(m.a0, m.a1, m.a2)


def test_a_document_without_weight_in_the_node_is_neither_listed_nor_counted(url: str) -> None:
    m = shared(url)
    with connect(url) as admin:
        admin.execute(
            "UPDATE graph.chunk_concepts SET weight = 0 WHERE chunk_id = %s AND concept_id = %s", (m.b0, m.k1)
        )
    assert [(r[0], r[4]) for r in ranked(url, m, "concept", m.k1)] == [("a", 1)]


def test_a_node_without_current_chunks_and_a_community_of_another_run_have_no_documents(url: str) -> None:
    m = shared(url)
    assert ranked(url, m, "community", m.m3) == []  # k5 holds no membership
    assert ranked(url, m, "concept", m.k5) == []
    with connect(url) as admin:
        admin.execute("UPDATE graph.chunk_concepts SET weight = 0 WHERE concept_id = %s", (m.k2,))
    assert ranked(url, m, "concept", m.k2) == []  # no weight to share: no division by zero
    other = SimpleNamespace(**{**vars(m), "r1": "00000000-0000-0000-0000-000000000000"})
    assert ranked(url, other, "community", m.m1) == []


def test_the_ranking_reads_its_contracts_through_their_indexes(url: str) -> None:
    m = shared(url)
    named = {"corpus": "c", "run": m.r1, "id": m.t1, "cover": 0.8, "limit": 10}
    planned(url, [(f"DOCUMENTS {kind}", documents.RANKED, named | {"type": kind}) for kind in ("concept", "community")])


def test_the_route_answers_a_nodes_documents_and_says_whether_the_limit_stopped_them(url: str) -> None:
    m = shared(url)
    path = f"{C}/nodes/concept:{m.k1}/documents"
    with client(url) as c:
        answer = c.get(path, headers=READER)
        assert answer.status_code == 200, answer.text
        body = answer.json()
        assert body["node_ref"] == f"concept:{m.k1}" and body["basis"]["epoch"] == 3
        assert (body["truncated"], body["total"]) == (False, 2)
        first = body["items"][0]
        assert first["document"] == {"document_id": str(m.doc_a), "external_id": "a", "title": "t", "source_uri": None}
        assert (first["share"], first["document_share"]) == (pytest.approx(0.76), pytest.approx(1.9 / 3.45))
        assert (first["chunks"], first["chunk_id"]) == (3, m.a0)
        assert [i["document"]["external_id"] for i in body["items"]] == ["a", "b"]
        limited = c.get(path, params={"limit": 1}, headers=READER).json()  # b is left only by the limit
        assert ([i["chunk_id"] for i in limited["items"]], limited["truncated"], limited["total"]) == ([m.a0], True, 2)
        covered = c.get(path, params={"coverage": 0.5, "limit": 1}, headers=READER).json()  # the cover stops first
        assert (len(covered["items"]), covered["truncated"], covered["total"]) == (1, False, 2)
        again = c.get(path, headers=READER | {"If-None-Match": answer.headers["ETag"]})
        assert again.status_code == 304
        chunk = c.get(f"{C}/nodes/chunk:{m.a0}/documents", headers=READER | {"If-None-Match": answer.headers["ETag"]})
        assert chunk.status_code == 400  # refused before the basis
        domain = c.get(f"{C}/nodes/community:{m.t1}/documents", params={"coverage": 1}, headers=READER)
        assert domain.status_code == 200, domain.text  # all of `a` is in t1: its two sums meet at 1, never above
        assert all(i["document_share"] <= 1 for i in domain.json()["items"])


def test_the_route_refuses_a_chunk_an_entity_an_unknown_node_and_a_coverage_out_of_range(url: str) -> None:
    m = shared(url)
    with client(url) as c:

        def code(ref: str, **params: Any) -> tuple[int, str]:
            answer = c.get(f"{C}/nodes/{ref}/documents", params=params, headers=READER)
            return answer.status_code, answer.json()["error"]["code"]

        assert code(f"chunk:{m.a0}") == (400, "invalid_request")
        assert code(f"entity:{m.ada}") == (400, "invalid_request")
        assert code("concept:999999") == (404, "not_found")
        for coverage in (0, 1.5):
            assert code(f"concept:{m.k1}", coverage=coverage) == (400, "invalid_request")
        assert c.get(f"{C}/nodes/community:{m.m3}/documents", headers=READER).json()["items"] == []


def test_a_chunk_answers_its_ordinal_and_its_offsets_in_code_points_of_its_sections_text(url: str) -> None:
    m = corpus(url)
    with connect(url) as admin:  # a character outside the basic plane before the chunk: two UTF-16 units, one point
        admin.execute(
            "UPDATE ingestion.sections SET text = 'a\U0001f600 bc d' WHERE section_id ="
            " (SELECT section_id FROM ingestion.chunks WHERE chunk_id = %s)",
            (m.a1,),
        )
        admin.execute(
            "UPDATE ingestion.chunks SET text = 'bc', char_start = 3, char_end = 5 WHERE chunk_id = %s", (m.a1,)
        )
    with client(url) as c:
        answer = c.get(f"{C}/chunks/{m.a1}", params={"context": "section"}, headers=READER).json()
    assert (answer["ordinal"], answer["char_start"], answer["char_end"]) == (1, 3, 5)
    assert answer["section"]["text"][answer["char_start"] : answer["char_end"]] == answer["text"] == "bc"
