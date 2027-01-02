"""The navigation API (07 §6.1), on the read contracts of 10 §8 and its own tables only, connected as role
`navigation_reader`.

It serves the map, a node's details, its children, its neighbours over one relation, the subgraph around seeds, a
chunk, the corpus's status, search (`ig_navigation.search`) and a run's health report; the summary arrives with
Stage 8. The map, communities, `PART_OF` and `BRIDGES` are those of the served run (`served`, 07 §7.1), which a layout
build switches: without a served run, or with one that analytics has pruned, the map is empty and a community is
`not_found`. Each graph read names its `basis`, the corpus's newest epoch and served run, and carries
`Cache-Control: private` and an `ETag` of the basis, the newest sealed batch and what the answers describe
(`expand.BASIS`); a request whose `If-None-Match` names that `ETag` is answered `304`. A corpus without an epoch answers
with a null epoch and no `ETag` (PL-33). A request reads one snapshot: its statements run in one read-only transaction
at repeatable read. Every statement runs under the statement timeout of the API's configuration; one that exceeds it is
`dependency_unavailable`. A search embeds its question through the LLM gateway as caller `navigation`, within the
gateway client's timeout, its deadline, and holds no database connection meanwhile; where it cannot, it answers
lexically (07 §8).

`/ready` needs the database and the contract check of 07 §8 and §9: every view this release reads has the columns it
expects, and every function it calls exists. A gap keeps the process not ready, so that it fails the start-up check
rather than a request, and is logged with the names it lacks when it changes (PL-34).
"""

import contextlib
import datetime
import logging
import math
import uuid
from collections.abc import Iterator
from functools import partial
from itertools import batched
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, Path, Query, Request, Response
from ig_common import documents, gateway, http
from ig_common.http import Connection, CorpusId
from ig_common.scope import NODE_REF, ChunkRef, CommunityRef, NodeRef, Scope, Strict, sendable
from ig_common.worker import JobFailed
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import AfterValidator, BaseModel, Field, StringConstraints, ValidationError

from ig_navigation import expand, nodes, preview, search, served
from ig_navigation.expand import NodeStatus, Relation, parsed, shown
from ig_navigation.scope import DocumentBrief, Resolved, ScopeSize, compiled

log = logging.getLogger("ig_navigation")
POOL_SIZE, POOL_WAIT = 8, 5.0  # connections, and seconds a request waits for one
PAGES = 2**31  # the furthest a page of a list starts
# The views and tables this release reads (07 §6.1) and their columns (10 §8).
READS = {
    "pipeline_api.corpora_v1": "corpus_id title status aliases created_at",
    "pipeline_api.profiles_v1": "profile_id kind name config created_at",
    "pipeline_api.corpus_profiles_v1": "corpus_id kind profile_id bound_at",
    "ingestion_api.documents_v1": "document_id corpus_id external_id title source_uri current_version state metadata",
    "ingestion_api.chunks_v1": "chunk_id corpus_id document_id document_version section_id ordinal char_start char_end"
    " text text_hash lang token_count batch_seq retired_batch_seq chunking_profile",
    "ingestion_api.sections_v1": "section_id corpus_id document_id document_version heading_path text",
    "ingestion_api.chunk_vectors_v1": "chunk_id corpus_id embedding_profile vector",
    "ingestion_api.batches_v1": "batch_id corpus_id batch_seq state sealed_at chunks_added chunks_retired",
    "entity_api.entities_v1": "entity_id corpus_id canonical_form label status redirect_to resolution_profile",
    "entity_api.forms_v1": "form_words entity_id corpus_id resolution_profile",
    "graph_api.concepts_v1": "concept_id corpus_id member_count status redirect_to created_batch_seq updated_batch_seq",
    "graph_api.chunk_concepts_v1": "chunk_id concept_id corpus_id weight activation assigned_batch_seq",
    "graph_api.concept_related_v1": "concept_lo concept_hi corpus_id weight",
    "graph_api.entity_nodes_v1": "entity_id corpus_id mention_degree name_degree anchor_status name_status specificity"
    " any_degree",
    "graph_api.chunk_entities_v1": "chunk_id entity_id link_type corpus_id score",
    "graph_api.entity_comention_v1": "entity_lo entity_hi corpus_id",
    "graph_api.epochs_v1": "epoch corpus_id cause through_batch_seq growth_run structural_profile published_at counts"
    " thresholds",
    "graph_api.concept_redirects_v1": "from_concept_id to_concept_id corpus_id",
    "analytics_api.runs_v1": "run_id corpus_id status based_on_epoch finished_at",
    "analytics_api.communities_v1": "run_id community_id corpus_id level parent_id size memberships status last_run",
    "analytics_api.community_members_v1": "run_id concept_id corpus_id community_id",
    "analytics_api.community_edges_v1": "run_id level community_lo community_hi corpus_id weight",
    "analytics_api.supergraph_edges_v1": "run_id concept_lo concept_hi corpus_id weight",
    "analytics_api.lineage_v1": "corpus_id event from_ids to_ids",
    "analytics_api.health_reports_v1": "run_id layer marker corpus_id value",
    # every column: node details pass a passport and a summary through as the views give them (07 §6.1)
    "description_api.passports_v1": "node_ref corpus_id top_terms top_entities medoid_chunks basis passport_profile"
    " updated_at entity_profile",
    "description_api.summaries_v1": "node_ref corpus_id state title text links basis summary_profile generated_at"
    " updated_at sources upgradable",
    "navigation.served": "corpus_id run_id layout_profile",  # its own tables, from 0032 (PL-79)
    "navigation.layouts": "corpus_id run_id layout_profile status built_at metrics",
    "navigation.layout_nodes": "corpus_id run_id layout_profile node_ref level parent_ref x y r",
}
CALLS = [
    "ingestion_api.lexical_search_v1(text, text, integer)",
    "ingestion_api.dense_search_v1(text, public.vector, integer)",
    "ingestion_api.dense_searches_v1(text, public.vector[], integer)",
    "ingestion_api.lexical_match_v1(text, text[])",
]
SERVED_METRICS = """
SELECT s.corpus_id, l.metrics
FROM navigation.served s JOIN navigation.layouts l USING (corpus_id, run_id, layout_profile)
ORDER BY 1
"""
COLUMNS = """
SELECT v AS view, a.attname AS name FROM unnest(%s::text[]) v JOIN pg_attribute a ON a.attrelid = to_regclass(v)
WHERE a.attnum > 0 AND NOT a.attisdropped
"""

