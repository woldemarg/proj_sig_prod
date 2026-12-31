"""The navigation tests' corpus and runs (07; plans WP4.5, WP9.2, WP9.3): a small graph written into the contracts'
tables, analytics runs planted as analytics writes them, a run's layout built by a navigation worker, and a client of
the API as `navigation_reader`."""

import uuid
from types import SimpleNamespace
from typing import Any

import psycopg
from contracts import validate
from fastapi.testclient import TestClient
from ig_analytics.run import PER_RUN
from ig_common.profiles import register
from ig_common.worker import Worker
from ig_navigation import api, layout
from ingestiontest import EMBEDDING, add
from pgtest import connect, role_url, rows
from pipelinetest import PROFILE, bind, enqueue
from psycopg.rows import tuple_row

C = "/v1/corpora/c"
BATCH = """
INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired, documents)
VALUES ('c', %s, 'sealed', now(), 0, 0, 0)
"""
EPOCH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)
VALUES ('c', %s, 'batch', %s, %s, '{}', '{}')
"""
MEMBERSHIP = (
    "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
    " VALUES ('c', %s, %s, 1, %s, 1)"
)
JOBS = "SELECT job_id::text, status, result, error FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
PASSPORT = """
INSERT INTO description.passports (corpus_id, node_ref, top_terms, top_entities, medoid_chunks, member_count,
    members_sketch, basis, passport_profile, updated_at)
VALUES ('c', %s, '[{"term": "t", "weight": 1.0}]', '[]', '[]', 1, '{}', '{"epoch": 1}', 'passport:x', now())
"""
SUMMARY = """
INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile, updated_at)
VALUES ('c', %s, 'fresh', 'A title', 'A text.', '[]', %s, now())
"""


def client(
    url: str, max_nodes: int = 50, max_edges: int = 50, timeout: float = 5.0, max_chars: int = 20000
) -> TestClient:
    reader = role_url(url, "navigation_reader")
    return TestClient(api.create(reader, max_nodes, max_edges, timeout, max_chars=max_chars))


def written(url: str) -> SimpleNamespace:
    """Corpus `c` with a small graph in the contracts' tables. Chunks a0 to a2 of document `a` (their ids descend with
    the ordinal) and b0, b1 of `b`, b1 retired; one chunk not sealed, one of corpus `d`. On the active run, concepts k1
    and k2 (active), k3 (dormant), k4 (merged into k1) and k5 (split into k2 and k3), their successors in
    `concept_redirects`; a concept of a retired run. Entities ada and bo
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
        k4, k5 = one(concept, run, 3, 0, "merged", None), one(concept, run, 4, 0, "split", None)
        gone = one(concept, retired_run, 0, 1, "active", None)
        admin.cursor().executemany(
            "INSERT INTO graph.concept_redirects VALUES (%s, %s, %s, 1)",
            [(k4, k1, "merge"), (k5, k3, "split"), (k5, k2, "split")],
        )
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
            "INSERT INTO graph.entity_nodes (entity_id, corpus_id, mention_degree, name_degree, any_degree,"
            " anchor_status, name_status, status) VALUES (%s, 'c', %s, %s, %s, %s, %s, %s)",
            [
                (ada, 2, 2, 3, "bridging", "bridging", "active"),
                (bo, 3, 1, 3, "bridging", "singleton", "active"),
                (cy, 1, 0, 1, "singleton", "singleton", "active"),
                (hub, 4, 0, 4, "hub", "singleton", "active"),
                (old, 0, 0, 0, "singleton", "singleton", "merged"),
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


def planted(url: str, epoch: int, tree: dict[str, dict[str, list[int]]]) -> tuple[str, dict[str, int]]:
    """A succeeded run of corpus `c` on `epoch` as analytics writes it, its communities minted: level-2 communities by
    name, each with its level-1 ones and their concepts; `memberships` sums the concepts' member counts. The run's id,
    and each name's community."""
    run_id, ids = str(uuid.uuid4()), {}
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status,"
            " finished_at) VALUES (%s, gen_random_uuid(), 'c', 'analytics:x', %s, 'succeeded', now())",
            (run_id, epoch),
        )

        def minted(name: str, level: int, parent: str | None, concepts: list[int]) -> None:
            [(ids[name],)] = admin.execute(
                "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
                " VALUES ('c', %s, 'active', %s, %s) RETURNING community_id",
                (level, run_id, run_id),
            ).fetchall()
            row = (run_id, ids[name], level, parent and ids[parent], len(concepts))
            [(memberships,)] = admin.execute(
                "SELECT coalesce(sum(member_count), 0) FROM graph.concepts WHERE concept_id = ANY(%s)", (concepts,)
            ).fetchall()
            admin.execute("INSERT INTO analytics.run_communities VALUES (%s, %s, %s, %s, %s, %s)", (*row, memberships))

        for top, middles in tree.items():
            minted(top, 2, None, [c for concepts in middles.values() for c in concepts])
            for middle, concepts in middles.items():
                minted(middle, 1, top, concepts)
                for concept in concepts:
                    admin.execute(
                        "INSERT INTO analytics.community_members VALUES (%s, %s, %s)", (run_id, concept, ids[middle])
                    )
    return run_id, ids


