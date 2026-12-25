"""The agent's API (13 §6): the sessions of a corpus's readers. The contract is `docs/ssd/contracts/agent.openapi.yaml`;
a test compares it with the document generated here.

Every operation needs the role `reader`, and a session belongs to the user who opened it: any other user's is
`not_found`, as one that does not exist. A `{corpus_id}` in a path may be an alias."""

import datetime as dt
import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Depends, Query, Request
from ig_common import http
from ig_common.http import Conn, Connection, CorpusId, IdempotencyKey
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field

IDEMPOTENCY = sql.Identifier("agent", "idempotency_keys")
BOUND = "SELECT profile_id FROM pipeline_api.corpus_profiles_v1 WHERE (corpus_id, kind) = (%s, 'agent')"
SWEEP = "DELETE FROM agent.sessions WHERE used_at < now() - %s"
LISTED = """
SELECT session_id, title, created_at, last_turn_at, (extract(epoch FROM used_at) * 1000000)::bigint AS used
FROM agent.sessions
WHERE (corpus_id, user_id) = (%(corpus)s, %(user)s)
  AND (%(used)s::bigint IS NULL
       OR (used_at, session_id) < ('epoch'::timestamptz + %(used)s * interval '1 microsecond', %(session)s))
ORDER BY used_at DESC, session_id DESC LIMIT %(limit)s
"""
OWNED = "WHERE (session_id, corpus_id, user_id) = (%s, %s, %s)"
CURSOR = r"^[0-9]{1,18}\.[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"  # when a session was used, in microseconds; its id
Reader = Annotated[str, Depends(http.role("reader"))]


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class SessionCreated(BaseModel):
    session_id: uuid.UUID


class SessionBrief(BaseModel):
    session_id: uuid.UUID
    title: str | None
    created_at: dt.datetime
    last_turn_at: dt.datetime | None


class SessionList(BaseModel):
    items: list[SessionBrief]
    next_cursor: str | None


class TurnBrief(BaseModel):
    turn_id: uuid.UUID
    question: str
    state: Literal["running", "answered", "failed", "cancelled"]
    started_at: dt.datetime
    finished_at: dt.datetime | None


class NoteBrief(BaseModel):
    path: str
    type: Literal["plan", "finding", "entity", "node"]
    title: str
    description: str
    status: Literal["draft", "stable", "deprecated"]
    updated_at: dt.datetime


class Session(SessionBrief):
    turns: list[TurnBrief]
    notes: list[NoteBrief]


router = APIRouter(prefix="/v1/corpora/{corpus_id}/agent", tags=["sessions"])


def bound(conn: Conn, corpus: str) -> str:
    """The corpus's `agent` profile; `conflict` where it binds none: such a corpus has no agent."""
    row = conn.execute(BOUND, (corpus,)).fetchone()
    if row is None:
        raise http.ApiError("conflict", f"corpus {corpus} binds no agent profile", details={"kind": "agent"})
    return str(row["profile_id"])


@router.get("/sessions", responses=http.errors(400, 401, 403, 404, 503))
def list_sessions(
    who: Reader,
    corpus_id: CorpusId,
    conn: Connection,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(pattern=CURSOR)] = None,
) -> SessionList:
    used, _, session = (cursor or "").partition(".")
    named = {"corpus": http.corpus(conn, corpus_id), "user": who, "limit": limit}
    rows = conn.execute(LISTED, named | {"used": used or None, "session": session or None}).fetchall()
    after = f"{rows[-1]['used']}.{rows[-1]['session_id']}" if len(rows) == limit else None
    return SessionList(items=[SessionBrief(**row) for row in rows], next_cursor=after)


@router.post("/sessions", status_code=201, responses=http.errors(400, 401, 403, 404, 409, 503))
def create_session(
    who: Reader,
    corpus_id: CorpusId,
    conn: Connection,
    request: Request,
    body: Annotated[SessionRequest, Body(default_factory=SessionRequest)],
    key: IdempotencyKey = None,
) -> SessionCreated:
    """Opens a session, and deletes those of the deployment that nobody has used for the time it keeps one."""
    corpus = http.corpus(conn, corpus_id)

    def run() -> SessionCreated:
        bound(conn, corpus)
        conn.execute(SWEEP, (request.app.state.retention,))
        query = "INSERT INTO agent.sessions (corpus_id, user_id, title) VALUES (%s, %s, %s) RETURNING session_id"
        [row] = conn.execute(query, (corpus, who, body.title)).fetchall()
        return SessionCreated(**row)

    asked: dict[str, Any] = {"create_session": corpus} | body.model_dump()
    return http.idempotent(conn, IDEMPOTENCY, who, key, asked, SessionCreated, run)


@router.get("/sessions/{session_id}", responses=http.errors(400, 401, 403, 404, 503))
def get_session(who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, conn: Connection) -> Session:
    query = f"SELECT session_id, title, created_at, last_turn_at FROM agent.sessions {OWNED}"
    row = conn.execute(query, (session_id, http.corpus(conn, corpus_id), who)).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no session {session_id}")
    return Session(**row, turns=[], notes=[])


@router.delete("/sessions/{session_id}", status_code=204, responses=http.errors(400, 401, 403, 404, 503))
def delete_session(who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, conn: Connection) -> None:
    query = f"DELETE FROM agent.sessions {OWNED}"
    if conn.execute(query, (session_id, http.corpus(conn, corpus_id), who)).rowcount == 0:
        raise http.ApiError("not_found", f"no session {session_id}")
