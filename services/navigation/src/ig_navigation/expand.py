"""The navigation API's named statements over the read contracts and the served run (07 §6.1, §7.4; 10 §8), and the
bounding of a walk.

`WALK` is the one expansion, for `/neighbors` and `/subgraph`: a recursive query with `UNION`, a depth limit and a row
limit (07 §7.4). Each relation has its arms, one per direction, guarded by the walked node's type and the relations
asked, so one fixed statement serves every set of relations. Each node walks its `fanout` heaviest edges, in the
fixed order of 07 §7.4: weight descending, nulls last, then the neighbour's type and id, then the relation (a chunk
and an entity can share a mention and a name). `walk` keeps the first `max_nodes` nodes and `max_edges` edges in the
same order, nearest hop first.
"""

import math
import uuid
from collections.abc import Sequence
from typing import Any, Literal, get_args

from ig_common import http

Relation = Literal["ACTIVATES", "RELATED_TO", "MENTIONS", "NAMES", "CO_MENTIONED", "BRIDGES", "PART_OF"]
RELATIONS: tuple[Relation, ...] = get_args(Relation)
LINKS = {"MENTIONS": "mention", "NAMES": "name"}
ROWS = 100_000  # ponytail: a fixed cap on a walk's rows; past it the walk stops where it is and says `truncated`

# The basis of a read (10 §9): the corpus's newest epoch and its served run, with the layout served beside it; a run
# that analytics has pruned is served no more (07 §7.1). The `ETag` takes the newest sealed batch and `described`, a
# digest of the served run and layout, the corpus's succeeded runs, the bound `passport` and `summary` profiles, and the
# sum of the change stamps of the corpus's passports and of its summaries (07 §6.1; PL-80). A change of a row moves its
# stamp forward and a stamp is positive, so the sum moves with every change, an added or a removed row included, in
# whatever order changes commit, where the newest stamp alone need not (PL-73). ponytail: two index-only scans over a
# corpus's passports and summaries per read; a per-corpus change counter, written under a row lock with each change,
# when a corpus holds too many nodes for that.
BASIS = """
SELECT (SELECT max(epoch) FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s) AS epoch,
       (SELECT max(batch_seq) FROM ingestion_api.batches_v1 WHERE corpus_id = %(corpus)s AND state = 'sealed')
           AS batch_seq,
       s.run_id, s.layout_profile,
       left(md5(concat_ws(' ', s.run_id, s.layout_profile,
           (SELECT string_agg(run_id::text, ' ') FROM analytics_api.runs_v1
            WHERE corpus_id = %(corpus)s AND status = 'succeeded'),
           (SELECT string_agg(profile_id, ' ' ORDER BY kind) FROM pipeline_api.corpus_profiles_v1
            WHERE corpus_id = %(corpus)s AND kind IN ('passport', 'summary')),
           (SELECT coalesce(sum(extract(epoch FROM updated_at)), 0) FROM description_api.passports_v1
            WHERE corpus_id = %(corpus)s),
           (SELECT coalesce(sum(extract(epoch FROM updated_at)), 0) FROM description_api.summaries_v1
            WHERE corpus_id = %(corpus)s))), 16) AS described
FROM (SELECT 1) AS one LEFT JOIN navigation.served s ON s.corpus_id = %(corpus)s
    AND EXISTS (SELECT FROM analytics_api.communities_v1 c WHERE c.run_id = s.run_id)
"""


def topic(ref: str) -> str:
    """What the concept or community of the reference `ref`, an expression, is called: its summary's title, else the
    three leading terms of its passport; null without either."""
    of = f"WHERE corpus_id = %(corpus)s AND node_ref = {ref}"
    return f"""coalesce((SELECT title FROM description_api.summaries_v1 {of}), nullif(array_to_string(ARRAY(
        SELECT jsonb_path_query(top_terms, '$[0 to 2].term') #>> '{{}}' FROM description_api.passports_v1 {of}
    ), ', '), ''))"""


