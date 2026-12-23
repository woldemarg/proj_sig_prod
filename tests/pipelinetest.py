"""Jobs and events on a seeded database (the `url` fixture): corpus `c` with one registered growth profile."""

import contextlib
import hashlib
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest
from contracts import validator
from ig_coordinator import scheduler
from ig_coordinator.rules import DETECT, SEALED
from pgtest import connect, role_url
from psycopg.types.json import Jsonb

PROFILE = "growth:test@" + hashlib.sha256(b"{}").hexdigest()[:12]
GROW, PUBLISH = "graph.grow_latent", "graph.publish_epoch"
STUB = "000000000000"
CORRELATION = str(uuid.uuid4())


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


def enqueue(conn: psycopg.Connection, *jobs: dict[str, Any]) -> list[str]:
    return [str(conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(j),)).fetchone()[0]) for j in jobs]


def logged_events(url: str) -> list[dict[str, Any]]:
    """The corpus's event log as a consumer reads it, each event validated against the event contract."""
    with connect(url, "navigation") as conn:
        rows = [r for (r,) in conn.execute("SELECT to_jsonb(e) FROM pipeline_api.events_v1 e ORDER BY event_seq")]
    for row in rows:
        validator("events").validate(row)
    return rows


def envelope(event_type: str, subject: str, payload: dict[str, Any], corpus_id: str = "c") -> dict[str, Any]:
    """A new event, validated against the event contract; its producer is the service its type names first."""
    event = {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": event_type.split(".")[0],
        "corpus_id": corpus_id,
        "subject": subject,
        "correlation_id": str(uuid.uuid4()),
        "causation_id": str(uuid.uuid4()),
        "payload": payload,
    }
    validator("events").validate(event)
    return event


def publish(url: str, event: dict[str, Any]) -> int:
    """Appends `event` as its producer; returns its sequence number."""
    with connect(url, event["producer"]) as conn:
        [(seq,)] = conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),)).fetchall()
    return int(seq)


def bind(url: str, corpus: str = "c", name: str = "test", **profiles: str | dict[str, Any]) -> dict[str, str]:
    """Corpus `corpus` binds a profile of each kind, as `coordinator`: an id as given, or a configuration registered
    under `name` first. The ids by kind."""
    ids = {}
    with connect(url, "coordinator") as conn:
        for kind, profile in profiles.items():
            if isinstance(profile, dict):
                given = (kind, name, Jsonb(profile))
                [(profile,)] = conn.execute("SELECT pipeline.register_profile(%s, %s, %s)", given).fetchall()
            bound = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES (%s, %s, %s)"
            conn.execute(bound, (corpus, kind, profile))
            ids[kind] = profile
    return ids


def sealed_event(seq: int, corpus_id: str = "c", batch_id: str | None = None) -> dict[str, Any]:
    """Batch `seq`'s sealed event: three chunks of one document, under stub profiles."""
    payload = {"batch_id": batch_id or str(uuid.uuid4()), "batch_seq": seq, "chunks_added": 3, "chunks_retired": 0}
    payload |= {
        "documents": 1,
        "chunking_profile": f"chunking:stub@{STUB}",
        "embedding_profile": f"embedding:stub@{STUB}",
    }
    return envelope(SEALED, f"batch:{seq}", payload, corpus_id)


def seal(url: str, corpus_id: str, seq: int) -> None:
    """The stub sealer: the batch row and its sealed event in one transaction, as `ingestion` (02 §7.3)."""
    with connect(url, "ingestion") as conn, conn.transaction():
        [(batch_id,)] = conn.execute(
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES (%s, %s, 'sealed', now(), 3, 0, 1) RETURNING batch_id::text",
            (corpus_id, seq),
        ).fetchall()
        conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(sealed_event(seq, corpus_id, batch_id)),))


class Crash(BaseException):
    """The process dies here: nothing of the worker runs after it, not even its error handling."""


def once(monkeypatch: pytest.MonkeyPatch, owner: Any, name: str) -> threading.Event:
    """`owner.name` raises `Crash` when its first call returns, so that its caller stops before it commits, as when
    its process dies; the event is set by then. Later calls pass through."""
    original, crashed = getattr(owner, name), threading.Event()

    def crash(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        if not crashed.is_set():
            crashed.set()
            raise Crash
        return result

    monkeypatch.setattr(owner, name, crash)
    return crashed


def reclaim(admin: psycopg.Connection, job_id: str) -> None:
    """The lease runs out and the scheduler reclaims the job."""
    admin.execute("UPDATE pipeline.jobs SET lease_expires_at = now() - interval '1 s' WHERE job_id = %s", (job_id,))
    assert admin.execute("SELECT pipeline.reclaim_expired_leases()").fetchone() == (1,)


def claim_run(url: str) -> str:
    """A run's job, claimed by an analytics worker that then stops; its id."""
    with connect(url, "analytics") as worker:
        [(claimed,)] = worker.execute("SELECT pipeline.claim_job(%s, 'w', 60)", ([DETECT],)).fetchall()
    return str(claimed["job_id"])


def cancel(admin: psycopg.Connection, job_id: str) -> None:
    """What `pipeline.cancel_job` does to the row (09 §4), which it refuses for an ordered job such as these tests'."""
    cancelled = "UPDATE pipeline.jobs SET status = 'cancelled', finished_at = now(), lease_expires_at = NULL"
    admin.execute(cancelled + " WHERE job_id = %s", (job_id,))


def until(condition: Callable[[], bool], seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


LOOP = "scheduler-under-test"


@contextlib.contextmanager
def running(url: str) -> Iterator[None]:
    """`scheduler.run` on a thread as `coordinator`, polling every 20 ms; stopped on exit."""
    stop = threading.Event()
    conninfo = role_url(url, "coordinator", application_name=LOOP)
    loop = threading.Thread(target=scheduler.run, args=(conninfo, stop, 0.02))
    loop.start()
    try:
        yield
    finally:
        stop.set()
        loop.join(10)
    assert not loop.is_alive()
