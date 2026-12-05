-- The callers of 09 §3.1 (IM-18): the coordinator enqueues, retries and reclaims; ingestion enqueues and retries its
-- document jobs; every other function stays executable by every service role.
REVOKE EXECUTE ON FUNCTION pipeline.enqueue_job(jsonb), pipeline.retry_job(uuid)
    FROM entity, graph, analytics, description, navigation;
REVOKE EXECUTE ON FUNCTION pipeline.reclaim_expired_leases()
    FROM ingestion, entity, graph, analytics, description, navigation;

-- An error object has a message, and the job's correlation id when its caller gave none (10 §7; IM-19): the operations
-- API reads a job's error as the error model, and pipeline.job.dead.v1 carries it. Otherwise as in 0004.
CREATE OR REPLACE FUNCTION pipeline.fail_job(job_id uuid, worker_id text, error jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    job pipeline.jobs;
    config pipeline.job_type_config;
BEGIN
    IF (jsonb_typeof(fail_job.error->'retryable') = 'boolean'
        AND jsonb_typeof(fail_job.error->'code') = 'string'
        AND jsonb_typeof(fail_job.error->'message') = 'string') IS NOT TRUE THEN
        RAISE EXCEPTION 'invalid error object' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT * INTO job FROM pipeline.jobs j WHERE j.job_id = fail_job.job_id FOR UPDATE;
    IF job.status IS DISTINCT FROM 'running' OR job.lease_owner IS DISTINCT FROM fail_job.worker_id THEN
        RAISE EXCEPTION 'job % is not leased to %', fail_job.job_id, fail_job.worker_id
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    fail_job.error := jsonb_build_object('correlation_id', job.correlation_id) || fail_job.error;
    SELECT * INTO config FROM pipeline.job_type_config c WHERE c.job_type = job.job_type;
    IF (fail_job.error->>'retryable')::boolean AND job.attempt < job.max_attempts THEN
        UPDATE pipeline.jobs j
        SET status = 'queued', error = fail_job.error, lease_owner = NULL, lease_expires_at = NULL,
            available_at = now() + least(config.backoff_cap, config.backoff_base * 2 ^ least(job.attempt - 1, 30))
                                   * (0.5 + random() / 2)  -- jitter: between half and all of the delay
        WHERE j.job_id = fail_job.job_id;
        RETURN 'queued';
    END IF;
    UPDATE pipeline.jobs j SET status = 'dead', error = fail_job.error, finished_at = now(), lease_expires_at = NULL
    WHERE j.job_id = fail_job.job_id;
    PERFORM pipeline.publish_event(jsonb_build_object(
        'event_id', gen_random_uuid(), 'event_type', 'pipeline.job.dead.v1', 'occurred_at', now(),
        'producer', 'coordinator', 'corpus_id', job.corpus_id, 'subject', 'job:' || job.job_id,
        'correlation_id', job.correlation_id, 'causation_id', job.job_id,
        'payload', jsonb_build_object('job_id', job.job_id, 'job_type', job.job_type, 'scope', job.scope,
                                      'error', fail_job.error)));
    RETURN 'dead';
END $$;
