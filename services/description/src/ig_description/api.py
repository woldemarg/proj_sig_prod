"""The summary endpoint (06 §6.1; plan WP8.5, decision 25), called by navigation only, with its service token.

The answer follows the node's state as `summaries_v1` gives it (06 §6.1's table). A node that is to be generated is
claimed in its row (`summaries.claim`), and the generation runs on a thread of the process with a connection of its
own: a reader that leaves does not stop it, and a JSON answer is given at once while it goes on. Under a profile whose
`context.missing_parts` is `generate` the generation first writes a community's parts that have no description, renewing
its claim the while, and its stream tells how many of the texts are done, as `progress` events (PL-142). A stream
relays the generation's body text as `delta` events, then the stored result: the closing `summary` and `done`, or the
stored error as `error`. A stream that finds another caller's claim, or whose own claim was taken over, reads the row
every `POLL` seconds until it leaves `generating`, or the claim's time ends (`upstream_timeout`). A node that is not
`active` is `not_found` with its successors, whatever its row holds (06 §10 criterion 3)."""

import asyncio
import datetime as dt
import functools
import hmac
import json
import logging
import queue
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Any, Literal

import httpx
import psycopg
from fastapi import APIRouter, Header, Path, Request, Security
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from ig_common import http
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ig_description import generate, sources, summaries

log = logging.getLogger("ig_description.api")
POLL = 0.5  # seconds between a waiting stream's reads of the row
PIECES = 0.05  # seconds between a stream's looks for the generation's next piece
QUIET = 15.0  # seconds a stream says nothing before it sends a comment, so that no reader's timeout ends it
COMMENT = ":\n\n"  # a line of an event stream that is no event
OUTCOMES = {
    "not_found",
    "rate_limited",
    "content_rejected",
    "dependency_unavailable",
    "upstream_error",
    "upstream_timeout",
}
FAULT = {"code": "internal_error", "message": "the generation failed; the log has its node", "retryable": True}
CLIMBING = f"""
SELECT EXISTS (SELECT FROM description.summaries {summaries.NODE})
    AND EXISTS (SELECT FROM pipeline_api.corpus_profiles_v1 b
                WHERE (b.corpus_id, b.kind, b.profile_id) = (%(corpus)s, 'summary', %(profile)s))
    AND NOT EXISTS ({summaries.BROKEN})
"""  # the node's claim holds, its profile is bound, and none of its parts' calls has failed for the gateway's reason
STATUS = {
    "concept": """
SELECT k.status, ARRAY(SELECT 'concept:' || r.to_concept_id FROM graph_api.concept_redirects_v1 r
                       WHERE r.corpus_id = k.corpus_id AND r.from_concept_id = k.concept_id ORDER BY 1) AS successors
FROM graph_api.concepts_v1 k WHERE (k.corpus_id, k.concept_id) = (%(corpus)s, %(id)s)
""",
    "community": """
SELECT c.status, ARRAY(SELECT DISTINCT 'community:' || t FROM analytics_api.lineage_v1 l CROSS JOIN unnest(l.to_ids) t
                       WHERE l.corpus_id = c.corpus_id AND l.event IN ('merge', 'split')
                         AND l.from_ids @> ARRAY[c.community_id] ORDER BY 1) AS successors
FROM analytics_api.communities_v1 c WHERE (c.corpus_id, c.community_id) = (%(corpus)s, %(id)s) LIMIT 1
""",
}  # a community's status is its identity's, the same in each of its rows
ROW = """
SELECT v.state, v.title, v.text, v.links, v.basis, v.generated_at, v.sources, v.upgradable, s.error, s.generating_until
FROM description_api.summaries_v1 v JOIN description.summaries s USING (corpus_id, node_ref)
WHERE (v.corpus_id, v.node_ref) = (%(corpus)s, %(node)s)
"""
PASSPORT = """
SELECT top_terms, top_entities, medoid_chunks, basis, passport_profile, updated_at, entity_profile
FROM description_api.passports_v1
WHERE (corpus_id, node_ref) = (%(corpus)s, %(node)s)
"""
BOUND = """
SELECT b.profile_id, p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE (b.corpus_id, b.kind) = (%(corpus)s, 'summary')
"""
NODE_REF = r"^(concept|community):[1-9][0-9]*$"
BEARER = HTTPBearer(scheme_name="serviceToken", auto_error=False, description="The service token of navigation.")
State = Literal["fresh", "stale", "generating", "failed"]
NodeRef = Annotated[str, StringConstraints(pattern=NODE_REF)]
SourceRef = Annotated[str, StringConstraints(pattern=r"^(document:[0-9a-f-]{36}|(concept|community):[1-9][0-9]*)$")]


