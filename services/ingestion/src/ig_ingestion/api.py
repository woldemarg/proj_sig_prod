"""The ingestion API (02 §6.1): documents and their versions, submissions and batches. The contract is
`docs/ssd/contracts/ingestion.openapi.yaml`; a test compares it with the document generated here.

Reads need `reader`, registrations and submissions `curator`, a load and sealing `operator`. A `{corpus_id}` in a path
may be an alias, resolved through `pipeline_api.corpora_v1`. The `POST` operations take an `Idempotency-Key`, recorded
in `ingestion.idempotency_keys`. An upload is stored in the blob directory under its content hash, in the transaction
that registers it; a refused upload stores nothing.
"""

import dataclasses
import hashlib
import re
import uuid
from collections.abc import Callable, Collection, Mapping
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, File, Form, Query, Request, Response, UploadFile
from ig_common import http
from ig_common.http import Conn, Connection, CorpusId, IdempotencyKey, Limit
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field, RootModel, model_validator

from ig_ingestion import blobstore, demonstrations, loader, sealing

SCHEMA_VERSION = 50  # the last migration this release reads; `/ready` needs the database at it or beyond
POOL_SIZE = 4
POOL_WAIT = 5  # seconds a request waits for a connection before it is dependency_unavailable
FORM_BYTES = 2**16  # the body beside the file: the other fields and the multipart framing
METADATA_BYTES = 2**14
IDEMPOTENCY = sql.Identifier("ingestion", "idempotency_keys")
TRACEPARENT = re.compile(r"^[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")  # an invalid one is dropped

DocumentState = Literal["registered", "duplicate", "processing", "ready", "failed", "deleted"]
VersionState = Literal["registered", "duplicate", "processing", "ready", "failed", "superseded", "deleted"]


@dataclasses.dataclass(frozen=True)
class Config:
    blobs: Path
    max_upload_bytes: int
    media_types: frozenset[str]
    seal_max_chunks: int
    demonstrations: Path | None


class Registered(BaseModel):
    document_id: uuid.UUID
    document_version: int
    state: VersionState


class Registration(BaseModel):
    """A registration's answer, as its Idempotency-Key gives it again."""

    status: int
    registered: Registered


class Version(BaseModel):
    document_version: int
    content_hash: str
    byte_size: int | None
    state: VersionState
    stage: Literal["fetch", "parse", "chunk", "embed"] | None
    error: dict[str, Any] | None
    chunk_count: int
    ready_at: datetime | None
    sealed_batch_seq: int | None
    retired_batch_seq: int | None


class Document(BaseModel):
    document_id: uuid.UUID
    corpus_id: str
    external_id: str
    title: str
    media_type: str | None
    metadata: dict[str, Any]
    current_version: int
    state: DocumentState
    duplicate_of: uuid.UUID | None
    submission_id: uuid.UUID | None
    registered_at: datetime
    byte_size: int | None  # the current version's


class DocumentDetail(Document):
    versions: list[Version]


class DocumentList(BaseModel):
    items: list[Document]
    next_cursor: str | None
    total: int  # the documents the filters match, on every page
    total_bytes: int  # their current versions' bytes


Label = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]*$")]


class SubmissionRequest(BaseModel):
    label: Label
    declared_documents: Annotated[int, Field(ge=0, le=2**31 - 1)] | None = None


class LoadRequest(BaseModel):
    """Either `titles` or a `demonstration`."""

    label: Label
    titles: Annotated[list[loader.Title], Field(min_length=1, max_length=1000)] | None = None
    demonstration: Annotated[str, Field(pattern=demonstrations.NAME)] | None = None

    @model_validator(mode="after")
    def _names_one_source(self) -> LoadRequest:
        if (self.titles is None) == (self.demonstration is None):
            raise ValueError("a load takes titles or a demonstration")
        return self


class Load(BaseModel):
    submission_id: uuid.UUID
    job_id: uuid.UUID


class Submission(BaseModel):
    submission_id: uuid.UUID


