"""The engine's concept store of a growth run, kept in `graph.concepts` (04 §11): row `i` of the engine is the concept
with `run_ordinal = i`. Centroids are float4 vectors, as the engine holds them, so the round trip is exact."""

from typing import Any

import numpy as np
import psycopg

from ig_graph.engine import ConceptStore

LOAD = """
SELECT centroid::real[], member_count, updated_batch_seq FROM graph.concepts WHERE growth_run = %s ORDER BY run_ordinal
"""
SAVE = """
INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,
                            updated_batch_seq, status)
SELECT r.corpus_id, r.growth_run, c.ordinal, c.centroid::public.vector, c.member_count, %(batch_seq)s, %(batch_seq)s,
       CASE WHEN c.member_count = 0 THEN 'dormant' ELSE 'active' END
FROM graph.growth_runs r,
     unnest(%(ordinals)s::integer[], %(centroids)s::text[], %(counts)s::bigint[]) AS c (ordinal, centroid, member_count)
WHERE r.growth_run = %(growth_run)s
ON CONFLICT (growth_run, run_ordinal) DO UPDATE
SET centroid = excluded.centroid, member_count = excluded.member_count, updated_batch_seq = excluded.updated_batch_seq,
    status = excluded.status
"""


def load(conn: psycopg.Connection[Any], growth_run: int) -> ConceptStore:
    """The run's concepts in the engine's row order; the centroids are read in binary, bit for bit."""
    concepts = ConceptStore()
    if rows := conn.execute(LOAD, (growth_run,), binary=True).fetchall():
        centroids, counts, updated = zip(*rows, strict=True)
        concepts.embeddings = np.array(centroids, dtype=np.float32)
        concepts.chunk_counts = np.array(counts, dtype=np.int64)
        concepts.last_updated_batch = np.array(updated, dtype=np.int64)
    return concepts


def save(conn: psycopg.Connection[Any], growth_run: int, concepts: ConceptStore, batch_seq: int) -> None:
    """Write the concepts that batch `batch_seq` minted or changed: those stamped with the batch, as the engine stamps
    each concept it pulls or mints. A caller that changes a concept itself (a retirement) stamps it too. A concept
    without members is `dormant` (04 §7.4). A float4 written as the decimal of its double reads back as the same
    float4."""
    rows = np.flatnonzero(concepts.last_updated_batch == batch_seq)
    conn.execute(
        SAVE,
        {
            "growth_run": growth_run,
            "batch_seq": batch_seq,
            "ordinals": rows.tolist(),
            "centroids": [str(centroid) for centroid in concepts.embeddings[rows].tolist()],
            "counts": concepts.chunk_counts[rows].tolist(),
        },
    )
