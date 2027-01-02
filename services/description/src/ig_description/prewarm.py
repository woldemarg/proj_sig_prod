"""`description.prewarm` (06 §7.4; PL-63, PL-77, PL-92): the summaries of a run's top levels, and of its largest nodes
below them, generated before anyone asks.

The job's run is its scope, and its profile the `summary` profile bound when it was queued. It selects the run's active
nodes of the profile's `prewarm.levels`, and the `prewarm.top_n` largest of the levels below them (a community by its
memberships, a concept by its member count), and drops those smaller than `prewarm.min_size` by the same size (PL-102),
which a reader's request still generates. The largest are chosen before their state, so a run keeps the same nodes warm
rather than reaching further down each time. Of those it takes the nodes with a passport whose summary is not `fresh` as
`summaries_v1` gives it (a row of another profile reads `stale`), or is `upgradable`: a part it was written from without
a text of its own has one now, and one call writes it again (PL-140). Not taken is a node the model declined
(`content_rejected`), which would be declined at every run; a reader's request generates it again. The nodes of the
lowest level are written first and those of the next once they are done, so that one call a node is enough. The claim
(06 §7.5) decides the rest: a live claim of another caller, or a failure within its cool-down, is skipped, and an
expired claim is taken over.

Under a profile whose `context.missing_parts` is `generate` the parts those nodes are described from, and theirs, are
written first where they have no description, the topics, then the communities, then the nodes (PL-142).

A node is claimed only once one of the process's generation slots is free, the `IG_DESCRIPTION_PREWARM_CONCURRENCY`
slots that summaries asked for on demand take too, and before the job does (PL-140), so no claim spends its lease
waiting; it is generated whole, and one that fails is recorded in its row. Before each claim the job reads whether its
run is still current and its profile still bound, and claims no more once either is not (PL-77), or once a node it
handed out has failed for another reason than the model's or the node's own (its passport gone meanwhile): that is the
gateway's, the provider's or the deployment's, and would fail the next node too (the caller's circuit breaker, 08 §7;
PL-94). Its gateway calls carry the job's correlation id. It completes with one `description.summaries.generated.v1`
(`origin = prewarm`) naming what this attempt stored, parts included, or with none when it stored nothing."""

import itertools
import operator
from collections.abc import Callable

from ig_common.worker import Task

from ig_description import sources, summaries
from ig_description.generate import GENERATED
from ig_description.generator import Generator

JOB = "description.prewarm"
NAMED = 100  # the event names its nodes when there are at most this many (10 §2)
GOING = f"""
SELECT r.current AND EXISTS (SELECT FROM pipeline_api.corpus_profiles_v1 b
                             WHERE (b.corpus_id, b.kind, b.profile_id) = (r.corpus_id, 'summary', %(profile)s))
    AND NOT EXISTS (SELECT FROM description.summaries d  -- the caller's circuit breaker (08 §7; PL-94)
                    WHERE d.corpus_id = r.corpus_id AND d.node_ref = ANY(%(handed)s)
                        AND d.state NOT IN ('generating', 'closed')  -- whose error may be an earlier failure's
                        AND {summaries.OUTAGE})
FROM analytics_api.runs_v1 r WHERE (r.run_id, r.corpus_id) = (%(run)s, %(corpus)s)
"""
CONFIG = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %s"
SELECTED = """
WITH nodes AS (
    SELECT 'community:' || community_id AS node_ref, level, memberships AS size FROM analytics_api.communities_v1
    WHERE run_id = %(run)s AND status = 'active'
    UNION ALL
    SELECT 'concept:' || k.concept_id, 0, k.member_count
    FROM analytics_api.community_members_v1 m JOIN graph_api.concepts_v1 k ON k.concept_id = m.concept_id
    WHERE m.run_id = %(run)s AND k.status = 'active'
), chosen AS (
    (SELECT * FROM nodes WHERE level = ANY(%(levels)s))
    UNION ALL
    (SELECT * FROM nodes WHERE level < %(below)s ORDER BY size DESC, node_ref LIMIT %(top)s)
)
SELECT h.level, h.node_ref FROM chosen h
JOIN description_api.passports_v1 p ON (p.corpus_id, p.node_ref) = (%(corpus)s, h.node_ref)
LEFT JOIN description_api.summaries_v1 s ON (s.corpus_id, s.node_ref) = (%(corpus)s, h.node_ref)
LEFT JOIN description.summaries d ON (d.corpus_id, d.node_ref) = (%(corpus)s, h.node_ref)
WHERE (coalesce(s.state, 'absent') <> 'fresh' OR s.upgradable)  -- a node with nothing to write takes no slot
  AND h.size >= %(min_size)s  -- too small to need it: it is written on request (PL-102)
  AND (s.state IN ('failed', 'fresh') AND d.error->>'code' = 'content_rejected') IS NOT TRUE  -- the model declined it
ORDER BY h.level, h.size DESC, h.node_ref
"""


def handler(generator: Generator) -> Callable[[Task], None]:
    """The job's handler, generating with `generator`'s gateway, deadline, lease and slots."""

    def prewarm(task: Task) -> None:
        job, conn = task.job, task.conn
        corpus, profile_id, run_id = job["corpus_id"], job["profile_id"], job["scope"]["id"]
        correlation = str(job["correlation_id"])  # the job's, on its gateway calls (10 §2)
        named = {"run": run_id, "corpus": corpus, "profile": profile_id}
        [(config,)] = conn.execute(CONFIG, (profile_id,)).fetchall()
        levels, top = config["prewarm"]["levels"], config["prewarm"]["top_n"]
        floor = config["prewarm"].get("min_size", 0)  # version 1 has none
        given = named | {"levels": levels, "below": min(levels, default=0), "top": top, "min_size": floor}
        nodes = conn.execute(SELECTED, given).fetchall()
        profiled = (profile_id, config)
        below = sources.missing(conn, corpus, [node for _, node in nodes], profiled)
        chosen = [[node for _, node in level] for _, level in itertools.groupby(nodes, operator.itemgetter(0))]
        stored: list[str] = []
        handed: list[str] = []

        goes = True

        def going() -> bool:  # not once there is a later run, another profile, or a failing gateway: a later job's
            nonlocal goes
            task.check()
            [goes] = conn.execute(GOING, named | {"handed": handed}).fetchone() or [False]
            return goes

        for level, wait in [(level, True) for level in below] + [(level, False) for level in chosen]:
            # a part is waited for, whoever writes it; a selected node that was one has its text by then
            stored += generator.several(conn, corpus, level, profiled, "prewarm", handed, going, correlation, wait)
            handed += level if wait else []  # a part that failed for another caller stops the job as its own does
            if not goes:  # a job that has stopped at one level asks for nothing at the next
                break

        payload = {"origin": "prewarm", "count": len(stored), "summary_profile": profile_id}
        if len(stored) <= NAMED:
            payload["node_refs"] = sorted(stored)
        events = [(GENERATED, f"run:{run_id}", payload)] if stored else []
        with task.finish(events):
            pass

    return prewarm
