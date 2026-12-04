-- Sealed batches of a corpus (02 §5, §7.3) and their read contract (10 §8). The scheduler and the progress view read
-- the contract from Stage 0 on (PL-02); the sealing routine arrives with Stage 1.
CREATE TABLE ingestion.batches (
    batch_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    corpus_id text NOT NULL,
    batch_seq bigint NOT NULL CHECK (batch_seq >= 1),
    state text NOT NULL CHECK (state IN ('open', 'sealed')),
    sealed_at timestamptz,
    chunks_added integer NOT NULL CHECK (chunks_added >= 0),
    chunks_retired integer NOT NULL CHECK (chunks_retired >= 0),
    documents integer NOT NULL CHECK (documents >= 0),
    UNIQUE (corpus_id, batch_seq),
    CHECK ((state = 'sealed') = (sealed_at IS NOT NULL))
);

CREATE VIEW ingestion_api.batches_v1 AS
SELECT batch_id, corpus_id, batch_seq, state, sealed_at, chunks_added, chunks_retired
FROM ingestion.batches;
