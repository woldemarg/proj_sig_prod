"""The operations of a scope (07 §6.1; docs/agent/01-toolset-ssd.md §5), and what a reader needs to write one: the
document facts, and the topics by subject.

Each writes one line to the log: its name, status and seconds (`ig_common.http`), and what it adds of its scope: the
kinds of its clauses with their counts, its size, whether the answer was cut. No name of a corpus's reaches the log.
"""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute
from ig_common import http
from ig_common.http import CorpusId
from ig_common.scope import ChunkRef, CommunityRef, DocumentRef, EntityRef, NodeRef
from pydantic import BaseModel, Field

from ig_navigation import entities, expand, facet, nodes, preview, reading
from ig_navigation.api import Basis, Card, PassageTopic, Reader, Snapshot, bound, embedded, place, snapshot
from ig_navigation.expand import NodeStatus
from ig_navigation.scope import CURRENT, DOCUMENTS, DocumentBrief, Resolved, ScopeSize, compiled, shape

# What the corpus's documents say of themselves, over those that hold a current chunk: the documents of the scope
# without a clause. Twelve kinds are listed, the rest counted.
FACTS = f"""
WITH held AS MATERIALIZED (
    SELECT document_id, count(*) AS chunks FROM ingestion_api.chunks_v1 WHERE {CURRENT} GROUP BY document_id
), facts AS MATERIALIZED (
    SELECT h.chunks, d.date, d.kind FROM held h JOIN {DOCUMENTS} d USING (document_id)
), kinds AS (
    SELECT kind, count(*) AS documents, row_number() OVER (ORDER BY count(*) DESC, kind) AS place
    FROM facts WHERE kind IS NOT NULL GROUP BY kind
)
SELECT count(*) AS documents, coalesce(sum(chunks), 0)::bigint AS chunks,
       jsonb_build_object('documents', count(date), 'from', min(date), 'to', max(date)) AS dated,
       (SELECT coalesce(jsonb_agg(jsonb_build_object('kind', kind, 'documents', documents) ORDER BY place)
                        FILTER (WHERE place <= 12), '[]') FROM kinds) AS kinds,
       (SELECT count(*) FROM kinds WHERE place > 12) AS other_kinds
FROM facts
"""


WITH_SCOPE = Field(exclude_if=lambda value: value is None)  # a field an answer has with a scope, or a parent, only


class DatedDocuments(BaseModel):
    documents: Annotated[int, Field(ge=0)]
    from_: Annotated[str | None, Field(alias="from")]
    to: str | None


class KindCount(BaseModel):
    kind: str
    documents: Annotated[int, Field(ge=1)]


class DocumentFacts(BaseModel):
    documents: Annotated[int, Field(ge=0)]
    chunks: Annotated[int, Field(ge=0)]
    dated: DatedDocuments
    kinds: list[KindCount]
    other_kinds: Annotated[int, Field(ge=0)]


class Counted(BaseModel):
    chunks: Annotated[int, Field(ge=1)]
    share: Annotated[float, Field(ge=0, le=1)]
    of_item: Annotated[float, Field(ge=0, le=1)]


class FacetDocument(Counted):
    ref: DocumentRef
    title: str
    date: str | None
    kind: str | None


class FacetNode(Counted):
    ref: NodeRef
    level: int
    title: str | None
    top_terms: list[str]
    size: int


class FacetEntity(Counted):
    ref: EntityRef
    name: str
    label: str
    anchor_status: str
    specificity: float | None


class FacetLabel(BaseModel):
    label: str
    entities: Annotated[int, Field(ge=1)]
    chunks: Annotated[int, Field(ge=1)]


class FacetChunk(BaseModel):
    ref: ChunkRef
    document: DocumentBrief
    snippet: str
    weight: float | None


class FacetResponse(BaseModel):
    scope_size: ScopeSize
    resolved: list[Resolved]
    items: list[FacetDocument | FacetNode | FacetEntity | FacetLabel | FacetChunk]
    total: Annotated[int, Field(ge=0)]
    truncated: bool
    next_cursor: str | None
    basis: Basis


