"""The scheduler loop (09 §6): per corpus, the events above the scheduler's cursor go through the trigger table.

A pass over one corpus is one transaction. It takes the corpus's advisory lock, so another replica skips the corpus;
reads the events above the cursor in order; enqueues what the rules ask for; and moves the cursor. A pass stopped
part-way commits nothing, and the next pass reads the same events. Reconcile is a pass from the start of the log:
evaluating an event again asks for nothing new (`rules`), so the queue converges to the trigger table whatever a
crash lost. ponytail: it reads the whole log of a corpus; page it, or start from a watermark, when logs get long.
"""

import threading
import time
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from ig_coordinator.rules import Action, Event, Key, Raise, evaluate

CONSUMER = "scheduler"


class Store:
    """The rules' lookups over one corpus, read in the pass's transaction."""

    def __init__(self, conn: psycopg.Connection, corpus_id: str) -> None:
        self.conn, self.corpus_id = conn, corpus_id

    def bound(self, kind: str) -> str | None:
        query = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s AND kind = %s"
        row = self.conn.execute(query, (self.corpus_id, kind)).fetchone()
        return row[0] if row else None

    def latest(self, event_type: str, **fields: Any) -> dict[str, Any] | None:
        query = (
            "SELECT payload FROM pipeline.events WHERE corpus_id = %s AND event_type = %s AND campaign_id IS NULL"
            " AND payload @> %s ORDER BY event_seq DESC LIMIT 1"
        )
        row = self.conn.execute(query, (self.corpus_id, event_type, Jsonb(fields))).fetchone()
        return row[0] if row else None

    def key(self, ordering_key: str) -> Key:
        query = (
            "SELECT max(sequence), (array_agg(job_id::text) FILTER (WHERE status = 'queued'))[1],"
            " coalesce(bool_or(status = 'running'), false) FROM pipeline.jobs WHERE ordering_key = %s"
        )
        [(highest, queued, running)] = self.conn.execute(query, (ordering_key,)).fetchall()
        return Key(highest, queued, running)


def _apply(conn: psycopg.Connection, action: Action) -> None:
    if isinstance(action, Raise):  # no M1 corpus binds the profile of a coalesced job type (09 §6.1)
        raise NotImplementedError("raising a coalesced job's scope arrives with the first such profile (Stage 6)")
    conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(action.job),))


def schedule(conn: psycopg.Connection, corpus_id: str, reconcile: bool = False) -> int:
    """One pass over a corpus on an autocommit connection; the number of events read, 0 if another replica holds it."""
    with conn.transaction():
        lock = "SELECT pg_try_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext(%s))"
        [(locked,)] = conn.execute(lock, (corpus_id,)).fetchall()
        if not locked:
            return 0
        start = 0
        if not reconcile:
            query = "SELECT event_seq FROM pipeline.consumer_cursors WHERE consumer = %s AND corpus_id = %s"
            row = conn.execute(query, (CONSUMER, corpus_id)).fetchone()
            start = row[0] if row else 0
        events = conn.execute(
            "SELECT event_seq, event_id::text, event_type, correlation_id::text, payload, traceparent"
            " FROM pipeline.events WHERE corpus_id = %s AND event_seq > %s ORDER BY event_seq",
            (corpus_id, start),
        ).fetchall()
        store = Store(conn, corpus_id)
        for _, event_id, event_type, correlation_id, payload, traceparent in events:
            event = Event(event_id, event_type, corpus_id, correlation_id, payload, traceparent)
            for action in evaluate(event, store):
                _apply(conn, action)
        if events:
            conn.execute(
                "INSERT INTO pipeline.consumer_cursors (consumer, corpus_id, event_seq) VALUES (%s, %s, %s)"
                " ON CONFLICT (consumer, corpus_id) DO UPDATE SET event_seq = excluded.event_seq, updated_at = now()",
                (CONSUMER, corpus_id, events[-1][0]),
            )
        return len(events)


def run(url: str, stop: threading.Event, poll_seconds: float = 1.0, reconcile_seconds: float = 300.0) -> None:
    """The loop of 09 §6 until `stop` is set: a pass per active corpus, a reconcile at start-up and then every
    `reconcile_seconds`, and the reclaim of expired leases. ponytail: timers fire from Stage 3, which binds their
    first profiles; `rules.fire_timer` decides them."""
    with psycopg.connect(url, autocommit=True) as conn:
        due = time.monotonic()
        while not stop.is_set():
            reconcile = time.monotonic() >= due
            if reconcile:
                due = time.monotonic() + reconcile_seconds
            for (corpus_id,) in conn.execute(
                "SELECT corpus_id FROM pipeline.corpora WHERE status = 'active'"
            ).fetchall():
                schedule(conn, corpus_id, reconcile)
            conn.execute("SELECT pipeline.reclaim_expired_leases()")
            stop.wait(poll_seconds)
