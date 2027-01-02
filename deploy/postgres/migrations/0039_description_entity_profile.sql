-- What kinds of names a node holds and which are its own (06 §5, PL-135): a concept's entities with the number of its
-- chunks that mention each, and the profile counted from them, which the passports' read contract publishes. A passport
-- written before this migration, or under a profile without `entities.kept_per_node`, has null.
CREATE TABLE description.node_entities (
    corpus_id text NOT NULL,
    node_ref text NOT NULL CHECK (node_ref ~ '^concept:[1-9][0-9]*$'),  -- a community's are summed from its concepts'
    entity_id bigint NOT NULL,
    chunks integer NOT NULL CHECK (chunks > 0),
    PRIMARY KEY (corpus_id, node_ref, entity_id)
);

ALTER TABLE description.passports ADD COLUMN entity_profile jsonb;

CREATE OR REPLACE VIEW description_api.passports_v1 AS
SELECT node_ref, corpus_id, top_terms, top_entities, medoid_chunks, basis, passport_profile, updated_at, entity_profile
FROM description.passports;
