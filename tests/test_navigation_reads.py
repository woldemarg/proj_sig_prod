"""The navigation API's reads (07 §6.1, §7.4; plan WP4.5): node, neighbours, subgraph, chunk and status. On a small
graph written into the contracts' tables: every statement with its plan, nodes of each type and status, a hub cut
to its heaviest neighbours, the bounds, the cache validator. On the reference corpus built through the service path:
the two-hop expansion against the reference's reach set."""

import json
from collections import Counter, defaultdict
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from entitytest import IN_ORDER, reference_corpus, settle
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE
from ig_entity import mentions
from ig_navigation import api, expand
from ingestiontest import EMBEDDING, FIXTURE, READER, add
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import PROFILE, bind
from psycopg.conninfo import make_conninfo

C = "/v1/corpora/c"
BATCH = """
INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired, documents)
VALUES ('c', %s, 'sealed', now(), 0, 0, 0)
"""
EPOCH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)
VALUES ('c', %s, 'batch', %s, %s, '{}', '{}')
"""


def client(url: str, max_nodes: int = 50, max_edges: int = 50, timeout: float = 5.0) -> TestClient:
    return TestClient(api.create(role_url(url, "navigation_reader"), max_nodes, max_edges, timeout))


def written(url: str) -> SimpleNamespace:
    """Corpus `c` with a small graph in the contracts' tables. Chunks a0 to a2 of document `a` (their ids descend with
    the ordinal) and b0, b1 of `b`, b1 retired; one chunk not sealed, one of corpus `d`. On the active run, concepts k1
    and k2 (active), k3 (dormant), k4 (merged into k1) and k5 (split); a concept of a retired run. Entities ada and bo
    (bridging), cy (a singleton), hub (a hub) and old (merged into ada). Weights tie and are null in places."""
    with connect(url, "ingestion") as conn:
        a0, a1, a2 = add(conn, "a", [0, 1, 2])
        b0, b1 = add(conn, "b", [3, 3])
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1")
        conn.execute("UPDATE ingestion.chunks SET retired_batch_seq = 2 WHERE chunk_id = %s", (b1,))
        [unsealed] = add(conn, "u", [0])
        [elsewhere] = add(conn, "o", [0], corpus="d")
        conn.execute("UPDATE ingestion.chunks SET batch_seq = 1 WHERE chunk_id = %s", (elsewhere,))
    with connect(url) as admin:

        def one(query: str, *params: Any) -> int:
            [(value,)] = admin.execute(query, params).fetchall()
            return int(value)

        runs = (
            "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)"
            " VALUES ('c', %s, %s, %s)"
        )
        run, retired_run = (one(runs + " RETURNING growth_run", PROFILE, EMBEDDING, s) for s in ("active", "retired"))
        concept = (
            "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,"
            " updated_batch_seq, status, redirect_to) VALUES ('c', %s, %s, '[1,0,0,0]', %s, 1, 2, %s, %s)"
            " RETURNING concept_id"
        )
        k1, k2, k3 = (
            one(concept, run, n, members, status, None)
            for n, members, status in [(0, 3, "active"), (1, 1, "active"), (2, 1, "dormant")]
        )
        k4, k5 = one(concept, run, 3, 0, "merged", k1), one(concept, run, 4, 0, "split", None)
        gone = one(concept, retired_run, 0, 1, "active", None)
        admin.cursor().executemany(
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " VALUES ('c', %s, %s, %s, %s, 1)",
            [(a0, k1, 0.9, 0.9), (a1, k1, 0.5, 0.5), (a2, k1, 0.5, 0.5), (a0, k2, 0.4, 0.4)],
        )
        admin.cursor().executemany(
            "INSERT INTO graph.concept_related (concept_lo, concept_hi, weight) VALUES (%s, %s, %s)",
            [(k1, k2, 0.7), (k2, k3, 0.2)],
        )
        entity = (
            "INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, status, redirect_to,"
            " resolution_profile, created_change_seq) VALUES ('c', %s, %s, 'kind', %s, %s, 'resolution:x', 1)"
            " RETURNING entity_id"
        )
        ada, bo, cy, hub = (
            one(entity, key, key.title(), status, None)
            for key, status in [("ada", "active"), ("bo", "active"), ("cy", "dormant"), ("hub", "active")]
        )
        old = one(entity, "old", "Old", "merged", ada)
        admin.cursor().executemany(
            "INSERT INTO graph.entity_nodes (entity_id, corpus_id, mention_degree, name_degree, anchor_status,"
            " name_status, status) VALUES (%s, 'c', %s, %s, %s, %s, %s)",
            [
                (ada, 2, 2, "bridging", "bridging", "active"),
                (bo, 3, 1, "bridging", "singleton", "active"),
                (cy, 1, 0, "singleton", "singleton", "active"),
                (hub, 4, 0, "hub", "singleton", "active"),
                (old, 0, 0, "singleton", "singleton", "merged"),
            ],
        )
        links = [(a0, ada, "mention", 0.9), (a1, ada, "mention", 0.8), (a0, bo, "mention", 0.7)]
        links += [(a2, bo, "mention", 0.7), (b0, bo, "mention", None), (a0, cy, "mention", 0.6)]
        links += [(chunk, hub, "mention", 0.5) for chunk in (a0, a1, a2, b0)]
        links += [(a0, ada, "name", None), (b0, ada, "name", None), (a2, bo, "name", None)]  # bo: no bridging name
        admin.cursor().executemany(
            "INSERT INTO graph.chunk_entities (corpus_id, chunk_id, entity_id, link_type, label, score)"
            " VALUES ('c', %s, %s, %s, 'kind', %s)",
            links,
        )
        admin.execute("INSERT INTO graph.entity_comention VALUES ('c', %s, %s)", (ada, bo))
        admin.execute(
            "INSERT INTO graph.structural_state (corpus_id, structural_profile, max_degree, link_degree, bridge_degree,"
            " current_chunks) VALUES ('c', 'structural:x', 3, 3, 3, 4)"
        )
    return SimpleNamespace(**{k: v for k, v in locals().items() if isinstance(v, int)})


def ref(kind: str, number: int) -> str:
    return f"{kind}:{number}"


def chunk_node(number: int, status: str = "active") -> dict[str, Any]:
    return {"node_ref": ref("chunk", number), "type": "chunk", "status": status, "label": "t", "size": None}


def edge(relation: str, source: str, target: str, weight: float | None) -> dict[str, Any]:
    return {"relation": relation, "source": source, "target": target, "weight": weight}


def refs(answer: dict[str, Any]) -> list[str]:
    return [node["node_ref"] for node in answer["nodes"]]


# The bounding of a walk: pure.


def test_a_walk_keeps_the_nearest_heaviest_nodes_and_the_edges_between_them_each_once() -> None:
    def row(
        kind: str,
        number: int,
        depth: int,
        relation: str | None = None,
        weight: float | None = None,
        near: tuple[str, int] | None = None,
        ahead: bool | None = None,
        cut: bool | None = None,
    ) -> dict[str, Any]:
        source = near or (None, None)
        return {
            "type": kind,
            "id": number,
            "depth": depth,
            "relation": relation,
            "weight": weight,
            "from_type": source[0],
            "from_id": source[1],
            "ahead": ahead,
            "cut": cut,
        }

    seed = ("chunk", 9)
    walked = [
        row("chunk", 9, 0),
        row("entity", 5, 1, "MENTIONS", None, seed, True),  # null weight: after every weight
        row("entity", 7, 1, "MENTIONS", 0.5, seed, True),
        row("entity", 3, 1, "MENTIONS", 0.5, seed, True),  # tied: the lower id first
        row("concept", 4, 1, "ACTIVATES", 0.9, seed, True),
        row("chunk", 1, 2, "MENTIONS", 0.99, ("entity", 3), False),  # heavier, but a hop further
        row("chunk", 9, 2, "MENTIONS", 0.5, ("entity", 3), False),  # the seed again: the edge once
        row("entity", 5, 2, "CO_MENTIONED", None, ("entity", 3), True),
    ]
    nodes, edges, truncated = expand.walk(walked, 4, 10)
    assert nodes == [seed, ("concept", 4), ("entity", 3), ("entity", 7)] and truncated
    assert edges == [
        (("ACTIVATES", seed, ("concept", 4)), 0.9),
        (("MENTIONS", seed, ("entity", 3)), 0.5),
        (("MENTIONS", seed, ("entity", 7)), 0.5),
    ]
    nodes, edges, truncated = expand.walk(walked, 10, 2)
    assert nodes[4:] == [("entity", 5), ("chunk", 1)] and len(edges) == 2 and truncated
    assert expand.walk(walked, 6, 7)[2] is False
    assert expand.walk([*walked, row("entity", 8, 1, "MENTIONS", 0.1, seed, True, cut=True)], 7, 8)[2] is True
    assert expand.walk(walked * (expand.ROWS // len(walked) + 1), 6, 7)[2] is True  # the walk stopped at its rows


# The statements, on the fixture database.


@needs_database
def test_every_statement_reads_its_contracts_through_their_indexes(url: str) -> None:
    g = written(url)
    named = {"corpus": "c", "chunks": [g.a0], "concepts": [g.k1], "entities": [g.ada], "chunk": g.a0, "section": True}
    named |= {"types": ["chunk", "concept", "entity"], "ids": [g.a0, g.k2, g.ada], "relations": list(expand.RELATIONS)}
    named |= {"links": ["mention", "name"], "all": False, "fanout": 10, "hops": 2, "rows": expand.ROWS}
    with connect(url, "navigation_reader") as conn:
        conn.execute("SET enable_seqscan = off")  # a scan that no index can serve remains a sequential scan
        for name in ("BASIS", "NODES", "WALK", "CHUNK", "STATUS"):
            plan = "\n".join(line for (line,) in conn.execute("EXPLAIN " + getattr(expand, name), named))
            assert "Seq Scan" not in plan, (name, plan)
            lines = plan.splitlines()  # and no index is read whole: each index scan has a condition on its key
            for at, line in enumerate(lines):
                assert "Index Scan using" not in line or "Index Cond" in lines[at + 1], (name, plan)
        conn.execute("RESET enable_seqscan")
        once = conn.execute(expand.WALK, named | {"types": ["chunk"], "ids": [g.a0], "all": True}).fetchall()
        twice = conn.execute(expand.WALK, named | {"types": ["chunk"] * 2, "ids": [g.a0] * 2, "all": True}).fetchall()
        assert Counter(map(tuple, twice)) == Counter(map(tuple, once))  # `UNION`: the rows a repeat adds are dropped
        one = conn.execute(
            expand.WALK, named | {"types": ["entity"], "ids": [g.hub], "fanout": 1, "hops": 1}
        ).fetchall()
        assert [row[2] for row in one] == [0, 1]  # a node walks to its `fanout` heaviest neighbours only
        assert one[1][8] is True  # and says that it had more
        mentions = named | {"types": ["entity"], "ids": [g.bo], "fanout": 1, "hops": 1, "relations": ["MENTIONS"]}
        heaviest = conn.execute(expand.WALK, mentions | {"links": ["mention"]}).fetchall()
        assert [row[:2] for row in heaviest[1:]] == [("chunk", g.a2)]  # a weight before a null, then the lower id
        assert not any(row[8] for row in conn.execute(expand.WALK, named | {"types": ["entity"], "ids": [g.hub]}))
        assert len(conn.execute(expand.WALK, named | {"rows": 2}).fetchall()) == 2  # the row limit


@needs_database
def test_a_concept_s_relations_from_the_higher_side_read_their_index_once_the_run_is_large(url: str) -> None:
    g = written(url)  # five concepts: a probe of the key per concept costs less than the index, and the plan says so
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,"
            " updated_batch_seq, status) SELECT 'c', %s, 10 + i, '[1,0,0,0]', 1, 1, 1, 'active'"
            " FROM generate_series(1, 2000) i",
            (g.run,),
        )
        admin.execute(
            "INSERT INTO graph.concept_related SELECT lo, hi, 0.1 FROM (SELECT concept_id AS lo,"
            " lead(concept_id) OVER (ORDER BY concept_id) AS hi FROM graph.concepts WHERE run_ordinal > 10) p"
            " WHERE hi IS NOT NULL"
        )
        admin.execute("ANALYZE graph.concepts, graph.concept_related")
    named = {"corpus": "c", "types": ["concept"], "ids": [g.k2], "relations": ["RELATED_TO"], "links": []}
    named |= {"all": False, "fanout": 10, "hops": 1, "rows": expand.ROWS}
    with connect(url, "navigation_reader") as conn:
        plan = "\n".join(line for (line,) in conn.execute("EXPLAIN " + expand.WALK, named))
    assert "concept_related_by_hi" in plan, plan


@needs_database
def test_a_node_answers_with_its_details_its_status_and_its_successors(url: str) -> None:
    g = written(url)
    with client(url) as c:

        def node(name: str) -> dict[str, Any]:
            answer = c.get(f"{C}/nodes/{name}", headers=READER)
            assert answer.status_code == 200, answer.text
            assert answer.headers["Cache-Control"] == "private" and "ETag" not in answer.headers  # no epoch yet
            return answer.json()

        empty = {"parent": None, "position": None, "passport": None, "summary": None}
        empty |= {"basis": {"epoch": None, "run_id": None}}
        assert node(ref("chunk", g.a0)) == chunk_node(g.a0) | empty | {
            "redirect": None,
            "counts": {"concepts": 2, "mentions": 4, "names": 1},
        }
        assert node(ref("chunk", g.b1))["status"] == "retired"
        assert node(ref("concept", g.k1)) == empty | {
            "node_ref": ref("concept", g.k1),
            "type": "concept",
            "status": "active",
            "label": None,
            "size": 3,
            "redirect": None,
            "counts": {"members": 3, "created_batch_seq": 1, "updated_batch_seq": 2},
        }
        assert node(ref("concept", g.k3))["status"] == "dormant"
        assert node(ref("concept", g.k4))["redirect"] == [ref("concept", g.k1)]
        assert [node(ref("concept", g.k5))[k] for k in ("status", "redirect")] == ["split", []]
        ada = node(ref("entity", g.ada))
        assert [ada["label"], ada["size"], ada["counts"]["anchor_status"], ada["counts"]["name_degree"]] == [
            "Ada",
            2,
            "bridging",
            2,
        ]
        assert node(ref("entity", g.cy))["status"] == "dormant"
        assert [node(ref("entity", g.old))[k] for k in ("status", "redirect")] == ["merged", [ref("entity", g.ada)]]
        unknown = [ref("chunk", g.unsealed), ref("chunk", g.elsewhere), ref("concept", g.gone), "entity:999999"]
        unknown += ["chunk:9223372036854775808"]  # past every id
        for name in [*unknown, "community:1"]:  # no community before Stage 6
            answer = c.get(f"{C}/nodes/{name}", headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (404, "not_found"), name
        assert c.get(f"{C}/nodes/chunk:0", headers=READER).status_code == 400
        assert c.get(f"{C}/nodes/{ref('chunk', g.a0)}").status_code == 401


@needs_database
def test_neighbours_come_by_relation_heaviest_first_nulls_last_then_by_id_the_same_on_every_call(url: str) -> None:
    g = written(url)
    with client(url, max_nodes=3) as c:

        def near(name: str, relation: str, **params: Any) -> dict[str, Any]:
            answer = c.get(f"{C}/nodes/{name}/neighbors", params={"relation": relation, **params}, headers=READER)
            assert answer.status_code == 200, answer.text
            return answer.json()

        k1 = ref("concept", g.k1)
        assert near(k1, "ACTIVATES", limit=2) == {
            "nodes": [chunk_node(g.a0), chunk_node(g.a2)],  # a1 and a2 tie: the lower id
            "edges": [edge("ACTIVATES", ref("chunk", g.a0), k1, 0.9), edge("ACTIVATES", ref("chunk", g.a2), k1, 0.5)],
            "truncated": True,
            "basis": {"epoch": None, "run_id": None},
        }
        assert refs(near(k1, "ACTIVATES"))[2:] == [ref("chunk", g.a1)]
        assert not near(k1, "ACTIVATES")["truncated"]
        bo = near(ref("entity", g.bo), "MENTIONS")
        assert refs(bo) == [ref("chunk", n) for n in (g.a2, g.a0, g.b0)]  # 0.7 tied by id, then the null
        assert [e["weight"] for e in bo["edges"]] == [0.7, 0.7, None]
        hub = [near(ref("entity", g.hub), "MENTIONS", limit=2) for _ in range(3)]
        assert hub[0] == hub[1] == hub[2] and refs(hub[0]) == [ref("chunk", g.a2), ref("chunk", g.a1)]
        assert hub[0]["truncated"]
        assert len(near(ref("entity", g.hub), "MENTIONS", limit=50)["nodes"]) == 3  # the server's maximum
        a0 = ref("chunk", g.a0)
        assert refs(near(a0, "MENTIONS")) == [ref("entity", g.ada), ref("entity", g.bo)]  # the bridging ones
        assert refs(near(a0, "MENTIONS", names="all", limit=3)) == [ref("entity", n) for n in (g.ada, g.bo, g.cy)]
        assert near(a0, "NAMES")["edges"] == [edge("NAMES", a0, ref("entity", g.ada), None)]
        assert refs(near(ref("entity", g.ada), "NAMES")) == [a0, ref("chunk", g.b0)]
        a2 = ref("chunk", g.a2)
        assert refs(near(a2, "NAMES")) == [] and refs(near(a2, "NAMES", names="all")) == [ref("entity", g.bo)]
        k2 = ref("concept", g.k2)
        assert near(k2, "RELATED_TO")["edges"] == [
            edge("RELATED_TO", k1, k2, 0.7),
            edge("RELATED_TO", k2, ref("concept", g.k3), 0.2),
        ]
        assert near(ref("entity", g.bo), "CO_MENTIONED")["edges"] == [
            edge("CO_MENTIONED", ref("entity", g.ada), ref("entity", g.bo), None)
        ]
        assert near(a0, "RELATED_TO")["nodes"] == []
        for relation in ("BRIDGES", "PART_OF"):  # Stage 6
            answer = c.get(f"{C}/nodes/{a0}/neighbors", params={"relation": relation}, headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request")
        assert c.get(f"{C}/nodes/{a0}/neighbors", headers=READER).status_code == 400  # a relation is required
        missing = c.get(f"{C}/nodes/entity:999999/neighbors", params={"relation": "MENTIONS"}, headers=READER)
        assert missing.status_code == 404


def reach(url: str, seed: str, hops: int, names: str) -> tuple[set[str], set[tuple[str, str, str]]]:
    """The nodes within `hops` of `seed` over every relation of v0, and the edges walked from the nodes nearer than
    `hops`: a breadth-first search over the fixture's tables, as their contracts publish them."""
    edges: list[tuple[str, str, str, str | None]] = [  # an entity's status in the layer, for a link to it
        ("ACTIVATES", f"chunk:{c}", f"concept:{k}", None)
        for c, k in rows(url, "SELECT chunk_id, concept_id FROM graph_api.chunk_concepts_v1")
    ]
    edges += [
        ("RELATED_TO", f"concept:{a}", f"concept:{b}", None)
        for a, b in rows(url, "SELECT concept_lo, concept_hi FROM graph_api.concept_related_v1")
    ]
    links = (
        "SELECT l.chunk_id, l.entity_id, l.link_type, n.anchor_status, n.name_status"
        " FROM graph_api.chunk_entities_v1 l JOIN graph_api.entity_nodes_v1 n USING (entity_id)"
    )
    for chunk, entity, kind, anchor, name in rows(url, links):
        relation, status = ("MENTIONS", anchor) if kind == "mention" else ("NAMES", name)
        edges.append((relation, f"chunk:{chunk}", f"entity:{entity}", status))
    edges += [
        ("CO_MENTIONED", f"entity:{a}", f"entity:{b}", None)
        for a, b in rows(url, "SELECT entity_lo, entity_hi FROM graph_api.entity_comention_v1")
    ]
    depth = {seed: 0}
    walked = set()
    for hop in range(hops):
        for relation, source, target, status in edges:
            for near, far in ((source, target), (target, source)):
                bridging = status in (None, "bridging") or far.startswith("chunk") or names == "all"
                if depth.get(near) == hop and bridging:
                    depth.setdefault(far, hop + 1)
                    walked.add((relation, source, target))
    return set(depth), walked


