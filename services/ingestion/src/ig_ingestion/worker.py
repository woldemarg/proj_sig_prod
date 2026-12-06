"""The ingestion worker (02 §7.2). `ingestion.process_document` reads a version's source from the blob store, parses
it, chunks it under the version's chunking profile and embeds the chunks through the LLM gateway, then makes the version
`ready` and completes its job with `ingestion.document.ready.v1`. Each step before the last commits on its own and is
idempotent on natural keys, so an attempt that runs again finds what an earlier one wrote (criterion 2 of 02 §10). A
version that is not, or no longer, its document's current version is superseded unprocessed wherever its job finds it:
when it starts, before a step or at finish.

The handler never sets a version `failed`: it raises, and the queue retries the job or lets it die. `sweep` then fails
every version whose job is dead, with `ingestion.document.failed.v1` in the same transaction (IM-28), so an attempt an
operator cancelled cannot fail a version that a retry has queued again. A transaction that writes a document or a
version locks the document's row first, as the API's retry does.
"""

import functools
import hashlib
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx
import psycopg
from ig_common.worker import JobFailed, Task, envelope
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from ig_ingestion import splitter

JOB = "ingestion.process_document"
READY = "ingestion.document.ready.v1"
FAILED = "ingestion.document.failed.v1"
PAUSE, MAX_PAUSE = 0.5, 30.0  # seconds before a gateway request is sent again inside a job, doubling

Cursor = psycopg.Cursor[DictRow]
Call = Callable[..., dict[str, Any]]  # the gateway's answer to (method, path, body)
VERSION = """
SELECT d.corpus_id, d.current_version, v.content_hash
FROM ingestion.documents d JOIN ingestion.document_versions v USING (document_id)
WHERE v.document_id = %s AND v.document_version = %s
"""
STAGE = """
-- a version still waiting for processing, and its document's current one
UPDATE ingestion.document_versions v SET state = 'processing', stage = %s, error = NULL
FROM ingestion.documents d
WHERE d.document_id = v.document_id AND d.current_version = v.document_version AND v.document_id = %s
    AND v.document_version = %s AND v.state IN ('registered', 'processing', 'failed')
"""
# the previous ready version superseded before this one is ready: one ready version a document (migration 0014)
SUPERSEDE = """
UPDATE ingestion.document_versions SET state = 'superseded'
WHERE document_id = %s AND state = 'ready' AND document_version <> %s
"""
MAKE_READY = """
UPDATE ingestion.document_versions SET state = 'ready', stage = NULL, error = NULL, ready_at = now()
WHERE document_id = %s AND document_version = %s
"""
UNPROCESSED = """
UPDATE ingestion.document_versions SET state = 'superseded', stage = NULL
WHERE document_id = %s AND document_version = %s AND state IN ('registered', 'processing', 'failed')
"""
SECTION = """
INSERT INTO ingestion.sections (document_id, document_version, chunking_profile, section_ordinal, text, char_start,
    char_end)
VALUES (%s, %s, %s, 0, %s, 0, %s) ON CONFLICT DO NOTHING
"""
CHUNKS = """
INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal, section_id, text,
    char_start, char_end)
SELECT %s, %s, %s, %s, ordinal - 1, %s, text, start, start + char_length(text)
FROM unnest(%s::text[], %s::integer[]) WITH ORDINALITY AS piece(text, start, ordinal)
ON CONFLICT DO NOTHING
"""
MISSING = """
SELECT chunk_id, text FROM ingestion.chunks c
WHERE corpus_id = %s AND document_id = %s AND document_version = %s AND chunking_profile = %s AND NOT EXISTS (
    SELECT FROM ingestion.chunk_vectors v
    WHERE v.corpus_id = c.corpus_id AND v.chunk_id = c.chunk_id AND v.embedding_profile = %s)
ORDER BY ordinal
"""
VECTORS = """
INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector)
SELECT %s, chunk_id, %s, vector::public.vector FROM unnest(%s::bigint[], %s::text[]) AS added(chunk_id, vector)
ON CONFLICT DO NOTHING
"""
DEAD = """
SELECT j.corpus_id, j.job_id, j.correlation_id, j.error, v.document_id, v.document_version,
       coalesce(v.stage, 'fetch') AS stage
FROM pipeline_api.jobs_v1 j JOIN ingestion.document_versions v
    ON v.document_id = (j.input->>'document_id')::uuid AND v.document_version = (j.input->>'document_version')::integer
WHERE j.job_type = 'ingestion.process_document' AND j.status = 'dead' AND v.state IN ('registered', 'processing')
"""
BOUND = """
SELECT DISTINCT p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE b.kind = 'embedding'
"""


