-- Navigation's own tables (07 §5, §7.1, §7.2; PL-59, PL-60): a run's layout under a layout profile, the circles of its
-- nodes in the frame of the unit circle, and `served`, the one switch of the map: the run and layout a corpus shows.
-- The layout worker writes them as `navigation`; the API reads them as `navigation_reader`.
CREATE TABLE navigation.layouts (
    corpus_id text NOT NULL,
    run_id uuid NOT NULL,
    layout_profile text NOT NULL,
    status text NOT NULL CHECK (status IN ('building', 'ready', 'failed')),
    built_at timestamptz,
    metrics jsonb,
    PRIMARY KEY (corpus_id, run_id, layout_profile)
);

CREATE TABLE navigation.layout_nodes (
    corpus_id text NOT NULL,
    run_id uuid NOT NULL,
    layout_profile text NOT NULL,
    node_ref text NOT NULL CHECK (node_ref ~ '^(concept|community):[1-9][0-9]*$'),
    level smallint NOT NULL CHECK (level BETWEEN 0 AND 2),
    parent_ref text CHECK (parent_ref ~ '^community:[1-9][0-9]*$'),
    -- in the unit circle, and finite: NaN sorts above every number, so a bound below alone would admit it
    x double precision NOT NULL CHECK (x BETWEEN -1 AND 1),
    y double precision NOT NULL CHECK (y BETWEEN -1 AND 1),
    r double precision NOT NULL CHECK (r > 0 AND r <= 1),
    PRIMARY KEY (corpus_id, run_id, layout_profile, node_ref),
    FOREIGN KEY (corpus_id, run_id, layout_profile) REFERENCES navigation.layouts ON DELETE CASCADE
);

CREATE TABLE navigation.served (
    corpus_id text PRIMARY KEY,
    run_id uuid NOT NULL,
    layout_profile text NOT NULL,
    FOREIGN KEY (corpus_id, run_id, layout_profile) REFERENCES navigation.layouts
);
