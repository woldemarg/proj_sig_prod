"""`analytics.detect_communities` (05 §7.1, §7.2, §7.5; AN-8): a run of the corpus's newest epoch under the job's
profile, a pipeline of pure steps between one read and one write (09 §4, long jobs).

Step 1 opens the job's run row, or reopens it after a failure or a lost lease, in a transaction of its own. Step 2
reads the newest epoch: if a run on it under the job's profile has succeeded already, a `READ COMMITTED` transaction
deletes this row and completes the job with that run (IM-06); else it is the export (`ig_analytics.export`). Steps 3
to 7 compute outside any transaction, while the worker's heartbeat runs, and stop at a lost lease: the supergraph,
both levels started from the current run, each level's lineage and the health markers. Step 8 writes in one
transaction that first locks the run's row and stops if another attempt of the job has completed the run: minted and
continued identifiers, the statuses of the communities that ended, the per-run rows, the run succeeded with its
metrics, the previous run superseded, `current_run` switched, the per-run rows of runs beyond the `keep` most recent
earlier ones deleted (PL-54), and the job completed with `analytics.run.completed.v1`. Any other failure marks the
row failed, so that nothing of the run is visible but its status."""

import itertools
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import Any

import psycopg
from ig_common.worker import Event, Handler, JobFailed, LeaseLost, Task
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from ig_analytics import detect, export, health, lineage, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_analytics.supergraph import Edge

JOB, COMPLETED = "analytics.detect_communities", "analytics.run.completed.v1"
PROFILE = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %s"
OPEN = """
INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, status)
VALUES (gen_random_uuid(), %s, %s, %s, 'running')
ON CONFLICT (job_id) DO UPDATE
SET status = 'running', finished_at = NULL, analytics_profile = excluded.analytics_profile  -- a raise may change it
WHERE analytics.runs.status IN ('running', 'failed')  -- never a completed run
RETURNING run_id
"""
FOUND = """
SELECT run_id, based_on_epoch, metrics FROM analytics.runs
WHERE corpus_id = %s AND based_on_epoch = %s AND analytics_profile = %s AND status = 'succeeded'
"""
CURRENT = "SELECT run_id FROM analytics.current_run WHERE corpus_id = %s"
PREVIOUS = """
SELECT m.concept_id, m.community_id, c.parent_id FROM analytics.community_members m
JOIN analytics.run_communities c ON c.run_id = m.run_id AND c.community_id = m.community_id
WHERE m.run_id = %s
"""
MINT = """
INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)
SELECT %(corpus)s, %(level)s, 'active', %(run)s, %(run)s FROM generate_series(1, %(count)s)
RETURNING community_id
"""
SWITCH = """
INSERT INTO analytics.current_run (corpus_id, run_id) VALUES (%s, %s)
ON CONFLICT (corpus_id) DO UPDATE SET run_id = excluded.run_id
"""
PRUNE = """
DELETE FROM analytics.{} WHERE run_id IN (
    SELECT run_id FROM analytics.runs WHERE corpus_id = %(corpus)s AND status = 'superseded'
    ORDER BY finished_at DESC OFFSET %(keep)s
)
"""
PER_RUN = ("supergraph_edges", "run_communities", "community_members", "community_edges", "health_reports")
SUCCEEDED = """
UPDATE analytics.runs SET status = 'succeeded', based_on_epoch = %s, previous_run_id = %s, growth_run = %s,
    finished_at = now(), metrics = %s
WHERE run_id = %s
"""
FAILED = "UPDATE analytics.runs SET status = 'failed', finished_at = now() WHERE run_id = %s AND status = 'running'"