Names = Annotated[
    Literal["bridging", "all"],
    Query(description="Which entities `MENTIONS` and `NAMES` reach: those that bridge in that layer, or all."),
]
IfNoneMatch = Annotated[str | None, Header(alias="If-None-Match")]
Bound = Annotated[int | None, Query(ge=1, description="At most the configured maximum, its default.")]


class Basis(BaseModel):
    epoch: Annotated[int, Field(ge=0)] | None
    run_id: uuid.UUID | None


class Node(BaseModel):
    node_ref: NodeRef
    type: Literal["chunk", "entity", "concept", "community"]
    status: NodeStatus
    label: str | None
    size: int | None


class Position(BaseModel):
    level: int
    x: float
    y: float
    r: float


class NodeDetail(Node):
    redirect: list[NodeRef] | None
    parent: NodeRef | None
    position: Position | None
    counts: dict[str, Any]
    passport: dict[str, Any] | None
    summary: dict[str, Any] | None
    basis: Basis


class Edge(BaseModel):
    relation: Relation
    source: NodeRef
    target: NodeRef
    weight: float | None


class Graph(BaseModel):
    nodes: list[Node]
    edges: list[Edge]
    truncated: bool
    basis: Basis


class Children(BaseModel):
    items: list[Node]
    next_cursor: str | None
    basis: Basis


class EntityCount(BaseModel):
    entities: int
    density: float
    top: list[str]


SummaryState = Literal["absent", "fresh", "stale", "generating", "failed", "closed"]


class Card(BaseModel):
    """A node's card without a model (`served.CARD`)."""

    title: str | None
    lead: str | None
    top_terms: list[str]
    summary_state: SummaryState
    entity_counts: dict[str, EntityCount] | None
    entity_counts_partial: bool
    documents: list[str]


class NodePassage(BaseModel):
    ref: ChunkRef
    document: DocumentBrief


class NodeParent(BaseModel):
    ref: CommunityRef
    title: str | None
    top_terms: list[str]
    summary_state: SummaryState


class PlacedCard(Card):
    """A node's card with two of its passages and the community above it (`nodes.cards`)."""

    passages: list[NodePassage]
    parent: NodeParent | None


class Neighbor(Node):
    card: PlacedCard | None


class Neighbors(BaseModel):
    nodes: list[Neighbor]
    edges: list[Edge]
    truncated: bool
    basis: Basis


class MapNode(Card):
    node_ref: NodeRef
    level: int
    x: float
    y: float
    r: float
    size: int


class Map(BaseModel):
    nodes: list[MapNode]
    edges: list[Edge]
    truncated: bool
    basis: Basis


class Marker(BaseModel):
    layer: str
    marker: str
    value: float | None


class HealthReport(BaseModel):
    run_id: uuid.UUID
    markers: list[Marker]


class ChunkDocument(BaseModel):
    document_id: uuid.UUID
    external_id: str
    title: str
    source_uri: str | None


class ChunkSection(BaseModel):
    section_id: int
    heading_path: list[str]
    text: str | None


class ChunkConcept(BaseModel):
    node_ref: NodeRef
    weight: float


class ChunkEntity(BaseModel):
    node_ref: NodeRef
    label: str
    link_type: Literal["mention", "name"]
    score: float | None


class Chunk(BaseModel):
    chunk_id: int
    text: str
    ordinal: Annotated[int, Field(ge=0)]
    char_start: Annotated[int, Field(ge=0)]  # code points of the section's text
    char_end: Annotated[int, Field(ge=0)]
    document: ChunkDocument
    section: ChunkSection | None
    concepts: list[ChunkConcept]
    entities: list[ChunkEntity]
    retired: bool
    basis: Basis


