"""`POST /nodes:search` (07 §7.9; docs/agent/01-toolset-ssd.md §5.9; plan A3.6, N2.1 of the epic of scalable
navigation, and N4.2 of that of graph navigation): the passages that are counted and the nodes they are counted by,
whose passages they are, the topics the served run does not hold, a parent's own passages, the fallback by words; and
what a node comes with: the map's card of it, its best passages and the community above it, read for a page alone."""

import logging
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from ig_common import gateway
from ig_navigation import api, nodes
from ingestiontest import READER, ROUTED, Gateway
from navigationtest import PASSPORT, C, corpus, planned
from pgtest import connect, needs_database, role_url
from pipelinetest import bind
from psycopg.types.json import Jsonb

URL = f"{C}/nodes:search"


def mapped(url: str) -> SimpleNamespace:
    """`corpus`, an embedding profile bound and its chunks' vectors under it: a0, a1, a2 and b0, each on an axis of its
    own. The active topics: k1 (a0, a1, a2) and k2 (a0) in m1 (t1), k6 (a2, b0) in m2 (t1), k7 (b0) in m3 (t2), and k8
    (a1), grown since the served run, in none. The dormant k3 of m2 holds a1."""
    m = corpus(url)
    profile = bind(url, embedding=ROUTED)["embedding"]
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunk_vectors SET embedding_profile = %s WHERE corpus_id = 'c'", (profile,))

        def hold(concept: int, *chunks: int) -> int:
            admin.cursor().executemany(
                "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight,"
                " assigned_batch_seq) VALUES ('c', %s, %s, 0.5, 0.5, 1)",
                [(chunk, concept) for chunk in chunks],
            )
            return concept

        def grow(ordinal: int, *chunks: int) -> int:
            [(concept,)] = admin.execute(
                "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count,"
                " created_batch_seq, updated_batch_seq, status) VALUES ('c', %s, %s, '[1,0,0,0]', 2, 1, 2, 'active')"
                " RETURNING concept_id",
                (m.run, ordinal),
            ).fetchall()
            return hold(int(concept), *chunks)

        k6, k7, k8 = grow(5, m.a2, m.b0), grow(6, m.b0), grow(7, m.a1)
        hold(m.k3, m.a1)
        for concept, community in ((k6, m.m2), (k7, m.m3)):
            admin.execute("INSERT INTO analytics.community_members VALUES (%s, %s, %s)", (m.r1, concept, community))
    return SimpleNamespace(**vars(m), k6=k6, k7=k7, k8=k8)


def client(url: str, fake: Gateway | None, max_nodes: int = 50, candidates: int = 200) -> TestClient:
    embedder = None
    if fake:
        fake.caller, fake.input_type = "navigation", "query"  # as `search` embeds it; any other input fails
        embedder = gateway.client("http://gateway", "token", "navigation", httpx.MockTransport(fake), 5.0)
    return TestClient(api.create(role_url(url, "navigation_reader"), max_nodes, 50, 5.0, embedder, candidates))


def find(c: TestClient, query: str = "some words", **body: Any) -> dict[str, Any]:
    answer = c.post(URL, headers=READER, json={"query": query} | body)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    assert found["truncated"] == (len(found["items"]) < found["total"])
    return found


def refs(found: dict[str, Any]) -> list[str]:
    return [item["ref"] for item in found["items"]]


def passages(url: str) -> dict[int, dict[str, Any]]:
    """Each chunk as a node names it among its passages: with its document, as an answer names one."""
    with connect(url) as admin:
        rows = admin.execute(
            "SELECT chunk_id, document_id, title FROM ingestion.chunks JOIN ingestion.documents USING (document_id)"
        ).fetchall()
    return {
        chunk: {"ref": f"chunk:{chunk}", "document": {"ref": f"document:{paper}", "title": title} | UNDATED}
        for chunk, paper, title in rows
    }


UNDATED = {"date": None, "kind": None}
ABSENT = {"title": None, "top_terms": [], "summary_state": "absent"}  # of a community that has no description


# Pure.


