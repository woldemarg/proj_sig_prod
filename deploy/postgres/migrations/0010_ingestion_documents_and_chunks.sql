-- Documents, versions, sections, chunks and vectors, the members of a batch, submissions and failures (02 §5), and
-- their read contracts (10 §8). `chunks` and `chunk_vectors` grow with a corpus: they are list-partitioned by
-- `corpus_id`, whose keys include it, with one default partition until Stage 5 (11 §5.1, plan decision 9). A vector has
-- no dimension: its writer checks the length against the embedding profile. No vector or lexical index before Stage 4.
CREATE TABLE ingestion.submissions (
    submission_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    corpus_id text NOT NULL,
    label text NOT NULL,
    declared_documents integer CHECK (declared_documents >= 0),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ingestion.documents (
    document_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    corpus_id text NOT NULL,
    external_id text NOT NULL CHECK (char_length(external_id) BETWEEN 1 AND 256),
    title text NOT NULL CHECK (char_length(title) <= 1000),
    source_uri text,
    media_type text,
    metadata jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(metadata) = 'object'),
    current_version integer NOT NULL CHECK (current_version >= 1),
    -- the state of the current version (10 §4.2)
    state text NOT NULL CHECK (state IN ('registered', 'duplicate', 'processing', 'ready', 'failed', 'deleted')),
    duplicate_of uuid REFERENCES ingestion.documents,
    submission_id uuid REFERENCES ingestion.submissions,
    registered_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (corpus_id, external_id)
);

CREATE TABLE ingestion.document_versions (
    document_id uuid NOT NULL REFERENCES ingestion.documents,
    document_version integer NOT NULL CHECK (document_version >= 1),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    byte_size bigint CHECK (byte_size >= 0),
    state text NOT NULL
        CHECK (state IN ('registered', 'duplicate', 'processing', 'ready', 'failed', 'superseded', 'deleted')),
    stage text CHECK (stage IN ('fetch', 'parse', 'chunk', 'embed')),
    error jsonb,
    chunking_profile text NOT NULL,
    embedding_profile text NOT NULL,
    -- registration order: the position of added chunks in a batch follows it (02 §5)
    registered_seq bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    ready_at timestamptz,
    sealed_batch_seq bigint,
    retired_batch_seq bigint,
    PRIMARY KEY (document_id, document_version)
);

CREATE TABLE ingestion.sections (
    section_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id uuid NOT NULL,
    document_version integer NOT NULL,
    chunking_profile text NOT NULL,
    section_ordinal integer NOT NULL CHECK (section_ordinal >= 0),
    heading_path text[] NOT NULL DEFAULT '{}',
    text text NOT NULL,
    token_count integer CHECK (token_count >= 0),  -- by the chunking profile's tokenizer; none: null
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end >= char_start),
    UNIQUE (document_id, document_version, chunking_profile, section_ordinal),
    FOREIGN KEY (document_id, document_version) REFERENCES ingestion.document_versions
);

-- The hash of a chunk's text as stored (10 §2), in UTF-8. convert_to is only stable, because it looks its conversion
-- up in the catalogue, where an administrator could replace a default conversion. No migration does, and from the
-- image's UTF-8 databases it converts nothing; so this function is immutable and a generated column can use it.
CREATE FUNCTION ingestion.utf8_sha256(text) RETURNS text
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
RETURN encode(sha256(convert_to($1, 'UTF8')), 'hex');

CREATE TABLE ingestion.chunks (
    corpus_id text NOT NULL,
    chunk_id bigint GENERATED ALWAYS AS IDENTITY,
    document_id uuid NOT NULL,
    document_version integer NOT NULL,
    chunking_profile text NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    section_id bigint NOT NULL REFERENCES ingestion.sections,
    text text NOT NULL,
    text_hash text NOT NULL GENERATED ALWAYS AS (ingestion.utf8_sha256(text)) STORED,
    lang text,
    token_count integer CHECK (token_count >= 0),
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end >= char_start),
    batch_seq bigint,
    retired_batch_seq bigint,
    PRIMARY KEY (corpus_id, chunk_id),
    UNIQUE (corpus_id, document_id, document_version, chunking_profile, ordinal),
    FOREIGN KEY (document_id, document_version) REFERENCES ingestion.document_versions
) PARTITION BY LIST (corpus_id);
CREATE TABLE ingestion.chunks_default PARTITION OF ingestion.chunks DEFAULT;
CREATE INDEX ON ingestion.chunks (text_hash);
CREATE INDEX ON ingestion.chunks (corpus_id, batch_seq);

