"""The navigation API's named statements over the read contracts (07 §6.1, §7.4; 10 §8), and the bounding of a walk.

`WALK` is the one expansion, for `/neighbors` and `/subgraph`: a recursive query with `UNION`, a depth limit and a row
limit (07 §7.4). Each relation has its arms, one per direction, guarded by the walked node's type and the relations
asked, so one fixed statement serves every set of relations. Each node walks its `fanout` heaviest edges, in the
fixed order of 07 §7.4: weight descending, nulls last, then the neighbour's type and id, then the relation (a chunk
and an entity can share a mention and a name). `walk` keeps the first `max_nodes` nodes and `max_edges` edges in the
same order, nearest hop first.
"""

import math
from collections.abc import Sequence
from typing import Any, Literal

Relation = Literal["ACTIVATES", "RELATED_TO", "MENTIONS", "NAMES", "CO_MENTIONED", "BRIDGES", "PART_OF"]
# Release v0's relations; `BRIDGES` and `PART_OF` arrive with Stage 9 (PL-59).
RELATIONS: tuple[Relation, ...] = ("ACTIVATES", "RELATED_TO", "MENTIONS", "NAMES", "CO_MENTIONED")
LINKS = {"MENTIONS": "mention", "NAMES": "name"}
ROWS = 100_000  # ponytail: a fixed cap on a walk's rows; past it the walk stops where it is and says `truncated`

# The newest epoch of a corpus, the basis of a read (10 §9), and its newest sealed batch, which the `ETag` names too.
BASIS = """
SELECT (SELECT max(epoch) FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s) AS epoch,
       (SELECT max(batch_seq) FROM ingestion_api.batches_v1 WHERE corpus_id = %(corpus)s AND state = 'sealed')
           AS batch_seq
"""

# Nodes of a corpus by type and id: what a graph answer and a node's details show of each. A chunk is a node once
# sealed; a community is none before Stage 9.
NODES = """
SELECT 'chunk' AS type, c.chunk_id AS id, CASE WHEN c.retired_batch_seq IS NULL THEN 'active' ELSE 'retired' END
       AS status, d.title AS label, NULL::bigint AS size, NULL::bigint AS redirect_to,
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
SELECT 'concept', concept_id, status, NULL, member_count, redirect_to,
       jsonb_build_object('members', member_count, 'created_batch_seq', created_batch_seq,
                          'updated_batch_seq', updated_batch_seq)
FROM graph_api.concepts_v1 WHERE corpus_id = %(corpus)s AND concept_id = ANY(%(concepts)s::bigint[])
UNION ALL
SELECT 'entity', e.entity_id, e.status, e.canonical_form, n.mention_degree, e.redirect_to,
       jsonb_build_object('mention_degree', n.mention_degree, 'name_degree', n.name_degree,
                          'anchor_status', n.anchor_status, 'name_status', n.name_status, 'specificity', n.specificity)
FROM entity_api.entities_v1 e LEFT JOIN graph_api.entity_nodes_v1 n USING (entity_id)
WHERE e.corpus_id = %(corpus)s AND e.entity_id = ANY(%(entities)s::bigint[])
"""

# The arms of each relation from a walked node `w`: the neighbour, the edge's weight, its relation, and whether `w` is
# the edge's source. `MENTIONS` and `NAMES` reach the entities that bridge in their layer unless `names` is `all`.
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
SELECT c.chunk_id, c.text, c.retired_batch_seq IS NOT NULL AS retired,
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

# A corpus's newest sealed batch, its newest epoch and the batch that epoch has reached, its bound profiles, and the
# configuration of its embedding profile (07 §6.1, §8).
STATUS = """
SELECT (SELECT max(batch_seq) FROM ingestion_api.batches_v1 WHERE corpus_id = %(corpus)s AND state = 'sealed')
           AS newest_batch_seq,
       e.epoch, e.through_batch_seq,
       (SELECT coalesce(jsonb_object_agg(kind, profile_id), '{}') FROM pipeline_api.corpus_profiles_v1
        WHERE corpus_id = %(corpus)s) AS profiles,
       (SELECT p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
        WHERE b.corpus_id = %(corpus)s AND b.kind = 'embedding') AS embedding
FROM (SELECT 1) AS one LEFT JOIN LATERAL (
    SELECT epoch, through_batch_seq FROM graph_api.epochs_v1 WHERE corpus_id = %(corpus)s ORDER BY epoch DESC LIMIT 1
) e ON true
"""

Ref = tuple[str, int]  # a node's type and id
Edge = tuple[Relation, Ref, Ref]  # relation, source, target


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
