"""Topics, and the communities that hold them, by subject (07 §7.9; docs/agent/01-toolset-ssd.md §5.9).

A question is searched as `POST /search` searches it in its `hybrid` mode, by the same vector over the same
candidates, and the best `POOL` passages are counted by the nodes of the asked level in which they lie, a passage once
a node. The nodes that hold one come by that count: where what answers the question lies. A subject that fills a small
part of a topic is found so, which the topic's centre does not show (docs/reports/narrow-subjects.md). Under a
`parent` the passages are the parent's best. Without a vector the active topics are ranked by the share of the
question's words that a topic's title and top terms hold, and a community stands by its best topic.
"""

import uuid
from typing import Annotated, Any, Literal

from ig_common import http
from ig_common.forms import words
from ig_common.scope import CommunityRef, Scope, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints

from ig_navigation.expand import parsed, shown
from ig_navigation.facet import NODE, described
from ig_navigation.scope import compiled
from ig_navigation.search import find

POOL = 50  # the best passages of a search, by whose nodes the map is entered: the depth that was measured
LEADING = 50  # by words: the best topics, among which a community's are counted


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


def lookup(kind: Literal["concept", "community"]) -> str:
    """The statement of the nodes `keys`, in their order, as a facet shows them."""
    columns, source = NODE[kind]
    return f"""SELECT x.* FROM unnest(%(keys)s::bigint[]) WITH ORDINALITY AS i (key, place) CROSS JOIN LATERAL (
            SELECT '{kind}:' || i.key AS ref, {columns} FROM {source} OFFSET 0) x ORDER BY i.place"""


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
    in it, a chunk once, and a community with the number of its topics that hold one. `held` has a row for each chunk
    in each topic. Ties by the best chunk that a node holds, then by id."""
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
        chunks, topics = node.pop("chunks"), node.pop("topics")
        node |= {"score": len(chunks) / len(pool), "concepts": len(topics) if level else None}
        node["first"] = min(place[chunk] for chunk in chunks)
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
    page = found[:limit]
    rows = conn.execute(
        lookup("community" if asked.level else "concept"), named | {"keys": [node["id"] for node in page]}
    )

    def above(ref: int | None) -> str | None:
        return None if ref is None else f"community:{ref}"

    return {
        "resolved": resolved,
        "items": [
            row
            | {"score": node["score"], "concepts": node["concepts"]}
            | {"community": above(node["community"]), "domain": above(node["domain"])}
            for node, row in zip(page, rows, strict=True)
        ],
        "mode_used": "dense" if vector else "lexical",
        "total": len(found),
        "truncated": len(found) > limit,
    }
