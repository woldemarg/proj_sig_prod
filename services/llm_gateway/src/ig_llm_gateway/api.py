"""The LLM gateway's API (08): embeddings and chat behind route keys, for the callers each route names (GW-1, GW-3 to
GW-12), chat whole or streamed.

`create(config, environ, max_body_bytes)` builds the app on a `Gateway`, the state that a routes file (08 §3.1) and the
environment give: the callers' service tokens and the backends' keys, under the variables the file names. At start-up
every embeddings route is probed, and `/ready` holds only while every route has passed: its probe returned a vector of
its `dimensions`. A route that failed, or whose backend a request could not reach (`dependency_unavailable`), is
probed again every `PROBE_SECONDS` until it passes; a route that passed is never probed on a timer (08 §7, rule 1). A
chat route has no probe, so a chat provider never holds ingestion back. A request makes exactly one upstream attempt
per backend, never retried: an embeddings route has one backend, a chat route its fallback list too.
A caller that disconnects cancels the attempt, also inside a stream. No text, vector or credential is logged.
"""

import asyncio
import contextlib
import hmac
import json
import logging
import math
import re
import time
from collections import Counter, defaultdict
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, Header, Request, Response, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from ig_common import http
from ig_common.http import ApiError
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, StringConstraints, model_validator

from ig_llm_gateway import chat, vertex

log = logging.getLogger("ig_llm_gateway")
PROBE = "probe"  # the one input of a route's probe
PROBE_SECONDS = 5.0  # the pace at which a route that has not passed is probed again (08 §7, rule 1)
UNKNOWN = "_unknown"  # the route label of a request for no route: never a route key, so a caller adds no label
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")  # `${NAME}` in a string value of the routes file
NAMES = {"key_variable", "callers"}  # values that name a variable: never expanded, so a slip cannot print a key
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
    # an OpenAI-compatible endpoint, the Anthropic Messages API, or Vertex AI's publisher models (08 §3.1)
    type: Literal["openai", "anthropic", "vertex"]
    base_url: str
    key_variable: str  # the environment variable that holds the provider key; for `vertex`, its credentials file


class Timeouts(Strict):
    connect: PositiveFloat
    read: PositiveFloat
    write: PositiveFloat
    pool: PositiveFloat


class EmbeddingsRoute(Strict):
    capability: Literal["embeddings"]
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


class Fallback(Strict):
    backend: str
    model: str


class ChatRoute(Strict):
    capability: Literal["chat"]
    backend: str
    model: str
    timeouts: Timeouts
    max_concurrency: int = Field(ge=1)
    fallback: list[Fallback] = []
    max_tokens: int = Field(ge=1)  # the most a request may ask for (08 §4)
    effort: chat.Effort
    thinking: chat.Thinking
    callers: list[Caller]

    @model_validator(mode="after")
    def _thinking_off_up_to_high(self) -> "ChatRoute":
        if self.thinking == "disabled" and self.effort in ("xhigh", "max"):
            raise ValueError("thinking can be disabled up to effort high")  # the provider refuses the pair
        return self


Route = Annotated[EmbeddingsRoute | ChatRoute, Field(discriminator="capability")]


class Config(Strict):
    """The routes file (08 §3.1): the backends, the variable holding each caller's service token, the routes."""

    backends: dict[str, Backend]
    callers: dict[Caller, str]
    routes: dict[RouteKey, Route]

    @model_validator(mode="after")
    def _references_exist(self) -> "Config":
        for key, route in self.routes.items():
            # the anthropic type serves chat only, and an openai chat adapter arrives with a self-hosted chat server
            kinds = ("anthropic",) if isinstance(route, ChatRoute) else ("openai", "vertex")
            names = [route.backend] + [other.backend for other in getattr(route, "fallback", [])]
            for name in names:
                if name not in self.backends:
                    raise ValueError(f"route {key} names an unknown backend {name}")
                if self.backends[name].type not in kinds:
                    raise ValueError(f"route {key} needs a backend of type {' or '.join(kinds)}, not {name}")
            if unlisted := sorted(set(route.callers) - set(self.callers)):
                raise ValueError(f"route {key} names callers without a token variable: {', '.join(unlisted)}")
        return self


