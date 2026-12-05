"""The operations API (09 §3.2): profiles, corpora, progress, jobs and events. The contract is
`docs/ssd/contracts/coordinator.openapi.yaml`; a test compares it with the document generated here.

Every `/v1` operation needs `operator`, or `admin` where marked. A `{corpus_id}` in a path may be an alias, except in
`PUT /v1/corpora/{corpus_id}`. Each change writes an audit row in its transaction; the `POST` operations take an
`Idempotency-Key`, recorded in `pipeline.idempotency_keys`.
"""

import contextlib
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import datetime
from typing import Annotated, Any, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, Path, Query, Request
from ig_common import http
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from ig_coordinator.rules import SEALED
from ig_coordinator.scheduler import CONSUMER, UNSUPPORTED_KINDS

SCHEMA_VERSION = 8  # the last migration this release reads; `/ready` needs the database at it or beyond (09 §10)
POOL_SIZE = 4  # bounded (11 §5.1); the operations API serves operators, not traffic
POOL_WAIT = 5  # seconds a request waits for a connection before it is dependency_unavailable
NAME = r"^[a-z][a-z0-9-]{0,39}$"
# Batch-scoped ordered stages: which of them a corpus binds is fixed by its first sealed batch (09 §6)
PER_BATCH = {"extractor", "resolution", "structural", "growth"}
IDEMPOTENCY = sql.Identifier("pipeline", "idempotency_keys")

ProfileKind = Literal[
    "chunking",
    "embedding",
    "extractor",
    "resolution",
    "growth",
    "structural",
    "analytics",
    "passport",
    "summary",
    "layout",
]
REBUILT: set[ProfileKind] = {"chunking", "embedding"}  # a bound one changes only with a new corpus (09 §8)
JobStatus = Literal["queued", "running", "succeeded", "failed", "dead", "cancelled"]


class ProfileRequest(BaseModel):
    kind: ProfileKind
    name: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
    config: dict[str, Any]


class Profile(BaseModel):
    profile_id: str


