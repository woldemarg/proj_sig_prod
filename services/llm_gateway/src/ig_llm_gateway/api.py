"""The LLM gateway's API (08): embeddings behind route keys, for the callers each route names (GW-3 to GW-7, GW-9 to
GW-12). Chat, streaming and fallback arrive with Stage 8.

`create(config, environ, max_body_bytes)` builds the app on a `Gateway`, the state that a routes file (08 §3.1) and the
environment give: the callers' service tokens and the backends' keys, under the variables the file names. At start-up
every route is probed once, and `/ready` holds only while every probe returned a vector of its route's `dimensions`. A
request makes exactly one upstream attempt, never retried, and a caller that disconnects cancels it. No text, vector or
credential is logged.
"""

import asyncio
import contextlib
import hmac
import logging
import math
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from ig_common import http
from ig_common.http import ApiError
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, StringConstraints, ValidationError, model_validator

log = logging.getLogger("ig_llm_gateway")
PROBE = "probe"  # the one input of a route's start-up probe
UNKNOWN = "_unknown"  # the route label of a request for no route: never a route key, so a caller adds no label
RouteKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Caller = Literal["ingestion", "navigation", "description"]
Text = Annotated[str, StringConstraints(min_length=1)]
BEARER = HTTPBearer(
    scheme_name="serviceToken",
    description="A service token; the token's service must equal the X-Caller header.",
    auto_error=False,
)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Backend(Strict):
    type: Literal["openai"]  # an OpenAI-compatible endpoint, the one backend type so far (08 §2.1)
    base_url: str
    key_variable: str  # the environment variable that holds the provider key


class Timeouts(Strict):
    connect: PositiveFloat
    read: PositiveFloat
    write: PositiveFloat
    pool: PositiveFloat


class Route(Strict):
    capability: Literal["embeddings"]  # chat routes arrive with Stage 8
    backend: str
    model: str
    timeouts: Timeouts
    max_concurrency: int = Field(ge=1)
    dimensions: int = Field(ge=1)
    normalize: bool
    query_prefix: str = ""
    passage_prefix: str = ""
    max_batch: int = Field(ge=1)
    callers: list[Caller]


class Config(Strict):
    """The routes file (08 §3.1): the backends, the variable holding each caller's service token, the routes."""

    backends: dict[str, Backend]
    callers: dict[Caller, str]
    routes: dict[RouteKey, Route]

    @model_validator(mode="after")
    def _references_exist(self) -> "Config":
        for key, route in self.routes.items():
            if route.backend not in self.backends:
                raise ValueError(f"route {key} names an unknown backend {route.backend}")
            if unlisted := sorted(set(route.callers) - set(self.callers)):
                raise ValueError(f"route {key} names callers without a token variable: {', '.join(unlisted)}")
        return self


def load(path: Path) -> Config:
    try:
        return Config.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise SystemExit(f"the routes file is invalid: {error}") from None


class EmbeddingsRequest(Strict):
    model: RouteKey
    input: Text | Annotated[list[Text], Field(min_length=1)]
    input_type: Literal["query", "passage"]


class Embedding(BaseModel):
    index: int = Field(ge=0)
    embedding: list[float]


class EmbeddingsUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class EmbeddingsResponse(BaseModel):
    object: Literal["list"]
    data: list[Embedding]
    model: str
    route: RouteKey
    provider: str
    dimensions: int = Field(ge=1)
    usage: EmbeddingsUsage


# what a caller reads of a route besides its key and provider: not its timeouts, concurrency or callers
PUBLISHED = {"capability", "model", "dimensions", "normalize", "query_prefix", "passage_prefix", "max_batch"}


class RouteInfo(BaseModel):
    route: RouteKey
    capability: Literal["chat", "embeddings"]
    provider: str
    model: str
    dimensions: int | None = Field(default=None, ge=1)
    normalize: bool | None = None
    query_prefix: str | None = None
    passage_prefix: str | None = None
    max_input_tokens: int | None = Field(default=None, ge=1)  # not checked before Stage 5 (plan), so never set yet
    max_batch: int | None = Field(default=None, ge=1)


class Routes(BaseModel):
    routes: list[RouteInfo]


def _failure(response: httpx.Response, backend: str) -> ApiError:
    """The error of 08 §6 for a provider's answer that is not a success."""
    status = response.status_code
    if status == 429:
        after = response.headers.get("Retry-After", "")
        retry = {"Retry-After": after if after.isdigit() else "1"}
        return ApiError("rate_limited", f"backend {backend} is rate limiting", headers=retry)
    if status == 408:
        return ApiError("upstream_timeout", f"backend {backend} timed out")
    if status in (401, 403):
        return ApiError("upstream_error", f"backend {backend} refused the gateway's key", retryable=False)
    if 400 <= status < 500:
        return ApiError("invalid_request", f"backend {backend} rejected the request", {"status": status})
    return ApiError("upstream_error", f"backend {backend} failed")


