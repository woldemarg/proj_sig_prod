"""Adaptive centring in a growth run (04 §3.3, step 3c; §7.2): the trust region's cut that a concept's shares follow,
learned from the engine's own update (`ig_common.centring` holds the rest of the rule)."""

import numpy as np
from ig_common.centring import TINY

from ig_graph.engine import ConceptStore, EngineConfig, clamp_steps


def trust(
    cfg: EngineConfig, centroids: np.ndarray, counts: np.ndarray, pulls: list[tuple[int, np.ndarray]], batch: int
) -> tuple[np.ndarray, np.ndarray]:
    """A batch's trust-region cut per concept it started with (`t`: 1, or `max_centroid_step` over the step) and the
    centroids it leaves them: the batch's pulls, (concept, row) in the engine's order, replayed through the engine's own
    update and `clamp_steps` on a copy of the store as the batch found it (`centroids`, `counts`)."""
    copy = ConceptStore()
    copy.embeddings, copy.chunk_counts = centroids.copy(), counts.copy()
    copy.last_updated_batch = np.zeros(len(counts), dtype=np.int64)
    for concept, row in pulls:
        copy.update_concept_centroid(concept, row, cfg.centroid_alpha, batch)
    start = centroids.astype(np.float64)
    steps = np.linalg.norm(copy.embeddings.astype(np.float64) - start, axis=1) if len(counts) else np.zeros(0)
    clamp_steps(copy, start, cfg)
    cut = cfg.max_centroid_step / np.maximum(steps, TINY)
    return np.where(steps > cfg.max_centroid_step, cut, 1.0), copy.embeddings
