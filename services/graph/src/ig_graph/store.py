"""The engine's concept store of a growth run, kept in `graph.concepts` (04 §11): row `i` of the engine is the concept
with `run_ordinal = i`. Centroids are float4 vectors, as the engine holds them, so the round trip is exact. Under
adaptive centring a concept also keeps its anchor's scale (float8) and its shares of the scripts (float4), likewise
exact."""

from typing import Any

import numpy as np
import psycopg

from ig_graph.engine import ConceptStore

PAGE = 1_000  # concepts a statement rewrites after a move: about 22 MiB of text at 1,024 dimensions
LOAD = """
SELECT centroid::real[], member_count, updated_batch_seq FROM graph.concepts WHERE growth_run = %s ORDER BY run_ordinal
"""
ANCHORS = "SELECT anchor_scale, script_shares FROM graph.concepts WHERE growth_run = %s ORDER BY run_ordinal"
SAVE = """
INSERT INTO graph.concepts (corpus_id, growth_run, run_ordinal, centroid, member_count, created_batch_seq,
                            updated_batch_seq, status, anchor_scale, script_shares)
SELECT r.corpus_id, r.growth_run, c.ordinal, c.centroid::public.vector, c.member_count, %(batch_seq)s, %(batch_seq)s,
       CASE WHEN c.member_count = 0 THEN 'dormant' ELSE 'active' END, c.scale, c.shares::real[]
FROM graph.growth_runs r,
     unnest(%(ordinals)s::integer[], %(centroids)s::text[], %(counts)s::bigint[], %(scales)s::float8[],
            %(shares)s::text[]) AS c (ordinal, centroid, member_count, scale, shares)
WHERE r.growth_run = %(growth_run)s
ON CONFLICT (growth_run, run_ordinal) DO UPDATE
SET centroid = excluded.centroid, member_count = excluded.member_count, updated_batch_seq = excluded.updated_batch_seq,
    status = excluded.status, anchor_scale = excluded.anchor_scale, script_shares = excluded.script_shares
"""
MOVED = """
UPDATE graph.concepts c SET centroid = m.centroid::public.vector, anchor_scale = m.scale
FROM unnest(%(ordinals)s::integer[], %(centroids)s::text[], %(scales)s::float8[]) AS m (ordinal, centroid, scale)
WHERE (c.growth_run, c.run_ordinal) = (%(growth_run)s, m.ordinal)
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


def anchors(conn: psycopg.Connection[Any], growth_run: int, scripts: int) -> tuple[np.ndarray, np.ndarray]:
    """An adaptively centred run's shares (concepts × `scripts`, float32) and anchors' scales, in the engine's row
    order."""
    rows = conn.execute(ANCHORS, (growth_run,), binary=True).fetchall()
    shares = np.array([shares for _, shares in rows], dtype=np.float32).reshape(len(rows), scripts)
    return shares, np.array([scale for scale, _ in rows], dtype=np.float64)


def save(
    conn: psycopg.Connection[Any],
    growth_run: int,
    concepts: ConceptStore,
    batch_seq: int,
    shares: np.ndarray | None = None,
    scales: np.ndarray | None = None,
) -> None:
    """Write the concepts that batch `batch_seq` minted or changed: those stamped with the batch, as the engine stamps
    each concept it pulls or mints. A caller that changes a concept itself (a retirement) stamps it too. A concept
    without members is `dormant` (04 §7.4). A float4 written as the decimal of its double reads back as the same
    float4. Under adaptive centring, each one's `shares` and `scales` row too."""
    rows = np.flatnonzero(concepts.last_updated_batch == batch_seq)
    held: list[Any] = [None] * len(rows)
    given: list[Any] = [None] * len(rows)
    if shares is not None and scales is not None:
        held, given = scales[rows].tolist(), [f"{{{','.join(map(str, p))}}}" for p in shares[rows].tolist()]
    conn.execute(
        SAVE,
        {
            "growth_run": growth_run,
            "batch_seq": batch_seq,
            "ordinals": rows.tolist(),
            "centroids": [str(centroid) for centroid in concepts.embeddings[rows].tolist()],
            "counts": concepts.chunk_counts[rows].tolist(),
            "scales": held,
            "shares": given,
        },
    )


def moved(
    conn: psycopg.Connection[Any], growth_run: int, concepts: ConceptStore, scales: np.ndarray, batch_seq: int
) -> None:
    """After a move of the run's means (04 §7.2, step 3c): the centroid and the scale of every concept that batch
    `batch_seq` did not stamp, in pages of `PAGE`, its `updated_batch_seq` untouched, so that a reader refreshes only
    what the batch touched; `save` writes the stamped ones."""
    rows = np.flatnonzero(concepts.last_updated_batch != batch_seq)
    for start in range(0, len(rows), PAGE):
        page = rows[start : start + PAGE]
        centroids = [str(centroid) for centroid in concepts.embeddings[page].tolist()]
        named = {"growth_run": growth_run, "ordinals": page.tolist(), "centroids": centroids}
        conn.execute(MOVED, named | {"scales": scales[page].tolist()})
