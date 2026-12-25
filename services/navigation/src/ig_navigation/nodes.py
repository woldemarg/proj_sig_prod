"""Topics, and the communities that hold them, by subject (07 §7.9; docs/agent/01-toolset-ssd.md §5.9).

A question is read as growth reads a chunk: embedded as a passage, less the mean of its script that the active growth
run centres by, and compared by cosine with the centroids of the run's active concepts. So the answer is the topics the
question would join if it were a passage. A community stands by its best topic. Without a vector the same list is ranked
by the share of the question's words that a topic's title and top terms hold.

ponytail: each search compares the question with every active centroid of the corpus, about a thousand rows; an index
when a corpus holds too many topics for that.
"""

import uuid
from typing import Annotated, Any, Literal

import numpy as np
from ig_common import http
from ig_common.centring import centred
from ig_common.forms import words
from pydantic import AfterValidator, Field, StringConstraints

from ig_navigation.facet import NODE, described
from ig_navigation.scope import Resolved, Strict, current, sendable

CommunityRef = Annotated[str, StringConstraints(pattern="^community:[1-9][0-9]*$")]
LEADING = 50  # the best topics, among which a community's are counted


class NodeSearchRequest(Strict):
    query: Annotated[str, StringConstraints(min_length=1, max_length=2000), AfterValidator(sendable)]
    level: Literal[0, 1, 2] = 0
    parent: CommunityRef | None = None
    limit: Annotated[int | None, Field(ge=1)] = None


# The means the active growth run centres its rows by: its own, else its profile's.
MEANS = """
SELECT coalesce(r.script_means, p.config->'script_means') AS means
FROM graph_api.growth_runs_v1 r JOIN pipeline_api.profiles_v1 p ON p.profile_id = r.growth_profile
WHERE r.corpus_id = %(corpus)s
"""
# The active topics, of the communities `parents` alone where these are given, each with its place in the served run:
# none for a topic grown since. And what ranks them.
TOPICS = """
SELECT i.key AS id, u.community_id AS community, u.parent_id AS domain, {measure}
FROM (SELECT *, concept_id AS key FROM graph_api.concepts_v1) i LEFT JOIN LATERAL (
    SELECT o.community_id, o.parent_id
    FROM analytics_api.community_members_v1 m JOIN analytics_api.communities_v1 o USING (run_id, community_id)
    WHERE m.run_id = %(run)s AND m.concept_id = i.key OFFSET 0) u ON true
WHERE i.corpus_id = %(corpus)s AND i.status = 'active'
    AND (%(parents)s::bigint[] IS NULL OR ARRAY[u.community_id, u.parent_id] && %(parents)s::bigint[])
"""
COSINE = TOPICS.format(measure="1 - (centroid OPERATOR(public.<=>) %(query)s::public.vector) AS score")
WORDED = TOPICS.format(measure=described("concept"))
LEVELS = """
SELECT level FROM analytics_api.communities_v1 WHERE run_id = %(run)s AND community_id = ANY(%(parents)s::bigint[])
"""


def shown(kind: Literal["concept", "community"]) -> str:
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


def search(
    conn: http.Conn,
    corpus: str,
    run: uuid.UUID | None,
    asked: NodeSearchRequest,
    vector: list[float] | None,
    limit: int,
) -> dict[str, Any]:
    """The answer to `asked`, but for its basis: `limit` nodes at most. `vector` is the question's, as a passage's,
    under the corpus's embedding profile; without it the ranking is by words."""
    named: dict[str, Any] = {"corpus": corpus, "run": run, "parents": None}
    resolved = None
    if asked.parent:
        read = current(conn, corpus, run, [asked.parent])[asked.parent]
        resolved = [] if read == [asked.parent] else [Resolved.model_validate({"from": asked.parent, "to": read})]
        named["parents"] = [ref.partition(":")[2] for ref in read]
        if any(row["level"] <= asked.level for row in conn.execute(LEVELS, named)):
            raise http.ApiError("invalid_request", f"no node of level {asked.level} is under {asked.parent}")
    if vector:
        means = conn.execute(MEANS, named).fetchone()
        [query] = centred(np.array([vector]), [asked.query], means and means["means"])
        topics = conn.execute(COSINE, named | {"query": str(query.tolist())}).fetchall()
    else:
        topics = worded(conn.execute(WORDED, named).fetchall(), asked.query)
    found = ranked(topics, asked.level)
    page = found[:limit]
    rows = conn.execute(
        shown("community" if asked.level else "concept"), named | {"keys": [node["id"] for node in page]}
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
