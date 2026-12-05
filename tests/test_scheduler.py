"""The scheduler on a real PostgreSQL (09 §6, §11): passes, the cursor, reconcile, the corpus lock and the loop.

The scheduler acts as `coordinator`; producers append their events as themselves. Every job it enqueues is validated
against the job contract.
"""

import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from contracts import validator
from ig_coordinator import scheduler
from ig_coordinator.rules import Key
from pgtest import connect, needs_database
from psycopg.types.json import Jsonb

pytestmark = needs_database
SEALED, GROWN, BUILT = "ingestion.batch.sealed.v1", "graph.latent.grown.v1", "graph.structural.built.v1"
PRODUCERS = {SEALED: "ingestion", GROWN: "graph", BUILT: "graph"}


def bind(url: str, *kinds: str) -> None:
    with connect(url, "coordinator") as conn:
        for kind in kinds:
            [(profile,)] = conn.execute("SELECT pipeline.register_profile(%s, 'test', '{}')", (kind,)).fetchall()
            conn.execute(
                "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', %s, %s)",
                (kind, profile),
            )


def publish(url: str, event_type: str, subject: str, **payload: Any) -> int:
    producer = PRODUCERS[event_type]
    event = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": producer,
        "corpus_id": "c",
        "subject": subject,
        "correlation_id": str(uuid.uuid4()),
        "causation_id": str(uuid.uuid4()),
        "payload": payload,
    }
    with connect(url, producer) as conn:
        [(seq,)] = conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),)).fetchall()
    return int(seq)


def sealed(url: str, seq: int) -> int:
    batch = {"batch_id": str(uuid.uuid4()), "batch_seq": seq, "chunks_added": 3, "chunks_retired": 0, "documents": 1}
    profiles = {"chunking_profile": "chunking:p@000000000000", "embedding_profile": "embedding:p@000000000000"}
    return publish(url, SEALED, f"batch:{seq}", **batch, **profiles)


def graph_event(url: str, event_type: str, seq: int) -> int:
    payload: dict[str, Any] = {"batch_seq": seq, "cause": "batch"}
    if event_type == GROWN:
        payload |= {"growth_run": 1, "concepts_total": 4, "concepts_minted": 4, "concepts_merged": 0}
        payload |= {"related_edges": 2, "growth_profile": "growth:p@000000000000"}
    else:
        payload |= {"through_change_seq": 9, "anchors_bridging": 0, "names_bridging": 0, "comention_edges": 0}
        payload |= {"structural_profile": "structural:p@000000000000"}
    return publish(url, event_type, f"batch:{seq}", **payload)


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


def schedule(url: str, reconcile: bool = False) -> int:
    with connect(url, "coordinator") as conn:
        return scheduler.schedule(conn, "c", reconcile)


def grow(seq: int) -> tuple[str, str, str, int]:
    return ("graph.grow_latent", f"batch:{seq}", "graph.grow_latent|c", seq)


GROW_1 = grow(1)


def test_a_pass_enqueues_what_the_rules_ask_for_moves_the_cursor_and_a_second_pass_adds_nothing(url: str) -> None:
    bind(url, "growth")  # no extractor profile: extraction is an unbound stage
    sealed(url, 1)
    seq = sealed(url, 2)
    assert schedule(url) == 2
    assert jobs(url) == [GROW_1, grow(2)]
    assert cursor(url) == seq
    assert schedule(url) == 0
    seq = sealed(url, 3)
    assert (schedule(url), cursor(url)) == (1, seq)
    assert schedule(url, reconcile=True) == 3  # a reconcile reads the log again and asks for nothing new
    assert jobs(url) == [GROW_1, grow(2), grow(3)]


def test_the_epoch_of_a_batch_waits_for_both_graph_events(url: str) -> None:
    bind(url, "growth", "structural")
    graph_event(url, GROWN, 1)
    schedule(url)
    assert jobs(url) == []
    graph_event(url, BUILT, 1)
    schedule(url)
    assert jobs(url) == [("graph.publish_epoch", "batch:1", "graph.publish_epoch|c", 1)]


def test_a_pass_stopped_part_way_commits_nothing_and_the_next_pass_enqueues(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, "growth")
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


