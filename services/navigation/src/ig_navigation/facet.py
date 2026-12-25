"""A scope's chunks counted over one dimension (07 §7.6; docs/agent/01-toolset-ssd.md §5.5).

One statement answers a request with one row: the scope's size, the number of items its chunks belong to, and a page of
them in the order asked. An item's own chunks, by which `of_item` divides, are the chunks of a scope that names it,
listed by the scope's own fragments; an entity's are the degree `graph` keeps for the link asked (04 §5). Both numbers
count a chunk once, and a retired chunk leaves the scope no later than the degree, so the ratio never passes 1.

The scope is made first, and an entity's links and what an item is are looked up from it by an index. The memberships in
topics come from a view that joins the topics; a look-up for each chunk left that join to the planner, which made a loop
over the corpus of it: they are read whole beside the scope and kept where it holds their chunk. ponytail: a third of a
second for 45,000 chunks, for a narrow scope too. Inside a scope with a clause the own chunks of a document, a topic or
a community are counted at each call, a page's or, where the order needs them, every item's; stored ones when a corpus
makes that slow.
"""

from typing import Annotated, Any, Literal

from ig_common import http
from pydantic import Field

from ig_navigation.scope import (
    BELONGING,
    BRIEF,
    DOCUMENTS,
    OF_CHUNKS,
    OF_LINK,
    UNDER,
    Compiled,
    Label,
    Scope,
    Strict,
)

By = Literal["document", "concept", "community", "entity", "label", "chunk"]
Order = Literal["chunks", "of_item", "own", "date"]
# The orders of each dimension, its default first.
ORDERS: dict[By, tuple[Order, ...]] = {
    "document": ("chunks", "of_item", "own", "date"),
    "concept": ("chunks", "of_item", "own"),
    "community": ("chunks", "of_item", "own"),
    "entity": ("own", "chunks", "of_item"),
    "label": ("chunks",),
    "chunk": (),
}
OPTIONS: dict[str, tuple[By, ...]] = {"level": ("community",), "labels": ("entity",), "link": ("entity", "label")}


class FacetRequest(Strict):
    scope: Scope
    by: By
    level: Literal[1, 2] | None = None
    labels: Annotated[list[Label] | None, Field(min_length=1, max_length=25)] = None
    link: Literal["mention", "name", "any"] | None = None
    order: Order | None = None
    limit: Annotated[int | None, Field(ge=1)] = None
    cursor: str | None = None


# The scope's chunks with the nodes that each belongs to.
NODES: dict[By, str] = {
    "document": "SELECT chunk_id, document_id AS node FROM scope",
    "concept": """SELECT chunk_id, unnest(nodes) AS node FROM (
            SELECT chunk_id, array_agg(node) FILTER (WHERE node IS NOT NULL) AS nodes FROM (
                SELECT chunk_id, NULL::bigint AS node FROM scope UNION ALL
                SELECT chunk_id, concept_id FROM graph_api.chunk_concepts_v1 WHERE corpus_id = %(corpus)s
            ) r GROUP BY chunk_id HAVING bool_or(node IS NULL)
        ) c""",
    "entity": """SELECT s.chunk_id, l.node FROM scope s CROSS JOIN LATERAL (
            SELECT entity_id AS node FROM graph_api.chunk_entities_v1
            WHERE corpus_id = %(corpus)s AND chunk_id = s.chunk_id AND link_type = ANY(%(links)s::text[])
        ) l""",
}
# The dimensions whose items are groups of nodes: of what nodes, and the group of one, null for a concept in none.
GROUPS: dict[By, tuple[By, str]] = {
    "community": (
        "concept",
        """(SELECT CASE %(level)s WHEN 1 THEN c.community_id ELSE c.parent_id END
        FROM analytics_api.community_members_v1 m JOIN analytics_api.communities_v1 c USING (run_id, community_id)
        WHERE m.run_id = %(run)s AND m.concept_id = node)""",
    ),
    "label": ("entity", '(SELECT label COLLATE "C" FROM entity_api.entities_v1 WHERE entity_id = node)'),
}
# The number of the item `i`'s own current chunks: an entity's is stored, for its links are many.
OWN = {
    by: f"(SELECT count(DISTINCT k.chunk_id) FROM {OF_CHUNKS.format(chunks=BELONGING[by].format(ids='ARRAY[i.key]'))})"
    for by in ("document", "concept", "community")
}
OWN["entity"] = """(SELECT CASE %(link)s WHEN 'mention' THEN mention_degree WHEN 'name' THEN name_degree
        ELSE any_degree END FROM graph_api.entity_nodes_v1 WHERE entity_id = i.key)"""
