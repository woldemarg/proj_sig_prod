"""09 §11 on the real handlers of both graph branches, of the entity service, of analytics and of the passports, with
the `stub` model (plans WP3.12, WP6.9 and WP7.5, the Stage 3, Stage 6 and Stage 7 gates).

The end-to-end row: a three-batch corpus with every layer runs to its three epochs and a run on the third, with every
job `succeeded`, while each process is stopped once (`pipelinetest.once`, a `Crash` in one thread: the process's other
worker threads go on): the sealer before its commit, the scheduler in the middle of a pass, and the resolver, the
structural build and the run inside their write transactions, and the concept refresh after its first node and the
community refresh after its first level, whose jobs another worker then runs. It ends where an undisturbed run ends:
its latent layer as the engine grows it in memory, its links and structural counters as those of an entity-only twin
run one job at a time, one succeeded run on the last epoch with every active concept in one level-1 community, and a
passport for every active concept and every community of that run (PL-53: not the number of runs or of refresh jobs,
which depends on timing). A batch resolved and built twice changes
nothing, the completion events of each ordered job type are in batch order (criterion 2), and the progress contract
shows each batch's stages (criterion 4).

Criterion 3: a dead resolution stops the later resolutions of its corpus and the builds that wait for them, and
nothing else."""

from typing import Any

import pytest
from descriptiontest import CONFIG as PASSPORT
from descriptiontest import HANDLERS as DESCRIPTION
from entitytest import NAMED, STUB, bound, document, settle
from entitytest import sealed as sealed_in
from graphtest import ABSOLUTE, CONFIG, REQUEUE, around, arrays, loaded, working, write
from graphtest import sealed as sealed_c
from graphtest import tables as latent_tables
from ig_analytics import run as analytics
from ig_common.profiles import profile_set
from ig_common.worker import Worker
from ig_coordinator import scheduler
from ig_description import communities, concepts
from ig_entity import extract, resolve
from ig_graph import engine, epochs, latent, structural
from ig_graph.__main__ import HANDLERS
from ig_graph.snapshot import GraphSnapshot
from ig_ingestion import sealing
from ingestiontest import seal
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import Crash, bind, logged_events, once, reclaim, running, until

pytestmark = needs_database
GRAPH = HANDLERS | {structural.JOB: structural.build}
ENTITY = {extract.JOB: extract.handler(STUB, 16), resolve.JOB: resolve.resolve}
ANALYTICS = {analytics.JOB: analytics.handler(30, 3)}
[DEMO] = profile_set("ig_analytics")
NAMES = [
    ["Ada Ito met Bo Lund.", "Ito walked home.", "Bo Lund waits."],
    ["Ada Ito and Cy Dee sail.", "Cy Dee rests.", "Bo Lund calls Cy Dee."],
    ["Ada Ito, Bo Lund and Cy Dee meet.", "Eli Fox arrives.", "Eli Fox and Ito."],
]
JOBS = """
SELECT job_type, scope->>'id', status, attempt FROM pipeline.jobs WHERE corpus_id = %s
ORDER BY job_type, length(scope->>'id'), scope->>'id'  -- a batch or an epoch by number; a run's id
"""
JOB_OF = "SELECT job_id FROM pipeline.jobs WHERE corpus_id = 'c' AND job_type = %s AND scope->>'id' = %s"
BUILT = "SELECT batch_seq, counts FROM graph.structural_log WHERE corpus_id = %s ORDER BY batch_seq"
STREAMS = """
SELECT a.epoch, c.run_id = r.run_id, r.based_on_epoch FROM description.applied a, description.applied c,
     analytics_api.runs_v1 r
WHERE (a.corpus_id, a.stream) = ('c', 'concepts') AND (c.corpus_id, c.stream) = ('c', 'communities')
  AND r.corpus_id = 'c' AND r.current
"""  # each passport stream's marker: the last epoch, and the current run on it (06 §10 criterion 1)
LAYERS = (
    *(f"entity.{name}" for name in ("entities", "forms", "links", "link_changes", "applied", "mentions")),
    *(f"graph.{name}" for name in ("entity_nodes", "chunk_entities", "entity_comention", "structural_state")),
    "graph.structural_log",
)


def texts(seq: int, corpus: str = "c") -> list[str]:
    """Batch `seq`'s document: three texts with names for the `stub` model, three plain ones of its corpus."""
    return NAMES[seq - 1] + [f"plain row {corpus} {seq} {i}." for i in range(3)]


def published(url: str, count: int) -> bool:
    return until(lambda: len(rows(url, "SELECT epoch FROM graph.epochs")) == count, 60)


def done(url: str) -> bool:
    return {status for _, _, status, _ in rows(url, JOBS, "c")} == {"succeeded"}