@needs_database
def test_a_subgraph_reaches_the_nodes_within_its_hops_and_stays_within_its_bounds(url: str) -> None:
    g = written(url)
    every = [ref("chunk", n) for n in (g.a0, g.a1, g.a2, g.b0, g.b1)]
    every += [ref("concept", n) for n in (g.k1, g.k2, g.k3, g.k4, g.k5)]
    every += [ref("entity", n) for n in (g.ada, g.bo, g.cy, g.hub, g.old)]
    with client(url) as c:

        def subgraph(*seeds: str, **params: Any) -> dict[str, Any]:
            answer = c.get(f"{C}/subgraph", params={"seeds": list(seeds), **params}, headers=READER)
            assert answer.status_code == 200, answer.text
            return answer.json()

        for seed in every:
            for hops in (1, 2):
                for names in ("bridging", "all"):
                    answer = subgraph(seed, hops=hops, names=names)
                    nodes, walked = reach(url, seed, hops, names)
                    assert set(refs(answer)) == nodes and not answer["truncated"], (seed, hops, names)
                    assert {(e["relation"], e["source"], e["target"]) for e in answer["edges"]} == walked
                    for most in (1, 2, 3):
                        bounded = subgraph(seed, hops=hops, names=names, max_nodes=most, max_edges=most)
                        assert len(bounded["nodes"]) <= most and len(bounded["edges"]) <= most
                        cut = len(nodes) > most or len(walked) > most
                        assert bounded["truncated"] == cut, (seed, hops, names, most, bounded)
        a0 = ref("chunk", g.a0)
        cut = [subgraph(a0, hops=2, names="all", max_nodes=3, max_edges=2) for _ in range(3)]
        assert cut[0] == cut[1] == cut[2]
        assert refs(cut[0]) == [a0, ref("concept", g.k1), ref("entity", g.ada)]  # 0.9 both: the type, then the id
        assert cut[0]["edges"] == [
            edge("ACTIVATES", a0, ref("concept", g.k1), 0.9),
            edge("MENTIONS", a0, ref("entity", g.ada), 0.9),
        ]
        assert refs(subgraph(a0, a0, ref("entity", g.cy), relations=["ACTIVATES"]))[:2] == [a0, ref("entity", g.cy)]
        assert set(refs(subgraph(a0, relations=["RELATED_TO", "ACTIVATES"], hops=2))) == {
            a0,
            ref("concept", g.k1),
            ref("concept", g.k2),
            ref("concept", g.k3),
            ref("chunk", g.a1),
            ref("chunk", g.a2),
        }
        for params in ({"seeds": [a0, "entity:999999"]}, {"seeds": ["community:1"]}, {"seeds": ["chunk:" + "9" * 30]}):
            assert c.get(f"{C}/subgraph", params=params, headers=READER).status_code == 404
        for params in (
            {"seeds": [a0] * 21},
            {"seeds": [a0], "hops": 3},
            {"seeds": [a0], "relations": ["ACTIVATES", "BRIDGES"]},
            {"seeds": [a0], "max_nodes": 0},
            {},
        ):
            answer = c.get(f"{C}/subgraph", params=params, headers=READER)
            assert (answer.status_code, answer.json()["error"]["code"]) == (400, "invalid_request"), params
    with client(url, max_nodes=4, max_edges=3) as c:  # the server's maxima bound a larger request
        answer = c.get(
            f"{C}/subgraph", params={"seeds": [a0], "hops": 2, "max_nodes": 100, "max_edges": 100}, headers=READER
        ).json()
        assert (len(answer["nodes"]), len(answer["edges"]), answer["truncated"]) == (4, 3, True)


