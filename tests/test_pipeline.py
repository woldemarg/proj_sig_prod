"""The coordinator's queue and event log on a real PostgreSQL (09 §3.1, §4, §5, §11).

Workers act as `graph`, the scheduler as `coordinator`, a producer of events as `ingestion`. Every job a worker claims
and every event in the log is validated against the contract files (10 §11). Each test has a database of its own,
because a claim takes any claimable job of its types.
"""

import hashlib
import random
import threading
import time
import uuid
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from contracts import validator
from pgtest import connect, migrated, needs_database
from psycopg import errors
from psycopg.types.json import Jsonb

pytestmark = needs_database
PROFILE = "growth:test@" + hashlib.sha256(b"{}").hexdigest()[:12]
GROW = "graph.grow_latent"
CORRELATION = str(uuid.uuid4())


@pytest.fixture
def url() -> Iterator[str]:
    with migrated() as url, connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('c', 'test')")
        assert conn.execute("SELECT pipeline.register_profile('growth', 'test', '{}')").fetchone() == (PROFILE,)
        yield url


def job(seq: int, key: str | None = "grow|c", kind: str = "batch", scope_id: str = "") -> dict[str, Any]:
    return {
        "job_type": GROW,
        "corpus_id": "c",
        "scope": {"kind": kind, "id": scope_id or str(seq)},
        "profile_id": PROFILE,
        "ordering_key": key,
        "sequence": seq if key else None,
        "input": {"batch_id": str(uuid.uuid4()), "batch_seq": seq},
        "correlation_id": CORRELATION,
        "causation_id": CORRELATION,
    }


def event(seq: int, event_id: str = "", **changes: Any) -> dict[str, Any]:
    payload = {"batch_id": str(uuid.uuid4()), "batch_seq": seq, "chunks_added": 1, "chunks_retired": 0}
    payload |= {"documents": 1, "chunking_profile": "chunking:test@000000000000"}
    payload |= {"embedding_profile": "embedding:test@000000000000"}
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": "ingestion.batch.sealed.v1",
        "occurred_at": "2026-01-01T00:00:00Z",
        "producer": "ingestion",
        "corpus_id": "c",
        "subject": f"batch:{seq}",
        "correlation_id": CORRELATION,
        "causation_id": CORRELATION,
        "payload": payload,
    } | changes


def enqueue(conn: psycopg.Connection, *jobs: dict[str, Any]) -> list[str]:
    return [str(conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(j),)).fetchone()[0]) for j in jobs]


def claim(conn: psycopg.Connection, worker: str, lease: int | None = 60) -> dict[str, Any] | None:
    """The job `worker` claimed, validated against the job contract, or None."""
    (claimed,) = conn.execute("SELECT pipeline.claim_job(%s, %s, %s)", ([GROW], worker, lease)).fetchone()
    if claimed is not None:
        validator("jobs").validate(claimed)
    return claimed


def complete(conn: psycopg.Connection, job_id: str, worker: str, events: tuple[dict[str, Any], ...] = ()) -> None:
    conn.execute(
        "SELECT pipeline.complete_job(%s, %s, %s, %s::jsonb[])",
        (job_id, worker, Jsonb({"done": True}), [Jsonb(e) for e in events]),
    )


def fail(conn: psycopg.Connection, job_id: str, worker: str, retryable: bool) -> str:
    error = {"code": "internal_error", "message": "test", "retryable": retryable, "correlation_id": CORRELATION}
    return conn.execute("SELECT pipeline.fail_job(%s, %s, %s)", (job_id, worker, Jsonb(error))).fetchone()[0]


def logged_events(url: str) -> list[dict[str, Any]]:
    """The corpus's event log as a consumer reads it, each event validated against the event contract."""
    with connect(url, "navigation") as conn:
        rows = [r for (r,) in conn.execute("SELECT to_jsonb(e) FROM pipeline_api.events_v1 e ORDER BY event_seq")]
    for row in rows:
        validator("events").validate(row)
    return rows


