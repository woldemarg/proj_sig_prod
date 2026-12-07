"""`graph.publish_epoch` (04 §7.5, §7.8): the next epoch of a corpus over its bound graph layers, the latent layer
alone while it binds no `structural` profile.

One transaction holds the corpus's lock. Step 1 checks the markers: a batch's epoch needs every bound layer at or
beyond its batch, or fails with `conflict`, not retryable (the trigger broke); an epoch of another cause takes the
lower marker. Step 2 numbers the epoch with the counters each layer logged for its batch (for another cause, each
layer's newest), the threshold, the active run, the structural profile and, for another cause, the job's id. Step 3
files the pending changes of its batches; step 4 completes the job with `graph.epoch.published.v1`. A batch's epoch,
or another cause's job's, that exists already completes with that epoch.
"""

from ig_common.worker import JobFailed, Task
from psycopg.types.json import Jsonb

JOB, PUBLISHED = "graph.publish_epoch", "graph.epoch.published.v1"
LOCK = "SELECT pg_advisory_xact_lock(hashtext('graph.epochs'), hashtext(%(corpus)s))"
RUN = "SELECT growth_run, applied_batch_seq FROM graph.growth_runs WHERE corpus_id = %(corpus)s AND state = 'active'"
STRUCTURAL = """
SELECT s.structural_profile, coalesce(s.applied_batch_seq, 0) FROM pipeline_api.corpus_profiles_v1 p
LEFT JOIN graph.structural_state s USING (corpus_id)
WHERE p.corpus_id = %(corpus)s AND p.kind = 'structural'
"""  # no row while no structural profile is bound
GROWN = """
SELECT statistics->'counts', threshold FROM graph.growth_log
WHERE growth_run = %(run)s AND (batch_seq = %(through)s OR %(cause)s <> 'batch') ORDER BY logged_at DESC LIMIT 1
"""
BUILT = """
SELECT counts, through_change_seq FROM graph.structural_log
WHERE corpus_id = %(corpus)s AND (batch_seq = %(through)s OR %(cause)s <> 'batch') ORDER BY logged_at DESC LIMIT 1
"""
PUBLISH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, through_change_seq, growth_run,
                          structural_profile, job_id, counts, thresholds)
SELECT %(corpus)s, coalesce(max(epoch), 0) + 1, %(cause)s, %(through)s, %(change)s, %(run)s, %(profile)s,
       %(job)s::uuid, %(counts)s, %(thresholds)s
FROM graph.epochs WHERE corpus_id = %(corpus)s
ON CONFLICT DO NOTHING
RETURNING epoch
"""  # a conflict on the batch's key or the job's: published already
# one row a node, the first of its changes in this order (04 §7.5 step 3)
FILE = """
WITH moved AS (
    DELETE FROM graph.pending_changes WHERE corpus_id = %(corpus)s AND batch_seq <= %(through)s
    RETURNING node_ref, change
)
INSERT INTO graph.epoch_changes (corpus_id, epoch, node_ref, change)
SELECT %(corpus)s, %(epoch)s, node_ref, (array_agg(change ORDER BY array_position(
           ARRAY['merged', 'split', 'created', 'status_changed', 'members_changed'], change)))[1]
FROM moved GROUP BY node_ref
"""
EPOCH = """
SELECT e.epoch, e.through_batch_seq, e.growth_run, e.counts,
       count(x.node_ref) FILTER (WHERE x.node_ref LIKE 'concept:%%'),
       count(x.node_ref) FILTER (WHERE x.node_ref LIKE 'entity:%%')
FROM graph.epochs e LEFT JOIN graph.epoch_changes x USING (corpus_id, epoch)
WHERE e.corpus_id = %(corpus)s
  AND CASE WHEN %(cause)s = 'batch' THEN e.cause = 'batch' AND e.through_batch_seq = %(through)s
           ELSE e.job_id = %(job)s::uuid END
GROUP BY e.corpus_id, e.epoch
"""


def publish(task: Task) -> None:
    """Publish the epoch of the job's batch, or of its change of another cause, once."""
    job, conn = task.job, task.conn
    cause = job["input"]["cause"]
    params = {"corpus": job["corpus_id"], "cause": cause, "job": None if cause == "batch" else job["job_id"]}
    with conn.transaction():
        conn.execute(LOCK, params)
        [(run, latent)] = conn.execute(RUN, params).fetchall()
        layers = conn.execute(STRUCTURAL, params).fetchall()
        lower = min([latent] + [applied for _, applied in layers])
        params |= {"run": run, "through": job["input"]["through_batch_seq"] if cause == "batch" else lower}
        if lower < params["through"]:
            raise JobFailed("conflict", f"batch {params['through']} is not applied by every bound layer", False)
        [(counts, threshold)] = conn.execute(GROWN, params).fetchall()
        params |= {"profile": layers[0][0] if layers else None, "change": None}
        for built, change in conn.execute(BUILT, params).fetchall():  # none while the corpus is latent-only
            counts, params["change"] = counts | built, change
        params |= {"counts": Jsonb(counts), "thresholds": Jsonb({"assign_threshold": threshold})}
        if numbered := conn.execute(PUBLISH, params).fetchone():  # none: published already
            conn.execute(FILE, params | {"epoch": numbered[0]})
        [(epoch, through, run, counts, concepts, entities)] = conn.execute(EPOCH, params).fetchall()
        payload = {"epoch": epoch, "cause": cause, "through_batch_seq": through, "growth_run": run, "counts": counts}
        payload |= {"changed_concepts": concepts, "changed_entities": entities}
        with task.finish([(PUBLISHED, f"epoch:{epoch}", payload)]):
            pass
