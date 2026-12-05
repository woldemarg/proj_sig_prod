-- The operations API's Idempotency-Key records (10 §9: each API keeps them in its own schema). A record is written in
-- the transaction of the request it answers, so a request that fails leaves none. ponytail: records are kept forever;
-- a retention sweep when they grow.
CREATE TABLE pipeline.idempotency_keys (
    key text PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 128),
    fingerprint text NOT NULL,
    response jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
