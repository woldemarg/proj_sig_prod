-- The profile kind `windows` (10 §3): what a corpus's passages are cut into to be searched by (02 §3.3).
ALTER TABLE pipeline.profiles DROP CONSTRAINT profiles_profile_id_check;
ALTER TABLE pipeline.profiles ADD CONSTRAINT profiles_profile_id_check CHECK (profile_id ~
    '^(chunking|embedding|extractor|resolution|growth|structural|analytics|passport|summary|layout|agent|windows):[a-z0-9][a-z0-9_-]{0,39}@[0-9a-f]{12}$');