@needs_database
def test_a_chunk_answers_with_its_document_section_concepts_and_entities(url: str) -> None:
    g = written(url)
    with client(url) as c:

        def chunk(number: int, **params: Any) -> dict[str, Any]:
            answer = c.get(f"{C}/chunks/{number}", params=params, headers=READER)
            assert answer.status_code == 200, answer.text
            return answer.json()

        a0 = chunk(g.a0)
        assert a0["chunk_id"] == g.a0 and a0["text"] == "a/1/0/é" and not a0["retired"]
        assert {k: v for k, v in a0["document"].items() if k != "document_id"} == {
            "external_id": "a",
            "title": "t",
            "source_uri": None,
        }
        assert [a0["section"]["heading_path"], a0["section"]["text"]] == [[], None]
        assert chunk(g.a0, context="section")["section"]["text"] == "section"
        assert a0["concepts"] == [
            {"node_ref": ref("concept", g.k1), "weight": 0.9},
            {"node_ref": ref("concept", g.k2), "weight": 0.4},
        ]
        assert [(e["node_ref"], e["label"], e["link_type"], e["score"]) for e in a0["entities"]] == [
            (ref("entity", g.ada), "Ada", "mention", 0.9),
            (ref("entity", g.bo), "Bo", "mention", 0.7),
            (ref("entity", g.cy), "Cy", "mention", 0.6),
            (ref("entity", g.hub), "Hub", "mention", 0.5),
            (ref("entity", g.ada), "Ada", "name", None),
        ]
        assert a0["basis"] == {"epoch": None, "run_id": None}
        b1 = chunk(g.b1)
        assert b1["retired"] and b1["concepts"] == b1["entities"] == []
        for number in (g.unsealed, g.elsewhere, 999999):
            assert c.get(f"{C}/chunks/{number}", headers=READER).status_code == 404
        assert c.get(f"{C}/chunks/1", params={"context": "page"}, headers=READER).status_code == 400