def run(workers: int, target: Any) -> None:
    """Runs `target(worker)` on threads; an exception in any of them fails the test."""
    failures: list[BaseException] = []

    def guarded(worker: str) -> None:
        try:
            target(worker)
        except BaseException as failure:
            failures.append(failure)

    threads = [threading.Thread(target=guarded, args=(f"w{i}",)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []


def test_two_workers_never_claim_the_same_job(url: str) -> None:
    with connect(url, "coordinator") as conn:
        enqueue(conn, *(job(seq, key=None) for seq in range(1, 61)))
    claimed: list[str] = []

    def work(worker: str) -> None:
        with connect(url, "graph") as conn:
            while (got := claim(conn, worker)) is not None:
                claimed.append(got["job_id"])
                complete(conn, got["job_id"], worker)

    run(4, work)
    assert len(claimed) == 60 == len(set(claimed))


def test_jobs_on_one_key_run_one_at_a_time_in_sequence_order_with_ties_in_enqueue_order(url: str) -> None:
    with connect(url, "coordinator") as conn:
        enqueue(
            conn,
            job(3),
            job(1),
            job(2, kind="corpus", scope_id="timer"),
            job(2),
            job(1, key="grow|other", kind="corpus", scope_id="other"),
        )
    order: list[tuple[int, str]] = []
    running: list[int] = []
    done = threading.Event()
    deadline = time.monotonic() + 30  # a worker that dies leaves its job running: the others stop here, not never

    def work(worker: str) -> None:
        with connect(url, "graph") as conn, connect(url) as admin:
            while not done.is_set() and time.monotonic() < deadline:
                got = claim(conn, worker)
                if got is None:
                    time.sleep(0.005)
                    continue
                if got["ordering_key"] == "grow|c":
                    order.append((got["sequence"], got["scope"]["kind"]))
                    sql = "SELECT count(*) FROM pipeline.jobs WHERE ordering_key = 'grow|c' AND status = 'running'"
                    running.append(admin.execute(sql).fetchone()[0])
                time.sleep(0.02)
                complete(conn, got["job_id"], worker)
                if len(order) == 4:
                    done.set()

    run(4, work)
    assert order == [(1, "batch"), (2, "corpus"), (2, "batch"), (3, "batch")]
    assert running == [1, 1, 1, 1]


def test_a_batch_job_waits_for_a_job_of_the_preceding_batch_by_batch_number(url: str) -> None:
    # The sequence of a batch job need not be its batch number: graph.build_structural orders by change sequence.
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker:
        enqueue(coordinator, job(10, scope_id="2"))
        assert claim(worker, "w") is None
        enqueue(coordinator, job(7, scope_id="1"))
        first = claim(worker, "w")
        assert first is not None and first["scope"]["id"] == "1"
        assert claim(worker, "w") is None  # rule 2: batch 1 is not finished
        complete(worker, first["job_id"], "w")
        second = claim(worker, "w")
        assert second is not None and second["scope"]["id"] == "2"


def test_a_job_created_late_with_a_lower_sequence_waits_for_the_running_job_of_its_key(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker:
        (timer,) = enqueue(coordinator, job(2, kind="corpus", scope_id="timer"))
        assert claim(worker, "w")["job_id"] == timer
        enqueue(coordinator, job(1))
        assert claim(worker, "w") is None  # rule 1
        complete(worker, timer, "w")
        assert claim(worker, "w")["sequence"] == 1


def test_a_claim_waits_for_a_claim_not_yet_committed_and_then_sees_it(url: str) -> None:
    # Rule 1 against an uncommitted claim: a claim that did not wait would take batch 1 beside the claimed timer job.
    claimed: list[dict[str, Any] | None] = []
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as first, connect(url, "graph") as second:
        enqueue(coordinator, job(2, kind="corpus", scope_id="timer"))
        with first.transaction():
            assert claim(first, "w1") is not None
            enqueue(coordinator, job(1))
            waiting = threading.Thread(target=lambda: claimed.append(claim(second, "w2")))
            waiting.start()
            waiting.join(0.5)
            assert waiting.is_alive()
        waiting.join()
    assert claimed == [None]


def test_a_job_waits_for_one_of_equal_sequence_enqueued_before_it_even_if_that_one_is_not_yet_available(
    url: str,
) -> None:
    later = {"available_at": "2999-01-01T00:00:00Z"}
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker:
        enqueue(coordinator, job(1, kind="corpus", scope_id="timer") | later, job(1))
        assert claim(worker, "w") is None


def test_a_null_lease_is_the_lease_of_the_job_type(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker, connect(url) as admin:
        (job_id,) = enqueue(coordinator, job(1))
        claim(worker, "w", lease=None)
        lease = "SELECT extract(epoch FROM lease_expires_at - {}) FROM pipeline.jobs"
        assert admin.execute(lease.format("started_at")).fetchone() == (180,)  # graph.grow_latent's configured lease
        assert worker.execute("SELECT pipeline.heartbeat(%s, 'w', NULL)", (job_id,)).fetchone() == (True,)
        (left,) = admin.execute(lease.format("clock_timestamp()")).fetchone()
        assert 170 < left <= 180


def test_an_expired_lease_is_reclaimed_and_its_old_owner_is_refused(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker, connect(url) as admin:
        job_id, _ = enqueue(coordinator, job(1), job(1, key=None, kind="corpus", scope_id="live"))
        assert claim(worker, "old", lease=0) is not None
        assert claim(worker, "live") is not None
        assert coordinator.execute("SELECT pipeline.reclaim_expired_leases()").fetchone() == (1,)
        status, attempt, code, waits = admin.execute(
            "SELECT status, attempt, error->>'code', available_at > now() FROM pipeline.jobs WHERE job_id = %s",
            (job_id,),
        ).fetchone()
        assert (status, attempt, code, waits) == ("queued", 1, "lease_lost", True)
        with pytest.raises(errors.ObjectNotInPrerequisiteState):
            complete(worker, job_id, "old")
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
        again = claim(worker, "new")
        assert again is not None and again["attempt"] == 2
        assert worker.execute("SELECT pipeline.heartbeat(%s, 'old', 60)", (job_id,)).fetchone() == (False,)
        with pytest.raises(errors.ObjectNotInPrerequisiteState):
            fail(worker, job_id, "old", retryable=True)
        assert worker.execute("SELECT pipeline.heartbeat(%s, 'new', 60)", (job_id,)).fetchone() == (True,)
        complete(worker, job_id, "new")
        assert worker.execute("SELECT pipeline.heartbeat(%s, 'new', 60)", (job_id,)).fetchone() == (False,)
        complete(worker, job_id, "new")  # a repeated completion by the owner changes nothing
        with pytest.raises(errors.ObjectNotInPrerequisiteState):
            complete(worker, job_id, "old")
        assert admin.execute("SELECT status FROM pipeline.jobs WHERE job_id = %s", (job_id,)).fetchone() == (
            "succeeded",
        )


def test_event_seq_is_gapless_under_concurrent_publishers_and_no_lower_sequence_appears_later(url: str) -> None:
    observed_gaps: list[tuple[int, int]] = []
    publishing = threading.Event()
    publishing.set()

    def read() -> None:
        with connect(url, "navigation") as conn:
            while publishing.is_set():
                count, top = conn.execute(
                    "SELECT count(*), coalesce(max(event_seq), 0) FROM pipeline_api.events_v1"
                ).fetchone()
                if count != top:
                    observed_gaps.append((count, top))

    def publish(worker: str) -> None:
        with connect(url, "ingestion") as conn:
            for seq in range(25):
                with conn.transaction():
                    conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event(seq + 1)),))
                    time.sleep(random.uniform(0, 0.003))  # hold the append lock until commit

    reader = threading.Thread(target=read)
    reader.start()
    run(4, publish)
    publishing.clear()
    reader.join()
    assert observed_gaps == []
    assert [e["event_seq"] for e in logged_events(url)] == list(range(1, 101))


def test_a_dead_ordered_job_stops_its_key_and_nothing_else_and_an_operator_retry_resumes_it(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker:
        dead, _, other = enqueue(coordinator, job(1), job(2), job(1, key="grow|other", kind="corpus", scope_id="other"))
        assert claim(worker, "w")["job_id"] == dead
        with pytest.raises(errors.InvalidParameterValue):  # an error object without `retryable`
            worker.execute("SELECT pipeline.fail_job(%s, 'w', '{\"code\": \"internal_error\"}')", (dead,))
        assert fail(worker, dead, "w", retryable=False) == "dead"
        assert claim(worker, "w")["job_id"] == other
        complete(worker, other, "w")
        assert claim(worker, "w") is None
        (notice,) = logged_events(url)
        assert notice["event_type"] == "pipeline.job.dead.v1" and notice["payload"]["job_id"] == dead
        assert notice["subject"] == f"job:{dead}" and notice["producer"] == "coordinator"
        retried = coordinator.execute("SELECT pipeline.retry_job(%s)", (dead,)).fetchone()[0]
        assert (retried["status"], retried["attempt"]) == ("queued", 0)
        assert coordinator.execute("SELECT pipeline.retry_job(%s)", (other,)).fetchone()[0]["status"] == "succeeded"
        assert claim(worker, "w")["job_id"] == dead


def test_a_failed_job_backs_off_exponentially_to_its_cap_then_dies(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker, connect(url) as admin:
        admin.execute(
            "UPDATE pipeline.job_type_config SET max_attempts = 4, backoff_base = '1 min', backoff_cap = '5 min'"
            " WHERE job_type = %s",
            (GROW,),
        )
        (job_id,) = enqueue(coordinator, job(1))
        waits = []
        for attempt, full in ((1, 60), (2, 120), (3, 240)):
            admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
            assert claim(worker, "w")["attempt"] == attempt
            assert fail(worker, job_id, "w", retryable=True) == "queued"
            (wait,) = admin.execute(
                "SELECT extract(epoch FROM available_at - clock_timestamp()) FROM pipeline.jobs WHERE job_id = %s",
                (job_id,),
            ).fetchone()
            assert full / 2 - 5 < wait <= full, (attempt, wait)  # jitter: between half and all of the delay
            waits.append(full - wait)
        # Without jitter every wait is its full delay; with it, all three are within 1 s of it at p ~ 1e-5.
        assert max(waits) > 1
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
        assert claim(worker, "w")["attempt"] == 4
        assert fail(worker, job_id, "w", retryable=True) == "dead"
        admin.execute("UPDATE pipeline.job_type_config SET max_attempts = 10 WHERE job_type = %s", (GROW,))
        (late,) = enqueue(coordinator, job(1, key=None, kind="corpus", scope_id="late"))
        for _ in range(5):
            admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (late,))
            claim(worker, "w")
            fail(worker, late, "w", retryable=True)
        (wait,) = admin.execute(
            "SELECT extract(epoch FROM available_at - clock_timestamp()) FROM pipeline.jobs WHERE job_id = %s", (late,)
        ).fetchone()
        assert 150 - 5 < wait <= 300  # attempt 5 would wait 8 to 16 min; the cap is 5 min
        admin.execute(
            "UPDATE pipeline.jobs SET attempt = 60, max_attempts = 100, available_at = now() WHERE job_id = %s", (late,)
        )
        claim(worker, "w")
        assert fail(worker, late, "w", retryable=True) == "queued"  # the base times 2^60 is past any interval


def test_enqueue_is_idempotent_on_its_key_and_refuses_a_key_it_did_not_derive(url: str) -> None:
    with connect(url, "coordinator") as conn, connect(url) as admin:
        first = enqueue(conn, job(1))
        assert enqueue(conn, job(1)) == first
        key = admin.execute("SELECT idempotency_key FROM pipeline.jobs").fetchone()
        assert key == (f"{GROW}|c|batch:1|{PROFILE}",)
        bad = [
            job(2) | {"idempotency_key": "made-up"},
            job(2, kind="nonsense"),
            job(2, scope_id="two"),  # a batch scope's id is its batch number
            job(2) | {"scope": {"kind": "corpus", "id": 2}},  # an id is a string
            job(2) | {"scope": {"kind": "corpus", "id": None}},
            job(2) | {"input": []},
            job(2) | {"job_type": "graph.unknown"},
        ]
        for wrong in bad:
            with pytest.raises(errors.InvalidParameterValue):
                enqueue(conn, wrong)
        with pytest.raises(errors.ForeignKeyViolation):
            enqueue(conn, job(2) | {"corpus_id": "unknown"})
        with pytest.raises(errors.CheckViolation):
            enqueue(conn, job(2) | {"sequence": None})  # an ordered job needs a sequence
        campaign = str(uuid.uuid4())
        in_campaign = enqueue(conn, job(1) | {"campaign_id": campaign})
        assert enqueue(conn, job(1) | {"campaign_id": campaign.upper()}) == in_campaign  # one uuid, one key
        assert admin.execute("SELECT count(*) FROM pipeline.jobs").fetchone() == (2,)


def test_publish_event_checks_the_envelope_and_a_repeated_event_is_a_no_op(url: str) -> None:
    with connect(url, "ingestion") as conn:
        once = event(1)
        assert conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(once),)).fetchone() == (1,)
        assert conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(once),)).fetchone() == (1,)
        bad = [
            {k: v for k, v in event(2).items() if k != "payload"},
            event(2, producer="nobody"),
            event(2, subject="batch"),
            event(2, event_type="ingestion.batch.sealed"),
            event(2, payload=[]),
        ]
        for wrong in bad:
            with pytest.raises(errors.InvalidParameterValue):
                conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(wrong),))
        with connect(url) as admin:
            admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'test')")
        with pytest.raises(errors.UniqueViolation):  # an event id is global: not a repeat in another corpus
            conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(once | {"corpus_id": "d"}),))
    assert len(logged_events(url)) == 1