class EntityMatch(BaseModel):
    ref: EntityRef
    name: str
    label: str
    status: NodeStatus
    redirect: list[EntityRef] | None
    match: Literal["exact", "words", "prefix"]
    chunks: Annotated[int, Field(ge=0)]
    mention_degree: Annotated[int, Field(ge=0)]
    name_degree: Annotated[int, Field(ge=0)]
    anchor_status: str
    name_status: str
    specificity: float | None


class EntitySearchResponse(BaseModel):
    scope_size: Annotated[ScopeSize | None, WITH_SCOPE] = None
    resolved: Annotated[list[Resolved] | None, WITH_SCOPE] = None
    items: list[EntityMatch]
    total: Annotated[int, Field(ge=0)]
    truncated: bool
    basis: Basis


class NodePassage(BaseModel):
    ref: ChunkRef
    document: DocumentBrief


class NodeParent(BaseModel):
    ref: CommunityRef
    title: str | None
    top_terms: list[str]
    summary_state: Literal["absent", "fresh", "stale", "generating", "failed", "closed"]


class NodeMatch(Card):
    ref: NodeRef
    level: int
    size: int
    score: float
    community: CommunityRef | None
    domain: CommunityRef | None
    concepts: int | None
    passages: list[NodePassage]
    parent: NodeParent | None


class NodeSearchResponse(BaseModel):
    resolved: Annotated[list[Resolved] | None, WITH_SCOPE] = None
    items: list[NodeMatch]
    mode_used: Literal["dense", "lexical"]
    total: Annotated[int, Field(ge=0)]
    truncated: bool
    basis: Basis


class Extract(BaseModel):
    document: DocumentBrief
    chunks: list[ChunkRef]
    starts: list[Annotated[int, Field(ge=0)]]
    text: str
    complete: bool
    next: ChunkRef | None
    topics: list[PassageTopic]


class ReadLeft(BaseModel):
    documents: Annotated[int, Field(ge=0)]
    chunks: Annotated[int, Field(ge=0)]


class ReadResponse(BaseModel):
    scope_size: Annotated[ScopeSize | None, WITH_SCOPE] = None
    resolved: Annotated[list[Resolved] | None, WITH_SCOPE] = None
    extracts: list[Extract]
    chars: Annotated[int, Field(ge=0)]
    truncated: bool
    left: ReadLeft
    basis: Basis


