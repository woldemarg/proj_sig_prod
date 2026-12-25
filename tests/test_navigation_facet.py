"""`POST /chunks:facet` (07 §7.6; docs/agent/01-toolset-ssd.md §5.5; plan A3.2): each dimension by hand and against the
oracle of `tools/compose/scopes.py`, its orders read in pages, its refusals, its plans and its time."""

import json
import logging
import random
from collections.abc import Iterator
from typing import Any

import pytest
import scopes
from fastapi.testclient import TestClient
from ig_navigation import facet, scope
from ingestiontest import READER
from navigationtest import C, client, corpus, planned
from pgtest import connect, needs_database
from psycopg.rows import dict_row
from scopetest import WORDS, grown, holding

URL = f"{C}/chunks:facet"
EVERY: list[dict[str, Any]] = [  # each dimension with each of its orders and options
    {"by": "document"},
    *({"by": "document", "order": order} for order in ("chunks", "of_item", "own", "date")),
    *({"by": "concept", "order": order} for order in ("chunks", "of_item", "own")),
    *({"by": "community", "level": level, "order": order} for level in (1, 2) for order in ("chunks", "own")),
    {"by": "community"},
    *({"by": "entity", "link": link} for link in ("mention", "name", "any")),
    *({"by": "entity", "link": "any", "order": order} for order in ("chunks", "of_item")),
    {"by": "entity", "labels": ["a-type", "Ж", "none"]},
    {"by": "entity", "labels": ["none"]},
    *({"by": "label", "link": link} for link in ("mention", "name", "any")),
    {"by": "chunk"},
]


