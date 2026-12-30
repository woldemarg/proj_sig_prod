"""The HTTP base of every API: the error model (10 §7), identity, correlation and idempotency (10 §9), health,
readiness and metrics (09 §10), diagnostics (11 §4).

`create_app` returns a FastAPI app with `/health`, `/ready`, `/metrics` and `/diagnostics`; a service adds its routes.
An API on the database passes `pool(...)`, and a route takes a `Connection` from it. A route that needs an identity
depends on `role(name)`, which gives it the user. A route raises `ApiError` to answer with an error; a database
that cannot be reached is `dependency_unavailable`. Every response carries `X-Correlation-Id`: the request's, if it is
a UUID, or a new one. With `max_body_bytes`, a request whose body may be longer is `payload_too_large` before it is
read.
"""

import contextlib
import hashlib
import importlib.metadata
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from typing import Annotated, Any

import psycopg
from fastapi import Depends, FastAPI, Header, Path, Query, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.security import APIKeyHeader
from psycopg import sql
from psycopg.rows import dict_row, tuple_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from ig_common import settings, tracing

log = logging.getLogger("ig_common.http")
# The codes of 10 §7 that the APIs answer with so far, and their statuses; a code joins with its first caller.
STATUS = {
    "invalid_request": 400,
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "payload_too_large": 413,
    "unsupported_media_type": 415,
    "content_rejected": 422,
    "rate_limited": 429,
    "internal_error": 500,
    "upstream_error": 502,
    "dependency_unavailable": 503,
    "upstream_timeout": 504,
}
RETRYABLE = {"rate_limited", "internal_error", "upstream_error", "dependency_unavailable", "upstream_timeout"}
QUIET = 15.0  # seconds an event stream says nothing before it sends a comment, so that no reader's timeout ends it
COMMENT = ":\n\n"  # a line of an event stream that is no event
ROLES = ("reader", "curator", "operator", "admin")  # 11 §6: each role includes the ones before it
CORPUS = r"^[a-z][a-z0-9-]{0,39}$"  # a corpus id; in a path, also an alias (10 §9)
Conn = psycopg.Connection[dict[str, Any]]
CorpusId = Annotated[str, Path(pattern=CORPUS)]
Limit = Annotated[int, Query(ge=1, le=500)]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class ApiError(Exception):
    """An error answer; `retryable` overrides the code's (10 §7), `headers` go with it (`Retry-After`)."""

    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code, self.message, self.details, self.retryable, self.headers = code, message, details, retryable, headers


class Error(BaseModel):
    """The error object of 10 §7; an absent optional field is left out, never null."""

    code: str
    message: str
    retryable: bool
    details: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)
    correlation_id: uuid.UUID
    trace_id: str | None = Field(default=None, exclude_if=lambda value: value is None)


class ErrorResponse(BaseModel):
    error: Error


class Status(BaseModel):
    status: str


class Diagnostics(BaseModel):
    build: dict[str, str]  # the version of each of the process's own packages
    settings: dict[str, Any]  # its effective configuration, every secret left out (11 §4)


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """The `responses` of a route that answers with these error statuses, for its OpenAPI document."""
    return {status: {"model": ErrorResponse, "description": "An error (10 §7)."} for status in statuses}


def gauges(samples: Iterable[tuple[str, str, Any]]) -> str:
    """`/metrics` text of `(family, corpus_id, value)` samples, one gauge family each; a value that is not a number,
    such as a JSON null, is no sample."""
    families: dict[str, list[str]] = {}
    for family, corpus_id, value in samples:
        if isinstance(value, int | float):
            families.setdefault(family, []).append(f'{family}{{corpus_id="{corpus_id}"}} {value}')
    return "".join(f"# TYPE {name} gauge\n" + "\n".join(lines) + "\n" for name, lines in families.items())


def error_body(error: ApiError, correlation_id: str) -> dict[str, Any]:
    """The common error object of `error` (10 §7), as an answer carries it and an event stream's `error` event."""
    body = Error(
        code=error.code,
        message=error.message,
        retryable=error.code in RETRYABLE if error.retryable is None else error.retryable,
        details=error.details,
        correlation_id=uuid.UUID(correlation_id),
    )
    return ErrorResponse(error=body).model_dump(mode="json")


def _answer(request: Request, error: ApiError) -> JSONResponse:
    content = error_body(error, request.state.correlation_id)
    return JSONResponse(content, status_code=STATUS[error.code], headers=error.headers)


def event(data: str, name: str | None = None) -> str:
    """One server-sent event: `data`, a line without a line break (JSON as `json.dumps` writes it), under `name` when
    given."""
    return (f"event: {name}\n" if name else "") + f"data: {data}\n\n"


