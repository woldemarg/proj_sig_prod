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
from contracts import validator
from ig_coordinator import scheduler
from pgtest import connect
from psycopg.types.json import Jsonb

PROFILE = "growth:test@" + hashlib.sha256(b"{}").hexdigest()[:12]
GROW = "graph.grow_latent"
SEALED = "ingestion.batch.sealed.v1"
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


def seal(url: str, corpus_id: str, seq: int) -> None:
    """The stub sealer: the batch row and its sealed event in one transaction, as `ingestion` (02 §7.3)."""
    with connect(url, "ingestion") as conn, conn.transaction():
        [(batch_id,)] = conn.execute(
            "INSERT INTO ingestion.batches (corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired,"
            " documents) VALUES (%s, %s, 'sealed', now(), 3, 0, 1) RETURNING batch_id::text",
            (corpus_id, seq),
        ).fetchall()
        correlation = str(uuid.uuid4())
        event = {
            "event_id": str(uuid.uuid4()),
            "event_type": SEALED,
            "occurred_at": datetime.now(UTC).isoformat(),
            "producer": "ingestion",
            "corpus_id": corpus_id,
            "subject": f"batch:{seq}",
            "correlation_id": correlation,
            "causation_id": correlation,
            "payload": {
                "batch_id": batch_id,
                "batch_seq": seq,
                "chunks_added": 3,
                "chunks_retired": 0,
                "documents": 1,
                "chunking_profile": f"chunking:stub@{STUB}",
                "embedding_profile": f"embedding:stub@{STUB}",
            },
        }
        validator("events").validate(event)
        conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),))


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
    conninfo = psycopg.conninfo.make_conninfo(url, options="-c role=coordinator", application_name=LOOP)
    loop = threading.Thread(target=scheduler.run, args=(conninfo, stop, 0.02))
    loop.start()
    try:
        yield
    finally:
        stop.set()
        loop.join(10)
    assert not loop.is_alive()