class NodeDocument(BaseModel):
    document: ChunkDocument
    share: Annotated[float, Field(ge=0, le=1)]
    document_share: Annotated[float, Field(ge=0, le=1)]
    chunks: Annotated[int, Field(ge=1)]
    chunk_id: int


class NodeDocuments(BaseModel):
    node_ref: NodeRef
    items: list[NodeDocument]
    truncated: bool
    total: Annotated[int, Field(ge=0)]
    basis: Basis


class CorpusStatus(BaseModel):
    corpus_id: str
    newest_batch_seq: int | None
    epoch: int | None
    lag: int | None
    run_id: uuid.UUID | None
    layout: str | None
    map_state: Literal["no_run", "no_layout", "served", "pruned"]
    profiles: dict[str, str]
    profile_mismatch: str | None


class EpochBatch(BaseModel):
    batch_seq: Annotated[int, Field(ge=1)]
    sealed_at: datetime.datetime
    chunks_added: Annotated[int, Field(ge=0)]
    chunks_retired: Annotated[int, Field(ge=0)]


class EpochRun(BaseModel):
    run_id: uuid.UUID
    status: str
    finished_at: datetime.datetime | None
    served: bool


class Epoch(BaseModel):
    epoch: Annotated[int, Field(ge=0)]
    cause: str
    published_at: datetime.datetime
    through_batch_seq: Annotated[int, Field(ge=0)]
    batch: EpochBatch | None
    run: EpochRun | None


class EpochHistory(BaseModel):
    items: list[Epoch]
    next_cursor: str | None


class EntityTypes(BaseModel):
    extractor_profile: str | None
    labels: list[str]


Question = Annotated[str, StringConstraints(min_length=1, max_length=2000), AfterValidator(sendable)]


class Searched(Strict):
    """What a search is asked beside its question."""

    mode: search.Mode
    k: Annotated[int, Field(ge=1, le=100)] = 10
    explain: bool = False
    scope: Scope | None = None
    reach: search.Reach | None = None


class SearchRequest(Searched):
    query: Question


class SearchBatchRequest(Searched):
    queries: Annotated[list[Question], Field(min_length=1, max_length=search.ASKED)]


class SearchScores(BaseModel):
    dense: float | None
    lexical: float | None
    bonus: float | None


class SearchResult(BaseModel):
    chunk_id: int
    score: float
    rank: Annotated[int, Field(ge=1)]
    role: Literal["seed", "bridge", "base"]
    via: list[NodeRef] | None = None
    snippet: str
    document: DocumentBrief
    in_scope: bool | None = None
    scores: SearchScores | None = None


class SearchResponse(BaseModel):
    results: list[SearchResult]
    mode_used: search.Mode
    scope_size: ScopeSize | None = None
    resolved: list[Resolved] | None = None
    basis: Basis


class SearchBatchResponse(BaseModel):
    answers: list[SearchResponse]


class NotModified(Exception):
    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


def missing(conn: http.Conn) -> list[str]:
    """What the read contracts lack of what this release reads: `<view>.<column>`, or a function's signature."""
    found = {(row["view"], row["name"]) for row in conn.execute(COLUMNS, (list(READS),))}
    gaps = [f"{view}.{name}" for view, names in READS.items() for name in names.split() if (view, name) not in found]
    calls = conn.execute("SELECT f FROM unnest(%s::text[]) f WHERE to_regprocedure(f) IS NULL", (CALLS,))
    return gaps + [row["f"] for row in calls]


def based(conn: http.Conn, corpus: str, response: Response, if_none_match: str | None) -> tuple[Basis, str | None]:
    """The read's basis, the corpus's newest epoch and served run, and the layout served beside it; the cache headers on
    `response`, the `ETag` of the basis, the newest sealed batch and what the answers describe (`expand.BASIS`);
    `NotModified` when `If-None-Match` names it. Without an epoch there is no `ETag` (PL-33)."""
    [row] = conn.execute(expand.BASIS, {"corpus": corpus}).fetchall()
    headers = {"Cache-Control": "private"}
    if row["epoch"] is not None:  # a seal changes a chunk's details before the next epoch (07 §7.1)
        headers["ETag"] = f'"{corpus}.{row["epoch"]}.{row["batch_seq"]}.{row["described"]}"'
        named = {tag.strip().removeprefix("W/") for tag in (if_none_match or "").split(",")}
        if named & {"*", headers["ETag"]}:
            raise NotModified(headers)
    response.headers.update(headers)
    return Basis(epoch=row["epoch"], run_id=row["run_id"]), row["layout_profile"]


def place(cursor: str | None) -> int:
    """Where in its list a page begins: what a list's cursor says, `invalid_request` for one this API did not give."""
    if cursor is None:
        return 0
    if not (cursor.isascii() and cursor.isdecimal() and len(cursor) <= 10 and int(cursor) < PAGES):
        raise http.ApiError("invalid_request", "the cursor is not one this API gave")
    return int(cursor)


