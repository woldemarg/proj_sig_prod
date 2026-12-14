"""The job worker loop (09 §4, §7): claim, heartbeat from a thread, run the handler, complete with events or fail.

A handler gets a `Task` and ends inside `task.finish(events)`: a transaction on the worker's connection in which it
writes its output and the job completes; the job's result is the payload of the first event, its completion event. A
lost lease stops it there, either before the transaction (the heartbeat saw the loss and set `task.lost`) or by
rolling the whole transaction back (`complete_job` refuses a stale owner). Output a handler commits earlier, in its
own transactions, must be idempotent (09 §7.1): a repeated job finds it. A handler signals a failure by raising
`JobFailed`; any other exception, its own SQL errors included, is a retryable `internal_error` (10 §7). A handler
that finds a dependency away raises `Released`: the job goes back to the queue with its attempt unspent, as at
shutdown (02 §7.2).

The worker holds two connections, one for the handler and one for the heartbeat thread; each is reopened after a drop.
A process that serves HTTP runs it with `start` and calls `release` once its server returns (11 §9). Given a
`ready` callable, the loop claims only while it holds (02 §9).
It validates the claimed job and the events it emits when given a `validate` callable (tests and CI, 10 §11).
`envelope` is the event envelope of every producer, a job's events or not.
"""

import contextlib
import dataclasses
import logging
import os
import signal
import socket
import sys
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import errors
from psycopg.types.json import Jsonb

Event = tuple[str, str, dict[str, Any]]  # event_type, subject, payload
Validate = Callable[[str, dict[str, Any]], None]  # contract name ("jobs", "events"), document; raises if refused
log = logging.getLogger("ig_common.worker")


class LeaseLost(Exception):
    """The job is no longer this worker's: reclaimed, cancelled or taken by another. Its uncommitted work is dropped."""


class JobFailed(Exception):
    """A failure with its error code (10 §7) and whether a retry can succeed."""

    def __init__(self, code: str, message: str, retryable: bool) -> None:
        super().__init__(message)
        self.code, self.retryable = code, retryable


class Released(Exception):
    """The job goes back to the queue with its attempt unspent (`pipeline.release_job`), as at shutdown: a dependency
    it needs is away, which no attempt of its own can mend (02 §7.2)."""


@dataclasses.dataclass
class Task:
    job: dict[str, Any]
    conn: psycopg.Connection
    lost: threading.Event
    producer: str
    worker_id: str
    validate: Validate | None
    finished: bool = False

    def check(self) -> None:
        """Raise `LeaseLost` once the heartbeat has found the lease gone; call it before each write."""
        if self.lost.is_set():
            raise LeaseLost(self.job["job_id"])

    @contextlib.contextmanager
    def finish(self, events: Sequence[Event], result: dict[str, Any] | None = None) -> Iterator[psycopg.Connection]:
        """A transaction for the handler's last writes; on a clean exit the job completes in it with `events`.

        The first event is the job's completion event: its payload is the job's result (10 §2). A job type with no
        completion event gives its `result` instead (10 §5.1).
        """
        self.check()
        envelopes = [self._envelope(ordinal, *event) for ordinal, event in enumerate(events)]
        for envelope in envelopes:
            _checked(self.validate, "events", envelope, "internal_error", retryable=True)
        if envelopes:
            result = envelopes[0]["payload"]
        with self.conn.transaction():
            yield self.conn
            try:
                self.conn.execute(
                    "SELECT pipeline.complete_job(%s, %s, %s, %s::jsonb[])",
                    (
                        self.job["job_id"],
                        self.worker_id,
                        None if result is None else Jsonb(result),
                        [Jsonb(e) for e in envelopes],
                    ),
                )
            except errors.ObjectNotInPrerequisiteState as refused:  # not the owner any more (09 §3.1)
                raise LeaseLost(self.job["job_id"]) from refused
        self.finished = True

    def _envelope(self, ordinal: int, event_type: str, subject: str, payload: dict[str, Any]) -> dict[str, Any]:
        """The id is UUIDv5 in the job's namespace, so a repeated completion repeats it."""
        job = self.job
        event = envelope(
            event_type,
            subject,
            payload,
            producer=self.producer,
            corpus_id=job["corpus_id"],
            correlation_id=job["correlation_id"],
            causation_id=job["job_id"],
            event_id=str(uuid.uuid5(uuid.UUID(job["job_id"]), f"{event_type}|{ordinal}")),
        )
        if job.get("traceparent"):
            event["traceparent"] = job["traceparent"]
        return event


