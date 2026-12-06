"""The scheduler loop (09 §6): per corpus, the unread events go through the trigger table.

A pass over one corpus is one transaction. It takes the corpus's advisory lock, so another replica skips the corpus;
reads the unread events in order; enqueues what the rules ask for; and moves the read's position. A position
therefore never passes an event whose jobs are not enqueued: a pass stopped part-way commits nothing, and the next
pass reads the same events again. No separate reconcile is needed (IM-10).

Each event is consumed by one of two reads (PL-19). While a campaign is open, the pass reads only the campaign's
events, above its `event_position`, and the corpus cursor stays where it is: no normal job is created beside the
campaign. Its first event is its switch, so the corpus binds `to_profile` before the pass evaluates it; its epoch's
event is its last, which closes it, and what the rules derive from that event is normal work (09 §8, rules 4 and 6).
While none is open, the pass reads above the corpus cursor and skips each campaign's events, which its read consumed;
a pass that closes a campaign goes on to that read, so the events the campaign held are scheduled in the same pass.
"""

import logging
import threading
import uuid
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

from ig_coordinator.rules import CAMPAIGN, COALESCED, EPOCH, JOB_TYPES, Action, Event, Key, Raise, evaluate

CONSUMER = "scheduler"
Cursor = psycopg.Cursor[tuple[Any, ...]]
LOCK = "SELECT pg_try_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext(%s))"
HOLD = "SELECT pg_advisory_xact_lock(hashtext('pipeline.scheduler'), hashtext(%s))"  # waits for a pass to end
OPEN = """
SELECT campaign_id::text, kind, to_profile, event_position FROM pipeline.campaigns
WHERE corpus_id = %s AND status = 'running'
"""
EVENTS = """
SELECT event_seq, event_id::text, event_type, correlation_id::text, payload, traceparent, campaign_id::text
FROM pipeline.events WHERE corpus_id = %s AND event_seq > %s AND (%s::uuid IS NULL OR campaign_id = %s::uuid)
ORDER BY event_seq
"""
REBIND = """
UPDATE pipeline.corpus_profiles SET profile_id = %(to)s, bound_at = now()
WHERE corpus_id = %(corpus)s AND kind = %(kind)s AND profile_id <> %(to)s
"""
CLOSE = """
UPDATE pipeline.campaigns c SET status = 'completed', event_position = %(position)s,
    jobs_succeeded = (SELECT count(*) FROM pipeline.jobs j WHERE j.campaign_id = c.campaign_id)
WHERE campaign_id = %(campaign)s::uuid
RETURNING jobs_succeeded
"""  # a campaign with a job not succeeded has no epoch event yet: every one of its jobs succeeded
KINDS = {"regrow": "growth", "reresolve": "resolution", "restructure": "structural"}  # what each campaign rebinds
# The profile kinds of coalesced job types: `_apply` cannot raise a queued job's scope yet, so a corpus may not bind
# them (IM-17).
UNSUPPORTED_KINDS = frozenset(JOB_TYPES[job_type][0] for job_type in COALESCED)
log = logging.getLogger("ig_coordinator.scheduler")


class Store:
    """The rules' lookups over one corpus, read in the pass's transaction."""

    def __init__(self, cur: Cursor, corpus_id: str) -> None:
        self.cur, self.corpus_id = cur, corpus_id

    def bound(self, kind: str) -> str | None:
        query = "SELECT profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s AND kind = %s"
        row = self.cur.execute(query, (self.corpus_id, kind)).fetchone()
        return row[0] if row else None

    def latest(self, event_type: str, **fields: Any) -> dict[str, Any] | None:
        """ponytail: scans the corpus's events of one type; a payload index when logs get long."""
        query = (
            "SELECT payload FROM pipeline.events WHERE corpus_id = %s AND event_type = %s AND campaign_id IS NULL"
            " AND payload @> %s ORDER BY event_seq DESC LIMIT 1"
        )
        row = self.cur.execute(query, (self.corpus_id, event_type, Jsonb(fields))).fetchone()
        return row[0] if row else None

    def key(self, ordering_key: str) -> Key:
        query = (
            "SELECT max(sequence), (array_agg(job_id::text) FILTER (WHERE status = 'queued'))[1],"
            " coalesce(bool_or(status = 'running'), false) FROM pipeline.jobs WHERE ordering_key = %s"
        )
        [(highest, queued, running)] = self.cur.execute(query, (ordering_key,)).fetchall()
        return Key(highest, queued, running)