DATE = f"(SELECT date FROM {DOCUMENTS} d WHERE document_id = i.key)"
ORDERED: dict[Order | None, str] = {
    "chunks": "chunks DESC, key",
    "of_item": "chunks::float8 / own DESC, key",
    "own": "chunks::float8 * chunks / own DESC, key",
    "date": "date DESC NULLS LAST, key",
    None: "weight DESC NULLS LAST, key",
}


def _counted(by: By, columns: str, source: str) -> str:
    """What a page shows of the item `i`: its reference, `columns` of `source`, and its counts."""
    return f"""SELECT '{by}:' || i.key AS ref, {columns}, i.chunks, i.chunks::float8 / z.chunks AS share,
        i.chunks::float8 / coalesce(i.own, {OWN[by]}) AS of_item FROM {source}"""


def described(kind: By) -> str:
    """The title and terms of the node `i.key`, as the map shows them."""
    of = f"WHERE corpus_id = %(corpus)s AND node_ref = '{kind}:' || i.key"
    return f"""(SELECT title FROM description_api.summaries_v1 {of}) AS title,
        coalesce((SELECT jsonb_path_query_array(top_terms, '$[*].term') FROM description_api.passports_v1 {of}), '[]')
            AS top_terms"""


# What an item shows of the node `i.key`, and where that is read.
NODE: dict[By, tuple[str, str]] = {
    "concept": (
        f"0 AS level, member_count AS size, {described('concept')}",
        "graph_api.concepts_v1 WHERE corpus_id = %(corpus)s AND concept_id = i.key",
    ),
    "community": (
        f"level, memberships AS size, {described('community')}",
        "analytics_api.communities_v1 WHERE run_id = %(run)s AND community_id = i.key",
    ),
}
SHOWN: dict[By, str] = {
    "document": _counted("document", "title, date, kind", f"{DOCUMENTS} d WHERE document_id = i.key"),
    "concept": _counted("concept", *NODE["concept"]),
    "community": _counted("community", *NODE["community"]),
    "entity": _counted(
        "entity",
        "canonical_form AS name, label, anchor_status, specificity",
        "entity_api.entities_v1 JOIN graph_api.entity_nodes_v1 USING (corpus_id, entity_id)"
        " WHERE corpus_id = %(corpus)s AND entity_id = i.key",
    ),
    "label": "SELECT i.key AS label, i.nodes AS entities, i.chunks",
    "chunk": f"""SELECT 'chunk:' || i.key AS ref, left(c.text, 200) AS snippet, i.weight, (
            SELECT {BRIEF} FROM {DOCUMENTS} d WHERE document_id = c.document_id) AS document
        FROM ingestion_api.chunks_v1 c WHERE c.corpus_id = %(corpus)s AND c.chunk_id = i.key""",
}
# What weighs a chunk, as rows of its id, a node's and a weight: its memberships in the concepts that a scope names, by
# themselves or through a community, or its links to the entities it names.
MEMBERSHIPS = f"""SELECT chunk_id, concept_id, weight FROM graph_api.chunk_concepts_v1
    WHERE corpus_id = %(corpus)s AND concept_id IN (
        SELECT unnest(%(concepts)s::bigint[]) UNION
        SELECT concept_id FROM analytics_api.community_members_v1
        WHERE run_id = %(run)s AND community_id IN ({UNDER.format(ids="%(communities)s")}))"""
