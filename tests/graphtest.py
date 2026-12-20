"""The graph service on a seeded database (the `url` fixture): the engine's parity configuration and synthetic batches,
documents written and sealed for growth, graph workers with the real or the stub handlers."""

import contextlib
import dataclasses
import json
import threading
import time
from collections.abc import Iterator
from importlib.resources import files
from typing import Any

import numpy as np
from contracts import validate
from fastapi.testclient import TestClient
from ig_common.profiles import profile_set, register
from ig_common.worker import Handler, JobFailed, Task, Worker
from ig_coordinator import api, scheduler
from ig_coordinator.rules import EPOCH, GROWN
from ig_graph import engine, latent, store
from ig_graph.__main__ import HANDLERS
from ingestiontest import OPERATOR, add, seal, supersede
from pgtest import connect, role_url, rows
from pipelinetest import GROW, PUBLISH, Crash
from psycopg.types.json import Jsonb

PARITY = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))[0]  # growth, first
CONFIG = engine.EngineConfig(**{f.name: PARITY["config"][f.name] for f in dataclasses.fields(engine.EngineConfig)})
# a threshold no row reaches, so rows are orphans; an existing concept absorbs their atoms; every step is clamped
EDGES = dataclasses.replace(
    CONFIG, min_assign_threshold=0.99, max_assign_threshold=0.99, soft_merge_low=0.9, max_centroid_step=1e-3
)


def arrays(concepts: engine.ConceptStore) -> list[tuple[str, tuple[int, ...], bytes]]:
    """Each array of a store as dtype, shape and bytes: equal means bit-exact."""
    return [(a.dtype.str, a.shape, a.tobytes()) for a in vars(concepts).values()]


def batches(dim: int = 32) -> list[tuple[np.ndarray, engine.EngineConfig]]:
    """Unit rows around four random centres: three at the cold start, then batches that touch some concepts only;
    last, under `EDGES`, orphans that an existing concept absorbs and a lone orphan."""
    rng = np.random.default_rng(0)
    centres = rng.normal(size=(4, dim))

    def rows(*around: int) -> np.ndarray:
        x = np.vstack([centres[c] + rng.normal(0, 0.3, (6, dim)) for c in around])
        return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)

    grown = [(rows(0, 1, 2), CONFIG), (rows(0), CONFIG), (rows(3, 1), CONFIG), (rows(2), CONFIG)]
    return [*grown, (rows(1), EDGES), (rows(0)[:1], EDGES)]


FIRST, SECOND, *LATER = [x for x, config in batches() if config == CONFIG]  # later batches touch some concepts
BRIDGE = FIRST[6] + FIRST[12]  # between two clusters: the second batch gives this row two concepts
ROWS = [FIRST, np.vstack([SECOND, BRIDGE / np.linalg.norm(BRIDGE)]).astype(np.float32), *LATER]
CENTRES = np.random.default_rng(1).normal(size=(3, 32))
MEAN = np.random.default_rng(2).normal(0, 0.02, 32)  # a script's mean, shorter than a row as a real one is
ABSOLUTE = next(p["config"] for p in profile_set("ig_graph") if p["kind"] == "structural")
REQUEUE = "UPDATE pipeline.jobs SET status = 'queued', available_at = now(), result = NULL WHERE job_type = %s"
SET_VECTOR = "UPDATE ingestion.chunk_vectors SET vector = %s WHERE corpus_id = 'c' AND chunk_id = %s"
EPOCHS = """
SELECT epoch, cause, through_batch_seq, growth_run, structural_profile, counts, thresholds FROM graph_api.epochs_v1
ORDER BY epoch
"""


def around(centre: int, seed: int, count: int = 6) -> np.ndarray:
    """`count` unit rows around one of `CENTRES`."""
    x = CENTRES[centre] + np.random.default_rng(seed).normal(0, 0.3, (count, CENTRES.shape[1]))
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


def write(
    url: str, *documents: tuple[str, np.ndarray] | tuple[str, np.ndarray, list[str]], version: int = 1
) -> list[int]:
    """Each document ready as `version` (superseding the version before), a chunk per row with that row as its vector
    and, if given, a text per row; the chunks' ids in the order of their positions in the next batch."""
    chunks = []
    with connect(url, "ingestion") as conn:
        for name, vectors, *texts in documents:
            axes, given = [0] * len(vectors), texts[0] if texts else None
            ids = (
                add(conn, name, axes, texts=given)
                if version == 1
                else supersede(conn, name, axes, version, texts=given)
            )
            for chunk, row in zip(ids, vectors, strict=True):
                conn.execute(SET_VECTOR, (str(row.tolist()), chunk))
            chunks += ids
    return chunks


def rebind(url: str, growth: str, name: str, **changes: Any) -> str:
    """The corpus binds instead another growth profile, `name`: the settings of `growth` with `changes`. Its id."""
    with connect(url, "coordinator") as conn:
        [(config,)] = conn.execute("SELECT config FROM pipeline.profiles WHERE profile_id = %s", (growth,)).fetchall()
        register = "SELECT pipeline.register_profile('growth', %s, %s)"
        [(other,)] = conn.execute(register, (name, Jsonb(config | changes))).fetchall()
        conn.execute("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'growth'", (other,))
    return str(other)


SCRIPT_MEANS = {"LATIN": MEAN.tolist(), "CYRILLIC": (-MEAN).tolist()}  # a growth profile's (04 §3.3, step 3c)
ADAPTIVE = {"script_means": SCRIPT_MEANS, "prior_strength_rows": 4.0, "centring_shift_threshold": 0.16}


