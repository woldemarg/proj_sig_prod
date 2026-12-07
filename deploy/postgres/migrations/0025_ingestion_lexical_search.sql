-- The lexical index and the real `ingestion_api.lexical_search_v1` (02 §5, §6.4; PL-30, PL-42): BM25 computed in SQL
-- on the lexemes of the text search configuration `simple`, with the evaluation kit's constants.

-- A tsvector's word occurrences: a chunk's length for BM25, as the kit's token count is.
-- ponytail: positions stop at 16,383 and at 255 per lexeme, so a chunk longer than that is undercounted; chunks are
-- far shorter.
CREATE FUNCTION ingestion.occurrences(tsvector) RETURNS integer
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
RETURN (SELECT coalesce(sum(cardinality(positions)), 0)::integer FROM unnest($1));

ALTER TABLE ingestion.chunks
    ADD COLUMN lexemes tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
    ADD COLUMN lexical_length integer GENERATED ALWAYS AS (ingestion.occurrences(to_tsvector('simple', text))) STORED;
CREATE INDEX ON ingestion.chunks USING gin (lexemes);

-- BM25 over the current chunks of a corpus, as the evaluation kit scores: k1 1.5, b 0.75, the IDF
-- ln(1 + (N - df + 0.5) / (df + 0.5)), and a word of the question counted as often as the question holds it. The query
-- is the OR of the question's lexemes, so the chunks it matches are all that hold one: df is counted on them, N and the
-- mean length on the corpus's current chunks. The statement is planned on each call with the question's words
-- (EXECUTE): a generic plan cannot read them and takes the index for a query that matches nearly every chunk (Stage 4
-- lexical spike). JIT compilation is off: the planner prices an ordinary question above its threshold, and compiling
-- took about as long as the query itself (WP4.4). It reads the table as its owner, since the lexical columns are no
-- read contract, so only its callers (10 §8) may call it.
-- ponytail: N and the mean length are counted per call, linear in the corpus as the OR query is; a table kept at the
-- seal when a selective query must not scan the corpus (Stage 5).
CREATE OR REPLACE FUNCTION ingestion_api.lexical_search_v1(corpus_id text, query text, k integer)
RETURNS TABLE (chunk_id bigint, score double precision)
LANGUAGE plpgsql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off
AS $$
DECLARE
    asked tsvector := to_tsvector('simple', query);
BEGIN
    IF length(asked) = 0 THEN
        RETURN;
    END IF;
    RETURN QUERY EXECUTE $statement$
        WITH hits AS (
            SELECT c.chunk_id, c.lexical_length::float8 AS length, h.lexeme, cardinality(h.positions)::float8 AS tf
            FROM ingestion.chunks c,
                 unnest(ts_filter(setweight(c.lexemes, 'A', tsvector_to_array($2)), '{a}')) h
            WHERE c.corpus_id = $1 AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL AND c.lexemes @@ $3
        ), corpus AS (
            SELECT count(*)::float8 AS n, avg(lexical_length)::float8 AS avgdl FROM ingestion.chunks
            WHERE corpus_id = $1 AND batch_seq IS NOT NULL AND retired_batch_seq IS NULL
        ), terms AS (
            SELECT h.lexeme, cardinality(a.positions) * ln(1 + (n - count(*) + 0.5) / (count(*) + 0.5)) AS idf
            FROM hits h JOIN unnest($2) a USING (lexeme), corpus
            GROUP BY h.lexeme, a.positions, n
        )
        SELECT h.chunk_id, sum(t.idf * h.tf * 2.5 / (h.tf + 1.5 * (0.25 + 0.75 * h.length / corpus.avgdl)))
        FROM hits h JOIN terms t USING (lexeme), corpus
        GROUP BY h.chunk_id
        ORDER BY 2 DESC, 1
        LIMIT $4
    $statement$ USING corpus_id, asked, replace(strip(asked)::text, ' ', ' | ')::tsquery, k;
END
$$;
REVOKE EXECUTE ON FUNCTION ingestion_api.lexical_search_v1(text, text, integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ingestion_api.lexical_search_v1(text, text, integer) TO entity, navigation;