def envelope(
    event_type: str,
    subject: str,
    payload: dict[str, Any],
    *,
    producer: str,
    corpus_id: str,
    correlation_id: str,
    causation_id: str,
    event_id: str | None = None,
) -> dict[str, Any]:
    """An event as `pipeline.publish_event` takes it (10 §6.1), occurring now; a random id unless `event_id` is
    given."""
    return {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "producer": producer,
        "corpus_id": corpus_id,
        "subject": subject,
        "correlation_id": correlation_id,
        "causation_id": causation_id,
        "payload": payload,
    }


Handler = Callable[[Task], None]


def _checked(validate: Validate | None, contract: str, document: dict[str, Any], code: str, retryable: bool) -> None:
    if validate is None:
        return
    try:
        validate(contract, document)
    except Exception as refused:  # the message names the contract only: a document may hold text
        raise JobFailed(code, f"the {contract} contract refuses it", retryable) from refused


class Worker:
    """Runs jobs of the types in `handlers` one at a time; use it as a context manager to close its connections."""

    def __init__(
        self,
        url: str,
        producer: str,
        handlers: Mapping[str, Handler],
        lease_seconds: int | None = None,
        validate: Validate | None = None,
    ) -> None:
        self.url, self.producer, self.handlers = url, producer, handlers
        self.lease_seconds, self.validate = lease_seconds, validate
        # Unique per worker: a lease is fenced by this id alone, so no two workers may share it.
        self.worker_id = f"{producer}@{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self.conn = psycopg.connect(url, autocommit=True)
        self.beat = psycopg.connect(url, autocommit=True)
        self.current: str | None = None  # the job being run
        self.stopping = threading.Event()
        self.claiming = threading.Lock()  # `release` waits for a claim in flight, so it sees the job claimed

    def __enter__(self) -> "Worker":
        return self

    def __exit__(self, *exc: object) -> None:
        self.conn.close()
        self.beat.close()

    def run(
        self,
        stop: threading.Event,
        poll_seconds: float = 1.0,
        after: Callable[[psycopg.Connection], object] | None = None,
        ready: Callable[[], bool] | None = None,
    ) -> None:
        """Take jobs until `stop` is set, claiming only while `ready` holds (asked before each attempt to claim),
        waiting `poll_seconds` whenever it does not, none is claimable or the database is out of reach, and call
        `after` with the worker's connection after each round. A connection the database dropped is reopened; a job it
        dropped mid-way is reclaimed when its lease expires."""
        while not stop.is_set():
            try:
                if self.conn.closed:
                    self.conn = psycopg.connect(self.url, autocommit=True)
                worked = (ready is None or ready()) and self.run_once()
                if after is not None:
                    after(self.conn)
                if worked:
                    continue
            except psycopg.OperationalError:
                log.warning("the database is out of reach", exc_info=True)
            stop.wait(poll_seconds)

    def start(
        self,
        poll_seconds: float,
        after: Callable[[psycopg.Connection], object] | None = None,
        ready: Callable[[], bool] | None = None,
    ) -> None:
        """`run` on a daemon thread beside the process's HTTP server (plan decision 11) until `release`. An error the
        loop does not absorb ends the process, so that it is restarted rather than serve without a worker."""

        def loop() -> None:
            try:
                self.run(self.stopping, poll_seconds, after, ready)
            except Exception:
                log.exception("the worker stopped")
                os._exit(1)

        threading.Thread(target=loop, name="worker", daemon=True).start()

    def release(self) -> bool:
        """At shutdown (11 §9): no further claim, and the job being run, if any, back to the queue with its attempt
        unspent; its handler's completion is then refused. True if a job went back."""
        with self.claiming:
            self.stopping.set()
            job_id = self.current
        if job_id is None:
            return False
        with psycopg.connect(self.url, autocommit=True) as conn:
            [(released,)] = conn.execute("SELECT pipeline.release_job(%s, %s)", (job_id, self.worker_id)).fetchall()
        return bool(released)

    def run_once(self) -> bool:
        """Claim one job and run it to completion or failure; False if none was claimable or the worker was
        released."""
        claimed = "SELECT pipeline.claim_job(%s, %s, %s)"
        with self.claiming:
            if self.stopping.is_set():
                return False
            [(job,)] = self.conn.execute(claimed, (list(self.handlers), self.worker_id, self.lease_seconds)).fetchall()
            if job is None:
                return False
            self.current = job["job_id"]
        context = {"job_id": job["job_id"], "corpus_id": job["corpus_id"], "correlation_id": job["correlation_id"]}
        lease = datetime.fromisoformat(job["lease_expires_at"]) - datetime.fromisoformat(job["started_at"])
        lost, stop = threading.Event(), threading.Event()
        beat = (job["job_id"], lease.total_seconds() / 3, stop, lost)
        # a daemon: after a release at shutdown, the process does not wait for the next beat to find the lease gone
        heart = threading.Thread(target=self._heartbeat, args=beat, name="heartbeat", daemon=True)
        heart.start()
        try:
            _checked(self.validate, "jobs", job, "invalid_request", retryable=False)
            task = Task(job, self.conn, lost, self.producer, self.worker_id, self.validate)
            self.handlers[job["job_type"]](task)
            if not task.finished:
                raise JobFailed("internal_error", "the handler returned without finishing", retryable=True)
        except LeaseLost:
            log.warning("lease lost; the job's uncommitted work is dropped", extra=context)
        except Released:
            log.warning("a dependency is away; the job goes back to the queue unspent", extra=context)
            self.conn.execute("SELECT pipeline.release_job(%s, %s)", (job["job_id"], self.worker_id))
        except JobFailed as failure:
            self._fail(job, failure.code, str(failure), failure.retryable, context)
        except Exception as failure:
            log.exception("job failed", extra=context)
            self._fail(job, "internal_error", type(failure).__name__, True, context)
        finally:
            stop.set()
            heart.join()
            self.current = None
        return True

    def _fail(self, job: dict[str, Any], code: str, message: str, retryable: bool, context: dict[str, str]) -> None:
        error = {
            "code": code,
            "message": message[:2000],
            "retryable": retryable,
            "correlation_id": job["correlation_id"],
        }
        try:
            self.conn.execute("SELECT pipeline.fail_job(%s, %s, %s)", (job["job_id"], self.worker_id, Jsonb(error)))
        except errors.ObjectNotInPrerequisiteState:
            log.warning("lease lost before the failure was recorded", extra=context)

    def _heartbeat(self, job_id: str, every: float, stop: threading.Event, lost: threading.Event) -> None:
        while not stop.wait(every):
            try:
                if self.beat.closed:  # dropped at an earlier beat: reopen it, or every later job loses its lease
                    self.beat = psycopg.connect(self.url, autocommit=True)
                [(alive,)] = self.beat.execute(
                    "SELECT pipeline.heartbeat(%s, %s, %s)", (job_id, self.worker_id, self.lease_seconds)
                ).fetchall()
            except psycopg.Error:  # the next beat tries again; meanwhile the lease may expire, and complete_job fences
                log.warning("heartbeat failed", extra={"job_id": job_id}, exc_info=True)
                continue
            if not alive:
                lost.set()
                return


@contextlib.contextmanager
def serving(*workers: Worker) -> Iterator[None]:
    """The process's HTTP server runs inside; each worker's `release` follows however it ends, also when another's
    fails. uvicorn raises the signal it caught again once it returns, and SIGTERM's default action would end the
    process before the releases: inside, SIGTERM ends it as `SystemExit`."""
    previous = signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    try:
        with contextlib.ExitStack() as releases:
            for worker in workers:
                releases.callback(worker.release)
            yield
    finally:
        signal.signal(signal.SIGTERM, previous)