def expanded(value: Any, environ: Mapping[str, str], unset: set[str]) -> Any:
    """`value` of a parsed routes file with `${NAME}` in each string replaced by the variable; a name that is unset or
    blank is added to `unset`. Values only: a variable cannot change the file's structure, and the values of `NAMES`
    stay as written."""
    if isinstance(value, str):

        def variable(match: re.Match[str]) -> str:
            if not environ.get(match[1], "").strip():
                unset.add(match[1])
            return environ.get(match[1], "")

        return VARIABLE.sub(variable, value)
    if isinstance(value, list):
        return [expanded(item, environ, unset) for item in value]
    if isinstance(value, dict):
        return {key: item if key in NAMES else expanded(item, environ, unset) for key, item in value.items()}
    return value


def load(path: Path, environ: Mapping[str, str]) -> Config:
    unset: set[str] = set()
    try:
        parsed = expanded(json.loads(path.read_text(encoding="utf-8")), environ, unset)
        if unset:
            raise SystemExit("invalid configuration: " + "; ".join(f"{name} is not set" for name in sorted(unset)))
        return Config.model_validate(parsed)
    except (OSError, ValueError) as error:  # a JSON or validation error is a ValueError
        raise SystemExit(f"the routes file is invalid: {error}") from None


InputType = Literal["query", "passage"]


class EmbeddingsRequest(Strict):
    model: RouteKey
    input: Text | Annotated[list[Text], Field(min_length=1)]
    input_type: InputType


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


class ChatMessage(Strict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(Strict):
    model: RouteKey
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)  # accepted and not sent (08 §6)
    max_tokens: int | None = Field(default=None, ge=1)
    stream: bool = False


class ChatUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cached_prompt_tokens: int | None = Field(default=None, ge=0)


class ChatChoice(BaseModel):
    index: int = Field(ge=0)
    message: ChatMessage
    finish_reason: Literal["stop", "length", "content_filter"]


class ChatResponse(BaseModel):
    id: str
    object: Literal["chat.completion"]
    created: int = Field(description="Unix time in seconds.")
    model: str = Field(description="The provider model that answered.")
    route: RouteKey
    provider: str = Field(description="Name of the backend that answered.")
    choices: list[ChatChoice] = Field(min_length=1)
    usage: ChatUsage


class ChunkDelta(BaseModel):
    role: Literal["assistant"] | None = None
    content: str | None = None


class ChunkChoice(BaseModel):
    index: int = Field(ge=0)
    delta: ChunkDelta
    finish_reason: Literal["stop", "length", "content_filter"] | None = None


class ChatChunk(BaseModel):
    """A chunk of a streamed completion (WP8.2), declared beside the completion so the contract holds one operation."""

    id: str
    object: Literal["chat.completion.chunk"]
    created: int
    model: str
    route: RouteKey
    provider: str
    choices: list[ChunkChoice]
    usage: ChatUsage | None = None


def inlined(model: type[BaseModel]) -> dict[str, Any]:
    """`model`'s JSON schema with its nested models written in place, for a media type outside the response model."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolved(node: Any) -> Any:
        if isinstance(node, dict):
            return (
                resolved(defs[node["$ref"].rsplit("/", 1)[1]])
                if "$ref" in node
                else {key: resolved(value) for key, value in node.items()}
            )
        return [resolved(item) for item in node] if isinstance(node, list) else node

    return dict(resolved(schema))


# what a caller reads of a route besides its key and provider: not its timeouts, concurrency, fallback or callers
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


@dataclass
class Record:
    """A request's log line and counters (08 §4), filled in as it runs and written once it ends."""

    kind: str
    route: str  # the route key, or UNKNOWN
    caller: Caller
    correlation_id: str
    trace_id: str | None
    provider: str  # the route's backend and model until a backend answers
    model: str
    outcome: str = "internal_error"
    used: int = 0
    started: float = field(default_factory=time.monotonic)


