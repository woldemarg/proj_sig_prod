"""`navigation.build_layout` (07 §5, §7.1, §7.2; plan WP9.2, decisions 15 and 16; PL-60, PL-78, PL-79). On runs planted
as analytics writes them: a run's map is the packing of its communities and concepts, written with the layout `ready`,
`served` switched and `navigation.layout.built.v1` in one transaction; a layout that finishes after a run of a newer
epoch is served does not take the map back; a failed build leaves the served layout and its own `failed`, and its
retry builds; a build deletes the layouts of runs analytics has pruned, but the served one; a run without communities,
and a layout already `ready`, complete without work; `/metrics` gives the served layout's build time."""

import uuid
from typing import Any

import pytest
from contracts import validate
from fastapi.testclient import TestClient
from ig_common.profiles import register
from ig_common.worker import Worker
from ig_navigation import api, layout
from ig_navigation.layout import Node
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import PROFILE, enqueue, logged_events
from psycopg.types.json import Jsonb

pytestmark = needs_database
JOBS = "SELECT job_id::text, status, result, error FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
LAYOUTS = "SELECT run_id::text, status, metrics FROM navigation.layouts ORDER BY built_at NULLS LAST, run_id"
CIRCLES = """
SELECT node_ref, level, parent_ref, x, y, r FROM navigation.layout_nodes WHERE run_id = %s ORDER BY x, y, node_ref
"""
SERVED = "SELECT run_id::text, layout_profile FROM navigation.served WHERE corpus_id = 'c'"
COUNTS = {11: 5, 12: 1, 13: 0, 14: 3, 15: 8, 16: 2}  # concepts' member counts; 13 counts 1, 17 is in no active run
TREE = {"t1": {"m1": [11, 12], "m2": [14], "m4": [13]}, "t2": {"m3": [15, 16, 17]}}  # m4's `memberships` is 0


@pytest.fixture
def profile(url: str) -> str:
    """Corpus `c`'s concepts on its active growth run, and the `packed` layout profile registered as navigation; its
    id."""
    with connect(url) as admin:
        [(run,)] = admin.execute(
            "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)"
            " VALUES ('c', %s, 'embedding:x', 'active') RETURNING growth_run",
            (PROFILE,),
        ).fetchall()
        for epoch in range(1, 6):
            admin.execute(
                "INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)"
                " VALUES ('c', %s, 'batch', %s, %s, '{}', '{}')",
                (epoch, epoch, run),
            )
        for ordinal, (concept, count) in enumerate(COUNTS.items()):
            admin.execute(
                "INSERT INTO graph.concepts (concept_id, corpus_id, growth_run, run_ordinal, centroid, member_count,"
                " created_batch_seq, updated_batch_seq) OVERRIDING SYSTEM VALUE VALUES (%s, 'c', %s, %s, '[1,0]', %s,"
                " 1, 1)",
                (concept, run, ordinal, count),
            )
    with connect(url, "navigation") as conn:
        [packed] = register(conn, "ig_navigation")
    return packed


def planted(url: str, epoch: int, tree: dict[str, dict[str, list[int]]] = TREE) -> tuple[str, dict[str, int]]:
    """A succeeded run on `epoch` as analytics writes it, its communities minted: level-2 communities by name, each
    with its level-1 ones and their concepts; `memberships` sums the concepts' member counts. The run's id, and each
    name's community."""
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
            memberships = sum(COUNTS.get(concept, 0) for concept in concepts)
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
        admin.execute("DELETE FROM analytics.community_members WHERE run_id = %s", (run_id,))
        admin.execute("DELETE FROM analytics.run_communities WHERE run_id = %s", (run_id,))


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


def expected(ids: dict[str, int], tree: dict[str, dict[str, list[int]]] = TREE) -> list[tuple[Any, ...]]:
    """The run's rows by the packing on the areas the build reads: `memberships`, a concept's member count, at least
    1."""
    nodes: dict[str | None, list[Node]] = {}
    for top, middles in tree.items():
        concepts = [c for held in middles.values() for c in held]
        nodes.setdefault(None, []).append(
            Node(f"community:{ids[top]}", ids[top], 2, sum(COUNTS.get(c, 0) for c in concepts))
        )
        for middle, held in middles.items():
            area = max(1, sum(COUNTS.get(c, 0) for c in held))
            nodes.setdefault(f"community:{ids[top]}", []).append(Node(f"community:{ids[middle]}", ids[middle], 1, area))
            for c in held:
                nodes.setdefault(f"community:{ids[middle]}", []).append(
                    Node(f"concept:{c}", c, 0, max(1, COUNTS.get(c, 1)))
                )
    return sorted(layout.laid(nodes), key=lambda row: (row[3], row[4], row[0]))