def pruned(url: str, run_id: str) -> None:
    """What analytics' write does to a run it no longer keeps (05 §5): its row stays, its per-run rows go."""
    with connect(url) as admin:
        for table in PER_RUN:
            admin.execute(f"DELETE FROM analytics.{table} WHERE run_id = %s", (run_id,))


def built(url: str, profile: str, run_id: str, epoch: int) -> tuple[str, Any, Any]:
    """The run's layout job, enqueued as the coordinator does after its community passports, and run once by a
    navigation worker that validates its jobs and events; the job's status, result and error."""
    job = {
        "job_type": layout.JOB,
        "corpus_id": "c",
        "scope": {"kind": "run", "id": run_id},
        "profile_id": profile,
        "ordering_key": None,
        "sequence": None,
        "input": {"run_id": run_id, "based_on_epoch": epoch},
        "correlation_id": str(uuid.uuid4()),
        "causation_id": str(uuid.uuid4()),
    }
    with connect(url, "coordinator") as conn:
        [job_id] = enqueue(conn, job)
    with connect(url) as admin:  # a retry's back-off over
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    with Worker(role_url(url, "navigation"), "navigation", {layout.JOB: layout.build_layout}, validate=validate) as w:
        assert w.run_once()
    [(status, result, error)] = [(s, r, e) for i, s, r, e in rows(url, JOBS, layout.JOB) if i == job_id]
    return status, result, error


def corpus(url: str, serve: bool = True) -> SimpleNamespace:
    """Corpus `c` of `written` on three epochs, a `passport` and a `summary` profile bound, the `packed` layout profile
    registered; run `r1` planted on epoch 1 with level-2 communities t1 (m1: k1, k2; m2: k3 and `gone`, a concept that
    the active growth run no longer holds, as after a `regrow`) and t2 (m3: k5), its supergraph and community edges
    and its health report (one marker without a value); a passport of k1 and of m1, and m1's summary; `r1` laid out
    and served unless `serve` is false."""
    g = written(url)
    with connect(url) as admin:
        for n in (1, 2, 3):
            admin.execute(BATCH, (n,))
            admin.execute(EPOCH, (n, n, g.run))
    bound = bind(url, passport={}, summary={})
    with connect(url, "navigation") as conn:
        [packed] = register(conn, "ig_navigation")
    r1, ids = planted(url, 1, {"t1": {"m1": [g.k1, g.k2], "m2": [g.k3, g.gone]}, "t2": {"m3": [g.k5]}})
    with connect(url) as admin:
        admin.cursor().executemany(
            "INSERT INTO analytics.supergraph_edges VALUES (%s, %s, %s, %s, %s, 0)",
            [(r1, g.k1, g.k2, 0.6, 0.6), (r1, g.k2, g.k3, 0.3, 0.3)],
        )
        admin.cursor().executemany(
            "INSERT INTO analytics.community_edges VALUES (%s, %s, %s, %s, %s)",
            [
                (r1, 1, ids["m1"], ids["m2"], 0.3),
                (r1, 1, ids["m2"], ids["m3"], 0.2),
                (r1, 2, ids["t1"], ids["t2"], 0.1),
            ],
        )
        admin.cursor().executemany(
            "INSERT INTO analytics.health_reports VALUES (%s, %s, %s, %s)",
            [(r1, "supergraph", "modularity", None), (r1, "structural", "clustering", 0.49), (r1, "latent", "n", 5)],
        )
        admin.execute(PASSPORT, (ref("concept", g.k1),))
        admin.execute(PASSPORT, (ref("community", ids["m1"]),))
        admin.execute(SUMMARY, (ref("community", ids["m1"]), bound["summary"]))
    if serve:
        assert built(url, packed, r1, 1)[0] == "succeeded"
    return SimpleNamespace(**vars(g), **ids, r1=r1, packed=packed, summary=bound["summary"])