def test_reconcile_creates_the_job_of_an_event_the_cursor_passed_over(url: str) -> None:
    bind(url, "growth")
    seq = sealed(url, 1)
    with connect(url) as admin:  # the event is behind the cursor, its job is missing
        admin.execute(
            "INSERT INTO pipeline.consumer_cursors (consumer, corpus_id, event_seq) VALUES ('scheduler', 'c', %s)",
            (seq,),
        )
    assert schedule(url) == 0 and jobs(url) == []
    schedule(url, reconcile=True)
    assert jobs(url) == [GROW_1]


def test_the_store_reads_the_newest_matching_event_outside_campaigns_and_the_state_of_a_key(url: str) -> None:
    bind(url, "growth")  # structural events alone ask for nothing: the only jobs are the sealed batch's
    graph_event(url, BUILT, 1)
    second = graph_event(url, BUILT, 2)
    sealed(url, 1)
    with connect(url, "coordinator") as conn:
        store = scheduler.Store(conn, "c")

        def newest(**fields: Any) -> int | None:
            found = store.latest(BUILT, **fields)
            return found and found["batch_seq"]

        assert store.bound("growth") is not None and store.bound("structural") is None
        assert (newest(), newest(batch_seq=1), newest(batch_seq=3)) == (2, 1, None)
        with connect(url) as admin:  # the second event becomes a campaign's
            admin.execute("UPDATE pipeline.events SET campaign_id = gen_random_uuid() WHERE event_seq = %s", (second,))
        assert newest() == 1

        key = "graph.grow_latent|c"
        schedule(url)
        with connect(url) as admin:
            [(first_job,)] = admin.execute("SELECT job_id::text FROM pipeline.jobs").fetchall()
        assert store.key(key) == Key(1, first_job, False)
        with connect(url, "graph") as worker:
            worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["graph.grow_latent"],))
        assert store.key(key) == Key(1, None, True)
        assert store.key("graph.publish_epoch|c") == Key(None, None, False)


def test_a_corpus_another_replica_holds_is_skipped(url: str) -> None:
    bind(url, "growth")
    sealed(url, 1)
    with connect(url, "coordinator") as other, other.transaction():
        other.execute("SELECT pg_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext('c'))")
        assert schedule(url) == 0
    assert schedule(url) == 1 and jobs(url) == [GROW_1]


def until(condition: Callable[[], bool], seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def test_run_reconciles_at_start_then_follows_the_log_and_reclaims_expired_leases(url: str) -> None:
    bind(url, "growth")
    seq = sealed(url, 1)
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO pipeline.consumer_cursors (consumer, corpus_id, event_seq) VALUES ('scheduler', 'c', %s)",
            (seq,),
        )
    stop = threading.Event()
    loop = threading.Thread(
        target=scheduler.run, args=(psycopg.conninfo.make_conninfo(url, options="-c role=coordinator"), stop, 0.05)
    )
    loop.start()
    try:
        assert until(lambda: jobs(url) == [GROW_1])  # the start-up reconcile found the passed-over event
        with connect(url, "graph") as worker:
            [(claimed,)] = worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["graph.grow_latent"],)).fetchall()
        with connect(url) as admin:
            admin.execute("UPDATE pipeline.jobs SET lease_expires_at = now() - interval '1 s'")
        sealed(url, 2)
        assert until(lambda: len(jobs(url)) == 2)
        with connect(url) as admin:
            assert until(
                lambda: (
                    admin.execute("SELECT status FROM pipeline.jobs WHERE job_id = %s", (claimed["job_id"],)).fetchone()
                    == ("queued",)
                )
            )
    finally:
        stop.set()
        loop.join(10)
    assert not loop.is_alive()


def test_run_reconciles_at_start_and_then_every_reconcile_period_and_otherwise_reads_from_the_cursor(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, "growth")
    passes: list[bool] = []
    schedule = scheduler.schedule

    def recorded(conn: psycopg.Connection, corpus_id: str, reconcile: bool = False) -> int:
        passes.append(reconcile)
        return schedule(conn, corpus_id, reconcile)

    monkeypatch.setattr(scheduler, "schedule", recorded)
    stop = threading.Event()
    conninfo = psycopg.conninfo.make_conninfo(url, options="-c role=coordinator")
    loop = threading.Thread(target=scheduler.run, args=(conninfo, stop, 0.02, 0.3))
    loop.start()
    try:
        assert until(lambda: passes.count(True) >= 2)
    finally:
        stop.set()
        loop.join(10)
    assert passes[0] and not passes[1]
    assert passes.count(False) > passes.count(True)
