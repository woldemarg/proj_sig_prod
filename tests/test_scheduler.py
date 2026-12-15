"""The scheduler on a real PostgreSQL (09 §6, §11): passes, the cursor, the corpus lock and the loop.

The scheduler acts as `coordinator`; producers append their events as themselves. Every job it enqueues is validated
against the job contract.
"""

import threading
import uuid
from typing import Any

import pytest
from contracts import validator
from ig_coordinator import scheduler
from ig_coordinator.rules import BUILT, CAMPAIGN, EPOCH, GROWN, LOADED, PASSPORTS, Key
from pgtest import connect, needs_database
from pipelinetest import LOOP, bind, claim_run, enqueue, envelope, job, publish, running, sealed_event, until
from psycopg.types.json import Jsonb

pytestmark = needs_database


def sealed(url: str, seq: int) -> int:
    return publish(url, sealed_event(seq))


def graph_event(url: str, event_type: str, seq: int) -> int:
    payload: dict[str, Any] = {"batch_seq": seq, "cause": "batch"}
    if event_type == GROWN:
        payload |= {"growth_run": 1, "concepts_total": 4, "concepts_minted": 4, "concepts_merged": 0}
        payload |= {"related_edges": 2, "growth_profile": "growth:p@000000000000"}
    else:
        payload |= {"through_change_seq": 9, "anchors_bridging": 0, "names_bridging": 0, "comention_edges": 0}
        payload |= {"structural_profile": "structural:p@000000000000"}
    return publish(url, envelope(event_type, f"batch:{seq}", payload))


def jobs(url: str) -> list[tuple[str, str, str | None, int | None]]:
    """The queue as (type, scope, ordering key, sequence), each job validated against the job contract."""
    with connect(url) as conn:
        rows = [r for (r,) in conn.execute("SELECT to_jsonb(j) FROM pipeline.jobs j ORDER BY enqueue_seq")]
    for row in rows:
        validator("jobs").validate(row)
    return [(r["job_type"], f"{r['scope']['kind']}:{r['scope']['id']}", r["ordering_key"], r["sequence"]) for r in rows]


def cursor(url: str) -> int | None:
    with connect(url) as conn:
        row = conn.execute("SELECT event_seq FROM pipeline.consumer_cursors WHERE consumer = 'scheduler'").fetchone()
    return row[0] if row else None


def schedule(url: str) -> int:
    with connect(url, "coordinator") as conn:
        return scheduler.schedule(conn, "c")


def grow(seq: int) -> tuple[str, str, str, int]:
    return ("graph.grow_latent", f"batch:{seq}", "graph.grow_latent|c", seq)


GROW_1 = grow(1)
DETECT = "analytics.detect_communities"
RUN_KEY = f"{DETECT}|c"


def epoch(url: str, n: int, **fields: str) -> dict[str, Any]:
    """Publishes epoch `n` of batch `n`, with the envelope `fields` given; the event."""
    payload = {"epoch": n, "cause": "batch", "through_batch_seq": n, "growth_run": 1, "counts": {}}
    event = envelope(EPOCH, f"epoch:{n}", payload | {"changed_concepts": 1, "changed_entities": 0}) | fields
    publish(url, event)
    return event


def runs(url: str) -> list[tuple[str, str, int]]:
    """The run key's jobs as (status, epoch, sequence), in enqueue order."""
    with connect(url) as conn:
        query = "SELECT status, scope->>'id', sequence FROM pipeline.jobs WHERE ordering_key = %s ORDER BY enqueue_seq"
        return conn.execute(query, (RUN_KEY,)).fetchall()


def test_a_pass_enqueues_what_the_rules_ask_for_moves_the_cursor_and_a_second_pass_adds_nothing(url: str) -> None:
    bind(url, growth={})  # no extractor profile: extraction is an unbound stage
    sealed(url, 1)
    seq = sealed(url, 2)
    assert schedule(url) == 2
    assert jobs(url) == [GROW_1, grow(2)]
    assert cursor(url) == seq
    assert schedule(url) == 0
    seq = sealed(url, 3)
    assert (schedule(url), cursor(url)) == (1, seq)
    assert jobs(url) == [GROW_1, grow(2), grow(3)]


def test_the_epoch_of_a_batch_waits_for_both_graph_events(url: str) -> None:
    bind(url, growth={}, structural={})
    graph_event(url, GROWN, 1)
    schedule(url)
    assert jobs(url) == []
    graph_event(url, BUILT, 1)
    schedule(url)
    assert jobs(url) == [("graph.publish_epoch", "batch:1", "graph.publish_epoch|c", 1)]