class SubmissionProgress(BaseModel):
    submission_id: uuid.UUID
    corpus_id: str
    label: str
    declared_documents: int | None
    created_at: datetime
    documents: dict[str, int]


class LoadResult(BaseModel):
    documents: int
    skipped: int
    batches: list[int]


class LoadJob(BaseModel):
    job_id: uuid.UUID
    status: Literal["queued", "running", "succeeded", "failed", "dead", "cancelled"]
    result: LoadResult | None


class ListedSubmission(SubmissionProgress):
    job: LoadJob | None  # a load's job (02 §7.7)


class SubmissionList(BaseModel):
    items: list[ListedSubmission]
    next_cursor: str | None


class Sealed(BaseModel):
    batch_id: uuid.UUID
    batch_seq: int


class Batch(BaseModel):
    batch_id: uuid.UUID
    batch_seq: int
    state: Literal["open", "sealed"]
    sealed_at: datetime | None
    chunks_added: int
    chunks_retired: int
    documents: int


class BatchList(BaseModel):
    items: list[Batch]
    next_cursor: str | None


Sealing = RootModel[Sealed | None]  # a seal's answer; none: nothing was pending


Reader = Annotated[str, Depends(http.role("reader"))]
Curator = Annotated[str, Depends(http.role("curator"))]
Operator = Annotated[str, Depends(http.role("operator"))]
BATCH = sql.SQL(", ").join(map(sql.Identifier, Batch.model_fields))
# The first document of the corpus whose current version has this content and is, or will be, ready (ING-2);
# the caller says which corpus and content
ORIGINAL = """
SELECT d.document_id
FROM ingestion.documents d
JOIN ingestion.document_versions v ON (v.document_id, v.document_version) = (d.document_id, d.current_version)
WHERE d.corpus_id = {} AND v.content_hash = {} AND v.state IN ('registered', 'processing', 'ready')
ORDER BY d.registered_at, d.document_id
LIMIT 1"""
# A document of the corpus with its current version, whose state is the document's (IM-36); the caller adds its
# conditions. A duplicate names the original that it has now: the recorded one may have gone, or hold other content
FIELDS = sql.SQL(", ").join(sql.Identifier(name) for name in Document.model_fields if name != "duplicate_of")
DOCUMENTS = sql.SQL(
    "SELECT {}, CASE state WHEN 'duplicate' THEN coalesce(({}), duplicate_of) END AS duplicate_of"
    " FROM ingestion.documents JOIN ingestion.document_versions USING (document_id)"
    " WHERE document_version = current_version AND corpus_id = %(corpus)s"
).format(FIELDS, sql.SQL(ORIGINAL.format("documents.corpus_id", "document_versions.content_hash")))
# The same, for a registration or a retry; the caller adds the last condition
CURRENT = """
SELECT d.document_id, d.current_version AS document_version, v.state, v.content_hash, v.chunking_profile
FROM ingestion.documents d
JOIN ingestion.document_versions v ON (v.document_id, v.document_version) = (d.document_id, d.current_version)
WHERE d.corpus_id = %s AND """
# A new document at version 1, or the next version of a known one; a registration's fields replace the document's
REGISTER = """
WITH document AS (
    INSERT INTO ingestion.documents AS d (corpus_id, external_id, title, media_type, metadata, current_version,
                                          duplicate_of, submission_id)
    VALUES (%(corpus)s, %(external_id)s, %(title)s, %(media_type)s, %(metadata)s::jsonb, 1, %(original)s,
            %(submission_id)s)
    ON CONFLICT (corpus_id, external_id) DO UPDATE
    SET title = excluded.title, media_type = excluded.media_type, metadata = excluded.metadata,
        current_version = d.current_version + 1, duplicate_of = excluded.duplicate_of,
        submission_id = excluded.submission_id
    RETURNING document_id, current_version
)
INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, byte_size, state,
                                         chunking_profile, embedding_profile)
SELECT document_id, current_version, %(content_hash)s, %(byte_size)s, %(state)s, %(chunking)s, %(embedding)s
FROM document
RETURNING document_id::text, document_version"""
VERSIONS = """
SELECT v.document_version, v.content_hash, v.byte_size, v.state, v.stage, v.error, count(c.chunk_id) AS chunk_count,
       v.ready_at, v.sealed_batch_seq, v.retired_batch_seq
FROM ingestion.document_versions v
JOIN ingestion.documents d USING (document_id)
LEFT JOIN ingestion.chunks c ON (c.corpus_id, c.document_id, c.document_version, c.chunking_profile)
                              = (d.corpus_id, v.document_id, v.document_version, v.chunking_profile)
WHERE v.document_id = %s
GROUP BY v.document_id, v.document_version
ORDER BY v.document_version"""
# The corpus's submissions, each with its documents by state, those registered under it and those a load's titles hold
# (02 §7.7), and a load's job; the caller adds its conditions
SUBMISSIONS = """
SELECT s.submission_id, s.corpus_id, s.label, s.declared_documents, s.created_at,
       coalesce((SELECT jsonb_object_agg(state, n) FROM (
           SELECT v.state, count(*) AS n
           FROM ingestion.documents d
           JOIN ingestion.document_versions v
               ON (v.document_id, v.document_version) = (d.document_id, d.current_version)
           WHERE d.submission_id = s.submission_id OR d.document_id IN (
               SELECT t.document_id FROM ingestion.submission_titles t WHERE t.submission_id = s.submission_id)
           GROUP BY v.state
       ) counts), '{}') AS documents,
       (SELECT jsonb_build_object('job_id', j.job_id, 'status', j.status, 'result', j.result)
        FROM pipeline_api.jobs_v1 j WHERE j.job_id = s.job_id) AS job
FROM ingestion.submissions s
WHERE s.corpus_id = %(corpus)s"""
# One registration of a corpus at a time, and one load request: each sees the ones before it
LOCK = "SELECT pg_advisory_xact_lock(hashtext('ingestion.documents'), hashtext(%s))"