def snapshot(url: str) -> list[Any]:
    """Every row of the entity and structural tables and of the latent layer, and the event log."""
    entity_and_structural = [sorted(rows(url, f"SELECT * FROM {name}"), key=repr) for name in LAYERS]
    return [entity_and_structural, latent_tables(url), logged_events(url)]


def lease_expired(url: str, job_type: str, seq: str) -> None:
    """The stopped job's lease runs out and the scheduler reclaims it (a pass would, after 240 s)."""
    with connect(url) as admin:
        [(job_id,)] = admin.execute(JOB_OF, (job_type, seq)).fetchall()
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))


def test_three_batches_with_every_layer_reach_their_epochs_with_each_process_stopped_once(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bound(url, structural=ABSOLUTE)
    bind(url, name="a", analytics=DEMO["config"], passport=dict(PASSPORT))
    memory, activations, counts = engine.ConceptStore(), [], []

    def written(seq: int) -> None:
        """Batch `seq`'s document ready in `c`, and grown in memory with the latent counts its epoch must hold."""
        vectors = around(seq % 3, seq)
        acts, _ = engine.run_batch(memory, vectors, write(url, (f"d{seq}", vectors, texts(seq))), CONFIG, seq)
        activations.extend(acts)
        edges = engine.calculate_knn_topology(memory.embeddings, CONFIG)
        members = len(GraphSnapshot.from_state(memory.embeddings, activations, edges).act_chunk)
        counts.append({"concepts": len(memory.chunk_counts), "memberships": members, "related_to_edges": len(edges)})

    analysing = working(url, ANALYTICS, 2, role="analytics")
    describing = working(url, DESCRIPTION, 3, role="description")  # two of them are stopped
    with working(url, GRAPH, 2), working(url, ENTITY, 2, role="entity"), analysing, describing:
        written(1)
        with monkeypatch.context() as patched:  # epoch 1's concept refresh stops after its first node
            refreshed = once(patched, concepts, "refreshed")
            with running(url), connect(url, "ingestion") as conn:
                seal(conn, "c")
                assert published(url, 1)
                assert refreshed.wait(60)
        lease_expired(url, concepts.JOB, "1")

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
        assert rows(url, "SELECT count(*) FROM pipeline.jobs WHERE job_type = %s", extract.JOB) == [(1,)]

        for owner, name, job_type in ((resolve, "_append", resolve.JOB), (structural, "_apply", structural.JOB)):
            with monkeypatch.context() as patched:  # batch 2's resolution, then its build, stop inside the write
                died = once(patched, owner, name)
                with running(url):
                    assert died.wait(60)
            lease_expired(url, job_type, "2")
        with monkeypatch.context() as patched:  # a run stops inside its write, whichever epoch it reached
            died = once(patched, analytics, "write")
            with running(url):
                assert published(url, 3)
                assert died.wait(60)
        stopped = "SELECT scope->>'id' FROM pipeline.jobs WHERE job_type = %s AND status = 'running'"
        [(scope,)] = rows(url, stopped, analytics.JOB)
        lease_expired(url, analytics.JOB, scope)
        with monkeypatch.context() as patched:  # a community refresh stops after its first level
            died = once(patched, communities, "levelled")
            with running(url):
                assert died.wait(60)
        [(scope,)] = rows(url, stopped, communities.JOB)
        lease_expired(url, communities.JOB, scope)
        with running(url):  # every job done, and the last jobs, which those done may have yet to enqueue
            assert until(lambda: done(url) and rows(url, STREAMS) == [(3, True, 3)], 60)

        before = snapshot(url)  # batch 3 resolved and built again
        with connect(url) as admin:
            for job_type in (resolve.JOB, structural.JOB):
                admin.execute(REQUEUE + " AND scope->>'id' = '3'", (job_type,))
        repeated = [(resolve.JOB, "3", "succeeded", 2), (structural.JOB, "3", "succeeded", 2)]
        assert until(lambda: set(repeated) <= set(rows(url, JOBS, "c")), 60)
    assert snapshot(url) == before

    bound(url, corpus="d", structural=ABSOLUTE)  # the twin: the same texts, one job at a time, nothing stopped
    for seq in (1, 2, 3):
        document(url, f"d{seq}", texts(seq), corpus="d")
        sealed_in(url, "d")
        settle(url, corpora=("d",))
    assert set(rows(url, NAMED, "c")) == set(rows(url, NAMED, "d"))
    built = rows(url, BUILT, "c")
    assert built == rows(url, BUILT, "d")
    assert arrays(loaded(url)) == arrays(memory)
    epoch_rows = rows(url, "SELECT epoch, cause, through_batch_seq, counts FROM graph.epochs ORDER BY epoch")
    assert epoch_rows == [(seq, "batch", seq, c | b) for seq, c, (_, b) in zip((1, 2, 3), counts, built, strict=True)]

    events = logged_events(url)
    order = {resolve.RESOLVED: "batch_seq", structural.BUILT: "batch_seq", epochs.PUBLISHED: "through_batch_seq"}
    for event_type, key in order.items():
        found = [e["payload"][key] for e in events if e["event_type"] == event_type and e["corpus_id"] == "c"]
        assert found == [1, 2, 3], event_type
    twice = {(job_type, seq) for job_type in (resolve.JOB, structural.JOB) for seq in (2, 3)}  # stopped, repeated
    expected = [
        (job_type, str(seq), "succeeded", 2 if (job_type, seq) in twice else 1)
        for job_type in sorted((extract.JOB, resolve.JOB, structural.JOB, latent.JOB, epochs.JOB))
        for seq in (1, 2, 3)
    ]
    timed = (analytics.JOB, concepts.JOB, communities.JOB)  # how many of these depends on timing (PL-53)
    assert [row for row in rows(url, JOBS, "c") if row[0] not in timed] == expected
    [(run_id, epoch)] = rows(url, "SELECT run_id, based_on_epoch FROM analytics_api.runs_v1 WHERE current")
    active = "SELECT concept_id FROM graph_api.concepts_v1 WHERE corpus_id = 'c' AND status = 'active' ORDER BY 1"
    members = "SELECT concept_id FROM analytics_api.community_members_v1 WHERE run_id = %s ORDER BY 1"
    assert epoch == 3 and rows(url, members, run_id) == rows(url, active)
    held = (
        "SELECT 'community:' || community_id FROM analytics_api.communities_v1 WHERE run_id = %s AND status = 'active'"
    )
    nodes = {f"concept:{c}" for (c,) in rows(url, active)} | {node for (node,) in rows(url, held, run_id)}
    assert {node for (node,) in rows(url, "SELECT node_ref FROM description.passports")} == nodes
    bases = "SELECT DISTINCT basis->>'run_id' FROM description.passports WHERE node_ref LIKE 'community:%%'"
    assert rows(url, bases) == [(str(run_id),)]
    progress = rows(url, "SELECT batch_seq, job_type, status FROM pipeline_api.batch_progress_v1 WHERE corpus_id = 'c'")
    stages = (extract.JOB, resolve.JOB, structural.JOB, latent.JOB)
    assert {(seq, stage, "succeeded") for seq in (1, 2, 3) for stage in stages} <= set(progress)


def test_a_dead_resolution_stops_the_later_resolutions_and_builds_of_its_corpus_and_nothing_else(
    url: str, growth: str
) -> None:
    bound(url, structural=ABSOLUTE)
    bound(url, corpus="d", structural=ABSOLUTE)
    for seq in (1, 2, 3):
        write(url, (f"d{seq}", around(seq % 3, seq), texts(seq)))
        sealed_c(url)
        document(url, f"d{seq}", texts(seq, "d"), corpus="d")
        sealed_in(url, "d")
    with Worker(role_url(url, "entity"), "entity", {extract.JOB: ENTITY[extract.JOB]}) as extractor:
        while extractor.run_once():
            pass
    with connect(url) as admin:  # batch 2 of `c` lost a text's mention row: its resolution fails for good
        gone = admin.execute("DELETE FROM entity.mentions WHERE text_hash = ingestion.utf8_sha256(%s)", (texts(2)[3],))
        assert gone.rowcount == 1

    with working(url, GRAPH, 2), working(url, ENTITY, 2, role="entity"), running(url):
        assert until(lambda: (resolve.JOB, "2", "dead", 1) in rows(url, JOBS, "c"), 60)
        assert until(lambda: {status for _, _, status, _ in rows(url, JOBS, "d")} == {"succeeded"}, 60)
        assert until(lambda: (latent.JOB, "3", "succeeded", 1) in rows(url, JOBS, "c"), 60)
        assert published(url, 1)
    with Worker(role_url(url, "entity"), "entity", ENTITY) as worker:
        assert not worker.run_once()  # batch 3's resolution waits behind the dead one
    assert rows(url, JOBS, "c") == [
        *[(extract.JOB, str(seq), "succeeded", 1) for seq in (1, 2, 3)],
        (resolve.JOB, "1", "succeeded", 1),
        (resolve.JOB, "2", "dead", 1),
        (resolve.JOB, "3", "queued", 0),
        (structural.JOB, "1", "succeeded", 1),
        *[(latent.JOB, str(seq), "succeeded", 1) for seq in (1, 2, 3)],
        (epochs.JOB, "1", "succeeded", 1),
    ]
    assert len(rows(url, JOBS, "d")) == 9
