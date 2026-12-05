"""The Stage 0 gate (12 Stage 0): acceptance criteria 1 to 3 of 09 §11 on a three-stage stub pipeline.

A stub sealer, acting as `ingestion`, records a batch and publishes its sealed event in one transaction. The scheduler
loop runs as `coordinator`. Workers act as `graph` and run stub handlers of `graph.grow_latent` and
`graph.publish_epoch`, which emit the events of 10 §6 and write nothing else. The graph service's start-up registers
its default profile set, the growth parity profile, and the corpora bind it. Every job and event is validated against
the contracts.
"""

import contextlib
import json
import threading
import time
from collections.abc import Iterator
from importlib.resources import files
from typing import Any

import psycopg
from contracts import validator
from ig_common.worker import Handler, JobFailed, Task, Worker
from pgtest import connect, needs_database
from pipelinetest import logged_events, running, seal, until
from psycopg.types.json import Jsonb

pytestmark = needs_database
GROWN, EPOCH = "graph.latent.grown.v1", "graph.epoch.published.v1"
GROW, PUBLISH = "graph.grow_latent", "graph.publish_epoch"


def start_graph(url: str) -> str:
    """What the graph service does at start-up (09 §3.1): register its default profile set, as `graph`."""
    [profile] = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))
    query = "SELECT pipeline.register_profile(%s, %s, %s)"
    with connect(url, "graph") as conn:
        [(profile_id,)] = conn.execute(query, (profile["kind"], profile["name"], Jsonb(profile["config"]))).fetchall()
    return str(profile_id)


def corpora(url: str, *names: str) -> None:
    profile = start_graph(url)
    with connect(url, "coordinator") as conn:
        for name in names:
            conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES (%s, 'stub')", (name,))
            bind = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES (%s, 'growth', %s)"
            conn.execute(bind, (name, profile))


def stubs(failing: set[tuple[str, int]]) -> dict[str, Handler]:
    """The stub handlers; a growth job of a (corpus, batch) in `failing` fails for good."""

    def grow(task: Task) -> None:
        seq = task.job["input"]["batch_seq"]
        if (task.job["corpus_id"], seq) in failing:
            raise JobFailed("invalid_request", "the stub refuses this batch", retryable=False)
        time.sleep(0.05 * (4 - seq))  # an earlier batch takes longer: completions in order come from the claim rules
        payload = {"batch_seq": seq, "cause": "batch", "growth_run": 1, "concepts_total": 4 * seq}
        payload |= {
            "concepts_minted": 4,
            "concepts_merged": 0,
            "related_edges": 2,
            "growth_profile": task.job["profile_id"],
        }
        with task.finish([(GROWN, f"batch:{seq}", payload)]):
            pass

    def publish(task: Task) -> None:
        seq = task.job["input"]["through_batch_seq"]
        payload = {"epoch": seq, "cause": "batch", "through_batch_seq": seq, "growth_run": 1}
        payload |= {"counts": {"concepts": 4 * seq}, "changed_concepts": 4, "changed_entities": 0}
        with task.finish([(EPOCH, f"epoch:{seq}", payload)]):
            pass

    return {GROW: grow, PUBLISH: publish}


def check(name: str, document: dict[str, Any]) -> None:
    validator(name).validate(document)


@contextlib.contextmanager
def working(url: str, failing: frozenset[tuple[str, int]] = frozenset(), count: int = 3) -> Iterator[None]:
    """`count` stub workers on threads, as `graph`, polling every 20 ms; stopped on exit."""
    stop = threading.Event()
    graph = psycopg.conninfo.make_conninfo(url, options="-c role=graph")
    with contextlib.ExitStack() as stack:
        workers = [
            stack.enter_context(Worker(graph, "graph", stubs(set(failing)), validate=check)) for _ in range(count)
        ]
        threads = [threading.Thread(target=worker.run, args=(stop, 0.02)) for worker in workers]
        for thread in threads:
            thread.start()
        try:
            yield
        finally:
            stop.set()
            for thread in threads:
                thread.join(30)
    assert not any(thread.is_alive() for thread in threads)