def framed(bbox: str | None) -> dict[str, float]:
    """The map's window `x0,y0,x1,y1`: four finite numbers, `x0 <= x1` and `y0 <= y1`, each brought within [-3, 3]
    (a circle lies within [-2, 2], so a bound past 3 meets what 3 meets, and no distance overflows); without one, the
    square around the unit circle, which meets every circle."""
    if bbox is None:
        return {"x0": -1.0, "y0": -1.0, "x1": 1.0, "y1": 1.0}
    try:
        x0, y0, x1, y1 = (float(value) for value in bbox.split(","))
    except ValueError:  # not four numbers
        x0 = y0 = x1 = y1 = math.nan
    if not (all(map(math.isfinite, (x0, y0, x1, y1))) and x0 <= x1 and y0 <= y1):
        raise http.ApiError("invalid_request", "bbox is not x0,y0,x1,y1 with x0 <= x1 and y0 <= y1")
    inside = [min(max(value, -3.0), 3.0) for value in (x0, y0, x1, y1)]
    return dict(zip(("x0", "y0", "x1", "y1"), inside, strict=True))


def node(row: dict[str, Any]) -> Node:
    return Node(
        node_ref=f"{row['type']}:{row['id']}",
        type=row["type"],
        status=row["status"],
        label=row["label"],
        size=row["size"],
    )


def graph(
    conn: http.Conn,
    corpus: str,
    run: uuid.UUID | None,
    seeds: list[expand.Ref],
    hops: int,
    relations: list[Relation],
    names: str,
    max_nodes: int,
    max_edges: int,
) -> tuple[list[Node], list[Edge], bool]:
    """The seeds' walk (`expand.WALK`) under the served run `run`, each node to its `max_nodes` heaviest neighbours,
    bounded by `expand.walk`."""
    named = {"corpus": corpus, "types": [t for t, _ in seeds], "ids": [n for _, n in seeds], "hops": hops}
    named |= {"relations": relations, "links": [expand.LINKS[r] for r in relations if r in expand.LINKS]}
    named |= {"all": names == "all", "fanout": max_nodes, "rows": expand.ROWS, "run": run}
    refs, edges, truncated = expand.walk(conn.execute(expand.WALK, named).fetchall(), max_nodes, max_edges)
    rows = shown(conn, corpus, refs, run)
    found = [
        Edge(relation=r, source=f"{s[0]}:{s[1]}", target=f"{t[0]}:{t[1]}", weight=weight) for (r, s, t), weight in edges
    ]
    return [node(rows[ref]) for ref in refs], found, truncated


def bound(conn: http.Conn, corpus: str, kind: str) -> dict[str, Any]:
    """The corpus's bound profile of `kind`, `embedding` or `resolution`; empty without one."""
    return {row["kind"]: row for row in conn.execute(search.PROFILES, {"corpus": corpus})}.get(kind, {})


def embedded(
    embedder: httpx.Client | None,
    config: dict[str, Any] | None,
    texts: list[str],
    input_type: Literal["query", "passage"],
) -> list[list[float] | None]:
    """The questions' vectors under the corpus's embedding profile `config`, asked for in one request of the gateway,
    or in as few as its route takes them. None for each where dense search is refused for the profile (unbound,
    centring, not the gateway's route) or the gateway does not answer within its deadline (07 §8), and for one that
    the provider refuses by itself or whose vector is not finite or has no direction. ponytail: a search asks the
    gateway twice, the route and the vectors, and again by halves where a text is refused, the deadline bounding the
    connect and each read and write of each; keep the route check per profile if its latency matters."""
    nothing: list[list[float] | None] = [None] * len(texts)
    try:
        profile = gateway.Embedding.model_validate(config)
    except ValidationError:
        return nothing
    if embedder is None or profile.centring != "none":
        return nothing
    call = partial(gateway.request, embedder)
    try:
        most = gateway.check_route(call, profile).get("max_batch") or len(texts)
        found = [
            one
            for some in batched(texts, most, strict=False)
            for one in gateway.vectors_or_none(call, profile, [*some], input_type)
        ]
        vectors = [one if one and all(map(math.isfinite, one)) and any(one) else None for one in found]
    except (JobFailed, ValueError, KeyError, TypeError) as failure:  # also an answer that is not the contract's
        reason = failure.code if isinstance(failure, JobFailed) else type(failure).__name__
        log.warning("the question is not embedded: the search is lexical", extra={"code": reason})
        return nothing
    if None in vectors:
        log.warning("the question is not embedded: the search is lexical", extra={"code": "ValueError"})
    return vectors


def _snapshot(conn: Connection) -> Iterator[http.Conn]:
    """The request's connection in one read-only transaction at repeatable read: its statements see one snapshot,
    so a basis and the data read after it agree, and a node walked is a node shown."""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield conn


