-- The coordinator's tables (09 §9). Other services write them only through the functions of 0004.

CREATE TABLE pipeline.corpora (
    corpus_id text PRIMARY KEY CHECK (corpus_id ~ '^[a-z][a-z0-9-]{0,39}$'),
    title text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- An alias and a corpus id share one namespace (10 §2); the operations API refuses a clash.
CREATE TABLE pipeline.corpus_aliases (
    alias text PRIMARY KEY CHECK (alias ~ '^[a-z][a-z0-9-]{0,39}$'),
    corpus_id text NOT NULL REFERENCES pipeline.corpora,
    switched_at timestamptz NOT NULL DEFAULT now(),
    switched_by text NOT NULL
);

CREATE TABLE pipeline.profiles (
    profile_id text PRIMARY KEY CHECK (profile_id ~
        '^(chunking|embedding|extractor|resolution|growth|structural|analytics|passport|summary|layout):[a-z0-9][a-z0-9_-]{0,39}@[0-9a-f]{12}$'),
    kind text NOT NULL,
    name text NOT NULL,
    config jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    registered_by text NOT NULL,
    CHECK (starts_with(profile_id, kind || ':' || name || '@'))
);

CREATE TABLE pipeline.corpus_profiles (
    corpus_id text REFERENCES pipeline.corpora,
    kind text,
    profile_id text NOT NULL REFERENCES pipeline.profiles,
    bound_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (corpus_id, kind),
    CHECK (starts_with(profile_id, kind || ':'))
);

-- Per job type (09 §4, §6.3). The two concurrency limits are not enforced before a job type needs them.
CREATE TABLE pipeline.job_type_config (
    job_type text PRIMARY KEY,
    max_attempts integer NOT NULL CHECK (max_attempts >= 1),
    backoff_base interval NOT NULL,
    backoff_cap interval NOT NULL,
    lease interval NOT NULL,
    max_running integer CHECK (max_running >= 1),
    max_running_per_corpus integer CHECK (max_running_per_corpus >= 1)
);

-- The start-up values of 09 §4; graph.grow_latent's lease is twice its first batch, measured in the image
-- (docs/reports/stage0-parity-spike.md). A deployment changes the rows, not this file.
INSERT INTO pipeline.job_type_config (job_type, max_attempts, backoff_base, backoff_cap, lease)
SELECT job_type, 3, interval '5 seconds', interval '5 minutes',
       CASE job_type WHEN 'graph.grow_latent' THEN interval '180 seconds' ELSE interval '60 seconds' END
FROM unnest(ARRAY[
    'ingestion.process_document', 'ingestion.copy_documents', 'entity.extract', 'entity.resolve', 'entity.consolidate',
    'graph.grow_latent', 'graph.build_structural', 'graph.consolidate_concepts', 'graph.publish_epoch',
    'analytics.detect_communities', 'description.refresh_concepts', 'description.refresh_communities',
    'description.prewarm', 'navigation.build_layout'
]) AS job_type;

-- The fields of the job contract (10 §5); enqueue_seq breaks ties of sequence on one key (09 §3.1).
CREATE TABLE pipeline.jobs (
    job_id uuid PRIMARY KEY,
    job_type text NOT NULL REFERENCES pipeline.job_type_config,
    corpus_id text NOT NULL REFERENCES pipeline.corpora,
    scope jsonb NOT NULL,
    profile_id text NOT NULL REFERENCES pipeline.profiles,
    idempotency_key text NOT NULL UNIQUE,
    ordering_key text,
    sequence bigint,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'dead', 'cancelled')),
    attempt integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL,
    available_at timestamptz NOT NULL,
    lease_owner text,
    lease_expires_at timestamptz,
    input jsonb NOT NULL,
    result jsonb,
    error jsonb,
    correlation_id uuid NOT NULL,
    causation_id uuid NOT NULL,
    traceparent text,
    campaign_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    enqueue_seq bigint GENERATED ALWAYS AS IDENTITY,
    CHECK (ordering_key IS NULL OR sequence IS NOT NULL)
);
CREATE INDEX ON pipeline.jobs (status, available_at);
CREATE INDEX ON pipeline.jobs (ordering_key, sequence, enqueue_seq);
CREATE INDEX ON pipeline.jobs (corpus_id, job_type);

-- The envelope of 10 §6.1 and, internal, the producing job.
CREATE TABLE pipeline.events (
    corpus_id text NOT NULL REFERENCES pipeline.corpora,
    event_seq bigint NOT NULL,
    event_id uuid NOT NULL UNIQUE,
    event_type text NOT NULL,
    occurred_at timestamptz NOT NULL,
    producer text NOT NULL,
    subject text NOT NULL,
    correlation_id uuid NOT NULL,
    causation_id uuid NOT NULL,
    traceparent text,
    payload jsonb NOT NULL,
    job_id uuid,
    campaign_id uuid,
    PRIMARY KEY (corpus_id, event_seq)
);
CREATE INDEX ON pipeline.events (corpus_id, event_type, subject);

CREATE TABLE pipeline.consumer_cursors (
    consumer text,
    corpus_id text REFERENCES pipeline.corpora,
    event_seq bigint NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer, corpus_id)
);

-- Campaigns arrive with Stage 3, which constrains their kinds and states.
CREATE TABLE pipeline.campaigns (
    campaign_id uuid PRIMARY KEY,
    corpus_id text NOT NULL REFERENCES pipeline.corpora,
    kind text NOT NULL,
    from_profile text REFERENCES pipeline.profiles,
    to_profile text REFERENCES pipeline.profiles,
    status text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    jobs_succeeded integer NOT NULL DEFAULT 0,
    jobs_dead integer NOT NULL DEFAULT 0,
    paused_job_types text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE pipeline.timers (
    corpus_id text REFERENCES pipeline.corpora,
    job_type text REFERENCES pipeline.job_type_config,
    schedule text NOT NULL,
    last_fired_at timestamptz,
    PRIMARY KEY (corpus_id, job_type)
);

CREATE TABLE pipeline.audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operator text NOT NULL,
    action text NOT NULL,
    target text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    correlation_id uuid NOT NULL
);
