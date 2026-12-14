"""The analytics tables and their read contracts (05 §5; 10 §8): every kept run's rows carry the run's corpus, a
community whose runs are all pruned still resolves once with its status (rule 5), and `concept_redirects_v1`
publishes the active growth run's redirects (PL-52). Rows are planted: the run's handler writes them from WP6.7."""

import uuid

import psycopg
import pytest
from pgtest import connect, needs_database, rows

pytestmark = needs_database


def run(conn: psycopg.Connection, epoch: int | None, status: str = "succeeded", corpus: str = "c") -> uuid.UUID:
    run_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status)"
        " VALUES (%s, %s, %s, 'p', %s, %s)",
        (run_id, uuid.uuid4(), corpus, epoch, status),
    )
    return run_id


def test_one_run_succeeds_per_basis_an_edge_has_a_positive_weight_and_levels_start_at_one(url: str) -> None:
    with connect(url, "analytics") as conn:
        first = run(conn, 1)
        for status in ("superseded", "failed", "running"):  # none of them is the succeeded run of that basis
            run(conn, 1, status)
        with pytest.raises(psycopg.errors.UniqueViolation):
            run(conn, 1)  # a repeat finds the run that succeeded (05 §5, §7.2 step 2)
        run(conn, None, "running")  # its export has not run yet
        with pytest.raises(psycopg.errors.CheckViolation):
            run(conn, None)  # a succeeded run names its epoch
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("INSERT INTO analytics.supergraph_edges VALUES (%s, 1, 2, 0, 0, 0)", (first,))
        community = "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
        conn.execute(community + " VALUES ('c', 3, 'active', %s, %s)", (first, first))  # not limited (A-5)
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(community + " VALUES ('c', 0, 'active', %s, %s)", (first, first))  # concepts are level 0


def test_communities_v1_has_a_row_per_kept_run_and_one_for_a_community_whose_runs_are_pruned(url: str) -> None:
    with connect(url, "analytics") as conn:
        first, second = run(conn, 1, "superseded"), run(conn, 2)
        conn.execute("INSERT INTO analytics.current_run (corpus_id, run_id) VALUES ('c', %s)", (second,))
        [(kept,), (gone,), (top,)] = conn.execute(
            "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
            " VALUES ('c', 1, 'active', %(a)s, %(b)s), ('c', 1, 'retired', %(a)s, %(a)s),"
            " ('c', 2, 'active', %(b)s, %(b)s)"
            " RETURNING community_id",
            {"a": first, "b": second},
        ).fetchall()
        conn.execute(
            "INSERT INTO analytics.run_communities (run_id, community_id, level, parent_id, size, memberships)"
            " VALUES (%(a)s, %(kept)s, 1, NULL, 2, 3), (%(a)s, %(gone)s, 1, NULL, 1, 1),"
            " (%(b)s, %(kept)s, 1, %(top)s, 2, 4), (%(b)s, %(top)s, 2, NULL, 2, 4)",
            {"a": first, "b": second, "kept": kept, "gone": gone, "top": top},
        )
        conn.execute("DELETE FROM analytics.run_communities WHERE run_id = %s", (first,))  # the first run pruned
    with connect(url, "navigation") as conn:
        communities = conn.execute("SELECT * FROM analytics_api.communities_v1 ORDER BY community_id").fetchall()
        runs = conn.execute("SELECT run_id, status, current FROM analytics_api.runs_v1 ORDER BY based_on_epoch")
        assert runs.fetchall() == [(first, "superseded", False), (second, "succeeded", True)]
    assert communities == [
        (second, kept, "c", 1, top, 2, 4, "active", first, second),
        (None, gone, "c", 1, None, None, None, "retired", first, first),
        (second, top, "c", 2, None, 2, 4, "active", second, second),
    ]


def test_every_per_run_contract_carries_its_run_and_the_run_s_corpus(url: str) -> None:
    with connect(url, "analytics") as conn:
        run_id = run(conn, 1)
        run(conn, 1, corpus="d")  # another corpus's run, with no rows
        [(community,)] = conn.execute(
            "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
            " VALUES ('c', 1, 'active', %(r)s, %(r)s) RETURNING community_id",
            {"r": run_id},
        ).fetchall()
        planted = {"r": run_id, "c": community}
        for statement in (
            "INSERT INTO analytics.supergraph_edges VALUES (%(r)s, 1, 2, 1.5, 1.0, 0.5)",
            "INSERT INTO analytics.community_members VALUES (%(r)s, 1, %(c)s)",
            "INSERT INTO analytics.community_edges VALUES (%(r)s, 1, %(c)s, %(c)s + 1, 2.0)",
            "INSERT INTO analytics.lineage VALUES (%(r)s, 0, 1, 'birth', '{}', ARRAY[%(c)s], NULL)",
            "INSERT INTO analytics.health_reports VALUES (%(r)s, 'structural', 'clustering', 0.49)",
        ):
            conn.execute(statement, planted)
    views = ("supergraph_edges_v1", "community_members_v1", "community_edges_v1", "lineage_v1", "health_reports_v1")
    for view in views:
        assert rows(url, f"SELECT run_id, corpus_id FROM analytics_api.{view}") == [(run_id, "c")], view


def test_concept_redirects_v1_publishes_the_active_growth_run_s_redirects_and_goes_with_their_concepts(
    url: str,
) -> None:
    with connect(url, "graph") as conn:
        concepts = {}
        for state in ("active", "building"):
            [(growth_run,)] = conn.execute(
                "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)"
                " VALUES ('c', 'g', 'e', %s) RETURNING growth_run",
                (state,),
            ).fetchall()
            concepts[state] = [
                row[0]
                for row in conn.execute(
                    "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count,"
                    " created_batch_seq, updated_batch_seq) VALUES ('c', %(g)s, 0, '[1,0]', 1, 1, 1),"
                    " ('c', %(g)s, 1, '[0,1]', 1, 1, 1) RETURNING concept_id",
                    {"g": growth_run},
                ).fetchall()
            ]
            conn.execute("INSERT INTO graph.concept_redirects VALUES (%s, %s, 'merge', 3)", concepts[state])
        [a, b] = concepts["active"]
        assert rows(url, "SELECT * FROM graph_api.concept_redirects_v1") == [(a, b, "c", "merge", 3)]
        conn.execute("DELETE FROM graph.concepts WHERE growth_run = %s", (growth_run,))  # a building run's reset
    assert rows(url, "SELECT from_concept_id FROM graph.concept_redirects") == [(a,)]
