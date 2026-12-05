-- The vector extension of ADR 0002 and 11 §5.1, in `public`, where every role finds its type and operators: the
-- vectors of `ingestion.chunk_vectors` and the cosine distance of `ingestion_api.dense_search_v1` (02 §5, §6.4).
CREATE EXTENSION vector SCHEMA public;
