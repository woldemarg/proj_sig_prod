"""The operations API (09 §3.2): profiles, corpora, progress, jobs, events and campaigns. The contract is
`docs/ssd/contracts/coordinator.openapi.yaml`; a test compares it with the document generated here.

Every `/v1` operation needs `operator`, or `admin` where marked; the corpus list and a corpus's record need `reader`
(PL-98). A `{corpus_id}` in a path may be an alias, except in `PUT /v1/corpora/{corpus_id}`. Each change writes an
audit row in its transaction; the `POST` operations take an `Idempotency-Key`, recorded in `pipeline.idempotency_keys`.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self, get_args

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from ig_common import http
from ig_common.http import Conn, Connection, CorpusId, IdempotencyKey, Limit
from ig_common.profiles import refused
from psycopg import errors, sql
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from ig_coordinator import scheduler
from ig_coordinator.rules import BUILT, DETECT, EPOCH, GROWN, PASSPORTS, REFRESH, RESOLVED, SEALED, operator_run
from ig_coordinator.scheduler import CONSUMER

SCHEMA_VERSION = 24  # the last migration this release reads; `/ready` needs the database at it or beyond (09 §10)
POOL_SIZE = 4  # bounded (11 §5.1); the operations API serves operators, not traffic
POOL_WAIT = 5  # seconds a request waits for a connection before it is dependency_unavailable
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
    "agent",
    "windows",
]
# A corpus without them has no summaries, no agent, or is searched by its passages' vectors alone (09 §3.2)
OPTIONAL: set[ProfileKind] = {"summary", "agent", "windows"}
ProfileName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
REBUILT: set[ProfileKind] = {"chunking", "embedding"}  # a bound one changes only with a new corpus (09 §8)
# Batch-scoped ordered stages: which of them a corpus binds, and their profiles, are fixed by its first sealed batch
PER_BATCH: set[ProfileKind] = {"extractor", "resolution", "structural", "growth"}
# What fixes a corpus's kinds (09 §6): a query that finds a row once they are fixed, its argument, the kinds then
# bound only with a campaign, and why
FIXED: tuple[tuple[str, str, set[ProfileKind], str], ...] = (
    (
        "SELECT FROM pipeline.events WHERE corpus_id = %s AND event_type = %s LIMIT 1",
        SEALED,
        PER_BATCH,
        "the corpus has a sealed batch: its per-batch kinds are bound or unbound only with a rebuild (09 §6),"
        " and a bound one changes only with a campaign (09 §8)",
    ),
    (
        "SELECT FROM pipeline.jobs WHERE corpus_id = %s AND job_type = %s LIMIT 1",
        DETECT,
        {"analytics"},
        "the corpus has a run job: its analytics profile changes only with a reanalyse campaign (09 §6, §8)",
    ),
    (
        "SELECT FROM pipeline.jobs WHERE corpus_id = %s AND job_type = %s LIMIT 1",
        REFRESH,
        {"passport"},
        "the corpus has a concept refresh job: its passport profile changes only with a repassport campaign"
        " (09 §6, §8)",
    ),
)
JobStatus = Literal["queued", "running", "succeeded", "failed", "dead", "cancelled"]
CampaignKind = Literal["rebuild_corpus", "reextract", "reresolve", "restructure", "regrow", "reanalyse", "repassport"]
# The campaigns built (09 §8): the event of what each one's stage has done (`scheduler.KINDS`: what it rebinds)
CAMPAIGNS = {"regrow": GROWN, "reresolve": RESOLVED, "restructure": BUILT, "repassport": PASSPORTS}


def _pairs(value: Any) -> Any:
    """`kind=name` pairs, comma-separated (a line break of the Compose file is a space), as a mapping; a kind named
    twice is refused."""
    if not isinstance(value, str):
        return value
    pairs = [pair.strip().partition("=")[::2] for pair in value.split(",")]
    if len(dict(pairs)) < len(pairs):
        raise ValueError("a kind is named twice")
    return dict(pairs)


def _every_kind(defaults: dict[str, str]) -> dict[str, str]:
    """Every kind a corpus is processed under has its default; the optional ones may be left out."""
    if missing := sorted(set(get_args(ProfileKind)) - OPTIONAL - defaults.keys()):
        raise ValueError(f"no default profile of kind {', '.join(missing)}")
    return defaults


# A deployment's default profiles (`IG_COORDINATOR_DEFAULT_PROFILES`, 09 §3.2; PL-98): a new corpus's, by kind
DefaultProfiles = Annotated[dict[ProfileKind, ProfileName], BeforeValidator(_pairs), AfterValidator(_every_kind)]


class ProfileRequest(BaseModel):
    kind: ProfileKind
    name: ProfileName
    config: dict[str, Any]


class Profile(BaseModel):
    profile_id: str


def _text(most: int) -> Any:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=most, pattern=r"^[^\x00]*$")


PROMPTS = 500  # characters of a corpus's prompts together: the model reads them with every chunk (03 §3.1)


class EntityType(BaseModel):
    """An entity type to extract; the model reads `description` in place of `label` when it is given."""

    model_config = ConfigDict(extra="forbid")
    label: Annotated[str, _text(100)]
    description: Annotated[str, _text(300)] | None = None


class EntityTypes(BaseModel):
    """A corpus's own entity types (03 §3.1, PL-134): the file the page takes."""

    model_config = ConfigDict(extra="forbid")
    entities: Annotated[list[EntityType], Field(min_length=1, max_length=25)]  # the types the model was trained on
    threshold: Annotated[float, Field(gt=0, lt=1)] | None = None  # the default extractor's when left out

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        labels = [e.label for e in self.entities]
        prompts = [e.description or e.label for e in self.entities]
        if len(set(labels)) < len(labels) or len(set(prompts)) < len(prompts):
            raise ValueError("a label or a description is given twice")
        if sum(map(len, prompts)) > PROMPTS:
            raise ValueError("the labels and descriptions are too long together")
        return self


