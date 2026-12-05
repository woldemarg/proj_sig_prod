"""A frozen snapshot of the grown latent graph after one batch, and the weights of its memberships (step 9 of 04
§7.2), copied from the prototype with the engine."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class GraphSnapshot:
    """Centroids, memberships (chunk -> concept, with the engine's weight) and relations (src < tgt)."""

    centroids: np.ndarray  # (n_concepts, dim)
    act_chunk: np.ndarray  # memberships as parallel arrays
    act_concept: np.ndarray
    act_weight: np.ndarray
    edge_src: np.ndarray  # relations, undirected, src < tgt
    edge_tgt: np.ndarray
    edge_weight: np.ndarray

    @classmethod
    def from_state(
        cls, centroids: np.ndarray, activations: list[dict[str, Any]], edges: list[dict[str, Any]]
    ) -> GraphSnapshot:
        """From the centroids (row = concept id), the activations and the edges; a pair recorded twice keeps its
        strongest weight."""
        weights: dict[tuple[int, int], float] = {}
        for a in activations:
            key = (a["chunk_id"], a["concept_id"])
            weights[key] = max(weights.get(key, float(a["weight"])), float(a["weight"]))
        pairs = sorted(weights)
        return cls(
            centroids=centroids.copy(),
            act_chunk=np.array([p[0] for p in pairs], dtype=np.int64),
            act_concept=np.array([p[1] for p in pairs], dtype=np.int64),
            act_weight=np.array([weights[p] for p in pairs], dtype=np.float32),
            edge_src=np.array([e["source"] for e in edges], dtype=np.int64),
            edge_tgt=np.array([e["target"] for e in edges], dtype=np.int64),
            edge_weight=np.array([e["weight"] for e in edges], dtype=np.float32),
        )


def concept_weights(g: GraphSnapshot, passages: np.ndarray) -> tuple[np.ndarray, int]:
    """(W of shape passages x concepts, number of links clipped for a negative cosine)."""
    cos = np.einsum("ij,ij->i", passages[g.act_chunk], g.centroids[g.act_concept].astype(np.float64))
    alpha = g.act_weight.astype(np.float64)
    totals = np.bincount(g.act_chunk, weights=alpha, minlength=len(passages))[g.act_chunk]
    W = np.zeros((len(passages), len(g.centroids)))
    shares = np.divide(alpha, totals, out=np.zeros_like(alpha), where=totals > 0)
    W[g.act_chunk, g.act_concept] = shares * np.clip(cos, 0, None)
    return W, int((cos < 0).sum())