class Chunking(BaseModel):
    """A chunking profile of the one type this worker applies, `recursive_char` (02 §3.1)."""

    type: Literal["recursive_char"]
    chunk_size: int
    chunk_overlap: int
    separators: list[str]


class Embedding(BaseModel):
    """An embedding profile (02 §3.2). A prefix it leaves out is empty, as the gateway reports a route without one."""

    route: str
    expected_model: str
    dimensions: int
    normalise: bool
    query_prefix: str = ""
    passage_prefix: str = ""
    centring: str
    storage: str

    @property
    def embeddable(self) -> bool:
        """Whether this worker embeds under it: not the journal import's running mean, and in full precision."""
        return (self.centring, self.storage) == ("none", "full")


def gateway(url: str, token: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A client of the LLM gateway at `url`, as caller `ingestion` with its service token (08 §6)."""
    headers = {"Authorization": f"Bearer {token}", "X-Caller": "ingestion"}
    return httpx.Client(base_url=url, headers=headers, timeout=httpx.Timeout(90, connect=5), transport=transport)


class _Unprocessed(Exception):
    """The job leaves its version unprocessed: the version is no longer current, or already past processing."""


def handler(
    blobs: Path, client: httpx.Client, texts_per_request: int, deadline_seconds: float
) -> Callable[[Task], None]:
    """`ingestion.process_document` with sources in `blobs` and the gateway behind `client`: at most
    `texts_per_request` texts an embeddings request, a failed request sent again while `deadline_seconds` last."""

    def process(task: Task) -> None:
        cur = task.conn.cursor(row_factory=dict_row)
        given = task.job["input"]
        key = (given["document_id"], given["document_version"])
        [row] = cur.execute(VERSION, key).fetchall()
        scope = (row["corpus_id"], *key, given["chunking_profile"])
        try:  # the first step finds a version no longer current, or past processing
            _stage(task, cur, key, "fetch")
            data = _fetch(blobs, row["content_hash"])
            _stage(task, cur, key, "parse")
            text = _parse(data)
            _stage(task, cur, key, "chunk")
            chunks = _chunk(task, cur, scope, _profile(cur, given["chunking_profile"], Chunking), text)
            _stage(task, cur, key, "embed")
            embedding = _profile(cur, given["embedding_profile"], Embedding)
            _embed(task, cur, scope, embedding, given["embedding_profile"], client, texts_per_request, deadline_seconds)
            fields = ("document_id", "document_version", "chunking_profile", "embedding_profile")
            payload = {name: given[name] for name in fields} | {"chunk_count": chunks}
            with task.finish([(READY, f"document:{key[0]}", payload)]):
                _lock(cur, key[0])
                [now] = cur.execute(VERSION, key).fetchall()
                if now["current_version"] != key[1]:  # a new version was registered while this one was embedded
                    raise _Unprocessed
                cur.execute(SUPERSEDE, key)
                cur.execute(MAKE_READY, key)
                cur.execute("UPDATE ingestion.documents SET state = 'ready' WHERE document_id = %s", key[:1])
        except _Unprocessed:  # superseded if it is still waiting for processing; a version past it stays as it is
            with task.finish([]):
                _lock(cur, key[0])
                cur.execute(UNPROCESSED, key)

    return process


def _lock(cur: Cursor, document_id: str) -> None:
    cur.execute("SELECT FROM ingestion.documents WHERE document_id = %s FOR UPDATE", (document_id,))


def _stage(task: Task, cur: Cursor, key: tuple[str, int], stage: str) -> None:
    """The version, and its document, `processing` at `stage` (02 §7.1), before the step runs; `_Unprocessed` if
    the version is no longer current, or past processing."""
    task.check()
    with cur.connection.transaction():
        _lock(cur, key[0])
        if not cur.execute(STAGE, (stage, *key)).rowcount:
            raise _Unprocessed
        cur.execute("UPDATE ingestion.documents SET state = 'processing' WHERE document_id = %s", key[:1])


def _profile[P: BaseModel](cur: Cursor, profile_id: str, model: type[P]) -> P:
    [row] = cur.execute("SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %s", (profile_id,)).fetchall()
    return _parsed(model, row["config"])


def _parsed[P: BaseModel](model: type[P], config: dict[str, Any]) -> P:
    try:
        return model.model_validate(config)
    except ValidationError:
        message = f"the {model.__name__.lower()} profile is not one this worker applies"
        raise JobFailed("profile_mismatch", message, retryable=False) from None


def _fetch(blobs: Path, content_hash: str) -> bytes:
    try:
        data = (blobs / content_hash).read_bytes()
    except FileNotFoundError:
        raise JobFailed("not_found", "the version's source is not in the blob store", retryable=False) from None
    except OSError as failure:
        message = f"the blob store could not be read: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    if hashlib.sha256(data).hexdigest() != content_hash:
        raise JobFailed("content_rejected", "the stored source does not match its content hash", retryable=False)
    return data


def _parse(data: bytes) -> str:
    """Plain text and Markdown alike (ING-4's blocks come with Stage 5): UTF-8 without a byte-order mark, line breaks
    as `\\n`."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise JobFailed("content_rejected", "the source is not UTF-8 text", retryable=False) from None
    if "\x00" in text:  # PostgreSQL's text holds none
        raise JobFailed("content_rejected", "the source holds a NUL character", retryable=False)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _chunk(task: Task, cur: Cursor, scope: tuple[str, str, int, str], config: Chunking, text: str) -> int:
    """One section, the whole text, and its chunks (02 §3.1 `recursive_char`), in one transaction; how many chunks."""
    pieces = splitter.split(text, config.chunk_size, config.chunk_overlap, config.separators)
    corpus, document, version, profile = scope
    task.check()
    with cur.connection.transaction():
        cur.execute(SECTION, (document, version, profile, text, len(text)))
        [section] = cur.execute(
            "SELECT section_id FROM ingestion.sections"
            " WHERE document_id = %s AND document_version = %s AND chunking_profile = %s AND section_ordinal = 0",
            (document, version, profile),
        ).fetchall()
        texts, starts = [piece for piece, _ in pieces], [start for _, start in pieces]
        cur.execute(CHUNKS, (*scope, section["section_id"], texts, starts))
    return len(pieces)


def _embed(
    task: Task,
    cur: Cursor,
    scope: tuple[str, str, int, str],
    profile: Embedding,
    profile_id: str,
    client: httpx.Client,
    texts_per_request: int,
    deadline_seconds: float,
) -> None:
    """A vector for every chunk of the version still without one, a request at a time, each request's committed. Every
    request carries the job's correlation id and trace context (10 §9); one that fails retryably, the route check's
    too, is sent again while the step's deadline lasts (02 §8)."""
    if not profile.embeddable:
        message = "the embedding profile is the journal import's, or not stored in full precision"
        raise JobFailed("profile_mismatch", message, retryable=False)
    job = task.job
    headers = {"X-Correlation-Id": job["correlation_id"]} | (
        {"traceparent": job["traceparent"]} if job.get("traceparent") else {}
    )
    call = functools.partial(_call, client, headers=headers, deadline=time.monotonic() + deadline_seconds)
    size = min(texts_per_request, _check_route(call, profile).get("max_batch") or texts_per_request)
    missing = cur.execute(MISSING, (*scope, profile_id)).fetchall()
    for start in range(0, len(missing), size):
        batch = missing[start : start + size]
        vectors = _vectors(call, profile, [row["text"] for row in batch])
        task.check()
        literals = [str(vector) for vector in vectors]
        cur.execute(VECTORS, (scope[0], profile_id, [row["chunk_id"] for row in batch], literals))


def _check_route(call: Call, profile: Embedding) -> dict[str, Any]:
    """ING-9: the gateway's route that reports the model, dimension, normalisation and prefixes of the embedding
    profile. Its `max_batch`, if it has one, bounds a request (08 §7)."""
    expected = {
        "route": profile.route,
        "capability": "embeddings",
        "model": profile.expected_model,
        "dimensions": profile.dimensions,
        "normalize": profile.normalise,
        "query_prefix": profile.query_prefix,
        "passage_prefix": profile.passage_prefix,
    }
    routes: list[dict[str, Any]] = call("GET", "/v1/routes")["routes"]
    for route in routes:
        if {name: route.get(name) for name in expected} == expected:
            return route
    raise JobFailed("profile_mismatch", f"route {profile.route} does not report the embedding profile", False)


def _vectors(call: Call, profile: Embedding, texts: list[str]) -> list[list[float]]:
    """The passages' vectors."""
    answer = call("POST", "/v1/embeddings", {"model": profile.route, "input": texts, "input_type": "passage"})
    vectors = [item["embedding"] for item in sorted(answer["data"], key=lambda item: item["index"])]
    if len(vectors) != len(texts) or any(len(vector) != profile.dimensions for vector in vectors):
        raise JobFailed("profile_mismatch", "the gateway's vectors do not have the profile's dimension", False)
    return vectors


def _call(
    client: httpx.Client,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    headers: dict[str, str] | None = None,
    deadline: float = 0.0,
) -> dict[str, Any]:
    """The gateway's answer; its error, as the error model gives it (10 §7), raised as a `JobFailed`. A retryable
    failure is sent again after a pause, doubling, while the pause ends before `deadline` (`time.monotonic`)."""
    pause = PAUSE
    while True:
        try:
            return _attempt(client, method, path, body, headers)
        except JobFailed as failure:
            if not failure.retryable or time.monotonic() + pause > deadline:
                raise
        time.sleep(pause)
        pause = min(2 * pause, MAX_PAUSE)


def _attempt(
    client: httpx.Client, method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str] | None
) -> dict[str, Any]:
    try:
        response = client.request(method, path, json=body, headers=headers)
    except httpx.HTTPError as failure:
        message = f"the gateway could not be reached: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    if response.is_success:
        answer: dict[str, Any] = response.json()
        return answer
    try:
        error = response.json()["error"]
        code, retryable = str(error["code"]), bool(error["retryable"])
    except (ValueError, KeyError, TypeError):
        code, retryable = "upstream_error", response.status_code >= 500
    raise JobFailed(code, f"the gateway answered {response.status_code} to {method} {path}", retryable)


def sweep(conn: psycopg.Connection[Any]) -> int:
    """Fail every version still registered or processing whose job is dead (02 §7.2): the version and, if current, its
    document `failed` with the job's error, and `ingestion.document.failed.v1`, in one transaction a version. Returns
    how many it failed. ponytail: scans the dead jobs at every call; an index on their status if they pile up."""
    cur = conn.cursor(row_factory=dict_row)
    swept = 0
    for candidate in cur.execute(DEAD).fetchall():
        key = (candidate["document_id"], candidate["document_version"])
        with conn.transaction():
            _lock(cur, key[0])
            row = cur.execute(DEAD + " AND v.document_id = %s AND v.document_version = %s", key).fetchone()
            if row is None:  # retried, or failed by another worker, meanwhile
                continue
            cur.execute(
                "UPDATE ingestion.document_versions SET state = 'failed', stage = %s, error = %s"
                " WHERE document_id = %s AND document_version = %s",
                (row["stage"], Jsonb(row["error"]), *key),
            )
            cur.execute(
                "UPDATE ingestion.documents SET state = 'failed' WHERE document_id = %s AND current_version = %s", key
            )
            payload = {
                "document_id": str(key[0]),
                "document_version": key[1],
                "stage": row["stage"],
                "error": row["error"],
            }
            event = envelope(  # a random id, appended once: the version leaves the states this query reads
                FAILED,
                f"document:{key[0]}",
                payload,
                producer="ingestion",
                corpus_id=row["corpus_id"],
                correlation_id=str(row["correlation_id"]),
                causation_id=str(row["job_id"]),
            )
            cur.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event),))
        swept += 1
    return swept


def routes_ready(url: str, client: httpx.Client) -> Callable[[], bool]:
    """The worker's `/ready` (02 §9; criterion 6 of 02 §10): true once the gateway's routes report every embedding
    profile bound to a corpus that this worker embeds under, and from then on. While none is bound, true whenever the
    gateway answers. Each job checks its own profile again."""
    passed = False

    def ready() -> bool:
        nonlocal passed
        if passed:
            return True
        call = functools.partial(_call, client)  # one request each
        with psycopg.connect(url) as conn:
            configs = [config for (config,) in conn.execute(BOUND)]
        try:
            profiles = [profile for profile in (_parsed(Embedding, c) for c in configs) if profile.embeddable]
            if not profiles:
                call("GET", "/v1/routes")
                return True
            for profile in profiles:
                _check_route(call, profile)
        except JobFailed:
            return False
        passed = True
        return True

    return ready