class CorpusRequest(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    profiles: dict[ProfileKind, str] | None = None
    entity_types: EntityTypes | None = None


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


class CampaignRequest(BaseModel):
    kind: CampaignKind
    to_profile: str


class Campaign(BaseModel):
    campaign_id: uuid.UUID
    corpus_id: str
    kind: CampaignKind
    from_profile: str | None
    to_profile: str | None
    status: Literal["running", "completed", "cancelled"]
    created_by: str
    created_at: datetime
    jobs_succeeded: int
    jobs_dead: int


class JobDetail(Job):
    events: list[Event]


class JobList(BaseModel):
    items: list[Job]
    next_cursor: str | None


class EventList(BaseModel):
    items: list[Event]
    next_after_seq: int | None


Reader = Annotated[str, Depends(http.role("reader"))]
Operator = Annotated[str, Depends(http.role("operator"))]
Admin = Annotated[str, Depends(http.role("admin"))]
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

# A campaign with its jobs counted now (09 §3.2: its progress)
CAMPAIGN = """
SELECT c.campaign_id, c.corpus_id, c.kind, c.from_profile, c.to_profile, c.status, c.created_by, c.created_at,
       count(j.job_id) FILTER (WHERE j.status = 'succeeded') AS jobs_succeeded,
       count(j.job_id) FILTER (WHERE j.status = 'dead') AS jobs_dead
FROM pipeline.campaigns c LEFT JOIN pipeline.jobs j USING (campaign_id)
WHERE c.campaign_id = %s AND c.corpus_id = %s
GROUP BY c.campaign_id"""
UNFINISHED = """
SELECT count(*) AS jobs FROM pipeline.jobs
WHERE corpus_id = %s AND job_type <> 'ingestion.process_document' AND status IN ('queued', 'running', 'dead')"""
# The newest work of a stage: a batch's event, whose cause no campaign job has, or a concept refresh's
APPLIED = """
SELECT (payload->>'batch_seq')::bigint AS batch_seq FROM pipeline.events
WHERE corpus_id = %s AND event_type = %s
  AND (payload @> '{"cause": "batch"}' OR payload @> '{"scope": "concepts"}')
ORDER BY event_seq DESC LIMIT 1"""
# The newest registered profile of each kind and name given (09 §3.2)
NEWEST_PROFILES = """
SELECT DISTINCT ON (p.kind) p.kind, p.profile_id
FROM pipeline.profiles p JOIN unnest(%s::text[], %s::text[]) AS d (kind, name) ON (p.kind, p.name) = (d.kind, d.name)
ORDER BY p.kind, p.created_at DESC"""
BATCHES = """
SELECT payload->>'batch_id' AS batch_id, (payload->>'batch_seq')::bigint AS batch_seq FROM pipeline.events
WHERE corpus_id = %s AND event_type = %s AND (payload->>'batch_seq')::bigint <= %s ORDER BY 2"""

router = APIRouter(prefix="/v1")


def _audit(conn: Conn, request: Request, who: str, action: str, target: str) -> None:
    query = "INSERT INTO pipeline.audit (operator, action, target, correlation_id) VALUES (%s, %s, %s, %s)"
    conn.execute(query, (who, action, target, request.state.correlation_id))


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
    if reason := refused(body.kind, body.config):
        raise http.ApiError("invalid_request", reason)

    def run() -> Profile:
        query = "SELECT pipeline.register_profile(%s, %s, %s) AS profile_id"
        [row] = conn.execute(query, (body.kind, body.name, Jsonb(body.config))).fetchall()
        _audit(conn, request, who, "register_profile", row["profile_id"])
        return Profile(**row)

    return http.idempotent(conn, IDEMPOTENCY, who, key, {"register_profile": body.model_dump()}, Profile, run)


@router.get("/corpora", tags=["registry"], responses=http.errors(401, 403))
def list_corpora(who: Reader, conn: Connection) -> CorpusList:
    return CorpusList(items=_corpora(conn))


@router.get("/corpora/{corpus_id}", tags=["registry"], responses=http.errors(400, 401, 403, 404))
def get_corpus(who: Reader, corpus_id: CorpusId, conn: Connection) -> Corpus:
    return _corpora(conn, http.corpus(conn, corpus_id))[0]


@router.put("/corpora/{corpus_id}", tags=["registry"], responses=http.errors(400, 401, 403, 409))
def put_corpus(who: Admin, corpus_id: CorpusId, body: CorpusRequest, conn: Connection, request: Request) -> Corpus:
    with conn.transaction():
        # The scheduler's lock, so that a campaign's rebinding is not undone from a stale read (09 §8), then the
        # append lock of publish_event: no batch of this corpus is sealed until this commits (09 §5).
        conn.execute(scheduler.HOLD, (corpus_id,))
        conn.execute("SELECT pipeline.lock_events(%s)", (corpus_id,))
        if conn.execute("SELECT FROM pipeline.corpus_aliases WHERE alias = %s", (corpus_id,)).fetchone() is not None:
            raise http.ApiError("conflict", f"{corpus_id} is a corpus alias")
        profiles = body.profiles  # left out: a new corpus binds the defaults, one that exists keeps its own (PL-98)
        new = conn.execute("SELECT FROM pipeline.corpora WHERE corpus_id = %s", (corpus_id,)).fetchone() is None
        if profiles is None and new:
            profiles = _defaults(conn, request.app.state.defaults)  # registered profiles, of a corpus with no history
        if body.entity_types is not None:
            if not new:
                raise http.ApiError("conflict", "the corpus exists: its entity types are set only at its creation")
            if body.profiles is not None or profiles is None or "extractor" not in profiles:
                raise http.ApiError("invalid_request", "entity types need the deployment's default extractor profile")
            profiles["extractor"] = _extractor(conn, profiles["extractor"], body.entity_types)
            _audit(conn, request, who, "register_profile", profiles["extractor"])
        if profiles is not None:  # the defaults too, whose chunks must fit the extractor (PL-118)
            _bindable(conn, corpus_id, profiles)
        conn.execute(
            "INSERT INTO pipeline.corpora (corpus_id, title) VALUES (%s, %s)"
            " ON CONFLICT (corpus_id) DO UPDATE SET title = excluded.title",
            (corpus_id, body.title),
        )
        if profiles is not None:
            kinds = list(profiles)
            conn.execute(
                "DELETE FROM pipeline.corpus_profiles WHERE corpus_id = %s AND kind <> ALL(%s)", (corpus_id, kinds)
            )
            conn.execute(
                "INSERT INTO pipeline.corpus_profiles AS p (corpus_id, kind, profile_id)"
                " SELECT %s::text, * FROM unnest(%s::text[], %s::text[])"
                " ON CONFLICT (corpus_id, kind) DO UPDATE SET profile_id = excluded.profile_id, bound_at = now()"
                " WHERE p.profile_id <> excluded.profile_id",
                (corpus_id, kinds, list(profiles.values())),
            )
        _audit(conn, request, who, "put_corpus", corpus_id)
        return _corpora(conn, corpus_id)[0]


def _defaults(conn: Conn, defaults: dict[ProfileKind, str]) -> dict[ProfileKind, str]:
    """The deployment's default profiles, the newest registered of each kind and name (09 §3.2); `conflict`, naming the
    kinds, while one is not registered yet (a service registers its sets at its start)."""
    rows = conn.execute(NEWEST_PROFILES, (list(defaults), list(defaults.values())))
    found = {row["kind"]: row["profile_id"] for row in rows}
    if missing := sorted(defaults.keys() - found.keys()):
        raise http.ApiError("conflict", "a default profile is not registered yet", {"kinds": missing})
    return found


def _extractor(conn: Conn, base: str, types: EntityTypes) -> str:
    """The extractor profile `base` with the corpus's own entity types, registered as `custom` (03 §3.1): the same
    model, routing and library, so the same worker serves it."""
    [row] = conn.execute("SELECT config FROM pipeline.profiles WHERE profile_id = %s", (base,)).fetchall()
    config = row["config"] | {
        "labels": [e.label for e in types.entities],
        "descriptions": {e.label: e.description for e in types.entities if e.description},
    }
    if types.threshold is not None:
        config["threshold"] = types.threshold
    query = "SELECT pipeline.register_profile('extractor', 'custom', %s) AS profile_id"
    [registered] = conn.execute(query, (Jsonb(config),)).fetchall()
    return str(registered["profile_id"])


def _bindable(conn: Conn, corpus_id: str, profiles: dict[ProfileKind, str]) -> None:
    """Refuses a binding of unknown profiles, one that changes what the corpus's history has fixed (09 §6, §8), or,
    once the history allows it, a new pair of chunks longer than the extractor reads whole."""
    known = conn.execute(
        "SELECT profile_id, kind, config FROM pipeline.profiles WHERE profile_id = ANY(%s)", (list(profiles.values()),)
    )
    found = {row["profile_id"]: row for row in known}
    if wrong := sorted(kind for kind, profile in profiles.items() if found.get(profile, {}).get("kind") != kind):
        raise http.ApiError("invalid_request", "a profile is unknown or of another kind", {"kinds": wrong})
    rows = conn.execute("SELECT kind, profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s", (corpus_id,))
    bound = {row["kind"]: row["profile_id"] for row in rows}
    if rebuilt := sorted(kind for kind in REBUILT if kind in bound and profiles.get(kind) != bound[kind]):
        message = "a bound chunking or embedding profile changes only with a new corpus (09 §8)"
        raise http.ApiError("conflict", message, {"kinds": rebuilt})
    for query, argument, fixed, message in FIXED:  # an omitted kind is unbound: a change too
        changed = sorted(kind for kind in fixed if bound.get(kind) != profiles.get(kind))
        if changed and conn.execute(query, (corpus_id, argument)).fetchone() is not None:
            raise http.ApiError("conflict", message, {"kinds": changed})
    pair: tuple[ProfileKind, ...] = ("chunking", "extractor")  # one already bound passes, so other kinds can change
    configs: list[dict[str, Any]] = [found[profiles[k]]["config"] if k in profiles else {} for k in pair]
    chunking, extractor = configs
    new = any(profiles.get(k) != bound.get(k) for k in pair)
    if new and (size := chunking.get("chunk_size", 0)) > (limit := extractor.get("max_chunk_chars", size)):  # PL-118
        details = {"chunking": profiles["chunking"], "chunk_size": size}
        details |= {"extractor": profiles["extractor"], "max_chunk_chars": limit}
        message = (
            f"chunking profile {profiles['chunking']} cuts chunks of up to {size} characters; extractor profile"
            f" {profiles['extractor']} reads {limit} whole (its max_chunk_chars, 03 §3.1)"
        )
        raise http.ApiError("invalid_request", message, details)


@router.get("/corpora/{corpus_id}/progress", tags=["registry"], responses=http.errors(400, 401, 403, 404))
def progress(who: Operator, corpus_id: CorpusId, conn: Connection) -> Progress:
    corpus_id = http.corpus(conn, corpus_id)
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
    items = [Event(**row) for row in conn.execute(query, (http.corpus(conn, corpus_id), after_seq, limit))]
    return EventList(items=items, next_after_seq=items[-1].event_seq if len(items) == limit else None)


@router.get("/jobs", tags=["jobs"], responses=http.errors(400, 401, 403))
def list_jobs(
    who: Operator,
    conn: Connection,
    corpus_id: Annotated[str | None, Query(pattern=http.CORPUS)] = None,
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
    def run() -> Job:
        if (status := _job(conn, job_id, lock=True)["status"]) != "dead":
            raise http.ApiError("conflict", f"the job is {status}; only a dead job is retried")
        [row] = conn.execute("SELECT pipeline.retry_job(%s) AS job", (job_id,)).fetchall()
        _audit(conn, request, who, "retry_job", str(job_id))
        return Job(**row["job"])

    return http.idempotent(conn, IDEMPOTENCY, who, key, {"retry_job": str(job_id)}, Job, run)


@router.post("/jobs/{job_id}:cancel", tags=["jobs"], responses=http.errors(400, 401, 403, 404, 409))
def cancel_job(who: Operator, job_id: uuid.UUID, conn: Connection, request: Request, key: IdempotencyKey = None) -> Job:
    def run() -> Job:
        job = _job(conn, job_id, lock=True)
        if job["ordering_key"] is not None or job["scope"]["kind"] == "batch":  # a batch's extraction, too
            raise http.ApiError("conflict", "an ordered job or a batch's is replaced only by a campaign (09 §4)")
        if job["status"] not in ("queued", "running", "dead"):
            raise http.ApiError("conflict", f"the job is {job['status']}")
        # A running job's worker finds it no longer leased at its next heartbeat and stops (09 §4).
        [row] = conn.execute("SELECT pipeline.cancel_job(%s) AS job", (job_id,)).fetchall()
        _audit(conn, request, who, "cancel_job", str(job_id))
        return Job(**row["job"])

    return http.idempotent(conn, IDEMPOTENCY, who, key, {"cancel_job": str(job_id)}, Job, run)


@router.post(
    "/corpora/{corpus_id}/analytics:run",
    status_code=202,
    tags=["jobs"],
    responses=http.errors(400, 401, 403, 404, 409),
)
def run_analytics(
    who: Operator, corpus_id: CorpusId, conn: Connection, request: Request, key: IdempotencyKey = None
) -> Job:
    """09 §6.2: under the corpus's scheduler hold, a run on the newest epoch through the same coalescing; the
    key's job for that epoch."""

    def run() -> Job:
        corpus = http.corpus(conn, corpus_id)
        conn.execute(scheduler.HOLD, (corpus,))
        cur = conn.cursor(row_factory=tuple_row)
        store = scheduler.Store(cur, corpus)
        if (profile := store.bound("analytics")) is None:
            raise http.ApiError("conflict", "the corpus's analytics profile is unbound")
        if cur.execute(scheduler.OPEN, (corpus,)).fetchone() is not None:  # it holds the corpus's scheduling
            raise http.ApiError("conflict", "the corpus has an open campaign: no job is created beside it (09 §8)")
        query = "SELECT max((payload->>'epoch')::bigint) FROM pipeline.events WHERE corpus_id = %s AND event_type = %s"
        [(epoch,)] = cur.execute(query, (corpus, EPOCH)).fetchall()
        if epoch is None:
            raise http.ApiError("conflict", "the corpus has no epoch")
        ordering_key = f"{DETECT}|{corpus}"
        # locked, so that a job failing meanwhile is seen dead (fail_job locks its row) and none dies until commit
        query = (
            "SELECT job_id::text, status FROM pipeline.jobs WHERE ordering_key = %s AND status IN ('running', 'dead')"
        )
        unfinished = cur.execute(query + " ORDER BY sequence FOR UPDATE", (ordering_key,)).fetchall()
        if dead := [job for job, status in unfinished if status == "dead"]:
            message = f"the dead job {dead[0]} blocks the runs: retry it (09 §6.1)"
            raise http.ApiError("conflict", message, {"job_id": dead[0]})
        for action in operator_run(corpus, epoch, profile, str(request.state.correlation_id), store):
            scheduler.apply(cur, action)
        query = "SELECT {} FROM pipeline.jobs WHERE ordering_key = %s AND sequence = %s ORDER BY enqueue_seq DESC"
        [job] = conn.execute(sql.SQL(query + " LIMIT 1").format(JOB), (ordering_key, epoch)).fetchall()
        _audit(conn, request, who, "run_analytics", corpus)
        return Job(**job)

    return http.idempotent(conn, IDEMPOTENCY, who, key, {"run_analytics": corpus_id}, Job, run)


def _campaign(conn: Conn, corpus_id: str, campaign_id: uuid.UUID) -> Campaign:
    row = conn.execute(CAMPAIGN, (campaign_id, corpus_id)).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no campaign {campaign_id} of corpus {corpus_id}")
    return Campaign(**row)


def _campaign_jobs(conn: Conn, corpus_id: str, campaign_id: uuid.UUID, kind: str, profile: str) -> list[dict[str, Any]]:
    """A campaign's jobs (09 §8, rule 3), of its `to_profile`, caused by the campaign."""
    common = {"corpus_id": corpus_id, "profile_id": profile, "campaign_id": str(campaign_id)}
    common |= {"correlation_id": str(campaign_id), "causation_id": str(campaign_id)}
    whole = {"kind": "corpus", "id": str(campaign_id)}
    if kind == "regrow":  # a replay job per batch the active run applied, on the campaign's key; the last switches
        [applied] = conn.execute(APPLIED, (corpus_id, GROWN)).fetchall()
        batches = conn.execute(BATCHES, (corpus_id, SEALED, applied["batch_seq"])).fetchall()
        key = f"graph.grow_latent|{corpus_id}|{campaign_id}"
        return [
            common
            | {"job_type": "graph.grow_latent", "scope": {"kind": "batch", "id": str(b["batch_seq"])}}
            | {"ordering_key": key, "sequence": b["batch_seq"]}
            | {"input": {"batch_id": b["batch_id"], "batch_seq": b["batch_seq"], "switch": b is batches[-1]}}
            for b in batches
        ]
    if kind == "reresolve":  # one job, its own switch, on a key of its own: a batch scope would wait (claim rule 3)
        [applied] = conn.execute(APPLIED, (corpus_id, RESOLVED)).fetchall()
        key = f"entity.resolve|{corpus_id}|{campaign_id}"  # its sequence: the last batch it replays (10 §5)
        resolve = {"job_type": "entity.resolve", "scope": whole, "ordering_key": key, "sequence": applied["batch_seq"]}
        return [common | resolve | {"input": {"cause": "reresolve"}}]
    # the other two: one job on the stage's key, at its highest sequence
    job_type = REFRESH if kind == "repassport" else "graph.build_structural"
    key = f"{job_type}|{corpus_id}"
    query = "SELECT max(sequence) AS seq FROM pipeline.jobs WHERE ordering_key = %s"
    [highest] = conn.execute(query, (key,)).fetchall()
    seq = highest["seq"]
    job = common | {"job_type": job_type, "scope": whole, "ordering_key": key, "sequence": seq}
    if kind == "repassport":  # the refresh of every concept, whose sequence is the newest epoch
        return [job | {"input": {"epoch": seq}}]
    return [job | {"input": {"batch_seq": None, "through_change_seq": seq, "cause": "threshold_sweep"}}]


@router.post(
    "/corpora/{corpus_id}/campaigns",
    status_code=202,
    tags=["campaigns"],
    responses=http.errors(400, 401, 403, 404, 409),
)
def start_campaign(
    who: Operator,
    corpus_id: CorpusId,
    body: CampaignRequest,
    conn: Connection,
    request: Request,
    key: IdempotencyKey = None,
) -> Campaign:
    """09 §8, rule 2: under the corpus's scheduler lock and its event lock, its unread events scheduled first; then
    only on a quiet corpus whose stage has done work and which binds the kinds the campaign needs."""

    def run() -> Campaign:
        corpus = http.corpus(conn, corpus_id)
        if body.kind not in CAMPAIGNS:
            raise http.ApiError("invalid_request", f"a {body.kind} campaign arrives with a later stage (09 §8)")
        kind, applied_by = scheduler.KINDS[body.kind], CAMPAIGNS[body.kind]
        conn.execute(scheduler.HOLD, (corpus,))
        conn.execute("SELECT pipeline.lock_events(%s)", (corpus,))
        scheduler.schedule(conn, corpus)  # what its unread events ask for is unfinished work
        known = conn.execute("SELECT kind FROM pipeline.profiles WHERE profile_id = %s", (body.to_profile,)).fetchone()
        if known is None or known["kind"] != kind:
            raise http.ApiError("invalid_request", f"to_profile is not a registered {kind} profile")
        rows = conn.execute("SELECT kind, profile_id FROM pipeline.corpus_profiles WHERE corpus_id = %s", (corpus,))
        bound = {row["kind"]: row["profile_id"] for row in rows}
        # a campaign ends with an epoch, a growth job, which a reresolve reaches through the structural build; a
        # repassport ends with passports
        needed = {kind} | {"reresolve": {"growth", "structural"}, "repassport": set()}.get(body.kind, {"growth"})
        if missing := sorted(needed - bound.keys()):
            raise http.ApiError("conflict", "the campaign needs these kinds bound (09 §8)", {"kinds": missing})
        open_campaign = "SELECT FROM pipeline.campaigns WHERE corpus_id = %s AND status = 'running'"
        if conn.execute(open_campaign, (corpus,)).fetchone() is not None:  # a row of no column is an empty dict
            raise http.ApiError("conflict", "the corpus has an open campaign")
        [quiet] = conn.execute(UNFINISHED, (corpus,)).fetchall()
        if unfinished := quiet["jobs"]:
            raise http.ApiError("conflict", f"the corpus is not quiet: {unfinished} jobs are queued, running or dead")
        if conn.execute(APPLIED, (corpus, applied_by)).fetchone() is None:
            raise http.ApiError("conflict", f"the {kind} stage has done no work yet: nothing to recompute")
        campaign_id = uuid.uuid4()
        conn.execute(
            "INSERT INTO pipeline.campaigns (campaign_id, corpus_id, kind, from_profile, to_profile, status,"
            " created_by) VALUES (%s, %s, %s, %s, %s, 'running', %s)",
            (campaign_id, corpus, body.kind, bound[kind], body.to_profile, who),
        )
        for job in _campaign_jobs(conn, corpus, campaign_id, body.kind, body.to_profile):
            conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(job),))
        _audit(conn, request, who, "start_campaign", str(campaign_id))
        return _campaign(conn, corpus, campaign_id)

    request_body = {"start_campaign": [corpus_id, body.model_dump()]}
    return http.idempotent(conn, IDEMPOTENCY, who, key, request_body, Campaign, run)


