-- A reader's sessions with the agent (13 §5): each belongs to the user who opened it, in one corpus.
CREATE TABLE agent.sessions (
    session_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    corpus_id text NOT NULL,
    user_id text NOT NULL,
    title text CHECK (length(title) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_turn_at timestamptz,
    used_at timestamptz NOT NULL GENERATED ALWAYS AS (coalesce(last_turn_at, created_at)) STORED
);
CREATE INDEX ON agent.sessions (corpus_id, user_id, used_at, session_id);  -- a user's list, the one last used first

-- The API's Idempotency-Key records (10 §9: each API keeps them in its own schema), as the operations API's (0007).
-- ponytail: records are kept forever; a retention sweep when they grow.
CREATE TABLE agent.idempotency_keys (
    key text PRIMARY KEY CHECK (length(key) BETWEEN 1 AND 128),
    fingerprint text NOT NULL,
    response jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