router = APIRouter(prefix="/v1/corpora/{corpus_id}")
Snapshot = Annotated[http.Conn, Depends(_snapshot, scope="function")]
snapshot = contextlib.contextmanager(_snapshot)
Reader = Annotated[str, Depends(http.role("reader"))]
NodePath = Annotated[str, Path(pattern=NODE_REF)]
READ = http.errors(400, 401, 403, 404) | {304: {"description": "Unchanged since the `ETag` the request named."}}


@router.get("/nodes/{node_ref}", tags=["graph"], response_model=NodeDetail, responses=READ)
def get_node(
    who: Reader,
    corpus_id: CorpusId,
    node_ref: NodePath,
    conn: Snapshot,
    response: Response,
    if_none_match: IfNoneMatch = None,
) -> NodeDetail:
    corpus = http.corpus(conn, corpus_id)
    basis, layout = based(conn, corpus, response, if_none_match)
    ref = parsed(node_ref)
    row = shown(conn, corpus, [ref], basis.run_id)[ref]
    named = {"corpus": corpus, "run": basis.run_id, "layout": layout, "ref": node_ref}
    [detail] = conn.execute(served.DETAIL, named).fetchall()
    return NodeDetail(
        **node(row).model_dump(),
        redirect=row["redirect"],
        parent=row["parent"],
        counts=row["counts"],
        basis=basis,
        **detail,
    )


@router.get("/nodes/{node_ref}/children", tags=["graph"], response_model=Children, responses=READ)
def get_children(
    who: Reader,
    corpus_id: CorpusId,
    node_ref: NodePath,
    conn: Snapshot,
    request: Request,
    response: Response,
    limit: Bound = None,
    cursor: Annotated[str | None, Query(description="Opaque; the `next_cursor` of the previous page.")] = None,
    if_none_match: IfNoneMatch = None,
) -> Children:
    offset = place(cursor)  # before the basis
    corpus = http.corpus(conn, corpus_id)
    basis, _ = based(conn, corpus, response, if_none_match)
    ref = parsed(node_ref)
    shown(conn, corpus, [ref], basis.run_id)
    most = min(limit or request.app.state.bounds[0], request.app.state.bounds[0])
    named = {"corpus": corpus, "run": basis.run_id, "type": ref[0], "id": ref[1], "limit": most + 1, "offset": offset}
    rows = conn.execute(served.CHILDREN, named).fetchall()
    more = f"{offset + most}" if len(rows) > most else None
    return Children(items=[node(row) for row in rows[:most]], next_cursor=more, basis=basis)


@router.get("/nodes/{node_ref}/documents", tags=["graph"], response_model=NodeDocuments, responses=READ)
def get_node_documents(
    who: Reader,
    corpus_id: CorpusId,
    node_ref: NodePath,
    conn: Snapshot,
    request: Request,
    response: Response,
    coverage: Annotated[float, Query(gt=0, le=1)] = 0.8,
    limit: Bound = None,
    if_none_match: IfNoneMatch = None,
) -> NodeDocuments:
    if node_ref.partition(":")[0] not in ("concept", "community"):  # before the basis, as a 304 comes after
        raise http.ApiError("invalid_request", "only a concept or a community is made of documents")
    corpus = http.corpus(conn, corpus_id)
    basis, _ = based(conn, corpus, response, if_none_match)
    ref = parsed(node_ref)
    shown(conn, corpus, [ref], basis.run_id)
    most = min(limit or request.app.state.bounds[0], request.app.state.bounds[0])
    named = {"corpus": corpus, "run": basis.run_id, "type": ref[0], "id": ref[1], "cover": coverage, "limit": most + 1}
    rows = conn.execute(documents.RANKED, named).fetchall()
    items = [NodeDocument(document=ChunkDocument(**row), **row) for row in rows[:most]]
    total = rows[0]["total"] if rows else 0
    return NodeDocuments(node_ref=node_ref, items=items, truncated=len(rows) > most, total=total, basis=basis)


@router.get("/nodes/{node_ref}/neighbors", tags=["graph"], response_model=Neighbors, responses=READ)
def get_neighbors(
    who: Reader,
    corpus_id: CorpusId,
    node_ref: NodePath,
    relation: Relation,
    conn: Snapshot,
    request: Request,
    response: Response,
    names: Names = "bridging",
    limit: Bound = None,
    if_none_match: IfNoneMatch = None,
) -> Neighbors:
    corpus = http.corpus(conn, corpus_id)
    basis, _ = based(conn, corpus, response, if_none_match)
    bounds = request.app.state.bounds
    most = min(limit or bounds[0], bounds[0])
    run, seed = basis.run_id, parsed(node_ref)
    found, edges, truncated = graph(conn, corpus, run, [seed], 1, [relation], names, most + 1, bounds[1])
    near = found[1:]  # the node itself comes first
    cards = nodes.neighbours(conn, corpus, run, [one.node_ref for one in near])
    listed = [Neighbor.model_validate(vars(one) | {"card": cards.get(one.node_ref)}) for one in near]
    return Neighbors(nodes=listed, edges=edges, truncated=truncated, basis=basis)


