"""`graph.publish_epoch` on a migrated database (04 §7.5, §7.8). While no structural profile is bound, the latent
layer's event alone triggers a batch's epoch; once one is, both layers' events do, in either order. An epoch records
the counters and the threshold that each layer's log holds for its batch, and files the changes of its batches only;
an epoch of another cause takes the lower marker and is published once per job, such as the epoch of a `restructure`
campaign's threshold sweep. Each is published once, atomically, under its corpus's lock. The scheduler queues the
jobs, and graph and entity workers that validate their jobs and events run them."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import psycopg
import pytest
from entitytest import bound, settle
from graphtest import ABSOLUTE, EPOCHS, REQUEUE, ROWS, around, jobs, run, schedule, sealed, started, write
from ig_common.worker import Task
from ig_graph import epochs
from pgtest import connect, needs_database, rows
from pipelinetest import Crash, cancel, enqueue, job, logged_events, once, reclaim, until
from psycopg.types.json import Jsonb

pytestmark = needs_database
EIGHT = [*ROWS, *(around(centre, seed) for centre, seed in ((0, 11), (1, 12), (2, 13), (0, 14)))]
FILED = "SELECT epoch, node_ref, change FROM graph_api.epoch_changes_v1 ORDER BY 1, 2"
WAITING = "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND wait_event = 'advisory'"
PENDING = "SELECT batch_seq, node_ref, change FROM graph.pending_changes ORDER BY 1, 2"
NOW = """
SELECT (SELECT count(*) FROM graph.concepts), (SELECT count(*) FROM graph.chunk_concepts),
       (SELECT count(*) FROM graph.concept_related),
       (SELECT threshold FROM graph.growth_log ORDER BY batch_seq DESC LIMIT 1)
