"""The vectors' geometry for the topology experiments (`docs/plans/gemini-topology-experiments.md`): the transforms
an arm applies, the geometry card, the cone ratio and the transfer of a reference profile's values into another
geometry. Pure functions of unit rows; nothing here grows a graph.

    geometry.py card <vectors.npz> [--centre] [--mean-batches N] [--components K]

The cone ratio `ρ = (1 − mean cosine of the arm's rows) / (1 − mean cosine of the reference's rows)` measures how
much narrower the arm's cone is. A quantile map sends a value `v` of the reference's cosine distribution to the value
at the same quantile of the arm's: it needs the two distributions only, not the same rows.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

PAIRS = 200_000  # random pairs per distribution, at a fixed seed
NEIGHBOURS = 10  # the k of the hubness and overlap measures
BLOCK = 1024  # query rows per block of the exact nearest-neighbour search
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)
PAIR_VALUES = ("min_assign_threshold", "max_assign_threshold", "min_activation_alignment", "related_to_min_weight")
NEAREST_VALUES = ("soft_merge_low",)  # a merge compares a concept with its nearest one, not a random one


def unit(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return (x / np.where(norms == 0, 1, norms)).astype(np.float32)


def transform(x: np.ndarray, ends: np.ndarray, arm: dict[str, Any], upto: int | None = None) -> np.ndarray:
    """The arm's vectors: as stored, or less the mean of the sample rows, then less their top `components` principal
    directions, at unit length. The sample is the first `mean_batches` batches, else every row before `upto` (the
    hold-out's fitting rows), else every row."""
    if not arm.get("centre"):
        return x
    rows = int(ends[arm["mean_batches"] - 1]) if arm.get("mean_batches") else (upto or len(x))
    sample = x[: min(rows, upto or rows)].astype(np.float64)
    mean = sample.mean(axis=0)
    y = x.astype(np.float64) - mean
    if k := arm.get("components", 0):
        top = np.linalg.svd(sample - mean, full_matrices=False)[2][:k]
        y -= (y @ top.T) @ top
    return unit(y)


def mean_cosine(x: np.ndarray) -> float:
    """The mean cosine over distinct pairs of unit rows, exactly: (|Σx|² − n) / (n(n − 1))."""
    n, total = len(x), x.astype(np.float64).sum(axis=0)
    return float((total @ total - n) / (n * (n - 1)))


def cone_ratio(x: np.ndarray, reference: np.ndarray) -> float:
    return (1 - mean_cosine(x)) / (1 - mean_cosine(reference))


def pair_cosines(x: np.ndarray, pairs: int = PAIRS, seed: int = 0) -> np.ndarray:
    """Cosines of `pairs` random pairs of distinct rows, sorted."""
    rng = np.random.default_rng(seed)
    a = rng.integers(0, len(x), pairs)
    b = (a + rng.integers(1, len(x), pairs)) % len(x)  # never the row itself
    return np.sort(np.einsum("ij,ij->i", x[a].astype(np.float64), x[b].astype(np.float64)))


def neighbours(x: np.ndarray, k: int = NEIGHBOURS) -> tuple[np.ndarray, np.ndarray]:
    """Each row's `k` nearest other rows, nearest first, and their cosines; exact, in blocks."""
    index, cosine = np.empty((len(x), k), dtype=np.int64), np.empty((len(x), k))
    for start in range(0, len(x), BLOCK):
        sims = x[start : start + BLOCK].astype(np.float32) @ x.T.astype(np.float32)
        sims[np.arange(len(sims)), np.arange(start, start + len(sims))] = -np.inf
        top = np.argpartition(-sims, k, axis=1)[:, :k]
        order = np.argsort(-np.take_along_axis(sims, top, axis=1), axis=1)
        index[start : start + len(sims)] = np.take_along_axis(top, order, axis=1)
        cosine[start : start + len(sims)] = np.take_along_axis(sims, index[start : start + len(sims)], axis=1)
    return index, cosine


def quantile_map(value: float, source: np.ndarray, target: np.ndarray) -> float:
    """The value at `value`'s quantile of the sorted `source`, in the sorted `target`."""
    q = np.searchsorted(source, value, side="right") / len(source)
    return float(np.quantile(target, min(max(q, 0.0), 1.0)))


def transfer(values: dict[str, float], reference: np.ndarray, x: np.ndarray) -> dict[str, float]:
    """The reference profile's cosine-scale values in `x`'s geometry: the assignment, alignment and related-pair
    values through the random-pair distributions, the merge bound through the nearest-neighbour ones."""
    pairs = (pair_cosines(reference), pair_cosines(x))
    nearest = (np.sort(neighbours(reference, 1)[1][:, 0]), np.sort(neighbours(x, 1)[1][:, 0]))
    mapped = {name: quantile_map(values[name], *pairs) for name in PAIR_VALUES}
    return mapped | {name: quantile_map(values[name], *nearest) for name in NEAREST_VALUES}


def rules(values: dict[str, Any], rho: float, names: list[str], nearest: dict[str, float]) -> dict[str, float]:
    """The named rules of the cone ratio on a profile's values: `tolerance` (the two reconstruction values × ρ),
    `step` (the trust region × √ρ), `mixture` (`m ↦ 1 − ρ(1 − m)`), `soft_merge` (the merge bound from `nearest`,
    the transfer's value)."""
    found: dict[str, float] = {}
    if "tolerance" in names:
        found |= {name: values[name] * rho for name in ("reconstruction_error_tolerance", "dead_concept_penalty")}
    if "step" in names:
        found["max_centroid_step"] = values["max_centroid_step"] * math.sqrt(rho)
    if "mixture" in names:
        found["mixture_ratio"] = 1 - rho * (1 - values["mixture_ratio"])
    if "soft_merge" in names:
        found["soft_merge_low"] = nearest["soft_merge_low"]
    return {name: round(value, 6) for name, value in found.items()}


def card(x: np.ndarray, ends: np.ndarray, before: np.ndarray | None = None) -> dict[str, Any]:
    """The geometry card: mean cosine; quantiles of random-pair and nearest-neighbour cosines; the variance share of
    the top 1 and 8 principal directions; the cosine between the means of the first and the second half of the
    batches (disjoint documents); the skew of how often a row is among others' 10 nearest (hubness); with `before`,
    the rows as they were before a transform, the mean overlap of each row's 10 nearest in the two."""
    index, cosine = neighbours(x)
    variance = np.linalg.svd(x - x.mean(axis=0), full_matrices=False, compute_uv=False) ** 2
    half = int(ends[len(ends) // 2 - 1])
    first, second = x[:half].astype(np.float64).mean(axis=0), x[half:].astype(np.float64).mean(axis=0)
    hits = np.bincount(index.ravel(), minlength=len(x)).astype(np.float64)
    found = {
        "rows": len(x),
        "mean_cosine": round(mean_cosine(x), 4),
        "pair_quantiles": [round(float(q), 4) for q in np.quantile(pair_cosines(x), QUANTILES)],
        "nearest_quantiles": [round(float(q), 4) for q in np.quantile(cosine[:, 0], QUANTILES)],
        "top1_variance": round(float(variance[0] / variance.sum()), 4),
        "top8_variance": round(float(variance[:8].sum() / variance.sum()), 4),
        "halves_cosine": round(float(first @ second / np.linalg.norm(first) / np.linalg.norm(second)), 4),
        "hubness_skew": round(float(((hits - hits.mean()) ** 3).mean() / hits.std() ** 3), 4),
    }
    if before is not None:
        old = neighbours(before)[0]
        found["neighbour_overlap"] = round(
            float(np.mean([len(set(a) & set(b)) for a, b in zip(old, index, strict=True)])) / NEIGHBOURS, 4
        )
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["card"])
    parser.add_argument("vectors", type=Path)
    parser.add_argument("--centre", action="store_true")
    parser.add_argument("--mean-batches", type=int)
    parser.add_argument("--components", type=int, default=0)
    args = parser.parse_args()
    with np.load(args.vectors) as data:
        x, ends = data["x"], data["ends"]
    arm = {"centre": args.centre, "mean_batches": args.mean_batches, "components": args.components}
    y = transform(x, ends, arm)
    print(json.dumps(card(y, ends, x if args.centre else None)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
