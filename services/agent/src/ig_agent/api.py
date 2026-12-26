"""The agent's API (13 §6): the sessions of a corpus's readers and their turns. The contract is
`docs/ssd/contracts/agent.openapi.yaml`; a test compares it with the document generated here.

Every operation needs the role `reader`, and a session belongs to the user who opened it: any other user's is
`not_found`, as one that does not exist. A `{corpus_id}` in a path may be an alias."""

import datetime as dt
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from ig_common import http
from ig_common.http import Conn, Connection, CorpusId, IdempotencyKey
from psycopg import sql
from pydantic import BaseModel, ConfigDict, Field

from ig_agent import bundle, loop, navigation, turns, workspace
from ig_agent.profile import QUESTION
from ig_agent.transcript import Note, NoteBrief, Turn, TurnBrief, TurnState

IDEMPOTENCY = sql.Identifier("agent", "idempotency_keys")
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
TURNS = """
SELECT turn_id, question, state, started_at, finished_at FROM agent.turns WHERE session_id = %s ORDER BY started_at
"""
CURSOR = r"^[0-9]{1,18}\.[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"  # when a session was used, in microseconds; its id
Reader = Annotated[str, Depends(http.role("reader"))]


class SessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]*$")] | None = None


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


class Session(SessionBrief):
    turns: list[TurnBrief]
    notes: list[NoteBrief]


class Workspace(BaseModel):
    notes: list[Note]


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[str, Field(min_length=1, max_length=QUESTION, pattern=r"^[^\x00]*$")]


class TurnAccepted(BaseModel):
    turn_id: uuid.UUID


ZIP = "application/zip"
ARCHIVE = {ZIP: {"schema": {"type": "string", "format": "binary"}}}
router = APIRouter(prefix="/v1/corpora/{corpus_id}/agent")
STARTED: dict[int | str, dict[str, Any]] = {
    200: {"description": "The turn's events.", "content": {"text/event-stream": {"schema": {"type": "string"}}}},
    202: {"description": "The turn has started.", "model": TurnAccepted},
}


def owned(conn: Conn, corpus: str, session: uuid.UUID, who: str, lock: str = "") -> dict[str, Any]:
    """The session's row; `not_found` where it is not the user's in the corpus."""
    query = f"SELECT session_id, title, created_at, last_turn_at FROM agent.sessions {OWNED} {lock}"
    if (row := conn.execute(query, (session, corpus, who)).fetchone()) is None:
        raise http.ApiError("not_found", f"no session {session}")
    return row


@router.get("/sessions", tags=["sessions"], responses=http.errors(400, 401, 403, 404, 503))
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


@router.post("/sessions", tags=["sessions"], status_code=201, responses=http.errors(400, 401, 403, 404, 409, 503))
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
        turns.bound(conn, corpus)
        conn.execute(SWEEP, (request.app.state.retention,))
        query = "INSERT INTO agent.sessions (corpus_id, user_id, title) VALUES (%s, %s, %s) RETURNING session_id"
        [row] = conn.execute(query, (corpus, who, body.title)).fetchall()
        return SessionCreated(**row)

    asked: dict[str, Any] = {"create_session": corpus} | body.model_dump()
    return http.idempotent(conn, IDEMPOTENCY, who, key, asked, SessionCreated, run)


@router.get("/sessions/{session_id}", tags=["sessions"], responses=http.errors(400, 401, 403, 404, 503))
def get_session(who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, conn: Connection) -> Session:
    row = owned(conn, http.corpus(conn, corpus_id), session_id, who)
    turns.interrupted(conn, session_id)
    asked = conn.execute(TURNS, (session_id,)).fetchall()
    return Session(**row, turns=[TurnBrief(**turn) for turn in asked], notes=[*turns.notes(conn, session_id)])


@router.delete(
    "/sessions/{session_id}", tags=["sessions"], status_code=204, responses=http.errors(400, 401, 403, 404, 503)
)
def delete_session(who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, conn: Connection, request: Request) -> None:
    query = f"DELETE FROM agent.sessions {OWNED}"
    if conn.execute(query, (session_id, http.corpus(conn, corpus_id), who)).rowcount == 0:
        raise http.ApiError("not_found", f"no session {session_id}")
    request.app.state.turns.deleted(session_id)