"""
Batch = tuple[dict[str, int], dict[str, float | None], list[tuple[str, str]]]


def grown(url: str, seq: int) -> Batch:
    """Batch `seq` of `EIGHT` sealed and grown: the run's counters and threshold then, and the batch's changes."""
    write(url, (f"d{seq}", EIGHT[seq - 1]))
    assert (sealed(url), run(url)) == (seq, True)
    [(concepts, memberships, related, threshold)] = rows(url, NOW)
    counts = {"concepts": concepts, "memberships": memberships, "related_to_edges": related}
    return counts, {"assign_threshold": threshold}, [(n, c) for s, n, c in rows(url, PENDING) if s == seq]


def published(url: str) -> list[tuple[str, dict[str, Any]]]:
    return [(e["subject"], e["payload"]) for e in logged_events(url) if e["event_type"] == epochs.PUBLISHED]


def sweep(growth: str, scope: str) -> dict[str, Any]:
    """A corpus-scoped publication of a threshold sweep: an epoch of another cause than `batch` (PL-21)."""
    fields = {
        "job_type": epochs.JOB,
        "profile_id": growth,
        "input": {"through_batch_seq": None, "cause": "threshold_sweep"},
    }
    return job(1, key=None, kind="corpus", scope_id=scope) | fields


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
    assert jobs(url, epochs.JOB) == [("succeeded", 1, None)] * 8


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


@pytest.mark.parametrize("cause", ["batch", "threshold_sweep"])
def test_a_growth_that_commits_while_an_epoch_is_being_published_stays_out_of_it(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch, cause: str
) -> None:
    counts, thresholds, first = grown(url, 1)
    write(url, ("d2", EIGHT[1]))
    assert sealed(url) == 2
    with connect(url, "coordinator") as conn, connect(url) as admin:
        if cause != "batch":
            admin.execute("DELETE FROM pipeline.jobs WHERE job_type = %s", (epochs.JOB,))
            enqueue(conn, sweep(growth, "sweep"))
    execute, grew = psycopg.Connection.execute, []

    def growing(self: psycopg.Connection, query: Any, *args: Any, **kwargs: Any) -> Any:
        result = execute(self, query, *args, **kwargs)
        if not grew and "graph.growth_runs" in str(query):  # the publication has read the run's marker
            grew.append(None)
            grew.append(run(url))
        return result

    monkeypatch.setattr(psycopg.Connection, "execute", growing)
    assert run(url, epochs.JOB)
    monkeypatch.undo()
    [(_, memberships, *_)] = rows(url, NOW)
    assert grew == [None, True] and memberships != counts["memberships"], "premise: batch 2 changed the counters"
    assert rows(url, EPOCHS) == [(1, cause, 1, 1, None, counts, thresholds)]
    assert rows(url, FILED) == [(1, *change) for change in first]
    assert {seq for seq, *_ in rows(url, PENDING)} == {2}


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
    assert (rows(url, query, epochs.JOB), jobs(url, epochs.JOB)) == ([(events[0][1],)], [("succeeded", 2, None)])


def test_a_crash_before_the_completion_leaves_no_epoch_and_the_retry_publishes_it(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    counts, thresholds, changes = grown(url, 1)
    schedule(url)

    once(monkeypatch, Task, "finish")  # the publication stops before its completion's transaction opens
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


@pytest.mark.parametrize("case", ["a batch not grown", "a batch not built"])
def test_a_publication_the_corpus_cannot_take_fails_for_good_and_publishes_nothing(
    url: str, growth: str, case: str
) -> None:
    if case == "a batch not built":
        layered(url)
    grown(url, 1)
    with connect(url, "coordinator") as conn:
        if case == "a batch not grown":  # epoch 1 taken off the key: epoch 2 reaches a run that applied batch 1 only
            first, _ = enqueue(conn, publication(1, growth), publication(2, growth))
            with connect(url) as admin:
                cancel(admin, first)
        else:  # the structural layer has not built batch 1, which the latent layer grew
            enqueue(conn, publication(1, growth))
    pending = rows(url, PENDING)
    assert run(url, epochs.JOB)
    assert jobs(url, epochs.JOB)[-1] == ("dead", 1, "conflict")
    assert (rows(url, EPOCHS), rows(url, PENDING), published(url)) == ([], pending, [])


NAMES = ["Ada Ito", "Bo Lund", "Cy Dee", "Di Fo"]
BUILT = "SELECT counts FROM graph.structural_log WHERE batch_seq = %s"
STRUCTURAL = "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = 'c' AND kind = 'structural'"


def layered(url: str) -> str:
    """Corpus `c` also binds the `stub` extractor, the `exact` resolution and the `absolute` structural profile, before
    its first seal; the structural profile's id."""
    bound(url, structural=ABSOLUTE)
    [(profile,)] = rows(url, STRUCTURAL)
    return profile


def sealed_with_names(url: str, seq: int) -> None:
    """Batch `seq` of `EIGHT` sealed. Each row's text names the first of four entities and one of the others, the
    last row's a new entity instead: each batch creates an entity, and the first one's degree crosses `max_degree`."""
    vectors = EIGHT[seq - 1]
    texts = [f"{NAMES[0]} met {NAMES[1 + (i + seq) % 3]}." for i in range(len(vectors) - 1)]
    texts.append(f"{NAMES[0]} met Eve No{seq}.")
    write(url, (f"d{seq}", vectors, texts))
    assert sealed(url) == seq


def applied(url: str, *layers: str) -> None:
    """The batch applied by each layer in turn, a scheduler pass after each: the latent growth; the extraction, the
    resolution and the structural build."""
    for layer in layers:
        assert run(url) if layer == "latent" else settle(url) >= 3
        schedule(url)