class Caller(StrEnum):
    navigation = "navigation"  # the only caller


class SummaryRequest(BaseModel):
    refresh: bool = False


class Basis(BaseModel):
    epoch: int = Field(ge=1)
    run_id: uuid.UUID | None = None


class Source(BaseModel):
    model_config = ConfigDict(serialize_by_alias=True)  # `as`, a word Python keeps

    ref: SourceRef
    title: str
    share: float
    of_item: float | None = None
    read: Literal["description", "passport"] | None = Field(None, alias="as")
    chunk_id: int | None = None


class Summary(BaseModel):
    title: str
    text: str
    links: list[NodeRef]
    state: State
    basis: Basis
    generated_at: dt.datetime
    sources: list[Source] | None = None
    upgradable: bool


class Term(BaseModel):
    term: str
    weight: float


class Entity(BaseModel):
    entity_id: int
    form: str
    chunks: int
    score: float


class Name(BaseModel):
    entity_id: int
    form: str
    chunks: int
    of_item: float


class Label(BaseModel):
    label: str
    entities: int
    chunks: int
    density: float
    top: list[Name]


class EntityProfile(BaseModel):
    entities: int
    capped: bool
    labels: list[Label]


class Medoid(BaseModel):
    chunk_id: int
    cosine: float


class Passport(BaseModel):
    top_terms: list[Term]
    top_entities: list[Entity]
    medoid_chunks: list[Medoid]
    basis: Basis
    passport_profile: str
    updated_at: dt.datetime
    entity_profile: EntityProfile | None


class SummaryAnswer(BaseModel):
    corpus_id: str
    node_ref: NodeRef
    state: State
    summary: Summary | None
    passport: Passport | None


Piece = str | tuple[int, int] | None  # of a stream: body text, the texts done of all to write, or the end


class Slots:
    """The generations the process runs at once. A request goes first: pre-warming takes a free slot only when no
    request waits for one (06 §7.4, PL-140)."""

    def __init__(self, count: int) -> None:
        self.free, self.requests, self.changed = count, 0, threading.Condition()

    def acquire(self, timeout: float | None = None, request: bool = True) -> bool:
        with self.changed:
            self.requests += request
            taken = self.changed.wait_for(lambda: self.free and (request or not self.requests), timeout)
            self.requests -= request
            self.free -= bool(taken)
            self.changed.notify_all()  # the last request served lets pre-warming at the slots left
            return bool(taken)

    def release(self) -> None:
        with self.changed:
            self.free += 1
            self.changed.notify_all()