# Nodes of a corpus by type and id: what a graph answer and a node's details show of each, with a merged or split
# node's successors and the community above a node in the served run `run` (07 §6.1; PL-80). A chunk is a node once
# sealed. A community is one only while a run is served: it is read from that run, where it is active, else from its
# newest kept run (`last_run`), else from its identity row, which has no run; its successors are those of the lineage
# event that ended it, its `size` its `memberships`.
NODES = f"""
SELECT 'chunk' AS type, c.chunk_id AS id, CASE WHEN c.retired_batch_seq IS NULL THEN 'active' ELSE 'retired' END
       AS status, d.title AS label, NULL::bigint AS size, NULL::text[] AS redirect, NULL::text AS parent,
       jsonb_build_object(
           'concepts', (SELECT count(*) FROM graph_api.chunk_concepts_v1 m
                        WHERE m.corpus_id = c.corpus_id AND m.chunk_id = c.chunk_id),
           'mentions', (SELECT count(*) FROM graph_api.chunk_entities_v1 l
                        WHERE l.corpus_id = c.corpus_id AND l.chunk_id = c.chunk_id AND l.link_type = 'mention'),
           'names', (SELECT count(*) FROM graph_api.chunk_entities_v1 l
                     WHERE l.corpus_id = c.corpus_id AND l.chunk_id = c.chunk_id AND l.link_type = 'name')) AS counts
FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d USING (document_id)
WHERE c.corpus_id = %(corpus)s AND c.chunk_id = ANY(%(chunks)s::bigint[]) AND c.batch_seq IS NOT NULL
UNION ALL
SELECT 'concept', k.concept_id, k.status, {topic("'concept:' || k.concept_id")}, k.member_count,
       CASE WHEN k.status IN ('merged', 'split') THEN ARRAY(
           SELECT 'concept:' || r.to_concept_id FROM graph_api.concept_redirects_v1 r
           WHERE r.corpus_id = %(corpus)s AND r.from_concept_id = k.concept_id ORDER BY r.to_concept_id) END,
       (SELECT 'community:' || m.community_id FROM analytics_api.community_members_v1 m
        WHERE m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.concept_id = k.concept_id),
       jsonb_build_object('members', k.member_count, 'created_batch_seq', k.created_batch_seq,
                          'updated_batch_seq', k.updated_batch_seq)
FROM graph_api.concepts_v1 k WHERE k.corpus_id = %(corpus)s AND k.concept_id = ANY(%(concepts)s::bigint[])
UNION ALL
SELECT 'entity', e.entity_id, e.status, e.canonical_form, n.mention_degree,
       CASE WHEN e.status IN ('merged', 'split') THEN array_remove(ARRAY['entity:' || e.redirect_to], NULL) END, NULL,
       jsonb_build_object('mention_degree', n.mention_degree, 'name_degree', n.name_degree,
                          'anchor_status', n.anchor_status, 'name_status', n.name_status, 'specificity', n.specificity)
FROM entity_api.entities_v1 e LEFT JOIN graph_api.entity_nodes_v1 n USING (entity_id)
WHERE e.corpus_id = %(corpus)s AND e.entity_id = ANY(%(entities)s::bigint[])
UNION ALL
(SELECT DISTINCT ON (c.community_id) 'community', c.community_id,
        CASE WHEN c.run_id = %(run)s THEN 'active' ELSE c.status END, {topic("'community:' || c.community_id")},
        c.memberships,
        CASE WHEN c.run_id = %(run)s IS NOT TRUE AND c.status IN ('merged', 'split') THEN ARRAY(
            SELECT 'community:' || t FROM analytics_api.lineage_v1 l CROSS JOIN unnest(l.to_ids) AS t
            WHERE l.corpus_id = %(corpus)s AND l.event IN ('merge', 'split') AND l.from_ids @> ARRAY[c.community_id]
            ORDER BY t) END,
        CASE WHEN c.run_id = %(run)s THEN 'community:' || c.parent_id END,
        jsonb_build_object('level', c.level, 'concepts', c.size, 'memberships', c.memberships, 'run_id', c.run_id)
 FROM analytics_api.communities_v1 c
 WHERE %(run)s::uuid IS NOT NULL AND c.corpus_id = %(corpus)s AND c.community_id = ANY(%(communities)s::bigint[])
 ORDER BY c.community_id, c.run_id = %(run)s DESC NULLS LAST, c.run_id = c.last_run DESC NULLS LAST)
"""