@router.get(
    "/corpora/{corpus_id}/campaigns/{campaign_id}", tags=["campaigns"], responses=http.errors(400, 401, 403, 404)
)
def get_campaign(who: Operator, corpus_id: CorpusId, campaign_id: uuid.UUID, conn: Connection) -> Campaign:
    return _campaign(conn, http.corpus(conn, corpus_id), campaign_id)


@router.post(
    "/corpora/{corpus_id}/campaigns/{campaign_id}:cancel",
    tags=["campaigns"],
    responses=http.errors(400, 401, 403, 404, 409),
)
def cancel_campaign(
    who: Operator,
    corpus_id: CorpusId,
    campaign_id: uuid.UUID,
    conn: Connection,
    request: Request,
    key: IdempotencyKey = None,
) -> Campaign:
    """09 §8, rule 5: before its switch job commits; after it the campaign can only complete."""

    def run() -> Campaign:
        corpus = http.corpus(conn, corpus_id)
        _campaign(conn, corpus, campaign_id)
        try:
            [row] = conn.execute("SELECT pipeline.cancel_campaign(%s) AS campaign", (campaign_id,)).fetchall()
        except errors.ObjectNotInPrerequisiteState:
            raise http.ApiError("conflict", "the campaign has switched: it can only complete (09 §8)") from None
        if row["campaign"]["status"] == "completed":
            raise http.ApiError("conflict", "the campaign is completed")
        _audit(conn, request, who, "cancel_campaign", str(campaign_id))
        return _campaign(conn, corpus, campaign_id)

    return http.idempotent(conn, IDEMPOTENCY, who, key, {"cancel_campaign": str(campaign_id)}, Campaign, run)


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


def create(url: str, defaults: dict[ProfileKind, str] | None = None) -> FastAPI:
    """The operations API on the database at `url`, connected as role `coordinator`; `defaults`, the deployment's
    default profiles by kind, are what a corpus created without profiles binds."""
    pool = http.pool(url, POOL_SIZE, POOL_WAIT)
    app = http.create_app(
        "InsightGraph Coordinator Operations API",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION),
        metrics=lambda: _metrics(pool),
        pool=pool,
    )
    app.include_router(router)
    app.state.defaults = defaults or {}
    return app
