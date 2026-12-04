"""Growth engine: assign -> EMA -> orphans -> OMP extraction with signed repair -> soft merge -> mutual k-NN.

Copied once from the prototype's growth engine (``v3_combined_graph/engine.py`` at 136b089). Its arithmetic must not
change: ``tools/parity`` replays the reference corpus against the prototype's own run, batch by batch (04 §10).

* OMP runs on ``dictionary_input_scale * rows``: sklearn's sparse-coding penalty leaves atoms at their random
  initialisation on unit-norm rows; directions and the relative error are scale-invariant.
* The K-sweep keeps the previous K at the elbow.
* ``repair_extraction``: atoms are flipped when their chunks are anti-aligned (OMP reports |coefficient|),
  near-duplicate atoms of one extraction are merged, links below ``min_activation_alignment`` are rerouted,
  unused atoms are dropped.
* Trust region: a centroid that existed before a batch never moves more than ``max_centroid_step`` in it.

Concepts are never removed, so a concept's id is its row. No orphan is carried over between batches; orphans are
handled within their batch: two or more are extracted from, a single one joins its
nearest concept. Vocabulary: a *chunk* is a passage row, a *concept* a latent attractor.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.decomposition import MiniBatchDictionaryLearning
from sklearn.metrics.pairwise import cosine_similarity

from ig_graph.snapshot import GraphSnapshot

Activation = dict[str, Any]  # {"chunk_id", "concept_id", "weight"}
Fit = tuple[np.ndarray, np.ndarray]  # (coefficients, dictionary)


@dataclass(frozen=True)
class EngineConfig:
    """Growth settings, named as in the prototype."""

    concepts_per_chunk: int
    top_k_assign: int
    mixture_ratio: float
    max_concept_count: int
    dictionary_k_min: int
    dictionary_k_step: int
    reconstruction_error_tolerance: float
    dead_concept_penalty: float
    max_dead_concept_ratio: float
    dictionary_batch_size: int
    random_seed: int
    centroid_alpha: float
    adaptive_percentile: float
    min_assign_threshold: float
    max_assign_threshold: float
    soft_merge_low: float
    related_to_peer_count: int
    related_to_min_weight: float
    dictionary_input_scale: float
    min_activation_alignment: float
    max_centroid_step: float


class ConceptStore:
    """Living concept centroids with EMA inertia; row i is concept i."""

    def __init__(self) -> None:
        self.embeddings = np.empty((0, 0), dtype=np.float32)
        self.chunk_counts = np.empty(0, dtype=np.int64)  # memberships, not chunks
        self.last_updated_batch = np.empty(0, dtype=np.int64)

    @property
    def is_empty(self) -> bool:
        return len(self.chunk_counts) == 0

    def update_concept_centroid(self, concept: int, chunk_vec: np.ndarray, alpha: float, batch_id: int) -> None:
        # concept inertia: mature concepts resist drift (alpha decays with sqrt(chunk_count))
        decayed_alpha = max(0.01, alpha / np.sqrt(self.chunk_counts[concept] + 1))
        blended = (1.0 - decayed_alpha) * self.embeddings[concept].astype(
            np.float64
        ) + decayed_alpha * chunk_vec.astype(np.float64)
        norm = np.linalg.norm(blended)
        if norm > 1e-12:
            self.embeddings[concept] = (blended / norm).astype(np.float32)
        self.chunk_counts[concept] += 1
        self.last_updated_batch[concept] = batch_id

    def append_concepts(self, centroids: np.ndarray, chunk_counts: np.ndarray, batch_id: int) -> list[int]:
        """Add concepts; returns their ids (rows)."""
        start = len(self.chunk_counts)
        self.embeddings = (
            centroids.astype(np.float32)
            if self.is_empty
            else np.vstack([self.embeddings, centroids.astype(np.float32)])
        )
        self.chunk_counts = np.concatenate([self.chunk_counts, np.asarray(chunk_counts, dtype=np.int64)])
        self.last_updated_batch = np.concatenate(
            [self.last_updated_batch, np.full(len(centroids), batch_id, dtype=np.int64)]
        )
        return list(range(start, len(self.chunk_counts)))


def _l2_normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normalized: np.ndarray = matrix / norms
    return normalized


def compute_adaptive_threshold(centroids: np.ndarray, config: EngineConfig) -> float:
    if len(centroids) < 10:
        return config.min_assign_threshold
    sims = cosine_similarity(centroids)
    np.fill_diagonal(sims, np.nan)
    # concept-concept similarity runs higher than chunk-concept; the percentile is a loose upper bound
    return min(
        config.max_assign_threshold,
        max(config.min_assign_threshold, float(np.nanpercentile(sims, config.adaptive_percentile))),
    )


def calculate_knn_topology(centroids: np.ndarray, config: EngineConfig) -> list[dict[str, Any]]:
    """Mutual k-NN RELATED_TO edges: both concepts in each other's top-k and cosine above the floor; source < target."""
    n = len(centroids)
    if n < 2:
        return []
    sims = cosine_similarity(centroids)
    np.fill_diagonal(sims, -1)
    top = np.argsort(sims, axis=1)[:, -min(config.related_to_peer_count, n - 1) :]
    edges: dict[tuple[int, int], float] = {}
    for src in range(n):
        for tgt in top[src]:
            if src in top[tgt] and sims[src, tgt] > config.related_to_min_weight:
                edges.setdefault((min(src, int(tgt)), max(src, int(tgt))), float(sims[src, tgt]))
    return [{"source": s, "target": t, "weight": w} for (s, t), w in edges.items()]


