"""Topics, and the communities that hold them, by subject (07 §7.9; docs/agent/01-toolset-ssd.md §5.9).

A question is searched as `POST /search` searches it in its `hybrid` mode, by the same vector over the same
candidates, and the best `POOL` passages are counted by the nodes of the asked level in which they lie, a passage once
a node. The nodes that hold one come by that count: where what answers the question lies. A subject that fills a small
part of a topic is found so, which the topic's centre does not show (docs/reports/narrow-subjects.md). Under a
`parent` the passages are the parent's best. Without a vector the active topics are ranked by the share of the
question's words that a topic's title and top terms hold, and a community stands by its best topic.

A node of the page comes with what the map shows of it without a model (`served.CARD`), with its best passages of
the pool, each by its document, and with the community above it by its name and the state of its description.
All of it is read for the page's nodes alone, by their keys. A node's neighbours come with the same (07 §7.4), the
passages those that its passport holds for it.
"""

import uuid
from typing import Annotated, Any, Literal

from ig_common import http
from ig_common.forms import words
from ig_common.scope import CommunityRef, Scope, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints

from ig_navigation.expand import parsed, shown
from ig_navigation.facet import NODE, described
from ig_navigation.scope import BRIEF, DOCUMENTS, OF_CHUNKS, compiled
from ig_navigation.search import find
from ig_navigation.served import CARD, STATE, TERMS

POOL = 50  # the best passages of a search, by whose nodes the map is entered: the depth that was measured
PASSAGES = 2  # of a node's passages, those it is listed with: the best of the pool, or of its passport
LEADING = 50  # by words: the best topics, among which a community's are counted
Kind = Literal["concept", "community"]


class NodeSearchRequest(Strict):
    query: Annotated[str, StringConstraints(min_length=1, max_length=2000), AfterValidator(sendable)]
    level: Literal[0, 1, 2] = 0
    parent: CommunityRef | None = None
    limit: Annotated[int | None, Field(ge=1)] = None


# The active topics, of the communities `parents` alone where these are given, each with its place in the served run:
# none for a topic grown since. And what ranks them: its title and terms, or each chunk of `chunks` that it holds.
TOPICS = """
SELECT i.key AS id, u.community_id AS community, u.parent_id AS domain, {measure}
FROM (SELECT *, concept_id AS key FROM graph_api.concepts_v1) i {held} LEFT JOIN LATERAL (
    SELECT o.community_id, o.parent_id
    FROM analytics_api.community_members_v1 m JOIN analytics_api.communities_v1 o USING (run_id, community_id)
    WHERE m.run_id = %(run)s AND m.concept_id = i.key OFFSET 0) u ON true
WHERE i.corpus_id = %(corpus)s AND i.status = 'active'
    AND (%(parents)s::bigint[] IS NULL OR ARRAY[u.community_id, u.parent_id] && %(parents)s::bigint[])
"""
WORDED = TOPICS.format(measure=described("concept"), held="")
HOLDING = TOPICS.format(
    measure="k.chunk_id AS chunk",
    held="JOIN graph_api.chunk_concepts_v1 k ON (k.corpus_id, k.concept_id) = (i.corpus_id, i.key)"
    " AND k.chunk_id = ANY(%(chunks)s::bigint[])",
)


# The description's rows of the node `{ref}`: a look-up by key, which `OFFSET 0` keeps from becoming a join.
OF_NODE = "WHERE corpus_id = %(corpus)s AND node_ref = {ref} OFFSET 0"
# The communities `keys` as a node under one names it: by title and terms, with the state of its description.
ABOVE = f"""
SELECT i.key AS id, s.title, {TERMS},
       {STATE}
FROM unnest(%(keys)s::bigint[]) AS i (key)
LEFT JOIN LATERAL (
    SELECT top_terms FROM description_api.passports_v1 {OF_NODE.format(ref="'community:' || i.key")}) p ON true
LEFT JOIN LATERAL (
    SELECT title, state FROM description_api.summaries_v1 {OF_NODE.format(ref="'community:' || i.key")}) s ON true
"""
# The chunks `chunks`, each with its document as an answer names one.
LYING = f"""
SELECT i.chunk, d.document
FROM unnest(%(chunks)s::bigint[]) AS i (chunk)
CROSS JOIN LATERAL (
    SELECT document_id FROM ingestion_api.chunks_v1 WHERE corpus_id = %(corpus)s AND chunk_id = i.chunk OFFSET 0) k
CROSS JOIN LATERAL (SELECT {BRIEF} AS document FROM {DOCUMENTS} d WHERE document_id = k.document_id OFFSET 0) d
"""


