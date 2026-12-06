-- The M1 system review's queue fixes (IM-34).

-- A claim reads the oldest queued job from an index instead of sorting every queued one under the claim lock (100,000
-- queued: 598 ms a claim before, 0.1 ms after); rules 2 and 3 read a key's unfinished jobs and its batch numbers, not
-- its whole history; a job's events are found without a scan of the log.
CREATE INDEX jobs_queued_idx ON pipeline.jobs (enqueue_seq) WHERE status = 'queued';
CREATE INDEX jobs_unfinished_idx ON pipeline.jobs (ordering_key, sequence, enqueue_seq)
    WHERE status NOT IN ('succeeded', 'cancelled');
CREATE INDEX jobs_batch_idx ON pipeline.jobs (ordering_key, (scope->>'id')) WHERE scope->>'kind' = 'batch';
CREATE INDEX events_job_idx ON pipeline.events (job_id) WHERE job_id IS NOT NULL;

-- The append lock of a corpus's event log (09 §5), held until the transaction ends: publish_event takes it, and so
-- does a caller that must keep the corpus's appends out until it commits (PUT /v1/corpora).
CREATE FUNCTION pipeline.lock_events(corpus_id text) RETURNS void
LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
    SELECT pg_advisory_xact_lock(hashtext('pipeline.events'), hashtext(lock_events.corpus_id))
$$;

-- As in 0004, the lock taken through lock_events.
CREATE OR REPLACE FUNCTION pipeline.publish_event(event jsonb) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    seq bigint;
BEGIN
    IF (jsonb_typeof(event) = 'object'
        AND event ?& ARRAY['event_id', 'event_type', 'occurred_at', 'producer', 'corpus_id', 'subject', 'correlation_id',
                           'causation_id', 'payload']
        AND event->>'event_type' ~ '^[a-z]+(\.[a-z_]+)+\.v[1-9][0-9]*$'
        AND event->>'producer' IN ('ingestion', 'entity', 'graph', 'analytics', 'description', 'navigation',
                                   'llm-gateway', 'coordinator')
        AND event->>'subject' ~ '^(document|batch|epoch|run|corpus|job|campaign|node):.+$'
        AND jsonb_typeof(event->'payload') = 'object') IS NOT TRUE
    THEN
        RAISE EXCEPTION 'invalid event envelope' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF current_setting('transaction_isolation') <> 'read committed' THEN  -- the next statement's snapshot must follow the lock
        RAISE EXCEPTION 'publish_event needs READ COMMITTED' USING ERRCODE = 'invalid_transaction_state';
    END IF;
    PERFORM pipeline.lock_events(event->>'corpus_id');
    SELECT e.event_seq INTO seq FROM pipeline.events e
    WHERE e.event_id = (event->>'event_id')::uuid AND e.corpus_id = event->>'corpus_id';
    IF FOUND THEN
        RETURN seq;
    END IF;
    SELECT coalesce(max(e.event_seq), 0) + 1 INTO seq FROM pipeline.events e WHERE e.corpus_id = event->>'corpus_id';
    INSERT INTO pipeline.events (corpus_id, event_seq, event_id, event_type, occurred_at, producer, subject,
                                 correlation_id, causation_id, traceparent, payload)
    VALUES (event->>'corpus_id', seq, (event->>'event_id')::uuid, event->>'event_type',
            (event->>'occurred_at')::timestamptz, event->>'producer', event->>'subject',
            (event->>'correlation_id')::uuid, (event->>'causation_id')::uuid, event->>'traceparent', event->'payload');
    PERFORM pg_notify('pipeline_events_' || (event->>'corpus_id'), seq::text);
    RETURN seq;
END $$;