def latin(vectors: np.ndarray, mean: np.ndarray = MEAN) -> np.ndarray:
    """Rows of Latin texts as a growth under `SCRIPT_MEANS` reads them: less the Latin mean, at unit length."""
    y = np.asarray(vectors, dtype=np.float64) - mean
    return y / np.linalg.norm(y, axis=-1, keepdims=True)


def read_on(url: str) -> np.ndarray:
    """The Latin mean the active run's growth reads rows on: its own under adaptive centring, else its profile's."""
    [(means,)] = rows(url, "SELECT script_means FROM graph.growth_runs WHERE state = 'active'")
    return np.array(means["LATIN"]) if means else MEAN


def moved(url: str) -> None:
    """A move of the active run's frame as step 10 commits one (04 §3.3, step 3c): its means and every centroid."""
    shift = np.random.default_rng(7).normal(0, 0.05, MEAN.shape)
    with connect(url) as admin, admin.transaction():
        [(run_id, means)] = admin.execute(
            "SELECT growth_run, script_means FROM graph.growth_runs WHERE state = 'active'"
        )
        means = {name: (np.array(mean) + shift).tolist() for name, mean in means.items()}
        admin.execute("UPDATE graph.growth_runs SET script_means = %s WHERE growth_run = %s", (Jsonb(means), run_id))
        shifted = "UPDATE graph.concepts SET centroid = centroid + %s::public.vector WHERE growth_run = %s"
        admin.execute(shifted, (str(shift.tolist()), run_id))


def switched(url: str) -> None:
    """A regrow's switch before its epoch is published (04 §7.7): the active run retired, and another one active with
    a copy of its frame and its concepts."""
    with connect(url) as admin, admin.transaction():
        retire = "UPDATE graph.growth_runs SET state = 'retired' WHERE state = 'active' RETURNING growth_run"
        [(old,)] = admin.execute(retire).fetchall()
        copy = """
        INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state, applied_batch_seq,
                                       script_stats, script_means, shifts)
        SELECT corpus_id, growth_profile, embedding_profile, 'active', applied_batch_seq, script_stats, script_means,
               shifts
        FROM graph.growth_runs WHERE growth_run = %s RETURNING growth_run
        """
        [(new,)] = admin.execute(copy, (old,)).fetchall()
        admin.execute(
            "INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,"
            " updated_batch_seq, status) SELECT corpus_id, %s, run_ordinal, centroid, member_count, created_batch_seq,"
            " updated_batch_seq, status FROM graph.concepts WHERE growth_run = %s",
            (new, old),
        )


def schedule(url: str) -> None:
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")


def started(url: str, kind: str, profile: str) -> str:
    """A campaign of `kind` on corpus `c` to `profile`, started by an operator; its id."""
    with TestClient(api.create(role_url(url, "coordinator"))) as client:
        response = client.post("/v1/corpora/c/campaigns", json={"kind": kind, "to_profile": profile}, headers=OPERATOR)
    assert response.status_code == 202, response.text
    return str(response.json()["campaign_id"])


def sealed(url: str) -> int:
    """The corpus's pending changes sealed as its next batch, and a scheduler pass that queues its growth."""
    with connect(url, "ingestion") as conn:
        sealing = seal(conn, "c")
    schedule(url)
    assert sealing is not None
    return sealing[1]


def run(url: str, job_type: str = latent.JOB) -> bool:
    """One job of this type, if one is claimable, by a graph worker that validates its jobs and events."""
    with Worker(role_url(url, "graph"), "graph", {job_type: HANDLERS[job_type]}, validate=validate) as worker:
        return worker.run_once()


def loaded(url: str) -> engine.ConceptStore:
    with connect(url) as conn:
        [(growth_run,)] = conn.execute("SELECT growth_run FROM graph.growth_runs WHERE state = 'active'").fetchall()
        return store.load(conn, growth_run)


def jobs(url: str, job_type: str = latent.JOB) -> list[tuple[str, int, str | None]]:
    """The jobs of this type; a scheduler pass after a growth also queues the batch's epoch."""
    query = "SELECT status, attempt, error->>'code' FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
    return rows(url, query, job_type)


def tables(url: str) -> list[list[tuple[Any, ...]]]:
    """Every row of the latent layer's tables, in a fixed order."""
    names = ("growth_runs", "concepts", "chunk_concepts", "concept_related", "growth_log", "pending_changes")
    return [rows(url, f"SELECT * FROM graph.{name} ORDER BY 1, 2, 3") for name in names]


def start_graph(url: str) -> str:
    """What the graph service does at start-up (09 §3.1): register its default profile sets, as `graph`; the parity
    growth profile's id, `profiles.json`'s first."""
    with connect(url, "graph") as conn:
        return register(conn, "ig_graph")[0]


def stubs(*failing: tuple[str, int]) -> dict[str, Handler]:
    """Stub handlers of `graph.grow_latent` and `graph.publish_epoch`, which emit the events of 10 §6 and write nothing
    else; a growth job of a (corpus, batch) in `failing` fails for good."""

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


@contextlib.contextmanager
def working(url: str, handlers: dict[str, Handler], count: int = 3, role: str = "graph") -> Iterator[None]:
    """`count` workers of `handlers` on threads, as `role`, polling every 20 ms; stopped on exit. A crash leaves its
    worker's `with`, so its connection closes and its transaction rolls back, as when its process dies."""
    stop = threading.Event()

    def work() -> None:
        with contextlib.suppress(Crash), Worker(role_url(url, role), role, handlers, validate=validate) as worker:
            worker.run(stop, 0.02)

    threads = [threading.Thread(target=work) for _ in range(count)]
    for thread in threads:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        for thread in threads:
            thread.join(60)
    assert not any(thread.is_alive() for thread in threads)
