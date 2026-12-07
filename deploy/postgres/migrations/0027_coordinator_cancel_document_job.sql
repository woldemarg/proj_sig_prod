-- 09 §3.1's Caller column (PL-35): the ingestion API cancels the job of a document version it deletes (02 §7.4) through
-- this twin of `retry_document_job`; the generic `cancel_job` stays the coordinator's. Null for a job that is not an
-- ingestion.process_document job.
CREATE FUNCTION pipeline.cancel_document_job(job_id uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT pipeline.cancel_job(j.job_id) FROM pipeline.jobs j
    WHERE j.job_id = cancel_document_job.job_id AND j.job_type = 'ingestion.process_document'
$$;

REVOKE EXECUTE ON FUNCTION pipeline.cancel_document_job(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pipeline.cancel_document_job(uuid) TO ingestion;