# The arms of each relation from a walked node `w`: the neighbour, the edge's weight, its relation, and whether `w` is
# the edge's source. `MENTIONS` and `NAMES` reach the entities that bridge in their layer unless `names` is `all`.
# `PART_OF` (a concept to its level-1 community, that to its parent) and `BRIDGES` (between concepts, and between
# communities of a level) read the served run `run`, and nothing without one (07 §7.4; PL-80). A concept of the served
# run that the active growth run no longer holds (after a `regrow`, until a run of the new one is served) is no node,
# and `PART_OF` does not reach it.
ARMS = """
SELECT 'concept', m.concept_id, m.weight, 'ACTIVATES', true FROM graph_api.chunk_concepts_v1 m
WHERE w.type = 'chunk' AND 'ACTIVATES' = ANY(%(relations)s::text[]) AND m.corpus_id = %(corpus)s AND m.chunk_id = w.id
UNION ALL
SELECT 'chunk', m.chunk_id, m.weight, 'ACTIVATES', false FROM graph_api.chunk_concepts_v1 m
WHERE w.type = 'concept' AND 'ACTIVATES' = ANY(%(relations)s::text[])
    AND m.corpus_id = %(corpus)s AND m.concept_id = w.id
UNION ALL
SELECT 'concept', r.concept_hi, r.weight, 'RELATED_TO', true FROM graph_api.concept_related_v1 r
WHERE w.type = 'concept' AND 'RELATED_TO' = ANY(%(relations)s::text[])
    AND r.corpus_id = %(corpus)s AND r.concept_lo = w.id
UNION ALL
SELECT 'concept', r.concept_lo, r.weight, 'RELATED_TO', false FROM graph_api.concept_related_v1 r
WHERE w.type = 'concept' AND 'RELATED_TO' = ANY(%(relations)s::text[])
    AND r.corpus_id = %(corpus)s AND r.concept_hi = w.id
UNION ALL
SELECT 'entity', l.entity_id, l.score, CASE l.link_type WHEN 'mention' THEN 'MENTIONS' ELSE 'NAMES' END, true
FROM graph_api.chunk_entities_v1 l JOIN graph_api.entity_nodes_v1 n USING (entity_id)
WHERE w.type = 'chunk' AND l.corpus_id = %(corpus)s AND l.chunk_id = w.id AND l.link_type = ANY(%(links)s::text[])
    AND (%(all)s OR CASE l.link_type WHEN 'mention' THEN n.anchor_status ELSE n.name_status END = 'bridging')
UNION ALL
SELECT 'chunk', l.chunk_id, l.score, CASE l.link_type WHEN 'mention' THEN 'MENTIONS' ELSE 'NAMES' END, false
FROM graph_api.chunk_entities_v1 l
WHERE w.type = 'entity' AND l.corpus_id = %(corpus)s AND l.entity_id = w.id AND l.link_type = ANY(%(links)s::text[])
UNION ALL
SELECT 'entity', e.entity_hi, NULL::float8, 'CO_MENTIONED', true FROM graph_api.entity_comention_v1 e
WHERE w.type = 'entity' AND 'CO_MENTIONED' = ANY(%(relations)s::text[])
    AND e.corpus_id = %(corpus)s AND e.entity_lo = w.id
UNION ALL
SELECT 'entity', e.entity_lo, NULL::float8, 'CO_MENTIONED', false FROM graph_api.entity_comention_v1 e
WHERE w.type = 'entity' AND 'CO_MENTIONED' = ANY(%(relations)s::text[])
    AND e.corpus_id = %(corpus)s AND e.entity_hi = w.id
UNION ALL
SELECT 'community', m.community_id, NULL::float8, 'PART_OF', true FROM analytics_api.community_members_v1 m
WHERE w.type = 'concept' AND 'PART_OF' = ANY(%(relations)s::text[])
    AND m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.concept_id = w.id
UNION ALL
SELECT 'concept', m.concept_id, NULL::float8, 'PART_OF', false
FROM analytics_api.community_members_v1 m JOIN graph_api.concepts_v1 k USING (concept_id)
WHERE w.type = 'community' AND 'PART_OF' = ANY(%(relations)s::text[])
    AND m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id = w.id
UNION ALL
SELECT 'community', c.parent_id, NULL::float8, 'PART_OF', true FROM analytics_api.communities_v1 c
WHERE w.type = 'community' AND 'PART_OF' = ANY(%(relations)s::text[])
    AND c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.community_id = w.id AND c.parent_id IS NOT NULL
UNION ALL
SELECT 'community', c.community_id, NULL::float8, 'PART_OF', false FROM analytics_api.communities_v1 c
WHERE w.type = 'community' AND 'PART_OF' = ANY(%(relations)s::text[])
    AND c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.parent_id = w.id
UNION ALL
SELECT 'concept', e.concept_hi, e.weight, 'BRIDGES', true FROM analytics_api.supergraph_edges_v1 e
WHERE w.type = 'concept' AND 'BRIDGES' = ANY(%(relations)s::text[])
    AND e.corpus_id = %(corpus)s AND e.run_id = %(run)s AND e.concept_lo = w.id
UNION ALL
SELECT 'concept', e.concept_lo, e.weight, 'BRIDGES', false FROM analytics_api.supergraph_edges_v1 e
WHERE w.type = 'concept' AND 'BRIDGES' = ANY(%(relations)s::text[])
    AND e.corpus_id = %(corpus)s AND e.run_id = %(run)s AND e.concept_hi = w.id
UNION ALL
SELECT 'community', e.community_hi, e.weight, 'BRIDGES', true
FROM analytics_api.communities_v1 c JOIN analytics_api.community_edges_v1 e
    ON (e.run_id, e.level, e.community_lo) = (c.run_id, c.level, c.community_id)
WHERE w.type = 'community' AND 'BRIDGES' = ANY(%(relations)s::text[])
    AND c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.community_id = w.id
UNION ALL
SELECT 'community', e.community_lo, e.weight, 'BRIDGES', false
FROM analytics_api.communities_v1 c JOIN analytics_api.community_edges_v1 e
    ON (e.run_id, e.level, e.community_hi) = (c.run_id, c.level, c.community_id)
WHERE w.type = 'community' AND 'BRIDGES' = ANY(%(relations)s::text[])
    AND c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.community_id = w.id
"""
# `UNION` drops a row that an earlier one repeats, as a node reached twice expands twice into the same rows. `cut`
# says that the node walked from has more edges than `fanout`: the window counts them before the limit, over the rows
# that the sort reads anyway.
# ponytail: a second hop expands every node of the first, also those that `walk` then cuts, and each expansion sorts
# all of a node's edges; WP4.9 measures it, and a walk that spends the second hop on the room left arrives if it costs.
WALK = f"""
WITH RECURSIVE walk (type, id, depth, relation, weight, from_type, from_id, ahead, cut) AS (
    SELECT s.type, s.id, 0, NULL::text, NULL::float8, NULL::text, NULL::bigint, NULL::boolean, NULL::boolean
    FROM unnest(%(types)s::text[], %(ids)s::bigint[]) AS s (type, id)
    UNION
    SELECT n.type, n.id, w.depth + 1, n.relation, n.weight, w.type, w.id, n.ahead, n.around > %(fanout)s
    FROM walk w CROSS JOIN LATERAL (
        SELECT a.*, count(*) OVER () AS around FROM ({ARMS}) AS a (type, id, weight, relation, ahead)
        ORDER BY a.weight DESC NULLS LAST, a.type, a.id, a.relation
        LIMIT %(fanout)s
    ) n
    WHERE w.depth < %(hops)s
)
SELECT type, id, depth, relation, weight, from_type, from_id, ahead, cut FROM walk LIMIT %(rows)s
"""

