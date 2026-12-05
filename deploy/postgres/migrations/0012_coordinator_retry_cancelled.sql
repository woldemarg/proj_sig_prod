-- A cancelled job of an unordered type keeps its idempotency key, so its work can never be enqueued again: retry_job
-- revives it as it revives a dead one (the ingestion API's document retry, IM-27). An ordered job is replaced only by
-- a campaign (09 §4). Otherwise as in 0004.
CREATE OR REPLACE FUNCTION pipeline.retry_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    UPDATE pipeline.jobs j
    SET status = 'queued', attempt = 0, available_at = now(), lease_owner = NULL, lease_expires_at = NULL,
        finished_at = NULL
    WHERE j.job_id = retry_job.job_id AND (j.status = 'dead' OR (j.status = 'cancelled' AND j.ordering_key IS NULL));
    SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j WHERE j.job_id = retry_job.job_id;
$$;
