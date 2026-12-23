-- What a summary's marks name (06 §5, PL-138): the sources of a description of version 3, in the order of their numbers,
-- `[{"ref", "title", "share", "of_item"?, "as"?}]`; null for a summary of an earlier version of the prompt. The read
-- contract also says whether one more call would write the text from more: a fresh description of which a part was read
-- as its passport that has since gained a fresh description of its own.
ALTER TABLE description.summaries ADD COLUMN sources jsonb CHECK (jsonb_typeof(sources) = 'array');

CREATE OR REPLACE VIEW description_api.summaries_v1 AS
SELECT s.node_ref, s.corpus_id,
       CASE WHEN s.state = 'fresh' AND s.summary_profile <> b.profile_id THEN 'stale' ELSE s.state END AS state,
       s.title, s.text, s.links, s.basis, s.summary_profile, s.generated_at, s.updated_at, s.sources,
       coalesce(s.state = 'fresh' AND s.summary_profile = b.profile_id, false) AND EXISTS (
           SELECT FROM jsonb_array_elements(s.sources) AS source
           JOIN description.summaries p ON (p.corpus_id, p.node_ref) = (s.corpus_id, source->>'ref')
           WHERE source->>'as' = 'passport' AND p.state = 'fresh' AND p.summary_profile = s.summary_profile
       ) AS upgradable
FROM description.summaries s
LEFT JOIN pipeline_api.corpus_profiles_v1 b ON (b.corpus_id, b.kind) = (s.corpus_id, 'summary');