def jobs(url: str, corpus_id: str) -> list[tuple[str, int, str]]:
    """The corpus's jobs as (type, batch, status) in enqueue order, each validated against the job contract."""
    with connect(url) as conn:
        query = "SELECT to_jsonb(j) FROM pipeline.jobs j WHERE corpus_id = %s ORDER BY enqueue_seq"
        rows = [row for (row,) in conn.execute(query, (corpus_id,))]
    for row in rows:
        validator("jobs").validate(row)
    return [(row["job_type"], int(row["scope"]["id"]), row["status"]) for row in rows]


def completions(url: str, corpus_id: str, event_type: str) -> list[int]:
    """The batch of each event of this type, in the corpus's log order."""
    events = [e for e in logged_events(url) if e["corpus_id"] == corpus_id and e["event_type"] == event_type]
    return [e["payload"]["batch_seq" if event_type == GROWN else "through_batch_seq"] for e in events]


def finished(url: str, corpus_id: str, batches: int = 3) -> bool:
    done = [(job_type, seq, "succeeded") for seq in range(1, batches + 1) for job_type in (GROW, PUBLISH)]
    return sorted(jobs(url, corpus_id)) == sorted(done)


def test_with_the_scheduler_stopped_queued_jobs_still_run_and_on_its_restart_no_trigger_is_lost(url: str) -> None:
    corpora(url, "s")
    with running(url):
        seal(url, "s", 1)
        seal(url, "s", 2)
        assert until(lambda: len(jobs(url, "s")) == 2)
    seal(url, "s", 3)  # while the scheduler is stopped
    with working(url):
        assert until(lambda: jobs(url, "s") == [(GROW, 1, "succeeded"), (GROW, 2, "succeeded")])
        assert completions(url, "s", GROWN) == [1, 2]
        with running(url):
            assert until(lambda: finished(url, "s"))
    assert (completions(url, "s", GROWN), completions(url, "s", EPOCH)) == ([1, 2, 3], [1, 2, 3])


def test_the_completion_events_of_an_ordered_type_are_in_sequence_order(url: str) -> None:
    corpora(url, "s")
    with working(url), running(url):
        for seq in (1, 2, 3):
            seal(url, "s", seq)
        assert until(lambda: finished(url, "s"))
    assert (completions(url, "s", GROWN), completions(url, "s", EPOCH)) == ([1, 2, 3], [1, 2, 3])


def test_a_dead_ordered_job_stops_the_later_jobs_of_its_key_and_nothing_else(url: str) -> None:
    corpora(url, "s", "t")
    with working(url, failing=frozenset({("s", 2)})), running(url):
        for name in ("s", "t"):
            for seq in (1, 2, 3):
                seal(url, name, seq)
        assert until(lambda: finished(url, "t") and (PUBLISH, 1, "succeeded") in jobs(url, "s"))
        time.sleep(0.5)  # time enough for a broken claim rule to start the third batch
        assert sorted(jobs(url, "s")) == [(GROW, 1, "succeeded"), (GROW, 2, "dead"), (GROW, 3, "queued")] + [
            (PUBLISH, 1, "succeeded")
        ]
        dead = [e for e in logged_events(url) if e["event_type"] == "pipeline.job.dead.v1"]
        assert [(e["corpus_id"], e["payload"]["job_type"], e["payload"]["scope"]["id"]) for e in dead] == [
            ("s", GROW, "2")
        ]
    with working(url), running(url), connect(url, "coordinator") as conn:  # the operator retries it
        conn.execute("SELECT pipeline.retry_job(%s)", (dead[0]["payload"]["job_id"],))
        assert until(lambda: finished(url, "s"))
    assert (completions(url, "s", GROWN), completions(url, "s", EPOCH)) == ([1, 2, 3], [1, 2, 3])
