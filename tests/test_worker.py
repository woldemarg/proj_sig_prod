"""The worker loop on a real PostgreSQL (09 §4, §7.2; 10 §6.1): claim, heartbeat, handler, completion or failure.

Workers act as `graph` and write the table `graph.probe`. Every job they claim and every event they emit goes through
the contract validator, as outside production.
"""

import signal
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Any

import psycopg
import pytest
from contracts import validate
from ig_common import worker as library
from ig_common.worker import Event, JobFailed, Task, Worker, serving
from ig_coordinator.rules import GROWN
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import CORRELATION, GROW, PROFILE, Crash, cancel, enqueue, job, logged_events, reclaim, until

pytestmark = needs_database


def grown(task: Task) -> list[Event]:
    seq = task.job["input"]["batch_seq"]
    payload = {"batch_seq": seq, "cause": "batch", "growth_run": 1, "concepts_total": seq, "concepts_minted": 1}
    payload |= {"concepts_merged": 0, "related_edges": 0, "growth_profile": PROFILE}
    return [(GROWN, f"batch:{seq}", payload)]


@pytest.fixture
def probe(url: str) -> Iterator[str]:
    """`url`, with a table `graph.probe` for the handlers' output."""
    with connect(url, "graph_migrator") as conn:
        conn.execute("CREATE TABLE graph.probe (key text PRIMARY KEY, attempt integer NOT NULL)")
    yield url


def worker(url: str, handler: Callable[[Task], None], **options: Any) -> Worker:
    graph = role_url(url, "graph")
    return Worker(graph, "graph", {GROW: handler}, validate=validate, **options)


def output(url: str) -> list[tuple[str, int]]:
    with connect(url) as conn:
        return conn.execute("SELECT key, attempt FROM graph.probe ORDER BY key").fetchall()


def state(url: str, job_id: str) -> tuple[str, str | None]:
    with connect(url) as conn:
        return conn.execute("SELECT status, error->>'code' FROM pipeline.jobs WHERE job_id = %s", (job_id,)).fetchone()


def test_a_worker_stopped_after_its_data_commit_leaves_one_output_and_one_event_after_the_retry(probe: str) -> None:
    def handler(task: Task) -> None:
        with task.conn.transaction():  # the output commits on its own, before the completion
            task.check()
            row = (task.job["scope"]["id"], task.job["attempt"])
            task.conn.execute("INSERT INTO graph.probe VALUES (%s, %s) ON CONFLICT (key) DO NOTHING", row)
        if task.job["attempt"] == 1:
            raise Crash
        with task.finish(grown(task)):
            pass

    with connect(probe, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(probe, handler) as first, pytest.raises(Crash):
        first.run_once()
    assert state(probe, job_id) == ("running", None)
    with connect(probe) as admin:
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    with worker(probe, handler) as second:
        assert second.run_once()
    assert output(probe) == [("1", 1)]  # the retry found the first attempt's output and kept it
    assert state(probe, job_id)[0] == "succeeded"
    (completion,) = logged_events(probe)
    assert completion["event_id"] == str(uuid.uuid5(uuid.UUID(job_id), f"{GROWN}|0"))


def test_a_job_finishes_when_it_completes_not_when_the_transaction_of_its_writes_began(url: str) -> None:
    def handler(task: Task) -> None:
        with task.conn.transaction():  # it completes inside the transaction of its writes, as the resolver does
            time.sleep(0.3)
            with task.finish(grown(task)):
                pass

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler) as first:
        assert first.run_once()
    [(took,)] = rows(
        url, "SELECT extract(epoch FROM finished_at - started_at) FROM pipeline.jobs WHERE job_id = %s", job_id
    )
    assert took >= 0.3