def _unit(vector: list[float]) -> list[float]:
    norm = math.hypot(*vector)
    if not norm:  # the same input gets the same zero vector again
        raise ApiError("upstream_error", "the model returned a zero vector, which has no direction", retryable=False)
    return [value / norm for value in vector]


class Gateway:
    """The gateway's state on `config`: the backends' keys and the callers' tokens from `environ`, the upstream client
    (`transport` carries its requests: a test's provider), each route's probe and requests in flight, and the counters
    of `/metrics`."""

    def __init__(self, config: Config, environ: Mapping[str, str], transport: httpx.AsyncBaseTransport | None) -> None:
        variables = [backend.key_variable for backend in config.backends.values()] + list(config.callers.values())
        if missing := sorted({name for name in variables if not environ.get(name, "").strip()}):
            raise SystemExit("invalid configuration: " + "; ".join(f"{name} is not set" for name in missing))
        self.config = config
        self.keys = {name: environ[backend.key_variable] for name, backend in config.backends.items()}
        self.tokens = {caller: environ[variable].encode() for caller, variable in config.callers.items()}
        if len(set(self.tokens.values())) < len(self.tokens):  # one caller could pass for another
            raise SystemExit("invalid configuration: two callers have the same service token")
        self.client = httpx.AsyncClient(transport=transport)
        self.probed = dict.fromkeys(config.routes, False)
        self.in_flight: Counter[str] = Counter()
        self.counts: defaultdict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)  # metric, labels

    async def upstream(
        self, route: Route, texts: list[str], headers: dict[str, str]
    ) -> tuple[list[list[float]], str, EmbeddingsUsage]:
        """One request to the route's backend: its vectors in input order, its model name and its usage."""
        backend = self.config.backends[route.backend]
        try:
            response = await self.client.post(
                f"{backend.base_url}/embeddings",
                json={"model": route.model, "input": texts},
                headers={"Authorization": f"Bearer {self.keys[route.backend]}", **headers},
                timeout=httpx.Timeout(**route.timeouts.model_dump()),
            )
        except httpx.TimeoutException:
            raise ApiError("upstream_timeout", f"backend {route.backend} did not answer in time") from None
        except httpx.RequestError:
            raise ApiError("upstream_error", f"backend {route.backend} could not be reached") from None
        if not response.is_success:
            raise _failure(response, route.backend)
        try:  # the provider's model name, which may be more precise than the route's, and its usage
            answer = response.json()
            data = sorted(answer["data"], key=lambda item: item["index"])
            vectors = [[float(value) for value in item["embedding"]] for item in data]
            usage = answer.get("usage") or {}
            used = EmbeddingsUsage(
                prompt_tokens=usage.get("prompt_tokens", 0), total_tokens=usage.get("total_tokens", 0)
            )
            model = str(answer.get("model") or route.model)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):  # a ValidationError is a ValueError
            raise ApiError("upstream_error", f"backend {route.backend} answered in another shape") from None
        if [item["index"] for item in data] != list(range(len(texts))) or any(
            len(vector) != route.dimensions or not all(map(math.isfinite, vector)) for vector in vectors
        ):
            message = f"backend {route.backend} did not answer one finite {route.dimensions}-dimension vector per input"
            raise ApiError("upstream_error", message)
        return vectors, model, used

    @contextlib.asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        for key, route in self.config.routes.items():  # rule 1 of 08 §7: a failed probe keeps /ready false
            try:
                await self.upstream(route, [PROBE], {})
                self.probed[key] = True
            except ApiError as error:
                log.error("route %s failed its start-up probe: %s", key, error.message)
        yield
        await self.client.aclose()

    def ready(self) -> bool:
        return all(self.probed.values())

    def metrics(self) -> str:
        snapshot = sorted(self.counts.items())  # one step: this runs in a worker thread while requests add counters
        lines = []
        for name in sorted({metric for (metric, _), _ in snapshot}):
            lines.append(f"# TYPE {name} counter")
            lines.extend(
                f"{name}{{{','.join(f'{k}="{v}"' for k, v in labels)}}} {value:.15g}"
                for (metric, labels), value in snapshot
                if metric == name
            )
        lines.append("# TYPE ig_gateway_in_flight gauge")
        lines.extend(f'ig_gateway_in_flight{{route="{key}"}} {self.in_flight[key]}' for key in self.config.routes)
        return "\n".join(lines) + "\n"

    def authenticated(
        self,
        caller: Annotated[Caller, Header(alias="X-Caller", description="Service id of the caller.")],
        credentials: Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)],
    ) -> Caller:
        token = self.tokens.get(caller)
        sent = (
            credentials.credentials.encode("latin-1") if credentials else b""
        )  # the bytes as sent (no token is blank)
        if token is None or not hmac.compare_digest(sent, token):
            raise ApiError("unauthenticated", "the request needs the service token of its X-Caller")
        return caller

    async def embed(self, body: EmbeddingsRequest, caller: Caller, headers: dict[str, str]) -> EmbeddingsResponse:
        route = self.config.routes.get(body.model)
        if route is None:
            raise ApiError("not_found", f"no route {body.model}")
        if caller not in route.callers:
            raise ApiError("forbidden", f"route {body.model} is not for {caller}")
        texts = [body.input] if isinstance(body.input, str) else body.input
        if len(texts) > route.max_batch:
            raise ApiError("payload_too_large", f"route {body.model} takes at most {route.max_batch} inputs")
        if self.in_flight[body.model] >= route.max_concurrency:
            message = f"route {body.model} has {route.max_concurrency} requests in flight"
            raise ApiError("rate_limited", message, headers={"Retry-After": "1"})
        prefix = route.query_prefix if body.input_type == "query" else route.passage_prefix
        self.in_flight[body.model] += 1
        try:
            vectors, model, used = await self.upstream(route, [prefix + text for text in texts], headers)
        finally:
            self.in_flight[body.model] -= 1
        return EmbeddingsResponse(
            object="list",
            data=[Embedding(index=i, embedding=_unit(v) if route.normalize else v) for i, v in enumerate(vectors)],
            model=model,
            route=body.model,
            provider=route.backend,
            dimensions=route.dimensions,
            usage=used,
        )