router = APIRouter(prefix="/v1/corpora/{corpus_id}")
deployment = APIRouter(prefix="/v1")


@deployment.get("/demonstrations", tags=["demonstrations"], responses=http.errors(401, 403))
def list_demonstrations(who: Reader, request: Request) -> demonstrations.DemonstrationList:
    return demonstrations.DemonstrationList(items=demonstrations.listed(request.app.state.config.demonstrations))


def decide(
    current: Mapping[str, Any], digest: str, find: Callable[[], uuid.UUID | None]
) -> tuple[bool, uuid.UUID | None]:
    """ING-1 to ING-3 for content `digest` under the document whose current version is `current` (empty for a new
    external id): whether the upload repeats that version, and the document it duplicates. `find` gives the corpus's
    first document whose current version has the content (ING-2); it is asked for a new document, and for a
    duplicate's own content, whose original may hold other content now."""
    repeat = current.get("content_hash") == digest  # ING-1
    duplicate = repeat and current["state"] == "duplicate"
    original = find() if not current or duplicate else None
    return repeat and (original is not None or not duplicate), original


def _registrable(conn: Conn, corpus: str) -> dict[str, Any]:
    """The corpus's bound profiles by kind; `conflict` without the chunking and the embedding profile a registration
    needs."""
    query = "SELECT kind, profile_id FROM pipeline_api.corpus_profiles_v1 WHERE corpus_id = %s"
    profiles = {row["kind"]: row["profile_id"] for row in conn.execute(query, (corpus,))}
    if not {"chunking", "embedding"} <= profiles.keys():
        raise http.ApiError("conflict", "the corpus binds no chunking or no embedding profile")
    return profiles


def _metadata(conn: Conn, raw: str | None) -> str:
    """The metadata as the JSON object text the database stores, within the size limit; PostgreSQL decides what JSON
    it accepts, and refuses one nested deeper than its parser's stack (16 KiB can be)."""
    if raw is None:
        return "{}"
    query = "SELECT jsonb_typeof(%s::jsonb) = 'object' AS ok"
    try:
        ok = len(raw.encode()) <= METADATA_BYTES and conn.execute(query, (raw,)).fetchall() == [{"ok": True}]
    except psycopg.DataError, psycopg.errors.StatementTooComplex:
        ok = False
    if not ok:
        message = f"metadata is not a JSON object of at most {METADATA_BYTES} bytes"
        raise http.ApiError("invalid_request", message, {"fields": ["metadata"]})
    return raw