def test_a_node_stands_by_the_chunks_of_the_pool_that_it_holds_each_counted_once() -> None:
    """Chunks 11 to 14, the best first. Topic 1 holds 12 and 13 and topic 2 holds 13, both of community 7 in domain 71;
    topic 3 of community 8 in domain 72 holds 11; topic 4, in no community, holds 12 and 14."""
    lying = ((1, (7, 71), (12, 13)), (2, (7, 71), (13,)), (3, (8, 72), (11,)), (4, (None, None), (12, 14)))
    held = [
        {"chunk": chunk, "id": topic, "community": community, "domain": domain}
        for topic, (community, domain), chunks in lying
        for chunk in chunks
    ]
    pool = [11, 12, 13, 14]
    topics = nodes.counted(held[::-1], pool, 0)  # 1 and 4 hold two, and tie; 3 holds the best chunk, 2 the third
    assert [(t["id"], t["score"], t["concepts"]) for t in topics] == [(1, 0.5, None), (4, 0.5, None)] + [
        (3, 0.25, None),
        (2, 0.25, None),
    ]
    assert [(t["community"], t["domain"]) for t in topics] == [(7, 71), (None, None), (8, 72), (7, 71)]
    assert [t["passages"] for t in topics] == [[12, 13], [12, 14], [11], [13]]  # the best two, as the pool has them
    by_community = nodes.counted(held, pool, 1)  # 13 lies in two topics of 7, and counts once
    assert [(g["id"], g["score"], g["concepts"]) for g in by_community] == [(7, 0.5, 2), (8, 0.25, 1)]
    assert [(g["community"], g["domain"]) for g in by_community] == [(None, 71), (None, 72)]
    assert [g["passages"] for g in by_community] == [[12, 13], [11]]
    wide = [{"chunk": chunk, "id": 5, "community": None, "domain": None} for chunk in (14, 11, 13)]
    assert [t["passages"] for t in nodes.counted(wide, pool, 0)] == [[11, 13]]  # two of its three
    assert [t["passages"] for t in nodes.counted(wide, pool[::-1], 0)] == [[14, 13]]  # by their places in the pool
    by_domain = nodes.counted(held[::-1], pool, 2)
    assert [(g["id"], g["score"], g["concepts"]) for g in by_domain] == [(71, 0.5, 2), (72, 0.25, 1)]
    assert [(g["community"], g["domain"]) for g in by_domain] == [(None, None), (None, None)]
    tied = [{"chunk": chunk, "id": n, "community": 10 - n, "domain": None} for chunk, n in ((12, 1), (11, 3), (11, 2))]
    assert [t["id"] for t in nodes.counted(tied, pool, 0)] == [2, 3, 1]  # by the best chunk held, then by id
    assert [g["id"] for g in nodes.counted(tied, pool, 1)] == [7, 8, 9]
    apart = [{"chunk": chunk, "id": n, "community": None, "domain": None} for chunk, n in ((11, 2), (14, 2), (12, 1))]
    assert [t["id"] for t in nodes.counted([*apart, apart[2] | {"chunk": 13}], pool, 0)] == [2, 1]  # 2 holds the best
    assert [t["score"] for t in nodes.counted(apart[2:], pool, 0)] == [0.25]  # of the pool, whatever lies in no node
    assert nodes.counted([], [], 1) == []


def test_a_community_stands_by_its_best_topic_and_counts_its_topics_among_the_leading() -> None:
    """Sixty topics, best first: every third in no community, the rest by turns in 7 and 8, of the domains 71 and 72."""
    topics: list[dict[str, Any]] = [
        {"id": n, "score": 1 - n / 100, "community": [None, 8, 7][n % 3], "domain": [None, 72, 71][n % 3]}
        for n in range(60)
    ]
    assert [t["id"] for t in nodes.ranked(topics[::-1], 0)] == list(range(60))
    assert nodes.ranked(topics, 0)[0]["concepts"] is None
    by_community = nodes.ranked(topics[::-1], 1)  # among the first 50: 1, 4, …, 49 and 2, 5, …, 47
    assert [(g["id"], g["score"], g["concepts"]) for g in by_community] == [(8, 0.99, 17), (7, 0.98, 16)]
    assert [(g["community"], g["domain"]) for g in by_community] == [(None, 72), (None, 71)]
    by_domain = nodes.ranked(topics, 2)
    assert [(g["id"], g["concepts"], g["community"], g["domain"]) for g in by_domain] == [
        (72, 17, None, None),
        (71, 16, None, None),
    ]
    last = [topic | {"community": 9} for topic in topics if topic["id"] >= 50]
    assert [g["concepts"] for g in nodes.ranked(topics[:50] + last, 1) if g["id"] == 9] == [0]
    tied = [{"id": n, "score": 0.5, "community": 10 - n, "domain": None} for n in (3, 1, 2)]
    assert [t["id"] for t in nodes.ranked(tied, 0)] == [1, 2, 3]
    assert [g["id"] for g in nodes.ranked(tied, 1)] == [7, 8, 9]


