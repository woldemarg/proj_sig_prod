"""`graph.publish_epoch` (04 §7.5, §7.8) while no structural profile is bound: a batch's epoch, after the latent layer.

One transaction holds the corpus's lock: it checks the latent marker (step 1), numbers the epoch with the counters and
the threshold that the growth log recorded for its batch (step 2), files the pending changes of its batches (step 3)
and completes the job with `graph.epoch.published.v1` (step 4). A batch whose epoch exists completes with that epoch.
"""

from ig_common.worker import JobFailed, Task

JOB, PUBLISHED = "graph.publish_epoch", "graph.epoch.published.v1"
LOCK = "SELECT pg_advisory_xact_lock(hashtext('graph.epochs'), hashtext(%(corpus)s))"
RUN = "SELECT growth_run, applied_batch_seq FROM graph.growth_runs WHERE corpus_id = %(corpus)s AND state = 'active'"
PUBLISH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)
SELECT %(corpus)s, (SELECT coalesce(max(epoch), 0) + 1 FROM graph.epochs WHERE corpus_id = %(corpus)s), 'batch',
       batch_seq, growth_run, statistics->'counts', jsonb_build_object('assign_threshold', threshold)
FROM graph.growth_log WHERE growth_run = %(run)s AND batch_seq = %(through)s
ON CONFLICT (corpus_id, through_batch_seq) WHERE cause = 'batch' DO NOTHING
RETURNING epoch
"""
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
SELECT e.epoch, e.growth_run, e.counts, count(x.node_ref) FILTER (WHERE x.node_ref LIKE 'concept:%%'),
       count(x.node_ref) FILTER (WHERE x.node_ref LIKE 'entity:%%')
FROM graph.epochs e LEFT JOIN graph.epoch_changes x USING (corpus_id, epoch)
WHERE e.corpus_id = %(corpus)s AND e.cause = 'batch' AND e.through_batch_seq = %(through)s
GROUP BY e.corpus_id, e.epoch
"""


def publish(task: Task) -> None:
    """Publish the epoch of the job's batch, once."""
    job, conn = task.job, task.conn
    if job["input"]["cause"] != "batch":  # ponytail: a batch's epoch only; the other causes' key arrives with them
        raise JobFailed("invalid_request", "an epoch of another cause arrives with its producer (Stage 3)", False)
    params = {"corpus": job["corpus_id"], "through": job["input"]["through_batch_seq"]}
    with conn.transaction():
        conn.execute(LOCK, params)
        [(run, applied)] = conn.execute(RUN, params).fetchall()
        if applied < params["through"]:
            raise JobFailed("conflict", f"batch {params['through']} is not applied by the latent layer", False)
        if numbered := conn.execute(PUBLISH, params | {"run": run}).fetchone():  # none: published already
            conn.execute(FILE, params | {"epoch": numbered[0]})
        [(epoch, run, counts, concepts, entities)] = conn.execute(EPOCH, params).fetchall()
        payload = {"epoch": epoch, "cause": "batch", "through_batch_seq": params["through"], "growth_run": run}
        payload |= {"counts": counts, "changed_concepts": concepts, "changed_entities": entities}
        with task.finish([(PUBLISHED, f"epoch:{epoch}", payload)]):
            pass
