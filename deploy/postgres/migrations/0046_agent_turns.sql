-- A session's turns, one running at a time, and the rows of each one's transcript as the API gives them (13 §5).
CREATE TABLE agent.turns (
    turn_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL REFERENCES agent.sessions ON DELETE CASCADE,
    question text NOT NULL CHECK (length(question) BETWEEN 1 AND 2000),
    state text NOT NULL DEFAULT 'running' CHECK (state IN ('running', 'answered', 'failed', 'cancelled')),
    agent_profile text NOT NULL,
    correlation_id uuid NOT NULL,
    running_until timestamptz NOT NULL,  -- its lease: past it, the process that ran it has stopped
    basis jsonb,
    usage jsonb NOT NULL,
    answer jsonb,
    error jsonb,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    CHECK ((state = 'running') = (finished_at IS NULL)),
    CHECK ((state = 'answered') = (answer IS NOT NULL)),
    CHECK ((state = 'failed') = (error IS NOT NULL))
);
CREATE INDEX ON agent.turns (session_id, started_at);
CREATE UNIQUE INDEX turns_one_running ON agent.turns (session_id) WHERE state = 'running';

CREATE TABLE agent.steps (
    turn_id uuid NOT NULL REFERENCES agent.turns ON DELETE CASCADE,
    seq integer NOT NULL CHECK (seq >= 0),
    step jsonb NOT NULL,
    PRIMARY KEY (turn_id, seq)
);