LINKS = """SELECT chunk_id, entity_id, score FROM graph_api.chunk_entities_v1
    WHERE corpus_id = %(corpus)s AND entity_id = ANY(%(entities)s::bigint[])"""


def checked(asked: FacetRequest) -> None:
    """`invalid_request` for what the dimension asked for does not have."""
    for option, of in OPTIONS.items():
        if getattr(asked, option) is not None and asked.by not in of:
            raise http.ApiError("invalid_request", f"a facet by {asked.by} takes no {option}")
    if asked.order is not None and asked.order not in ORDERS[asked.by]:
        raise http.ApiError("invalid_request", f"a facet by {asked.by} has no order {asked.order}")


def items(scope: Compiled, by: By) -> str:
    """The items of a scope's facet as rows of `key`, unique, with what each is counted or weighed by."""
    if by == "chunk":  # the scope's chunks put beside the rows that weigh them, and not joined to them
        topics = scope.named.keys() & {"concept", "community"}
        weight = "coalesce(sum(weight ORDER BY node), 0)" if topics else "max(weight)"  # in one order: one sum
        return f"""SELECT chunk_id AS key, {weight} AS weight FROM (
                SELECT chunk_id, NULL::bigint AS node, NULL::float8 AS weight, true AS inside FROM scope
                UNION ALL SELECT w.*, false FROM ({MEMBERSHIPS if topics else LINKS}) w
            ) r GROUP BY chunk_id HAVING bool_or(inside)"""
    of, group = GROUPS.get(by, (by, "node"))  # a node's group is looked up once, not for each of its chunks
    return f"""SELECT key, count(DISTINCT chunk_id) AS chunks, count(DISTINCT node) AS nodes FROM (
            SELECT node, {group} AS key, array_agg(chunk_id) AS chunks FROM ({NODES[of]}) m GROUP BY node
        ) n CROSS JOIN LATERAL unnest(n.chunks) AS chunk_id WHERE key IS NOT NULL GROUP BY key"""


def statement(scope: Compiled, asked: FacetRequest, offset: int, limit: int) -> tuple[str, dict[str, Any]]:
    """The statement of a facet of `scope`, and its parameters: one row of `scope_size`, `total` and `items`, those
    from `offset` on, `limit` at most."""
    by, order = asked.by, asked.order or next(iter(ORDERS[asked.by]), None)
    if by != "chunk" and not asked.scope.all:
        own = "chunks"  # the scope is every current chunk, and holds each item whole
    else:
        own = OWN[by] if order in ("of_item", "own") else "NULL::bigint"  # else counted for the page alone
    kept = ["true"]
    if order == "of_item":
        kept.append("chunks >= 2")
    if asked.labels:
        kept.append("(SELECT label FROM entity_api.entities_v1 WHERE entity_id = i.key) = ANY(%(labels)s::text[])")
    query = f"""
        WITH {scope.ctes}, listed AS (
            SELECT *, row_number() OVER (ORDER BY {ORDERED[order]}) AS place FROM (
                SELECT i.*, {own} AS own, {DATE if order == "date" else "NULL"} AS date
                FROM ({items(scope, by)}) i WHERE {" AND ".join(kept)}
                OFFSET 0 -- the order reads `own` twice: counted once
            ) i
        )
        SELECT to_jsonb(z) AS scope_size, (SELECT count(*) FROM listed) AS total, coalesce((
            SELECT jsonb_agg(to_jsonb(x) ORDER BY i.place) FROM listed i CROSS JOIN LATERAL ({SHOWN[by]}) x
            WHERE i.place > %(offset)s AND i.place <= %(offset)s::bigint + %(limit)s), '[]') AS items
        FROM scope_size z"""
    return query, scope.params | {
        "level": asked.level or 2,
        "link": asked.link or "mention",
        "links": OF_LINK[asked.link or "mention"],
        "labels": asked.labels,
        "concepts": scope.named.get("concept", []),
        "communities": scope.named.get("community", []),
        "entities": scope.named.get("entity", []),
        "offset": offset,
        "limit": limit,
    }