-- 11 §9: a worker that shuts down hands its running job back, queued at once and the attempt it took not counted.
-- False once the job is no longer running under the caller's lease.
CREATE FUNCTION pipeline.release_job(job_id uuid, worker_id text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH released AS (
        UPDATE pipeline.jobs j
        SET status = 'queued', attempt = j.attempt - 1, available_at = now(), lease_owner = NULL, lease_expires_at = NULL
        WHERE j.job_id = release_job.job_id AND j.status = 'running' AND j.lease_owner = release_job.worker_id
        RETURNING 1)
    SELECT EXISTS (SELECT FROM released)
$$;

-- An operator's cancel (09 §4): a queued, running or dead job without an ordering key becomes cancelled; its worker, if
-- it runs, finds the lease gone at its next heartbeat. Returns the job, changed or not.
CREATE FUNCTION pipeline.cancel_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE pipeline.jobs j SET status = 'cancelled', finished_at = now(), lease_expires_at = NULL
    WHERE j.job_id = cancel_job.job_id AND j.ordering_key IS NULL AND j.status IN ('queued', 'running', 'dead');
    SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j WHERE j.job_id = cancel_job.job_id;
$$;

-- As in 0004; a succeeded job carries no error of an earlier attempt (10 §5: `error` when failed or dead).
CREATE OR REPLACE FUNCTION pipeline.complete_job(job_id uuid, worker_id text, result jsonb, events jsonb[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    job pipeline.jobs;
    event jsonb;
BEGIN
    SELECT * INTO job FROM pipeline.jobs j WHERE j.job_id = complete_job.job_id FOR UPDATE;
    IF job.lease_owner IS DISTINCT FROM complete_job.worker_id OR job.status NOT IN ('running', 'succeeded') THEN
        RAISE EXCEPTION 'job % is not leased to %', complete_job.job_id, complete_job.worker_id
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF job.status = 'succeeded' THEN
        RETURN;
    END IF;
    UPDATE pipeline.jobs j SET status = 'succeeded', result = complete_job.result, error = NULL, finished_at = now(),
                               lease_expires_at = NULL
    WHERE j.job_id = complete_job.job_id;
    FOREACH event IN ARRAY coalesce(complete_job.events, '{}') LOOP
        PERFORM pipeline.publish_event(event);
        UPDATE pipeline.events e SET job_id = job.job_id, campaign_id = job.campaign_id
        WHERE e.event_id = (event->>'event_id')::uuid;
    END LOOP;
END $$;

-- As in 0008; an error whose correlation id is null or missing takes the job's (IM-19).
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
    fail_job.error := fail_job.error
        || jsonb_build_object('correlation_id', coalesce(fail_job.error->>'correlation_id', job.correlation_id::text));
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

-- 09 §3.1's Caller column (IM-18): ingestion enqueues and retries its document jobs only, through these two; the
-- generic functions are the coordinator's.
CREATE FUNCTION pipeline.enqueue_document_job(job jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF job->>'job_type' IS DISTINCT FROM 'ingestion.process_document' THEN
        RAISE EXCEPTION 'only an ingestion.process_document job' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN pipeline.enqueue_job(job);
END $$;

-- Null for a job that is not an ingestion.process_document job.
CREATE FUNCTION pipeline.retry_document_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT pipeline.retry_job(j.job_id) FROM pipeline.jobs j
    WHERE j.job_id = retry_document_job.job_id AND j.job_type = 'ingestion.process_document'
$$;

REVOKE EXECUTE ON FUNCTION pipeline.lock_events(text), pipeline.release_job(uuid, text), pipeline.cancel_job(uuid),
    pipeline.enqueue_document_job(jsonb), pipeline.retry_document_job(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pipeline.release_job(uuid, text)
    TO coordinator, ingestion, entity, graph, analytics, description, navigation;
GRANT EXECUTE ON FUNCTION pipeline.lock_events(text), pipeline.cancel_job(uuid) TO coordinator;
GRANT EXECUTE ON FUNCTION pipeline.enqueue_document_job(jsonb), pipeline.retry_document_job(uuid) TO ingestion;
REVOKE EXECUTE ON FUNCTION pipeline.enqueue_job(jsonb), pipeline.retry_job(uuid) FROM ingestion;