def _failure(response: httpx.Response, backend: str) -> ApiError:
    """The error of 08 §6 for an OpenAI-compatible provider's answer that is not a success."""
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
    """The gateway's state on `config`: the backends' keys and the callers' tokens from `environ`, the embeddings client
    (`transport` carries its requests: a test's provider) and a chat client per `anthropic` backend, each embeddings
    route's probe, the requests in flight per route, and the counters of `/metrics`."""

    def __init__(self, config: Config, environ: Mapping[str, str], transport: httpx.AsyncBaseTransport | None) -> None:
        variables = [backend.key_variable for backend in config.backends.values()] + list(config.callers.values())
        if missing := sorted({name for name in variables if not environ.get(name, "").strip()}):
            raise SystemExit("invalid configuration: " + "; ".join(f"{name} is not set" for name in missing))
        self.config = config
        self.keys = {name: environ[backend.key_variable] for name, backend in config.backends.items()}
        self.tokens = {caller: environ[variable].encode() for caller, variable in config.callers.items()}
        if len(set(self.tokens.values())) < len(self.tokens):  # one caller could pass for another
            raise SystemExit("invalid configuration: two callers have the same service token")
        for name in ("httpx", "httpcore"):  # their request and connection logs name a backend's address (11 §4)
            logging.getLogger(name).setLevel(logging.WARNING)
        self.client = httpx.AsyncClient(transport=transport)
        self.chats = {
            name: chat.client(backend.base_url, self.keys[name])
            for name, backend in config.backends.items()
            if backend.type == "anthropic"
        }
        self.vertex = {
            name: vertex.Token(self.keys[name]) for name, backend in config.backends.items() if backend.type == "vertex"
        }
        self.probed = {key: False for key, route in config.routes.items() if isinstance(route, EmbeddingsRoute)}
        self.in_flight: Counter[str] = Counter()
        self.counts: defaultdict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)  # metric, labels

    async def upstream(
        self, route: EmbeddingsRoute, texts: list[str], headers: dict[str, str], input_type: InputType = "passage"
    ) -> tuple[list[list[float]], str, EmbeddingsUsage]:
        """One request to the route's backend: its vectors in input order, its model name and its usage."""
        backend = self.config.backends[route.backend]
        if backend.type == "vertex":
            url, body = f"{backend.base_url}/{route.model}:predict", vertex.body(texts, input_type, route.dimensions)
            auth = await self.vertex[route.backend].headers(route.backend)
        else:
            url, body = f"{backend.base_url}/embeddings", {"model": route.model, "input": texts}
            auth = {"Authorization": f"Bearer {self.keys[route.backend]}"}
        try:
            response = await self.client.post(
                url, json=body, headers=auth | headers, timeout=httpx.Timeout(**route.timeouts.model_dump())
            )
        except (httpx.ConnectError, httpx.ConnectTimeout):  # away, not failing: a probe finds it back (08 §6)
            raise ApiError("dependency_unavailable", f"backend {route.backend} could not be reached") from None
        except httpx.TimeoutException:
            raise ApiError("upstream_timeout", f"backend {route.backend} did not answer in time") from None
        except httpx.RequestError:
            raise ApiError("upstream_error", f"backend {route.backend} broke off the request") from None
        if not response.is_success:
            raise _failure(response, route.backend)
        try:  # the provider's model name, which may be more precise than the route's, and its usage
            answer = response.json()
            if backend.type == "vertex":  # in input order; the answer names no model
                vectors, tokens = vertex.parsed(answer)
                indices, model = list(range(len(vectors))), route.model
                used = EmbeddingsUsage(prompt_tokens=tokens, total_tokens=tokens)
            else:
                data = sorted(answer["data"], key=lambda item: item["index"])
                indices = [item["index"] for item in data]
                vectors = [[float(value) for value in item["embedding"]] for item in data]
                usage = answer.get("usage") or {}
                used = EmbeddingsUsage(
                    prompt_tokens=usage.get("prompt_tokens", 0), total_tokens=usage.get("total_tokens", 0)
                )
                model = str(answer.get("model") or route.model)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):  # a ValidationError is a ValueError
            raise ApiError("upstream_error", f"backend {route.backend} answered in another shape") from None
        if indices != list(range(len(texts))) or any(
            len(vector) != route.dimensions or not all(map(math.isfinite, vector)) for vector in vectors
        ):
            message = f"backend {route.backend} did not answer one finite {route.dimensions}-dimension vector per input"
            raise ApiError("upstream_error", message)
        return vectors, model, used

    @contextlib.asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncIterator[None]:
        await self.probe(start=True)
        probing = asyncio.create_task(self.reprobe())
        yield
        probing.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await probing
        await self.client.aclose()
        for client in self.chats.values():
            await client.close()

    async def probe(self, start: bool = False) -> None:
        """Every embeddings route that has not passed, probed once: a vector of its `dimensions` passes it (08 §7,
        rule 1). A failure is told at the start, a pass after it; the probes between are quiet."""
        for key in [key for key, passed in self.probed.items() if not passed]:
            route = self.config.routes[key]
            assert isinstance(route, EmbeddingsRoute)
            try:
                await self.upstream(route, [PROBE], {})
            except ApiError as error:
                if start:
                    log.error("route %s failed its start-up probe: %s", key, error.message)
                continue
            self.probed[key] = True
            if not start:
                log.info("route %s passed its probe", key)

    async def reprobe(self) -> None:
        """`probe`, every `PROBE_SECONDS` for as long as the process serves."""
        while True:
            await asyncio.sleep(PROBE_SECONDS)
            try:
                await self.probe()
            except Exception:  # told, not fatal: a task that died would keep its routes unready for good
                log.exception("the probe of the embeddings routes failed")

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
        sent = credentials.credentials.encode("latin-1") if credentials else b""  # as sent; no token is blank
        if token is None or not hmac.compare_digest(sent, token):
            raise ApiError("unauthenticated", "the request needs the service token of its X-Caller")
        return caller

    def admitted[R: (EmbeddingsRoute, ChatRoute)](self, key: str, kind: type[R], caller: Caller) -> R:
        """Route `key` of capability `kind` for `caller`."""
        route = self.config.routes.get(key)
        if route is None:
            raise ApiError("not_found", f"no route {key}")
        if not isinstance(route, kind):
            raise ApiError("invalid_request", f"route {key} serves {route.capability}")
        if caller not in route.callers:
            raise ApiError("forbidden", f"route {key} is not for {caller}")
        return route

    @contextlib.contextmanager
    def flight(self, key: str, limit: int) -> Iterator[None]:
        """A request in flight on route `key`, refused at the route's limit (08 §7); checked last, so a request the
        gateway would refuse anyway is not told to retry."""
        if self.in_flight[key] >= limit:
            raise ApiError("rate_limited", f"route {key} has {limit} requests in flight", headers={"Retry-After": "1"})
        self.in_flight[key] += 1
        try:
            yield
        finally:
            self.in_flight[key] -= 1

    def failed(self, backend: str, error: ApiError) -> None:
        """An upstream failure, counted by backend (08 §4), also when a fallback then answers."""
        self.counts["ig_gateway_upstream_errors_total", (("backend", backend), ("outcome", error.code))] += 1

    async def embed(self, body: EmbeddingsRequest, caller: Caller, headers: dict[str, str]) -> EmbeddingsResponse:
        route = self.admitted(body.model, EmbeddingsRoute, caller)
        texts = [body.input] if isinstance(body.input, str) else body.input
        if len(texts) > route.max_batch:
            raise ApiError("payload_too_large", f"route {body.model} takes at most {route.max_batch} inputs")
        prefix = route.query_prefix if body.input_type == "query" else route.passage_prefix
        with self.flight(body.model, route.max_concurrency):
            try:
                vectors, model, used = await self.upstream(
                    route, [prefix + text for text in texts], headers, body.input_type
                )
            except ApiError as error:
                self.failed(route.backend, error)
                if error.code == "dependency_unavailable" and self.probed[body.model]:  # 08 §7, rule 1
                    self.probed[body.model] = False
                    log.warning("route %s cannot reach its backend; it is probed until it answers", body.model)
                raise
        return EmbeddingsResponse(
            object="list",
            data=[Embedding(index=i, embedding=_unit(v) if route.normalize else v) for i, v in enumerate(vectors)],
            model=model,
            route=body.model,
            provider=route.backend,
            dimensions=route.dimensions,
            usage=used,
        )

    def record(self, kind: str, key: str, caller: Caller, correlation_id: str, traceparent: str | None) -> Record:
        trace = (traceparent or "").split("-")  # version, trace id, parent id, flags
        route = self.config.routes.get(key)
        return Record(
            kind,
            key if route else UNKNOWN,
            caller,
            correlation_id,
            trace[1] if len(trace) == 4 else None,
            route.backend if route else "-",
            route.model if route else "-",
        )

    def recorded(self, record: Record) -> None:
        seconds = time.monotonic() - record.started
        labels = (("route", record.route), ("caller", record.caller), ("outcome", record.outcome))
        self.counts["ig_gateway_requests_total", labels] += 1
        self.counts["ig_gateway_tokens_total", labels[:2]] += record.used
        self.counts["ig_gateway_request_seconds_total", labels] += seconds
        log.info(
            "%s route=%s caller=%s provider=%s model=%s outcome=%s seconds=%.3f tokens=%d",
            record.kind,
            record.route,
            record.caller,
            record.provider,
            record.model,
            record.outcome,
            seconds,
            record.used,
            extra={"correlation_id": record.correlation_id, "trace_id": record.trace_id},
        )

    def prepared(self, body: ChatRequest, caller: Caller) -> tuple[ChatRoute, list[tuple[str, chat.Call]]]:
        """Chat route `body.model` for `caller`, and its backends in order with what each is sent."""
        route = self.admitted(body.model, ChatRoute, caller)
        if body.max_tokens is None:  # the provider has no default
            raise ApiError("invalid_request", "a chat request needs max_tokens")
        if body.max_tokens > route.max_tokens:
            raise ApiError("invalid_request", f"route {body.model} takes max_tokens up to {route.max_tokens}")
        system, messages = chat.translated([(message.role, message.content) for message in body.messages])
        backends = [(route.backend, route.model)] + [(other.backend, other.model) for other in route.fallback]
        timeouts = route.timeouts.model_dump()
        return route, [
            (backend, chat.Call(model, route.effort, route.thinking, timeouts, system, messages, body.max_tokens))
            for backend, model in backends
        ]

    def fall_back(self, key: str, backend: str, error: ApiError, last: bool, correlation_id: str) -> None:
        """`error` of `backend` on route `key`, counted, and raised unless the route's next backend may answer (08 §7,
        rule 3)."""
        self.failed(backend, error)
        if last or not chat.falls_back(error):
            raise error
        message = "route %s: backend %s failed with %s; the next backend"
        log.warning(message, key, backend, error.code, extra={"correlation_id": correlation_id})

    async def complete(self, body: ChatRequest, caller: Caller, correlation_id: str) -> ChatResponse:
        """The route's backends in order, the next one tried only after a failure that allows it (08 §7, rule 3)."""
        route, attempts = self.prepared(body, caller)
        with self.flight(body.model, route.max_concurrency):
            for attempt, (backend, call) in enumerate(attempts, 1):
                try:
                    answer = await chat.complete(self.chats[backend], backend, call)
                    break
                except ApiError as error:
                    self.fall_back(body.model, backend, error, attempt == len(attempts), correlation_id)
        return ChatResponse(
            id=answer.id,
            object="chat.completion",
            created=int(time.time()),
            model=answer.model,
            route=body.model,
            provider=backend,
            choices=[
                ChatChoice(
                    index=0,
                    message=ChatMessage(role="assistant", content=answer.text),
                    finish_reason=answer.finish,
                )
            ],
            usage=ChatUsage(**answer.usage),
        )

    async def stream(self, body: ChatRequest, record: Record) -> AsyncGenerator[str, None]:
        """The completion as server-sent events (08 §6): chunks of the OpenAI shape, the first once the provider's first
        text is there, so a failure before it is raised as a plain error and the route's next backend may answer; the
        usage in the last chunk, then `[DONE]`. A failure after the first chunk is an `error` event, which ends the
        stream. `record` is written when the generator ends, also when its caller left."""
        current: AsyncGenerator[chat.Piece, None] | None = None  # the backend's stream being read
        sent = False
        try:
            route, attempts = self.prepared(body, record.caller)
            with self.flight(body.model, route.max_concurrency):
                for attempt, (backend, call) in enumerate(attempts, 1):
                    pieces = current = chat.streamed(self.chats[backend], backend, call)
                    try:
                        piece = await anext(pieces)
                        break
                    except ApiError as error:
                        self.fall_back(body.model, backend, error, attempt == len(attempts), record.correlation_id)
                first = (("route", body.model), ("caller", record.caller))
                self.counts["ig_gateway_first_token_seconds_total", first] += time.monotonic() - record.started
                self.counts["ig_gateway_first_tokens_total", first] += 1
                record.provider, record.model, created = backend, piece.model, int(time.time())

                def chunk(delta: ChunkDelta, finish: chat.Finish | None = None, usage: ChatUsage | None = None) -> str:
                    choice = ChunkChoice(index=0, delta=delta, finish_reason=finish)
                    shaped = ChatChunk(
                        id=piece.id,
                        object="chat.completion.chunk",
                        created=created,
                        model=piece.model,
                        route=body.model,
                        provider=backend,
                        choices=[choice],
                        usage=usage,
                    )
                    return http.event(shaped.model_dump_json(exclude_none=True))

                role: Literal["assistant"] | None = "assistant"  # in the first chunk only
                sent = True
                while not isinstance(piece, chat.Answer):
                    yield chunk(ChunkDelta(role=role, content=piece.text))
                    role, piece = None, await anext(pieces)
                yield chunk(ChunkDelta(role=role), piece.finish, ChatUsage(**piece.usage))
                record.outcome, record.used = "ok", piece.usage["total_tokens"]
                yield http.event("[DONE]")
        except ApiError as error:
            record.outcome = error.code
            if not sent:
                raise
            self.failed(record.provider, error)  # only the provider's stream fails after the first chunk
            yield http.event(json.dumps(http.error_body(error, record.correlation_id)), "error")
        except (asyncio.CancelledError, GeneratorExit):
            if record.outcome == "internal_error":  # nothing came of it yet: the caller left
                record.outcome = "cancelled"
            raise
        finally:
            self.recorded(record)
            if current is not None:
                await current.aclose()  # the provider's stream, if the caller left