def test_a_pass_stopped_part_way_commits_nothing_and_the_next_pass_enqueues(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, growth={})
    sealed(url, 1)
    sealed(url, 2)
    evaluate = scheduler.evaluate

    def crash_on_the_second_batch(event: Any, store: Any) -> Any:
        if event.payload["batch_seq"] == 2:  # the first batch's job is enqueued by now
            raise RuntimeError("stopped")
        return evaluate(event, store)

    with monkeypatch.context() as patched:
        patched.setattr(scheduler, "evaluate", crash_on_the_second_batch)
        with pytest.raises(RuntimeError):
            schedule(url)
    assert (jobs(url), cursor(url)) == ([], None)
    schedule(url)
    assert jobs(url) == [GROW_1, grow(2)]


def test_without_an_open_campaign_a_pass_skips_a_campaign_s_events_and_moves_past_them(url: str) -> None:
    bind(url, growth={})
    seq = sealed(url, 1)
    with connect(url) as admin:  # its campaign's read consumed it (09 §6)
        admin.execute("UPDATE pipeline.events SET campaign_id = gen_random_uuid() WHERE event_seq = %s", (seq,))
    second = sealed(url, 2)
    schedule(url)
    assert (jobs(url), cursor(url)) == ([grow(2)], second)


def test_a_campaign_s_read_moves_its_own_position_rebinds_at_its_switch_and_its_epoch_leads_to_normal_work(
    url: str,
) -> None:
    profiles = bind(url, growth={}, passport={})  # passport: what an epoch leads to
    campaign = str(uuid.uuid4())
    with connect(url) as admin:
        [(to,)] = admin.execute("SELECT pipeline.register_profile('growth', 'other', '{}')").fetchall()
        admin.execute(
            "INSERT INTO pipeline.campaigns (campaign_id, corpus_id, kind, from_profile, to_profile, status,"
            " created_by) VALUES (%s, 'c', 'regrow', %s, %s, 'running', 't')",
            (campaign, profiles["growth"], to),
        )

    def campaign_event(event_type: str, subject: str, payload: dict[str, Any]) -> int:
        seq = publish(url, envelope(event_type, subject, payload))
        with connect(url) as admin:  # as its campaign's job would have completed with it
            admin.execute("UPDATE pipeline.events SET campaign_id = %s WHERE event_seq = %s", (campaign, seq))
        return seq

    def state() -> list[tuple[Any, ...]]:
        with connect(url) as conn:
            query = "SELECT status, event_position, to_profile = (SELECT profile_id FROM pipeline.corpus_profiles"
            query += " WHERE corpus_id = 'c' AND kind = 'growth') FROM pipeline.campaigns"
            return conn.execute(query).fetchall()

    def made() -> list[tuple[str, str | None]]:
        with connect(url) as conn:
            query = "SELECT job_type, campaign_id::text FROM pipeline.jobs ORDER BY enqueue_seq"
            return conn.execute(query).fetchall()

    grown = {"batch_seq": 1, "cause": "rebuild", "growth_run": 2, "concepts_total": 4, "concepts_minted": 4}
    switch = campaign_event(GROWN, "batch:1", grown | {"concepts_merged": 0, "related_edges": 2, "growth_profile": to})
    assert schedule(url) == 1
    assert (state(), cursor(url), made()) == ([("running", switch, True)], None, [("graph.publish_epoch", campaign)])
    epoch = {"epoch": 100, "cause": "rebuild", "through_batch_seq": 1, "growth_run": 2, "counts": {}}
    last = campaign_event(EPOCH, "epoch:100", epoch | {"changed_concepts": 0, "changed_entities": 0})
    schedule(url)  # it closes the campaign and reads on above the corpus cursor, the completion event included
    assert (state(), made()[1:]) == ([("completed", last, True)], [("description.refresh_concepts", None)])
    with connect(url) as conn:
        query = "SELECT count(*), max(event_seq) FROM pipeline.events WHERE event_type = %s"
        [(completed, seq)] = conn.execute(query, (CAMPAIGN,)).fetchall()
    assert (completed, cursor(url), schedule(url)) == (1, seq, 0)
    assert len(jobs(url)) == 2  # each job valid by the job contract; the completion event leads to none


def test_the_store_reads_the_newest_matching_event_outside_campaigns_and_the_state_of_a_key(url: str) -> None:
    bind(url, growth={})  # structural events alone ask for nothing: the only job is the sealed batch's
    graph_event(url, BUILT, 1)
    second = graph_event(url, BUILT, 2)
    sealed(url, 1)
    schedule(url)
    with connect(url) as admin:
        [(job,)] = admin.execute("SELECT job_id::text FROM pipeline.jobs").fetchall()
    with connect(url, "coordinator") as conn:
        store = scheduler.Store(conn.cursor(), "c")
        assert store.bound("growth") is not None and store.bound("structural") is None
        key = "graph.grow_latent|c"
        assert store.key(key) == Key(1, job, False)
        with connect(url, "graph") as worker:
            worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["graph.grow_latent"],))
        assert store.key(key) == Key(1, None, True)
        assert store.key("graph.publish_epoch|c") == Key(None, None, False)

        def newest(**fields: Any) -> int | None:
            found = store.latest(BUILT, **fields)
            return found and found["batch_seq"]

        assert (newest(), newest(batch_seq=1), newest(batch_seq=3)) == (2, 1, None)
        with connect(url) as admin:  # the second event becomes a campaign's
            admin.execute("UPDATE pipeline.events SET campaign_id = gen_random_uuid() WHERE event_seq = %s", (second,))
        assert newest() == 1


