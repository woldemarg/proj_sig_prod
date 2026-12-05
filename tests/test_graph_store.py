"""The graph schema's latent tables and read contracts, and the concept store that loads a growth run into the engine
and writes back what a batch changed (04 §5, §11)."""

import dataclasses
import json
from importlib.resources import files

import numpy as np
import pytest
from ig_graph import engine, store
from pgtest import connect, needs_database
from psycopg import errors

pytestmark = needs_database

[PARITY] = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))
CONFIG = engine.EngineConfig(**{f.name: PARITY["config"][f.name] for f in dataclasses.fields(engine.EngineConfig)})
# a threshold no row reaches, so rows are orphans; an existing concept absorbs their atoms; every step is clamped
EDGES = dataclasses.replace(
    CONFIG, min_assign_threshold=0.99, max_assign_threshold=0.99, soft_merge_low=0.9, max_centroid_step=1e-3
)
RUN = (
    "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state)"
    " VALUES (%s, 'growth:g@000000000000', 'embedding:e@000000000000', %s) RETURNING growth_run"
)
WRITTEN = "SELECT run_ordinal, xmin::text FROM graph.concepts WHERE growth_run = %s"
CREATED = "SELECT created_batch_seq FROM graph.concepts WHERE growth_run = %s ORDER BY run_ordinal"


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


def test_a_grown_run_reloads_bit_exact_in_the_engines_row_order_and_a_batch_writes_only_what_it_changed(
    db_url: str,
) -> None:
    with connect(db_url, "graph") as conn:
        conn.execute("SET enable_indexscan = off; SET enable_bitmapscan = off")  # read the heap, as for a large run
        [(run,)] = conn.execute(RUN, ("c", "active")).fetchall()
        memory, start, minted, taken = engine.ConceptStore(), 0, [], []  # minted: each concept's batch, by row
        for seq, (x, config) in enumerate(batches(), start=1):
            loaded = store.load(conn, run)
            assert arrays(loaded) == arrays(memory)
            for concepts in (loaded, memory):
                _, stats = engine.run_batch(concepts, x, list(range(start, start + len(x))), config, seq)
            taken.append(stats)
            before = dict(conn.execute(WRITTEN, (run,)).fetchall())
            store.save(conn, run, loaded, seq)
            after = dict(conn.execute(WRITTEN, (run,)).fetchall())
            changed = set(np.flatnonzero(memory.last_updated_batch == seq).tolist())
            assert {ordinal for ordinal, xmin in after.items() if before.get(ordinal) != xmin} == changed
            assert seq == 1 or set(before) - changed, "premise: a batch after the first leaves some concepts alone"
            minted += [seq] * (len(memory.chunk_counts) - len(minted))
            start += len(x)
        heap = [ordinal for ordinal, _ in conn.execute(WRITTEN, (run,))]
        assert heap != sorted(heap), "premise: updates moved rows, so only the load's order keeps the engine's"
        assert arrays(store.load(conn, run)) == arrays(memory)
        assert [seq for (seq,) in conn.execute(CREATED, (run,))] == minted
        assert len(set(minted)) > 1, "premise: a later batch minted concepts too"
        paths = [any(s["kept"] < s["extracted"] for s in taken), any(s["nearest"] for s in taken)]
        assert all(paths + [any(s["clamped"] for s in taken)]), "premise: absorption, a lone orphan, the trust region"


def test_the_read_contracts_show_the_active_growth_run_only_and_a_corpus_has_one_active_run(db_url: str) -> None:
    with connect(db_url, "graph") as conn:
        for state in ("retired", "active", "building"):
            [(run,)] = conn.execute(RUN, ("v", state)).fetchall()
            concepts = engine.ConceptStore()
            concepts.append_concepts(np.eye(2, 3, dtype=np.float32), np.array([1, 1]), 1)
            store.save(conn, run, concepts, 1)
        conn.execute(
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " SELECT corpus_id, run_ordinal, concept_id, 1, 1, 1 FROM graph.concepts WHERE corpus_id = 'v'"
        )
        conn.execute(
            "INSERT INTO graph.concept_related (concept_lo, concept_hi, weight)"
            " SELECT min(concept_id), max(concept_id), 0.5 FROM graph.concepts WHERE corpus_id = 'v'"
            " GROUP BY growth_run"
        )
        active = conn.execute(
            "SELECT c.concept_id FROM graph.concepts c JOIN graph.growth_runs r USING (growth_run)"
            " WHERE r.corpus_id = 'v' AND r.state = 'active' ORDER BY c.run_ordinal"
        ).fetchall()
        for view in ("concepts_v1", "chunk_concepts_v1"):
            query = f"SELECT concept_id FROM graph_api.{view} WHERE corpus_id = 'v' ORDER BY concept_id"
            assert conn.execute(query).fetchall() == active, view
        related = "SELECT concept_lo, concept_hi, corpus_id FROM graph_api.concept_related_v1 WHERE corpus_id = 'v'"
        assert conn.execute(related).fetchall() == [(active[0][0], active[1][0], "v")]
        with pytest.raises(errors.UniqueViolation):
            conn.execute(RUN, ("v", "active"))


def test_a_run_logs_a_batch_once_and_a_corpus_has_one_epoch_per_batch_and_more_for_other_causes(db_url: str) -> None:
    with connect(db_url, "graph") as conn:
        [(run,)] = conn.execute(RUN, ("e", "active")).fetchall()
        log = "INSERT INTO graph.growth_log (idempotency_key, growth_run, batch_seq, statistics, result)"
        log += " VALUES (%s, %s, 1, '{}', '{}')"
        conn.execute(log, ("first", run))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(log, ("second", run))
        epoch = (
            "INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, growth_run, counts, thresholds)"
            " VALUES ('e', %s, %s, 1, %s, '{}', '{}')"
        )
        for number, cause in enumerate(("batch", "consolidation", "consolidation"), start=1):
            conn.execute(epoch, (number, cause, run))
        with pytest.raises(errors.UniqueViolation):
            conn.execute(epoch, (4, "batch", run))
