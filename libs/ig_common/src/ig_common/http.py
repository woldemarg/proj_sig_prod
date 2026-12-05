"""The HTTP base of every API: the error model (10 §7), identity, correlation and idempotency (10 §9), health,
readiness and metrics (09 §10).

`create_app` returns a FastAPI app with `/health`, `/ready` and `/metrics`; a service adds its routes. A route that
needs an identity depends on `role(name)`. A route raises `ApiError` to answer with an error. Every response carries
`X-Correlation-Id`: the request's, if it is a UUID, or a new one.
"""

import contextlib
import dataclasses
import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

import psycopg
from fastapi import FastAPI, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.security import APIKeyHeader
from psycopg import sql
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

log = logging.getLogger("ig_common.http")
# The codes of 10 §7 that an HTTP API answers with, and their statuses.
STATUS = {
    "invalid_request": 400,
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "profile_mismatch": 409,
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
ROLES = ("reader", "curator", "operator", "admin")  # 11 §6: each role includes the ones before it


class ApiError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


def _absent(value: object) -> bool:
    return value is None


class Error(BaseModel):
    """The error object of 10 §7; an absent optional field is left out, never null."""

    code: str
    message: str
    retryable: bool
    details: dict[str, Any] | None = Field(default=None, exclude_if=_absent)
    correlation_id: uuid.UUID
    trace_id: str | None = Field(default=None, exclude_if=_absent)


class ErrorResponse(BaseModel):
    error: Error


class Status(BaseModel):
    status: str


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """The `responses` of a route that answers with these error statuses, for its OpenAPI document."""
    return {status: {"model": ErrorResponse, "description": "An error (10 §7)."} for status in statuses}


def _answer(request: Request, code: str, message: str, details: dict[str, Any] | None = None) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message, "retryable": code in RETRYABLE}
    if details is not None:
        error["details"] = details
    error["correlation_id"] = request.state.correlation_id
    return JSONResponse({"error": error}, status_code=STATUS[code])


@dataclasses.dataclass(frozen=True)
class Identity:
    user: str
    roles: frozenset[str]


USER = APIKeyHeader(name="X-User-Id", scheme_name="userId", auto_error=False)
USER_ROLES = APIKeyHeader(name="X-User-Roles", scheme_name="userRoles", auto_error=False)


def role(needed: str) -> Callable[..., Identity]:
    """A dependency that admits a request whose identity headers (10 §9) name a user holding `needed` or above."""
    rank = ROLES.index(needed)

    def identity(user: str | None = Security(USER), roles: str | None = Security(USER_ROLES)) -> Identity:
        user = (user or "").strip()
        if not user:
            raise ApiError("unauthenticated", "the request carries no X-User-Id")
        held = frozenset(r.strip() for r in (roles or "").split(",") if r.strip())
        if not any(ROLES.index(r) >= rank for r in held & set(ROLES)):
            raise ApiError("forbidden", f"this operation needs the role {needed}")
        return Identity(user, held)

    return identity


def idempotent(
    conn: psycopg.Connection[Any], table: sql.Composable, key: str | None, request: object, run: Callable[[], Any]
) -> Any:
    """Run `run` in one transaction on `conn` and return its JSON-ready answer. With a key, the answer is stored in
    `table` (columns `key`, `fingerprint`, `response`) in that transaction, and the same key with the same `request`
    returns it again; with another request, `conflict`. A request that raises stores nothing."""
    fingerprint = hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode()).hexdigest()
    with conn.transaction():
        if key is not None:
            claim = sql.SQL("INSERT INTO {} (key, fingerprint) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING key")
            if conn.execute(claim.format(table), (key, fingerprint)).fetchone() is None:  # waits for a concurrent one
                query = sql.SQL("SELECT fingerprint, response FROM {} WHERE key = %s").format(table)
                [(stored, response)] = conn.cursor(row_factory=tuple_row).execute(query, (key,)).fetchall()
                if stored != fingerprint:
                    raise ApiError("conflict", "the Idempotency-Key was used with another request")
                return response
        answer = run()
        if key is not None:
            store = sql.SQL("UPDATE {} SET response = %s WHERE key = %s").format(table)
            conn.execute(store, (Jsonb(answer), key))
        return answer


def create_app(
    title: str,
    version: str,
    ready: Callable[[], bool],
    metrics: Callable[[], str],
    lifespan: Callable[[FastAPI], contextlib.AbstractAsyncContextManager[None]] | None = None,
) -> FastAPI:
    """An app with the error model, correlation ids, `/health`, `/ready` (`ready()` true, and not raising) and
    `/metrics` (`metrics()`, the Prometheus text format)."""
    app = FastAPI(title=title, version=version, lifespan=lifespan)

    @app.middleware("http")
    async def correlate(request: Request, call_next: Callable[[Request], Any]) -> Response:
        try:
            correlation = str(uuid.UUID(request.headers.get("X-Correlation-Id", "")))
        except ValueError:
            correlation = str(uuid.uuid4())
        request.state.correlation_id = correlation
        try:
            response: Response = await call_next(request)
        except Exception:
            log.exception("request failed", extra={"correlation_id": correlation})
            response = _answer(request, "internal_error", "the request failed; the log has its correlation id")
        response.headers["X-Correlation-Id"] = correlation
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _answer(request, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    async def malformed(request: Request, error: RequestValidationError) -> JSONResponse:
        fields = [".".join(str(part) for part in e["loc"]) for e in error.errors()]  # never the input itself
        return _answer(request, "invalid_request", "the request is malformed", {"fields": fields})

    @app.exception_handler(HTTPException)
    async def routing(request: Request, error: HTTPException) -> JSONResponse:
        code = "not_found" if error.status_code == 404 else "invalid_request"
        response = _answer(request, code, str(error.detail))
        response.status_code = error.status_code
        return response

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
            raise ApiError("dependency_unavailable", "the database is unreachable or not migrated")
        return Status(status="ready")

    @app.get("/metrics", tags=["operations"], response_class=PlainTextResponse)
    def exposition() -> str:
        return metrics()

    return app