# A chunk of a corpus once sealed, its document and section, its concepts and its entities (07 §6.1).
CHUNK = """
SELECT c.chunk_id, c.text, c.ordinal, c.char_start, c.char_end, c.retired_batch_seq IS NOT NULL AS retired,
       jsonb_build_object('document_id', d.document_id, 'external_id', d.external_id, 'title', d.title,
                          'source_uri', d.source_uri) AS document,
       CASE WHEN s.section_id IS NOT NULL THEN jsonb_build_object(
           'section_id', s.section_id, 'heading_path', s.heading_path,
           'text', CASE WHEN %(section)s THEN s.text END) END AS section,
       ARRAY(SELECT jsonb_build_object('node_ref', 'concept:' || m.concept_id, 'weight', m.weight)
             FROM graph_api.chunk_concepts_v1 m WHERE m.corpus_id = c.corpus_id AND m.chunk_id = c.chunk_id
             ORDER BY m.weight DESC, m.concept_id) AS concepts,
       ARRAY(SELECT jsonb_build_object('node_ref', 'entity:' || l.entity_id, 'label', e.canonical_form,
                                       'link_type', l.link_type, 'score', l.score)
             FROM graph_api.chunk_entities_v1 l JOIN entity_api.entities_v1 e USING (entity_id)
             WHERE l.corpus_id = c.corpus_id AND l.chunk_id = c.chunk_id
             ORDER BY l.link_type, l.score DESC NULLS LAST, l.entity_id) AS entities
FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d USING (document_id)
LEFT JOIN ingestion_api.sections_v1 s USING (section_id)
WHERE c.corpus_id = %(corpus)s AND c.chunk_id = %(chunk)s AND c.batch_seq IS NOT NULL
"""

