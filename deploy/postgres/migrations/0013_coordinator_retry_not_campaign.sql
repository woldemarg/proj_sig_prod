-- A campaign counts its cancelled jobs as done (09 §8), so retry_job leaves a campaign's cancelled job cancelled; it
-- still revives one without an ordering key or a campaign, whose key refuses a new job (IM-27). Otherwise as in 0012.
CREATE OR REPLACE FUNCTION pipeline.retry_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE pipeline.jobs j
    SET status = 'queued', attempt = 0, available_at = now(), lease_owner = NULL, lease_expires_at = NULL,
        finished_at = NULL
    WHERE j.job_id = retry_job.job_id AND (j.status = 'dead' OR (j.status = 'cancelled' AND j.ordering_key IS NULL
        AND j.campaign_id IS NULL));
    SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j WHERE j.job_id = retry_job.job_id;
$$;