class CorpusRequest(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    profiles: dict[ProfileKind, str]


class Corpus(BaseModel):
    corpus_id: str
    title: str
    status: Literal["active", "removed"]
    aliases: list[str]
    created_at: datetime
    profiles: dict[str, str]
    last_sealed_batch: int | None
    last_epoch: int | None
    last_run: str | None


class CorpusList(BaseModel):
    items: list[Corpus]


class ProgressJob(BaseModel):
    job_type: str
    job_id: uuid.UUID
    status: JobStatus
    attempt: int
    profile_id: str
    started_at: datetime | None
    finished_at: datetime | None


class BatchProgress(BaseModel):
    batch_seq: int
    jobs: list[ProgressJob]


class Progress(BaseModel):
    corpus_id: str
    batches: list[BatchProgress]


class Job(BaseModel):
    """A row of `pipeline_api.jobs_v1` (10 §8)."""

    job_id: uuid.UUID
    corpus_id: str
    job_type: str
    scope: dict[str, Any]
    profile_id: str
    ordering_key: str | None
    sequence: int | None
    status: JobStatus
    attempt: int
    max_attempts: int
    available_at: datetime
    input: dict[str, Any]
    result: dict[str, Any] | None
    error: http.Error | None
    campaign_id: uuid.UUID | None
    correlation_id: uuid.UUID
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class Event(BaseModel):
    """A row of `pipeline_api.events_v1` (10 §8)."""

    corpus_id: str
    event_seq: int
    event_id: uuid.UUID
    event_type: str
    occurred_at: datetime
    producer: str
    subject: str
    correlation_id: uuid.UUID
    causation_id: uuid.UUID
    payload: dict[str, Any]


class JobDetail(Job):
    events: list[Event]


class JobList(BaseModel):
    items: list[Job]
    next_cursor: str | None


class EventList(BaseModel):
    items: list[Event]
    next_after_seq: int | None


Conn = psycopg.Connection[dict[str, Any]]


def _connection(request: Request) -> Iterator[Conn]:
    with request.app.state.pool.connection() as conn:
        yield conn


# Routes declare the identity first: a request without one is refused before a connection opens.
Operator = Annotated[str, Depends(http.role("operator"))]
Admin = Annotated[str, Depends(http.role("admin"))]
Connection = Annotated[Conn, Depends(_connection)]
CorpusId = Annotated[str, Path(pattern=NAME)]
Limit = Annotated[int, Query(ge=1, le=500)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]
JOB = sql.SQL(", ").join(map(sql.Identifier, Job.model_fields))
EVENT = sql.SQL(", ").join(map(sql.Identifier, Event.model_fields))
# Per corpus, its newest event, and the payload of its newest event of each type a summary reads (09 §3.2, §10).
# ponytail: one pass over the log per request; per-corpus lookups on an index with event_seq when logs grow long.
NEWEST = """WITH latest AS (
    SELECT corpus_id, max(event_seq) AS event_seq,
           max(event_seq) FILTER (WHERE event_type = 'ingestion.batch.sealed.v1') AS sealed,
           max(event_seq) FILTER (WHERE event_type = 'graph.epoch.published.v1') AS epoch,
           max(event_seq) FILTER (WHERE event_type = 'analytics.run.completed.v1') AS run
    FROM pipeline.events GROUP BY corpus_id),
newest AS (
    SELECT l.corpus_id, l.event_seq, s.payload AS sealed, e.payload AS epoch, r.payload AS run
    FROM latest l
    LEFT JOIN pipeline.events s ON s.corpus_id = l.corpus_id AND s.event_seq = l.sealed
    LEFT JOIN pipeline.events e ON e.corpus_id = l.corpus_id AND e.event_seq = l.epoch
    LEFT JOIN pipeline.events r ON r.corpus_id = l.corpus_id AND r.event_seq = l.run)
"""
CORPORA = (
    NEWEST
    + """
SELECT c.corpus_id, c.title, c.status, c.aliases, c.created_at,
       coalesce((SELECT jsonb_object_agg(p.kind, p.profile_id) FROM pipeline.corpus_profiles p
                 WHERE p.corpus_id = c.corpus_id), '{}') AS profiles,
       (n.sealed->>'batch_seq')::bigint AS last_sealed_batch, (n.epoch->>'epoch')::bigint AS last_epoch,
       n.run->>'run_id' AS last_run
FROM pipeline_api.corpora_v1 c LEFT JOIN newest n USING (corpus_id)
WHERE %(corpus_id)s::text IS NULL OR c.corpus_id = %(corpus_id)s
ORDER BY c.corpus_id"""
)
# Gauges read from the database at each scrape; a column's name is its metric's name.
JOB_METRICS = """
SELECT c.job_type,
       count(j.job_id) FILTER (WHERE j.status = 'queued') AS pipeline_jobs_queued,
       greatest(extract(epoch FROM now() - min(j.available_at) FILTER (WHERE j.status = 'queued')), 0)
           AS pipeline_oldest_queued_seconds,
       count(j.job_id) FILTER (WHERE j.status = 'running') AS pipeline_jobs_running,
       count(j.job_id) FILTER (WHERE j.status = 'dead') AS pipeline_jobs_dead,
       count(j.job_id) FILTER (WHERE j.status = 'succeeded') AS pipeline_jobs_succeeded,
       coalesce(sum(extract(epoch FROM j.finished_at - j.started_at)) FILTER (WHERE j.status = 'succeeded'), 0)
           AS pipeline_succeeded_job_seconds,
       coalesce(sum(j.attempt) FILTER (WHERE j.status = 'succeeded'), 0) AS pipeline_succeeded_job_attempts
FROM pipeline.job_type_config c LEFT JOIN pipeline.jobs j USING (job_type)
GROUP BY c.job_type ORDER BY c.job_type"""
CORPUS_METRICS = (
    NEWEST
    + """
SELECT c.corpus_id, coalesce(n.event_seq, 0) - coalesce(k.event_seq, 0) AS pipeline_scheduler_lag_events,
       coalesce((n.sealed->>'batch_seq')::bigint, 0) - coalesce((n.epoch->>'through_batch_seq')::bigint, 0)
           AS pipeline_lag_batches
FROM pipeline.corpora c LEFT JOIN newest n USING (corpus_id)
LEFT JOIN pipeline.consumer_cursors k ON k.corpus_id = c.corpus_id AND k.consumer = %s
ORDER BY c.corpus_id"""
)

router = APIRouter(prefix="/v1")


def _audit(conn: Conn, request: Request, who: str, action: str, target: str) -> None:
    query = "INSERT INTO pipeline.audit (operator, action, target, correlation_id) VALUES (%s, %s, %s, %s)"
    conn.execute(query, (who, action, target, request.state.correlation_id))


def _resolve(conn: Conn, name: str) -> str:
    query = (
        "SELECT corpus_id FROM pipeline.corpora WHERE corpus_id = %s"
        " UNION ALL SELECT corpus_id FROM pipeline.corpus_aliases WHERE alias = %s"
    )
    row = conn.execute(query, (name, name)).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no corpus or alias {name}")
    return str(row["corpus_id"])


def _corpora(conn: Conn, corpus_id: str | None = None) -> list[Corpus]:
    return [Corpus(**row) for row in conn.execute(CORPORA, {"corpus_id": corpus_id})]


def _job(conn: Conn, job_id: uuid.UUID, lock: bool = False) -> dict[str, Any]:
    query = sql.SQL("SELECT {} FROM pipeline.jobs WHERE job_id = %s" + (" FOR UPDATE" if lock else "")).format(JOB)
    row = conn.execute(query, (job_id,)).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no job {job_id}")
    return row


@router.post("/profiles", status_code=201, tags=["registry"], responses=http.errors(400, 401, 403, 409))
def register_profile(
    who: Admin, body: ProfileRequest, conn: Connection, request: Request, key: IdempotencyKey = None
) -> Profile:
    def run() -> dict[str, Any]:
        query = "SELECT pipeline.register_profile(%s, %s, %s) AS profile_id"
        [row] = conn.execute(query, (body.kind, body.name, Jsonb(body.config))).fetchall()
        _audit(conn, request, who, "register_profile", row["profile_id"])
        return row

    return Profile(**http.idempotent(conn, IDEMPOTENCY, who, key, {"register_profile": body.model_dump()}, run))


@router.get("/corpora", tags=["registry"], responses=http.errors(401, 403))
def list_corpora(who: Operator, conn: Connection) -> CorpusList:
    return CorpusList(items=_corpora(conn))


@router.get("/corpora/{corpus_id}", tags=["registry"], responses=http.errors(400, 401, 403, 404))
def get_corpus(who: Operator, corpus_id: CorpusId, conn: Connection) -> Corpus:
    return _corpora(conn, _resolve(conn, corpus_id))[0]


@router.put("/corpora/{corpus_id}", tags=["registry"], responses=http.errors(400, 401, 403, 409))
def put_corpus(who: Admin, corpus_id: CorpusId, body: CorpusRequest, conn: Connection, request: Request) -> Corpus:
    kinds, profiles = list(body.profiles), list(body.profiles.values())
    with conn.transaction():
        # The append lock of publish_event: no batch of this corpus is sealed until this commits (09 §5).
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('pipeline.events'), hashtext(%s))", (corpus_id,))
        if conn.execute("SELECT FROM pipeline.corpus_aliases WHERE alias = %s", (corpus_id,)).fetchone() is not None:
            raise http.ApiError("conflict", f"{corpus_id} is a corpus alias")
        known = conn.execute("SELECT profile_id, kind FROM pipeline.profiles WHERE profile_id = ANY(%s)", (profiles,))
        kind_of = {row["profile_id"]: row["kind"] for row in known}
        wrong = sorted(kind for kind, profile in body.profiles.items() if kind_of.get(profile) != kind)
        if wrong:
            raise http.ApiError("invalid_request", "a profile is unknown or of another kind", {"kinds": wrong})
        if unsupported := sorted(UNSUPPORTED_KINDS.intersection(kinds)):
            message = "the scheduler coalesces these kinds' jobs from Stage 6 (09 §6.1)"
            raise http.ApiError("invalid_request", message, {"kinds": unsupported})
        rows = conn.execute("SELECT kind, profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s", (corpus_id,))
        bound = {row["kind"]: row["profile_id"] for row in rows}
        if rebuilt := sorted(kind for kind in REBUILT if kind in bound and body.profiles.get(kind) != bound[kind]):
            message = "a bound chunking or embedding profile changes only with a new corpus (09 §8)"
            raise http.ApiError("conflict", message, {"kinds": rebuilt})
        changed = sorted(PER_BATCH & (bound.keys() ^ set(kinds)))
        query = "SELECT FROM pipeline.events WHERE corpus_id = %s AND event_type = %s LIMIT 1"
        if changed and conn.execute(query, (corpus_id, SEALED)).fetchone() is not None:
            message = "the corpus has a sealed batch: its per-batch kinds change only with a rebuild (09 §6)"
            raise http.ApiError("conflict", message, {"kinds": changed})
        conn.execute(
            "INSERT INTO pipeline.corpora (corpus_id, title) VALUES (%s, %s)"
            " ON CONFLICT (corpus_id) DO UPDATE SET title = excluded.title",
            (corpus_id, body.title),
        )
        unbind = "DELETE FROM pipeline.corpus_profiles WHERE corpus_id = %s AND kind <> ALL(%s)"
        conn.execute(unbind, (corpus_id, kinds))
        conn.execute(
            "INSERT INTO pipeline.corpus_profiles AS p (corpus_id, kind, profile_id)"
            " SELECT %s::text, * FROM unnest(%s::text[], %s::text[])"
            " ON CONFLICT (corpus_id, kind) DO UPDATE SET profile_id = excluded.profile_id, bound_at = now()"
            " WHERE p.profile_id <> excluded.profile_id",
            (corpus_id, kinds, profiles),
        )
        _audit(conn, request, who, "put_corpus", corpus_id)
        return _corpora(conn, corpus_id)[0]


