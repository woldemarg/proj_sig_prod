"""Latent parity through the service path (04 §10 criteria 1 and 4; plan decision 6, layer (a)). The reference corpus,
imported from the text-free fixture in its eight batches, grows through the scheduler, the queue and the graph
handlers as the same engine grows it in memory in this process: after every batch the tables hold the centroids, the
memberships and the relations of the in-memory run, bit for bit, and the batch's epoch holds its counts. Layer (b), the
in-memory run against the committed reference, is `tools/parity/parity.py replay`.

It takes minutes, so the parity workflow runs it (`pytest -m parity`), not the gate.
"""

import json

import numpy as np
import parity
import pytest
from ig_graph import engine, epochs, latent, store
from ig_graph.snapshot import GraphSnapshot
from ig_ingestion import journal
from pgtest import connect, needs_database
from psycopg.types.json import Jsonb
from test_grow_latent import rows
from test_publish_epoch import EPOCHS, run, schedule
from test_stub_pipeline import start_graph

pytestmark = [needs_database, pytest.mark.parity]
ROWS = """
SELECT b.chunk_id, b.batch_seq, b.position FROM ingestion_api.batch_chunks_v1 b WHERE b.corpus_id = 'c' AND b.op = 'add'
"""
MEMBERS = """
SELECT m.chunk_id, c.run_ordinal, m.activation FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)
WHERE c.growth_run = %s
"""
RELATED = """
SELECT lo.run_ordinal, hi.run_ordinal, e.weight FROM graph.concept_related e
JOIN graph.concepts lo ON lo.concept_id = e.concept_lo JOIN graph.concepts hi ON hi.concept_id = e.concept_hi
WHERE lo.growth_run = %s
"""


def ordered(snapshot: GraphSnapshot) -> GraphSnapshot:
    """The snapshot with its relations by (source, target): the engine lists them in the order it finds them."""
    order = np.lexsort((snapshot.edge_tgt, snapshot.edge_src))
    edges = {name: getattr(snapshot, name)[order] for name in ("edge_src", "edge_tgt", "edge_weight")}
    return GraphSnapshot(**(vars(snapshot) | edges))


def grown(url: str, starts: list[int]) -> GraphSnapshot:
    """The active run as a snapshot in the engine's numbering: a chunk is its row of the fixture."""
    with connect(url) as conn:
        [(run_id,)] = conn.execute("SELECT growth_run FROM graph.growth_runs WHERE state = 'active'").fetchall()
        concepts = store.load(conn, run_id)
        row = {chunk: starts[seq - 1] + position for chunk, seq, position in conn.execute(ROWS)}
        members = conn.execute(MEMBERS, (run_id,)).fetchall()
        related = conn.execute(RELATED, (run_id,)).fetchall()
    acts = [{"chunk_id": row[chunk], "concept_id": ordinal, "weight": weight} for chunk, ordinal, weight in members]
    edges = [{"source": source, "target": target, "weight": weight} for source, target, weight in related]
    return ordered(GraphSnapshot.from_state(concepts.embeddings, acts, edges))


def test_the_service_path_grows_the_reference_corpus_as_the_engine_grows_it_in_memory_after_every_batch(
    url: str,
) -> None:
    profiles = json.loads(journal.PROFILES.read_text(encoding="utf-8"))
    register = "SELECT pipeline.register_profile(%s, %s, %s)"
    bind = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', %s, %s)"
    with connect(url, "coordinator") as conn:
        for profile in profiles:  # the corpus binds the parity profiles, as an operator's PUT /v1/corpora does
            [(profile_id,)] = conn.execute(register, (profile["kind"], profile["name"], Jsonb(profile["config"])))
            conn.execute(bind, (profile["kind"], profile_id))
        conn.execute(bind, ("growth", start_graph(url)))
    source = journal.fixture(parity.FIXTURE)
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", source) == list(range(1, 9))
    fixture = json.loads((parity.FIXTURE / "fixture.json").read_text(encoding="utf-8"))
    config = engine.EngineConfig(**fixture["engine"])
    memory = engine.replay(engine.ConceptStore(), source.vectors, source.batch_ends, config)
    counts, names = [], {"concepts": "concepts", "memberships": "memberships", "related_to_edges": "relations"}
    for seq, (snapshot, _) in enumerate(memory, start=1):
        schedule(url)
        assert run(url, latent.JOB)
        expected = parity.digest(ordered(snapshot))
        assert parity.digest(grown(url, [0, *source.batch_ends])) == expected, f"batch {seq}"
        schedule(url)
        assert run(url, epochs.JOB)
        counts.append({key: expected[name] for key, name in names.items()})
    published = [(row[0], row[1], row[2], row[5]) for row in rows(url, EPOCHS)]
    assert published == [(seq, "batch", seq, c) for seq, c in enumerate(counts, start=1)]
