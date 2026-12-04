"""Jobs and events on a seeded database (the `url` fixture): corpus `c` with one registered growth profile."""

import hashlib
import uuid
from typing import Any

import psycopg
from contracts import validator
from pgtest import connect
from psycopg.types.json import Jsonb

PROFILE = "growth:test@" + hashlib.sha256(b"{}").hexdigest()[:12]
GROW = "graph.grow_latent"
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