@router.get("/corpora/{corpus_id}/progress", tags=["registry"], responses=http.errors(400, 401, 403, 404))
def progress(who: Operator, corpus_id: CorpusId, conn: Connection) -> Progress:
    corpus_id = _resolve(conn, corpus_id)
    query = "SELECT * FROM pipeline_api.batch_progress_v1 WHERE corpus_id = %s ORDER BY batch_seq, job_type, job_id"
    batches: dict[int, list[ProgressJob]] = {}
    for row in conn.execute(query, (corpus_id,)):
        jobs = batches.setdefault(row["batch_seq"], [])
        if row["job_id"] is not None:  # a batch without jobs has one row of nulls
            jobs.append(ProgressJob(**row))
    return Progress(corpus_id=corpus_id, batches=[BatchProgress(batch_seq=s, jobs=j) for s, j in batches.items()])


@router.get("/corpora/{corpus_id}/events", tags=["events"], responses=http.errors(400, 401, 403, 404))
def list_events(
    who: Operator, corpus_id: CorpusId, conn: Connection, after_seq: Annotated[int, Query(ge=0)] = 0, limit: Limit = 100
) -> EventList:
    query = "SELECT * FROM pipeline_api.events_v1 WHERE corpus_id = %s AND event_seq > %s ORDER BY event_seq LIMIT %s"
    items = [Event(**row) for row in conn.execute(query, (_resolve(conn, corpus_id), after_seq, limit))]
    return EventList(items=items, next_after_seq=items[-1].event_seq if len(items) == limit else None)


