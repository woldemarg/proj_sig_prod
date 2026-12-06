"""`graph.publish_epoch` on a migrated database (04 §7.5, §7.8) while no structural profile is bound: the latent layer's
event alone triggers a batch's epoch. An epoch records the counters and the threshold that the growth log holds for its
batch, and files the changes of its batches only; it is published once, atomically, under its corpus's lock. The
scheduler queues the jobs, and graph workers that validate their jobs and events run them."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from contracts import validate
from ig_common.worker import Task, Worker
from ig_coordinator import scheduler
from ig_graph import epochs, latent
from pgtest import connect, needs_database, role_url
from pipelinetest import enqueue, job, logged_events, until
from test_grow_latent import ROWS, around, rows, sealed, write
from test_worker import Crash, cancel, reclaim

pytestmark = needs_database
EIGHT = [*ROWS, *(around(centre, seed) for centre, seed in ((0, 11), (1, 12), (2, 13), (0, 14)))]
EPOCHS = """
SELECT epoch, cause, through_batch_seq, growth_run, structural_profile, counts, thresholds FROM graph_api.epochs_v1
ORDER BY epoch
"""
FILED = "SELECT epoch, node_ref, change FROM graph_api.epoch_changes_v1 ORDER BY 1, 2"
WAITING = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND wait_event = 'advisory'"
PENDING = "SELECT batch_seq, node_ref, change FROM graph.pending_changes ORDER BY 1, 2"
NOW = """
SELECT (SELECT count(*) FROM graph.concepts), (SELECT count(*) FROM graph.chunk_concepts),
       (SELECT count(*) FROM graph.concept_related),
       (SELECT threshold FROM graph.growth_log ORDER BY batch_seq DESC LIMIT 1)
"""
REQUEUE = "UPDATE pipeline.jobs SET status = 'queued', available_at = now(), result = NULL WHERE job_type = %s"
Batch = tuple[dict[str, int], dict[str, float | None], list[tuple[str, str]]]


def run(url: str, job_type: str) -> bool:
    """One job of this type, if one is claimable, by a graph worker that validates its jobs and events."""
    handler = {latent.JOB: latent.grow, epochs.JOB: epochs.publish}[job_type]
    with Worker(role_url(url, "graph"), "graph", {job_type: handler}, validate=validate) as worker:
        return worker.run_once()


def schedule(url: str) -> None:
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")


def grown(url: str, seq: int) -> Batch:
    """Batch `seq` of `EIGHT` sealed and grown: the run's counters and threshold then, and the batch's changes."""
    write(url, (f"d{seq}", EIGHT[seq - 1]))
    assert (sealed(url), run(url, latent.JOB)) == (seq, True)
    [(concepts, memberships, related, threshold)] = rows(url, NOW)
    counts = {"concepts": concepts, "memberships": memberships, "related_to_edges": related}
    return counts, {"assign_threshold": threshold}, [(n, c) for s, n, c in rows(url, PENDING) if s == seq]


def published(url: str) -> list[tuple[str, dict[str, Any]]]:
    return [(e["subject"], e["payload"]) for e in logged_events(url) if e["event_type"] == epochs.PUBLISHED]


def jobs(url: str) -> list[tuple[str, int, str | None]]:
    query = "SELECT status, attempt, error->>'code' FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
    return rows(url, query, epochs.JOB)


def publication(seq: int, growth: str) -> dict[str, Any]:
    """The job the scheduler queues for batch `seq`'s epoch."""
    fields = {"job_type": epochs.JOB, "profile_id": growth, "input": {"through_batch_seq": seq, "cause": "batch"}}
    return job(seq, key=f"{epochs.JOB}|c") | fields


def test_each_batch_the_latent_layer_grows_is_published_as_the_next_epoch_with_its_counters_threshold_and_changes(
    url: str, growth: str
) -> None:
    expected, filed, payloads = [], [], []
    for seq in range(1, 9):
        counts, thresholds, changes = grown(url, seq)
        schedule(url)
        assert run(url, epochs.JOB)
        expected.append((seq, "batch", seq, 1, None, counts, thresholds))
        filed += [(seq, *change) for change in changes]
        payload = {"epoch": seq, "cause": "batch", "through_batch_seq": seq, "growth_run": 1, "counts": counts}
        payloads.append((f"epoch:{seq}", payload | {"changed_concepts": len(changes), "changed_entities": 0}))
    assert {t["assign_threshold"] is None for *_, t in expected} == {True, False}, "premise: a cold start, then not"
    assert rows(url, EPOCHS) == expected
    assert rows(url, FILED) == filed
    assert rows(url, PENDING) == []
    assert published(url) == payloads
    assert jobs(url) == [("succeeded", 1, None)] * 8