def _omp_extract(rows: np.ndarray, config: EngineConfig) -> tuple[np.ndarray, list[Activation]]:
    """K-sweep OMP; returns (unit atoms, local activations = top-``concepts_per_chunk`` |coefficients| per row)."""
    n = len(rows)
    k_values = range(
        max(2, min(config.dictionary_k_min, n)), min(config.max_concept_count, n) + 1, max(1, config.dictionary_k_step)
    )
    if n < config.dictionary_k_min or not k_values:  # too few rows for a sweep: one concept per row
        return _l2_normalize_rows(rows.astype(np.float64)).astype(np.float32), [
            {"chunk_id": i, "concept_id": i, "weight": 1.0} for i in range(n)
        ]
    best: Fit | None = None
    last: Fit | None = None
    previous_error: float | np.floating[Any] = float("inf")
    norm_sq = np.linalg.norm(rows, "fro") ** 2
    for k in k_values:
        learner = MiniBatchDictionaryLearning(
            n_components=k,
            transform_algorithm="omp",
            transform_n_nonzero_coefs=config.concepts_per_chunk,
            batch_size=min(config.dictionary_batch_size, n),
            random_state=config.random_seed,
        )
        coefficients = learner.fit_transform(rows)
        last = (coefficients, learner.components_)
        error = np.linalg.norm(rows - coefficients @ learner.components_, "fro") ** 2 / norm_sq
        dead_ratio = int(np.sum(np.sum(np.abs(coefficients) > 1e-5, axis=0) == 0)) / k
        if dead_ratio > config.max_dead_concept_ratio:
            if best is not None:
                break  # dead-node limit: keep the last K that passed
            continue
        if (
            previous_error != float("inf")
            and previous_error - error
            < config.reconstruction_error_tolerance + dead_ratio * config.dead_concept_penalty
        ):
            break  # elbow: the extra atoms did not pay for themselves, keep the previous K
        best, previous_error = last, error
    assert last is not None  # k_values is not empty here
    coefficients, dictionary = best if best is not None else last  # every K hit the dead-node limit: the last
    coefficients = np.abs(coefficients)
    active = np.flatnonzero(np.sum(coefficients > 1e-5, axis=0) > 0)
    coefficients, dictionary = coefficients[:, active], dictionary[active]
    acts = [
        {"chunk_id": row, "concept_id": int(c), "weight": float(coefficients[row, c])}
        for row in range(n)
        for c in np.argsort(coefficients[row])[-config.concepts_per_chunk :]
        if coefficients[row, c] > 1e-5
    ]
    return _l2_normalize_rows(dictionary.astype(np.float64)).astype(np.float32), acts