class Logged(APIRoute):
    """A route that writes the line, also of a request refused before its operation runs, as a body that is no JSON."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def logged(request: Request) -> Response:
            request.state.operation = {"name": self.operation_id}
            return await handle(request)

        return logged


def bounded(request: Request, limit: int | None) -> int:
    """The items of an answer: as many as asked, all that the setting allows without a word of it, and never more."""
    most: int = request.app.state.bounds[0]
    return min(limit or most, most)


def opened(conn: Snapshot, corpus_id: str) -> tuple[str, Basis]:
    """The corpus of an id or an alias, and what its answers stand on."""
    corpus = http.corpus(conn, corpus_id)
    [row] = conn.execute(expand.BASIS, {"corpus": corpus}).fetchall()
    return corpus, Basis(epoch=row["epoch"], run_id=row["run_id"])


router = APIRouter(prefix="/v1/corpora/{corpus_id}", route_class=Logged)


@router.get(
    "/status/documents",
    tags=["operations"],
    operation_id="getDocumentFacts",
    responses=http.errors(400, 401, 403, 404),
)
def get_document_facts(who: Reader, corpus_id: CorpusId, conn: Snapshot) -> DocumentFacts:
    corpus = http.corpus(conn, corpus_id)
    [row] = conn.execute(FACTS, {"corpus": corpus}).fetchall()
    return DocumentFacts(**row)


@router.post("/chunks:facet", tags=["search"], operation_id="facetChunks", responses=http.errors(400, 401, 403, 404))
def facet_chunks(
    who: Reader, corpus_id: CorpusId, body: facet.FacetRequest, conn: Snapshot, request: Request
) -> FacetResponse:
    request.state.operation |= {"by": body.by, "scope": shape(body.scope)}
    facet.checked(body)
    offset, limit = place(body.cursor), bounded(request, body.limit)
    corpus, basis = opened(conn, corpus_id)
    scope = compiled(conn, corpus, basis.run_id, body.scope)
    [found] = conn.execute(*facet.statement(scope, body, offset, limit)).fetchall()
    if body.by == "chunk":
        texts = {item["ref"]: item.pop("text") for item in found["items"]}
        snippets = preview.shown(conn, corpus, texts, body.scope, scope)
        for item in found["items"]:
            item["snippet"] = snippets[item["ref"]]
    more = offset + limit < found["total"]
    request.state.operation |= {"size": found["scope_size"], "truncated": more}
    return FacetResponse(
        **found,
        resolved=scope.resolved,
        truncated=more,
        next_cursor=f"{offset + limit}" if more else None,
        basis=basis,
    )


@router.post(
    "/entities:search", tags=["search"], operation_id="searchEntities", responses=http.errors(400, 401, 403, 404)
)
def search_entities(
    who: Reader, corpus_id: CorpusId, body: entities.EntitySearchRequest, conn: Snapshot, request: Request
) -> EntitySearchResponse:
    if body.scope:
        request.state.operation |= {"scope": shape(body.scope)}
    limit = bounded(request, body.limit)
    corpus, basis = opened(conn, corpus_id)
    scope = compiled(conn, corpus, basis.run_id, body.scope) if body.scope else None
    [found] = conn.execute(*entities.statement(corpus, scope, body.name, body.labels, limit)).fetchall()
    cut = limit < found["total"]
    request.state.operation |= ({"size": found["scope_size"]} if scope else {}) | {"truncated": cut}
    return EntitySearchResponse(**found, resolved=scope.resolved if scope else None, truncated=cut, basis=basis)


@router.post("/chunks:read", tags=["search"], operation_id="readChunks", responses=http.errors(400, 401, 403, 404))
def read_chunks(
    who: Reader, corpus_id: CorpusId, body: reading.ReadRequest, conn: Snapshot, request: Request
) -> ReadResponse:
    if body.scope:
        request.state.operation |= {"scope": shape(body.scope)}
    reading.checked(body)
    corpus, basis = opened(conn, corpus_id)
    scope = compiled(conn, corpus, basis.run_id, body.scope) if body.scope else None
    chars: int = request.app.state.max_chars
    budget = min(body.max_chars or chars, chars)
    found = reading.read(conn, corpus, basis.run_id, scope, body, bounded(request, None), budget)
    request.state.operation |= ({"size": found["scope_size"]} if scope else {}) | {"truncated": found["truncated"]}
    return ReadResponse(**found, resolved=scope.resolved if scope else None, basis=basis)


@router.post("/nodes:search", tags=["search"], operation_id="searchNodes", responses=http.errors(400, 401, 403, 404))
def search_nodes(
    who: Reader, corpus_id: CorpusId, body: nodes.NodeSearchRequest, request: Request
) -> NodeSearchResponse:
    request.state.operation |= {"level": body.level}
    pool = request.app.state.pool
    with pool.connection() as conn:  # released while the gateway embeds the question
        corpus = http.corpus(conn, corpus_id)  # once: an alias may move while the gateway answers (10 §9)
        embedding = bound(conn, corpus, "embedding")
    embedder, candidates = request.app.state.search
    [vector] = embedded(embedder, embedding.get("config"), [body.query], "query")  # the one `search` ranks by
    with pool.connection() as connection, snapshot(connection) as conn:
        _, basis = opened(conn, corpus)
        profile, limit = embedding.get("profile_id"), bounded(request, body.limit)
        found = nodes.search(conn, corpus, basis.run_id, body, vector, profile, candidates, limit)
    request.state.operation |= {"mode": found["mode_used"], "truncated": found["truncated"]}
    return NodeSearchResponse(**found, basis=basis)