def shared(url: str) -> SimpleNamespace:
    """`corpus` with document `b` in k1 (b0 0.6) and k3 (b0 0.3, tied with a1 0.3), and a1 in k2 (0.85); heavier
    memberships that do not count: b's retired b1 and document `u`'s unsealed chunk in k1, and a2 in `gone`, of the
    retired growth run (in m2). Current weights: k1 a 1.9 (a0 0.9), b 0.6; k2 a 1.25 (a1 0.85); k3 a 0.3, b 0.3;
    m1 (k1, k2) a 3.15, b 0.6, its heaviest chunk of `a` a1 by its sum 1.35 (a0's single 0.9 is larger); t1 (m1; m2)
    a 3.45, b 0.9; each document's own weights a 3.45, b 0.9."""
    m = corpus(url)
    with connect(url) as admin:
        admin.cursor().executemany(
            MEMBERSHIP,
            [(m.b0, m.k1, 0.6), (m.b0, m.k3, 0.3), (m.a1, m.k3, 0.3), (m.a1, m.k2, 0.85)]
            + [(m.b1, m.k1, 5.0), (m.unsealed, m.k1, 5.0), (m.a2, m.gone, 9.0)],
        )
        ids = dict(admin.execute("SELECT external_id, document_id FROM ingestion.documents").fetchall())
    return SimpleNamespace(**vars(m), doc_a=ids["a"], doc_b=ids["b"])


def topic(admin: psycopg.Connection, run: int, ordinal: int, held: dict[int, float]) -> int:
    """An active topic of the growth run `run`, in no community: it holds each chunk of `held` by its weight."""
    [(concept,)] = admin.execute(
        "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,"
        " updated_batch_seq, status) VALUES ('c', %s, %s, '[1,0,0,0]', %s, 1, 2, 'active') RETURNING concept_id",
        (run, ordinal, len(held)),
    ).fetchall()
    admin.cursor().executemany(MEMBERSHIP, [(chunk, concept, weight) for chunk, weight in held.items()])
    return int(concept)


def continued(url: str, run: str, epoch: int) -> str:
    """A succeeded run on `epoch` that continues every community of `run` as it was, as analytics writes it: its rows
    and a continuation event each, `run` superseded. Its id."""
    new = str(uuid.uuid4())
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status,"
            " finished_at) VALUES (%s, gen_random_uuid(), 'c', 'analytics:x', %s, 'succeeded', now())",
            (new, epoch),
        )
        admin.execute(
            "INSERT INTO analytics.run_communities SELECT %s, community_id, level, parent_id, size, memberships"
            " FROM analytics.run_communities WHERE run_id = %s",
            (new, run),
        )
        admin.execute(
            "INSERT INTO analytics.community_members SELECT %s, concept_id, community_id"
            " FROM analytics.community_members WHERE run_id = %s",
            (new, run),
        )
        admin.execute(
            "INSERT INTO analytics.lineage SELECT %s, row_number() OVER (ORDER BY community_id), level,"
            " 'continuation', ARRAY[community_id], ARRAY[community_id], 1 FROM analytics.run_communities"
            " WHERE run_id = %s",
            (new, run),
        )
        admin.execute("UPDATE analytics.communities SET last_run = %s WHERE last_run = %s", (new, run))
        admin.execute("UPDATE analytics.runs SET status = 'superseded' WHERE run_id = %s", (run,))
    return new


def explained(conn: psycopg.Connection, statement: str, params: dict[str, Any], form: str = "TEXT") -> Any:
    """The statement's plan as the service makes it, without its parameters' values (07 §6.1)."""
    numbered = {  # a whole number with its type, which the driver sends
        name: f"${at}::bigint" if type(value) is int else f"${at}" for at, (name, value) in enumerate(params.items(), 1)
    }
    query = f"EXPLAIN (GENERIC_PLAN, FORMAT {form}) " + statement % numbered
    lines = [line for (line,) in conn.cursor(row_factory=tuple_row).execute(query)]
    return lines[0] if form == "JSON" else "\n".join(lines)


def planned(url: str, statements: list[tuple[str, str, dict[str, Any]]]) -> list[str]:
    """Each named statement's plan as `navigation_reader`, asserted to read no table whole: no sequential scan, and
    a condition on the key of every index scan but the active growth runs', which holds one row a corpus."""
    plans = []
    with connect(url, "navigation_reader") as conn:
        conn.execute("SET enable_seqscan = off")  # a scan that no index can serve remains a sequential scan
        for name, statement, params in statements:
            plan = explained(conn, statement, params)
            assert "Seq Scan" not in plan, (name, plan)
            lines = plan.splitlines()  # and no index is read whole: each index scan has a condition on its key
            for at, line in enumerate(lines):
                whole = "Index Scan using" in line and "growth_runs_one_active" not in line
                assert not whole or "Index Cond" in "".join(lines[at + 1 : at + 2]), (name, plan)
            plans.append(plan)
    return plans
