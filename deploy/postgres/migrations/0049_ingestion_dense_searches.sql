-- Dense search reads each vector once (02 §6.4; PL-203). A vector lies outside its row and is fetched at each use.
-- `dense_search_v1` named the distance twice, in its list and in its order, and fetched each vector twice: its rows are
-- the same with the distance taken once, below the order. `OFFSET 0` keeps the planner from writing it back into both.
CREATE OR REPLACE FUNCTION ingestion_api.dense_search_v1(corpus_id text, vector public.vector, k integer)
RETURNS TABLE (chunk_id bigint, cosine double precision)
LANGUAGE sql STABLE STRICT
BEGIN ATOMIC
    SELECT d.chunk_id, 1 - d.distance
    FROM (
        SELECT v.chunk_id, v.vector OPERATOR(public.<=>) dense_search_v1.vector AS distance
        FROM ingestion_api.chunk_vectors_v1 v
        JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (v.corpus_id, v.chunk_id)
        JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind, p.profile_id) = (v.corpus_id, 'embedding', v.embedding_profile)
        WHERE v.corpus_id = dense_search_v1.corpus_id AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
        OFFSET 0
    ) d
    ORDER BY d.distance, d.chunk_id
    LIMIT dense_search_v1.k;
END;

-- The same for several vectors in one pass over the corpus's: of each that is not null, by its place in `vectors` from
-- 1, the rows that `dense_search_v1` gives for it alone, in no order. A copy of a stored vector is fetched once and
-- then held, so each chunk's distances to all of them cost one fetch: `subvector` is asked for the extension's largest
-- count, which it cuts to the vector's own, since asking the vector for its length would fetch it a second time. The
-- distances are taken beside each chunk (`LATERAL`), which keeps the chunks on the outside of the join: with the
-- vectors there the planner may hold every copy and read them again for each, which costs half as much again. Exact,
-- with its caller's rights, as the function beside it.
CREATE FUNCTION ingestion_api.dense_searches_v1(corpus_id text, vectors public.vector[], k integer)
RETURNS TABLE (ordinal integer, chunk_id bigint, cosine double precision)
LANGUAGE sql STABLE STRICT
BEGIN ATOMIC
    SELECT r.ordinal, r.chunk_id, 1 - r.distance
    FROM (
        SELECT d.ordinal, v.chunk_id, d.distance,
               row_number() OVER (PARTITION BY d.ordinal ORDER BY d.distance, v.chunk_id) AS place
        FROM (
            SELECT v.chunk_id, public.subvector(v.vector, 1, 16000) AS vector
            FROM ingestion_api.chunk_vectors_v1 v
            JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (v.corpus_id, v.chunk_id)
            JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind, p.profile_id) = (v.corpus_id, 'embedding', v.embedding_profile)
            WHERE v.corpus_id = dense_searches_v1.corpus_id AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
            OFFSET 0
        ) v
        CROSS JOIN LATERAL (
            SELECT q.ordinal::integer AS ordinal, v.vector OPERATOR(public.<=>) q.vector AS distance
            FROM unnest(dense_searches_v1.vectors) WITH ORDINALITY AS q(vector, ordinal)
            WHERE q.vector IS NOT NULL
            OFFSET 0
        ) d
    ) r
    WHERE r.place <= dense_searches_v1.k;
END;