def test_a_batch_grown_before_the_epoch_of_the_batch_before_it_is_published_stays_out_of_that_epoch(
    url: str, growth: str
) -> None:
    first = grown(url, 1)
    second = grown(url, 2)  # its sealing pass queued epoch 1, which has not run
    assert first[0] != second[0] and second[2], "premise: batch 2 changes the counters and some concepts"
    schedule(url)
    assert (run(url, epochs.JOB), run(url, epochs.JOB)) == (True, True)
    assert rows(url, EPOCHS) == [(1, "batch", 1, 1, None, *first[:2]), (2, "batch", 2, 1, None, *second[:2])]
    assert rows(url, FILED) == [(1, *change) for change in first[2]] + [(2, *change) for change in second[2]]


ORDER = ("merged", "split", "created", "status_changed", "members_changed")
PRECEDENCE = {  # a node's rows over two batches, and the one change its epoch files (04 §7.5 step 3)
    "entity:1": (("created", "merged"), "merged"),
    "entity:2": (("split", "members_changed"), "split"),
    "entity:3": (("created", "split"), "split"),
    "entity:4": (("members_changed", "created"), "created"),
    "entity:5": (("status_changed", "created"), "created"),
    "entity:6": (("status_changed", "members_changed"), "status_changed"),
    "entity:7": (("members_changed", "members_changed"), "members_changed"),
}


def test_an_epoch_over_two_batches_files_one_change_a_node_by_precedence_and_leaves_a_later_batchs_changes(
    url: str, growth: str
) -> None:
    first, second = grown(url, 1), grown(url, 2)
    with connect(url) as admin:
        [(epoch_1,)] = admin.execute("SELECT job_id FROM pipeline.jobs WHERE job_type = %s", (epochs.JOB,)).fetchall()
        cancel(admin, epoch_1)  # taken off its key by an operator: the next epoch files batches 1 and 2
        insert = "INSERT INTO graph.pending_changes VALUES ('c', %s, %s, %s)"
        for node, (changes, _) in PRECEDENCE.items():
            for seq, change in enumerate(changes, start=1):
                admin.execute(insert, (seq, node, change))
        admin.execute(insert, (3, "entity:8", "created"))  # a later batch's, as a structural layer ahead would file
    schedule(url)
    assert run(url, epochs.JOB)
    assert rows(url, EPOCHS) == [(1, "batch", 2, 1, None, *second[:2])]
    assert dict(first[2]).keys() & dict(second[2]).keys(), "premise: a concept changes in both batches"
    concepts: dict[str, str] = {}
    for node, change in [*first[2], *second[2]]:
        concepts[node] = min(concepts.get(node, change), change, key=ORDER.index)
    expected = concepts | {node: filed for node, (_, filed) in PRECEDENCE.items()}
    filed = [row[1:] for row in rows(url, FILED)]
    assert (len(filed), dict(filed)) == (len(expected), expected)
    assert rows(url, PENDING) == [(3, "entity:8", "created")]
    payload = {"epoch": 1, "cause": "batch", "through_batch_seq": 2, "growth_run": 1, "counts": second[0]}
    payload |= {"changed_concepts": len(concepts), "changed_entities": len(PRECEDENCE)}
    assert published(url) == [("epoch:1", payload)]


def test_another_corpus_s_epochs_and_changes_are_its_own(url: str, growth: str) -> None:
    grown(url, 1)
    with connect(url) as admin:  # corpus `d`, three epochs on, with a change of its batch 1 pending
        insert = "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state) VALUES "
        [(other,)] = admin.execute(insert + "('d', %s, 'e', 'active') RETURNING growth_run", (growth,)).fetchall()
        insert = "INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)"
        admin.execute(insert + " VALUES ('d', 3, 'batch', 3, %s, '{}', '{}')", (other,))
        admin.execute("INSERT INTO graph.pending_changes VALUES ('d', 1, 'concept:1', 'created')")
    schedule(url)
    assert run(url, epochs.JOB)
    assert rows(url, "SELECT corpus_id, epoch FROM graph.epochs ORDER BY 1") == [("c", 1), ("d", 3)]
    assert rows(url, "SELECT corpus_id, batch_seq FROM graph.pending_changes") == [("d", 1)]