def create(
    config: Config,
    environ: Mapping[str, str],
    max_body_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """The gateway on `config`, refusing bodies above `max_body_bytes`; `transport` carries its upstream requests (a
    test's provider)."""
    gateway = Gateway(config, environ, transport)
    app = http.create_app(
        "InsightGraph LLM Gateway", "1.0.0", gateway.ready, gateway.metrics, gateway.lifespan, max_body_bytes
    )
    Authenticated = Annotated[Caller, Depends(gateway.authenticated)]

    @app.post(
        "/v1/embeddings",
        tags=["inference"],
        response_model=EmbeddingsResponse,
        responses=http.errors(400, 401, 403, 404, 413, 429, 502, 504),
    )
    async def embeddings(
        request: Request,
        body: EmbeddingsRequest,
        caller: Authenticated,
        traceparent: Annotated[str | None, Header(description="W3C trace context.")] = None,
    ) -> EmbeddingsResponse | Response:
        """One vector per input, in input order. Embedding routes have no fallback."""
        correlation = request.state.correlation_id  # the caller's, or the one created for this request
        headers = {"X-Correlation-Id": correlation} | ({"traceparent": traceparent} if traceparent else {})
        trace = (traceparent or "").split("-")  # version, trace id, parent id, flags
        route = config.routes.get(body.model)
        started, outcome, used = time.monotonic(), "internal_error", 0
        work = asyncio.ensure_future(gateway.embed(body, caller, headers))
        gone = asyncio.ensure_future(request.receive())  # the body is read, so the next message is a disconnect
        try:
            await asyncio.wait((work, gone), return_when=asyncio.FIRST_COMPLETED)
            if not work.done():  # the caller left
                outcome = "cancelled"
                return Response(status_code=499)  # nobody reads it
            answer = work.result()
            outcome, used = "ok", answer.usage.total_tokens
            return answer
        except ApiError as error:
            outcome = error.code
            raise
        finally:
            work.cancel()  # rule 5 of 08 §7: a caller that left cancels its upstream request; no-op once answered
            gone.cancel()
            seconds = time.monotonic() - started
            key = body.model if route else UNKNOWN
            labels = (("route", key), ("caller", caller), ("outcome", outcome))
            gateway.counts["ig_gateway_requests_total", labels] += 1
            gateway.counts["ig_gateway_tokens_total", labels[:2]] += used
            gateway.counts["ig_gateway_request_seconds_total", labels] += seconds
            log.info(
                "embeddings route=%s caller=%s provider=%s model=%s outcome=%s seconds=%.3f tokens=%d",
                key,
                caller,
                route.backend if route else "-",
                route.model if route else "-",
                outcome,
                seconds,
                used,
                extra={"correlation_id": correlation, "trace_id": trace[1] if len(trace) == 4 else None},
            )

    @app.get("/v1/routes", tags=["introspection"], responses=http.errors(400, 401), response_model_exclude_none=True)
    def routes(caller: Authenticated) -> Routes:
        """What each route resolves to. Callers compare it with their bound profile at start-up."""
        return Routes(
            routes=[
                RouteInfo(route=key, provider=route.backend, **route.model_dump(include=PUBLISHED))
                for key, route in config.routes.items()
                if caller in route.callers
            ]
        )

    return app