@router.post(
    "/documents",
    status_code=202,
    tags=["documents"],
    responses=http.errors(400, 401, 403, 404, 409, 413, 415)
    | {200: {"model": Registered, "description": "The same content is already the current version."}},
)
def register_document(
    who: Curator,
    corpus_id: CorpusId,
    external_id: Annotated[str, Form(min_length=1, max_length=256)],
    title: Annotated[str, Form(min_length=1, max_length=1000)],
    file: Annotated[UploadFile, File()],
    conn: Connection,
    request: Request,
    response: Response,
    media_type: Annotated[str | None, Form()] = None,
    metadata: Annotated[str | None, Form()] = None,
    submission_id: Annotated[uuid.UUID | None, Form()] = None,
    key: IdempotencyKey = None,
) -> Registered:
    config: Config = request.app.state.config
    if nul := sorted(name for name, value in (("external_id", external_id), ("title", title)) if "\x00" in value):
        raise http.ApiError("invalid_request", "a field holds a NUL character", {"fields": nul})
    media = (media_type or file.content_type or "").split(";")[0].strip().lower()
    if media not in config.media_types:
        message = "the media type is not accepted"
        raise http.ApiError("unsupported_media_type", message, {"accepted": sorted(config.media_types)})
    data = file.file.read(config.max_upload_bytes + 1)
    if len(data) > config.max_upload_bytes:
        raise http.ApiError("payload_too_large", f"the file is larger than {config.max_upload_bytes} bytes")
    if not data:
        raise http.ApiError("invalid_request", "the file is empty", {"fields": ["file"]})
    digest = hashlib.sha256(data).hexdigest()
    fields = {
        "external_id": external_id,
        "title": title,
        "media_type": media,
        "metadata": _metadata(conn, metadata),
        "submission_id": submission_id,
        "content_hash": digest,
        "byte_size": len(data),
    }
    cause = request.state.correlation_id
    trace = request.headers.get("traceparent", "")

    def run() -> Registration:
        corpus = http.corpus(conn, corpus_id)
        conn.execute(LOCK, (corpus,))  # a repeat, a version and a duplicate each see the ones before them
        profiles = _registrable(conn, corpus)
        query = "SELECT FROM ingestion.submissions WHERE submission_id = %s AND corpus_id = %s"
        if submission_id and conn.execute(query, (submission_id, corpus)).fetchone() is None:
            raise http.ApiError("invalid_request", "no such submission in the corpus", {"fields": ["submission_id"]})
        current = conn.execute(CURRENT + "d.external_id = %s", (corpus, external_id)).fetchone() or {}

        def found() -> uuid.UUID | None:
            row = conn.execute(ORIGINAL.format("%s", "%s"), (corpus, digest)).fetchone()
            return None if row is None else row["document_id"]

        repeat, original = decide(current, digest, found)
        if repeat:
            return Registration(status=200, registered=Registered(**current))
        # otherwise the document's next version (ING-3), or a duplicate's that no current document holds any more
        state: VersionState = "duplicate" if original else "registered"
        blobstore.store(config.blobs, digest, data)
        params = fields | {"corpus": corpus, "state": state, "original": original}
        params |= {"chunking": profiles["chunking"], "embedding": profiles["embedding"]}
        [row] = conn.execute(REGISTER, params).fetchall()
        document, version = row["document_id"], row["document_version"]
        if original is None:
            job = {
                "job_type": "ingestion.process_document",
                "corpus_id": corpus,
                "scope": {"kind": "document_version", "id": f"{document}:{version}"},
                "profile_id": profiles["chunking"],
                "input": {
                    "document_id": document,
                    "document_version": version,
                    "chunking_profile": profiles["chunking"],
                    "embedding_profile": profiles["embedding"],
                },
                "correlation_id": cause,
                "causation_id": cause,
                "traceparent": trace if TRACEPARENT.match(trace) else None,
            }
            conn.execute("SELECT pipeline.enqueue_document_job(%s)", (Jsonb(job),))
        registered = Registered(document_id=document, document_version=version, state=state)
        return Registration(status=202, registered=registered)

    request_fields = fields | {"corpus": corpus_id}
    answer = http.idempotent(conn, IDEMPOTENCY, who, key, {"register_document": request_fields}, Registration, run)
    response.status_code = answer.status
    return answer.registered


