"""The operations of a scope (07 §6.1; docs/agent/01-toolset-ssd.md §5), and the document facts a reader needs to write
one.

Each writes one line to the log: its name, status and seconds (`ig_common.http`), and what it adds of its scope: the
kinds of its clauses with their counts, its size, whether the answer was cut. No name of a corpus's reaches the log.
"""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Request, Response
from fastapi.routing import APIRoute
from ig_common import http
from ig_common.http import CorpusId
from pydantic import BaseModel, Field

from ig_navigation import expand, facet
from ig_navigation.api import Basis, Reader, Snapshot, place
from ig_navigation.expand import NodeRef
from ig_navigation.scope import (
    CURRENT,
    DOCUMENTS,
    ChunkRef,
    DocumentRef,
    EntityRef,
    Resolved,
    ScopeSize,
    compiled,
    shape,
)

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


class DocumentBrief(BaseModel):
    ref: DocumentRef
    title: str
    date: str | None
    kind: str | None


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


class Logged(APIRoute):
    """A route that writes the line, also of a request refused before its operation runs, as a body that is no JSON."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def logged(request: Request) -> Response:
            request.state.operation = {"name": self.operation_id}
            return await handle(request)

        return logged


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
    offset, most = place(body.cursor), request.app.state.bounds[0]
    corpus = http.corpus(conn, corpus_id)
    [basis] = conn.execute(expand.BASIS, {"corpus": corpus}).fetchall()
    scope = compiled(conn, corpus, basis["run_id"], body.scope)
    limit = min(body.limit or most, most)
    [found] = conn.execute(*facet.statement(scope, body, offset, limit)).fetchall()
    more = offset + limit < found["total"]
    request.state.operation |= {"size": found["scope_size"], "truncated": more}
    return FacetResponse(
        **found,
        resolved=scope.resolved,
        truncated=more,
        next_cursor=f"{offset + limit}" if more else None,
        basis=Basis(epoch=basis["epoch"], run_id=basis["run_id"]),
    )
