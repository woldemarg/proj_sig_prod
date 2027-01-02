-- The profile kind `agent` (10 §3), and the one function of `pipeline` that its owner calls: it registers its profile
-- set at its start, and runs no job.
ALTER TABLE pipeline.profiles DROP CONSTRAINT profiles_profile_id_check;
ALTER TABLE pipeline.profiles ADD CONSTRAINT profiles_profile_id_check CHECK (profile_id ~
    '^(chunking|embedding|extractor|resolution|growth|structural|analytics|passport|summary|layout|agent):[a-z0-9][a-z0-9_-]{0,39}@[0-9a-f]{12}$');
GRANT EXECUTE ON FUNCTION pipeline.register_profile(text, text, jsonb) TO agent;
