"""`description.prewarm` (06 §7.4; PL-63, PL-77, PL-92): the summaries of a run's top levels, and of its largest nodes
below them, generated before anyone asks.

The job's run is its scope, and its profile the `summary` profile bound when it was queued. It selects the run's active
nodes of the profile's `prewarm.levels`, and the `prewarm.top_n` largest of the levels below them (a community by its
memberships, a concept by its member count); of those, the ones with a passport whose summary is `absent` or `stale` as
`summaries_v1` gives it, a row of another profile included. The largest are chosen before their state, so a run keeps
the same nodes warm rather than reaching further down each time. A profile that is no longer bound selects nothing.

Each node is claimed (06 §7.5) when a generation is free to take it and generated whole, at most
`IG_DESCRIPTION_PREWARM_CONCURRENCY` at once together with the summaries asked for on demand. A node another caller
holds is skipped; one that fails is recorded in its row and skipped, and is not selected again: a model that declined
it would decline it at every run. The job reads whether its run is still current before each claim, the first one
included, and claims no more once it is not (PL-77). It completes with one `description.summaries.generated.v1`
(`origin = prewarm`) naming what it stored, or with none when it stored nothing.
"""

import functools
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from ig_common.worker import Task

from ig_description import api, summaries
from ig_description.generate import GENERATED

log = logging.getLogger("ig_description.prewarm")
JOB = "description.prewarm"
NAMED = 100  # the event names its nodes when there are at most this many (10 §2)
CURRENT = "SELECT current FROM analytics_api.runs_v1 WHERE (run_id, corpus_id) = (%s, %s)"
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
SELECT h.node_ref FROM chosen h
JOIN description_api.passports_v1 p ON (p.corpus_id, p.node_ref) = (%(corpus)s, h.node_ref)
LEFT JOIN description_api.summaries_v1 s ON (s.corpus_id, s.node_ref) = (%(corpus)s, h.node_ref)
WHERE coalesce(s.state, 'absent') IN ('absent', 'stale')
  AND EXISTS (SELECT FROM pipeline_api.corpus_profiles_v1 b
              WHERE (b.corpus_id, b.kind, b.profile_id) = (%(corpus)s, 'summary', %(profile)s))
ORDER BY h.level DESC, h.size DESC, h.node_ref
"""


def handler(generator: api.Generator) -> Callable[[Task], None]:
    """The job's handler, generating with `generator`'s gateway, deadline, lease and slots."""

    def prewarm(task: Task) -> None:
        job, conn = task.job, task.conn
        corpus, profile_id, run_id = job["corpus_id"], job["profile_id"], job["scope"]["id"]

        def current() -> bool:
            found = conn.execute(CURRENT, (run_id, corpus)).fetchone()
            return found is not None and found[0]

        [(config,)] = conn.execute(CONFIG, (profile_id,)).fetchall()
        levels, top = config["prewarm"]["levels"], config["prewarm"]["top_n"]
        named = {"run": run_id, "corpus": corpus, "profile": profile_id, "levels": levels, "below": min(levels)}
        nodes = [n for (n,) in conn.execute(SELECTED, named | {"top": top})]
        free = threading.Semaphore(generator.concurrency)  # a node is claimed only when a generation can take it
        stored: list[str] = []

        def kept(node: str, done: Future[str | None]) -> None:
            free.release()
            try:
                if done.result() in ("fresh", "stale"):
                    stored.append(node)
            except Exception:  # recorded in its row by the generation; the job goes on (06 §7.4)
                log.exception("a node was not pre-warmed", extra={"corpus_id": corpus, "node_ref": node})

        with ThreadPoolExecutor(generator.concurrency, thread_name_prefix=f"prewarm {corpus}") as pool:
            for node in nodes:
                free.acquire()
                task.check()
                if not current():  # a later run is served: its own job pre-warms what the map shows (PL-77)
                    break
                token = summaries.claim(conn, corpus, node, profile_id, generator.lease, generator.cooldown)
                if token is None:  # another caller holds it
                    free.release()
                    continue
                made = pool.submit(generator.run, corpus, node, token, (profile_id, config), "prewarm")
                made.add_done_callback(functools.partial(kept, node))

        payload = {"origin": "prewarm", "count": len(stored), "summary_profile": profile_id}
        if len(stored) <= NAMED:
            payload["node_refs"] = sorted(stored)
        events = [(GENERATED, f"run:{run_id}", payload)] if stored else []
        with task.finish(events):
            pass

    return prewarm