def lookup(kind: Kind) -> str:
    """The statement of the nodes `keys`, in their order: each by its level and size, with the map's card of it."""
    columns, source = NODE[kind]
    of = OF_NODE.format(ref=f"'{kind}:' || i.key")
    return f"""SELECT '{kind}:' || i.key AS ref, n.level, n.size, {CARD}
        FROM unnest(%(keys)s::bigint[]) WITH ORDINALITY AS i (key, place)
        CROSS JOIN LATERAL (SELECT {columns} FROM {source} OFFSET 0) n
        LEFT JOIN LATERAL (SELECT * FROM description_api.passports_v1 {of}) p ON true
        LEFT JOIN LATERAL (SELECT * FROM description_api.summaries_v1 {of}) s ON true
        ORDER BY i.place"""


OVER: dict[Kind, str] = {  # where a node's place in the served run says which community is next above it
    "concept": "SELECT community_id AS over_id FROM analytics_api.community_members_v1"
    " WHERE corpus_id = %(corpus)s AND run_id = %(run)s AND concept_id = i.key",
    "community": "SELECT parent_id AS over_id FROM analytics_api.communities_v1"
    " WHERE run_id = %(run)s AND community_id = i.key",
}
# A passport's representative chunks, the best first.
MEDOIDS = """SELECT (m.chunk->>'chunk_id')::bigint AS chunk_id, m.i
        FROM jsonb_array_elements(p.medoid_chunks) WITH ORDINALITY AS m (chunk, i)"""


def around(kind: Kind) -> str:
    """The statement of what lies around the nodes `keys`: the community above each, and its passages, which are the
    first of its passport's chunks that are current still."""
    of = OF_NODE.format(ref=f"'{kind}:' || i.key")
    return f"""SELECT i.key AS id, u.over_id AS over, ARRAY(
            SELECT k.chunk_id FROM {OF_CHUNKS.format(chunks=MEDOIDS)} ORDER BY x.i LIMIT {PASSAGES}) AS passages
        FROM unnest(%(keys)s::bigint[]) AS i (key)
        LEFT JOIN LATERAL ({OVER[kind]} OFFSET 0) u ON true
        LEFT JOIN LATERAL (SELECT medoid_chunks FROM description_api.passports_v1 {of}) p ON true"""