def handler(timeout: float, keep: int) -> Handler:
    """The job's handler: each statement of the export at most `timeout` seconds, the rows of `keep` earlier runs
    kept beside the current one."""

    def detect_communities(task: Task) -> None:
        job, conn = task.job, task.conn
        corpus, profile_id = job["corpus_id"], job["profile_id"]
        [(config,)] = conn.execute(PROFILE, (profile_id,)).fetchall()
        try:
            profile = Profile.model_validate(config)
        except ValidationError:
            raise JobFailed("profile_mismatch", f"{profile_id} is not an analytics profile", retryable=False) from None
        run_id = opened(conn, job["job_id"], corpus, profile_id)
        try:
            seconds: dict[str, float] = {}

            def timed[T](name: str, step: Callable[..., T], *args: Any) -> T:
                task.check()  # a lost lease stops the run between steps (09 §4)
                started = time.perf_counter()
                result = step(*args)
                seconds[name] = round(time.perf_counter() - started, 3)
                return result

            [epoch, *_] = conn.execute(export.EPOCH, {"corpus": corpus}).fetchone() or [None]
            existing = conn.execute(FOUND, (corpus, epoch, profile_id)).fetchone()
            if existing is not None:  # a repeat on the run's epoch and profile returns that run (05 §7.5)
                with task.finish([completed(existing[0], existing[1], profile_id, existing[2])]) as tx:
                    tx.execute("DELETE FROM analytics.runs WHERE run_id = %s", (run_id,))
                return
            entity = profile.weighted_term
            # a newer epoch meanwhile is the export's
            found = timed("export", export.read, conn, corpus, timeout, entity is not None)
            if found is None:
                raise JobFailed("not_found", f"corpus {corpus} has no epoch", retryable=False)
            [current] = conn.execute(CURRENT, (corpus,)).fetchone() or [None]
            members = conn.execute(PREVIOUS, (current,)).fetchall()
            before = ({c: l1 for c, l1, _ in members}, {c: l2 for c, _, l2 in members})
            term: supergraph.Term | None = None
            if entity is not None:
                term = timed("entity", supergraph.entity_term, found, profile.lambda_sem, entity.peers)
            edges = timed("supergraph", supergraph.edges, found, profile.lambda_sem, profile.lambda_ent, term)
            levels, grain = timed("detect", detect.detected, found.concepts, edges, profile, before, found.redirects)
            events = timed("lineage", matched, levels, before, found.redirects, profile)
            markers = timed("health", health.report, found, edges, levels, grain, term)
            kept, _ = lineage.outcome(events[0])
            ends = lineage.resolver(found.redirects)
            stayed = sum(  # a previous concept whose ends are all in its community's continuation
                all(e in levels[0] and kept.get(levels[0][e]) == community for e in ends(concept))
                for concept, community in before[0].items()
            )
            metrics: dict[str, Any] = markers["supergraph"] | {
                "concepts": len(found.concepts),
                "communities_by_level": {str(n): len(set(level.values())) for n, level in enumerate(levels, 1)},
                "lineage": dict(Counter(event.event for level in events for event in level)),
                "changed": 1 - stayed / len(before[0]) if before[0] else None,  # of the previous run's concepts
                "seconds": seconds,
                "peak_rss_bytes": peak(),
            }
            with task.finish([completed(run_id, found.epoch, profile_id, metrics)]) as tx:
                row = tx.execute("SELECT status FROM analytics.runs WHERE run_id = %s FOR UPDATE", (run_id,)).fetchone()
                if row is None or row[0] == "succeeded":  # another attempt of the job has completed it (09 §4)
                    raise LeaseLost(job["job_id"])
                timed("write", write, tx, corpus, run_id, current, found, edges, levels, events, markers, keep)
                tx.execute(SUCCEEDED, (found.epoch, current, found.growth_run, Jsonb(metrics), run_id))
        except LeaseLost:
            raise
        except Exception:  # not a run another attempt of the job has completed meanwhile
            conn.execute(FAILED, (run_id,))
            raise

    return detect_communities


def opened(conn: psycopg.Connection, job_id: str, corpus: str, profile_id: str) -> uuid.UUID:
    """Step 1: the job's run row, `running`."""
    row = conn.execute(OPEN, (job_id, corpus, profile_id)).fetchone()
    if row is None:  # another attempt of the job has completed the run (09 §4)
        raise LeaseLost(job_id)
    return row[0]  # type: ignore[no-any-return]


def completed(run_id: uuid.UUID, epoch: int, profile_id: str, metrics: Mapping[str, Any]) -> Event:
    payload = {
        "run_id": str(run_id),
        "based_on_epoch": epoch,
        "levels": len(metrics["communities_by_level"]),
        "communities_by_level": metrics["communities_by_level"],
        "lineage": metrics["lineage"],
        "analytics_profile": profile_id,
    }
    return COMPLETED, f"run:{run_id}", payload


