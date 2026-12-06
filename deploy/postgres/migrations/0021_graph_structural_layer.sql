-- The structural and name layers (04 §5, §7.3; PL-24) and their read contracts (10 §8). `chunk_entities` grows with
-- a corpus: it is list-partitioned by `corpus_id`, with one default partition until Stage 5 (11 §5.1). A degree
-- counts an entity's `chunk_entities` rows of its link type; a status follows the degree and the cap of section 7.3.
-- The log row under a job's idempotency key marks an applied build, since the change offset cannot (PL-24).
CREATE TABLE graph.entity_nodes (
    entity_id bigint PRIMARY KEY,
    corpus_id text NOT NULL,
    mention_degree integer NOT NULL DEFAULT 0 CHECK (mention_degree >= 0),
    name_degree integer NOT NULL DEFAULT 0 CHECK (name_degree >= 0),
    anchor_status text NOT NULL CHECK (anchor_status IN ('singleton', 'bridging', 'hub')),
    name_status text NOT NULL CHECK (name_status IN ('singleton', 'bridging', 'hub')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged'))  -- `merged` from Stage 5 (PL-27)
);
CREATE INDEX entity_nodes_by_corpus ON graph.entity_nodes (corpus_id);

CREATE TABLE graph.chunk_entities (
    corpus_id text NOT NULL,
    chunk_id bigint NOT NULL,
    entity_id bigint NOT NULL,
    link_type text NOT NULL CHECK (link_type IN ('mention', 'name')),
    label text,
    score double precision,
    PRIMARY KEY (corpus_id, chunk_id, entity_id, link_type)
) PARTITION BY LIST (corpus_id);
CREATE TABLE graph.chunk_entities_default PARTITION OF graph.chunk_entities DEFAULT;
CREATE INDEX chunk_entities_by_entity ON graph.chunk_entities (corpus_id, entity_id, link_type);

CREATE TABLE graph.entity_comention (
    corpus_id text NOT NULL,
    entity_lo bigint NOT NULL,
    entity_hi bigint NOT NULL,
    PRIMARY KEY (corpus_id, entity_lo, entity_hi),
    CHECK (entity_lo < entity_hi)
);
CREATE INDEX entity_comention_by_hi ON graph.entity_comention (corpus_id, entity_hi);

CREATE TABLE graph.structural_state (
    corpus_id text PRIMARY KEY,
    structural_profile text NOT NULL,
    applied_change_seq bigint NOT NULL DEFAULT 0 CHECK (applied_change_seq >= 0),
    applied_batch_seq bigint NOT NULL DEFAULT 0 CHECK (applied_batch_seq >= 0),  -- 0: none yet
    max_degree integer NOT NULL CHECK (max_degree >= 1),
    link_degree integer NOT NULL CHECK (link_degree >= 1),
    bridge_degree integer NOT NULL CHECK (bridge_degree >= 1),
    current_chunks bigint NOT NULL DEFAULT 0 CHECK (current_chunks >= 0)
);

CREATE TABLE graph.structural_log (
    idempotency_key text PRIMARY KEY,
    corpus_id text NOT NULL,
    cause text NOT NULL CHECK (cause IN ('batch', 'consolidation', 'threshold_sweep', 'reresolve')),
    batch_seq bigint,  -- null for a cause other than `batch`
    through_change_seq bigint NOT NULL CHECK (through_change_seq >= 0),
    counts jsonb NOT NULL CHECK (jsonb_typeof(counts) = 'object'),  -- an epoch's structural `counts`; a repeat's result
    logged_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((cause = 'batch') = (batch_seq IS NOT NULL))
);
CREATE UNIQUE INDEX structural_log_one_per_batch ON graph.structural_log (corpus_id, batch_seq)
    WHERE batch_seq IS NOT NULL;

CREATE VIEW graph_api.entity_nodes_v1 AS
SELECT n.entity_id, n.corpus_id, n.mention_degree, n.name_degree, n.anchor_status, n.name_status,
       ln(1 + s.current_chunks::double precision / nullif(n.mention_degree, 0)) AS specificity
FROM graph.entity_nodes n JOIN graph.structural_state s USING (corpus_id);

CREATE VIEW graph_api.chunk_entities_v1 AS
SELECT chunk_id, entity_id, link_type, corpus_id, score
FROM graph.chunk_entities;

CREATE VIEW graph_api.entity_comention_v1 AS
SELECT entity_lo, entity_hi, corpus_id
FROM graph.entity_comention;
