"""The turns that this process runs (13 §7.3): each on a thread of its own, begun by a request and not owned by it, kept
in the database under a lease, its events held for any number of readers until it ends.

A turn runs in one process alone, so its state is the fence: every write of it is made while its row is `running`, and
finds nothing to write once a cancel, a deleted session or an ended lease has taken it. ponytail: the bound on the turns
at once is the process's; the deployment's when there is a second replica."""

import asyncio
import json
import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import psycopg
from ig_common import gateway, http, tracing
from ig_common.http import ApiError, Conn
from ig_common.worker import JobFailed
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

from ig_agent import loop
from ig_agent.navigation import Navigation, Reader
from ig_agent.profile import Profile
from ig_agent.transcript import (
    Answer,
    Basis,
    Earlier,
    StepRef,
    StoredNote,
    ToolStep,
    Turn,
    TurnDelta,
    TurnEnd,
    TurnState,
    Usage,
)
from ig_agent.workspace import Changed

log = logging.getLogger("ig_agent.turns")
CALL = 300.0  # seconds that the gateway may be silent in a call of the model: more than it gives its provider
CALLS_AFTER = 6  # a turn's time over, the call in flight and the five that may follow it (docs/agent/04 §7.3)
ROUTES = 5.0  # seconds to read the gateway's routes in, before a turn starts
FAILURES = ("dependency_unavailable", "upstream_error", "upstream_timeout", "rate_limited", "content_rejected")
LOOK, POLL = 0.05, 2.0  # seconds between a stream's looks at a turn of this process, and at one in the database
BOUND = """
SELECT b.profile_id, p.config
FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE (b.corpus_id, b.kind) = (%s, 'agent')
"""
INTERRUPTED = """
UPDATE agent.turns SET state = 'failed', finished_at = running_until, error = jsonb_build_object(
    'code', 'internal_error', 'message', 'the process that ran the turn stopped', 'retryable', true,
    'details', jsonb_build_object('reason', 'interrupted'), 'correlation_id', correlation_id)
WHERE session_id = %s AND state = 'running' AND running_until < now()
"""
RUNNING = "SELECT turn_id FROM agent.turns WHERE session_id = %s AND state = 'running'"
BEGUN = """
INSERT INTO agent.turns (session_id, question, agent_profile, usage, correlation_id, running_until)
VALUES (%s, %s, %s, %s, %s, now() + %s * interval '1 second') RETURNING turn_id
"""
USED = "UPDATE agent.sessions SET last_turn_at = now(), title = coalesce(title, left(%s, 200)) WHERE session_id = %s"
RENEWED = """
UPDATE agent.turns SET running_until = now() + %s * interval '1 second' WHERE turn_id = %s AND state = 'running'
"""
TURN = """
SELECT t.turn_id, t.session_id, t.question, t.state, t.agent_profile, p.config -> 'budget' AS budget, t.basis, t.answer,
       t.usage, t.error, t.started_at, t.finished_at
FROM agent.turns t JOIN pipeline_api.profiles_v1 p ON p.profile_id = t.agent_profile
WHERE (t.session_id, t.turn_id) = (%s, %s)
"""
REFS = """
SELECT given.ref
FROM agent.turns t JOIN agent.steps s USING (turn_id),
     jsonb_array_elements(s.step -> 'refs') WITH ORDINALITY AS given (ref, n)
WHERE t.session_id = %s
ORDER BY t.started_at, s.seq, given.n
"""
NOTES = "SELECT note FROM agent.notes WHERE session_id = %s ORDER BY path"
KEPT = """
INSERT INTO agent.notes (session_id, path, note) VALUES (%s, %s, %s)
ON CONFLICT (session_id, path) DO UPDATE SET note = excluded.note
"""
LOG = """
SELECT s.step FROM agent.turns t JOIN agent.steps s USING (turn_id)
WHERE t.session_id = %s AND s.step ->> 'kind' = 'tool' ORDER BY t.started_at DESC, s.seq DESC LIMIT %s
"""
EARLIER = """
SELECT question, state, answer FROM agent.turns WHERE session_id = %s AND turn_id <> %s ORDER BY started_at
"""
STATE = "SELECT turn_id, state FROM agent.turns WHERE (session_id, turn_id) = (%s, %s)"
CANCELLED = """
UPDATE agent.turns SET state = 'cancelled', finished_at = now()
WHERE (session_id, turn_id) = (%s, %s) AND state = 'running'
"""


