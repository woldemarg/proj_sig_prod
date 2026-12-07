-- An epoch of a cause other than `batch` is keyed by the job that publishes it, so each such job publishes once
-- (04 §5, §7.5; PL-24). A batch's epoch has no job id: one epoch per (corpus, `through_batch_seq`), as before.
ALTER TABLE graph.epochs ADD COLUMN job_id uuid UNIQUE, ADD CHECK ((cause = 'batch') = (job_id IS NULL));