@dataclass(frozen=True)
class Generator:
    """What a generation needs beside its node: the database at `url` (a generation connects on its own), the
    gateway's `client`, the `deadline` of its whole call in seconds, the claim's `lease` and the `cooldown` of a
    failed row, navigation's service `token`, and the `concurrency` of generations, each of which holds a connection
    (`IG_DESCRIPTION_PREWARM_CONCURRENCY`, 06 §7.4)."""

    url: str
    client: httpx.Client
    deadline: float
    lease: dt.timedelta
    cooldown: dt.timedelta
    token: bytes
    concurrency: int = 4
    slots: Slots = field(init=False)
    climbs: dict[str, threading.Semaphore] = field(init=False)  # by its parts' kind: of the nodes that have theirs
    # written first, a connection each. A domain waits for a community, whose own turn it does not hold up

    def __post_init__(self) -> None:
        object.__setattr__(self, "slots", Slots(self.concurrency))
        turns = {kind: threading.Semaphore(self.concurrency) for kind in ("concept", "community")}
        object.__setattr__(self, "climbs", turns)

    def generated(
        self,
        corpus: str,
        node: str,
        token: summaries.Claim,
        profile: tuple[str, dict[str, Any]],
        origin: str,
        put: Callable[[str | None], None] | None = None,
        correlation: str | None = None,
    ) -> str | None:
        """The node claimed with `token` generated by a caller that holds one of the `concurrency` slots, on demand and
        by pre-warming alike: streamed to `put` when given, else whole. The state written, or None when the claim no
        longer holds; an unexpected error is recorded as `failed` at once and raised."""
        with psycopg.connect(self.url, autocommit=True) as conn:
            try:
                ask = generate.asked(self.client, time.monotonic() + self.deadline, correlation)
                return generate.generate(conn, corpus, node, token, profile, ask, origin, put, correlation)
            except Exception:  # recorded at once, so that the claim neither waits out its lease
                summaries.fail(conn, corpus, node, token, FAULT)
                raise

    def several(
        self,
        conn: psycopg.Connection,
        corpus: str,
        nodes: Sequence[str],
        profile: tuple[str, dict[str, Any]],
        origin: str,
        handed: list[str],
        going: Callable[[], bool],
        correlation: str | None = None,
        wait: bool = False,
    ) -> list[str]:
        """`nodes` generated whole in their order, each claimed only once a slot is free for it, while `going` holds,
        which is asked before each and as long as one is waited for; the ones claimed go into `handed`, and those stored
        are returned. A node that failed within its cool-down is passed by, and one that fails is recorded in its row.
        One that another caller holds is passed by too, or, to `wait`, taken up once that claim has ended. An error that
        broke a generation is raised for a request, after the others: its row may not hold it."""
        stored: list[str] = []
        errors: list[Exception] = []

        def kept(node: str, done: Future[str | None]) -> None:
            self.slots.release()
            try:
                if done.result() in ("fresh", "stale"):
                    stored.append(node)
            except Exception as error:  # recorded in its row by the generation; the others go on (06 §7.4)
                log.exception("a node was not generated", extra={"corpus_id": corpus, "node_ref": node})
                errors.append(error)

        def held() -> dict[str, bool]:  # the nodes another caller holds, and whether its claim still runs
            found = conn.execute(summaries.HELD, (corpus, list(nodes)))
            return {node: runs for node, runs in found if node not in handed}

        beat, request = self.lease.total_seconds() / 4, origin == "on_demand"
        while nodes:
            with ThreadPoolExecutor(self.concurrency, thread_name_prefix=f"{origin} {corpus}") as pool:
                for node in nodes:
                    while not self.slots.acquire(beat, request):
                        if not going():
                            return stored
                    made = None
                    try:
                        if not going():
                            return stored
                        token = summaries.claim(
                            conn, corpus, node, profile[0], self.lease, self.cooldown, upgrade=not request
                        )
                        if token is None:
                            continue
                        made = pool.submit(
                            self.generated, corpus, node, token, profile, origin, correlation=correlation
                        )
                        handed.append(node)
                        made.add_done_callback(functools.partial(kept, node))
                    finally:
                        if made is None:
                            self.slots.release()
            if errors and request:
                raise errors[0]
            nodes = list(held()) if wait else []
            while any(held().values()):
                if not going():
                    return stored
                time.sleep(POLL)
        return stored

    def climbed(
        self,
        corpus: str,
        node: str,
        token: summaries.Claim,
        profile: tuple[str, dict[str, Any]],
        put: Callable[[Piece], None] | None,
        correlation: str | None,
        below: Sequence[Sequence[str]],
    ) -> summaries.Claim | None:
        """`below`, the claimed node's parts without a description, written level by level (06 §7.5, PL-142): the node's
        claim, renewed the while, or None when the node is not to be written. It then failed with the error of a part
        that failed for the gateway's reason, whoever asked for it; or its claim was let go for another profile bound
        meanwhile, or is lost. `put`, when given, takes how many of the texts are done before each level and before the
        node's own."""
        turn = self.climbs[below[-1][0].split(":")[0]]
        if not turn.acquire(timeout=self.spare):
            raise TimeoutError("no turn to have parts written came in time")  # the claim then expires
        try:
            with psycopg.connect(self.url, autocommit=True) as conn:
                handed: list[str] = []
                named = {"corpus": corpus, "node": node, "profile": profile[0]}
                done, of, renewed = 0, sum(map(len, below)) + 1, float("-inf")

                def going() -> bool:
                    nonlocal token, renewed
                    if time.monotonic() - renewed > self.lease.total_seconds() / 4:  # not at each look: it is a write
                        token = summaries.renew(conn, corpus, node, token, self.lease) or token
                        renewed = time.monotonic()
                    goes = conn.execute(CLIMBING, named | {"claim": token.until, "nodes": handed}).fetchone()
                    return goes is not None and goes[0]

                try:
                    for level in [[], *below]:
                        self.several(conn, corpus, level, profile, "on_demand", handed, going, correlation, wait=True)
                        goes = going()
                        asked = named | {"nodes": [*handed, *level]}
                        if broken := conn.execute(summaries.BROKEN, asked).fetchone():
                            summaries.fail(conn, corpus, node, token, broken[0])
                            return None
                        if not goes:
                            summaries.renew(conn, corpus, node, token, dt.timedelta(0))  # the next reader's to claim
                            return None
                        done += len(level)
                        if put is not None:
                            put((done, of))
                    return summaries.renew(conn, corpus, node, token, self.lease)
                except Exception:
                    summaries.fail(conn, corpus, node, token, FAULT)
                    raise
        finally:
            turn.release()

    @property
    def spare(self) -> float:
        """The seconds a claim leaves for a wait before its generation: the wait and the deadline are in the lease."""
        return max(0.0, self.lease.total_seconds() - self.deadline)

    def start(
        self,
        corpus: str,
        node: str,
        token: summaries.Claim,
        profile: tuple[str, dict[str, Any]],
        put: Callable[[Piece], None] | None = None,
        correlation: str | None = None,
        below: Sequence[Sequence[str]] = (),
    ) -> None:
        """The claimed node generated on demand on a thread of its own, after its parts to be written first, `below`,
        once one of the `concurrency` slots is free: streamed when given `put`, which then takes the body text as it
        comes and None at the end, else whole."""

        def run() -> None:
            try:
                held = self.climbed(corpus, node, token, profile, put, correlation, below) if below else token
                if held is None:
                    return
                if not self.slots.acquire(timeout=self.spare):
                    raise TimeoutError("no generation was free in time")  # the claim then expires
                try:
                    self.generated(corpus, node, held, profile, "on_demand", put, correlation)
                finally:
                    self.slots.release()
            except Exception:
                log.exception("a generation failed", extra={"corpus_id": corpus, "node_ref": node})
            finally:
                if put is not None:
                    put(None)

        threading.Thread(target=run, name=f"summary {corpus} {node}", daemon=True).start()