def test_a_committed_event_wakes_a_listener_with_its_sequence(url: str) -> None:
    with connect(url, "navigation") as listener, connect(url, "ingestion") as producer:
        listener.execute("LISTEN pipeline_events_c")
        producer.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event(1)),))
        notices = [(n.channel, n.payload) for n in listener.notifies(timeout=5, stop_after=1)]
    assert notices == [("pipeline_events_c", "1")]


def test_complete_job_stores_its_result_and_appends_its_events_once(url: str) -> None:
    with connect(url, "coordinator") as coordinator, connect(url, "graph") as worker, connect(url) as admin:
        (job_id,) = enqueue(coordinator, job(1))
        claim(worker, "w")
        complete(worker, job_id, "w", (event(1), event(2)))
        complete(worker, job_id, "w", (event(1), event(2)))  # repeated: the job is already the caller's success
        rows = admin.execute("SELECT event_seq, job_id::text FROM pipeline.events ORDER BY event_seq").fetchall()
        assert rows == [(1, job_id), (2, job_id)]
        assert admin.execute("SELECT status, result FROM pipeline.jobs").fetchone() == ("succeeded", {"done": True})
    assert len(logged_events(url)) == 2


def test_the_progress_contract_shows_each_batch_with_its_jobs(url: str) -> None:
    with connect(url, "ingestion") as ingestion, connect(url, "coordinator") as coordinator:
        ingestion.execute(
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES ('c', 1, 'sealed', now(), 3, 0, 1), ('c', 2, 'sealed', now(), 2, 0, 1)"
        )
        job_id, _ = enqueue(coordinator, job(1), job(1, key=None, kind="corpus", scope_id="1"))
    with connect(url, "navigation") as conn:
        rows = conn.execute(
            "SELECT batch_seq, job_type, job_id::text, status FROM pipeline_api.batch_progress_v1 ORDER BY batch_seq"
        ).fetchall()
    assert rows == [(1, GROW, job_id, "queued"), (2, None, None, None)]


