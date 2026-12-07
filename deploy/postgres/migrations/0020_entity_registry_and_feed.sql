-- The entity service's tables (03 §5) and their read contracts (10 §8). `links` grows with a corpus: it is
-- list-partitioned by `corpus_id`, which its key includes, with one default partition until Stage 5 (11 §5.1).
-- `redirects` and `cooccurrence` arrive with the first resolution profile that merges (Stage 5, PL-27).
CREATE TABLE entity.mentions (
    text_hash text NOT NULL,
    extractor_profile text NOT NULL,
    -- {surface, label, score, start, end}; the offsets are null in mentions imported from a cache (PL-26)
    spans jsonb NOT NULL CHECK (jsonb_typeof(spans) = 'array'),
    lang text,
    truncated boolean NOT NULL DEFAULT false,
    extracted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (text_hash, extractor_profile)
);

CREATE TABLE entity.extraction_failures (
    text_hash text NOT NULL,
    extractor_profile text NOT NULL,
    error jsonb NOT NULL CHECK (jsonb_typeof(error) = 'object'),
    attempts integer NOT NULL DEFAULT 1 CHECK (attempts >= 1),
    last_attempt_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (text_hash, extractor_profile)
);

CREATE TABLE entity.entities (
    entity_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    corpus_id text NOT NULL,
    canonical_key text NOT NULL,
    canonical_form text NOT NULL,
    label text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'merged', 'dormant')),
    redirect_to bigint REFERENCES entity.entities,
    resolution_profile text NOT NULL,  -- the profile that last resolved it
    created_change_seq bigint NOT NULL CHECK (created_change_seq >= 1),
    UNIQUE (corpus_id, canonical_key),
    CHECK ((status = 'merged') = (redirect_to IS NOT NULL))
);

-- Under `exact` several entities may share a `form_words` (PL-25): the key holds the entity.
CREATE TABLE entity.forms (
    corpus_id text NOT NULL,
    form_words text NOT NULL,
    entity_id bigint NOT NULL REFERENCES entity.entities,
    origin text NOT NULL CHECK (origin IN ('canonical', 'alias')),
    projectable boolean NOT NULL,
    resolution_profile text NOT NULL,
    PRIMARY KEY (corpus_id, form_words, entity_id)
);

CREATE TABLE entity.link_changes (
    corpus_id text NOT NULL,
    change_seq bigint NOT NULL CHECK (change_seq >= 1),  -- gapless per corpus (03 §7.3)
    batch_seq bigint,  -- null for a corpus-scoped job: a `reresolve`
    op text NOT NULL CHECK (op IN ('add', 'remove', 'merge')),
    chunk_id bigint,
    entity_id bigint REFERENCES entity.entities,
    link_type text CHECK (link_type IN ('mention', 'name')),
    label text,
    score double precision,
    resolution_profile text NOT NULL,
    from_entity_id bigint REFERENCES entity.entities,
    to_entity_id bigint REFERENCES entity.entities,
    PRIMARY KEY (corpus_id, change_seq),
    CHECK (CASE WHEN op = 'merge' THEN from_entity_id IS NOT NULL AND to_entity_id IS NOT NULL
                ELSE chunk_id IS NOT NULL AND entity_id IS NOT NULL AND link_type IS NOT NULL END)
);

-- The links emitted and not withdrawn, written in the transaction that appends their changes (03 §5).
CREATE TABLE entity.links (
    corpus_id text NOT NULL,
    chunk_id bigint NOT NULL,
    entity_id bigint NOT NULL REFERENCES entity.entities,
    link_type text NOT NULL CHECK (link_type IN ('mention', 'name')),
    PRIMARY KEY (corpus_id, chunk_id, entity_id, link_type)
) PARTITION BY LIST (corpus_id);
CREATE TABLE entity.links_default PARTITION OF entity.links DEFAULT;

CREATE TABLE entity.applied (
    idempotency_key text PRIMARY KEY,
    corpus_id text NOT NULL,
    stage text NOT NULL CHECK (stage IN ('resolve', 'consolidate')),
    batch_seq bigint,  -- null for a corpus-scoped job: a `reresolve` or a consolidation
    campaign_id uuid,
    through_change_seq bigint NOT NULL CHECK (through_change_seq >= 0),
    applied_at timestamptz NOT NULL DEFAULT now()
);
-- a batch is resolved once; the next batch's order check (03 §7.3 step 0) reads it
CREATE UNIQUE INDEX applied_one_per_batch ON entity.applied (corpus_id, batch_seq) WHERE batch_seq IS NOT NULL;

CREATE VIEW entity_api.entities_v1 AS
SELECT entity_id, corpus_id, canonical_form, label, status, redirect_to, resolution_profile
FROM entity.entities;

CREATE VIEW entity_api.forms_v1 AS
SELECT form_words, entity_id, corpus_id, resolution_profile
FROM entity.forms WHERE projectable;

CREATE VIEW entity_api.link_changes_v1 AS
SELECT change_seq, corpus_id, batch_seq, op, chunk_id, entity_id, link_type, label, score, resolution_profile,
       from_entity_id, to_entity_id
FROM entity.link_changes;
