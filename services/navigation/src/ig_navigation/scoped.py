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

from ig_navigation.api import Reader, Snapshot
from ig_navigation.scope import CURRENT, DOCUMENTS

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