def test_register_profile_is_content_addressed_over_the_jsonb_text(url: str) -> None:
    with connect(url, "coordinator") as conn:
        register = "SELECT pipeline.register_profile('growth', 'x', %s)"
        one = conn.execute(register, (Jsonb({"b": 1, "a": [1, 2]}),)).fetchone()
        assert conn.execute(register, (Jsonb({"a": [1, 2], "b": 1}),)).fetchone() == one
        assert one == ("growth:x@" + hashlib.sha256(b'{"a": [1, 2], "b": 1}').hexdigest()[:12],)
        assert conn.execute(register, (Jsonb({"a": [1, 2], "b": 2}),)).fetchone() != one
        with pytest.raises(errors.CheckViolation):
            conn.execute("SELECT pipeline.register_profile('nonsense', 'x', '{}')")
        refused = [
            "INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('Not_An_Id', 't')",
            "INSERT INTO pipeline.profiles (profile_id, kind, name, config, registered_by)"
            " VALUES ('growth:x@000000000000', 'summary', 'x', '{}', 'r')",  # the id names another kind
            f"INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', 'summary', '{PROFILE}')",
        ]
        for statement in refused:
            with pytest.raises(errors.CheckViolation):
                conn.execute(statement.encode())
    with connect(url, "analytics") as conn:
        assert conn.execute("SELECT count(*) FROM pipeline_api.profiles_v1 WHERE name = 'x'").fetchone() == (2,)