def bound(conn: Conn, corpus: str) -> dict[str, Any]:
    """The `agent` profile that the corpus binds; `conflict` where it binds none, since it has no agent then."""
    if (row := conn.execute(BOUND, (corpus,)).fetchone()) is None:
        raise ApiError("conflict", f"corpus {corpus} binds no agent profile", {"kind": "agent"})
    return row


def interrupted(conn: Conn, session: uuid.UUID) -> None:
    """Ends the session's turn whose process stopped: nothing renewed its lease."""
    conn.execute(INTERRUPTED, (session,))


def notes(conn: Conn, session: uuid.UUID) -> list[StoredNote]:
    """The session's, by path."""
    return [StoredNote.model_validate(row["note"]) for row in conn.execute(NOTES, (session,))]


def called(conn: Conn, session: uuid.UUID, most: int) -> list[ToolStep]:
    """The session's last calls of a tool, the last one first."""
    return [ToolStep.model_validate(row["step"]) for row in conn.execute(LOG, (session, most))]


def read(conn: Conn, session: uuid.UUID, turn_id: uuid.UUID) -> Turn | None:
    interrupted(conn, session)
    if (row := conn.execute(TURN, (session, turn_id)).fetchone()) is None:
        return None
    steps = conn.execute("SELECT step FROM agent.steps WHERE turn_id = %s ORDER BY seq", (turn_id,))
    return Turn.model_validate(row | {"steps": [one["step"] for one in steps]})


Routes = list[dict[str, Any]] | ApiError


def gone(turn_id: uuid.UUID) -> ApiError:
    return ApiError("not_found", f"no turn {turn_id}")


class Stopped(Exception):
    """The turn runs no longer: its reader cancelled it or deleted its session, or its lease ended."""


@dataclass
class Kept:
    """A running turn's row and its steps (`loop.Store`)."""

    pool: ConnectionPool[Conn]
    session: uuid.UUID
    turn_id: uuid.UUID
    usage: Usage = field(default_factory=Usage)

    def look(self) -> None:
        with self.pool.connection() as conn:
            if conn.execute(RUNNING, (self.session,)).fetchone() != {"turn_id": self.turn_id}:
                raise Stopped

    def put(self, steps: list[loop.Step], usage: Usage, basis: Basis | None, notes: Changed) -> None:
        self.usage = usage
        if basis:
            tracing.tag(**basis.model_dump())
        self._set(steps, notes, usage=usage.model_dump(), basis=basis and basis.model_dump(mode="json"))

    def refs(self) -> list[StepRef]:
        with self.pool.connection() as conn:
            return [StepRef.model_validate(row["ref"]) for row in conn.execute(REFS, (self.session,))]

    def notes(self) -> list[StoredNote]:
        with self.pool.connection() as conn:
            return notes(conn, self.session)

    def log(self, most: int) -> list[ToolStep]:
        with self.pool.connection() as conn:
            return called(conn, self.session, most)

    def earlier(self) -> list[Earlier]:
        with self.pool.connection() as conn:
            rows = conn.execute(EARLIER, (self.session, self.turn_id)).fetchall()
        answers = [row["answer"] and Answer.model_validate(row["answer"]) for row in rows]
        return [Earlier(row["question"], row["state"], one) for row, one in zip(rows, answers, strict=True)]

    def answered(self, answer: Answer, notes: Changed) -> None:
        self._set([], notes, state="answered", answer=answer.model_dump())

    def failed(self, error: dict[str, Any]) -> None:
        self._set([], {}, state="failed", error=error)

    def _set(self, steps: list[loop.Step], notes: Changed, **values: Any) -> None:
        names = ", ".join(f"{name} = %s" for name in values) + (", finished_at = now()" if "state" in values else "")
        given = [Jsonb(value) if isinstance(value, dict) else value for value in values.values()]
        query = f"UPDATE agent.turns SET {names} WHERE turn_id = %s AND state = 'running'"
        rows = [(self.turn_id, step.seq, Jsonb(step.model_dump(mode="json"))) for step in steps]
        with self.pool.connection() as conn, conn.transaction():
            if notes:  # their key is the session's row, which its deletion locks before the turn's
                conn.execute("SELECT FROM agent.sessions WHERE session_id = %s FOR KEY SHARE", (self.session,))
            if conn.execute(query, (*given, self.turn_id)).rowcount == 0:
                raise Stopped
            write = conn.cursor().executemany
            write("INSERT INTO agent.steps (turn_id, seq, step) VALUES (%s, %s, %s)", rows)
            gone = [(self.session, path) for path, note in notes.items() if note is None]
            write("DELETE FROM agent.notes WHERE (session_id, path) = (%s, %s)", gone)
            kept = [(self.session, path, Jsonb(note.model_dump(mode="json"))) for path, note in notes.items() if note]
            write(KEPT, kept)