def test_a_run_is_laid_out_and_served_with_its_event_in_one_transaction(url: str, profile: str) -> None:
    run_id, ids = planted(url, 1)
    status, result, _ = built(url, profile, run_id, 1)
    assert result == {"run_id": run_id, "levels": 3, "nodes": 13, "layout_profile": profile}
    assert status == "succeeded" and rows(url, SERVED) == [(run_id, profile)]
    assert rows(url, CIRCLES, run_id) == expected(ids)  # 13 and m4 count 1, and 17, outside the growth run, too
    [(_, state, metrics)] = rows(url, LAYOUTS)
    assert state == "ready" and (metrics["nodes"], metrics["epoch"]) == (13, 5) and metrics["seconds"] >= 0
    [event] = [e for e in logged_events(url) if e["event_type"] == layout.BUILT]
    assert (event["subject"], event["payload"], event["producer"]) == (f"run:{run_id}", result, "navigation")


def test_a_layout_of_an_older_run_never_takes_the_map_back(url: str, profile: str) -> None:
    older, _ = planted(url, 1)
    newer, _ = planted(url, 2)
    assert built(url, profile, newer, 2)[0] == built(url, profile, older, 1)[0] == "succeeded"  # out of order
    assert rows(url, SERVED) == [(newer, profile)]
    assert {status for _, status, _ in rows(url, LAYOUTS)} == {"ready"}
    again, _ = planted(url, 3)
    assert built(url, profile, again, 3)[0] == "succeeded" and rows(url, SERVED) == [(again, profile)]
    with connect(
        url, "navigation"
    ) as conn:  # a layout profile bound later: the run's epoch is no newer, so it switches
        [(other,)] = conn.execute(
            "SELECT pipeline.register_profile('layout', 'other', %s)", (Jsonb({"algorithm": "packed"}),)
        ).fetchall()
    assert built(url, other, again, 3)[0] == "succeeded" and rows(url, SERVED) == [(again, other)]