def counters(url: str, seq: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Both layers' counters after batch `seq`, as the run's tables and the structural log hold them; the threshold."""
    [(concepts, memberships, related, threshold)] = rows(url, NOW)
    [(built,)] = rows(url, BUILT, seq)
    return {"concepts": concepts, "memberships": memberships, "related_to_edges": related} | built, {
        "assign_threshold": threshold
    }


def test_eight_batches_of_both_layers_are_eight_epochs_whichever_layer_applies_a_batch_first(
    url: str, growth: str
) -> None:
    profile = layered(url)
    expected, payloads = [], []
    for seq in range(1, 9):
        sealed_with_names(url, seq)
        applied(url, *(("latent", "structural") if seq % 2 else ("structural", "latent")))
        counts, thresholds = counters(url, seq)
        entities = [(n, c) for s, n, c in rows(url, PENDING) if s == seq and n.startswith("entity:")]
        assert run(url, epochs.JOB)  # the one epoch the two events queued
        assert [(n, c) for e, n, c in rows(url, FILED) if e == seq and n.startswith("entity:")] == entities
        expected.append((seq, "batch", seq, 1, profile, counts, thresholds))
        payloads.append((seq, counts, len(entities)))
    assert rows(url, EPOCHS) == expected  # invariant 3 of 01 §15: both layers had applied each epoch's batch
    offsets = "SELECT through_change_seq FROM graph.{} ORDER BY 1"
    assert rows(url, offsets.format("epochs")) == rows(url, offsets.format("structural_log"))
    assert jobs(url, epochs.JOB) == [("succeeded", 1, None)] * 8
    events = [(p["epoch"], p["counts"], p["changed_entities"]) for _, p in published(url)]
    assert events == payloads
    assert any(entities for *_, entities in payloads) and expected[-1][5]["hub_anchors"] > 0, "premise: changes, hubs"


@pytest.mark.parametrize("ahead", ["latent", "structural"])
def test_a_batch_either_layer_applies_before_the_epoch_of_the_batch_before_it_stays_out_of_that_epoch(
    url: str, growth: str, ahead: str
) -> None:
    profile = layered(url)
    sealed_with_names(url, 1)
    applied(url, "latent", "structural")  # epoch 1 queued, not run
    counts, thresholds = counters(url, 1)
    first = rows(url, PENDING)
    sealed_with_names(url, 2)
    applied(url, ahead)
    later = [row for row in rows(url, PENDING) if row[0] == 2]
    assert later and rows(url, "SELECT max(batch_seq) FROM graph.structural_log") == [
        (2 if ahead == "structural" else 1,)
    ]
    assert run(url, epochs.JOB)
    assert rows(url, EPOCHS) == [(1, "batch", 1, 1, profile, counts, thresholds)]  # nothing of batch 2 counted
    assert [(1, *row[1:]) for row in first] == rows(url, FILED)
    assert rows(url, PENDING) == later  # nor filed


def test_an_epoch_of_another_cause_takes_the_lower_marker_and_each_layer_s_newest_counters_once_per_job(
    url: str, growth: str
) -> None:
    profile = layered(url)
    for seq in (1, 2):
        sealed_with_names(url, seq)
        applied(url, "latent", "structural")
        assert run(url, epochs.JOB)
    sealed_with_names(url, 3)
    applied(url, "latent")  # the latent layer is a batch ahead
    newest, thresholds = counters(url, 2)  # the latent counters of batch 3, the structural ones of batch 2
    with connect(url, "coordinator") as conn:
        ids = enqueue(conn, sweep(growth, "sweep-1"), sweep(growth, "sweep-2"))
    pending = rows(url, PENDING)
    while run(url, epochs.JOB):
        pass
    query = "SELECT epoch, cause, through_batch_seq, job_id::text, counts, thresholds FROM graph.epochs ORDER BY epoch"
    swept = [(3 + n, "threshold_sweep", 2, ids[n], newest, thresholds) for n in (0, 1)]
    assert rows(url, query)[2:] == swept
    assert rows(url, "SELECT structural_profile FROM graph.epochs") == [(profile,)] * 4
    assert pending and rows(url, PENDING) == pending  # batch 3's changes wait for an epoch that includes it
    applied(url, "structural")  # batch 3 built since: the markers moved, and its epoch is queued
    with connect(url) as admin:
        admin.execute(REQUEUE, (epochs.JOB,))  # every publication delivered again
    while run(url, epochs.JOB):
        pass
    assert (rows(url, query)[2:4], rows(url, PENDING)) == (swept, [])
    results = "SELECT job_id::text, result FROM pipeline.jobs WHERE job_type = %s ORDER BY result->'epoch'"
    again = [(job_id, r["epoch"], r["through_batch_seq"], r["counts"]) for job_id, r in rows(url, results, epochs.JOB)]
    assert again[2:4] == [(ids[n], 3 + n, 2, newest) for n in (0, 1)]  # each job its own epoch, as it was published
    events = [(p["epoch"], p["through_batch_seq"], p["cause"]) for _, p in published(url)]
    assert events == [
        (1, 1, "batch"),
        (2, 2, "batch"),
        (3, 2, "threshold_sweep"),
        (4, 2, "threshold_sweep"),
        (5, 3, "batch"),
    ]
    with connect(url) as admin, pytest.raises(psycopg.errors.CheckViolation):  # a batch's epoch is keyed by its batch
        admin.execute("UPDATE graph.epochs SET job_id = gen_random_uuid() WHERE epoch = 1")


def test_an_epoch_of_another_cause_on_a_latent_only_corpus_takes_the_latent_marker_and_newest_counters(
    url: str, growth: str
) -> None:
    grown(url, 1)
    counts, thresholds, _ = grown(url, 2)
    with connect(url, "coordinator") as conn:
        [swept] = enqueue(conn, sweep(growth, "sweep"))
    while run(url, epochs.JOB):
        pass
    query = """
    SELECT through_batch_seq, through_change_seq, structural_profile, counts, thresholds FROM graph.epochs
    WHERE job_id = %s
    """
    assert rows(url, query, swept) == [(2, None, None, counts, thresholds)]
    assert rows(url, PENDING) == []


def test_a_build_that_commits_while_an_epoch_is_being_published_stays_out_of_it(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile = layered(url)
    sealed_with_names(url, 1)
    applied(url, "latent", "structural")
    assert run(url, epochs.JOB)
    counts, thresholds = counters(url, 1)
    sealed_with_names(url, 2)
    with connect(url, "coordinator") as conn:
        enqueue(conn, sweep(growth, "sweep"))
    execute, built = psycopg.Connection.execute, []

    def building(self: psycopg.Connection, query: Any, *args: Any, **kwargs: Any) -> Any:
        result = execute(self, query, *args, **kwargs)
        if not built and "graph.structural_state" in str(query):  # the publication has read the layer's marker
            built.append(True)
            applied(url, "structural")
        return result

    monkeypatch.setattr(psycopg.Connection, "execute", building)
    assert run(url, epochs.JOB)
    monkeypatch.undo()
    assert rows(url, BUILT, 2), "premise: batch 2 was built"
    assert rows(url, EPOCHS)[1:] == [(2, "threshold_sweep", 1, 1, profile, counts, thresholds)]


def test_a_restructure_campaign_sweeps_under_its_profile_into_one_epoch_and_the_next_batch_builds_under_it(
    url: str, growth: str
) -> None:
    layered(url)
    for seq in (1, 2):
        sealed_with_names(url, seq)
        applied(url, "latent", "structural")
        assert run(url, epochs.JOB)
    with connect(url, "coordinator") as conn:  # caps under which the corpus has hubs
        lower = "SELECT pipeline.register_profile('structural', 'lower', %s)"
        [(profile,)] = conn.execute(lower, (Jsonb(ABSOLUTE | {"max_degree": 5, "link_degree": 3}),)).fetchall()
    started(url, "restructure", profile)
    assert settle(url) == 1  # the sweep; the pass after it rebinds the corpus and queues the campaign's epoch
    assert rows(url, STRUCTURAL) == [(profile,)]
    assert run(url, epochs.JOB)
    assert rows(url, PENDING) == []  # the sweep's status changes are the epoch's
    schedule(url)  # its event closes the campaign
    assert rows(url, "SELECT status FROM pipeline.campaigns") == [("completed",)]
    *batches, sweep = rows(url, EPOCHS)
    assert sweep[1:5] == ("threshold_sweep", 2, 1, profile)  # through the lower marker, under the new profile
    assert sweep[5]["hub_anchors"] > 0 == batches[-1][5]["hub_anchors"]
    assert {change for epoch, _, change in rows(url, FILED) if epoch == sweep[0]} == {"status_changed"}
    sealed_with_names(url, 3)
    applied(url, "latent", "structural")
    assert run(url, epochs.JOB)
    assert rows(url, EPOCHS)[-1][1:5] == ("batch", 3, 1, profile)  # the next batch, built under the bound profile
