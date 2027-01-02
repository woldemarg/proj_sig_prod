-- A load's rows are documents of any source (02 §7.7; PL-190): a source that declares its documents gives each one's
-- external id with its title, by which the job finds it there. A title of the article source has none.
ALTER TABLE ingestion.submission_titles ADD COLUMN external_id text;
