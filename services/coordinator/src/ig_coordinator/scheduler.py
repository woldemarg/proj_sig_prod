"""The scheduler loop (09 §6): per corpus, the events above the scheduler's cursor go through the trigger table.

A pass over one corpus is one transaction. It takes the corpus's advisory lock, so another replica skips the corpus;
reads the events above the cursor in order; enqueues what the rules ask for; and moves the cursor. The cursor
therefore never passes an event whose jobs are not enqueued: a pass stopped part-way commits nothing, and the next
pass reads the same events again. No separate reconcile is needed (IM-10).
"""

import logging
import threading
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from ig_coordinator.rules import COALESCED, JOB_TYPES, Action, Event, Key, Raise, evaluate

CONSUMER = "scheduler"
# The profile kinds of coalesced job types: `_apply` cannot raise a queued job's scope yet, so a corpus may not bind
# them (IM-17).
UNSUPPORTED_KINDS = frozenset(JOB_TYPES[job_type][0] for job_type in COALESCED)
log = logging.getLogger("ig_coordinator.scheduler")


class Store:
    """The rules' lookups over one corpus, read in the pass's transaction."""

    def __init__(self, conn: psycopg.Connection, corpus_id: str) -> None:
        self.conn, self.corpus_id = conn, corpus_id

    def bound(self, kind: str) -> str | None:
        query = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s AND kind = %s"
        row = self.conn.execute(query, (self.corpus_id, kind)).fetchone()
        return row[0] if row else None

    def latest(self, event_type: str, **fields: Any) -> dict[str, Any] | None:
        """ponytail: scans the corpus's events of one type; a payload index when logs get long."""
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
    if isinstance(action, Raise):  # no corpus binds the profile of a coalesced job type (UNSUPPORTED_KINDS)
        raise NotImplementedError("raising a coalesced job's scope arrives with the first such profile (Stage 6)")
    conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(action.job),))


def schedule(conn: psycopg.Connection, corpus_id: str) -> int:
    """One pass over a corpus on an autocommit connection; the number of events read, 0 if another replica holds it."""
    with conn.transaction():
        lock = "SELECT pg_try_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext(%s))"
        [(locked,)] = conn.execute(lock, (corpus_id,)).fetchall()
        if not locked:
            return 0
        query = "SELECT event_seq FROM pipeline.consumer_cursors WHERE consumer = %s AND corpus_id = %s"
        row = conn.execute(query, (CONSUMER, corpus_id)).fetchone()
        # ponytail: a pass reads the corpus's whole backlog, and a failing event repeats all of it at every poll; a
        # LIMIT keeps the cursor's meaning, add it when per-document events arrive (Stage 1).
        events = conn.execute(
            "SELECT event_seq, event_id::text, event_type, correlation_id::text, payload, traceparent, campaign_id"
            " FROM pipeline.events WHERE corpus_id = %s AND event_seq > %s ORDER BY event_seq",
            (corpus_id, row[0] if row else 0),
        ).fetchall()
        store = Store(conn, corpus_id)
        for _, event_id, event_type, correlation_id, payload, traceparent, campaign_id in events:
            # ponytail: no API writes a campaign event before Stage 3. One written by hand fails this corpus's
            # pass at every poll; deleting that row recovers. Skipping it here would hide it from Stage 3.
            if campaign_id:  # their jobs carry the campaign and skip the batch join (09 §8, rule 2)
                raise NotImplementedError("events of campaign jobs are scheduled from Stage 3, with the first campaign")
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


def _poll(conn: psycopg.Connection) -> None:
    for (corpus_id,) in conn.execute("SELECT corpus_id FROM pipeline.corpora WHERE status = 'active'").fetchall():
        try:
            schedule(conn, corpus_id)
        except Exception:  # the pass rolled back: its corpus is retried at the next poll, the others go on
            log.exception("scheduler pass failed", extra={"corpus_id": corpus_id})
    conn.execute("SELECT pipeline.reclaim_expired_leases()")


def run(url: str, stop: threading.Event, poll_seconds: float = 1.0) -> None:
    """The loop of 09 §6 until `stop` is set: a pass per active corpus, then the reclaim of expired leases. A
    connection the database dropped is reopened at the next poll. ponytail: timers fire from Stage 3, which binds
    their first profiles; `rules.fire_timer` decides them."""
    conn: psycopg.Connection | None = None
    while not stop.is_set():
        try:
            if conn is None or conn.closed:
                conn = psycopg.connect(url, autocommit=True)
            _poll(conn)
        except Exception:  # a dropped connection or any other failure: the next poll tries again
            log.exception("scheduler poll failed")
        stop.wait(poll_seconds)
    if conn is not None:
        conn.close()