@pytest.mark.parametrize(("lose", "after"), [(reclaim, "queued"), (cancel, "cancelled")])
def test_a_lost_or_cancelled_lease_stops_the_handler_before_it_writes(
    probe: str, lose: Callable[[psycopg.Connection, str], None], after: str, caplog: pytest.LogCaptureFixture
) -> None:
    noticed: list[bool] = []
    writes: list[str] = []

    def handler(task: Task) -> None:
        with connect(probe) as admin:
            lose(admin, task.job["job_id"])
        noticed.append(task.lost.wait(2))  # the heartbeat runs every third of the 3 s lease
        with task.finish(grown(task)) as conn:
            writes.append("probe")
            conn.execute("INSERT INTO graph.probe VALUES ('1', 1)")

    with connect(probe, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(probe, handler, lease_seconds=3) as only:
        assert only.run_once()
    assert noticed == [True] and writes == []
    assert output(probe) == [] and logged_events(probe) == []
    assert state(probe, job_id)[0] == after
    assert worker_log(caplog) == ["lease lost; the job's uncommitted work is dropped"]


def test_a_worker_released_at_shutdown_hands_its_job_back_unspent_and_its_completion_is_refused(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    started, released = threading.Event(), threading.Event()

    def handler(task: Task) -> None:
        started.set()
        assert released.wait(10)
        with task.finish(grown(task)):  # too late: the job is no longer this worker's
            pass

    with connect(url, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    with worker(url, handler) as only:
        running = threading.Thread(target=only.run_once)
        running.start()
        assert started.wait(10)
        assert only.release()  # 11 §9, from the process's main thread
        released.set()
        running.join(10)
        assert not only.release()  # nothing runs any more
        assert not only.run_once()  # and a released worker claims nothing, though its job is queued again
    with connect(url) as admin:
        state = admin.execute("SELECT status, attempt, lease_owner FROM pipeline.jobs").fetchall()
    assert state == [("queued", 0, None)]
    assert logged_events(url) == []
    assert worker_log(caplog) == ["lease lost; the job's uncommitted work is dropped"]


def test_a_release_during_a_claim_sends_back_the_job_that_claim_takes(url: str) -> None:
    claiming, go, released = threading.Event(), threading.Event(), threading.Event()
    with connect(url, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    with worker(url, lambda task: released.wait(10)) as only:
        real = only.conn

        class Held:  # the claim reaches the database once the test lets it
            def execute(self, query: str, params: Any = None) -> Any:
                if "claim_job" in query:
                    claiming.set()
                    assert go.wait(10)
                return real.execute(query, params)

            def __getattr__(self, name: str) -> Any:
                return getattr(real, name)

        only.conn = Held()  # type: ignore[assignment]
        running = threading.Thread(target=only.run_once)
        running.start()
        assert claiming.wait(10)
        answers: list[bool] = []
        releasing = threading.Thread(target=lambda: answers.append(only.release()))
        releasing.start()
        releasing.join(0.5)  # a release that does not wait for the claim answers now, with nothing to send back
        go.set()
        releasing.join(10)
        released.set()
        running.join(10)
    assert answers == [True]  # 11 §9: the job the claim took goes back
    assert rows(url, "SELECT status, attempt, lease_owner FROM pipeline.jobs") == [("queued", 0, None)]


def test_the_heartbeat_does_not_hold_the_process_open(url: str) -> None:
    # after a release at shutdown the next beat may be a third of a lease away: the process exits without it
    daemon: list[bool] = []

    def handler(task: Task) -> None:
        daemon.extend(thread.daemon for thread in threading.enumerate() if thread.name == "heartbeat")

    with connect(url, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    with worker(url, handler) as one:
        assert one.run_once()
    assert daemon == [True]


@pytest.mark.parametrize("ending", ["SIGTERM", "KeyboardInterrupt"])
def test_serving_releases_every_worker_s_job_however_the_server_ends(url: str, ending: str) -> None:
    def default_action(signum: int, frame: object) -> None:  # in place of SIGTERM's, which would end the test run
        raise AssertionError("SIGTERM reached the process's default action, before the release")

    calls: list[str] = []
    previous = signal.signal(signal.SIGTERM, default_action)
    try:
        with worker(url, lambda task: None) as one, worker(url, lambda task: None) as two:
            one.release = lambda: calls.append("one") or False  # type: ignore[method-assign]
            two.release = lambda: calls.append("two") or False  # type: ignore[method-assign]
            with pytest.raises(SystemExit if ending == "SIGTERM" else KeyboardInterrupt), serving(one, two):
                if ending == "SIGTERM":  # uvicorn raises the signal it caught again once it returns
                    signal.raise_signal(signal.SIGTERM)
                raise KeyboardInterrupt  # SIGINT, raised inside uvicorn.run
        assert signal.getsignal(signal.SIGTERM) is default_action  # restored
    finally:
        signal.signal(signal.SIGTERM, previous)
    assert sorted(calls) == ["one", "two"]


def test_a_worker_loop_that_fails_ends_the_process(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    exits: list[int] = []
    monkeypatch.setattr(library.os, "_exit", exits.append)
    with worker(url, lambda task: None) as only:
        monkeypatch.setattr(only, "run_once", lambda: 1 / 0)  # an error the loop does not absorb
        only.start(0.01)
        assert until(lambda: exits == [1])


def test_a_failure_after_the_lease_is_lost_changes_nothing(url: str) -> None:
    def handler(task: Task) -> None:
        with connect(url) as admin:
            cancel(admin, task.job["job_id"])
        raise ValueError("after the cancel")

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler) as only:
        assert only.run_once()
    assert state(url, job_id) == ("cancelled", None)


def lease_expiry(url: str, job_id: str) -> datetime:
    with connect(url) as conn:
        return conn.execute("SELECT lease_expires_at FROM pipeline.jobs WHERE job_id = %s", (job_id,)).fetchone()[0]


def test_a_dropped_heartbeat_connection_is_logged_and_reopened(url: str, caplog: pytest.LogCaptureFixture) -> None:
    extended: list[bool] = []

    def handler(task: Task) -> None:
        with connect(url) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", (only.beat.info.backend_pid,))
        time.sleep(2.5)  # the beat at 1 s fails, the beat at 2 s reconnects (a third of the 3 s lease)
        extended.append(lease_expiry(url, task.job["job_id"]) > datetime.fromisoformat(task.job["lease_expires_at"]))
        with task.finish(grown(task)):
            pass

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler, lease_seconds=3) as only:
        assert only.run_once()
    assert extended == [True]
    assert state(url, job_id)[0] == "succeeded"
    assert worker_log(caplog) == ["heartbeat failed"]


def test_an_error_of_the_handler_s_own_sql_is_its_failure_not_a_lost_lease(url: str) -> None:
    def handler(task: Task) -> None:
        task.conn.execute("SELECT lastval()")  # object_not_in_prerequisite_state, as a stale owner gets

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler) as only:
        assert only.run_once()
    assert state(url, job_id) == ("queued", "internal_error")


def worker_log(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.message for r in caplog.records if r.name == "ig_common.worker"]


def test_a_stale_worker_s_output_rolls_back_with_its_refused_completion(
    probe: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(task: Task) -> None:
        with connect(probe) as admin:  # reclaimed and taken by another worker before this one's next heartbeat
            reclaim(admin, task.job["job_id"])
            admin.execute("UPDATE pipeline.jobs SET available_at = now()")
            assert admin.execute("SELECT pipeline.claim_job(%s, 'other', 60)", ([GROW],)).fetchone() != (None,)
        assert not task.lost.is_set()
        with task.finish(grown(task)) as conn:
            conn.execute("INSERT INTO graph.probe VALUES ('1', 1)")

    with connect(probe, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    with worker(probe, handler) as stale:
        assert stale.run_once()
    assert output(probe) == [] and logged_events(probe) == []
    with connect(probe) as admin:
        assert admin.execute("SELECT status, lease_owner FROM pipeline.jobs").fetchone() == ("running", "other")
    assert worker_log(caplog) == ["lease lost; the job's uncommitted work is dropped"]


def test_the_heartbeat_keeps_a_job_that_outlives_its_lease(url: str) -> None:
    reclaimed: list[int] = []
    extended: list[bool] = []

    def handler(task: Task) -> None:
        time.sleep(1.4)  # past the first beat, at a third of the 3 s lease
        extended.append(lease_expiry(url, task.job["job_id"]) > datetime.fromisoformat(task.job["lease_expires_at"]))
        time.sleep(2.6)  # longer than the lease in all
        with connect(url) as admin:
            reclaimed.append(admin.execute("SELECT pipeline.reclaim_expired_leases()").fetchone()[0])
        with task.finish(grown(task)):
            pass

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler, lease_seconds=3) as only:
        assert only.run_once()
    assert extended == [True] and reclaimed == [0]
    assert state(url, job_id)[0] == "succeeded"


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (JobFailed("upstream_timeout", "no answer in time", retryable=True), "queued", "upstream_timeout"),
        (JobFailed("profile_mismatch", "the profile changed " * 150, retryable=False), "dead", "profile_mismatch"),
        (ValueError("unexpected"), "queued", "internal_error"),
    ],
)
def test_a_handler_failure_is_recorded_and_retried_only_when_a_retry_can_succeed(
    url: str, failure: Exception, status: str, code: str
) -> None:
    def handler(task: Task) -> None:
        raise failure

    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1))
    with worker(url, handler) as only:
        assert only.run_once()
    assert state(url, job_id) == (status, code)
    logged_events(url)  # a dead job's event, with its error, validates: a message is at most 2,000 characters