def events(stream: AsyncIterator[str] | Iterator[str]) -> StreamingResponse:
    """An event stream of `stream`'s events, sent as they come, and kept by no cache. The app's middleware passes it
    through unbuffered, and a caller that leaves cancels `stream` where it waits; a plain iterator is read on a worker
    thread, and stops at its next event."""
    return StreamingResponse(stream, media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


def _utc(conn: Conn) -> None:
    conn.execute("SET TIME ZONE 'UTC'")  # timestamps in UTC (10 §9), whatever zone the session started in


def pool(url: str, size: int, wait: float, prepare_threshold: int | None = 5) -> ConnectionPool[Conn]:
    """A pool of `size` connections to `url` for an API: autocommit, rows as dicts, timestamps in UTC. A request waits
    `wait` seconds for a connection, then the database is `dependency_unavailable`. A connection prepares a statement,
    and may keep its plan, once it has run it more than `prepare_threshold` times; never if None."""
    kwargs = {"autocommit": True, "row_factory": dict_row, "prepare_threshold": prepare_threshold}
    return ConnectionPool(
        url, min_size=1, max_size=size, timeout=wait, open=False, connection_class=Conn, kwargs=kwargs, configure=_utc
    )


def migrated(pool: ConnectionPool[Conn], version: int) -> bool:
    """Whether the database's migration ledger is at `version`, the last migration the caller reads, or beyond."""
    with pool.connection(timeout=2) as conn:
        [row] = conn.execute("SELECT max(version) AS version FROM public.schema_migrations").fetchall()
    return row["version"] is not None and row["version"] >= version


def corpus(conn: Conn, name: str) -> str:
    """The corpus `name` names, as its id or one of its aliases (10 §9); `not_found` if none."""
    query = "SELECT corpus_id FROM pipeline_api.corpora_v1 WHERE corpus_id = %s OR %s = ANY(aliases)"
    row = conn.execute(query, (name, name)).fetchone()
    if row is None:
        raise ApiError("not_found", f"no corpus or alias {name}")
    return str(row["corpus_id"])


def _connection(request: Request) -> Iterator[Conn]:
    with request.app.state.pool.connection() as conn:
        yield conn


# Routes declare the identity first: a request without one is refused before a connection opens. The connection goes
# back when the route returns, so an answer that is a stream holds none while it is read.
Connection = Annotated[Conn, Depends(_connection, scope="function")]
USER = APIKeyHeader(name="X-User-Id", scheme_name="userId", auto_error=False)
USER_ROLES = APIKeyHeader(name="X-User-Roles", scheme_name="userRoles", auto_error=False)


def role(needed: str) -> Callable[..., str]:
    """A dependency that gives the user named by the identity headers (10 §9), if they hold `needed` or above."""
    sufficient = set(ROLES[ROLES.index(needed) :])

    def identity(user: str | None = Security(USER), roles: str | None = Security(USER_ROLES)) -> str:
        user = (user or "").strip()
        if not user:
            raise ApiError("unauthenticated", "the request carries no X-User-Id")
        if sufficient.isdisjoint(r.strip() for r in (roles or "").split(",")):
            raise ApiError("forbidden", f"this operation needs the role {needed}")
        return user

    return identity


def idempotent[M: BaseModel](
    conn: psycopg.Connection[Any],
    table: sql.Composable,
    user: str,
    key: str | None,
    request: object,
    model: type[M],
    run: Callable[[], M],
) -> M:
    """Run `run` in one transaction on `conn` and return its answer. With a key, the answer is stored in `table`
    (columns `key`, `fingerprint`, `response`) in that transaction, and the same key from the same user with the
    same `request` returns it again, as a `model`; with anything else, `conflict`. A request that raises stores
    nothing."""
    fingerprint = hashlib.sha256(json.dumps([user, request], sort_keys=True, default=str).encode()).hexdigest()
    with conn.transaction():
        if key is not None:
            claim = sql.SQL("INSERT INTO {} (key, fingerprint) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING key")
            if conn.execute(claim.format(table), (key, fingerprint)).fetchone() is None:  # waits for a concurrent one
                query = sql.SQL("SELECT fingerprint, response FROM {} WHERE key = %s").format(table)
                [(stored, response)] = conn.cursor(row_factory=tuple_row).execute(query, (key,)).fetchall()
                if stored != fingerprint:
                    raise ApiError("conflict", "the Idempotency-Key was used with another request")
                return model.model_validate(response)
        answer = run()
        if key is not None:
            store = sql.SQL("UPDATE {} SET response = %s WHERE key = %s").format(table)
            conn.execute(store, (Jsonb(answer.model_dump(mode="json")), key))
        return answer


class _App(FastAPI):
    def openapi(self) -> dict[str, Any]:
        """FastAPI's document, conformed to 10 §7 and §9: no `422` of its request validation, which the API answers
        as `400 invalid_request` (a `422` an operation declares, `content_rejected`, stays), and the two identity
        headers as one security requirement (both are needed), not as two alternatives."""
        if self.openapi_schema is None:
            document = super().openapi()
            for operation in (op for item in document["paths"].values() for op in item.values()):
                if "HTTPValidationError" in str(operation["responses"].get("422")):
                    del operation["responses"]["422"]
                if "security" in operation:
                    operation["security"] = [{name: [] for need in operation["security"] for name in need}]
            for unused in ("HTTPValidationError", "ValidationError"):
                document.get("components", {}).get("schemas", {}).pop(unused, None)
        return super().openapi()


def create_app(
    title: str,
    version: str,
    ready: Callable[[], bool],
    metrics: Callable[[], str],
    lifespan: Callable[[FastAPI], contextlib.AbstractAsyncContextManager[None]] | None = None,
    max_body_bytes: int | None = None,
    pool: ConnectionPool[Conn] | None = None,
) -> FastAPI:
    """An app with the error model, correlation ids, `/health`, `/ready` (`ready()` true, and not raising) and
    `/metrics` (`metrics()`, the Prometheus text format). A route that puts a dict in `request.state.operation` has it
    logged when it ends, one line with its status and seconds. `pool` and `lifespan` are alternatives: with `pool`, the
    app's lifespan opens it without waiting, so a process whose database is unreachable stays alive and not ready, and
    closes it."""
    if pool is not None:

        @contextlib.asynccontextmanager
        async def lifespan(app: FastAPI) -> AsyncIterator[None]:
            pool.open()
            try:
                yield
            finally:
                tracing.drained(tracing.EXIT)  # here too: the signal may end the process before its `atexit`
                pool.close()

    app = _App(title=title, version=version, lifespan=lifespan)
    app.state.pool = pool

    @app.middleware("http")
    async def correlate(request: Request, call_next: Callable[[Request], Any]) -> Response:
        try:
            correlation = str(uuid.UUID(request.headers.get("X-Correlation-Id", "")))
        except ValueError:
            correlation = str(uuid.uuid4())
        request.state.correlation_id = correlation
        began = time.perf_counter()
        length = request.headers.get("Content-Length")
        try:
            if max_body_bytes is not None and (
                "Transfer-Encoding" in request.headers or int(length or 0) > max_body_bytes
            ):
                message = f"the body has no length, or a length above {max_body_bytes} bytes"
                response = _answer(request, ApiError("payload_too_large", message))
            else:
                response = await call_next(request)
        except Exception:
            log.exception("request failed", extra={"correlation_id": correlation})
            failed = ApiError("internal_error", "the request failed; the log has its correlation id")
            response = _answer(request, failed)
        response.headers["X-Correlation-Id"] = correlation
        if operation := getattr(request.state, "operation", None):
            said = operation | {"status": response.status_code, "seconds": round(time.perf_counter() - began, 3)}
            corpus_id = request.path_params.get("corpus_id")
            log.info("operation", extra={"operation": said, "correlation_id": correlation, "corpus_id": corpus_id})
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _answer(request, error)

    @app.exception_handler(psycopg.OperationalError)  # also a pool that has no connection to give
    async def unavailable(request: Request, error: psycopg.OperationalError) -> JSONResponse:
        log.warning("database unavailable", exc_info=error, extra={"correlation_id": request.state.correlation_id})
        return _answer(request, ApiError("dependency_unavailable", "the database is unavailable"))

    @app.exception_handler(RequestValidationError)
    async def malformed(request: Request, error: RequestValidationError) -> JSONResponse:
        # The top-level fields, never the input: a deeper part of a location may be a mapping's key.
        fields = sorted({".".join(str(part) for part in e["loc"][:2]) for e in error.errors()})
        return _answer(request, ApiError("invalid_request", "the request is malformed", {"fields": fields}))

    @app.exception_handler(HTTPException)
    async def routing(request: Request, error: HTTPException) -> JSONResponse:  # no such path, or not that method
        code = "not_found" if error.status_code == 404 else "invalid_request"
        return _answer(request, ApiError(code, str(error.detail)))

    @app.get("/health", tags=["operations"])
    def health() -> Status:
        return Status(status="ok")

    @app.get("/ready", tags=["operations"], responses=errors(503))
    def readiness() -> Status:
        try:
            is_ready = ready()
        except Exception:
            log.warning("readiness check failed", exc_info=True)
            is_ready = False
        if not is_ready:
            raise ApiError("dependency_unavailable", "not ready: a dependency is unreachable or not prepared")
        return Status(status="ready")

    @app.get("/metrics", tags=["operations"], response_class=PlainTextResponse)
    def exposition() -> str:
        return metrics()

    @app.get("/diagnostics", tags=["operations"], responses=errors(401, 403))
    def diagnostics(_: Annotated[str, Depends(role("operator"))]) -> Diagnostics:
        build = {d.name: d.version for d in importlib.metadata.distributions() if d.name.startswith("ig-")}
        return Diagnostics(build=build, settings=settings.EFFECTIVE)

    return app