router = APIRouter()
ANSWERS: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/event-stream": {"schema": {"type": "string"}}}},
    202: {"model": SummaryAnswer, "description": "Being generated and no earlier text to show."},
}
RESPONSES = ANSWERS | http.errors(400, 401, 404, 409, 422, 429, 502, 503, 504)


def authorised(
    caller: Annotated[Caller, Header(alias="X-Caller", description="The calling service.")],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)],
    request: Request,
) -> None:
    sent = credentials.credentials.encode("latin-1") if credentials else b""
    token = request.app.state.generator.token
    if not token or not hmac.compare_digest(sent, token):  # without a token configured, nothing is admitted
        raise http.ApiError("unauthenticated", "the request needs the service token of navigation")


def summary(row: dict[str, Any], state: str | None = None) -> Summary | None:
    """The summary text a row holds, under `state` (the row's own by default), or None without one."""
    if row is None or row["text"] is None:
        return None
    given = {k: row[k] for k in ("title", "text", "links", "basis", "generated_at", "sources", "upgradable")}
    return Summary.model_validate(given | {"state": state or row["state"]})


def stored_error(row: dict[str, Any], passport: Passport | None) -> http.ApiError:
    """A failed row's error as the reader gets it: an outcome of a generation as itself (06 §6.1), any other code, a
    refusal of description's own call included, as `upstream_error`, with its `retryable`."""
    error = row["error"] or {"code": "internal_error", "message": "the generation left no error", "retryable": True}
    code = error["code"] if error["code"] in OUTCOMES else "upstream_error"
    details = {"passport": None if passport is None else passport.model_dump(mode="json")}
    return http.ApiError(code, error["message"], details, error["retryable"])


