-- Adaptive centring (04 §3.3 step 3c, §5; PL-131). A growth run under a profile with `prior_strength_rows` and
-- `centring_shift_threshold` keeps its frame: per script of the profile's means, its current rows' count and sum, with
-- the largest prior weight and pending drift the batch left (`script_stats`); the means its rows are centred on now
-- (`script_means`, null: the profile's); how many times they moved (`shifts`). Each concept of such a run keeps its
-- anchor's scale and its shares of the scripts, in the order of the profile's scripts sorted; null on other runs.
ALTER TABLE graph.growth_runs
    ADD COLUMN script_stats jsonb CHECK (jsonb_typeof(script_stats) = 'object'),
    ADD COLUMN script_means jsonb CHECK (jsonb_typeof(script_means) = 'object'),
    ADD COLUMN shifts integer NOT NULL DEFAULT 0 CHECK (shifts >= 0);
ALTER TABLE graph.concepts
    ADD COLUMN anchor_scale double precision,
    ADD COLUMN script_shares real[];

-- The active run's frame (10 §8). A reader joins it on its epoch's run in the statement that reads the centroids, so
-- that after a regrow's switch it gets no row rather than another run's means.
CREATE VIEW graph_api.growth_runs_v1 AS
SELECT corpus_id, growth_run, growth_profile, applied_batch_seq, shifts, script_means,
       script_stats - ARRAY['count', 'total'] AS centring
FROM graph.growth_runs WHERE state = 'active';