@router.get("/subgraph", tags=["graph"], response_model=Graph, responses=READ)
def get_subgraph(
    who: Reader,
    corpus_id: CorpusId,
    seeds: Annotated[list[NodeRef], Query(min_length=1, max_length=20)],
    conn: Snapshot,
    request: Request,
    response: Response,
    hops: Annotated[int, Query(ge=1, le=2)] = 1,
    relations: Annotated[list[Relation] | None, Query(description="Every relation by default.")] = None,
    names: Names = "bridging",
    max_nodes: Bound = None,
    max_edges: Bound = None,
    if_none_match: IfNoneMatch = None,
) -> Graph:
    corpus = http.corpus(conn, corpus_id)
    basis, _ = based(conn, corpus, response, if_none_match)
    refs = list(dict.fromkeys(parsed(seed) for seed in seeds))
    shown(conn, corpus, refs, basis.run_id)
    most_nodes, most_edges = request.app.state.bounds
    bounded = min(max_nodes or most_nodes, most_nodes), min(max_edges or most_edges, most_edges)
    chosen = relations or list(expand.RELATIONS)
    nodes, edges, truncated = graph(conn, corpus, basis.run_id, refs, hops, chosen, names, *bounded)
    return Graph(nodes=nodes, edges=edges, truncated=truncated, basis=basis)


@router.get("/map", tags=["map"], response_model=Map, responses=READ)
def get_map(
    who: Reader,
    corpus_id: CorpusId,
    conn: Snapshot,
    request: Request,
    response: Response,
    level: Annotated[int | None, Query(ge=0, description="The level; the top level by default.")] = None,
    parent: Annotated[NodeRef | None, Query(description="A community; the map is its children.")] = None,
    bbox: Annotated[str | None, Query(description="The viewport as `x0,y0,x1,y1`.")] = None,
    limit: Bound = None,
    if_none_match: IfNoneMatch = None,
) -> Map:
    window = framed(bbox)  # before the basis, as every check of the request alone
    if parent is not None and not parent.startswith("community:"):
        raise http.ApiError("invalid_request", "the map holds the children of a community only")
    corpus = http.corpus(conn, corpus_id)
    basis, layout = based(conn, corpus, response, if_none_match)
    named: dict[str, Any] = {"corpus": corpus, "run": basis.run_id, "layout": layout, "parent": parent}
    [row] = conn.execute(served.LEVEL, named).fetchall()
    if parent is not None:  # the level follows from the parent
        if row["parent"] is None:
            raise http.ApiError("not_found", f"no node {parent} on the corpus's map")
        if level is not None and level != row["parent"] - 1:
            raise http.ApiError("invalid_request", f"the children of {parent} are of level {row['parent'] - 1}")
        level = row["parent"] - 1
    most_nodes, most_edges = request.app.state.bounds
    most = min(limit or most_nodes, most_nodes)
    named |= window | {"level": row["top"] if level is None else level, "limit": most + 1}
    rows = conn.execute(served.MAP, named).fetchall()
    kind = "concept" if named["level"] == 0 else "community"
    ids = [int(found["node_ref"].partition(":")[2]) for found in rows[:most]]
    edges = conn.execute(served.MAP_EDGES, named | {"ids": ids, "limit": most_edges + 1}).fetchall()
    return Map(
        nodes=[MapNode(**found) for found in rows[:most]],
        edges=[
            Edge(relation="BRIDGES", source=f"{kind}:{e['lo']}", target=f"{kind}:{e['hi']}", weight=e["weight"])
            for e in edges[:most_edges]
        ],
        truncated=len(rows) > most or len(edges) > most_edges,
        basis=basis,
    )


@router.get("/chunks/{chunk_id}", tags=["graph"], response_model=Chunk, responses=READ)
def get_chunk(
    who: Reader,
    corpus_id: CorpusId,
    chunk_id: Annotated[int, Path(ge=1)],
    conn: Snapshot,
    response: Response,
    context: Literal["none", "section"] = "none",
    if_none_match: IfNoneMatch = None,
) -> Chunk:
    corpus = http.corpus(conn, corpus_id)
    basis, _ = based(conn, corpus, response, if_none_match)
    named = {"corpus": corpus, "chunk": chunk_id, "section": context == "section"}
    row = conn.execute(expand.CHUNK, named).fetchone()
    if row is None:
        raise http.ApiError("not_found", f"no chunk {chunk_id} in the corpus")
    return Chunk(**row, basis=basis)


@router.get("/status", tags=["operations"], responses=http.errors(400, 401, 403, 404))
def get_status(who: Reader, corpus_id: CorpusId, conn: Snapshot) -> CorpusStatus:
    corpus = http.corpus(conn, corpus_id)
    [row] = conn.execute(expand.STATUS, {"corpus": corpus}).fetchall()
    embedding = row["embedding"]
    mismatch = (
        "no embedding profile is bound"
        if embedding is None
        else None
        if embedding.get("centring", "none") == "none"
        else "the embedding profile centres the stored vectors, and a query vector cannot be centred as they were"
    )
    lag = None if row["epoch"] is None else row["newest_batch_seq"] - row["through_batch_seq"]
    return CorpusStatus(
        corpus_id=corpus,
        newest_batch_seq=row["newest_batch_seq"],
        epoch=row["epoch"],
        lag=lag,
        run_id=row["run_id"],
        layout=row["layout"],
        map_state=row["map_state"],
        profiles=row["profiles"],
        profile_mismatch=mismatch,
    )


