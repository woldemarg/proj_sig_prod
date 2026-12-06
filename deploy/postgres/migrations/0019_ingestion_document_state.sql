-- A document's state is its current version's (IM-36): one column, written by every writer of a version, so the two
-- copies can no longer disagree. Its readers join the current version.
CREATE OR REPLACE VIEW ingestion_api.documents_v1 AS
SELECT d.document_id, d.corpus_id, d.external_id, d.title, d.source_uri, d.current_version, v.state, d.metadata
FROM ingestion.documents d
JOIN ingestion.document_versions v ON (v.document_id, v.document_version) = (d.document_id, d.current_version);

ALTER TABLE ingestion.documents DROP COLUMN state;
