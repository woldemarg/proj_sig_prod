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
from ig_coordinator.rules import BUILT, CAMPAIGN, EPOCH, GROWN, Key
from pgtest import connect, needs_database
from pipelinetest import LOOP, bind, envelope, publish, running, sealed_event, until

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
    profiles = bind(url, growth={}, passport={})  # passport: what an epoch leads to; the API binds it from Stage 7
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
