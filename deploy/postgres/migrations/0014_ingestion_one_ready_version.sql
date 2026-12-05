-- At most one ready version a document (ING-3): the worker supersedes the ready version and makes the new one ready in
-- one transaction (02 §7.2); this index refuses any other order.
CREATE UNIQUE INDEX document_versions_one_ready ON ingestion.document_versions (document_id) WHERE state = 'ready';