@dataclass
class Running:
    """A turn of this process: what it runs with, its events so far, in order, and whether it is over."""

    kept: Kept
    turn: loop.Turn
    over: threading.Event
    events: list[str] = field(default_factory=list)


def told(row: loop.Step | TurnDelta | Answer) -> str:
    """The event of a row of the transcript, of a piece of a reply, or of the answer (the contract's `askQuestion`)."""
    match row:
        case Answer():
            name = "answer"
        case TurnDelta():
            name = "delta"
        case ToolStep():
            name = "step"
        case _:
            name = row.kind
    return http.event(row.model_dump_json(), name)


def fitting(name: str, config: dict[str, Any], routes: Routes) -> tuple[Profile, int, int]:
    """The profile, and the window and the longest reply of the route it names; `conflict` where this release does not
    know its shape, or it does not fit the window (docs/agent/04 §3.2)."""
    try:
        profile = Profile.model_validate(config)
    except ValidationError as error:
        keys = [".".join(map(str, one["loc"])) for one in error.errors()]
        raise ApiError("conflict", f"this release cannot run the profile {name}", {"keys": keys}) from None
    if isinstance(routes, ApiError):
        raise routes
    route: dict[str, Any] = next((one for one in routes if one["route"] == profile.route), {})
    window, most = route.get("context_tokens"), route.get("max_tokens")
    if not window or not most:
        message = f"the gateway serves the agent no route {profile.route}"
        raise ApiError("dependency_unavailable", message, {"route": profile.route})
    if rule := profile.unfit(window, most, loop.fixed(profile)):
        raise ApiError("conflict", f"the profile {name} does not fit the window of the route's model", rule)
    return profile, window, most


