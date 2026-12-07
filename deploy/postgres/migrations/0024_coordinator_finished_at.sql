-- A job's `finished_at` is the moment it completes (10 §5). `now()` is the start of the transaction, and a handler
-- completes inside the transaction of its writes, so `now()` gave the start of those writes: a resolution's or a
-- build's whole run was missing from its duration. As in 0018, but `clock_timestamp()`.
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
    UPDATE pipeline.jobs j SET status = 'succeeded', result = complete_job.result, error = NULL,
                               finished_at = clock_timestamp(), lease_expires_at = NULL
    WHERE j.job_id = complete_job.job_id;
    FOREACH event IN ARRAY coalesce(complete_job.events, '{}') LOOP
        PERFORM pipeline.publish_event(event);
        UPDATE pipeline.events e SET job_id = job.job_id, campaign_id = job.campaign_id
        WHERE e.event_id = (event->>'event_id')::uuid;
    END LOOP;
END $$;