def test_every_view_that_a_statement_names_is_among_those_checked_at_the_start() -> None:
    sources = Path(nodes.__file__).parent.glob("*.py")
    named = {view for source in sources for view in re.findall(r"\b\w+_api\.\w+_v\d+\b", source.read_text("utf-8"))}
    functions = {call.partition("(")[0] for call in api.CALLS}
    assert named - functions == {view for view in api.READS if "_api." in view}


# By the passages of a search.


@needs_database
def test_nodes_come_by_the_best_passages_that_they_hold_each_with_where_it_stands_in_the_served_run(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [1.2, 0.0, 1.6, 0.0]  # nearest a2, then a0; of another length than theirs
    in_use: list[int] = []
    monkeypatch.setattr(api, "POOL_SIZE", 1)  # one connection, which a pool that grows does not count twice
    monkeypatch.setattr(nodes, "POOL", 2)
    m1, m2, m3, t1, t2 = (f"community:{n}" for n in (m.m1, m.m2, m.m3, m.t1, m.t2))
    with client(url, fake) as c:
        stats = c.app.state.pool.get_stats  # type: ignore[attr-defined]
        fake.during = lambda: in_use.append(stats()["pool_size"] - stats()["pool_available"])
        found = find(c)
        assert in_use == [0]  # the gateway is asked with no database connection held
        assert fake.requests == [["some words"]] and found["mode_used"] == "dense" and "resolved" not in found
        assert refs(found) == [f"concept:{k}" for k in (m.k1, m.k6, m.k2)]  # both; the best of the two; the other
        assert [item["score"] for item in found["items"]] == [1, 0.5, 0.5]
        assert [(item["community"], item["domain"]) for item in found["items"]] == [(m1, t1), (m2, t1), (m1, t1)]
        lying = passages(url)
        assert found["items"][0] == {
            "ref": f"concept:{m.k1}", "level": 0, "title": None, "top_terms": ["t"], "size": 3,
            "score": 1, "community": m1, "domain": t1, "concepts": None,
            "lead": None, "summary_state": "absent", "entity_counts": None, "entity_counts_partial": False,
            "documents": [], "passages": [lying[m.a2], lying[m.a0]],
            "parent": {"ref": m1, "title": "A title", "top_terms": ["t"], "summary_state": "fresh"},
        }  # fmt: skip
        assert [item["passages"] for item in found["items"][1:]] == [[lying[m.a2]], [lying[m.a0]]]
        assert [item["parent"]["ref"] for item in found["items"][1:]] == [m2, m1]
        assert found["basis"] == {"epoch": 3, "run_id": m.r1}
        assert [find(c, limit=n)["truncated"] for n in (2, 3)] == [True, False]  # the list of three is not cut at three
        communities = find(c, level=1)
        assert refs(communities) == [m1, m2]
        assert [(i["score"], i["concepts"]) for i in communities["items"]] == [(1, 2), (0.5, 1)]  # a0 once in m1
        assert [(i["level"], i["community"], i["domain"]) for i in communities["items"]] == [(1, None, t1)] * 2
        assert communities["items"][0]["title"] == "A title"
        assert [i["summary_state"] for i in communities["items"]] == ["fresh", "absent"]
        assert [i["parent"] for i in communities["items"]] == [{"ref": t1} | ABSENT] * 2  # the domain above each
        assert [i["passages"] for i in communities["items"]] == [[lying[m.a2], lying[m.a0]], [lying[m.a2]]]
        domains = find(c, level=2)
        assert refs(domains) == [t1] and domains["items"][0]["concepts"] == 3 and domains["total"] == 1
        assert [(i["level"], i["score"], i["domain"], i["parent"]) for i in domains["items"]] == [(2, 1, None, None)]

        fake.vector = lambda _: [0.0, 0.6, 0.0, 0.8]  # b0, then a1, which the dormant k3 holds too
        found = find(c)
        assert refs(found) == [f"concept:{k}" for k in (m.k6, m.k7, m.k1, m.k8)]  # a tie by reference
        above = [(item["community"], item["domain"]) for item in found["items"]]
        assert above[2:] == [(m1, t1), (None, None)]  # k8 was grown since
        assert found["items"][3]["parent"] is None
        assert refs(find(c, level=1)) == [m2, m3, m1]  # k8 stands in no community
        domains = find(c, level=2)
        assert refs(domains) == [t1, t2]
        assert [(i["score"], i["concepts"]) for i in domains["items"]] == [(1, 2), (0.5, 1)]

    with client(url, fake, max_nodes=2) as c:
        assert len(find(c)["items"]) == len(find(c, limit=9)["items"]) == 2 and find(c)["total"] == 4


@needs_database
def test_a_node_comes_with_the_card_that_the_map_shows_of_it(url: str) -> None:
    m = mapped(url)
    k1, m1 = f"concept:{m.k1}", f"community:{m.m1}"
    kinds = [{"label": "zone", "entities": 2, "chunks": 2, "density": 0.5, "top": [{"form": "p"}, {"form": "q"}]}]
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.documents SET title = 'about ' || external_id")
        admin.execute(
            "UPDATE description.passports SET medoid_chunks = %s, entity_profile = %s",
            (Jsonb([{"chunk_id": m.b0, "cosine": 0.5}]), Jsonb({"labels": kinds, "capped": True})),
        )
        admin.execute(
            "UPDATE description.summaries SET sources = '[]', text = %s", ("What it is.\n\nWhat joins it [1].",)
        )
    fake = Gateway()
    fake.vector = lambda _: [1.0, 0.0, 0.0, 0.0]
    card = ("title", "lead", "top_terms", "summary_state", "entity_counts", "entity_counts_partial", "documents")
    with client(url, fake) as c:
        for level, ref in ((0, k1), (1, m1)):
            [on_map] = [
                node
                for node in c.get(f"{C}/map", params={"level": level}, headers=READER).json()["nodes"]
                if node["node_ref"] == ref
            ]
            [found] = [item for item in find(c, level=level)["items"] if item["ref"] == ref]
            assert [found[key] for key in card] == [on_map[key] for key in card]
        assert [found[key] for key in card] == [
            "A title", "What it is.", ["t"], "fresh", {"zone": {"entities": 2, "density": 0.5, "top": ["p", "q"]}},
            True, ["about b"],
        ]  # fmt: skip


@needs_database
def test_the_cards_the_parents_and_the_passages_documents_are_read_for_the_page_alone(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [1.2, 0.0, 1.6, 0.0]  # a2, then a0: k1 holds both, k6 the first, k2 the second
    monkeypatch.setattr(nodes, "POOL", 2)
    read: dict[str, Any] = {}
    execute = psycopg.Connection.execute
    names = {nodes.lookup("concept"): "keys", nodes.ABOVE: "keys", nodes.LYING: "chunks"}

    def spied(self: Any, statement: Any, params: Any = None, **more: Any) -> Any:
        if statement in names:
            read[statement] = params[names[statement]]
        return execute(self, statement, params, **more)

    with client(url, fake) as c:
        monkeypatch.setattr(psycopg.Connection, "execute", spied)
        assert find(c, limit=1)["total"] == 3
        assert read == {nodes.lookup("concept"): [m.k1], nodes.ABOVE: [m.m1], nodes.LYING: [m.a2, m.a0]}
        find(c, limit=2)
        assert read[nodes.ABOVE] == [m.m1, m.m2] and read[nodes.LYING] == [m.a2, m.a0]  # each asked for once


@needs_database
def test_the_passages_counted_are_the_first_of_a_hybrid_search_for_the_same_question(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """By the same vector, with the question's words weighed as `hybrid` weighs them, over the service's candidates."""
    m = mapped(url)
    with connect(url) as admin:
        admin.execute("UPDATE ingestion.chunks SET text = 'a lamp' WHERE chunk_id = %s", (m.b0,))
    fake = Gateway()
    fake.vector = lambda _: [1.0, 0.0, 0.0, 0.0]  # a0, and no other: of the rest, the word alone puts b0 before a2
    monkeypatch.setattr(nodes, "POOL", 2)
    wanted = {"lamp": ([m.a0, m.b0], [m.k1, m.k2, m.k6, m.k7]), "other": ([m.a0, m.a2], [m.k1, m.k2, m.k6])}
    with client(url, fake) as c:
        for query, (chunks, topics) in wanted.items():
            searched = c.post(f"{C}/search", headers=READER, json={"query": query, "mode": "hybrid", "k": 2})
            assert [one["chunk_id"] for one in searched.json()["results"]] == chunks
            assert refs(find(c, query)) == [f"concept:{k}" for k in topics]
        assert [i["score"] for i in find(c, "other")["items"]] == [1, 0.5, 0.5]
    with client(url, fake, candidates=1) as c:  # the nearest and the best by words, one of each list
        assert refs(find(c, "other")) == [f"concept:{k}" for k in (m.k1, m.k2)]
        assert refs(find(c, "lamp")) == [f"concept:{k}" for k in (m.k1, m.k2, m.k6, m.k7)]
        assert [i["score"] for i in find(c, "other")["items"]] == [1, 1]  # of the one passage that was found


@needs_database
def test_an_alias_that_moves_while_the_question_is_embedded_leaves_the_search_in_its_corpus(url: str) -> None:
    mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [1.0, 0.0, 0.0, 0.0]

    def moved() -> None:
        with connect(url) as admin:
            admin.execute("UPDATE pipeline.corpus_aliases SET corpus_id = 'd' WHERE alias = 'live'")

    with connect(url) as admin:
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
        admin.execute("INSERT INTO pipeline.corpus_aliases (alias, corpus_id, switched_by) VALUES ('live', 'c', 'op')")
    with client(url, fake) as c:
        want = find(c)
        fake.during = moved
        answer = c.post("/v1/corpora/live/nodes:search", headers=READER, json={"query": "some words"})
    assert answer.json() == want and want["mode_used"] == "dense" and len(want["items"]) == 5


@needs_database
def test_a_search_sees_one_snapshot_while_the_active_run_retires_under_it(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [1.0, 0.0, 0.0, 0.0]
    counted = nodes.counted

    def retired(*args: Any) -> Any:  # between the topics and what the page shows of them
        found = counted(*args)
        with connect(url) as admin:
            admin.execute("UPDATE graph.growth_runs SET state = 'retired' WHERE growth_run = %s", (m.run,))
        return found

    with client(url, fake) as c:
        want = find(c)
        monkeypatch.setattr(nodes, "counted", retired)
        assert find(c) == want and len(want["items"]) == 5


@needs_database
def test_a_parent_s_own_best_passages_are_counted_by_the_nodes_under_it(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [0.8, 0.0, 0.6, 0.0]  # a0, which m2 does not hold, then a2
    monkeypatch.setattr(nodes, "POOL", 1)
    with client(url, fake) as c:
        assert refs(find(c)) == [f"concept:{k}" for k in (m.k1, m.k2)]  # of the corpus: a0
        under = find(c, parent=f"community:{m.m2}")  # of m2: a2, which k1 holds too, outside m2
        assert refs(under) == [f"concept:{m.k6}"] and under["resolved"] == [] and under["total"] == 1
        assert refs(find(c, parent=f"community:{m.m1}")) == [f"concept:{k}" for k in (m.k1, m.k2)]
        monkeypatch.setattr(nodes, "POOL", 2)
        assert refs(find(c, parent=f"community:{m.t1}")) == [f"concept:{k}" for k in (m.k1, m.k2, m.k6)]
        assert refs(find(c, parent=f"community:{m.t1}", level=1)) == [f"community:{n}" for n in (m.m1, m.m2)]
        assert refs(find(c, parent=f"community:{m.t2}", level=1)) == [f"community:{m.m3}"]  # b0, t2's only chunk
        for parent, level in ((m.t1, 2), (m.m1, 1), (m.m1, 2)):  # nothing of that level is under it
            answer = c.post(URL, headers=READER, json={"query": "a", "parent": f"community:{parent}", "level": level})
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request")
        with connect(url) as admin:  # a community that split into two of the served run
            [(old,)] = admin.execute(
                "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
                " VALUES ('c', 1, 'split', %s, %s) RETURNING community_id",
                (m.r1, m.r1),
            ).fetchall()
            admin.execute(
                "INSERT INTO analytics.lineage VALUES (%s, 900, 1, 'split', %s, %s, 1)", (m.r1, [old], [m.m2, m.m3])
            )
        fake.vector = lambda _: [0.0, 0.0, 0.6, 0.8]  # b0, then a2
        split = find(c, parent=f"community:{old}")
        assert refs(split) == [f"concept:{k}" for k in (m.k6, m.k7)]
        assert split["resolved"] == [
            {"from": f"community:{old}", "to": [f"community:{n}" for n in sorted((m.m2, m.m3))]}
        ]


# By words.


@needs_database
def test_without_a_vector_topics_come_by_the_question_s_words_in_their_titles_and_terms(url: str) -> None:
    m = mapped(url)
    with connect(url) as admin:
        admin.execute("DELETE FROM description.passports")
        for concept, terms in ((m.k1, ["green lamps"]), (m.k7, ["lamp", "harbour"]), (m.k3, ["lamp", "green"])):
            admin.execute(PASSPORT, (f"concept:{concept}",))
            admin.execute(
                "UPDATE description.passports SET top_terms = (SELECT jsonb_agg(jsonb_build_object('term', t,"
                " 'weight', 1)) FROM unnest(%s::text[]) t) WHERE node_ref = %s",
                (terms, f"concept:{concept}"),
            )
        admin.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile,"
            " updated_at) VALUES ('c', %s, 'fresh', 'Зелені ЛАМПИ', 'x', '[]', %s, now())",
            (f"concept:{m.k2}", m.summary),
        )
    down = Gateway()
    down.down = 99
    with client(url, down) as c:
        found = find(c, "Green, green harbour?")
        assert found["mode_used"] == "lexical" and found["total"] == 2
        assert [(i["ref"], i["score"]) for i in found["items"]] == [(f"concept:{k}", 0.5) for k in (m.k1, m.k7)]
        assert [i["passages"] for i in found["items"]] == [[], []]  # no search, and so no passage of one
        described = ABSENT | {"title": "A title", "summary_state": "fresh"}  # no passport is left, and so no term
        assert [i["parent"] for i in found["items"]] == [
            {"ref": f"community:{m.m1}"} | described,
            {"ref": f"community:{m.m3}"} | ABSENT,
        ]
        assert refs(find(c, "зелена лампа")) == [f"concept:{m.k2}"]  # another case, by lemmas
        assert refs(find(c, "green harbour", level=2)) == [f"community:{n}" for n in (m.t1, m.t2)]
        assert refs(find(c, "green harbour", parent=f"community:{m.t2}")) == [f"concept:{m.k7}"]
        for nothing in ("absent", "?!"):
            assert find(c, nothing)["items"] == []


# What a request may ask, what is said of it, how it reads.


@needs_database
def test_a_request_beyond_the_rules_is_refused_and_a_corpus_without_a_map_has_no_community(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [1.0, 0.0, 0.0, 0.0]
    with client(url, fake) as c:
        for body, status in (
            ({"query": ""}, 400),
            ({"query": "a" * 2001}, 400),
            ({"query": "a\0"}, 400),
            ({"level": 3}, 400),
            ({"parent": f"concept:{m.k1}"}, 400),
            ({"parents": f"community:{m.t1}"}, 400),
            ({"limit": 0}, 400),
            ({"parent": "community:999999"}, 404),
        ):
            answer = c.post(URL, headers=READER, json={"query": "words"} | body)
            code = {400: "invalid_request", 404: "not_found"}[status]
            assert (answer.status_code, answer.json()["error"]["code"]) == (status, code), body
        with caplog.at_level(logging.INFO, logger="ig_common.http"):
            find(c, "secretword", limit=1)
        [line] = [record.operation for record in caplog.records if hasattr(record, "operation")]
        assert line.pop("seconds") >= 0
        assert line == {"name": "searchNodes", "level": 0, "mode": "dense", "truncated": True, "status": 200}
        with connect(url) as admin:
            admin.execute("DELETE FROM navigation.served")
        unserved = find(c)
        assert len(unserved["items"]) == 5 and {item["community"] for item in unserved["items"]} == {None}
        assert find(c, level=1)["items"] == []
        with connect(url) as admin:
            admin.execute("UPDATE graph.growth_runs SET state = 'retired'")
        assert find(c)["items"] == []


@needs_database
def test_the_topics_and_a_page_are_read_by_index(url: str) -> None:
    m = mapped(url)
    named = {"corpus": "c", "run": m.r1, "parents": [m.t1], "chunks": [m.a0], "keys": [m.k1]}
    statements: list[Any] = [(name, getattr(nodes, name), named) for name in ("HOLDING", "WORDED", "ABOVE", "LYING")]
    made = [(nodes.lookup, "a card"), (nodes.around, "what lies around a node")]
    statements += [(f"{kind}, {what}", of(kind), named) for of, what in made for kind in ("concept", "community")]
    planned(url, statements)