def repair_extraction(
    centroids: np.ndarray, local_acts: list[Activation], unit_rows: np.ndarray, config: EngineConfig
) -> tuple[np.ndarray, np.ndarray, list[Activation]]:
    """Turn OMP atoms into signed concepts: flip anti-aligned atoms, merge atoms closer than ``soft_merge_low`` into
    the most-used one, drop links below ``min_activation_alignment`` and reroute uncovered rows to their best atom,
    drop unused atoms. Returns (centroids, counts, activations)."""
    cents = _l2_normalize_rows(centroids.astype(np.float64))
    cos = unit_rows.astype(np.float64) @ cents.T
    for j in range(len(cents)):
        users = [a["chunk_id"] for a in local_acts if a["concept_id"] == j]
        if users and cos[users, j].sum() < 0:
            cents[j] *= -1.0
            cos[:, j] *= -1.0
    usage = np.bincount([a["concept_id"] for a in local_acts], minlength=len(cents)).astype(float)
    target = list(range(len(cents)))
    kept_atoms: list[int] = []
    for j in sorted(range(len(cents)), key=lambda j: -usage[j]):
        host = next((k for k in kept_atoms if float(cents[j] @ cents[k]) > config.soft_merge_low), None)
        if host is None:
            kept_atoms.append(j)
        else:
            target[j] = host
    for k in kept_atoms:
        group = [j for j in range(len(cents)) if target[j] == k]
        if len(group) > 1:
            merged = sum(max(usage[j], 1.0) * cents[j] for j in group)
            cents[k] = merged / np.linalg.norm(merged)
    local_acts = [{**a, "concept_id": target[a["concept_id"]]} for a in local_acts]
    cos = unit_rows.astype(np.float64) @ cents.T
    cos[:, [j for j in range(len(cents)) if target[j] != j]] = -np.inf  # absorbed atoms are no reroute targets
    kept = [a for a in local_acts if cos[a["chunk_id"], a["concept_id"]] >= config.min_activation_alignment]
    covered = {a["chunk_id"] for a in kept}
    for row in range(len(unit_rows)):
        if row not in covered:  # every row keeps a home concept (coverage), even below the floor
            j = int(np.argmax(cos[row]))
            kept.append({"chunk_id": row, "concept_id": j, "weight": float(max(cos[row, j], 0.0))})
    unique: dict[tuple[int, int], Activation] = {}
    for act in kept:  # merged hosts may receive the same row twice
        key = (act["chunk_id"], act["concept_id"])
        if key not in unique or act["weight"] > unique[key]["weight"]:
            unique[key] = act
    remap = {old: new for new, old in enumerate(sorted({c for _, c in unique}))}
    acts = [{**a, "concept_id": remap[a["concept_id"]]} for a in unique.values()]
    counts = np.bincount([a["concept_id"] for a in acts], minlength=len(remap)).astype(np.int64)
    return cents[sorted(remap)].astype(np.float32), counts, acts


def extract_concepts(rows: np.ndarray, config: EngineConfig) -> tuple[np.ndarray, np.ndarray, list[Activation]]:
    """Mint concepts from rows: OMP on scaled rows, then the signed repair."""
    centroids, acts = _omp_extract(rows * np.float32(config.dictionary_input_scale), config)
    return repair_extraction(centroids, acts, _l2_normalize_rows(rows.astype(np.float64)), config)


def clamp_steps(store: ConceptStore, before: np.ndarray, config: EngineConfig) -> tuple[float, int]:
    """Trust region: a pre-existing centroid that moved more than ``max_centroid_step`` is pulled back onto that
    radius."""
    delta = store.embeddings[: len(before)].astype(np.float64) - before
    steps = np.linalg.norm(delta, axis=1)
    over = np.flatnonzero(steps > config.max_centroid_step)
    for i in over:
        moved = before[i] + delta[i] * (config.max_centroid_step / steps[i])
        store.embeddings[i] = (moved / np.linalg.norm(moved)).astype(np.float32)
    return float(steps.max(initial=0.0)), len(over)