def test_a_failed_build_leaves_the_served_layout_and_its_retry_builds(
    url: str, profile: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served, _ = planted(url, 1)
    assert built(url, profile, served, 1)[0] == "succeeded"
    failing, ids = planted(url, 2)
    seen: list[tuple[Any, ...]] = []

    def failed(radii: list[float]) -> None:
        seen.extend(rows(url, "SELECT status FROM navigation.layouts WHERE run_id = %s", failing))
        raise ZeroDivisionError

    with monkeypatch.context() as patch:
        patch.setattr(layout, "pack", failed)
        status, _, error = built(url, profile, failing, 2)
    assert seen == [("building",)]  # while it is packed
    assert (status, error["code"], error["retryable"]) == ("queued", "internal_error", True)
    assert rows(url, SERVED) == [(served, profile)] and rows(url, CIRCLES, failing) == []
    assert dict((run, state) for run, state, _ in rows(url, LAYOUTS)) == {served: "ready", failing: "failed"}
    assert built(url, profile, failing, 2)[0] == "succeeded"  # the retry, the same job
    assert rows(url, SERVED) == [(failing, profile)] and rows(url, CIRCLES, failing) == expected(ids)


def test_a_build_deletes_the_layouts_of_pruned_runs_but_the_served_one(url: str, profile: str) -> None:
    first, _ = planted(url, 2)
    failed, _ = planted(url, 3)
    kept, _ = planted(url, 4)
    assert built(url, profile, first, 2)[0] == "succeeded"
    with connect(url) as admin:
        admin.execute("INSERT INTO navigation.layouts VALUES ('c', %s, %s, 'failed', NULL, NULL)", (failed, profile))
        elsewhere = str(
            uuid.uuid4()
        )  # another corpus's layout of a run without communities: not this build's to delete
        admin.execute("INSERT INTO navigation.layouts VALUES ('d', %s, %s, 'ready', now(), '{}')", (elsewhere, profile))
    assert built(url, profile, kept, 4)[0] == "succeeded"  # served now; the others stay, as their runs are kept
    assert {run for run, _, _ in rows(url, LAYOUTS)} == {first, failed, kept, elsewhere}
    for run_id in (first, failed, kept):
        pruned(url, run_id)
    older, _ = planted(url, 1)
    assert built(url, profile, older, 1)[0] == "succeeded"  # switches nothing; the served run is pruned, yet kept
    assert {run for run, _, _ in rows(url, LAYOUTS)} == {kept, older, elsewhere} and rows(url, SERVED) == [
        (kept, profile)
    ]
    assert rows(url, "SELECT count(*) FROM navigation.layout_nodes WHERE run_id = %s", first) == [(0,)]  # its circles
    newest, _ = planted(url, 5)
    assert built(url, profile, newest, 5)[0] == "succeeded"
    assert {run for run, _, _ in rows(url, LAYOUTS)} == {older, newest, elsewhere} and rows(url, SERVED) == [
        (newest, profile)
    ]


def test_a_build_whose_run_is_pruned_meanwhile_leaves_its_layout_to_the_next(
    url: str, profile: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served, _ = planted(url, 2)
    late, _ = planted(url, 1)
    assert built(url, profile, served, 2)[0] == "succeeded"
    original = layout.pack

    def pruning(radii: list[float]) -> list[tuple[float, float]]:  # analytics prunes the run while it is packed
        pruned(url, late)
        return original(radii)

    with monkeypatch.context() as patch:
        patch.setattr(layout, "pack", pruning)
        status, result, _ = built(url, profile, late, 1)
    assert (status, result["nodes"]) == ("succeeded", 13) and rows(url, SERVED) == [(served, profile)]
    assert rows(url, "SELECT count(*) FROM navigation.layout_nodes WHERE run_id = %s", late) == [(13,)]  # as it says
    newest, _ = planted(url, 3)
    assert built(url, profile, newest, 3)[0] == "succeeded"
    assert {run for run, _, _ in rows(url, LAYOUTS)} == {served, newest}  # the next build deletes it


def test_a_run_without_communities_and_a_layout_already_ready_complete_without_work(url: str, profile: str) -> None:
    gone, _ = planted(url, 1)
    pruned(url, gone)
    assert built(url, profile, gone, 1)[:2] == ("succeeded", None)
    assert built(url, profile, str(uuid.uuid4()), 1)[:2] == ("succeeded", None)  # a run analytics never wrote
    elsewhere, _ = planted(url, 3)
    with connect(url) as admin:  # a run of another corpus
        admin.execute("UPDATE analytics.runs SET corpus_id = 'd' WHERE run_id = %s", (elsewhere,))
        admin.execute("UPDATE analytics.communities SET corpus_id = 'd' WHERE born_run = %s", (elsewhere,))
    assert built(url, profile, elsewhere, 3)[:2] == ("succeeded", None)
    ready, _ = planted(url, 2)
    with connect(url) as admin:  # as a job of another key, a campaign's, would have left it
        admin.execute("INSERT INTO navigation.layouts VALUES ('c', %s, %s, 'ready', now(), '{}')", (ready, profile))
    assert built(url, profile, ready, 2)[:2] == ("succeeded", None)
    assert rows(url, LAYOUTS) == [(ready, "ready", {})] and rows(url, SERVED) == []
    assert [e for e in logged_events(url) if e["event_type"] == layout.BUILT] == []


def test_metrics_give_the_served_layouts_build_time(url: str, profile: str) -> None:
    with TestClient(api.create(role_url(url, "navigation_reader"), 1, 1, 1.0)) as client:
        assert "ig_navigation_layout" not in client.get("/metrics").text
        run_id, _ = planted(url, 2)
        older, _ = planted(url, 1)
        assert built(url, profile, run_id, 2)[0] == built(url, profile, older, 1)[0] == "succeeded"
        [(metrics,)] = rows(url, "SELECT metrics FROM navigation.layouts WHERE run_id = %s", run_id)
        lines = [line for line in client.get("/metrics").text.splitlines() if "{" in line]
    assert sorted(lines) == [  # the served layout's only
        'ig_navigation_layout_epoch{corpus_id="c"} 5',
        'ig_navigation_layout_nodes{corpus_id="c"} 13',
        f'ig_navigation_layout_seconds{{corpus_id="c"}} {metrics["seconds"]}',
    ]
    with connect(url) as admin:  # a layout of a corpus without an epoch: its epoch is no sample
        admin.execute(
            "UPDATE navigation.layouts SET metrics = metrics || jsonb_build_object('epoch', NULL) WHERE run_id = %s",
            (run_id,),
        )
    with TestClient(api.create(role_url(url, "navigation_reader"), 1, 1, 1.0)) as client:
        text = client.get("/metrics").text
    assert "ig_navigation_layout_epoch" not in text and "None" not in text
    assert sorted(line for line in text.splitlines() if "{" in line) == sorted(lines)[1:]
