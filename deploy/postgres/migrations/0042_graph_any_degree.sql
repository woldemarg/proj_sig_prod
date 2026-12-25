-- An entity's chunks by either link (04 §5; PL-164). A chunk linked by both counts once, so the number does not follow
-- from the two degrees; a facet by entity under both links divides by it. The view comes before the count: a reader of
-- the view that arrives while the count runs holds the view and waits for the table.
ALTER TABLE graph.entity_nodes ADD COLUMN any_degree integer NOT NULL DEFAULT 0 CHECK (any_degree >= 0);

CREATE OR REPLACE VIEW graph_api.entity_nodes_v1 AS
SELECT n.entity_id, n.corpus_id, n.mention_degree, n.name_degree, n.anchor_status, n.name_status,
       ln(1 + s.current_chunks::double precision / nullif(n.mention_degree, 0)) AS specificity, n.any_degree
FROM graph.entity_nodes n JOIN graph.structural_state s USING (corpus_id);

-- For the corpora already built.
UPDATE graph.entity_nodes n SET any_degree = held.chunks
FROM (SELECT corpus_id, entity_id, count(DISTINCT chunk_id) AS chunks FROM graph.chunk_entities GROUP BY 1, 2) held
WHERE (n.corpus_id, n.entity_id) = (held.corpus_id, held.entity_id);