@router.get("/documents", tags=["documents"], responses=http.errors(400, 401, 403, 404))
def list_documents(
    who: Reader,
    corpus_id: CorpusId,
    conn: Connection,
    state: DocumentState | None = None,
    submission_id: uuid.UUID | None = None,
    cursor: Annotated[uuid.UUID | None, Query(description="Opaque; the `next_cursor` of the previous page.")] = None,
    limit: Limit = 100,
) -> DocumentList:
    matched = DOCUMENTS + sql.SQL(
        " AND (%(state)s::text IS NULL OR state = %(state)s)"
        " AND (%(submission)s::uuid IS NULL OR submission_id = %(submission)s)"
    )
    page = sql.SQL(  # the newest first; the cursor is the last document shown
        " AND (%(after)s::uuid IS NULL OR (registered_at, document_id) < (SELECT registered_at, document_id"
        " FROM ingestion.documents WHERE document_id = %(after)s))"
        " ORDER BY registered_at DESC, document_id DESC LIMIT %(limit)s"
    )
    totals = sql.SQL("SELECT count(*) AS total, coalesce(sum(byte_size), 0) AS total_bytes FROM ({}) d").format(matched)
    params = {"corpus": http.corpus(conn, corpus_id), "state": state, "submission": submission_id, "after": cursor}
    items = [Document(**row) for row in conn.execute(matched + page, params | {"limit": limit})]
    [summed] = conn.execute(totals, params)
    after = str(items[-1].document_id) if len(items) == limit else None
    return DocumentList(items=items, next_cursor=after, **summed)


@router.get("/documents/{document_id}", tags=["documents"], responses=http.errors(400, 401, 403, 404))
def get_document(who: Reader, corpus_id: CorpusId, document_id: uuid.UUID, conn: Connection) -> DocumentDetail:
    query = DOCUMENTS + sql.SQL(" AND document_id = %(document)s")
    row = conn.execute(query, {"corpus": http.corpus(conn, corpus_id), "document": document_id}).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no document {document_id} in the corpus")
    return DocumentDetail(**row, versions=[Version(**v) for v in conn.execute(VERSIONS, (document_id,))])


@router.delete(
    "/documents/{document_id}",
    status_code=202,
    response_class=Response,
    tags=["documents"],
    responses=http.errors(400, 401, 403, 404, 409) | {202: {"description": "Deleted."}},
)
def delete_document(who: Curator, corpus_id: CorpusId, document_id: uuid.UUID, conn: Connection) -> Response:
    """02 §7.4 (PL-35): the current version `deleted` and, while it is in flight, the older `ready` one, its chunks
    retired by the next seal; the job of the version cancelled in the same transaction. A repeat changes nothing."""
    with conn.transaction():
        corpus = http.corpus(conn, corpus_id)
        # the document's row first, as every writer of a version: a worker's step or finish, a retry or the sweep sees
        # the deletion whole, or goes first; a registration that commits after it makes the document's next version
        lock = "SELECT FROM ingestion.documents WHERE corpus_id = %s AND document_id = %s FOR UPDATE"
        if conn.execute(lock, (corpus, document_id)).fetchone() is None:
            raise http.ApiError("not_found", f"no document {document_id} in the corpus")
        [row] = conn.execute(CURRENT + "d.document_id = %s", (corpus, document_id)).fetchall()
        if row["state"] == "duplicate":
            raise http.ApiError("conflict", "the current version is a duplicate, with no chunk and no job")
        conn.execute(
            "UPDATE ingestion.document_versions SET state = 'deleted', stage = NULL"
            " WHERE document_id = %s AND (document_version = %s OR state = 'ready')",
            (document_id, row["document_version"]),
        )
        # its job, queued, running (whose finish is then refused) or dead, never to run again
        conn.execute(
            "SELECT pipeline.cancel_document_job(job_id) FROM pipeline_api.jobs_v1"
            " WHERE job_type = 'ingestion.process_document' AND scope->>'id' = %s"
            " AND status IN ('queued', 'running', 'dead')",
            (f"{document_id}:{row['document_version']}",),
        )
    return Response(status_code=202)