def test_the_append_and_the_claim_refuse_a_snapshot_taken_before_their_lock(url: str) -> None:
    # In REPEATABLE READ the snapshot predates the lock: the append would reuse a sequence and a claim would miss one.
    calls = [("ingestion", "SELECT pipeline.publish_event(%s)", (Jsonb(event(1)),))]
    calls.append(("graph", "SELECT pipeline.claim_job(%s, 'w', 60)", ([GROW],)))
    for role, call, args in calls:
        with connect(url, role) as conn:
            conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ")
            with pytest.raises(errors.InvalidTransactionState):
                conn.execute(call, args)
            conn.execute("ROLLBACK")


def test_every_service_role_calls_the_functions_and_no_other_reads_the_queue(url: str) -> None:
    services = ["coordinator", "ingestion", "entity", "graph", "analytics", "description", "navigation"]
    with connect(url) as admin:
        functions = "SELECT p.oid FROM pg_proc p WHERE p.pronamespace = 'pipeline'::regnamespace"
        executable = (
            f"SELECT bool_and(has_function_privilege(r, f.oid, 'EXECUTE')) FROM ({functions}) f, unnest(%s::text[]) r"
        )
        assert admin.execute(executable.encode(), (services,)).fetchone() == (True,)
        public = f"SELECT count(*) FROM ({functions}) f, pg_proc p, aclexplode(p.proacl) a"
        public += " WHERE p.oid = f.oid AND a.grantee = 0"  # an explicit list: no grant to PUBLIC, no default ACL
        assert admin.execute(public.encode()).fetchone() == (0,)
        explicit = f"SELECT count(*) FROM ({functions}) f JOIN pg_proc p USING (oid) WHERE p.proacl IS NULL"
        assert admin.execute(explicit.encode()).fetchone() == (0,)
    with connect(url, "coordinator") as conn:
        enqueue(conn, job(1))  # claimable, but not of the type claimed below
    for role in services:
        with connect(url, role) as conn:
            assert conn.execute("SELECT pipeline.claim_job(%s, 'w', 60)", (["entity.extract"],)).fetchone() == (None,)
            if role != "coordinator":
                with pytest.raises(errors.InsufficientPrivilege):
                    conn.execute("SELECT 1 FROM pipeline.jobs")
