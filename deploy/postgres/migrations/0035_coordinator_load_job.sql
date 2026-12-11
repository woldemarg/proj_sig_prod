-- The load job (02 §7.7, PL-99): its row of the catalogue (10 §5.1), with the start-up values of every job type
-- (09 §4), and the one function through which ingestion enqueues it, as it enqueues its document jobs (09 §3.1).
INSERT INTO pipeline.job_type_config (job_type, max_attempts, backoff_base, backoff_cap, lease)
VALUES ('ingestion.load_articles', 3, interval '5 seconds', interval '5 minutes', interval '60 seconds');

CREATE FUNCTION pipeline.enqueue_load_job(job jsonb) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF job->>'job_type' IS DISTINCT FROM 'ingestion.load_articles' THEN
        RAISE EXCEPTION 'only an ingestion.load_articles job' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN pipeline.enqueue_job(job);
END $$;

REVOKE EXECUTE ON FUNCTION pipeline.enqueue_load_job(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pipeline.enqueue_load_job(jsonb) TO ingestion;
