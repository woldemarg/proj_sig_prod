-- The coordinator's read contracts (09 §3.3, 10 §8).

CREATE VIEW pipeline_api.corpora_v1 AS
SELECT c.corpus_id, c.title, c.status,
       ARRAY(SELECT a.alias FROM pipeline.corpus_aliases a WHERE a.corpus_id = c.corpus_id ORDER BY a.alias) AS aliases,
       c.created_at
FROM pipeline.corpora c;

CREATE VIEW pipeline_api.profiles_v1 AS
SELECT profile_id, kind, name, config, created_at
FROM pipeline.profiles;

CREATE VIEW pipeline_api.corpus_profiles_v1 AS
SELECT corpus_id, kind, profile_id, bound_at
FROM pipeline.corpus_profiles;

CREATE VIEW pipeline_api.jobs_v1 AS
SELECT job_id, corpus_id, job_type, scope, profile_id, ordering_key, sequence, status, attempt, max_attempts,
       available_at, input, result, error, campaign_id, correlation_id, created_at, started_at, finished_at
FROM pipeline.jobs;

-- Every batch of ingestion's contract with the jobs whose scope is that batch (09 §9); a batch with no job yet has
-- one row of nulls.
CREATE VIEW pipeline_api.batch_progress_v1 AS
SELECT b.corpus_id, b.batch_seq, j.job_type, j.job_id, j.status, j.attempt, j.profile_id, j.started_at, j.finished_at
FROM ingestion_api.batches_v1 b
LEFT JOIN pipeline.jobs j
    ON j.corpus_id = b.corpus_id AND j.scope->>'kind' = 'batch' AND j.scope->>'id' = b.batch_seq::text;

CREATE VIEW pipeline_api.events_v1 AS
SELECT corpus_id, event_seq, event_id, event_type, occurred_at, producer, subject, correlation_id, causation_id,
       payload
FROM pipeline.events;
