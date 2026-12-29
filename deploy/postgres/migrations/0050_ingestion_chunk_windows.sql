-- The windows of a corpus's passages (02 §3.3, §5; PL-202): a vector for each short run of a chunk's sentences, for a
-- corpus that binds a `windows` profile, written by `python -m ig_ingestion.windows` (02 §7.8). The key has a corpus's
-- rows together by chunk, so that the windows of some chunks are met by it. A vector stays in its row (`STORAGE PLAIN`):
-- a search reads every one, and beside the row each would be a look-up of its own. So do the ids: a row of 1,024
-- dimensions is over the size at which PostgreSQL moves out what it may, and that would be the profile's id.
CREATE TABLE ingestion.chunk_windows (
    corpus_id text STORAGE PLAIN NOT NULL,
    windows_profile text STORAGE PLAIN NOT NULL,
    chunk_id bigint NOT NULL,
    ordinal integer NOT NULL CHECK (ordinal >= 0),
    char_start integer NOT NULL CHECK (char_start >= 0),
    char_end integer NOT NULL CHECK (char_end > char_start),
    vector public.halfvec STORAGE PLAIN NOT NULL,
    PRIMARY KEY (corpus_id, windows_profile, chunk_id, ordinal),
    FOREIGN KEY (corpus_id, chunk_id) REFERENCES ingestion.chunks
) PARTITION BY LIST (corpus_id);
CREATE TABLE ingestion.chunk_windows_default PARTITION OF ingestion.chunk_windows DEFAULT;
-- The command analyses the table that it has filled (issue #518).
GRANT MAINTAIN ON ingestion.chunk_windows, ingestion.chunk_windows_default TO ingestion;

CREATE VIEW ingestion_api.chunk_windows_v1 AS
SELECT corpus_id, windows_profile, chunk_id, ordinal, char_start, char_end, vector
FROM ingestion.chunk_windows;

-- The current chunks by their best window under the corpus's bound `windows` profile (02 §6.4), exact: every window is
-- read, with the caller's rights, as `dense_search_v1` reads every vector. The vectors are of unit length, so their
-- inner product is the cosine, and costs a scan less. It is not `STRICT`: such a function is planned by itself, without
-- its corpus, and a small one would pay for the scan of its neighbours. As a part of its caller's statement it would
-- turn the caller's vector into its type for every window, hence the sub-selects, each read once. Whether a chunk is
-- current is asked of the nearest alone, after its best window is known.
CREATE FUNCTION ingestion_api.window_search_v1(corpus_id text, vector public.halfvec, k integer)
RETURNS TABLE (chunk_id bigint, cosine double precision, char_start integer, char_end integer)
LANGUAGE sql STABLE
BEGIN ATOMIC
    SELECT b.chunk_id, -b.distance, b.char_start, b.char_end
    FROM (
        SELECT DISTINCT ON (w.chunk_id) w.chunk_id, w.char_start, w.char_end,
            w.vector OPERATOR(public.<#>) (SELECT window_search_v1.vector) AS distance
        FROM ingestion_api.chunk_windows_v1 w
        WHERE w.corpus_id = window_search_v1.corpus_id AND w.windows_profile = (
            SELECT p.profile_id FROM pipeline_api.corpus_profiles_v1 p
            WHERE p.corpus_id = window_search_v1.corpus_id AND p.kind = 'windows')
        ORDER BY w.chunk_id, distance, w.ordinal
    ) b
    JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (window_search_v1.corpus_id, b.chunk_id)
    WHERE c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
    ORDER BY b.distance, b.chunk_id
    LIMIT window_search_v1.k;
END;
