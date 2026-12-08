-- Passports, summaries and the term statistics behind them (06 §5), and their read contracts (10 §8). A node is a
-- concept (level 0) or a community (levels 1 and 2; PL-57). Every change of a passport or summary row stamps its
-- `updated_at`, which navigation's validator reads (PL-58). The stamp is the clock's, so two changes in one transaction
-- are two stamps; a write of the same values, or of a summary's request count alone, is no change (PL-73).
CREATE TABLE description.node_terms (
    corpus_id text NOT NULL,
    node_ref text NOT NULL CHECK (node_ref ~ '^(concept|community):[1-9][0-9]*$'),
    term text NOT NULL,
    tf integer NOT NULL CHECK (tf > 0),
    PRIMARY KEY (corpus_id, node_ref, term)
);

CREATE TABLE description.term_totals (
    corpus_id text NOT NULL,
    level smallint NOT NULL CHECK (level BETWEEN 0 AND 2),
    term text NOT NULL,
    f bigint NOT NULL CHECK (f > 0),  -- a term no node of the level holds has no row
    PRIMARY KEY (corpus_id, level, term)
);

CREATE TABLE description.level_stats (
    corpus_id text NOT NULL,
    level smallint NOT NULL CHECK (level BETWEEN 0 AND 2),
    nodes integer NOT NULL CHECK (nodes >= 0),
    terms_total bigint NOT NULL CHECK (terms_total >= 0),
    PRIMARY KEY (corpus_id, level)
);

CREATE TABLE description.passports (
    corpus_id text NOT NULL,
    node_ref text NOT NULL CHECK (node_ref ~ '^(concept|community):[1-9][0-9]*$'),
    top_terms jsonb NOT NULL,
    top_entities jsonb NOT NULL,
    medoid_chunks jsonb NOT NULL,
    member_count integer NOT NULL CHECK (member_count >= 0),
    members_sketch bigint[] NOT NULL,
    basis jsonb NOT NULL,  -- {epoch} for a concept; {epoch, run_id} for a community
    passport_profile text NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (corpus_id, node_ref)
);
CREATE INDEX passports_by_change ON description.passports (corpus_id, updated_at);

CREATE TABLE description.summaries (
    corpus_id text NOT NULL,
    node_ref text NOT NULL CHECK (node_ref ~ '^(concept|community):[1-9][0-9]*$'),
    state text NOT NULL CHECK (state IN ('generating', 'fresh', 'stale', 'failed', 'closed')),  -- no row: absent
    title text,
    text text,
    links jsonb,  -- the node references the summary links to (PL-63)
    members_sketch bigint[],
    basis jsonb,
    summary_profile text NOT NULL,
    origin text CHECK (origin IN ('prewarm', 'on_demand')),
    generated_at timestamptz,
    generating_until timestamptz,
    usage jsonb,
    error jsonb,
    requests integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (corpus_id, node_ref)
);
CREATE INDEX summaries_by_change ON description.summaries (corpus_id, updated_at);

CREATE TABLE description.applied (
    corpus_id text NOT NULL,
    stream text NOT NULL CHECK (stream IN ('concepts', 'communities')),
    epoch bigint,  -- the concepts stream's last reconciled epoch
    run_id uuid,  -- the communities stream's last reconciled run
    PRIMARY KEY (corpus_id, stream),
    CHECK ((stream = 'concepts') = (epoch IS NOT NULL) AND (stream = 'communities') = (run_id IS NOT NULL))
);

CREATE FUNCTION description.stamp() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND to_jsonb(NEW) - 'updated_at' - 'requests' = to_jsonb(OLD) - 'updated_at' - 'requests' THEN
        NEW.updated_at := OLD.updated_at;  -- a repeat (06 §7.6) or a request counted: the readers saw nothing new
    ELSE
        NEW.updated_at := clock_timestamp();
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER passports_stamp BEFORE INSERT OR UPDATE ON description.passports
    FOR EACH ROW EXECUTE FUNCTION description.stamp();
CREATE TRIGGER summaries_stamp BEFORE INSERT OR UPDATE ON description.summaries
    FOR EACH ROW EXECUTE FUNCTION description.stamp();

CREATE VIEW description_api.passports_v1 AS
SELECT node_ref, corpus_id, top_terms, top_entities, medoid_chunks, basis, passport_profile, updated_at
FROM description.passports;

-- a fresh summary of another profile than the bound one reads as stale, so a rebind needs no job (06 §7.1)
CREATE VIEW description_api.summaries_v1 AS
SELECT s.node_ref, s.corpus_id,
       CASE WHEN s.state = 'fresh' AND s.summary_profile <> b.profile_id THEN 'stale' ELSE s.state END AS state,
       s.title, s.text, s.links, s.basis, s.summary_profile, s.generated_at, s.updated_at
FROM description.summaries s
LEFT JOIN pipeline_api.corpus_profiles_v1 b ON (b.corpus_id, b.kind) = (s.corpus_id, 'summary');
