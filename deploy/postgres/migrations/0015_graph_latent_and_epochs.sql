-- The latent layer and its publication (04 §5) and their read contracts (10 §8). `chunk_concepts` grows with a corpus:
-- it is list-partitioned by `corpus_id`, which its key includes, with one default partition until Stage 5 (11 §5.1,
-- plan decision 9). A concept's row in the engine is its `run_ordinal`. `concept_redirects` arrives with its first
-- reader (Stage 6; empty until consolidation), the structural layer with Stage 3.
CREATE TABLE graph.growth_runs (
    growth_run integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corpus_id text NOT NULL,
    growth_profile text NOT NULL,
    embedding_profile text NOT NULL,
    state text NOT NULL CHECK (state IN ('building', 'active', 'retired')),
    applied_batch_seq bigint NOT NULL DEFAULT 0 CHECK (applied_batch_seq >= 0),  -- 0: none yet (`batch_seq` from 1)
    state_version bigint NOT NULL DEFAULT 0 CHECK (state_version >= 0),
    campaign_id uuid UNIQUE
);
CREATE UNIQUE INDEX growth_runs_one_active ON graph.growth_runs (corpus_id) WHERE state = 'active';

CREATE TABLE graph.concepts (
    concept_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corpus_id text NOT NULL,
    growth_run integer NOT NULL REFERENCES graph.growth_runs,
    run_ordinal integer NOT NULL CHECK (run_ordinal >= 0),
    centroid public.vector NOT NULL,
    member_count bigint NOT NULL CHECK (member_count >= 0),  -- memberships, not chunks
    created_batch_seq bigint NOT NULL,
    updated_batch_seq bigint NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'dormant', 'merged', 'split')),
    redirect_to bigint REFERENCES graph.concepts,
    weights_centroid public.vector,
    UNIQUE (growth_run, run_ordinal)
);

-- `activation` and `weight` keep the engine's double values: the weight refresh (04 §7.2 step 9) reads them back.
CREATE TABLE graph.chunk_concepts (
    corpus_id text NOT NULL,
    chunk_id bigint NOT NULL,
    concept_id bigint NOT NULL REFERENCES graph.concepts,
    activation double precision NOT NULL,
    weight double precision NOT NULL,
    assigned_batch_seq bigint NOT NULL,
    PRIMARY KEY (corpus_id, chunk_id, concept_id)
) PARTITION BY LIST (corpus_id);
CREATE TABLE graph.chunk_concepts_default PARTITION OF graph.chunk_concepts DEFAULT;
-- the memberships of a concept: the weight refresh (04 §7.2 step 9) and readers
CREATE INDEX chunk_concepts_by_concept ON graph.chunk_concepts (corpus_id, concept_id);

CREATE TABLE graph.concept_related (
    concept_lo bigint NOT NULL REFERENCES graph.concepts,
    concept_hi bigint NOT NULL REFERENCES graph.concepts,
    weight double precision NOT NULL,
    PRIMARY KEY (concept_lo, concept_hi),
    CHECK (concept_lo < concept_hi)
);

-- `statistics`: the engine's batch statistics, the durations and the numeric library's settings (plan decision 7);
-- `result`: the job's result, so that a repeated completion is identical (plan decision 4).
CREATE TABLE graph.growth_log (
    idempotency_key text PRIMARY KEY,
    growth_run integer NOT NULL REFERENCES graph.growth_runs,
    batch_seq bigint,  -- null for a consolidation
    threshold double precision,  -- the assignment threshold; null at a cold start
    statistics jsonb NOT NULL CHECK (jsonb_typeof(statistics) = 'object'),
    result jsonb NOT NULL,
    logged_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (growth_run, batch_seq)  -- a run applies a batch once
);

CREATE TABLE graph.pending_changes (
    corpus_id text NOT NULL,
    batch_seq bigint NOT NULL,
    node_ref text NOT NULL,
    change text NOT NULL CHECK (change IN ('created', 'members_changed', 'merged', 'split', 'status_changed')),
    PRIMARY KEY (corpus_id, batch_seq, node_ref)
);

CREATE TABLE graph.epochs (
    corpus_id text NOT NULL,
    epoch bigint NOT NULL CHECK (epoch >= 1),
    cause text NOT NULL CHECK (cause IN ('batch', 'consolidation', 'rebuild', 'reresolve', 'threshold_sweep')),
    through_batch_seq bigint NOT NULL CHECK (through_batch_seq >= 0),
    through_change_seq bigint,
    growth_run integer NOT NULL REFERENCES graph.growth_runs,
    structural_profile text,
    published_at timestamptz NOT NULL DEFAULT now(),
    counts jsonb NOT NULL CHECK (jsonb_typeof(counts) = 'object'),
    thresholds jsonb NOT NULL CHECK (jsonb_typeof(thresholds) = 'object'),
    PRIMARY KEY (corpus_id, epoch)
);
-- one epoch per batch (04 §7.5); the key of another cause arrives with its first job
CREATE UNIQUE INDEX epochs_one_per_batch ON graph.epochs (corpus_id, through_batch_seq) WHERE cause = 'batch';

CREATE TABLE graph.epoch_changes (
    corpus_id text NOT NULL,
    epoch bigint NOT NULL,
    node_ref text NOT NULL,
    change text NOT NULL CHECK (change IN ('created', 'members_changed', 'merged', 'split', 'status_changed')),
    PRIMARY KEY (corpus_id, epoch, node_ref),
    FOREIGN KEY (corpus_id, epoch) REFERENCES graph.epochs
);

CREATE VIEW graph_api.concepts_v1 AS
SELECT c.concept_id, c.corpus_id, c.centroid, c.member_count, c.status, c.redirect_to, c.created_batch_seq,
       c.updated_batch_seq
FROM graph.concepts c JOIN graph.growth_runs r ON r.growth_run = c.growth_run AND r.state = 'active';

CREATE VIEW graph_api.chunk_concepts_v1 AS
SELECT m.chunk_id, m.concept_id, m.corpus_id, m.weight, m.activation, m.assigned_batch_seq
FROM graph.chunk_concepts m JOIN graph_api.concepts_v1 c USING (concept_id);

CREATE VIEW graph_api.concept_related_v1 AS
SELECT e.concept_lo, e.concept_hi, c.corpus_id, e.weight
FROM graph.concept_related e JOIN graph_api.concepts_v1 c ON c.concept_id = e.concept_lo;

CREATE VIEW graph_api.epochs_v1 AS
SELECT epoch, corpus_id, cause, through_batch_seq, growth_run, structural_profile, published_at, counts, thresholds
FROM graph.epochs;

CREATE VIEW graph_api.epoch_changes_v1 AS
SELECT corpus_id, epoch, node_ref, change
FROM graph.epoch_changes;