def _mint(
    store: ConceptStore,
    rows: np.ndarray,
    ids: list[int],
    config: EngineConfig,
    batch_id: int,
    pull: Callable[[int, np.ndarray], None],
) -> tuple[list[Activation], int, int]:
    """New concepts from rows that no concept holds: extract, let an existing concept closer than ``soft_merge_low``
    absorb a new one (it moves towards the absorbed rows), append the rest. Returns (activations, extracted, kept)."""
    centroids, counts, local = extract_concepts(rows, config)
    absorbed = {}
    if not store.is_empty:
        sims = cosine_similarity(centroids, store.embeddings)
        absorbed = {i: int(np.argmax(s)) for i, s in enumerate(sims) if s.max() > config.soft_merge_low}
    keep = [i for i in range(len(centroids)) if i not in absorbed]
    target = absorbed | dict(zip(keep, store.append_concepts(centroids[keep], counts[keep], batch_id), strict=True))
    for e in local:
        if e["concept_id"] in absorbed:
            pull(absorbed[e["concept_id"]], rows[e["chunk_id"]])
    return (
        [{**e, "chunk_id": ids[e["chunk_id"]], "concept_id": target[e["concept_id"]]} for e in local],
        len(centroids),
        len(keep),
    )


def run_batch(
    store: ConceptStore, x: np.ndarray, ids: list[int], config: EngineConfig, batch_id: int
) -> tuple[list[Activation], dict[str, Any]]:
    """One batch: cold start (every row extracted), or assignment to the top-``top_k_assign`` concepts within
    ``mixture_ratio`` of the best and above the adaptive threshold, the EMA pull, then the orphans; last, the trust
    region."""
    stats: dict[str, Any] = {
        "batch": batch_id,
        "rows": len(x),
        "threshold": None,
        "orphans": 0,
        "extracted": 0,
        "kept": 0,
        "nearest": 0,
    }
    before = store.embeddings.astype(np.float64)

    def pull(concept: int, vec: np.ndarray) -> None:
        store.update_concept_centroid(concept, vec, config.centroid_alpha, batch_id)

    if store.is_empty:
        acts, stats["extracted"], stats["kept"] = _mint(store, x, ids, config, batch_id, pull)
        return acts, stats | {"max_step": 0.0, "clamped": 0}
    threshold = compute_adaptive_threshold(store.embeddings, config)
    sims = cosine_similarity(x, store.embeddings)
    acts, orphans = [], []
    for i in range(len(x)):
        best = float(sims[i].max())
        if best < threshold:
            orphans.append(i)
            continue
        for c in np.argsort(sims[i])[-config.top_k_assign :]:
            if sims[i, c] >= best * config.mixture_ratio and sims[i, c] >= threshold:
                acts.append({"chunk_id": ids[i], "concept_id": int(c), "weight": float(sims[i, c])})
                pull(int(c), x[i])
    stats.update(threshold=round(threshold, 4), orphans=len(orphans))
    if len(orphans) >= 2:
        minted, stats["extracted"], stats["kept"] = _mint(
            store, x[orphans], [ids[i] for i in orphans], config, batch_id, pull
        )
        acts += minted
    elif orphans:  # a lone orphan joins its nearest concept
        near = cosine_similarity(x[orphans], store.embeddings)[0]
        acts.append({"chunk_id": ids[orphans[0]], "concept_id": int(np.argmax(near)), "weight": float(near.max())})
        pull(int(np.argmax(near)), x[orphans[0]])
        stats["nearest"] = 1
    max_step, clamped = clamp_steps(store, before, config)
    return acts, stats | {"max_step": round(max_step, 4), "clamped": clamped}


def replay(
    store: ConceptStore, x: np.ndarray, batch_ends: list[int], config: EngineConfig
) -> Iterator[tuple[GraphSnapshot, dict[str, Any]]]:
    """Grow the graph batch by batch: batch k ingests rows [batch_ends[k-1], batch_ends[k]) of ``x`` (unit vectors).
    Yields an immutable snapshot and the batch stats after each batch; ``store`` holds the living state."""
    activations: list[Activation] = []
    for batch_id, end in enumerate(batch_ends):
        start = batch_ends[batch_id - 1] if batch_id else 0
        acts, stats = run_batch(store, x[start:end], list(range(start, end)), config, batch_id)
        activations += acts
        yield (
            GraphSnapshot.from_state(store.embeddings, activations, calculate_knn_topology(store.embeddings, config)),
            stats,
        )