def cards(conn: http.Conn, named: dict[str, Any], kind: Kind, page: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What the map shows of each node of `page`, by its reference, with its `passages`, each by its document, and the
    community `over` it, by its name."""
    rows = conn.execute(lookup(kind), named | {"keys": [node["id"] for node in page]}).fetchall()
    keys = [key for key in dict.fromkeys(node["over"] for node in page) if key is not None]
    parents: dict[int | None, dict[str, Any] | None] = {None: None}
    for row in conn.execute(ABOVE, named | {"keys": keys}):
        key = row.pop("id")
        parents[key] = {"ref": f"community:{key}"} | row
    chunks = [*dict.fromkeys(chunk for node in page for chunk in node["passages"])]
    lying = {
        row["chunk"]: {"ref": f"chunk:{row['chunk']}", "document": row["document"]}
        for row in conn.execute(LYING, named | {"chunks": chunks})
    }
    beside = {
        f"{kind}:{node['id']}": {"passages": [lying[one] for one in node["passages"]], "parent": parents[node["over"]]}
        for node in page
    }
    return {row["ref"]: row | beside[row["ref"]] for row in rows}


def neighbours(conn: http.Conn, corpus: str, run: uuid.UUID | None, refs: list[str]) -> dict[str, dict[str, Any]]:
    """The cards of those of `refs` that are on the map, by reference; nothing is read where none is."""
    named, found = {"corpus": corpus, "run": run}, dict[str, dict[str, Any]]()
    for kind in OVER:
        if keys := [number for of, number in map(parsed, refs) if of == kind]:
            page = conn.execute(around(kind), named | {"keys": keys}).fetchall()
            found |= cards(conn, named, kind, page)
    return found


def worded(topics: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Those of `topics` whose title or top terms hold a word of `text`, with the share of its words they hold."""
    asked = set(words(text).split())
    found = []
    for topic in topics:
        held = asked & set(words(" ".join([topic["title"] or "", *topic["top_terms"]])).split())
        if held:
            found.append(topic | {"score": len(held) / len(asked)})
    return found


def ranked(topics: list[dict[str, Any]], level: int) -> list[dict[str, Any]]:
    """The nodes of `level`, best first, ties by id: `topics` themselves, or the communities that hold them, each with
    its best topic's score and the number of its topics among the `LEADING` of all."""
    order = sorted(topics, key=lambda topic: (-topic["score"], topic["id"]))
    if level == 0:
        return [topic | {"concepts": None} for topic in order]
    groups: dict[int, dict[str, Any]] = {}
    for place, topic in enumerate(order):
        key = topic["community" if level == 1 else "domain"]
        if key is not None:
            above = {"community": None, "domain": topic["domain"] if level == 1 else None}
            group = groups.setdefault(key, {"id": key, "score": topic["score"], "concepts": 0} | above)
            group["concepts"] += place < LEADING
    return sorted(groups.values(), key=lambda group: (-group["score"], group["id"]))


def counted(held: list[dict[str, Any]], pool: list[int], level: int) -> list[dict[str, Any]]:
    """The nodes of `level` that hold a chunk of `pool`, the fullest first: each with the share of the pool that lies
    in it, a chunk once, with the best `PASSAGES` of those chunks, and a community with the number of its topics that
    hold one. `held` has a row for each chunk in each topic. Ties by the best chunk that a node holds, then by id."""
    place = {chunk: at for at, chunk in enumerate(pool)}
    key = ("id", "community", "domain")[level]
    nodes: dict[int, dict[str, Any]] = {}
    for row in held:
        if row[key] is not None:
            above = {"community": None if level else row["community"], "domain": None if level == 2 else row["domain"]}
            node = nodes.setdefault(row[key], {"id": row[key], "chunks": set(), "topics": set()} | above)
            node["chunks"].add(row["chunk"])
            node["topics"].add(row["id"])
    for node in nodes.values():
        chunks, topics = sorted(node.pop("chunks"), key=place.__getitem__), node.pop("topics")
        node |= {"score": len(chunks) / len(pool), "concepts": len(topics) if level else None}
        node |= {"first": place[chunks[0]], "passages": chunks[:PASSAGES]}
    return sorted(nodes.values(), key=lambda node: (-node["score"], node["first"], node["id"]))


def search(
    conn: http.Conn,
    corpus: str,
    run: uuid.UUID | None,
    asked: NodeSearchRequest,
    vector: list[float] | None,
    profile: str | None,
    candidates: int,
    limit: int,
) -> dict[str, Any]:
    """The answer to `asked`, but for its basis: `limit` nodes at most. `vector` is the question's, as a query's, under
    the corpus's embedding profile `profile`, and `candidates` how many of each list a search takes; without a vector
    the ranking is by words."""
    named: dict[str, Any] = {"corpus": corpus, "run": run, "parents": None}
    resolved = scope = None
    if asked.parent:
        scope = compiled(conn, corpus, run, Scope.model_validate({"all": [{"in": [asked.parent]}]}))
        resolved, named["parents"] = scope.resolved, scope.named["community"]
        under = shown(conn, corpus, [parsed(f"community:{key}") for key in named["parents"]], run).values()
        if any(row["counts"]["level"] <= asked.level for row in under):
            raise http.ApiError("invalid_request", f"no node of level {asked.level} is under {asked.parent}")
    if vector:
        hits, _ = find(conn, corpus, asked.query, "hybrid", vector, profile, None, candidates, POOL, scope)
        pool = [hit.chunk_id for hit in hits]
        found = counted(conn.execute(HOLDING, named | {"chunks": pool}).fetchall(), pool, asked.level)
    else:
        found = ranked(worded(conn.execute(WORDED, named).fetchall(), asked.query), asked.level)
    page: list[dict[str, Any]] = [  # by words it has no passages of a search
        {"passages": []} | node | {"over": (node["community"], node["domain"], None)[asked.level]}
        for node in found[:limit]
    ]
    kind: Kind = "community" if asked.level else "concept"
    shows = cards(conn, named, kind, page)

    def above(key: int | None) -> str | None:
        return None if key is None else f"community:{key}"

    return {
        "resolved": resolved,
        "items": [
            shows[f"{kind}:{node['id']}"]
            | {"score": node["score"], "concepts": node["concepts"]}
            | {"community": above(node["community"]), "domain": above(node["domain"])}
            for node in page
        ],
        "mode_used": "dense" if vector else "lexical",
        "total": len(found),
        "truncated": len(found) > limit,
    }