@needs_database
def test_the_validator_follows_the_newest_epoch_and_a_request_that_names_it_is_answered_304(url: str) -> None:
    g = written(url)
    reads = [
        f"{C}/nodes/{ref('chunk', g.a0)}",
        f"{C}/nodes/{ref('chunk', g.a0)}/neighbors?relation=ACTIVATES",
        f"{C}/subgraph?seeds={ref('chunk', g.a0)}",
        f"{C}/chunks/{g.a0}",
    ]
    with client(url) as c:
        for path in reads:
            answer = c.get(path, headers=READER)
            assert answer.status_code == 200 and "ETag" not in answer.headers, path  # no epoch: no validator (PL-33)
            assert c.get(path, headers=READER | {"If-None-Match": "*"}).status_code == 200
        with connect(url) as admin:
            admin.execute(BATCH, (1,))
            admin.execute(EPOCH, (1, 1, g.run))
        for path in reads:
            answer = c.get(path, headers=READER)
            tag = answer.headers["ETag"]
            assert tag == '"c.1.1"'
            assert (
                answer.json()["basis"] == {"epoch": 1, "run_id": None} and answer.headers["Cache-Control"] == "private"
            )
            unchanged = c.get(path, headers=READER | {"If-None-Match": f'"other", W/{tag}'})
            assert (unchanged.status_code, unchanged.content, unchanged.headers["ETag"]) == (304, b"", tag)
            assert c.get(path, headers=READER | {"If-None-Match": '"other"'}).status_code == 200
            assert c.get(path, headers=READER | {"If-None-Match": "*"}).status_code == 304
        refused = c.get(
            f"{C}/nodes/{ref('chunk', g.a0)}/neighbors?relation=BRIDGES", headers=READER | {"If-None-Match": "*"}
        )
        assert refused.status_code == 400  # refused before its basis
        with connect(url) as admin:
            admin.execute(BATCH, (2,))  # a seal retires b1 before the next epoch: chunk details change at once
        for path in reads:
            changed = c.get(path, headers=READER | {"If-None-Match": tag})
            assert (changed.status_code, changed.headers["ETag"]) == (200, '"c.1.2"')
        tag = '"c.1.2"'
        with connect(url) as admin:  # an open batch changes nothing that a read shows
            admin.execute(BATCH.replace("'sealed', now()", "'open', NULL"), (3,))
        assert all(c.get(path, headers=READER | {"If-None-Match": tag}).status_code == 304 for path in reads)
        with connect(url) as admin:
            admin.execute(EPOCH, (2, 2, g.run))
        for path in reads:
            changed = c.get(path, headers=READER | {"If-None-Match": tag})
            assert (
                changed.status_code == 200 and changed.headers["ETag"] != tag and changed.json()["basis"]["epoch"] == 2
            )
        assert "ETag" not in c.get(f"{C}/status", headers=READER).headers