@router.post(
    "/documents/{document_id}:retry",
    status_code=202,
    tags=["documents"],
    responses=http.errors(400, 401, 403, 404, 409),
)
def retry_document(
    who: Curator, corpus_id: CorpusId, document_id: uuid.UUID, conn: Connection, key: IdempotencyKey = None
) -> Registered:
    def run() -> Registered:
        corpus = http.corpus(conn, corpus_id)
        # the document's row first, then its current version read after the lock: a registration of its next version
        # or another retry that went first is seen whole
        lock = "SELECT FROM ingestion.documents WHERE corpus_id = %s AND document_id = %s FOR UPDATE"
        if conn.execute(lock, (corpus, document_id)).fetchone() is None:
            raise http.ApiError("not_found", f"no document {document_id} in the corpus")
        [row] = conn.execute(CURRENT + "d.document_id = %s", (corpus, document_id)).fetchall()
        if row["state"] not in ("registered", "processing", "failed"):
            raise http.ApiError("conflict", f"the current version is {row['state']}; it has no job to retry")
        # its dead job, or the one an operator cancelled, back to the queue; one claimed meanwhile comes back unchanged
        query = (
            "SELECT pipeline.retry_document_job(job_id)->>'status' AS status FROM pipeline_api.jobs_v1"
            " WHERE job_type = 'ingestion.process_document' AND scope->>'id' = %s AND profile_id = %s"
            " AND status IN ('dead', 'cancelled')"
        )
        scope = f"{document_id}:{row['document_version']}"
        if conn.execute(query, (scope, row["chunking_profile"])).fetchall() != [{"status": "queued"}]:
            raise http.ApiError("conflict", "the version's job is neither dead nor cancelled")
        conn.execute(
            "UPDATE ingestion.document_versions SET state = 'registered', stage = NULL, error = NULL"
            " WHERE document_id = %s AND document_version = %s",
            (document_id, row["document_version"]),
        )
        return Registered(document_id=document_id, document_version=row["document_version"], state="registered")

    request = {"retry_document": [corpus_id, str(document_id)]}
    return http.idempotent(conn, IDEMPOTENCY, who, key, request, Registered, run)


@router.post("/submissions", status_code=201, tags=["submissions"], responses=http.errors(400, 401, 403, 404, 409))
def create_submission(
    who: Curator, corpus_id: CorpusId, body: SubmissionRequest, conn: Connection, key: IdempotencyKey = None
) -> Submission:
    def run() -> Submission:
        [row] = conn.execute(
            "INSERT INTO ingestion.submissions (corpus_id, label, declared_documents) VALUES (%s, %s, %s)"
            " RETURNING submission_id",
            (http.corpus(conn, corpus_id), body.label, body.declared_documents),
        ).fetchall()
        return Submission(**row)

    request = {"create_submission": [corpus_id, body.model_dump()]}
    return http.idempotent(conn, IDEMPOTENCY, who, key, request, Submission, run)


def _declared(root: Path | None, body: LoadRequest) -> list[tuple[str | None, str]]:
    """The rows of a load: a document's external id, where its source declares one, and its title."""
    if body.demonstration is None:
        return [(None, title) for title in body.titles or ()]
    try:
        return demonstrations.declared(root, body.demonstration)
    except LookupError as error:
        raise http.ApiError("not_found", str(error)) from error
    except (OSError, ValueError) as error:
        raise http.ApiError("conflict", f"demonstration {body.demonstration}: {loader.told(error)}") from error


