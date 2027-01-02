-- A session's notes (docs/agent/03 §7), each as the service holds it, written with the step that changed it.
CREATE TABLE agent.notes (
    session_id uuid NOT NULL REFERENCES agent.sessions ON DELETE CASCADE,
    path text NOT NULL,
    note jsonb NOT NULL,
    PRIMARY KEY (session_id, path)
);