@needs_database
def test_the_status_names_the_newest_batch_the_epoch_their_lag_the_profiles_and_a_centred_profile(url: str) -> None:
    g = written(url)
    ids = bind(url, growth=PROFILE, embedding={"centring": "none"})
    with connect(url) as admin:
        batch = (
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES (%s, %s, %s, %s, 0, 0, 0)"
        )
        for seq, state in ((1, "sealed"), (2, "sealed"), (3, "open")):
            admin.execute(batch, ("c", seq, state, None if state == "open" else "2026-12-07T00:00:00Z"))
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('e', 't'), ('f', 't')")
    bind(url, "e", "centred", embedding={"centring": "running_mean"})
    with client(url) as c:

        def status(corpus: str) -> dict[str, Any]:
            answer = c.get(f"/v1/corpora/{corpus}/status", headers=READER)
            assert answer.status_code == 200, answer.text
            return answer.json()

        assert status("c") == {
            "corpus_id": "c",
            "newest_batch_seq": 2,
            "epoch": None,
            "lag": None,
            "run_id": None,
            "layout": None,
            "profiles": ids,
            "profile_mismatch": None,
        }
        with connect(url) as admin:
            admin.execute(EPOCH, (1, 1, g.run))
        assert [status("c")[k] for k in ("epoch", "lag")] == [1, 1]
        assert "centres" in status("e")["profile_mismatch"]
        assert status("f") == {
            "corpus_id": "f",
            "newest_batch_seq": None,
            "epoch": None,
            "lag": None,
            "run_id": None,
            "layout": None,
            "profiles": {},
            "profile_mismatch": "no embedding profile is bound",
        }
        assert c.get("/v1/corpora/x/status", headers=READER).status_code == 404