CREATE TABLE ingestion.chunk_vectors (
    corpus_id text NOT NULL,
    chunk_id bigint NOT NULL,
    embedding_profile text NOT NULL,
    vector public.vector NOT NULL,
    PRIMARY KEY (corpus_id, chunk_id, embedding_profile),
    FOREIGN KEY (corpus_id, chunk_id) REFERENCES ingestion.chunks
) PARTITION BY LIST (corpus_id);
CREATE TABLE ingestion.chunk_vectors_default PARTITION OF ingestion.chunk_vectors DEFAULT;

CREATE TABLE ingestion.batch_chunks (
    corpus_id text NOT NULL,
    batch_seq bigint NOT NULL,
    chunk_id bigint NOT NULL,
    op text NOT NULL CHECK (op IN ('add', 'retire')),
    position integer CHECK (position >= 0),  -- 0-based, by (`registered_seq`, `ordinal`)
    PRIMARY KEY (corpus_id, batch_seq, chunk_id),
    CHECK ((op = 'add') = (position IS NOT NULL)),
    FOREIGN KEY (corpus_id, batch_seq) REFERENCES ingestion.batches (corpus_id, batch_seq)
);

CREATE TABLE ingestion.failures (
    document_id uuid NOT NULL,
    document_version integer NOT NULL,
    stage text NOT NULL CHECK (stage IN ('fetch', 'parse', 'chunk', 'embed')),
    attempt integer NOT NULL CHECK (attempt >= 1),
    error jsonb NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, document_version, stage, attempt),
    FOREIGN KEY (document_id, document_version) REFERENCES ingestion.document_versions
);

CREATE VIEW ingestion_api.documents_v1 AS
SELECT document_id, corpus_id, external_id, title, source_uri, current_version, state, metadata
FROM ingestion.documents;

CREATE VIEW ingestion_api.chunks_v1 AS
SELECT chunk_id, corpus_id, document_id, document_version, section_id, ordinal, char_start, char_end, text, text_hash,
       lang, token_count, batch_seq, retired_batch_seq, chunking_profile
FROM ingestion.chunks;

CREATE VIEW ingestion_api.sections_v1 AS
SELECT s.section_id, d.corpus_id, s.document_id, s.document_version, s.heading_path, s.text
FROM ingestion.sections s JOIN ingestion.documents d USING (document_id);

CREATE VIEW ingestion_api.chunk_vectors_v1 AS
SELECT chunk_id, corpus_id, embedding_profile, vector
FROM ingestion.chunk_vectors;

CREATE VIEW ingestion_api.batch_chunks_v1 AS
SELECT corpus_id, batch_seq, chunk_id, op, position
FROM ingestion.batch_chunks;

-- Exact: no vector index before Stage 4 (02 §6.4). It reads through the views, with the caller's rights; the current
-- chunks are those sealed and not retired (02 §5), under the corpus's bound `embedding` profile.
CREATE FUNCTION ingestion_api.dense_search_v1(corpus_id text, vector public.vector, k integer)
RETURNS TABLE (chunk_id bigint, cosine double precision)
LANGUAGE sql STABLE STRICT
BEGIN ATOMIC
    SELECT v.chunk_id, 1 - (v.vector OPERATOR(public.<=>) dense_search_v1.vector)
    FROM ingestion_api.chunk_vectors_v1 v
    JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (v.corpus_id, v.chunk_id)
    JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind, p.profile_id) = (v.corpus_id, 'embedding', v.embedding_profile)
    WHERE v.corpus_id = dense_search_v1.corpus_id AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
    ORDER BY v.vector OPERATOR(public.<=>) dense_search_v1.vector, v.chunk_id
    LIMIT dense_search_v1.k;
END;

-- A stub until Stage 4 (12 Stage 1), which brings built-in full-text search and its index (02 §6.4, O-3).
CREATE FUNCTION ingestion_api.lexical_search_v1(corpus_id text, query text, k integer)
RETURNS TABLE (chunk_id bigint, score double precision)
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'lexical search is available from Stage 4' USING ERRCODE = 'feature_not_supported';
END
$$;
