"""`POST /nodes:search` (07 §7.9; docs/agent/01-toolset-ssd.md §5.9; plan A3.6): the ranking and its grouping, what a
question is compared with and how it is prepared, the topics the served run does not hold, the fallback by words."""

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from ig_common import gateway
from ig_common.centring import centred
from ig_description.concepts import FRAME
from ig_navigation import api, nodes
from ingestiontest import READER, ROUTED, Gateway
from navigationtest import PASSPORT, C, corpus, planned
from pgtest import connect, needs_database, role_url
from pipelinetest import bind
from psycopg.rows import dict_row

URL = f"{C}/nodes:search"
MEANS = {"LATIN": [0.6, 0.0, 0.0, 0.0], "CYRILLIC": [0.0, 0.0, 0.0, 0.9]}


def mapped(url: str) -> SimpleNamespace:
    """`corpus`, an embedding profile bound, with active topics apart from each other: k1 and k2 in m1 (t1), k6 in m2
    (t1), k7 in m3 (t2), and k8, grown since the served run, in none. The dormant k3 of m2 lies on an axis of its
    own. Corpus `d` has an active run too, with means of its own and one active topic, beside k1."""
    m = corpus(url)
    bind(url, embedding=ROUTED)
    with connect(url) as admin:

        def grow(ordinal: int, centroid: str, corpus: str = "c", run: Any = m.run) -> int:
            [(concept,)] = admin.execute(
                "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count,"
                " created_batch_seq, updated_batch_seq, status) VALUES (%s, %s, %s, %s, 2, 1, 2, 'active')"
                " RETURNING concept_id",
                (corpus, run, ordinal, centroid),
            ).fetchall()
            return int(concept)

        [(elsewhere,)] = admin.execute(
            "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state, script_means)"
            " SELECT 'd', growth_profile, embedding_profile, state, %s FROM graph.growth_runs WHERE growth_run = %s"
            " RETURNING growth_run",
            (json.dumps({"LATIN": [0.0, 0.5, 0.0, 0.0]}), m.run),
        ).fetchall()
        grow(1, "[1,0,0,0]", "d", elsewhere)
        k6, k7, k8 = grow(5, "[0.6,0,0.8,0]"), grow(6, "[0,0,1,0]"), grow(7, "[0,0,0.8,0.6]")
        for concept, centroid in ((m.k1, "[1,0,0,0]"), (m.k2, "[0.8,0.6,0,0]"), (m.k3, "[0,1,0,0]")):
            admin.execute("UPDATE graph.concepts SET centroid = %s WHERE concept_id = %s", (centroid, concept))
        for concept, community in ((k6, m.m2), (k7, m.m3)):
            admin.execute("INSERT INTO analytics.community_members VALUES (%s, %s, %s)", (m.r1, concept, community))
    return SimpleNamespace(**vars(m), k6=k6, k7=k7, k8=k8)


def client(url: str, fake: Gateway | None, max_nodes: int = 50) -> TestClient:
    embedder = None
    if fake:
        fake.caller, fake.input_type = "navigation", "passage"  # any other input fails the request
        embedder = gateway.client("http://gateway", "token", "navigation", httpx.MockTransport(fake), 5.0)
    return TestClient(api.create(role_url(url, "navigation_reader"), max_nodes, 50, 5.0, embedder))


def find(c: TestClient, query: str = "some words", **body: Any) -> dict[str, Any]:
    answer = c.post(URL, headers=READER, json={"query": query} | body)
    assert answer.status_code == 200, answer.text
    found: dict[str, Any] = answer.json()
    assert found["truncated"] == (len(found["items"]) < found["total"])
    return found


def refs(found: dict[str, Any]) -> list[str]:
    return [item["ref"] for item in found["items"]]


# Pure.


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


# By meaning.