def event(name: str, model: BaseModel | dict[str, Any]) -> str:
    data = model.model_dump_json(exclude_none=True) if isinstance(model, BaseModel) else json.dumps(model)
    return http.event(data, name)


@router.post(
    "/v1/corpora/{corpus_id}/nodes/{node_ref}/summary",
    tags=["summaries"],
    operation_id="getSummary",
    response_model=SummaryAnswer,
    responses=RESPONSES,
    dependencies=[Security(authorised)],
)
def get_summary(
    request: Request,
    corpus_id: http.CorpusId,
    node_ref: Annotated[str, Path(pattern=NODE_REF)],
    body: SummaryRequest = SummaryRequest(),  # noqa: B008  # an absent body is the default request
) -> Response:
    generator: Generator = request.app.state.generator
    refresh = body.refresh
    with request.app.state.pool.connection() as conn:
        corpus = http.corpus(conn, corpus_id)
        named: dict[str, Any] = {"corpus": corpus, "node": node_ref}
        kind, id_ = node_ref.split(":")
        found = conn.execute(STATUS[kind], named | {"id": int(id_)}).fetchone()
        if found is None or found["status"] != "active":
            details = {"successors": found["successors"]} if found and found["successors"] else None
            raise http.ApiError("not_found", f"{node_ref} is not an active node of {corpus}", details)
        passport_row = conn.execute(PASSPORT, named).fetchone()
        passport = None if passport_row is None else Passport.model_validate(passport_row)
        row = conn.execute(ROW, named).fetchone()
        bound = conn.execute(BOUND, named).fetchone()
        if row is not None and row["state"] == "closed":
            raise http.ApiError("not_found", f"{node_ref} has no current summary")
        before = summary(row)  # PL-88: a stale row without text answers as absent does
        token, below = None, list[list[str]]()
        if not (row is not None and row["state"] == "fresh" and not refresh):
            if bound is not None:
                lease, cooldown = generator.lease, generator.cooldown
                with conn.transaction():
                    token = summaries.claim(conn, corpus, node_ref, bound["profile_id"], lease, cooldown, refresh)
                    if token is not None:
                        below = sources.missing(conn, corpus, [node_ref], (bound["profile_id"], bound["config"]))
                if token is None:
                    row = conn.execute(ROW, named).fetchone()
            elif before is None and (row is None or row["state"] != "generating"):
                raise http.ApiError("conflict", f"{corpus} binds no summary profile, and {node_ref} has no summary")
    stream = "text/event-stream" in request.headers.get("accept", "")
    correlation = request.state.correlation_id
    if token is not None:
        assert bound is not None
        profile = (bound["profile_id"], bound["config"])
        shown = None if before is None else summary(row, "generating" if row["state"] == "failed" else None)
        pieces: queue.Queue[Piece] = queue.Queue()
        generator.start(corpus, node_ref, token, profile, pieces.put if stream else None, correlation, below)
        if not stream:
            answer = SummaryAnswer(
                corpus_id=corpus,
                node_ref=node_ref,
                state=shown.state if shown else "generating",
                summary=shown,
                passport=passport,
            )
            return JSONResponse(answer.model_dump(mode="json"), status_code=200 if shown else 202)
        opening = [
            event("summary", shown) if shown else event("meta", {"state": "generating", "passport": _dump(passport)})
        ]
        return http.events(_generation(request, opening, pieces, named, passport, correlation))
    state = row["state"]
    if state == "generating":
        opening = [event("meta", {"state": "generating", "passport": _dump(passport)})]
        if (earlier := summary(row)) is not None:
            opening.append(event("summary", earlier))
        if stream:
            return http.events(_waited(request, opening, named, passport, correlation))
        answer = SummaryAnswer(
            corpus_id=corpus, node_ref=node_ref, state="generating", summary=earlier, passport=passport
        )
        return JSONResponse(answer.model_dump(mode="json"), status_code=200 if earlier else 202)
    shown = summary(row)  # fresh, stale without a bound profile, or failed within its cool-down
    if shown is None:  # failed without earlier text
        error = stored_error(row, passport)
        if stream:
            meta = event("meta", {"state": "failed", "passport": _dump(passport)})
            return http.events(iter([meta, event("error", http.error_body(error, correlation))]))
        raise error
    if stream:
        return http.events(iter([event("summary", shown), event("done", {})]))
    answer = SummaryAnswer(corpus_id=corpus, node_ref=node_ref, state=shown.state, summary=shown, passport=passport)
    return JSONResponse(answer.model_dump(mode="json"))


