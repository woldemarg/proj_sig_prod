"""The scale benchmark of 11 §8 for the latent layer: what a cold start costs as its first batch grows, and what the
all-pairs steps of every batch cost as concepts accumulate. Run it where the graph worker runs, under its numeric
settings (`docs/reports/m1-latent-parity.md`, Scale):

    python tools/parity/scale.py
"""

import json
import time
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
from ig_graph import engine
from sklearn.decomposition import MiniBatchDictionaryLearning

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "reference"
FIRST_BATCHES = (382, 668, 1034)  # the reference corpus's first one, two and three batches as one first batch
CONCEPTS = (1000, 4000, 16000)
fits: list[tuple[int, float]] = []


class _Timed(MiniBatchDictionaryLearning):  # type: ignore[misc]
    """The dictionary learner, timing each fit of the sweep over K."""

    def fit_transform(self, X: np.ndarray, y: Any = None) -> np.ndarray:  # noqa: N803
        started = time.perf_counter()
        code: np.ndarray = super().fit_transform(X, y)
        fits.append((self.n_components, time.perf_counter() - started))
        return code


def _seconds(call: Any, *args: Any) -> float:
    started = time.perf_counter()
    call(*args)
    return time.perf_counter() - started


def main() -> None:
    vectors = np.load(FIXTURE / "vectors.npy")
    config = engine.EngineConfig(**json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))["engine"])
    print("| First-batch rows | Fits (K) | Seconds per fit | Total |\n|---:|---|---:|---:|")
    for rows in FIRST_BATCHES:
        fits.clear()
        with mock.patch.object(engine, "MiniBatchDictionaryLearning", _Timed):  # the sweep's learner, timed
            total = _seconds(engine.extract_concepts, vectors[:rows], config)
        ks, seconds = [k for k, _ in fits], [s for _, s in fits]
        span = f"{len(fits)} (K = {min(ks)} to {max(ks)})"
        print(f"| {rows:,} | {span} | {min(seconds):.1f}-{max(seconds):.1f} | {total:.1f} s |")
    print("\n| Concepts | Threshold + relations, per batch |\n|---:|---:|")
    rng = np.random.default_rng(0)
    for n in CONCEPTS:
        centroids = rng.normal(size=(n, vectors.shape[1])).astype(np.float32)
        centroids /= np.linalg.norm(centroids, axis=1, keepdims=True)
        threshold = _seconds(engine.compute_adaptive_threshold, centroids, config)
        relations = _seconds(engine.calculate_knn_topology, centroids, config)
        print(f"| {n:,} | {threshold:.2f} + {relations:.2f} s |")


if __name__ == "__main__":
    main()