def _apply(cur: Cursor, action: Action) -> None:
    if isinstance(action, Raise):  # no corpus binds the profile of a coalesced job type (UNSUPPORTED_KINDS)
        raise NotImplementedError("raising a coalesced job's scope arrives with the first such profile (Stage 6)")
    cur.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(action.job),))


def schedule(conn: psycopg.Connection[Any], corpus_id: str) -> int:
    """One pass over a corpus on an autocommit connection, or as a savepoint of a transaction that holds the corpus's
    lock; the number of events read, 0 if another replica holds it."""
    cur = conn.cursor(row_factory=tuple_row)  # a caller's connection may make rows of another kind
    with conn.transaction():
        [(locked,)] = cur.execute(LOCK, (corpus_id,)).fetchall()
        if not locked:
            return 0
        read = 0
        if campaign := cur.execute(OPEN, (corpus_id,)).fetchone():
            read, closed = _campaign_pass(cur, corpus_id, *campaign)
            if not closed:  # the corpus cursor stays where it is
                return read
        query = "SELECT event_seq FROM pipeline.consumer_cursors WHERE consumer = %s AND corpus_id = %s"
        row = cur.execute(query, (CONSUMER, corpus_id)).fetchone()
        # ponytail: a pass reads the corpus's whole backlog, and a failing event repeats all of it at every poll; a
        # LIMIT keeps the cursor's meaning, add it when per-document events arrive (Stage 1).
        events = cur.execute(EVENTS, (corpus_id, row[0] if row else 0, None, None)).fetchall()
        store = Store(cur, corpus_id)
        for _, event_id, event_type, correlation_id, payload, traceparent, campaign_id in events:
            if campaign_id is None:  # a campaign's events were its read's
                for action in evaluate(
                    Event(event_id, event_type, corpus_id, correlation_id, payload, traceparent), store
                ):
                    _apply(cur, action)
        if events:
            cur.execute(
                "INSERT INTO pipeline.consumer_cursors (consumer, corpus_id, event_seq) VALUES (%s, %s, %s)"
                " ON CONFLICT (consumer, corpus_id) DO UPDATE SET event_seq = excluded.event_seq, updated_at = now()",
                (CONSUMER, corpus_id, events[-1][0]),
            )
        return read + len(events)


def _campaign_pass(cur: Cursor, corpus_id: str, campaign: str, kind: str, to: str, position: int) -> tuple[int, bool]:
    """The campaign's read (09 §6, §8): its events above its position; the first rebinds, the epoch's closes it.
    The number of events read, and whether it closed the campaign."""
    events = cur.execute(EVENTS, (corpus_id, position, campaign, campaign)).fetchall()
    if events:  # the switch event is the first: its rules find `to_profile` bound
        cur.execute(REBIND, {"to": to, "corpus": corpus_id, "kind": KINDS[kind]})
    store = Store(cur, corpus_id)
    for seq, event_id, event_type, correlation_id, payload, traceparent, _ in events:
        last = event_type == EPOCH  # what follows the campaign's epoch is normal work
        event = Event(event_id, event_type, corpus_id, correlation_id, payload, traceparent, None if last else campaign)
        for action in evaluate(event, store):
            _apply(cur, action)
        if last:
            [(succeeded,)] = cur.execute(CLOSE, {"position": seq, "campaign": campaign}).fetchall()
            completed: dict[str, Any] = {
                "event_id": str(uuid.uuid4()),
                "event_type": CAMPAIGN,
                "producer": "coordinator",
            }
            completed |= {"occurred_at": datetime.now(UTC).isoformat(), "corpus_id": corpus_id}
            completed |= {"subject": f"campaign:{campaign}", "correlation_id": correlation_id, "causation_id": event_id}
            completed["payload"] = {"campaign_id": campaign, "kind": kind, "jobs_succeeded": succeeded, "jobs_dead": 0}
            cur.execute("SELECT pipeline.publish_event(%s)", (Jsonb(completed),))
            return len(events), True
    if events:
        query = "UPDATE pipeline.campaigns SET event_position = %s WHERE campaign_id = %s::uuid"
        cur.execute(query, (events[-1][0], campaign))
    return len(events), False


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