def _routes(request: Request) -> Any:
    return request.app.state.turns.routes()


@router.post(
    "/sessions/{session_id}/turns",
    tags=["turns"],
    response_class=Response,
    responses=STARTED | http.errors(400, 401, 403, 404, 409, 429, 503),
)
def ask_question(
    who: Reader,
    corpus_id: CorpusId,
    session_id: uuid.UUID,
    routes: Annotated[Any, Depends(_routes)],  # before the connection, which it is not to hold
    conn: Connection,
    request: Request,
    body: TurnRequest,
    key: IdempotencyKey = None,
    roles: Annotated[str, Header(alias="X-User-Roles", include_in_schema=False)] = "",
) -> Response:
    """Asks a question: its turn runs on in the service whether or not its reader stays."""
    running: turns.Turns = request.app.state.turns
    corpus = http.corpus(conn, corpus_id)
    reader, begun = navigation.Reader(who, roles, request.state.correlation_id), list[turns.Running]()

    def run() -> TurnAccepted:
        owned(conn, corpus, session_id, who, "FOR UPDATE")
        begun.append(running.begin(conn, corpus, session_id, reader, body.question, routes))
        return TurnAccepted(turn_id=begun[0].kept.turn_id)

    asked = {"ask_question": [corpus, str(session_id)], "question": body.question}
    try:
        accepted = http.idempotent(conn, IDEMPOTENCY, who, key, asked, TurnAccepted, run)
    except BaseException:
        for _ in begun:  # it has a slot, and was not kept
            running.slots.release()
        raise
    for one in begun:
        running.start(one)
    if "text/event-stream" not in request.headers.get("accept", ""):
        return JSONResponse(accepted.model_dump(mode="json"), status_code=202)
    live = begun[0] if begun else running.running.get(accepted.turn_id)
    return http.events(running.events(live, session_id, accepted.turn_id, reader.correlation_id))


@router.get("/sessions/{session_id}/turns/{turn_id}", tags=["turns"], responses=http.errors(400, 401, 403, 404, 503))
def get_turn(who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, turn_id: uuid.UUID, conn: Connection) -> Turn:
    owned(conn, http.corpus(conn, corpus_id), session_id, who)
    if (turn := turns.read(conn, session_id, turn_id)) is None:
        raise turns.gone(turn_id)
    return turn


@router.post(
    "/sessions/{session_id}/turns/{turn_id}:cancel",
    tags=["turns"],
    status_code=202,
    responses=http.errors(400, 401, 403, 404, 503),
)
def cancel_turn(
    who: Reader, corpus_id: CorpusId, session_id: uuid.UUID, turn_id: uuid.UUID, conn: Connection, request: Request
) -> TurnState:
    owned(conn, http.corpus(conn, corpus_id), session_id, who)
    running: turns.Turns = request.app.state.turns
    if (state := running.cancel(conn, session_id, turn_id)) is None:
        raise turns.gone(turn_id)
    return state


@router.get(
    "/sessions/{session_id}/workspace",
    tags=["workspace"],
    response_model=Workspace,
    responses=http.errors(400, 401, 403, 404, 503) | {200: {"content": ARCHIVE}},
)
def get_workspace(
    who: Reader,
    corpus_id: CorpusId,
    session_id: uuid.UUID,
    conn: Connection,
    accept: Annotated[str, Header(include_in_schema=False)] = "",
) -> Any:
    """The session's notes, as fields or as an archive of files."""
    owned(conn, http.corpus(conn, corpus_id), session_id, who)
    notes = turns.notes(conn, session_id)
    if ZIP in accept:
        log = turns.called(conn, session_id, loop.LOGGED)
        return Response(bundle.archive(workspace.Workspace(notes, ""), log), media_type=ZIP)
    return Workspace(notes=[note.model_copy(update={"body": workspace.cited(note)}) for note in notes])