def test_a_publication_delivered_again_returns_its_epoch_and_files_no_change_that_arrived_since(
    url: str, growth: str
) -> None:
    grown(url, 1)
    schedule(url)
    assert run(url, epochs.JOB)
    before, events = (rows(url, EPOCHS), rows(url, FILED)), published(url)
    with connect(url) as admin:  # a consolidation files its changes under the applied batch, for its own epoch (04 §5)
        admin.execute("INSERT INTO graph.pending_changes VALUES ('c', 1, 'concept:1', 'members_changed')")
        admin.execute(REQUEUE, (epochs.JOB,))
    assert run(url, epochs.JOB)
    assert (rows(url, EPOCHS), rows(url, FILED)) == before
    assert rows(url, PENDING) == [(1, "concept:1", "members_changed")]
    assert published(url) == events
    query = "SELECT result FROM pipeline.jobs WHERE job_type = %s"
    assert (rows(url, query, epochs.JOB), jobs(url)) == ([(events[0][1],)], [("succeeded", 2, None)])


def test_a_crash_before_the_completion_leaves_no_epoch_and_the_retry_publishes_it(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts, thresholds, changes = grown(url, 1)
    schedule(url)

    def crashed(self: Task, events: Any) -> None:
        raise Crash

    with monkeypatch.context() as patched:
        patched.setattr(Task, "finish", crashed)
        with pytest.raises(Crash):
            run(url, epochs.JOB)
    assert (rows(url, EPOCHS), rows(url, FILED), published(url)) == ([], [], [])
    assert len(rows(url, PENDING)) == len(changes)
    with connect(url) as admin:
        [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs WHERE job_type = %s", (epochs.JOB,)).fetchall()
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert run(url, epochs.JOB)
    assert rows(url, EPOCHS) == [(1, "batch", 1, 1, None, counts, thresholds)]


def test_a_publication_waits_on_its_corpus_s_lock_and_one_whose_lease_was_taken_meanwhile_publishes_nothing(
    url: str, growth: str
) -> None:
    counts, thresholds, changes = grown(url, 1)
    schedule(url)
    with ThreadPoolExecutor(1) as pool, connect(url) as admin:
        with connect(url) as holder, holder.transaction():  # another publication of the corpus, as far as the lock goes
            holder.execute(epochs.LOCK, {"corpus": "c"})
            publishing = pool.submit(run, url, epochs.JOB)
            assert until(lambda: rows(url, WAITING) == [(1,)]) and not publishing.done()
            query = "SELECT job_id FROM pipeline.jobs WHERE job_type = %s"
            reclaim(admin, admin.execute(query, (epochs.JOB,)).fetchone()[0])  # its lease runs out while it waits
        assert publishing.result()
    assert (rows(url, EPOCHS), rows(url, FILED), published(url)) == ([], [], [])
    assert len(rows(url, PENDING)) == len(changes)
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert run(url, epochs.JOB)
    assert rows(url, EPOCHS) == [(1, "batch", 1, 1, None, counts, thresholds)]


@pytest.mark.parametrize(("case", "code"), [("a batch not grown", "conflict"), ("another cause", "invalid_request")])
def test_a_publication_the_corpus_cannot_take_fails_for_good_and_publishes_nothing(
    url: str, growth: str, case: str, code: str
) -> None:
    grown(url, 1)
    with connect(url, "coordinator") as conn:
        if case == "a batch not grown":  # epoch 1 taken off the key: epoch 2 reaches a run that applied batch 1 only
            first, _ = enqueue(conn, publication(1, growth), publication(2, growth))
            with connect(url) as admin:
                cancel(admin, first)
        else:  # a consolidation's or a rebuild's epoch: their key arrives with them (Stage 3)
            rebuilt = {"cause": "rebuild"}  # `through_batch_seq` may be left out (10 §5)
            other = {"job_type": epochs.JOB, "profile_id": growth, "input": rebuilt}
            enqueue(conn, job(1, key=None, kind="corpus", scope_id="c") | other)
    pending = rows(url, PENDING)
    assert run(url, epochs.JOB)
    assert jobs(url)[-1] == ("dead", 1, code)
    assert (rows(url, EPOCHS), rows(url, PENDING), published(url)) == ([], pending, [])