def _dump(passport: Passport | None) -> dict[str, Any] | None:
    return None if passport is None else passport.model_dump(mode="json")


async def _generation(
    request: Request,
    opening: list[str],
    pieces: queue.Queue[Piece],
    named: dict[str, Any],
    passport: Passport | None,
    correlation: str,
) -> AsyncIterator[str]:
    """The stream of a generation this request started: how many texts are done while its parts are written, its body
    text as it comes, then the stored result. It holds no worker thread while it waits, so open streams do not stall
    the process's other routes."""
    for opened in opening:
        yield opened
    said = time.monotonic()
    while True:
        try:
            piece = pieces.get_nowait()
        except queue.Empty:
            if time.monotonic() - said > QUIET:
                said = time.monotonic()
                yield COMMENT
            await asyncio.sleep(PIECES)
            continue
        said = time.monotonic()
        if piece is None:
            break
        if isinstance(piece, str):
            yield event("delta", {"text": piece})
        else:
            yield event("progress", dict(zip(("done", "of"), piece, strict=True)))
    async for closed in _waited(request, [], named, passport, correlation):
        yield closed


def _read(request: Request, named: dict[str, Any]) -> tuple[dict[str, Any] | None, dt.datetime]:
    with request.app.state.pool.connection() as conn:
        row = conn.execute(ROW, named).fetchone()
        return row, conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]


async def _waited(
    request: Request, opening: list[str], named: dict[str, Any], passport: Passport | None, correlation: str
) -> AsyncIterator[str]:
    """The row read until it leaves `generating`: the closing `summary` and `done`, or `error`. Between its reads it
    holds no worker thread."""
    for opened in opening:
        yield opened
    said = time.monotonic()
    while True:
        found, now = await asyncio.to_thread(_read, request, named)
        row = found or {"state": None}  # no row: as a closed one
        state = row["state"]
        if state in ("fresh", "stale") and (closing := summary(row)) is not None:
            yield event("summary", closing)
            yield event("done", {})
            return
        if state == "generating" and row["generating_until"] > now:
            if time.monotonic() - said > QUIET:
                said = time.monotonic()
                yield COMMENT
            await asyncio.sleep(POLL)
            continue
        if state == "failed":
            error = stored_error(row, passport)
        elif state == "generating":
            error = http.ApiError("upstream_timeout", "the generation's claim ended before its result")
        else:  # closed, or stale without text: closed and active again meanwhile
            error = http.ApiError("not_found", f"{named['node']} has no current summary")
        yield event("error", http.error_body(error, correlation))
        return