def test_a_refused_event_or_an_unfinished_handler_is_retried_and_a_refused_job_fails_for_good(url: str) -> None:
    def refused(task: Task) -> None:
        with task.finish([(GROWN, "batch:1", {"batch_seq": 1})]):  # an incomplete payload
            pass

    def unfinished(task: Task) -> None:
        pass

    with connect(url, "coordinator") as coordinator:
        bad_input = job(3, key=None) | {"input": {}}
        jobs = enqueue(coordinator, job(1, key=None), job(2, key=None), bad_input)
    for handler in (refused, unfinished, refused):
        with worker(url, handler) as only:
            assert only.run_once()
    assert [state(url, job_id) for job_id in jobs] == [
        ("queued", "internal_error"),  # retryable, as every internal_error (10 §7)
        ("queued", "internal_error"),
        ("dead", "invalid_request"),
    ]
    assert [e["event_type"] for e in logged_events(url)] == ["pipeline.job.dead.v1"]


def test_completion_events_carry_ids_derived_from_the_job_and_its_correlation(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(task: Task) -> None:
        (completion,) = grown(task)
        with task.finish([completion, (GROWN, completion[1], completion[2] | {"growth_run": 2})]):
            pass

    trace = "00-" + "1" * 32 + "-" + "2" * 16 + "-01"
    with connect(url, "coordinator") as coordinator:
        (job_id,) = enqueue(coordinator, job(1) | {"traceparent": trace})
    with worker(url, handler) as only:
        assert only.run_once()
        assert not only.run_once()  # nothing left to claim
    first, second = logged_events(url)
    assert [first["event_id"], second["event_id"]] == [
        str(uuid.uuid5(uuid.UUID(job_id), f"{GROWN}|{ordinal}")) for ordinal in (0, 1)
    ]
    assert (first["producer"], first["causation_id"], first["correlation_id"]) == ("graph", job_id, CORRELATION)
    with connect(url) as admin:
        result = first["payload"]  # the job's result is the payload of its completion event, the first one
        assert admin.execute("SELECT status, result FROM pipeline.jobs").fetchone() == ("succeeded", result)
        assert result["growth_run"] == 1
        assert admin.execute("SELECT DISTINCT traceparent FROM pipeline.events").fetchall() == [(trace,)]
    assert worker_log(caplog) == []


def test_run_reopens_a_connection_the_database_dropped(url: str, caplog: pytest.LogCaptureFixture) -> None:
    done: list[str] = []
    stop = threading.Event()

    def handler(task: Task) -> None:
        with task.finish(grown(task)):
            pass
        done.append(task.job["job_id"])
        stop.set()

    guard = threading.Timer(30, stop.set)  # a broken loop ends the test instead of hanging it
    guard.start()
    with worker(url, handler) as only, connect(url) as admin, connect(url, "coordinator") as coordinator:
        admin.execute("SELECT pg_terminate_backend(%s)", (only.conn.info.backend_pid,))
        jobs = enqueue(coordinator, job(1))
        only.run(stop, poll_seconds=0.01)
    guard.cancel()
    assert done == list(jobs)
    assert worker_log(caplog) == ["the database is out of reach"]


def test_run_claims_only_while_ready_holds_and_asks_it_once_a_poll(url: str) -> None:  # 02 §9 (PL-96)
    seen: list[str] = []
    answers = iter([False, False, True])

    class Stop(threading.Event):
        def wait(self, timeout: float | None = None) -> bool:
            seen.append(f"wait {timeout}")
            return super().wait(timeout)

    stop = Stop()

    def ready() -> bool:
        seen.append("ready")
        return next(answers)

    def handler(task: Task) -> None:
        with task.finish(grown(task)):
            pass
        seen.append("job")
        stop.set()

    with connect(url, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    guard = threading.Timer(30, stop.set)  # a broken loop ends the test instead of hanging it
    guard.start()
    with worker(url, handler) as only:
        only.run(stop, poll_seconds=0.01, ready=ready)
    guard.cancel()
    assert seen == ["ready", "wait 0.01", "ready", "wait 0.01", "ready", "job"]  # a poll between two asks, no claim
    with connect(url) as admin:
        assert admin.execute("SELECT status, attempt FROM pipeline.jobs").fetchall() == [("succeeded", 1)]


def test_a_job_whose_dependency_is_away_goes_back_to_the_queue_unspent(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:  # 02 §7.2
    def handler(task: Task) -> None:
        raise library.Released("away")

    with connect(url, "coordinator") as coordinator:
        enqueue(coordinator, job(1))
    with worker(url, handler) as only:
        assert only.run_once()
    with connect(url) as admin:
        state = admin.execute("SELECT status, attempt, lease_owner FROM pipeline.jobs").fetchall()
    assert state == [("queued", 0, None)]
    assert worker_log(caplog) == ["a dependency is away; the job goes back to the queue unspent"]


def test_run_waits_for_jobs_until_stopped_and_each_worker_has_its_own_id(url: str) -> None:
    done: list[str] = []
    jobs: list[str] = []
    calls: list[tuple[bool, int]] = []  # each call of `after`: on the worker's connection, after how many jobs
    stop = threading.Event()

    def handler(task: Task) -> None:
        with task.finish(grown(task)):
            pass
        done.append(task.job["job_id"])

    def after(conn: object) -> None:  # stops at the first poll that finds no job after both
        calls.append((conn is one.conn, len(done)))
        if calls[-2:] == [(True, 2), (True, 2)]:
            stop.set()

    def arrive() -> None:
        with connect(url, "coordinator") as coordinator:
            jobs.extend(enqueue(coordinator, job(1), job(2)))

    late = threading.Timer(0.2, arrive)  # the loop polls an empty queue first
    guard = threading.Timer(30, stop.set)  # a broken loop ends the test instead of hanging it
    late.start()
    guard.start()
    with worker(url, handler) as one, worker(url, handler) as other:
        assert one.worker_id != other.worker_id
        one.run(stop, poll_seconds=0.01, after=after)
    late.join()
    guard.cancel()
    assert done == jobs and len(jobs) == 2
    assert (True, 1) in calls and calls[-2:] == [(True, 2), (True, 2)]  # after each job and each poll that finds none