@needs_database
def test_a_statement_past_the_timeout_is_cancelled_and_answered_as_a_retryable_unavailable_database(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    written(url)
    own = make_conninfo(role_url(url, "navigation_reader"), options="-c work_mem=7MB")  # options of the URL are kept
    with TestClient(api.create(own, 50, 50, 0.2)) as c:
        with c.app.state.pool.connection() as conn:  # type: ignore[attr-defined]
            assert conn.execute("SHOW statement_timeout").fetchone() == {"statement_timeout": "200ms"}
            assert conn.execute("SHOW work_mem").fetchone() == {"work_mem": "7MB"}
            with pytest.raises(psycopg.errors.QueryCanceled):
                conn.execute("SELECT pg_sleep(2)")
        monkeypatch.setattr(expand, "BASIS", "SELECT NULL::bigint AS epoch FROM pg_sleep(2)")
        answer = c.get(f"{C}/chunks/1", headers=READER)
        assert (answer.status_code, answer.json()["error"]["code"], answer.json()["error"]["retryable"]) == (
            503,
            "dependency_unavailable",
            True,
        )


@needs_database
def test_a_read_sees_one_snapshot_while_the_active_run_retires_under_it(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = written(url)
    walk = expand.walk

    def retired(*args: Any) -> Any:  # between the walk and the nodes it shows
        with connect(url) as admin:
            admin.execute("UPDATE graph.growth_runs SET state = 'retired' WHERE growth_run = %s", (g.run,))
        return walk(*args)

    monkeypatch.setattr(expand, "walk", retired)
    k1 = ref("concept", g.k1)
    with client(url) as c:
        answer = c.get(f"{C}/subgraph", params={"seeds": [k1]}, headers=READER)
        assert answer.status_code == 200 and k1 in refs(answer.json()), answer.text
        assert c.get(f"{C}/nodes/{k1}", headers=READER).status_code == 404  # the next read sees the change


# The reference corpus.


@needs_database
def test_the_two_hop_expansion_equals_the_reference_s_reach_set_on_the_reference_corpus(url: str) -> None:
    """For the 200 seed sets of the reference capture: two hops over `MENTIONS` reach the chunks that share a bridging
    anchor with a seed (the prototype's `EntityGraph.neighbours`), and over `MENTIONS` and `CO_MENTIONED` the anchors
    of the seeds and those co-mentioned with them (`EntityGraph.expand` with two hops), from the reference's
    structural layer built from the fixture's form ordinals (`tools/parity/entities.py`)."""
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    cases = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))["cases"]
    reference_corpus(url, structural=ABSOLUTE)
    settle(url)
    held = [{mention[0] for mention in chunk} for chunk in recorded["chunks"]]
    degree = Counter(form for forms in held for form in forms)
    anchors = [{f for f in forms if 2 <= degree[f] <= ABSOLUTE["max_degree"]} for forms in held]
    holders: dict[int, set[int]] = defaultdict(set)
    links: dict[int, set[int]] = defaultdict(set)
    for row, forms in enumerate(anchors):
        for form in forms:
            holders[form].add(row)
        linked = {f for f in forms if degree[f] <= ABSOLUTE["link_degree"]}
        for form in linked:
            links[form] |= linked - {form}
    ordinal = {mentions.placeholder(n): n for n in range(recorded["forms"])}
    form = {entity: ordinal[key] for entity, key in rows(url, "SELECT entity_id, canonical_key FROM entity.entities")}
    chunk = [number for (number,) in rows(url, IN_ORDER)]
    with client(url, max_nodes=10_000, max_edges=100_000) as c:
        for case in cases:
            seeds = [("seeds", ref("chunk", chunk[row])) for row in case["seeds"]]
            for relations in (["MENTIONS"], ["MENTIONS", "CO_MENTIONED"]):
                params = [*seeds, ("hops", 2), *(("relations", r) for r in relations)]
                answer = c.get(f"{C}/subgraph", params=params, headers=READER).json()
                at = set().union(*(anchors[row] for row in case["seeds"]))
                reached = set(case["seeds"]).union(*(holders[f] for f in at))
                assert not answer["truncated"]
                assert {n["node_ref"] for n in answer["nodes"] if n["type"] == "chunk"} == {
                    ref("chunk", chunk[row]) for row in reached
                }
                entities = {form[int(n["node_ref"].split(":")[1])] for n in answer["nodes"] if n["type"] == "entity"}
                assert entities == (at if relations == ["MENTIONS"] else at.union(*(links[f] for f in at)))