@router.get("/status/epochs", tags=["operations"], responses=http.errors(400, 401, 403, 404))
def get_epochs(
    who: Reader,
    corpus_id: CorpusId,
    conn: Snapshot,
    request: Request,
    limit: Bound = None,
    cursor: Annotated[str | None, Query(description="Opaque; the `next_cursor` of the previous page.")] = None,
) -> EpochHistory:
    if cursor is not None and not (
        cursor.isascii() and cursor.isdecimal() and len(cursor) <= 19 and int(cursor) <= expand.BIGINT
    ):
        raise http.ApiError("invalid_request", "the cursor is not one this API gave")
    corpus = http.corpus(conn, corpus_id)
    most = min(limit or request.app.state.bounds[0], request.app.state.bounds[0])
    rows = conn.execute(
        served.EPOCHS, {"corpus": corpus, "below": cursor and int(cursor), "limit": most + 1}
    ).fetchall()
    items = [
        Epoch(
            **row,
            batch=None if row["batch_seq"] is None else EpochBatch(**row),
            run=None if row["run_id"] is None else EpochRun(**row),
        )
        for row in rows[:most]
    ]
    return EpochHistory(items=items, next_cursor=str(items[-1].epoch) if len(rows) > most else None)


@router.get("/status/entity-types", tags=["operations"], responses=http.errors(400, 401, 403, 404))
def get_entity_types(who: Reader, corpus_id: CorpusId, conn: Snapshot) -> EntityTypes:
    corpus = http.corpus(conn, corpus_id)
    row = conn.execute(served.ENTITY_TYPES, {"corpus": corpus}).fetchone()
    if row is None:
        return EntityTypes(extractor_profile=None, labels=[])
    return EntityTypes(extractor_profile=row["profile_id"], labels=row["labels"])


@router.get("/health-report", tags=["operations"], responses=http.errors(400, 401, 403, 404))
def get_health_report(
    who: Annotated[str, Depends(http.role("operator"))],
    corpus_id: CorpusId,
    conn: Snapshot,
    run_id: Annotated[uuid.UUID | None, Query(description="The served run by default.")] = None,
) -> HealthReport:
    corpus = http.corpus(conn, corpus_id)
    run = run_id or based(conn, corpus, Response(), None)[0].run_id  # a report carries no validator
    markers = conn.execute(served.HEALTH, {"corpus": corpus, "run": run}).fetchall()
    if run is None or not markers:  # no served run, a run of another corpus, or one analytics pruned or never finished
        raise http.ApiError("not_found", "no health report of that run in the corpus")
    return HealthReport(run_id=run, markers=[Marker(**row) for row in markers])


def searched(request: Request, corpus_id: str, body: Searched, asked: list[str]) -> list[SearchResponse]:
    """The answer of a search to each of the questions `asked`, as `body` asks for them: their vectors from one request
    of the gateway, their answers out of one snapshot."""
    if body.reach and (body.scope is None or body.mode != "bridge"):
        raise http.ApiError("invalid_request", "`reach` goes with a scope, in the bridge mode")
    pool = request.app.state.pool
    with pool.connection() as conn:  # released while the gateway embeds the questions
        corpus = http.corpus(conn, corpus_id)
        embedding = bound(conn, corpus, "embedding")
    embedder, candidates = request.app.state.search
    nothing: list[list[float] | None] = [None] * len(asked)
    queries = nothing if body.mode == "lexical" else embedded(embedder, embedding.get("config"), asked, "query")
    # The embedding profile cannot change meanwhile: a corpus changes it only before its first seal, with no chunk yet.
    # A `reresolve` rebinds the resolution profile after seals, so it is read in the snapshot of the forms it governs.
    with pool.connection() as connection, snapshot(connection) as conn:
        longest = bound(conn, corpus, "resolution").get("config", {}).get("max_form_words")
        [newest] = conn.execute(expand.BASIS, {"corpus": corpus}).fetchall()
        basis = Basis(epoch=newest["epoch"], run_id=newest["run_id"])
        profile = embedding.get("profile_id")
        scope = compiled(conn, corpus, basis.run_id, body.scope) if body.scope else None
        reach = body.reach or "scope"
        found = search.find_each(
            conn, corpus, asked, body.mode, queries, profile, longest, candidates, body.k, scope, reach
        )
        answers = []
        for text, query, (hits, size) in zip(asked, queries, found, strict=True):
            named = {"corpus": corpus, "chunks": [hit.chunk_id for hit in hits]}
            passages = {row["chunk_id"]: row for row in conn.execute(search.PASSAGES, named)}
            texts = {chunk: row.pop("text") for chunk, row in passages.items()}
            via = {hit.chunk_id: hit.via for hit in hits if hit.via}
            snippets = preview.shown(conn, corpus, texts, body.scope, scope, text, via)
            results = []
            for rank, hit in enumerate(hits, 1):
                passage, snippet = passages[hit.chunk_id], snippets[hit.chunk_id]
                result = SearchResult(**passage, snippet=snippet, score=hit.score, rank=rank, role=hit.role)
                if hit.via is not None:  # an assigned field is set, and `exclude_unset` keeps it
                    result.via = [f"entity:{entity}" for entity in hit.via]
                if scope:
                    result.in_scope = hit.in_scope
                if body.explain:
                    result.scores = SearchScores(dense=hit.dense, lexical=hit.lexical, bonus=hit.bonus)
                results.append(result)
            answer = SearchResponse(results=results, mode_used=body.mode if query else "lexical", basis=basis)
            if scope and size:
                answer.scope_size, answer.resolved = ScopeSize(**size), scope.resolved
            answers.append(answer)
    return answers