@needs_database
def test_topics_come_by_their_cosine_each_with_where_it_stands_in_the_served_run(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [2.0, 0.0, 0.0, 0.0]  # k1's direction, of another length
    in_use: list[int] = []
    monkeypatch.setattr(api, "POOL_SIZE", 1)  # one connection, which a pool that grows does not count twice
    with client(url, fake) as c:
        stats = c.app.state.pool.get_stats  # type: ignore[attr-defined]
        fake.during = lambda: in_use.append(stats()["pool_size"] - stats()["pool_available"])
        found = find(c)
        assert in_use == [0]  # the gateway is asked with no database connection held
        assert fake.requests == [["some words"]] and found["mode_used"] == "dense" and "resolved" not in found
        assert refs(found) == [f"concept:{k}" for k in (m.k1, m.k2, m.k6, m.k7, m.k8)]  # a tie of 0 by reference
        assert [item["score"] for item in found["items"]] == pytest.approx([1, 0.8, 0.6, 0, 0], abs=1e-6)
        m1, m2, m3, t1, t2 = (f"community:{n}" for n in (m.m1, m.m2, m.m3, m.t1, m.t2))
        above = [(item["community"], item["domain"]) for item in found["items"]]
        assert above == [(m1, t1), (m1, t1), (m2, t1), (m3, t2), (None, None)]  # k8 was grown since
        assert found["items"][0] == {
            "ref": f"concept:{m.k1}", "level": 0, "title": None, "top_terms": ["t"], "size": 3,
            "score": pytest.approx(1), "community": m1, "domain": t1, "concepts": None,
        }  # fmt: skip
        assert found["basis"] == {"epoch": 3, "run_id": m.r1}
        assert [find(c, limit=n)["truncated"] for n in (4, 5)] == [True, False]  # the list of five is not cut at five

        fake.vector = lambda _: [0.0, 1.0, 0.0, 0.0]  # on the dormant k3
        assert refs(find(c))[0] == f"concept:{m.k2}" and f"concept:{m.k3}" not in refs(find(c))

        fake.vector = lambda _: [0.0, 0.0, 0.8, 0.6]  # on k8, which no community holds
        assert refs(find(c, limit=2)) == [f"concept:{m.k8}", f"concept:{m.k7}"]
        communities = find(c, level=1)
        assert refs(communities) == [m3, m2, m1]
        assert [item["concepts"] for item in communities["items"]] == [1, 1, 2]
        assert [(i["level"], i["community"], i["domain"]) for i in communities["items"]] == [
            (1, None, t2), (1, None, t1), (1, None, t1)]  # fmt: skip
        assert communities["items"][2]["title"] == "A title"
        domains = find(c, level=2)
        assert refs(domains) == [t2, t1] and [item["concepts"] for item in domains["items"]] == [1, 3]
        assert [(i["level"], i["domain"]) for i in domains["items"]] == [(2, None), (2, None)]
        assert domains["items"][0]["score"] == pytest.approx(0.8)

    with client(url, fake, max_nodes=2) as c:
        assert len(find(c)["items"]) == len(find(c, limit=9)["items"]) == 2 and find(c)["total"] == 5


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
    ranked = nodes.ranked

    def retired(*args: Any) -> Any:  # between the topics and what the page shows of them
        found = ranked(*args)
        with connect(url) as admin:
            admin.execute("UPDATE graph.growth_runs SET state = 'retired' WHERE growth_run = %s", (m.run,))
        return found

    with client(url, fake) as c:
        want = find(c)
        monkeypatch.setattr(nodes, "ranked", retired)
        assert find(c) == want and len(want["items"]) == 5


@needs_database
def test_a_parent_keeps_the_ranking_to_the_nodes_under_it(url: str) -> None:
    m = mapped(url)
    fake = Gateway()
    fake.vector = lambda _: [0.0, 0.0, 1.0, 0.0]
    with client(url, fake) as c:
        under = find(c, parent=f"community:{m.t1}")
        assert refs(under) == [f"concept:{k}" for k in (m.k6, m.k1, m.k2)] and under["resolved"] == []
        assert refs(find(c, parent=f"community:{m.m1}")) == [f"concept:{k}" for k in (m.k1, m.k2)]
        assert refs(find(c, parent=f"community:{m.t1}", level=1)) == [f"community:{n}" for n in (m.m2, m.m1)]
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
        split = find(c, parent=f"community:{old}")
        assert refs(split) == [f"concept:{k}" for k in (m.k7, m.k6)]
        assert split["resolved"] == [
            {"from": f"community:{old}", "to": [f"community:{n}" for n in sorted((m.m2, m.m3))]}
        ]


@needs_database
def test_a_question_is_centred_as_the_active_run_centres_a_chunk(url: str) -> None:
    """By the means of the run's growth profile, then by the run's own; the same that a passport's chunks are read
    under (`ig_description.concepts.FRAME`)."""
    m = mapped(url)
    growth = bind(url, growth={"script_means": MEANS})["growth"]
    fake = Gateway()
    fake.vector = lambda _: [0.8, 0.36, 0.48, 0.0]
    own = {"LATIN": [0.0, 0.0, 0.4, 0.0]}
    centroids = {m.k1: [1, 0, 0, 0], m.k2: [0.8, 0.6, 0, 0], m.k6: [0.6, 0, 0.8, 0], m.k7: [0, 0, 1, 0]}
    centroids[m.k8] = [0, 0, 0.8, 0.6]
    orders = []
    with client(url, fake) as c:
        for script_means, means in ((None, MEANS), (own, own)):
            with connect(url) as admin:
                admin.execute(
                    "UPDATE graph.growth_runs SET growth_profile = %s, script_means = %s WHERE growth_run = %s",
                    (growth, script_means and json.dumps(script_means), m.run),
                )
                read = {"run": m.run, "concepts": [m.k1], "through": None, "means": True}
                [(_, _, described)] = admin.execute(FRAME, read).fetchall()
            with connect(url, "navigation_reader") as conn:
                [(held,)] = conn.execute(nodes.MEANS, {"corpus": "c"}).fetchall()
            assert held == described == means
            for text in ("some words", "кілька слів", "123"):  # its script's mean; of neither script, their average
                [vector] = centred(np.array([fake.vector(text)]), [text], means)
                want = {k: float(vector @ np.array(centroid)) for k, centroid in centroids.items()}
                found = find(c, text)
                got = {int(item["ref"].partition(":")[2]): item["score"] for item in found["items"]}
                assert got == pytest.approx(want, abs=1e-6)
                orders.append(refs(found))
    assert len({tuple(order) for order in orders}) > 2  # the means decide the order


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
    named = {"corpus": "c", "run": m.r1, "parents": [m.t1], "query": "[1,0,0,0]", "keys": [m.k1]}
    statements = [(name, getattr(nodes, name), named) for name in ("COSINE", "WORDED")]
    planned(url, [*statements, *((kind, nodes.lookup(kind), named) for kind in ("concept", "community"))])
    with connect(url, "navigation_reader") as conn:
        conn.row_factory = dict_row  # type: ignore[assignment]
        assert conn.execute(nodes.MEANS, named).fetchone() == {"means": None}