@router.get("/jobs", tags=["jobs"], responses=http.errors(400, 401, 403))
def list_jobs(
    who: Operator,
    conn: Connection,
    corpus_id: Annotated[str | None, Query(pattern=NAME)] = None,
    job_type: str | None = None,
    status: JobStatus | None = None,
    cursor: Annotated[str | None, Query(pattern=r"^[0-9]{1,18}$", description="Opaque; the previous page's.")] = None,
    limit: Limit = 100,
) -> JobList:
    query = sql.SQL(
        "SELECT {}, enqueue_seq FROM pipeline.jobs"
        " WHERE (%(corpus_id)s::text IS NULL OR corpus_id = %(corpus_id)s)"
        " AND (%(job_type)s::text IS NULL OR job_type = %(job_type)s)"
        " AND (%(status)s::text IS NULL OR status = %(status)s)"
        " AND enqueue_seq > %(after)s ORDER BY enqueue_seq LIMIT %(limit)s"
    ).format(JOB)
    filters = {"corpus_id": corpus_id, "job_type": job_type, "status": status, "after": int(cursor or 0)}
    rows = conn.execute(query, filters | {"limit": limit}).fetchall()
    after = str(rows[-1]["enqueue_seq"]) if len(rows) == limit else None  # the cursor: the last job's enqueue order
    return JobList(items=[Job(**row) for row in rows], next_cursor=after)


