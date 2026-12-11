-- A load's titles (02 §5, §7.7; PL-99): a submission keeps the load job that `submissions:load` enqueued for it, and
-- each title the request named keeps the document registered for it, whatever title the source returned the article
-- under, or why it has none. A load run again fetches only the titles without a document.
ALTER TABLE ingestion.submissions ADD COLUMN job_id uuid;

CREATE TABLE ingestion.submission_titles (
    submission_id uuid REFERENCES ingestion.submissions,
    ordinal integer CHECK (ordinal >= 1),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 1000),
    document_id uuid REFERENCES ingestion.documents,
    skipped text,
    PRIMARY KEY (submission_id, ordinal),
    CHECK (document_id IS NULL OR skipped IS NULL)
);
