"""The navigation API's named statements of the served run (07 §6.1, §7.1; PL-59, PL-80): what a node's details add
to its row of `expand.NODES`, a node's children, and a run's health report.
"""

# A node's circle in the served layout, null for a node the layout does not hold, and its passport and summary as the
# description service publishes them, null without one (07 §6.1).
DETAIL = """
SELECT (SELECT jsonb_build_object('level', n.level, 'x', n.x, 'y', n.y, 'r', n.r) FROM navigation.layout_nodes n
        WHERE n.corpus_id = %(corpus)s AND n.run_id = %(run)s AND n.layout_profile = %(layout)s
            AND n.node_ref = %(ref)s) AS position,
       (SELECT to_jsonb(p) - 'node_ref' - 'corpus_id' FROM description_api.passports_v1 p
        WHERE p.corpus_id = %(corpus)s AND p.node_ref = %(ref)s) AS passport,
       (SELECT to_jsonb(s) - 'node_ref' - 'corpus_id' FROM description_api.summaries_v1 s
        WHERE s.corpus_id = %(corpus)s AND s.node_ref = %(ref)s) AS summary
"""

# A node's children, heaviest first, then by type and id: a level-2 community's level-1 communities and a level-1
# community's concepts in the served run `run`, by `memberships` and by member count; a concept's chunks by the weight
# of their membership; an entity's chunks by their best link's score, nulls last (07 §6.1; PL-80). A concept the
# active growth run no longer holds is no node and no child, as for `PART_OF` (`expand.ARMS`). A page is `limit`
# rows from `offset`. ponytail: an offset pages through a node's children sorted again for each page; a key cursor when
# a node has too many to sort.
CHILDREN = """
SELECT type, id, status, label, size FROM (
    SELECT 'community' AS type, c.community_id AS id, 'active' AS status, NULL AS label, c.memberships AS size,
           c.memberships::float8 AS weight
    FROM analytics_api.communities_v1 c
    WHERE %(type)s = 'community' AND c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.parent_id = %(id)s
    UNION ALL
    SELECT 'concept', k.concept_id, k.status, NULL, k.member_count, k.member_count
    FROM analytics_api.community_members_v1 m JOIN graph_api.concepts_v1 k USING (concept_id)
    WHERE %(type)s = 'community' AND m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id = %(id)s
    UNION ALL
    SELECT 'chunk', m.chunk_id, CASE WHEN c.retired_batch_seq IS NULL THEN 'active' ELSE 'retired' END, d.title,
           NULL, m.weight
    FROM graph_api.chunk_concepts_v1 m JOIN ingestion_api.chunks_v1 c USING (chunk_id)
    JOIN ingestion_api.documents_v1 d USING (document_id)
    WHERE %(type)s = 'concept' AND m.corpus_id = %(corpus)s AND m.concept_id = %(id)s
    UNION ALL
    SELECT 'chunk', l.chunk_id, CASE WHEN c.retired_batch_seq IS NULL THEN 'active' ELSE 'retired' END, d.title,
           NULL, max(l.score)
    FROM graph_api.chunk_entities_v1 l JOIN ingestion_api.chunks_v1 c USING (chunk_id)
    JOIN ingestion_api.documents_v1 d USING (document_id)
    WHERE %(type)s = 'entity' AND l.corpus_id = %(corpus)s AND l.entity_id = %(id)s
    GROUP BY l.chunk_id, c.retired_batch_seq, d.title
) n
ORDER BY weight DESC NULLS LAST, type, id LIMIT %(limit)s OFFSET %(offset)s
"""

# A run's health markers (05 §7.4), by layer and name.
HEALTH = """
SELECT layer, marker, value FROM analytics_api.health_reports_v1
WHERE corpus_id = %(corpus)s AND run_id = %(run)s ORDER BY layer, marker
"""
