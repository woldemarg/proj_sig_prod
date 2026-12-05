"""09 §11 on the graph's real handlers (plan WP2.4).

The end-to-end row: a three-batch corpus runs to its three epochs with every job `succeeded` while each process is
stopped abruptly once: the sealer before its commit, the scheduler in the middle of a pass, and a graph worker inside
its write transaction, whose job the other worker then runs. Batches 2 and 3 are queued together, so their jobs'
order is the claim's doing. With the scheduler stopped the queued growths still run, and once it is back their epochs
follow (criterion 1); the completion events of each ordered job type are in batch order (criterion 2). A batch applied
twice changes nothing, and the run ends in the state the engine grows in memory.

Criterion 3: a dead growth stops the later growths of its corpus, and the publication of an earlier batch still runs."""

import pytest
from ig_common.worker import Worker
from ig_coordinator import scheduler
from ig_graph import engine, epochs, latent, store
from ig_graph.__main__ import HANDLERS
from ig_graph.snapshot import GraphSnapshot
from ig_ingestion import sealing
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import logged_events, running, until
from test_graph_store import CONFIG, arrays
from test_grow_latent import REQUEUE, ROWS, loaded, tables, write
from test_ingestion_store import seal
from test_stub_pipeline import working
from test_worker import Crash, once, reclaim

pytestmark = needs_database
JOBS = "SELECT job_type, scope->>'id', status, attempt FROM pipeline.jobs ORDER BY job_type, (scope->>'id')::int"
GROWTH = "SELECT job_id FROM pipeline.jobs WHERE job_type = 'graph.grow_latent' AND scope->>'id' = %s"


def published(url: str, count: int) -> bool:
    return until(lambda: len(rows(url, "SELECT epoch FROM graph.epochs")) == count, 60)


def test_three_batches_reach_their_epochs_through_the_real_handlers_with_each_process_stopped_once(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory, activations, counts = engine.ConceptStore(), [], []

    def written(seq: int) -> None:
        """Batch `seq` written, and grown in memory with the counts its epoch must hold."""
        acts, _ = engine.run_batch(memory, ROWS[seq - 1], write(url, (f"d{seq}", ROWS[seq - 1])), CONFIG, seq)
        activations.extend(acts)
        edges = engine.calculate_knn_topology(memory.embeddings, CONFIG)
        members = len(GraphSnapshot.from_state(memory.embeddings, activations, edges).act_chunk)
        counts.append({"concepts": len(memory.chunk_counts), "memberships": members, "related_to_edges": len(edges)})

    with working(url, HANDLERS, 2):
        written(1)
        with running(url), connect(url, "ingestion") as conn:
            seal(conn, "c")
            assert published(url, 1)

        written(2)  # the sealer stops before its commit; then batches 2 and 3 are sealed with the scheduler stopped
        with pytest.raises(Crash), connect(url, "ingestion") as dropped, dropped.transaction():
            sealing.seal(dropped, "c", None)
            raise Crash
        assert rows(url, "SELECT count(*) FROM ingestion.batches") == [(1,)]
        with connect(url, "ingestion") as conn:
            assert seal(conn, "c") is not None
        written(3)
        with connect(url, "ingestion") as conn:
            assert seal(conn, "c") is not None

        with monkeypatch.context() as patched:  # the scheduler stops in the middle of its pass, before its commit
            stopped = once(patched, scheduler, "evaluate")
            with running(url):
                assert stopped.wait(10)
        assert rows(url, "SELECT count(*) FROM pipeline.jobs WHERE job_type = %s", latent.JOB) == [(1,)]

        with monkeypatch.context() as patched:  # a graph worker stops inside its write transaction
            died = once(patched, store, "save")
            with running(url):
                assert died.wait(60)
        with connect(url) as admin:  # its lease runs out: a pass would reclaim it after 240 s
            [(job_id,)] = admin.execute(GROWTH, ("2",)).fetchall()
            reclaim(admin, job_id)
            admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
        done = [(latent.JOB, str(seq), "succeeded") for seq in (1, 2, 3)]
        assert until(lambda: [row[:3] for row in rows(url, JOBS) if row[0] == latent.JOB] == done, 60)
        assert len(rows(url, "SELECT epoch FROM graph.epochs")) == 1  # nothing queues a publication meanwhile
        with running(url):
            assert published(url, 3)

        before, events = tables(url), logged_events(url)
        with connect(url) as admin:  # batch 3's growth delivered again
            admin.execute(REQUEUE + " AND scope->>'id' = '3'", (latent.JOB,))
        assert until(lambda: (latent.JOB, "3", "succeeded", 2) in rows(url, JOBS), 60)
    assert (tables(url), logged_events(url)) == (before, events)
    assert arrays(loaded(url)) == arrays(memory)
    epoch_rows = rows(url, "SELECT epoch, cause, through_batch_seq, counts FROM graph.epochs ORDER BY epoch")
    assert epoch_rows == [(seq, "batch", seq, c) for seq, c in enumerate(counts, start=1)]
    order = {"graph.latent.grown.v1": "batch_seq", epochs.PUBLISHED: "through_batch_seq"}
    for event_type, key in order.items():
        assert [e["payload"][key] for e in events if e["event_type"] == event_type] == [1, 2, 3]
    grows = [(latent.JOB, str(seq), "succeeded", attempt) for seq, attempt in ((1, 1), (2, 2), (3, 2))]
    assert rows(url, JOBS) == grows + [(epochs.JOB, str(seq), "succeeded", 1) for seq in (1, 2, 3)]


def test_a_dead_growth_stops_the_later_growths_of_its_corpus_and_nothing_else(url: str, growth: str) -> None:
    for seq in (1, 2, 3):
        [chunk, *_] = write(url, (f"d{seq}", ROWS[seq - 1]))
        with connect(url, "ingestion") as conn:
            if seq == 2:  # batch 2's growth fails for good (`not_found`)
                conn.execute("DELETE FROM ingestion.chunk_vectors WHERE chunk_id = %s", (chunk,))
            seal(conn, "c")
    with working(url, HANDLERS, 2), running(url):
        assert published(url, 1)
        assert until(lambda: (latent.JOB, "2", "dead", 1) in rows(url, JOBS), 60)
    with Worker(role_url(url, "graph"), "graph", HANDLERS) as worker:
        assert not worker.run_once()  # batch 3's growth waits behind the dead one
    assert rows(url, JOBS) == [
        (latent.JOB, "1", "succeeded", 1),
        (latent.JOB, "2", "dead", 1),
        (latent.JOB, "3", "queued", 0),
        (epochs.JOB, "1", "succeeded", 1),
    ]
