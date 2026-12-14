-- The redirects of merged and split concepts (04 §5) and their read contract (10 §8), with their first reader,
-- analytics (IM-37, PL-52). Nothing writes one before consolidation (Stage 5). A redirect goes with its concepts, so
-- that the reset of a growth run being built deletes them as before.
CREATE TABLE graph.concept_redirects (
    from_concept_id bigint NOT NULL REFERENCES graph.concepts ON DELETE CASCADE,
    to_concept_id bigint NOT NULL REFERENCES graph.concepts ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('merge', 'split')),
    epoch bigint NOT NULL,
    PRIMARY KEY (from_concept_id, to_concept_id),
    CHECK (from_concept_id <> to_concept_id)
);
CREATE INDEX concept_redirects_to ON graph.concept_redirects (to_concept_id);

CREATE VIEW graph_api.concept_redirects_v1 AS
SELECT r.from_concept_id, r.to_concept_id, c.corpus_id, r.kind, r.epoch
FROM graph.concept_redirects r JOIN graph_api.concepts_v1 c ON c.concept_id = r.from_concept_id;