def test_a_newer_epoch_raises_the_queued_run_and_the_same_trigger_enqueued_again_returns_it(url: str) -> None:
    profile = bind(url, analytics={})["analytics"]
    epoch(url, 1, traceparent="00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01")
    schedule(url)
    with connect(url) as admin:
        [(job_id,)] = admin.execute("SELECT job_id::text FROM pipeline.jobs").fetchall()
    epoch(url, 2)
    third = epoch(url, 3)
    schedule(url)  # epoch 2 raises the job, epoch 3 raises it again
    assert jobs(url) == [(DETECT, "epoch:3", RUN_KEY, 3)]
    with connect(url) as admin:
        query = "SELECT job_id::text, input, causation_id::text, correlation_id::text, traceparent FROM pipeline.jobs"
        raised = admin.execute(query).fetchone()
    assert raised == (job_id, {"epoch": 3}, third["event_id"], third["correlation_id"], None)
    again = {"job_type": DETECT, "corpus_id": "c", "scope": {"kind": "epoch", "id": "3"}, "profile_id": profile}
    again |= {"ordering_key": RUN_KEY, "sequence": 3, "input": {"epoch": 3}}
    with connect(url, "coordinator") as conn:  # the idempotency key is enqueue_job's own
        assert enqueue(conn, again | {"correlation_id": job_id, "causation_id": job_id}) == [job_id]
    epoch(url, 2)  # at or below the key's highest sequence: nothing changes
    schedule(url)
    assert runs(url) == [("queued", "3", 3)]


def test_every_epoch_asks_for_a_run_and_batches_sealed_together_leave_one_queued_on_the_newest(url: str) -> None:
    bind(url, analytics={})  # nothing else bound: the sealed events ask for no job
    for n in (1, 2, 3):  # sealed together
        sealed(url, n)
    epoch(url, 1)
    schedule(url)
    assert runs(url) == [("queued", "1", 1)]  # no wait for batch 3 (PL-106)
    epoch(url, 2)
    epoch(url, 3)
    schedule(url)
    assert runs(url) == [("queued", "3", 3)]  # raised, not added


def community_passports(url: str, run_id: str, based_on: int) -> None:
    payload = {"scope": "communities", "basis": {"epoch": based_on, "run_id": run_id}, "nodes_updated": 2}
    payload |= {"summaries_staled": 0, "passport_profile": "passport:p@000000000000", "members_without_parts": 0}
    publish(url, envelope(PASSPORTS, f"run:{run_id}", payload))


def test_batches_sealed_together_bring_two_runs_and_one_prewarm_once_the_corpus_is_settled(url: str) -> None:
    bind(url, analytics={}, layout={}, summary={})
    for n in range(1, 9):  # eight batches sealed together
        sealed(url, n)
    epoch(url, 1)
    schedule(url)
    claim_run(url)
    for n in range(2, 9):
        epoch(url, n)
    schedule(url)
    assert runs(url) == [("running", "1", 1), ("queued", "8", 8)]  # one running, one raised to the newest (PL-106)
    intermediate, last = str(uuid.uuid4()), str(uuid.uuid4())
    community_passports(url, intermediate, 1)
    schedule(url)
    prewarms = "SELECT scope->>'id' FROM pipeline.jobs WHERE job_type = 'description.prewarm'"
    with connect(url) as admin:
        assert admin.execute(prewarms).fetchall() == []  # epoch 1 is behind batch 8 (PL-107)
    community_passports(url, last, 8)
    loaded = {"documents": 8, "skipped": 0, "batches": list(range(1, 9))}
    publish(url, envelope(LOADED, f"job:{uuid.uuid4()}", loaded))  # a second request for the same run
    schedule(url)
    with connect(url) as admin:
        assert admin.execute(prewarms).fetchall() == [(last,)]