def create(
    config: Config,
    environ: Mapping[str, str],
    max_body_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """The gateway on `config`, refusing bodies above `max_body_bytes`; `transport` carries its embeddings requests (a
    test's provider)."""
    gateway = Gateway(config, environ, transport)
    app = http.create_app(
        "InsightGraph LLM Gateway", "1.0.0", gateway.ready, gateway.metrics, gateway.lifespan, max_body_bytes
    )
    Authenticated = Annotated[Caller, Depends(gateway.authenticated)]
    Traceparent = Annotated[str | None, Header(description="W3C trace context.")]
    streamed: dict[int | str, dict[str, Any]] = {
        200: {"content": {"text/event-stream": {"schema": inlined(ChatChunk)}}}
    }

    async def served[R: (EmbeddingsResponse, ChatResponse)](
        request: Request, record: Record, work: Coroutine[Any, Any, R]
    ) -> R | Response:
        """`work`, cancelled if the caller leaves (rule 5 of 08 §7), recorded."""
        task = asyncio.ensure_future(work)
        gone = asyncio.ensure_future(request.receive())  # the body is read, so the next message is a disconnect
        try:
            await asyncio.wait((task, gone), return_when=asyncio.FIRST_COMPLETED)
            if not task.done():  # the caller left
                record.outcome = "cancelled"
                return Response(status_code=499)  # nobody reads it
            answer = task.result()
            record.outcome, record.used = "ok", answer.usage.total_tokens
            record.provider, record.model = answer.provider, answer.model
            return answer
        except ApiError as error:
            record.outcome = error.code
            raise
        finally:
            task.cancel()  # a caller that left cancels its upstream request; no-op once answered
            gone.cancel()
            gateway.recorded(record)

    async def opened(request: Request, chunks: AsyncGenerator[str, None]) -> Response:
        """The event stream of `chunks` once its first chunk is there: until then a failure is a plain error, and a
        caller that leaves ends the stream's generator (rule 5 of 08 §7), as it does later on."""
        first = asyncio.ensure_future(anext(chunks))
        gone = asyncio.ensure_future(request.receive())
        try:
            await asyncio.wait((first, gone), return_when=asyncio.FIRST_COMPLETED)
        finally:
            gone.cancel()
            if not first.done():  # the caller left, or the server stops this handler
                first.cancel()
                await asyncio.wait((first,))
        if first.cancelled():
            return Response(status_code=499)
        head = first.result()  # a failure before the first chunk is raised here

        async def rest() -> AsyncIterator[str]:
            try:
                yield head
                async for event in chunks:
                    yield event
            finally:
                await chunks.aclose()

        return http.events(rest())

    @app.post(
        "/v1/chat/completions",
        tags=["inference"],
        response_model=ChatResponse,
        response_model_exclude_none=True,
        responses=streamed | http.errors(400, 401, 403, 404, 413, 422, 429, 502, 504),
    )
    async def chat_completions(
        request: Request, body: ChatRequest, caller: Authenticated, traceparent: Traceparent = None
    ) -> ChatResponse | Response:
        """The completion, from the route's first backend that answers. The provider takes no trace context."""
        record = gateway.record("chat", body.model, caller, request.state.correlation_id, traceparent)
        if body.stream:
            return await opened(request, gateway.stream(body, record))
        return await served(request, record, gateway.complete(body, caller, record.correlation_id))

    @app.post(
        "/v1/embeddings",
        tags=["inference"],
        response_model=EmbeddingsResponse,
        responses=http.errors(400, 401, 403, 404, 413, 429, 502, 503, 504),
    )
    async def embeddings(
        request: Request, body: EmbeddingsRequest, caller: Authenticated, traceparent: Traceparent = None
    ) -> EmbeddingsResponse | Response:
        """One vector per input, in input order. Embedding routes have no fallback."""
        headers = {"X-Correlation-Id": request.state.correlation_id} | (
            {"traceparent": traceparent} if traceparent else {}
        )
        record = gateway.record("embeddings", body.model, caller, request.state.correlation_id, traceparent)
        return await served(request, record, gateway.embed(body, caller, headers))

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
