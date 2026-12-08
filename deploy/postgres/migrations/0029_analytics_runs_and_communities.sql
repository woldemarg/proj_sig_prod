-- Analytics runs, communities in two levels and their lineage (05 §5), and their read contracts (10 §8). The per-run
-- tables are plain and a run's write deletes the rows of runs it no longer keeps (PL-54); `runs`, `communities` and
-- `lineage` keep every row, so that a community id always resolves to its status and its successors. A per-run view
-- takes its corpus from the run.
CREATE TABLE analytics.runs (
    run_id uuid PRIMARY KEY,
    job_id uuid NOT NULL UNIQUE,
    corpus_id text NOT NULL,
    analytics_profile text NOT NULL,
    based_on_epoch bigint,  -- the newest epoch the export saw; none before it
    status text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed', 'superseded')),
    previous_run_id uuid REFERENCES analytics.runs,
    growth_run integer,
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    metrics jsonb NOT NULL DEFAULT '{}',
    CHECK (status IN ('running', 'failed') OR based_on_epoch IS NOT NULL)
);
-- a repeat on the same epoch and profile finds the run that succeeded (05 §5, §7.2 step 2)
CREATE UNIQUE INDEX runs_one_per_basis ON analytics.runs (corpus_id, based_on_epoch, analytics_profile)
    WHERE status = 'succeeded';

CREATE TABLE analytics.current_run (
    corpus_id text PRIMARY KEY,
    run_id uuid NOT NULL UNIQUE REFERENCES analytics.runs
);

CREATE TABLE analytics.supergraph_edges (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    concept_lo bigint NOT NULL,
    concept_hi bigint NOT NULL,
    weight float8 NOT NULL CHECK (weight > 0),  -- a pair of positive combined weight (PL-54)
    w_semantic float8 NOT NULL,
    w_entity float8 NOT NULL,
    PRIMARY KEY (run_id, concept_lo, concept_hi),
    CHECK (concept_lo < concept_hi)
);

CREATE TABLE analytics.communities (
    community_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corpus_id text NOT NULL,
    level integer NOT NULL CHECK (level >= 1),  -- concepts are level 0; two levels, which the tables do not limit (A-5)
    status text NOT NULL CHECK (status IN ('active', 'merged', 'split', 'retired')),
    born_run uuid NOT NULL REFERENCES analytics.runs,
    last_run uuid NOT NULL REFERENCES analytics.runs
);

CREATE TABLE analytics.run_communities (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    community_id bigint NOT NULL REFERENCES analytics.communities,
    level integer NOT NULL CHECK (level >= 1),  -- its identity's, for a run's reads by level
    parent_id bigint REFERENCES analytics.communities,  -- level 1 only
    size integer NOT NULL CHECK (size > 0),  -- concepts
    memberships bigint NOT NULL CHECK (memberships >= 0),  -- the sum of its concepts' member counts (PL-52)
    PRIMARY KEY (run_id, community_id)
);

CREATE TABLE analytics.community_members (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    concept_id bigint NOT NULL,
    community_id bigint NOT NULL REFERENCES analytics.communities,  -- level 1
    PRIMARY KEY (run_id, concept_id)
);

CREATE TABLE analytics.community_edges (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    level integer NOT NULL CHECK (level >= 1),
    community_lo bigint NOT NULL,
    community_hi bigint NOT NULL,
    weight float8 NOT NULL,  -- the sum of supergraph weights across the cut
    PRIMARY KEY (run_id, level, community_lo, community_hi),
    CHECK (community_lo < community_hi)
);

CREATE TABLE analytics.lineage (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    ordinal integer NOT NULL,
    level integer NOT NULL CHECK (level >= 1),
    event text NOT NULL CHECK (event IN
        ('continuation', 'birth', 'expansion', 'contraction', 'merge', 'split', 'death')),
    from_ids bigint[] NOT NULL,
    to_ids bigint[] NOT NULL,
    jaccard float8,
    PRIMARY KEY (run_id, ordinal)
);

CREATE TABLE analytics.health_reports (
    run_id uuid NOT NULL REFERENCES analytics.runs,
    layer text NOT NULL CHECK (layer IN ('latent', 'structural', 'supergraph')),
    marker text NOT NULL,
    value float8,
    PRIMARY KEY (run_id, layer, marker)
);

CREATE VIEW analytics_api.runs_v1 AS
SELECT r.run_id, r.corpus_id, r.based_on_epoch, r.status, c.run_id IS NOT NULL AS current, r.analytics_profile,
       r.metrics, r.finished_at
FROM analytics.runs r LEFT JOIN analytics.current_run c ON c.run_id = r.run_id;

-- one row per kept run, and one without a run for a community whose runs are all pruned (10 §8 rule 5)
CREATE VIEW analytics_api.communities_v1 AS
SELECT rc.run_id, c.community_id, c.corpus_id, c.level, rc.parent_id, rc.size, rc.memberships, c.status, c.born_run,
       c.last_run
FROM analytics.communities c LEFT JOIN analytics.run_communities rc ON rc.community_id = c.community_id;

CREATE VIEW analytics_api.community_members_v1 AS
SELECT m.run_id, m.concept_id, r.corpus_id, m.community_id
FROM analytics.community_members m JOIN analytics.runs r USING (run_id);

CREATE VIEW analytics_api.community_edges_v1 AS
SELECT e.run_id, e.level, e.community_lo, e.community_hi, r.corpus_id, e.weight
FROM analytics.community_edges e JOIN analytics.runs r USING (run_id);

CREATE VIEW analytics_api.supergraph_edges_v1 AS
SELECT e.run_id, e.concept_lo, e.concept_hi, r.corpus_id, e.weight, e.w_semantic, e.w_entity
FROM analytics.supergraph_edges e JOIN analytics.runs r USING (run_id);

CREATE VIEW analytics_api.lineage_v1 AS
SELECT l.run_id, l.ordinal, r.corpus_id, l.level, l.event, l.from_ids, l.to_ids, l.jaccard
FROM analytics.lineage l JOIN analytics.runs r USING (run_id);

CREATE VIEW analytics_api.health_reports_v1 AS
SELECT h.run_id, h.layer, h.marker, r.corpus_id, h.value
FROM analytics.health_reports h JOIN analytics.runs r USING (run_id);