def test_the_store_reads_an_epoch_s_bound_a_campaign_s_included_and_the_corpus_s_open_document_and_load_jobs(
    url: str,
) -> None:
    epoch(url, 1)
    regrown = epoch(url, 2)
    with connect(url) as admin:  # the second epoch closes a campaign
        query = "UPDATE pipeline.events SET campaign_id = gen_random_uuid() WHERE event_id = %s::uuid"
        admin.execute(query, (regrown["event_id"],))
    document = job(1, key=None, kind="document_version", scope_id="d:1") | {"job_type": "ingestion.process_document"}
    with connect(url, "coordinator") as conn:
        store = scheduler.Store(conn.cursor(), "c")
        assert (store.through(1), store.through(2), store.through(3)) == (1, 2, None)
        assert store.latest(EPOCH, epoch=2) is None  # the rules' other lookups leave a campaign's events out
        assert not store.processing()
        [job_id] = enqueue(conn, document)
        assert store.processing()  # queued
        with connect(url, "ingestion") as worker:
            worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["ingestion.process_document"],))
        assert store.processing()  # running
        with connect(url) as admin:
            admin.execute("UPDATE pipeline.jobs SET status = 'succeeded' WHERE job_id = %s::uuid", (job_id,))
        assert not store.processing()
        enqueue(conn, job(1, key=None, kind="corpus", scope_id="c") | {"job_type": "ingestion.load_articles"})
        assert store.processing()  # a load


def test_a_run_claimed_between_the_pass_s_read_and_its_raise_keeps_its_epoch_and_the_trigger_is_enqueued(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, analytics={})
    epoch(url, 1)
    schedule(url)
    epoch(url, 2)
    read = scheduler.Store.key

    def claimed_after_the_read(store: scheduler.Store, ordering_key: str) -> Key:
        key = read(store, ordering_key)
        claim_run(url)
        return key

    monkeypatch.setattr(scheduler.Store, "key", claimed_after_the_read)
    schedule(url)
    assert runs(url) == [("running", "1", 1), ("queued", "2", 2)]


def test_the_raise_moves_the_queued_run_of_highest_sequence_and_a_retried_dead_run_keeps_its_epoch(
    url: str,
) -> None:
    bind(url, analytics={})
    epoch(url, 1)
    schedule(url)
    dead = claim_run(url)
    with connect(url, "analytics") as worker:
        failure = {"retryable": False, "code": "internal_error", "message": "failed"}
        worker.execute("SELECT pipeline.fail_job(%s, 'w', %s)", (dead, Jsonb(failure)))
    epoch(url, 2)  # behind the dead run (claim rule 2)
    schedule(url)
    with connect(url, "coordinator") as conn:
        conn.execute("SELECT pipeline.retry_job(%s)", (dead,))
    for n in (3, 4):  # the retried run is queued below the newer one, whichever a scan meets first
        epoch(url, n)
        schedule(url)
    assert runs(url) == [("queued", "1", 1), ("queued", "4", 4)]


def test_a_corpus_another_replica_holds_is_skipped(url: str) -> None:
    bind(url, growth={})
    sealed(url, 1)
    with connect(url, "coordinator") as other, other.transaction():
        other.execute("SELECT pg_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext('c'))")
        assert schedule(url) == 0
    assert schedule(url) == 1 and jobs(url) == [GROW_1]


def test_run_follows_the_log_reclaims_leases_while_a_pass_fails_and_retries_that_pass(
    url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    bind(url, growth={})
    sealed(url, 1)
    schedule(url)
    with connect(url, "graph") as worker:
        [(claimed,)] = worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["graph.grow_latent"],)).fetchall()
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET lease_expires_at = now() - interval '1 s'")
    failing = threading.Event()
    failing.set()
    evaluate = scheduler.evaluate

    def poisoned(event: Any, store: Any) -> Any:
        if failing.is_set():
            raise RuntimeError("poisoned")
        return evaluate(event, store)

    def broken(conn: Any) -> None:
        raise RuntimeError("not a database error")

    monkeypatch.setattr(scheduler, "evaluate", poisoned)
    sealed(url, 2)
    status = "SELECT status FROM pipeline.jobs WHERE job_id = %s"
    with running(url), connect(url) as admin:
        assert until(lambda: admin.execute(status, (claimed["job_id"],)).fetchone() == ("queued",))
        assert until(lambda: "scheduler pass failed" in caplog.text)
        with monkeypatch.context() as patched:  # a poll that fails outside a pass: the loop goes on
            patched.setattr(scheduler, "_poll", broken)
            assert until(lambda: "scheduler poll failed" in caplog.text)
        assert jobs(url) == [GROW_1]  # the failed pass enqueued nothing and left the cursor
        failing.clear()
        assert until(lambda: jobs(url) == [GROW_1, grow(2)])


def test_run_reopens_a_connection_the_database_dropped(url: str, caplog: pytest.LogCaptureFixture) -> None:
    bind(url, growth={})
    terminate = "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = %s"
    with running(url), connect(url) as admin:
        assert until(lambda: admin.execute(terminate, (LOOP,)).fetchall() != [])
        sealed(url, 1)
        assert until(lambda: jobs(url) == [GROW_1])
    assert "scheduler poll failed" in caplog.text