@router.post("/submissions:load", status_code=202, tags=["submissions"], responses=http.errors(400, 401, 403, 404, 409))
def load_submission(
    who: Operator,
    corpus_id: CorpusId,
    body: LoadRequest,
    conn: Connection,
    request: Request,
    key: IdempotencyKey = None,
) -> Load:
    """02 §7.7 (PL-99, PL-190): a submission declaring each document, its rows and its load job, in one transaction
    under the corpus's registration lock, so that two requests at once start one load."""
    cause = request.state.correlation_id
    trace = request.headers.get("traceparent", "")

    def run() -> Load:
        corpus = http.corpus(conn, corpus_id)
        rows = _declared(request.app.state.config.demonstrations, body)
        conn.execute(LOCK, (corpus,))
        chunking = _registrable(conn, corpus)["chunking"]  # each title's registration would be refused otherwise
        query = (
            "SELECT job_id::text FROM pipeline_api.jobs_v1"
            " WHERE corpus_id = %s AND job_type = %s AND status IN ('queued', 'running')"
        )
        if (unfinished := conn.execute(query, (corpus, loader.JOB)).fetchone()) is not None:
            raise http.ApiError("conflict", "a load of the corpus is queued or running", unfinished)
        [row] = conn.execute(
            "INSERT INTO ingestion.submissions (corpus_id, label, declared_documents) VALUES (%s, %s, %s)"
            " RETURNING submission_id::text",
            (corpus, body.label, len(rows)),
        ).fetchall()
        submission = row["submission_id"]
        conn.execute(
            "INSERT INTO ingestion.submission_titles (submission_id, ordinal, external_id, title)"
            " SELECT %s, ordinal, known, title"
            " FROM unnest(%s::text[], %s::text[]) WITH ORDINALITY AS t (known, title, ordinal)",
            (submission, [known for known, _ in rows], [title for _, title in rows]),
        )
        job = {
            "job_type": loader.JOB,
            "corpus_id": corpus,
            "scope": {"kind": "corpus", "id": submission},  # 10 §5: the submission the request opened
            "profile_id": chunking,
            # the titles are the service's data, not the job's
            "input": {"submission_id": submission}
            | ({"demonstration": body.demonstration} if body.demonstration else {}),
            "correlation_id": cause,
            "causation_id": cause,
            "traceparent": trace if TRACEPARENT.match(trace) else None,
        }
        [enqueued] = conn.execute("SELECT pipeline.enqueue_load_job(%s) AS job_id", (Jsonb(job),)).fetchall()
        update = "UPDATE ingestion.submissions SET job_id = %s WHERE submission_id = %s"
        conn.execute(update, (enqueued["job_id"], submission))
        return Load(submission_id=submission, job_id=enqueued["job_id"])

    request_fields = {"load_submission": [corpus_id, body.model_dump()]}
    return http.idempotent(conn, IDEMPOTENCY, who, key, request_fields, Load, run)


@router.get("/submissions", tags=["submissions"], responses=http.errors(400, 401, 403, 404))
def list_submissions(
    who: Reader,
    corpus_id: CorpusId,
    conn: Connection,
    cursor: Annotated[uuid.UUID | None, Query(description="Opaque; the `next_cursor` of the previous page.")] = None,
    limit: Limit = 100,
) -> SubmissionList:
    query = SUBMISSIONS + (
        " AND (%(after)s::uuid IS NULL OR (s.created_at, s.submission_id) < ("
        "SELECT a.created_at, a.submission_id FROM ingestion.submissions a WHERE a.submission_id = %(after)s))"
        " ORDER BY s.created_at DESC, s.submission_id DESC LIMIT %(limit)s"
    )
    params = {"corpus": http.corpus(conn, corpus_id), "after": cursor, "limit": limit}
    items = [ListedSubmission(**row) for row in conn.execute(query, params)]
    return SubmissionList(items=items, next_cursor=str(items[-1].submission_id) if len(items) == limit else None)


