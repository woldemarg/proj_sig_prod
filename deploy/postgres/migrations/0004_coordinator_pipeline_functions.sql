-- The job queue and the event log (09 §3.1, §4, §5). Every service role may call these functions; they run with the
-- rights of their owner, the coordinator's migration role, because no other service has a right on the tables.
-- An envelope, job or error object the functions cannot act on raises invalid_parameter_value; a malformed value and
-- a broken table constraint raise PostgreSQL's own error; a call by a worker that does not hold the job's lease raises
-- object_not_in_prerequisite_state; an append or a claim outside READ COMMITTED raises invalid_transaction_state.

-- Validates the envelope, appends under the per-corpus lock held until commit (so commit order is sequence order and
-- event_seq has no gaps), and wakes consumers after commit. A repeated event_id returns its sequence and adds nothing.
CREATE FUNCTION pipeline.publish_event(event jsonb) RETURNS bigint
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
    PERFORM pg_advisory_xact_lock(hashtext('pipeline.events'), hashtext(event->>'corpus_id'));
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

-- Derives the idempotency key of 10 §5 and inserts the job as queued; a repeated call returns the existing job_id.
CREATE FUNCTION pipeline.enqueue_job(job jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    key text := concat_ws('|', job->>'job_type', job->>'corpus_id', (job->'scope'->>'kind') || ':' || (job->'scope'->>'id'),
                          job->>'profile_id', (job->>'campaign_id')::uuid::text);
    id uuid;
BEGIN
    IF (job->'scope'->>'kind' IN ('document_version', 'batch', 'epoch', 'run', 'corpus')
        AND jsonb_typeof(job->'scope'->'id') = 'string'
        AND (job->'scope'->>'kind' <> 'batch' OR job->'scope'->>'id' ~ '^[1-9][0-9]*$')  -- a batch_seq: rule 3
        AND jsonb_typeof(job->'input') = 'object') IS NOT TRUE
       OR job->>'idempotency_key' <> key
    THEN
        RAISE EXCEPTION 'invalid job: scope, input or idempotency key' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    INSERT INTO pipeline.jobs AS j (job_id, job_type, corpus_id, scope, profile_id, idempotency_key, ordering_key,
                                    sequence, status, max_attempts, available_at, input, correlation_id, causation_id,
                                    traceparent, campaign_id)
    SELECT gen_random_uuid(), c.job_type, job->>'corpus_id', job->'scope',
           job->>'profile_id', key, job->>'ordering_key', (job->>'sequence')::bigint, 'queued', c.max_attempts,
           coalesce((job->>'available_at')::timestamptz, now()), job->'input', (job->>'correlation_id')::uuid,
           (job->>'causation_id')::uuid, job->>'traceparent', (job->>'campaign_id')::uuid
    FROM pipeline.job_type_config c
    WHERE c.job_type = job->>'job_type'
    ON CONFLICT (idempotency_key) DO NOTHING
    RETURNING j.job_id INTO id;
    IF id IS NULL THEN
        SELECT j.job_id INTO id FROM pipeline.jobs j WHERE j.idempotency_key = key;
    END IF;
    IF id IS NULL THEN
        RAISE EXCEPTION 'unknown job type %', job->>'job_type' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    RETURN id;
END $$;

-- One candidate query (plan decision 2): the oldest claimable job of the given types, marked running under a lease
-- of lease_seconds, or of the job type's configured lease when that is null. Returns the job, or null.
CREATE FUNCTION pipeline.claim_job(job_types text[], worker_id text, lease_seconds integer) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    claimed pipeline.jobs;
BEGIN
    -- Claims run one at a time, and the candidate query takes its snapshot after the lock (READ COMMITTED), so it sees
    -- every claim before it: rule 1 cannot miss a job that another claim has just made running. Workers claim outside
    -- a long transaction. ponytail: one lock for all claims; per-key locks if claim throughput ever matters.
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'claim_job needs READ COMMITTED' USING ERRCODE = 'invalid_transaction_state';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtext('pipeline.claim_job'));
    UPDATE pipeline.jobs j
    SET status = 'running', attempt = j.attempt + 1, lease_owner = claim_job.worker_id, started_at = now(),
        lease_expires_at = now() + coalesce(make_interval(secs => claim_job.lease_seconds), c.lease)
    FROM pipeline.job_type_config c
    WHERE c.job_type = j.job_type AND j.job_id = (
        SELECT q.job_id FROM pipeline.jobs q
        WHERE q.status = 'queued' AND q.available_at <= now() AND q.job_type = ANY (claim_job.job_types)
          AND (q.ordering_key IS NULL OR (
              -- rule 1: no job on the key is running
              NOT EXISTS (SELECT FROM pipeline.jobs o WHERE o.ordering_key = q.ordering_key AND o.status = 'running')
              -- rule 2: every job before it on the key, by sequence and then enqueue order, has finished
              AND NOT EXISTS (
                  SELECT FROM pipeline.jobs o
                  WHERE o.ordering_key = q.ordering_key AND (o.sequence, o.enqueue_seq) < (q.sequence, q.enqueue_seq)
                    AND o.status NOT IN ('succeeded', 'cancelled'))
              -- rule 3: a batch job waits until its preceding batch has a job on the key. It compares batch numbers,
              -- not sequences: graph.build_structural orders batch jobs by change sequence (10 §5).
              AND CASE WHEN q.scope->>'kind' = 'batch' AND q.scope->>'id' <> '1' THEN EXISTS (
                  SELECT FROM pipeline.jobs o
                  WHERE o.ordering_key = q.ordering_key AND o.scope->>'kind' = 'batch'
                    AND o.scope->>'id' = ((q.scope->>'id')::bigint - 1)::text)
                  ELSE true END))
        ORDER BY q.enqueue_seq
        LIMIT 1
        FOR UPDATE SKIP LOCKED)
    RETURNING j.* INTO claimed;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    RETURN to_jsonb(claimed) - 'enqueue_seq';
