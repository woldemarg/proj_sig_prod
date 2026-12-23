"""The navigation API's named statements of the served run (07 §6.1, §7.1; PL-59, PL-80, PL-81): what a node's details
add to its row of `expand.NODES`, a node's children, a run's health report, and the map.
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

# A node's documents with a share of its current chunks' membership weights (a community: its concepts in run `run`),
# each with its heaviest chunk and the node's part of it; those before which less than `cover` is reached, `limit` rows.
DOCUMENTS = """
WITH topics AS (
    SELECT %(id)s::bigint AS concept_id WHERE %(type)s = 'concept'
    UNION ALL
    SELECT m.concept_id FROM analytics_api.community_members_v1 m
    WHERE %(type)s = 'community' AND m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id IN (
        SELECT %(id)s::bigint
        UNION ALL
        SELECT c.community_id FROM analytics_api.communities_v1 c
        WHERE c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.parent_id = %(id)s)
), weighed AS (
    SELECT c.document_id, c.chunk_id, sum(m.weight) AS weight
    FROM graph_api.chunk_concepts_v1 m JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
    WHERE m.corpus_id = %(corpus)s AND m.concept_id IN (SELECT concept_id FROM topics)
        AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
    GROUP BY c.document_id, c.chunk_id
), ranked AS (
    SELECT document_id, count(*) AS chunks, sum(weight) AS weight,
           (array_agg(chunk_id ORDER BY weight DESC, chunk_id))[1] AS chunk_id,
           sum(weight) / sum(sum(weight)) OVER () AS share,
           coalesce(sum(sum(weight)) OVER (ORDER BY sum(weight) DESC, document_id
                                           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0)
               / sum(sum(weight)) OVER () AS before,
           count(*) OVER () AS total,
           row_number() OVER (ORDER BY sum(weight) DESC, document_id) AS rank
    FROM weighed GROUP BY document_id HAVING sum(weight) > 0
), listed AS (
    SELECT * FROM ranked WHERE before < %(cover)s AND rank <= %(limit)s
), own AS MATERIALIZED (
    SELECT c.document_id, c.chunk_id FROM ingestion_api.chunks_v1 c
    WHERE c.corpus_id = %(corpus)s AND c.document_id IN (SELECT document_id FROM listed)
        AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
), whole AS (
    SELECT o.document_id, sum(m.weight) AS weight
    FROM own o JOIN graph_api.chunk_concepts_v1 m ON m.corpus_id = %(corpus)s AND m.chunk_id = o.chunk_id
    GROUP BY o.document_id
)
SELECT r.document_id, d.external_id, d.title, d.source_uri, r.chunks, r.share, r.chunk_id, r.total,
       least(r.weight / w.weight, 1) AS document_share  -- two sums of the same weights may differ in the last bit
FROM listed r JOIN whole w USING (document_id) JOIN ingestion_api.documents_v1 d USING (document_id)
ORDER BY r.rank
"""

# A run's health markers (05 §7.4), by layer and name.
HEALTH = """
SELECT layer, marker, value FROM analytics_api.health_reports_v1
WHERE corpus_id = %(corpus)s AND run_id = %(run)s ORDER BY layer, marker
"""

# The level a map request reads in the served layout (07 §6.1; PL-81): the top level, and the level of the parent it
# names, null for a node the layout does not hold.
LEVEL = """
SELECT (SELECT max(level) FROM navigation.layout_nodes
        WHERE corpus_id = %(corpus)s AND run_id = %(run)s AND layout_profile = %(layout)s) AS top,
       (SELECT level FROM navigation.layout_nodes
        WHERE corpus_id = %(corpus)s AND run_id = %(run)s AND layout_profile = %(layout)s AND node_ref = %(parent)s)
           AS parent
"""

# One level of the served layout, or the children of `parent` (07 §6.1; PL-81): the circles that meet the window
# `x0`, `y0`, `x1`, `y1`, largest first, then by reference; `limit` rows, none for a level the layout does not hold. A
# circle meets the window when its centre is no farther from it than its radius, measured by `<->` on the two gaps,
# which raises no underflow where the square of a tiny gap would. A concept the active growth run no longer
# holds is no node, as for `PART_OF` (`expand.ARMS`). `size` is a community's `memberships` in the served run and a
# concept's member count; `top_terms` the passport's terms in its order; `title` and `summary_state` the summary's;
# `entity_counts` the passport's entity profile by type, with three names for each of the three types that lead it, and
# `documents` the titles of its representative chunks' documents, three at most: a node's card without a model.
# `entity_counts_partial`: a community's counts are lower bounds under a `capped` profile; a concept's are whole.
# `OFFSET 0` keeps their lookup by chunk: joined freely, tables without statistics are read whole, once a node.
# ponytail: a level's circles are scanned for the window; a spatial index when a level holds too many.
MAP = """
SELECT n.node_ref, n.level, n.x, n.y, n.r, coalesce(c.memberships, k.member_count) AS size, s.title,
       coalesce(jsonb_path_query_array(p.top_terms, '$[*].term'), '[]') AS top_terms,
       coalesce(s.state, 'absent') AS summary_state,
       CASE WHEN p.entity_profile IS NOT NULL THEN coalesce((
           SELECT jsonb_object_agg(t.kind->>'label', jsonb_build_object(
               'entities', t.kind->'entities', 'density', t.kind->'density',
               'top', CASE WHEN t.i <= 3 THEN jsonb_path_query_array(t.kind->'top', '$[0 to 2].form') ELSE '[]' END))
           FROM jsonb_array_elements(p.entity_profile->'labels') WITH ORDINALITY AS t (kind, i)), '{}')
       END AS entity_counts,
       n.level > 0 AND coalesce((p.entity_profile->>'capped')::boolean, false) AS entity_counts_partial,
       ARRAY(
           SELECT d.title FROM jsonb_array_elements(p.medoid_chunks) WITH ORDINALITY AS m (chunk, i)
           CROSS JOIN LATERAL (
               SELECT document_id, title
               FROM ingestion_api.chunks_v1 h JOIN ingestion_api.documents_v1 USING (document_id)
               WHERE h.corpus_id = p.corpus_id AND h.chunk_id = (m.chunk->>'chunk_id')::bigint OFFSET 0
           ) d GROUP BY d.document_id, d.title ORDER BY min(m.i) LIMIT 3
       ) AS documents
FROM (
    SELECT l.*, split_part(l.node_ref, ':', 2)::bigint AS id FROM navigation.layout_nodes l
    WHERE l.corpus_id = %(corpus)s AND l.run_id = %(run)s AND l.layout_profile = %(layout)s AND l.level = %(level)s
        AND (%(parent)s::text IS NULL OR l.parent_ref = %(parent)s)
        AND point(greatest(%(x0)s - l.x, 0, l.x - %(x1)s), greatest(%(y0)s - l.y, 0, l.y - %(y1)s)) <-> point(0, 0)
            <= l.r
        AND (l.level > 0 OR EXISTS (
            SELECT FROM graph_api.concepts_v1 k
            WHERE k.corpus_id = l.corpus_id AND k.concept_id = split_part(l.node_ref, ':', 2)::bigint))
    ORDER BY l.r DESC, l.node_ref LIMIT %(limit)s
) n
LEFT JOIN graph_api.concepts_v1 k ON n.level = 0 AND k.corpus_id = n.corpus_id AND k.concept_id = n.id
LEFT JOIN analytics_api.communities_v1 c ON n.level > 0 AND c.run_id = n.run_id AND c.community_id = n.id
LEFT JOIN description_api.passports_v1 p ON p.corpus_id = n.corpus_id AND p.node_ref = n.node_ref
LEFT JOIN description_api.summaries_v1 s ON s.corpus_id = n.corpus_id AND s.node_ref = n.node_ref
ORDER BY n.r DESC, n.node_ref
"""

# `BRIDGES` between the map's nodes `ids` of `level` in the served run (07 §6.1, §7.4; PL-81): between concepts at
# level 0, between communities of the level above it; heaviest first, then by their ends; `limit` rows.
MAP_EDGES = """
SELECT concept_lo AS lo, concept_hi AS hi, weight FROM analytics_api.supergraph_edges_v1
WHERE %(level)s = 0 AND corpus_id = %(corpus)s AND run_id = %(run)s
    AND concept_lo = ANY(%(ids)s::bigint[]) AND concept_hi = ANY(%(ids)s::bigint[])
UNION ALL
SELECT community_lo, community_hi, weight FROM analytics_api.community_edges_v1
WHERE %(level)s > 0 AND corpus_id = %(corpus)s AND run_id = %(run)s AND level = %(level)s
    AND community_lo = ANY(%(ids)s::bigint[]) AND community_hi = ANY(%(ids)s::bigint[])
ORDER BY weight DESC, lo, hi LIMIT %(limit)s
"""

# The corpus's epochs below `below` (all when null), newest first (07 §6.1, PL-108): each with the batch it added and
# its run, of the runs on it the served one, else a running one, else the latest finished, ties by `run_id`.
EPOCHS = """
WITH page AS (
    SELECT * FROM graph_api.epochs_v1
    WHERE corpus_id = %(corpus)s AND (%(below)s::bigint IS NULL OR epoch < %(below)s)
    ORDER BY epoch DESC LIMIT %(limit)s
), chosen AS (  -- the corpus's runs read once for the whole page
    SELECT DISTINCT ON (r.based_on_epoch) r.based_on_epoch, r.run_id, r.status, r.finished_at,
           s.run_id IS NOT NULL AS served
    FROM analytics_api.runs_v1 r LEFT JOIN navigation.served s ON s.corpus_id = r.corpus_id AND s.run_id = r.run_id
    WHERE r.corpus_id = %(corpus)s AND r.based_on_epoch IN (SELECT epoch FROM page)
    ORDER BY r.based_on_epoch, s.run_id IS NULL, r.status <> 'running', r.finished_at DESC NULLS LAST, r.run_id
)
SELECT e.epoch, e.cause, e.published_at, e.through_batch_seq,
       b.batch_seq, b.sealed_at, b.chunks_added, b.chunks_retired, r.run_id, r.status, r.finished_at, r.served
FROM page e
LEFT JOIN ingestion_api.batches_v1 b
    ON e.cause = 'batch' AND b.corpus_id = e.corpus_id AND b.batch_seq = e.through_batch_seq
LEFT JOIN chosen r ON r.based_on_epoch = e.epoch
ORDER BY e.epoch DESC
"""

# The labels of the corpus's bound `extractor` profile, in its order; no row without one (07 §6.1, PL-108).
ENTITY_TYPES = """
SELECT b.profile_id, p.config -> 'labels' AS labels
FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p USING (profile_id)
WHERE b.corpus_id = %(corpus)s AND b.kind = 'extractor'
"""