def asked(c: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    answer = c.post(URL, headers=READER, json={"scope": {}} | body)
    assert answer.status_code == 200, (body, answer.text)
    found: dict[str, Any] = answer.json()
    return found


def paged(c: TestClient, body: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """Every item of a facet, read a page at a time: each page says the whole list's number."""
    items: list[dict[str, Any]] = []
    cursor: dict[str, str] = {}
    while True:
        page = asked(c, body | {"limit": limit} | cursor)
        items += page["items"]
        assert page["truncated"] == (page["next_cursor"] is not None) == (len(items) < page["total"])
        if not page["truncated"]:
            assert len(items) == page["total"]
            return items
        assert len(page["items"]) == limit
        cursor = {"cursor": page["next_cursor"]}


# By hand.


@needs_database
def test_an_item_shows_what_it_is_and_counts_each_chunk_once(url: str) -> None:
    """Document `a`'s three chunks, all in k1, two of them also in k2 of the same community."""
    m = holding(url)
    inside = {"all": [{"in": [f"document:{m.doc_a}"]}]}
    document = {"ref": f"document:{m.doc_a}", "title": "t", "date": "2024-01-15", "kind": "report"}
    with client(url) as c:

        def items(**body: Any) -> list[dict[str, Any]]:
            found = asked(c, {"scope": inside} | body)
            assert found["basis"] == {"epoch": 3, "run_id": m.r1}
            listed: list[dict[str, Any]] = found["items"]
            return listed

        assert items(by="document") == [document | {"chunks": 3, "share": 1.0, "of_item": 1.0}]
        [k1, k2, k3] = items(by="concept")
        node = {"level": 0, "title": None, "top_terms": ["t"], "size": 3}
        assert k1 == node | {"ref": f"concept:{m.k1}", "chunks": 3, "share": 1.0, "of_item": 0.75}  # b0 besides
        assert (k2["ref"], k2["chunks"], k2["of_item"]) == (f"concept:{m.k2}", 2, 0.25)  # d1 to d6 besides
        assert (k2["share"], k2["top_terms"], k2["size"]) == (2 / 3, [], 1)
        assert (k3["ref"], k3["chunks"], k3["of_item"]) == (f"concept:{m.k3}", 1, 0.5)
        [m1, m2] = items(by="community", level=1)
        node = {"level": 1, "title": "A title", "top_terms": ["t"], "size": 4}
        assert m1 == node | {"ref": f"community:{m.m1}", "chunks": 3, "share": 1.0, "of_item": 0.3}  # of ten, not five
        assert (m2["ref"], m2["chunks"], m2["of_item"]) == (f"community:{m.m2}", 1, 0.5)
        [t1] = items(by="community")
        assert (t1["ref"], t1["level"], t1["chunks"], t1["of_item"]) == (f"community:{m.t1}", 2, 3, 0.3)

        both = {entity["name"]: entity for entity in items(by="entity", link="any")}
        shown = {"ref": f"entity:{m.ada}", "name": "Ada", "label": "a-type", "anchor_status": "bridging"}
        assert both["Ada"] == shown | {"specificity": both["Ada"]["specificity"], "chunks": 2} | {
            "share": 2 / 3,
            "of_item": 2 / 3,
        }  # a0 by both links once, b0 by its name outside
        assert [(e["name"], e["chunks"], e["of_item"]) for e in items(by="entity", link="name")] == [
            ("Bo", 1, 1.0),
            ("Ada", 1, 0.5),
        ]
        types = [(item["label"], item["entities"], item["chunks"]) for item in items(by="label")]
        assert types == [("Ж", 2, 3), ("B-type", 1, 2), ("a-type", 1, 2)]  # a tie by code points
        assert [item["label"] for item in items(by="label", link="name")] == ["B-type", "a-type"]


@needs_database
def test_a_topic_newer_than_the_served_run_is_in_no_community(url: str) -> None:
    m = holding(url)
    with connect(url) as admin:
        admin.execute("DELETE FROM analytics.community_members WHERE concept_id = %s", (m.k3,))
    with client(url) as c:
        inside = {"scope": {"all": [{"in": [f"document:{m.doc_a}"]}]}}
        assert f"concept:{m.k3}" in {item["ref"] for item in asked(c, inside | {"by": "concept"})["items"]}
        [m1] = asked(c, inside | {"by": "community", "level": 1})["items"]
    assert m1["ref"] == f"community:{m.m1}"


def test_every_order_ends_in_the_key_so_no_page_repeats_an_item() -> None:
    assert all(rule.endswith(", key") for rule in facet.ORDERED.values())


@needs_database
def test_a_chunk_weighs_by_what_the_scope_names(url: str) -> None:
    m = holding(url)
    k1, k2, m1 = f"concept:{m.k1}", f"concept:{m.k2}", f"community:{m.m1}"
    ada, bo = f"entity:{m.ada}", f"entity:{m.bo}"
    beside = {"text": ["alp", "beta", "gam"]}
    with client(url) as c:

        def weights(*clauses: dict[str, Any]) -> list[tuple[str, float | None]]:
            items = asked(c, {"by": "chunk", "scope": {"all": [{"text": ["alp", "beta"]}, *clauses]}})["items"]
            return [(item["ref"], item["weight"]) for item in items]

        a0, a1, a2, b0 = (f"chunk:{chunk}" for chunk in (m.a0, m.a1, m.a2, m.b0))
        tied = sorted([a0, a1, a2, b0], key=lambda ref: int(ref.partition(":")[2]))
        assert weights() == [(ref, None) for ref in tied]
        assert weights({"in": [k1]}) == [(a0, 0.9), (b0, 0.6)] + [(ref, 0.5) for ref in tied if ref in (a1, a2)]
        once = weights({"in": [k1, m1, k2]})  # a community and its own concepts: each membership once
        assert once == [(a1, 0.5 + 0.85), (a0, 0.9 + 0.4), (b0, 0.6), (a2, 0.5)]
        assert weights({"any": [{"in": [k2]}, beside]})[:2] == [(a1, 0.85), (a0, 0.4)]
        assert weights({"any": [{"in": [k2]}, beside]})[2][1] == 0  # in none of what is named
        assert weights({"mentions": [ada, bo]})[:2] == [(a0, 0.9), (a1, 0.8)]
        assert weights({"mentions": [ada, bo]})[-1] == (b0, None)  # its link has no score
        assert weights({"mentions": [ada, bo]}, {"in": [k1]})[0] == (a0, 0.9) != weights({"mentions": [bo]})[0]
        assert all(weight is None for _, weight in weights({"not": {"in": [f"community:{m.m3}"]}}))
        [first, *_] = asked(c, {"by": "chunk", "scope": {"all": [{"in": [a0]}]}})["items"]
    document = {"ref": f"document:{m.doc_a}", "title": "t", "date": "2024-01-15", "kind": "report"}
    assert first == {"ref": a0, "document": document, "snippet": "alpha AB-14.02/C", "weight": None}


@needs_database
def test_a_snippet_is_two_hundred_characters(url: str) -> None:
    m = holding(url)
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunks SET text = repeat('щ', 300) WHERE chunk_id = %s", (m.a0,))
    with client(url) as c:
        [item] = asked(c, {"by": "chunk", "scope": {"all": [{"in": [f"chunk:{m.a0}"]}]}})["items"]
    assert item["snippet"] == "щ" * 200


# Against the oracle.


@needs_database
def test_every_dimension_equals_a_count_without_the_service_read_in_pages(url: str) -> None:
    """Each dimension, order and option over the corpus and over random scopes, two items a page: equal ratios, ties
    and lists without an item are among them."""
    m = holding(url)
    with connect(url) as admin, client(url) as c:
        oracle = scopes.Corpus(admin, "c", m.r1)
        rng = random.Random(0)
        drawn = [scopes.drawn(oracle, WORDS, rng, n % 4 + 1) for n in range(40)]
        listed = 0
        for one in [{}, *drawn]:
            for body in EVERY:
                expected = oracle.facet(one, **body)
                items = paged(c, {"scope": one} | body, 2)
                assert [
                    {key: item[key] for key in kept} for item, kept in zip(items, expected, strict=True)
                ] == expected
                assert all(0 < item.get("of_item", 1) <= 1 for item in items), (one, body)
                listed += len(items)
            chunks, undated = oracle.scope(one)
            size = asked(c, {"scope": one, "by": "document"})["scope_size"]
            assert (size["chunks"], size.get("undated")) == (len(chunks), undated)
    assert listed > 1000


@needs_database
def test_a_node_s_documents_are_those_of_its_own_operation(url: str) -> None:
    """Criterion 2 of docs/agent/01-toolset-ssd.md §10."""
    m = holding(url)
    with client(url) as c:
        for ref in (f"concept:{m.k1}", f"concept:{m.k2}", f"community:{m.m1}", f"community:{m.t1}"):
            counted = asked(c, {"by": "document", "scope": {"all": [{"in": [ref]}]}})["items"]
            listed = c.get(f"{C}/nodes/{ref}/documents", params={"coverage": 1.0}, headers=READER).json()
            assert {f"document:{d['document']['document_id']}": d["chunks"] for d in listed["items"]} == {
                item["ref"]: item["chunks"] for item in counted
            }
            assert not listed["truncated"] and counted


@needs_database
def test_dates_come_newest_first_and_a_tie_by_reference(url: str) -> None:
    holding(url)
    with connect(url) as admin:
        admin.execute(
            "UPDATE ingestion.documents SET metadata = %s WHERE external_id IN ('d1', 'd3', 'd5')",
            ('{"date": "2024-05-01"}',),
        )
    with client(url) as c:
        items = paged(c, {"by": "document", "order": "date"}, 2)
    assert [item["date"] for item in items] == ["2024-05-01"] * 3 + ["2024-01-15"] + [None] * 4
    for tied in (items[:3], items[4:]):
        assert [item["ref"] for item in tied] == sorted(item["ref"] for item in tied)


# What a request may ask.


@pytest.mark.parametrize(
    "body",
    [
        {"by": "topic"},
        {},
        {"by": "concept", "level": 1},
        {"by": "community", "level": 0},
        {"by": "label", "labels": ["kind"]},
        {"by": "entity", "labels": []},
        {"by": "entity", "labels": ["kind"] * 26},
        {"by": "entity", "labels": ["a\0b"]},
        {"by": "entity", "labels": ["\ud800"]},
        {"by": "document", "link": "any"},
        {"by": "concept", "order": "date"},
        {"by": "label", "order": "own"},
        {"by": "chunk", "order": "chunks"},
        {"by": "document", "limit": 0},
        {"by": "document", "cursor": "-1"},
        {"by": "document", "cursor": "²"},
        {"by": "document", "cursor": "99999999999"},
        {"by": "document", "scop": {}},
        {"by": "document", "scope": {"al": []}},
    ],
)
@needs_database
def test_a_facet_beyond_its_dimension_is_refused(url: str, body: dict[str, Any]) -> None:
    corpus(url)
    with client(url) as c:
        sent = json.dumps({"scope": {}} | body)  # escaped: the client itself would not send half a pair
        answer = c.post(URL, headers=READER | {"Content-Type": "application/json"}, content=sent)
    assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request")


@needs_database
def test_a_page_holds_at_most_the_configured_number(url: str) -> None:
    holding(url)
    with client(url, max_nodes=3) as c:
        for asks in ({}, {"limit": 3}, {"limit": 1000}):
            page = asked(c, {"by": "document"} | asks)
            assert (len(page["items"]), page["total"], page["next_cursor"]) == (3, 8, "3")
        past = asked(c, {"by": "document", "cursor": "2147483647"})
    assert (past["items"], past["total"], past["truncated"], past["next_cursor"]) == ([], 8, False, None)


@needs_database
def test_a_scope_without_a_chunk_and_a_corpus_without_a_run(url: str) -> None:
    m = corpus(url, serve=False)
    with client(url) as c:
        for body in EVERY:
            empty = asked(c, body | {"scope": {"all": [{"text": ["nowhere"]}, {"dated": {}}]}})
            assert (empty["items"], empty["total"], empty["truncated"]) == ([], 0, False)
            assert empty["scope_size"] == {"chunks": 0, "documents": 0, "undated": 0}
        assert asked(c, {"by": "community"})["items"] == []  # communities are read in the served run
        assert [item["ref"] for item in asked(c, {"by": "concept"})["items"]][0] == f"concept:{m.k1}"


@needs_database
def test_a_merged_node_is_read_as_its_successor(url: str) -> None:
    m = holding(url)
    with client(url) as c:
        merged, into = (asked(c, {"by": "chunk", "scope": {"all": [{"in": [f"concept:{k}"]}]}}) for k in (m.k4, m.k1))
    assert merged["resolved"] == [{"from": f"concept:{m.k4}", "to": [f"concept:{m.k1}"]}] and into["resolved"] == []
    assert merged["items"] == into["items"] and merged["items"][0]["weight"] == 0.9  # it weighs by the successor


@needs_database
def test_the_log_has_the_scope_s_shape_and_size_and_no_name(url: str, caplog: pytest.LogCaptureFixture) -> None:
    m = holding(url)
    with caplog.at_level(logging.INFO, logger="ig_common.http"), client(url) as c:
        asked(c, {"by": "document", "limit": 1, "scope": {"all": [{"text": ["alpha", "beta"]}]}})
        c.post(URL, headers=READER, json={"by": "document", "scope": {"all": [{"in": ["concept:999"]}]}})
    [line, refused] = [record.operation for record in caplog.records if hasattr(record, "operation")]
    assert line.pop("seconds") >= 0 and refused["status"] == 404
    size = {"chunks": 4, "documents": 2}
    assert line == {"name": "facetChunks", "by": "document", "scope": ["text 2"], "size": size, "truncated": True} | {
        "status": 200
    }
    assert m.a0 and refused["scope"] == ["in 1"]


# How it reads.


@needs_database
def test_every_facet_reads_by_an_index_on_tables_with_and_without_statistics(url: str) -> None:
    m = holding(url)
    inside = [{"all": [{"in": [f"community:{m.t1}"]}]}, {"all": [{"mentions": [f"entity:{m.ada}"]}]}]
    for analysed in (False, True):
        if analysed:
            with connect(url) as admin:
                admin.execute("ANALYZE")
        statements = []
        with connect(url, "navigation_reader") as conn:
            conn.row_factory = dict_row  # type: ignore[assignment]
            for one in inside:
                found = scope.compiled(conn, "c", m.r1, scope.Scope.model_validate(one))  # type: ignore[arg-type]
                for option in EVERY:
                    body = facet.FacetRequest.model_validate({"scope": one} | option)
                    query, params = facet.statement(found, body, 0, 2)
                    statements.append((str(option), query, params))
        planned(url, statements)


@needs_database
def test_an_entity_s_ratio_is_low_and_not_above_1_until_the_build_after_a_retirement(url: str) -> None:
    """The batch is sealed and not built yet: its retired chunk has left the scopes, its links and the degrees stay."""
    m = holding(url)
    body = {"by": "entity", "scope": {"all": [{"in": [f"document:{m.doc_a}", f"document:{m.doc_b}"]}]}}
    with connect(url) as admin, client(url) as c:

        def ratios(link: str) -> dict[str, float]:
            return {item["name"]: item["of_item"] for item in asked(c, body | {"link": link})["items"]}

        assert ratios("mention") == ratios("any") == {"Ada": 1, "Bo": 1, "Cy": 1, "Hub": 1}
        admin.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (m.a0,))  # Cy's only one
        assert ratios("mention") == {"Ada": 1 / 2, "Bo": 2 / 3, "Hub": 3 / 4}
        assert ratios("name") == {"Ada": 1 / 2, "Bo": 1}
        assert ratios("any") == {"Ada": 2 / 3, "Bo": 2 / 3, "Hub": 3 / 4}


@needs_database
def test_an_item_s_own_chunks_are_not_counted_where_the_scope_is_the_whole_corpus(url: str) -> None:
    """They are the chunks the statement counts already."""
    m = holding(url)
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        for one, counted in (({}, False), ({"all": [{"in": [f"concept:{m.k1}"]}]}, True)):
            found = scope.compiled(conn, "c", m.r1, scope.Scope.model_validate(one))  # type: ignore[arg-type]
            body = facet.FacetRequest.model_validate({"scope": one, "by": "concept", "order": "own"})
            query, _ = facet.statement(found, body, 0, 2)
            assert (f"{facet.OWN['concept']} AS own" in query, "chunks AS own" in query) == (counted, not counted)


@needs_database
def test_an_items_own_chunks_are_counted_once_for_the_order_and_the_page(url: str) -> None:
    """Read off the plan: without the statement's `OFFSET 0` they are counted twice, and a wide facet takes twice as
    long."""
    m = holding(url)

    def nodes(node: dict[str, Any]) -> Iterator[dict[str, Any]]:
        yield node
        for child in node.get("Plans", []):
            yield from nodes(child)

    one = {"all": [{"text": ["common"]}]}
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        found = scope.compiled(conn, "c", m.r1, scope.Scope.model_validate(one))  # type: ignore[arg-type]
        for order, counted in (("chunks", 0), ("of_item", 1), ("own", 1)):
            body = facet.FacetRequest.model_validate({"scope": one, "by": "concept", "order": order})
            query, params = facet.statement(found, body, 0, 2)
            [row] = conn.execute("EXPLAIN (FORMAT JSON) " + query, params).fetchall()
            [[plan]] = row.values()  # type: ignore[attr-defined]
            [listed] = [node for node in nodes(plan["Plan"]) if node.get("Subplan Name") == "CTE listed"]
            assert sum(node.get("Parent Relationship") == "SubPlan" for node in nodes(listed)) == counted, order


@needs_database
def test_no_facet_loops_over_the_corpus_and_ratios_a_digit_apart_stay_apart(url: str) -> None:
    """The whole of 30,000 chunks, three of a thousand topics and six links to 5,000 entities each, on tables without
    statistics, by every dimension: each inside three seconds."""
    m = holding(url)
    with connect(url) as admin:
        grown(admin, 6000)
        for concept, less in ((m.k2, 0), (m.k3, 1)):  # two topics of nearly the same chunks
            admin.execute(
                "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight,"
                " assigned_batch_seq) SELECT 'c', chunk_id, %s, 1, 0.5, 1 FROM ingestion.chunks"
                " WHERE text = 'common text' ORDER BY chunk_id OFFSET %s",
                (concept, less),
            )
        admin.execute(
            "WITH grown AS (INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count,"
            " created_batch_seq, updated_batch_seq, status) SELECT 'c', %s, 100 + g, '[1,0,0,0]', 90, 1, 1, 'active'"
            " FROM generate_series(1, 1000) g RETURNING concept_id, run_ordinal)"
            " INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight,"
            " assigned_batch_seq) SELECT 'c', chunk_id, concept_id, 1, 0.5, 1"
            " FROM ingestion.chunks CROSS JOIN generate_series(0, 2) n"
            " JOIN grown ON run_ordinal = 101 + (chunk_id * (n + 1) + n) %% 1000 WHERE text = 'common text'"
            " ON CONFLICT DO NOTHING",
            (m.run,),
        )
        admin.execute(
            "WITH grown AS (INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label,"
            " resolution_profile, created_change_seq) SELECT 'c', 'grown ' || g, 'Of ' || g, 'type ' || g % 7, 'p', 1"
            " FROM generate_series(0, 4999) g RETURNING entity_id, canonical_key),"
            " nodes AS (INSERT INTO graph.entity_nodes (entity_id, corpus_id, anchor_status, name_status)"
            " SELECT entity_id, 'c', 'bridging', 'bridging' FROM grown)"
            " INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, score)"
            " SELECT 'c', chunk_id, entity_id, CASE n % 2 WHEN 0 THEN 'mention' ELSE 'name' END, 0.5"
            " FROM ingestion.chunks CROSS JOIN generate_series(0, 5) n"
            " JOIN grown ON canonical_key = 'grown ' || (chunk_id * (n + 1) + n) % 5000 WHERE text = 'common text'"
            " ON CONFLICT DO NOTHING"
        )
        admin.execute(
            "UPDATE graph.entity_nodes n SET mention_degree = m, name_degree = k, any_degree = a FROM ("
            "SELECT entity_id, count(*) FILTER (WHERE link_type = 'mention') m, count(DISTINCT chunk_id) a,"
            " count(*) FILTER (WHERE link_type = 'name') k FROM graph.chunk_entities GROUP BY 1) held"
            " WHERE held.entity_id = n.entity_id"
        )
        [(last,)] = admin.execute("SELECT max(chunk_id) FROM ingestion.chunks WHERE text = 'common text'").fetchall()
    with client(url, max_nodes=1100, timeout=3.0) as c:
        for body in EVERY:
            for clauses in ([], [{"text": ["common"]}]):
                asked(c, body | {"limit": 50, "scope": {"all": clauses}})
        body = {"by": "concept", "order": "of_item", "scope": {"all": [{"not": {"in": [f"chunk:{last}"]}}]}}
        items = {item["ref"]: item for item in asked(c, body)["items"]}
        order = [ref for ref in items if ref in (f"concept:{m.k2}", f"concept:{m.k3}")]
    k2, k3 = items[f"concept:{m.k2}"], items[f"concept:{m.k3}"]
    assert order[0] == k2["ref"] and 0 < k2["of_item"] - k3["of_item"] < 1e-7