END $$;

-- Extends the caller's lease; false once the job is no longer running under it.
CREATE FUNCTION pipeline.heartbeat(job_id uuid, worker_id text, lease_seconds integer) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH extended AS (
        UPDATE pipeline.jobs j
        SET lease_expires_at = now() + coalesce(make_interval(secs => heartbeat.lease_seconds), c.lease)
        FROM pipeline.job_type_config c
        WHERE j.job_id = heartbeat.job_id AND c.job_type = j.job_type AND j.status = 'running'
          AND j.lease_owner = heartbeat.worker_id
        RETURNING 1)
    SELECT EXISTS (SELECT FROM extended)
$$;

-- Marks the job succeeded with its result and appends its events, in the caller's transaction. A repeated call by
-- the same worker after success changes nothing.
CREATE FUNCTION pipeline.complete_job(job_id uuid, worker_id text, result jsonb, events jsonb[]) RETURNS void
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
    UPDATE pipeline.jobs j SET status = 'succeeded', result = complete_job.result, finished_at = now(),
                               lease_expires_at = NULL
    WHERE j.job_id = complete_job.job_id;
    FOREACH event IN ARRAY coalesce(complete_job.events, '{}') LOOP
        PERFORM pipeline.publish_event(event);
        UPDATE pipeline.events e SET job_id = job.job_id, campaign_id = job.campaign_id
        WHERE e.event_id = (event->>'event_id')::uuid;
    END LOOP;
END $$;

-- Records the error: back to queued after an exponential back-off with jitter while the error is retryable and
-- attempts remain, otherwise dead with a pipeline.job.dead.v1 event. Returns the new status.
CREATE FUNCTION pipeline.fail_job(job_id uuid, worker_id text, error jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    job pipeline.jobs;
    config pipeline.job_type_config;
BEGIN
    IF (jsonb_typeof(fail_job.error->'retryable') = 'boolean'
        AND jsonb_typeof(fail_job.error->'code') = 'string') IS NOT TRUE THEN
        RAISE EXCEPTION 'invalid error object' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    SELECT * INTO job FROM pipeline.jobs j WHERE j.job_id = fail_job.job_id FOR UPDATE;
    IF job.status IS DISTINCT FROM 'running' OR job.lease_owner IS DISTINCT FROM fail_job.worker_id THEN
        RAISE EXCEPTION 'job % is not leased to %', fail_job.job_id, fail_job.worker_id
            USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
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

-- The scheduler's lease reclaim (09 §4): each running job whose lease has expired fails with lease_lost (retryable),
-- as if its owner had failed it. Returns how many were reclaimed.
CREATE FUNCTION pipeline.reclaim_expired_leases() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    expired record;
    reclaimed integer := 0;
BEGIN
    FOR expired IN
        SELECT j.job_id, j.lease_owner, j.correlation_id FROM pipeline.jobs j
        WHERE j.status = 'running' AND j.lease_expires_at < now()
        ORDER BY j.enqueue_seq
        FOR UPDATE SKIP LOCKED
    LOOP
        PERFORM pipeline.fail_job(expired.job_id, expired.lease_owner, jsonb_build_object(
            'code', 'lease_lost', 'message', 'the lease expired', 'retryable', true,
            'correlation_id', expired.correlation_id));
        reclaimed := reclaimed + 1;
    END LOOP;
    RETURN reclaimed;
END $$;

-- An operator's retry: dead -> queued with the attempt counter reset; any other job is returned unchanged.
CREATE FUNCTION pipeline.retry_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE pipeline.jobs j
    SET status = 'queued', attempt = 0, available_at = now(), lease_owner = NULL, lease_expires_at = NULL,
        finished_at = NULL
    WHERE j.job_id = retry_job.job_id AND j.status = 'dead';
    SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j WHERE j.job_id = retry_job.job_id;
$$;

-- Content-addressed: hash12 is the first 12 hex digits of SHA-256 over the configuration's canonical JSON, its jsonb
-- text (10 §2). Registering the same configuration again returns the same profile_id.
CREATE FUNCTION pipeline.register_profile(kind text, name text, config jsonb) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    id text := kind || ':' || name || '@' || left(encode(sha256(convert_to(config::text, 'UTF8')), 'hex'), 12);
BEGIN
    INSERT INTO pipeline.profiles (profile_id, kind, name, config, registered_by)
    VALUES (id, register_profile.kind, register_profile.name, register_profile.config, session_user)
    ON CONFLICT (profile_id) DO NOTHING;
    RETURN id;
END $$;

-- A function is executable by PUBLIC unless revoked; these run with their owner's rights, so only the service roles
-- may call them (a later migration that adds a function here repeats this; the pipeline tests check it).
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA pipeline FROM PUBLIC;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA pipeline TO coordinator, ingestion, entity, graph, analytics, description,
    navigation;