@router.post(
    "/search",
    tags=["search"],
    response_model=SearchResponse,
    response_model_exclude_unset=True,  # `via` for a bridge, `scores` on request, what a scope adds with a scope
    responses=http.errors(400, 401, 403, 404),
)
def post_search(who: Reader, corpus_id: CorpusId, body: SearchRequest, request: Request) -> SearchResponse:
    [answer] = searched(request, corpus_id, body, [body.query])
    return answer


@router.post(
    "/search:batch",
    tags=["search"],
    operation_id="searchBatch",
    response_model=SearchBatchResponse,
    response_model_exclude_unset=True,  # as of each answer of `/search`
    responses=http.errors(400, 401, 403, 404),
)
def post_search_batch(
    who: Reader, corpus_id: CorpusId, body: SearchBatchRequest, request: Request
) -> SearchBatchResponse:
    return SearchBatchResponse(answers=searched(request, corpus_id, body, body.queries))


def create(
    url: str,
    max_nodes: int,
    max_edges: int,
    statement_timeout: float,
    embedder: httpx.Client | None = None,
    candidates: int = 200,
    description: httpx.AsyncClient | None = None,
    max_chars: int = 36000,
) -> FastAPI:
    """The navigation API on the database at `url`, connected as role `navigation_reader`: at most `max_nodes`
    nodes and `max_edges` edges an answer, `max_chars` characters of a reading, each statement at most
    `statement_timeout` seconds. A search embeds its question with `embedder`, the gateway's client (without one it is
    lexical), over `candidates` of each list. A summary is relayed to the description API by its client `description`
    (`ig_navigation.summary`)."""
    from ig_navigation import scoped, summary  # they read this module's types

    milliseconds = max(1, round(statement_timeout * 1000))
    # A statement is planned at each request, and without its parameters' values. Told the corpus, the planner looks it
    # up in the statistics of tables that all corpora share. Until those are taken anew they do not hold a corpus just
    # loaded, and it expects one row of it: a bridge that takes 0.1 s was not done in 45. A plan that the connection
    # keeps, made before a corpus grew, loops as well. Nor is a statement compiled: over a scope of one chunk a facet by
    # community took 1.3 s, all but 0.1 s of it the compiler's.
    ours = f"-c statement_timeout={milliseconds} -c plan_cache_mode=force_generic_plan -c jit=off"
    options = f"{conninfo_to_dict(url).get('options') or ''} {ours}"  # beside the URL's
    pool = http.pool(make_conninfo(url, options=options.strip()), POOL_SIZE, POOL_WAIT, prepare_threshold=None)
    logged: list[str] = []

    def ready() -> bool:
        with pool.connection(timeout=2) as conn:
            gaps = missing(conn)
        if gaps and gaps != logged:  # once while the gaps stay the same, not at every probe
            log.error("the read contracts lack what this release reads", extra={"missing": gaps})
        logged[:] = gaps
        return not gaps

    def measured() -> str:
        """Each corpus's served layout: its build time and its circles (`layouts.metrics`), one gauge family each, of
        the values that are numbers (a layout of a corpus without an epoch has a null `epoch`)."""
        with pool.connection() as conn:
            rows = conn.execute(SERVED_METRICS)
            return http.gauges(
                (f"ig_navigation_layout_{n}", r["corpus_id"], v) for r in rows for n, v in r["metrics"].items()
            )

    app = http.create_app("InsightGraph Navigation", "1.0.0", ready=ready, metrics=measured, pool=pool)
    app.state.bounds = (max_nodes, max_edges)
    app.state.max_chars = max_chars
    app.state.search = (embedder, candidates)
    app.state.description = description

    @app.exception_handler(NotModified)
    async def unchanged(request: Request, error: NotModified) -> Response:
        return Response(status_code=304, headers=error.headers)

    app.include_router(router)
    app.include_router(scoped.router)
    app.include_router(summary.router)
    return app