# A corpus's newest sealed batch, its newest epoch and the batch that epoch has reached, its bound profiles, the
# configuration of its embedding profile (07 §6.1, §8), and its map: the served run and layout and which case holds,
# no succeeded run yet, no layout served yet, a served run, or one that analytics has pruned (07 §7.1).
STATUS = """
SELECT (SELECT max(batch_seq) FROM ingestion_api.batches_v1 WHERE corpus_id = %(corpus)s AND state = 'sealed')
           AS newest_batch_seq,
       e.epoch, e.through_batch_seq,
       (SELECT coalesce(jsonb_object_agg(kind, profile_id), '{}') FROM pipeline_api.corpus_profiles_v1
        WHERE corpus_id = %(corpus)s) AS profiles,
       (SELECT p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
        WHERE b.corpus_id = %(corpus)s AND b.kind = 'embedding') AS embedding,
       s.run_id, s.layout_profile AS layout,
       CASE WHEN s.run_id IS NOT NULL THEN
                CASE WHEN EXISTS (SELECT FROM analytics_api.communities_v1 c WHERE c.run_id = s.run_id)
                     THEN 'served' ELSE 'pruned' END
            WHEN EXISTS (SELECT FROM analytics_api.runs_v1 r WHERE r.corpus_id = %(corpus)s AND r.status = 'succeeded')
                THEN 'no_layout'
            ELSE 'no_run' END AS map_state
FROM (SELECT 1) AS one LEFT JOIN LATERAL (
    SELECT epoch, through_batch_seq FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s ORDER BY epoch DESC LIMIT 1
) e ON true LEFT JOIN navigation.served s ON s.corpus_id = %(corpus)s
"""

NodeStatus = Literal["active", "merged", "split", "dormant", "retired"]
BIGINT = 2**63 - 1  # the largest id
Ref = tuple[str, int]  # a node's type and id
Edge = tuple[Relation, Ref, Ref]  # relation, source, target


def unknown(refs: list[str], more: str = "") -> http.ApiError:
    """`not_found` for references that lead to nothing: the first in the message, for a reader, and each in `details`,
    for a caller (10 §7)."""
    return http.ApiError("not_found", f"no node {refs[0]} in the corpus{more}", {"refs": refs})


def parsed(ref: str) -> Ref:
    kind, _, number = ref.partition(":")
    if len(number) > 19 or int(number) > BIGINT:  # no id is larger (and `int` refuses 4,300 digits)
        raise unknown([ref])
    return kind, int(number)


def shown(conn: http.Conn, corpus: str, refs: list[Ref], run: uuid.UUID | None) -> dict[Ref, dict[str, Any]]:
    """The corpus's nodes `refs`, as `NODES` gives them under the served run `run`; `not_found` for those that are
    none."""
    ids = {kind: [number for t, number in refs if t == kind] for kind in ("chunk", "concept", "entity", "community")}
    named: dict[str, Any] = {"corpus": corpus, "run": run, "chunks": ids["chunk"], "concepts": ids["concept"]}
    named |= {"entities": ids["entity"], "communities": ids["community"]}
    found = {(row["type"], row["id"]): row for row in conn.execute(NODES, named)}
    if lost := [f"{kind}:{number}" for kind, number in refs if (kind, number) not in found]:
        raise unknown(lost)
    return found


def walk(
    rows: Sequence[dict[str, Any]], max_nodes: int, max_edges: int
) -> tuple[list[Ref], list[tuple[Edge, float | None]], bool]:
    """A walk's rows bounded: its first `max_nodes` nodes, nearest hop first, then by the heaviest edge that reached
    them; the first `max_edges` edges between them, each once, in the same order; and whether anything was cut, a
    node's neighbours by the walk's `fanout` among it."""
    best: dict[Ref, tuple[Any, ...]] = {}
    for row in rows:
        ref = (row["type"], row["id"])
        best[ref] = min(best.get(ref, LAST), order(row["depth"], row["weight"], ref))
    nodes = sorted(best, key=best.__getitem__)
    kept = set(nodes[:max_nodes])
    edges: dict[Edge, tuple[tuple[Any, ...], float | None]] = {}
    for row in rows:
        near, far = (row["from_type"], row["from_id"]), (row["type"], row["id"])
        if row["relation"] is not None and near in kept and far in kept:
            edge = (row["relation"], *((near, far) if row["ahead"] else (far, near)))
            key = order(row["depth"], row["weight"], edge[1], edge[2], edge[0])
            if key < edges.get(edge, (LAST, None))[0]:
                edges[edge] = (key, row["weight"])
    ordered = sorted(edges, key=lambda edge: edges[edge][0])
    cut = any(row["cut"] for row in rows) or len(nodes) > max_nodes or len(ordered) > max_edges
    return nodes[:max_nodes], [(edge, edges[edge][1]) for edge in ordered[:max_edges]], cut or len(rows) >= ROWS


LAST = (math.inf,)  # after every order


def order(depth: int, weight: float | None, *names: Any) -> tuple[Any, ...]:
    """The fixed order of 07 §7.4: nearest hop first, weight descending, nulls last, then the names."""
    return (depth, weight is None, -(weight or 0.0), *names)