def matched(
    levels: detect.Levels, before: detect.Levels, redirects: Mapping[int, Collection[int]], profile: Profile
) -> list[list[lineage.Event]]:
    """Step 6: each level's events, matched on concepts (PL-55)."""
    return [
        lineage.match(detect.groups(now), detect.groups(then), redirects, profile.lineage)
        for now, then in zip(levels, before, strict=True)
    ]


def peak() -> int | None:
    """The process's peak resident memory, which bounds the run's; None where the platform does not report it."""
    if sys.platform == "win32":
        return None
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024  # KiB on Linux


def copy(conn: psycopg.Connection, table: str, rows: Iterable[Sequence[Any]]) -> None:
    with conn.cursor().copy(sql.SQL("COPY analytics.{} FROM STDIN").format(sql.Identifier(table))) as stream:
        for row in rows:
            stream.write_row(row)


def write(
    conn: psycopg.Connection,
    corpus: str,
    run_id: uuid.UUID,
    previous: uuid.UUID | None,
    found: Export,
    edges: list[Edge],
    levels: detect.Levels,
    events: list[list[lineage.Event]],
    markers: Mapping[str, Mapping[str, Any]],
    keep: int,
) -> None:
    """Step 8 in the job's completing transaction, but the run's own row: identifiers, statuses, the per-run rows,
    the previous run superseded, the current run switched, the pruning."""
    named = {"corpus": corpus, "run": run_id}
    ids: list[dict[int, int]] = []  # each level's labels to identifiers
    for level, (partition, found_events) in enumerate(zip(levels, events, strict=True), 1):
        kept, ended = lineage.outcome(found_events)
        new = sorted(set(partition.values()) - kept.keys())
        minted = conn.execute(MINT, named | {"level": level, "count": len(new)}).fetchall()
        ids.append(kept | dict(zip(new, sorted(community for (community,) in minted), strict=True)))
        conn.execute(
            "UPDATE analytics.communities SET last_run = %s WHERE community_id = ANY(%s)", (run_id, list(kept.values()))
        )
        for status in sorted(set(ended.values())):
            ending = [community for community, end in ended.items() if end == status]
            conn.execute("UPDATE analytics.communities SET status = %s WHERE community_id = ANY(%s)", (status, ending))
    by = [{concept: ids[i][label] for concept, label in level.items()} for i, level in enumerate(levels)]
    copy(conn, "supergraph_edges", ((run_id, *edge) for edge in edges))
    communities = []
    for level, partition in enumerate(by, 1):
        parent = {community: by[1][concept] for concept, community in by[0].items()} if level == 1 else {}
        communities += [
            (run_id, c, level, parent.get(c), len(held), sum(found.concepts[x] for x in held))
            for c, held in sorted(detect.groups(partition).items())
        ]
    copy(conn, "run_communities", communities)
    copy(conn, "community_members", ((run_id, concept, by[0][concept]) for concept in sorted(by[0])))
    cut = [
        (run_id, level, a, b, weight)
        for level, partition in enumerate(by, 1)
        for (a, b), weight in sorted(detect.aggregate(edges, partition).items())
        if a < b
    ]
    copy(conn, "community_edges", cut)
    ordinal = itertools.count()
    copy(
        conn,
        "lineage",
        (
            (run_id, next(ordinal), level, e.event, list(e.from_ids), [ids[level - 1][c] for c in e.to], e.jaccard)
            for level, found_events in enumerate(events, 1)
            for e in found_events
        ),
    )
    copy(
        conn, "health_reports", ((run_id, layer, k, v) for layer, values in markers.items() for k, v in values.items())
    )
    conn.execute("UPDATE analytics.runs SET status = 'superseded' WHERE run_id = %s", (previous,))
    conn.execute(SWITCH, (corpus, run_id))
    for table in PER_RUN:
        conn.execute(sql.SQL(PRUNE).format(sql.Identifier(table)), named | {"keep": keep})