@router.get("/jobs/{job_id}", tags=["jobs"], responses=http.errors(400, 401, 403, 404))
def get_job(who: Operator, job_id: uuid.UUID, conn: Connection) -> JobDetail:
    job = _job(conn, job_id)
    query = sql.SQL("SELECT {} FROM pipeline.events WHERE job_id = %s ORDER BY event_seq").format(EVENT)
    return JobDetail(**job, events=[Event(**row) for row in conn.execute(query, (job_id,))])


@router.post("/jobs/{job_id}:retry", tags=["jobs"], responses=http.errors(400, 401, 403, 404, 409))
def retry_job(who: Operator, job_id: uuid.UUID, conn: Connection, request: Request, key: IdempotencyKey = None) -> Job:
    def run() -> dict[str, Any]:
        if (status := _job(conn, job_id, lock=True)["status"]) != "dead":
            raise http.ApiError("conflict", f"the job is {status}; only a dead job is retried")
        [row] = conn.execute("SELECT pipeline.retry_job(%s) AS job", (job_id,)).fetchall()
        _audit(conn, request, who, "retry_job", str(job_id))
        return Job(**row["job"]).model_dump(mode="json")

    return Job(**http.idempotent(conn, IDEMPOTENCY, who, key, {"retry_job": str(job_id)}, run))


@router.post("/jobs/{job_id}:cancel", tags=["jobs"], responses=http.errors(400, 401, 403, 404, 409))
def cancel_job(who: Operator, job_id: uuid.UUID, conn: Connection, request: Request, key: IdempotencyKey = None) -> Job:
    def run() -> dict[str, Any]:
        job = _job(conn, job_id, lock=True)
        if job["ordering_key"] is not None:
            raise http.ApiError("conflict", "an ordered job is replaced only by a campaign (09 §4)")
        if job["status"] not in ("queued", "running", "dead"):
            raise http.ApiError("conflict", f"the job is {job['status']}")
        # A running job's worker finds it no longer leased at its next heartbeat and stops (09 §4).
        cancel = sql.SQL(
            "UPDATE pipeline.jobs SET status = 'cancelled', finished_at = now(), lease_expires_at = NULL"
            " WHERE job_id = %s RETURNING {}"
        ).format(JOB)
        [row] = conn.execute(cancel, (job_id,)).fetchall()
        _audit(conn, request, who, "cancel_job", str(job_id))
        return Job(**row).model_dump(mode="json")

    return Job(**http.idempotent(conn, IDEMPOTENCY, who, key, {"cancel_job": str(job_id)}, run))


def _ready(pool: ConnectionPool[Conn]) -> bool:
    with pool.connection(timeout=2) as conn:
        [row] = conn.execute("SELECT max(version) AS version FROM public.schema_migrations").fetchall()
    return row["version"] is not None and row["version"] >= SCHEMA_VERSION


def _metrics(pool: ConnectionPool[Conn]) -> str:
    lines = []
    with pool.connection() as conn:
        for query, label, params in ((JOB_METRICS, "job_type", ()), (CORPUS_METRICS, "corpus_id", (CONSUMER,))):
            cursor = conn.execute(query, params)
            rows = cursor.fetchall()
            for column in (cursor.description or [])[1:]:
                lines.append(f"# TYPE {column.name} gauge")
                lines.extend(f'{column.name}{{{label}="{row[label]}"}} {row[column.name]}' for row in rows)
    return "\n".join(lines) + "\n"


def _utc(conn: Conn) -> None:
    conn.execute("SET TIME ZONE 'UTC'")  # timestamps in UTC (10 §9), whatever zone the session started in


def create(url: str) -> FastAPI:
    """The operations API on the database at `url`, connected as role `coordinator`."""
    kwargs = {"autocommit": True, "row_factory": dict_row}
    pool = ConnectionPool(
        url,
        min_size=1,
        max_size=POOL_SIZE,
        timeout=POOL_WAIT,
        open=False,
        connection_class=Conn,
        kwargs=kwargs,
        configure=_utc,
    )

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool.open()  # without waiting: a process whose database is unreachable stays alive and not ready
        try:
            yield
        finally:
            pool.close()

    app = http.create_app(
        "InsightGraph Coordinator Operations API",
        "1.0.0",
        ready=lambda: _ready(pool),
        metrics=lambda: _metrics(pool),
        lifespan=lifespan,
    )
    app.state.pool = pool
    app.include_router(router)
    return app
