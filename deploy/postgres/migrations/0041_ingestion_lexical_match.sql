-- `ingestion_api.lexical_match_v1` (02 §6.4; docs/agent/01-toolset-ssd.md §4.2, §6): the current chunks of a corpus whose
-- text holds a word that begins with one of the items, or a designation written as one of them. An item reaches it as a
-- plain string and is split by the index's own configuration, `simple`, after a space as it stands in a text (`~200`
-- alone would be a path), so its lexemes are the index's.
--
-- A designation (`AB-14.02/C`) is several lexemes at consecutive positions, and is matched as they stand: each at its
-- distance from the one before, those that end the designation by their beginning, so that `AB-14` meets the rest of its
-- series. A compound of letters is indexed whole and then in its parts (`ab-cd` as `ab-cd`, `ab`, `cd`), so two lexemes
-- may end it: the last, and one longer than the last that the item ends with. A word is the case of one lexeme. An item
-- without a lexeme matches nothing.
--
-- A longer designation may be split in another way than the item that begins it. `AB-14C` is a compound, indexed whole
-- (`ab-14c`), so a lexeme that begins with the whole item meets it. `AB-14.02.03` loses its sign (`ab`, `14.02.03`), so a
-- signed number that ends the item also meets one without the sign that goes on with a point; `AB 14.5` is met with it,
-- since the index holds the two alike.
--
-- Written as `lexical_search_v1` is (0025): planned on each call with the item's words, which a generic plan cannot
-- read, without JIT, and with its owner's rights, since the lexical columns are no read contract.
CREATE FUNCTION ingestion_api.lexical_match_v1(corpus_id text, words text[])
RETURNS TABLE (chunk_id bigint)
LANGUAGE plpgsql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off
AS $$
DECLARE
    asked tsquery := (
        SELECT string_agg('(' || i.phrase || ')'
                          || CASE WHEN i.lexemes > 1
                                  THEN ' | ' || array_to_tsvector(ARRAY[lower(w.word)])::text || ':*' ELSE '' END,
                          ' | ')::tsquery
        FROM unnest(words) AS w (word) CROSS JOIN LATERAL (
            SELECT string_agg(
                       coalesce(' <' || l.place - l.before || '> ', '') || '(' || array_to_tsvector(ARRAY[l.lexeme])::text
                           || CASE WHEN l.place = l.last
                                       OR length(l.lexeme) > length(l.final) AND right(lower(w.word), length(l.lexeme)) = l.lexeme
                                   THEN ':*' ELSE '' END
                           || CASE WHEN l.place = l.last AND l.lexeme ~ '^-[0-9]'
                                   THEN ' | ' || array_to_tsvector(ARRAY[substr(l.lexeme, 2) || '.'])::text || ':*' ELSE '' END
                           || ')',
                       '' ORDER BY l.place) AS phrase, count(*) AS lexemes
            FROM (SELECT t.lexeme, p.place, lag(p.place) OVER (ORDER BY p.place) AS before,
                         max(p.place) OVER () AS last, first_value(t.lexeme) OVER (ORDER BY p.place DESC) AS final
                  FROM unnest(to_tsvector('simple', ' ' || w.word)) t CROSS JOIN unnest(t.positions) AS p (place)) l
        ) i
    );
BEGIN
    IF asked IS NULL THEN
        RETURN;
    END IF;
    RETURN QUERY EXECUTE $statement$
        SELECT c.chunk_id FROM ingestion.chunks c
        WHERE c.corpus_id = $1 AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL AND c.lexemes @@ $2
    $statement$ USING corpus_id, asked;
END
$$;
REVOKE EXECUTE ON FUNCTION ingestion_api.lexical_match_v1(text, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ingestion_api.lexical_match_v1(text, text[]) TO navigation, navigation_reader;
