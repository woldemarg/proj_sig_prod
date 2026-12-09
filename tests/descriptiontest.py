"""Helpers of the description service's job tests: the default passport profile, a corpus's texts and vectors, one
job of a type by a description worker with the process's own handlers, and planted summaries."""

from typing import Any

import numpy as np
from contracts import validate
from entitytest import bound, settle
from graphtest import ABSOLUTE, run, schedule, sealed, write
from ig_analytics import run as analytics
from ig_common.profiles import profile_set
from ig_common.worker import Worker
from ig_coordinator.rules import EPOCH
from ig_description import concepts, passport
from ig_description.__main__ import HANDLERS
from ig_graph import epochs
from pgtest import connect, role_url, rows
from pipelinetest import bind, envelope, publish
from psycopg.types.json import Jsonb

[PASSPORT, _] = profile_set("ig_description")
CONFIG: dict[str, Any] = PASSPORT["config"]
SIZE = CONFIG["sketch"]["size"]
[DEMO] = [p for p in profile_set("ig_analytics") if p["name"] == "demo"]
REPUBLISH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, through_change_seq, growth_run,
                          structural_profile, counts, thresholds, job_id)
SELECT corpus_id, epoch + 1, 'consolidation', through_batch_seq, through_change_seq, growth_run, structural_profile,
       counts, thresholds, gen_random_uuid()
FROM graph.epochs ORDER BY epoch DESC LIMIT 1
RETURNING epoch, through_batch_seq, growth_run
"""


def texts(key: str, other: str = "") -> list[str]:
    """Six chunks that each name the document's two names; with `other`, the last names another document's too."""
    found = [f"Ada {key}ito met Bo {key}und near the {key}lake on day {i}." for i in range(6)]
    if other:
        found[-1] += f" Ada {other}ito came too."
    return found


def scattered(seed: int) -> np.ndarray:
    """Six unit rows in five random directions: a concept each, the first one with the last row as a second member."""
    x = np.random.default_rng(seed).normal(size=(6, 32))
    x[5] = x[0]
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


def grown(url: str, documents: int = 3, named: bool = True, **profiles: str | dict[str, Any]) -> dict[str, str]:
    """Corpus `c` with both layers, the default passport profile (unless `profiles` names another) and `profiles` bound,
    epoch 1 published over `documents` documents of five directions each, their texts in lower case unless `named` (so
    that the stub extracts no name), and its jobs queued; the bound profiles' ids by kind."""
    bound(url, structural=ABSOLUTE)
    ids = bind(url, name="d", **({"passport": dict(CONFIG)} | profiles))
    given = [texts("ABCD"[n - 1], "B" if n == 3 else "") for n in range(1, documents + 1)]
    write(url, *((f"d{n}", scattered(n), t if named else [x.lower() for x in t]) for n, t in enumerate(given, 1)))
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    return ids


def planted(url: str, changes: dict[str, str], *statements: tuple[str, Any], scheduled: bool = True) -> int:
    """The graph changed by `statements`, then published as the next epoch with `changes`, and, if `scheduled`, its
    jobs queued; the epoch."""
    with connect(url) as admin:
        for statement, params in statements:
            admin.execute(statement, params)
        [(epoch, through, growth_run)] = admin.execute(REPUBLISH).fetchall()
        for node, change in changes.items():
            admin.execute("INSERT INTO graph.epoch_changes VALUES ('c', %s, %s, %s)", (epoch, node, change))
    payload = {"epoch": epoch, "cause": "consolidation", "through_batch_seq": through, "growth_run": growth_run}
    payload |= {"counts": {}, "changed_concepts": len(changes), "changed_entities": 0}
    publish(url, envelope(EPOCH, f"epoch:{epoch}", payload))
    if scheduled:
        schedule(url)
    return int(epoch)


def detected(url: str) -> bool:
    """One run's job, if one is claimable, by an analytics worker that validates its jobs and events."""
    handlers = {analytics.JOB: analytics.handler(30, 3)}
    with Worker(role_url(url, "analytics"), "analytics", handlers, validate=validate) as worker:
        return worker.run_once()


def described(url: str, job_type: str = concepts.JOB) -> bool:
    """One job of `job_type`, if one is claimable, by a description worker that validates its jobs and events."""
    with Worker(role_url(url, "description"), "description", {job_type: HANDLERS[job_type]}, validate=validate) as w:
        return w.run_once()


def key(node: str) -> int:
    """A node reference's id."""
    return int(node.split(":")[1])


def summary(url: str, node: str, members: list[int], state: str = "fresh", shift: float = 0.2) -> None:
    """A summary of `node` written over `members`, under a summary profile of `stale_shift` `shift`."""
    with connect(url, "coordinator") as conn:
        config = Jsonb({"stale_shift": shift})
        [(profile,)] = conn.execute("SELECT pipeline.register_profile('summary', 's', %s)", (config,)).fetchall()
    with connect(url, "description") as conn:
        conn.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, members_sketch,"
            " summary_profile) VALUES ('c', %s, %s, 'T', 'x', '[]', %s::bigint[], %s)",
            (node, state, passport.sketch(members, SIZE), profile),
        )


def states(url: str) -> dict[str, str]:
    return dict(rows(url, "SELECT node_ref, state FROM description.summaries"))