@router.get("/submissions/{submission_id}", tags=["submissions"], responses=http.errors(400, 401, 403, 404))
def get_submission(who: Reader, corpus_id: CorpusId, submission_id: uuid.UUID, conn: Connection) -> SubmissionProgress:
    query = SUBMISSIONS + " AND s.submission_id = %(submission)s"
    row = conn.execute(query, {"corpus": http.corpus(conn, corpus_id), "submission": submission_id}).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no submission {submission_id} in the corpus")
    return SubmissionProgress(**row)


@router.post(
    "/batches:seal",
    tags=["batches"],
    response_model=Sealed,
    responses=http.errors(400, 401, 403, 404, 409) | {204: {"description": "Nothing was pending."}},
)
def seal_batch(
    who: Operator, corpus_id: CorpusId, conn: Connection, request: Request, key: IdempotencyKey = None
) -> Sealed | Response:
    def run() -> Sealing:
        corpus = http.corpus(conn, corpus_id)
        cause = request.state.correlation_id
        sealed = sealing.seal(conn, corpus, request.app.state.config.seal_max_chunks, cause)
        return Sealing(None if sealed is None else Sealed(batch_id=uuid.UUID(sealed[0]), batch_seq=sealed[1]))

    answer = http.idempotent(conn, IDEMPOTENCY, who, key, {"seal_batch": corpus_id}, Sealing, run).root
    return Response(status_code=204) if answer is None else answer


@router.get("/batches", tags=["batches"], responses=http.errors(400, 401, 403, 404))
def list_batches(
    who: Reader,
    corpus_id: CorpusId,
    conn: Connection,
    cursor: Annotated[str | None, Query(pattern=r"^[0-9]{1,18}$", description="Opaque; the previous page's.")] = None,
    limit: Limit = 100,
) -> BatchList:
    query = sql.SQL(
        "SELECT {} FROM ingestion.batches WHERE corpus_id = %s AND batch_seq > %s ORDER BY batch_seq LIMIT %s"
    ).format(BATCH)
    items = [Batch(**row) for row in conn.execute(query, (http.corpus(conn, corpus_id), int(cursor or 0), limit))]
    return BatchList(items=items, next_cursor=str(items[-1].batch_seq) if len(items) == limit else None)


def _metrics(pool: ConnectionPool[Conn]) -> str:
    """Documents by state (02 §4)."""
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT v.state, count(*) AS n FROM ingestion.documents d JOIN ingestion.document_versions v"
            " ON (v.document_id, v.document_version) = (d.document_id, d.current_version) GROUP BY 1 ORDER BY 1"
        )
        lines = [f'ig_ingestion_documents{{state="{row["state"]}"}} {row["n"]}' for row in rows]
    return "\n".join(["# TYPE ig_ingestion_documents gauge", *lines]) + "\n"


def create(
    url: str,
    blobs: Path,
    max_upload_bytes: int,
    media_types: Collection[str],
    seal_max_chunks: int,
    worker_ready: Callable[[], bool] = lambda: True,
    demonstrations: Path | None = None,
) -> FastAPI:
    """The ingestion API on the database at `url`, connected as role `ingestion`, with uploads in the directory
    `blobs`. An upload is at most `max_upload_bytes` of one of `media_types`; a seal adds at most `seal_max_chunks`.
    The folder `demonstrations` holds those of the deployment, which may have none.
    `/ready` also needs `worker_ready`, the route check of the worker that runs in the same process (02 §9)."""
    pool = http.pool(url, POOL_SIZE, POOL_WAIT)
    app = http.create_app(
        "InsightGraph Ingestion API",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION) and blobstore.writable(blobs) and worker_ready(),
        metrics=lambda: _metrics(pool),
        max_body_bytes=max_upload_bytes + FORM_BYTES,
        pool=pool,
    )
    app.state.config = Config(blobs, max_upload_bytes, frozenset(media_types), seal_max_chunks, demonstrations)
    app.include_router(deployment)
    app.include_router(router)
    return app
