"""A node's source documents (plan demo-l4-l2, L4.1): `served.DOCUMENTS` on the small graph of
`navigationtest.corpus`, with memberships added so that two documents share the nodes. A document's share is the
membership weights of its current chunks in the node over those of all the node's current chunks; a community sums
its concepts in the served run, a concept the active growth run no longer holds left out; the cover and the limit
bound the list; its plan reads through indexes."""

from types import SimpleNamespace
from typing import Any

import pytest
from ig_navigation import served
from navigationtest import corpus, planned
from pgtest import connect, needs_database

pytestmark = needs_database
MEMBERSHIP = (
    "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
    " VALUES ('c', %s, %s, 1, %s, 1)"
)


def shared(url: str) -> SimpleNamespace:
    """`corpus` with document `b` in k1 (b0 0.6) and k3 (b0 0.3, tied with a1 0.3); heavier memberships that do not
    count: b's retired b1 and document `u`'s unsealed chunk in k1, and a2 in `gone`, of the retired growth run (in m2).
    Current weights: k1 a 1.9, b 0.6; k2 a 0.4; k3 a 0.3, b 0.3; so m1 (k1, k2) a 2.3, b 0.6; t1 (m1; m2) a 2.6,
    b 0.9."""
    m = corpus(url)
    with connect(url) as admin:
        admin.cursor().executemany(
            MEMBERSHIP,
            [(m.b0, m.k1, 0.6), (m.b0, m.k3, 0.3), (m.a1, m.k3, 0.3)]
            + [(m.b1, m.k1, 5.0), (m.unsealed, m.k1, 5.0), (m.a2, m.gone, 9.0)],
        )
        ids = dict(admin.execute("SELECT external_id, document_id FROM ingestion.documents").fetchall())
    return SimpleNamespace(**vars(m), doc_a=ids["a"], doc_b=ids["b"])


def ranked(url: str, m: SimpleNamespace, kind: str, number: int, cover: float = 1.0, limit: int = 10) -> list[Any]:
    named = {"corpus": "c", "run": m.r1, "type": kind, "id": number, "cover": cover, "limit": limit}
    with connect(url, "navigation_reader") as conn:
        rows = conn.execute(served.DOCUMENTS, named).fetchall()
    return [(r[1], r[3], pytest.approx(r[4]), r[5]) for r in rows]  # external id, chunks, share, total


def test_a_concept_ranks_its_documents_by_the_weights_of_their_current_chunks(url: str) -> None:
    m = shared(url)
    assert ranked(url, m, "concept", m.k1) == [("a", 3, 1.9 / 2.5, 2), ("b", 1, 0.6 / 2.5, 2)]
    assert ranked(url, m, "concept", m.k2) == [("a", 1, 1.0, 1)]


def test_a_community_sums_its_concepts_in_the_served_run_and_a_domain_its_childrens(url: str) -> None:
    m = shared(url)
    assert ranked(url, m, "community", m.m1) == [("a", 3, 2.3 / 2.9, 2), ("b", 1, 0.6 / 2.9, 2)]
    # a0 is in k1 and k2, a1 in k1 and k3: each chunk counted once, its weights all
    assert ranked(url, m, "community", m.t1) == [("a", 3, 2.6 / 3.5, 2), ("b", 1, 0.9 / 3.5, 2)]


def test_the_cover_keeps_the_document_that_crosses_it_and_the_limit_cuts_the_rest(url: str) -> None:
    m = shared(url)
    assert [(r[0], r[3]) for r in ranked(url, m, "concept", m.k1, cover=0.75)] == [("a", 2)]  # a holds 0.76
    assert [r[0] for r in ranked(url, m, "concept", m.k1, cover=0.77)] == ["a", "b"]  # b crosses 0.77
    assert [(r[0], r[3]) for r in ranked(url, m, "community", m.m1, limit=1)] == [("a", 2)]


def test_tied_documents_come_in_the_order_of_their_ids_each_time(url: str) -> None:
    m = shared(url)
    first = sorted(["a", "b"], key=lambda name: str(getattr(m, f"doc_{name}")))
    assert [r[0] for r in ranked(url, m, "concept", m.k3)] == first
    assert [r[0] for r in ranked(url, m, "concept", m.k3, limit=1)] == first[:1]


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
    planned(url, [(f"DOCUMENTS {kind}", served.DOCUMENTS, named | {"type": kind}) for kind in ("concept", "community")])