class Turns:
    def __init__(
        self,
        pool: ConnectionPool[Conn],
        gateway: httpx.Client,
        navigation: httpx.Client,
        concurrency: int,
        lease: float,
        debug: Mapping[str, Path],
    ) -> None:
        self.pool, self.gateway, self.navigation, self.lease = pool, gateway, Navigation(navigation), lease
        self.debug = debug
        self.slots = threading.BoundedSemaphore(concurrency)
        self.running: dict[uuid.UUID, Running] = {}

    def routes(self) -> Routes:
        """The gateway's routes, or why they could not be read, for a turn that then may not begin. They are read
        before a request takes a connection of the database, so that a silent gateway holds none."""
        until = time.monotonic() + ROUTES
        try:
            found: Routes = gateway.request(self.gateway, "GET", "/v1/routes", deadline=until, bounded=True)["routes"]
        except JobFailed as failure:
            return ApiError("dependency_unavailable", f"the gateway's routes could not be read: {failure}")
        return found

    def begin(
        self, conn: Conn, corpus: str, session: uuid.UUID, reader: Reader, question: str, routes: Routes
    ) -> Running:
        """A turn of the session, kept as `running` in the caller's transaction, which holds the session's row. It has
        a slot of the process, and is started once that transaction has committed."""
        interrupted(conn, session)
        if other := conn.execute(RUNNING, (session,)).fetchone():
            raise ApiError("conflict", "a turn of the session is running", {"turn_id": str(other["turn_id"])})
        row = bound(conn, corpus)
        profile, window, most = fitting(row["profile_id"], row["config"], routes)
        values = (session, question, row["profile_id"], Jsonb(Usage().model_dump()), reader.correlation_id, self.lease)
        [begun] = conn.execute(BEGUN, values).fetchall()
        conn.execute(USED, (question, session))
        kept, over = Kept(self.pool, session, begun["turn_id"]), threading.Event()

        def ask(body: dict[str, Any], until: float, piece: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
            def heard(delta: dict[str, Any]) -> None:
                if over.is_set():  # a cancel, or a deletion, closes the gateway's stream at its next piece
                    raise Stopped
                piece(delta)

            aside("request", body)
            headers = {"X-Correlation-Id": reader.correlation_id}
            with tracing.chat(body) as call:
                reply = gateway.turn(self.gateway, body, heard, until, headers, before=kept.look)
                call.answered(reply)
            aside("reply", reply)
            return reply

        def aside(name: str, said: dict[str, Any]) -> None:
            if folder := self.debug.get(corpus):
                with (folder / f"{kept.turn_id}.jsonl").open("a", encoding="utf-8") as file:
                    file.write(json.dumps({name: said}, ensure_ascii=False) + "\n")

        name = row["profile_id"]
        turn = loop.Turn(question, corpus, reader, name, profile, window, most, ask, self.navigation, kept)
        if not self.slots.acquire(blocking=False):
            raise ApiError("rate_limited", "as many turns run as the service allows")
        return Running(kept, turn, over)

    def start(self, running: Running) -> None:
        self.running[running.kept.turn_id] = running
        for work in (self._run, self._beat):  # daemons: a process that ends leaves its turns to their leases
            threading.Thread(target=work, args=(running,), name=work.__name__, daemon=True).start()

    def _run(self, running: Running) -> None:
        kept, turn, state = running.kept, running.turn, "answered"
        correlation, error = turn.reader.correlation_id, None
        context = {"corpus_id": turn.corpus, "correlation_id": correlation}
        tags = {"turn_id": kept.turn_id, "profile": turn.name, "prompt_version": turn.profile.prompt.version}
        try:
            with tracing.root("turn", turn.question, session=str(kept.session), **context, **tags) as trace:
                for row in loop.run(turn):
                    running.events.append(told(row))
                    if isinstance(row, Answer):
                        trace.gave(row.model_dump())
                tracing.tag(state=state)
        except Stopped:
            state = "stopped"
        except ApiError as failure:
            error = failure
        except JobFailed as failure:  # one that would read as the reader's own fault is the service's
            code = failure.code if failure.code in FAILURES else "internal_error"
            error = ApiError(code, str(failure), retryable=failure.retryable)
        except psycopg.Error as failure:  # its message may quote what was to be kept
            log.error("a turn's rows were not kept: %s", type(failure).__name__, extra=context)
            error = ApiError("internal_error", "the turn could not be kept")
        except Exception:
            log.exception("a turn failed", extra=context)
            error = ApiError("internal_error", "the turn failed; the log has its correlation id")
        try:
            if error:
                state = f"failed: {error.code}"
                kept.failed(http.error_body(error, correlation)["error"])
        except Stopped:
            state = "stopped"
        except psycopg.Error as failure:
            message = "a turn's failure was not kept (%s): its lease will end it"
            log.warning(message, type(failure).__name__, extra=context)
        finally:
            running.over.set()
            del self.running[kept.turn_id]
            self.slots.release()
            said = {"turn": str(kept.turn_id), "state": state, "seconds": round(loop.clock() - turn.began, 1)}
            log.info("operation", extra=context | {"operation": said | kept.usage.model_dump()})

    def _beat(self, running: Running) -> None:
        """Renews the turn's lease, whatever a step of it waits for, until it is over, or so long past its time that
        its thread is taken for hung. Then its readers are let go once the lease has ended. ponytail: such a thread
        keeps its slot; the process's restart frees it."""
        until = running.turn.ends + CALLS_AFTER * (CALL + loop.LATE)
        while not running.over.wait(self.lease / 3) and loop.clock() < until:
            try:
                with self.pool.connection() as conn:
                    conn.execute(RENEWED, (self.lease, running.kept.turn_id))
            except psycopg.Error:
                log.warning("a turn's lease was not renewed; the next beat tries again", exc_info=True)
        running.over.wait(self.lease)
        running.over.set()

    def cancel(self, conn: Conn, session: uuid.UUID, turn_id: uuid.UUID) -> TurnState | None:
        """The turn's state now, `cancelled` where it ran. Its thread finds that at the next piece of a reply or before
        its next call; its readers are told at once."""
        conn.execute(CANCELLED, (session, turn_id))
        if (row := conn.execute(STATE, (session, turn_id)).fetchone()) is None:
            return None
        if row["state"] == "cancelled" and (running := self.running.get(turn_id)):
            running.over.set()
        return TurnState(**row)

    def deleted(self, session: uuid.UUID) -> None:
        """Lets go the readers of a turn whose session was deleted; its thread finds that as it does a cancel."""
        for running in [*self.running.values()]:
            if running.kept.session == session:
                running.over.set()

    def _read(self, session: uuid.UUID, turn_id: uuid.UUID) -> Turn | None:
        with self.pool.connection() as conn:
            return read(conn, session, turn_id)

    def _stored(self, session: uuid.UUID, turn_id: uuid.UUID) -> tuple[bool, list[str]]:
        """Whether the turn is over, and its events as the database holds them: while it runs, up to the first call
        that has not ended."""
        if (turn := self._read(session, turn_id)) is None:
            return True, []
        over = turn.state != "running"
        rows = [step for n, step in enumerate(turn.steps) if over or step.seq == n]
        return over, [told(row) for row in (*rows, *filter(None, [turn.answer]))]

    async def events(
        self, running: Running | None, session: uuid.UUID, turn_id: uuid.UUID, correlation: str
    ) -> AsyncIterator[str]:
        """The turn's event stream from its first event, of one `running` in this process or as it is stored. It holds
        no worker thread while it waits."""
        if turn := await asyncio.to_thread(self._read, session, turn_id):
            yield http.event(turn.model_copy(update={"steps": []}).model_dump_json(), "turn")
        sent, said = 0, time.monotonic()
        while True:
            if running:
                over, events = running.over.is_set(), running.events[sent:]
            else:
                over, stored = await asyncio.to_thread(self._stored, session, turn_id)
                events = stored[sent:]
            for one in events:
                yield one
            if over:
                break
            sent += len(events)
            if events:
                said = time.monotonic()
            elif time.monotonic() - said > http.QUIET:
                said = time.monotonic()
                yield http.COMMENT
            await asyncio.sleep(LOOK if running else POLL)
        turn = await asyncio.to_thread(self._read, session, turn_id)
        if turn and turn.error:
            yield http.event(http.ErrorResponse(error=turn.error).model_dump_json(), "error")
        elif turn and turn.finished_at:
            yield http.event(TurnEnd.model_validate(turn.model_dump()).model_dump_json(), "done")
        else:
            lost = ApiError("internal_error", "the turn's end was not kept") if turn else gone(turn_id)
            yield http.event(json.dumps(http.error_body(lost, correlation)), "error")
