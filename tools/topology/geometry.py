"""The vectors' geometry for the topology experiments (`docs/plans/gemini-topology-experiments.md`,
`docs/plans/multilingual-topology-experiments.md`): the transforms an arm applies, the language group of a text, the
geometry card and its neighbour measures, the cone ratio and the transfer of a reference profile's values into another
geometry. Pure functions of unit rows and texts; nothing here grows a graph.

    geometry.py card <vectors.npz> [--centre] [--mean-batches N] [--components K] [--labels PATTERN]

With `--labels`, the documents' titles (`export`'s `titles`) give each row a topic and a language through the
pattern's groups `topic` and `lang`, and the card adds the neighbour measures (`crossing`).

The cone ratio `ρ = (1 − mean cosine of the arm's rows) / (1 − mean cosine of the reference's rows)` measures how
much narrower the arm's cone is. A quantile map sends a value `v` of the reference's cosine distribution to the value
at the same quantile of the arm's: it needs the two distributions only, not the same rows.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

PAIRS = 200_000  # random pairs per distribution, at a fixed seed
NEIGHBOURS = 10  # the k of the hubness and overlap measures
BLOCK = 1024  # query rows per block of the exact nearest-neighbour search
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)
PAIR_VALUES = ("min_assign_threshold", "max_assign_threshold", "min_activation_alignment", "related_to_min_weight")
NEAREST_VALUES = ("soft_merge_low",)  # a merge compares a concept with its nearest one, not a random one
CYRILLIC, LATIN = re.compile(r"[\u0400-\u04ff]"), re.compile(r"[A-Za-z]")
UK, RU = re.compile("[іїєґ]"), re.compile("[ыэъё]")
LANGUAGES = ("en", "uk", "ru")


def unit(x: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return np.asarray(x / np.where(norms == 0, 1, norms), dtype=np.float32)


def group(text: str) -> str:
    """A text's language group from its letters alone, with no model: `en` when Latin letters are at least as many as
    Cyrillic ones; else `uk` or `ru` by which of their own letters (і ї є ґ against ы э ъ ё) are more; on a tie,
    `cyrillic`, which takes the mean of all Cyrillic rows."""
    lower = text.lower()
    if len(LATIN.findall(lower)) >= len(CYRILLIC.findall(lower)):
        return "en"
    uk, ru = len(UK.findall(lower)), len(RU.findall(lower))
    return "uk" if uk > ru else "ru" if ru > uk else "cyrillic"


def static_means(x: np.ndarray, groups: np.ndarray) -> dict[str, np.ndarray]:
    """The means a static transform ships with the profile: of all rows, of each script that has rows (`latin`: the
    `en` rows; `cyrillic`: the rest) and of each language that has rows; a row of a script with none takes the mean of
    all (`transform`)."""
    x64, latin = x.astype(np.float64), groups == "en"
    found = {"global": x64.mean(axis=0)}
    found |= {name: x64[rows].mean(axis=0) for name, rows in (("latin", latin), ("cyrillic", ~latin)) if rows.any()}
    return found | {name: x64[groups == name].mean(axis=0) for name in LANGUAGES if (groups == name).any()}


def fitted(
    x: np.ndarray, scripts: np.ndarray, prior: dict[str, np.ndarray], rows: int | None, shrink: int
) -> dict[str, np.ndarray]:
    """A growth profile's script means (`prior`, lower-case keys) refitted on a corpus's rows in its order
    (`docs/plans/scale-rehearsal-experiments.md`, stage 1): each script with at least `rows` rows takes the mean of its
    first `rows` (of all its rows without a count), drawn towards the prior's mean of that script by `shrink` rows,
    `(n·mean + n0·prior) / (n + n0)`; a script under the count keeps the prior's, and a text without letters fits
    none."""
    found = dict(prior)
    for name in sorted(set(scripts.tolist()) - {""}):
        held = x[scripts == name].astype(np.float64)
        n = len(held) if rows is None else rows
        if len(held) < n:
            continue
        mean, key = held[:n].mean(axis=0), name.lower()
        found[key] = (n * mean + shrink * prior[key]) / (n + shrink) if shrink and key in prior else mean
    return found


def residual(x: np.ndarray, scripts: np.ndarray) -> dict[str, float]:
    """The length of each script's mean row after centring: what a script's mean leaves of its common direction."""
    names = sorted(set(scripts.tolist()) - {""})
    return {name: round(float(np.linalg.norm(x[scripts == name].astype(np.float64).mean(axis=0))), 4) for name in names}


def static_keys(groups: np.ndarray, by: str) -> list[str]:
    """Each row's mean under `by`: `global`, `script` (Latin or Cyrillic) or `language` (a tie takes the Cyrillic
    mean)."""
    if by == "global":
        return ["global"] * len(groups)
    if by == "script":
        return ["latin" if g == "en" else "cyrillic" for g in groups.tolist()]
    return [g if g in LANGUAGES else "cyrillic" for g in groups.tolist()]


def transform(
    x: np.ndarray,
    ends: np.ndarray,
    arm: dict[str, Any],
    upto: int | None = None,
    groups: np.ndarray | None = None,
    means: dict[str, np.ndarray] | None = None,
    scripts: np.ndarray | None = None,
) -> np.ndarray:
    """The arm's vectors, at unit length: as stored; less a static mean per row (`centre: static`, the `means` of
    another set, chosen by `by` from the rows' `groups`); or less the mean of the sample rows, then less their top
    `components` principal directions. The sample is the first `mean_rows` rows, else the first `mean_batches`
    batches, else every row before `upto` (the hold-out's fitting rows), else every row. By script, where the export
    records the rows' `scripts`, a row is keyed as the stack keys it (`ig_common.centring`): a text without letters,
    or of a script without a mean, takes the average of the script means."""
    if not arm.get("centre"):
        return x
    if arm["centre"] == "static":
        assert means is not None and groups is not None
        if arm.get("by") == "script" and scripts is not None:
            held = {name: mean for name, mean in means.items() if name not in ("global", *LANGUAGES)}
            otherwise: np.ndarray = np.mean(list(held.values()), axis=0)
            centres = [held.get(name.lower(), otherwise) for name in scripts.tolist()]
        else:
            centres = [means.get(k, means["global"]) for k in static_keys(groups, arm.get("by", "global"))]
        return unit(x.astype(np.float64) - np.stack(centres))
    if arm.get("mean_rows"):
        rows = arm["mean_rows"]
    else:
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
    cosines: np.ndarray = np.einsum("ij,ij->i", x[a].astype(np.float64), x[b].astype(np.float64))
    return np.sort(cosines)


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


def crossing(
    x: np.ndarray, documents: np.ndarray, topics: np.ndarray, languages: np.ndarray
) -> dict[str, float | None]:
    """L3.1b's neighbour measures (`docs/reports/demo-l3-probes.md`): each row's 10 nearest rows of other documents;
    `s_topic`, the mean share of them with the row's topic; `s_cross`, with its topic in another language; `e_cross`,
    the share of other-language rows among the rows of its topic in other documents; `X` = mean `s_cross` / mean
    `e_cross`, 1 when language does not matter within a topic."""
    index = np.empty((len(x), NEIGHBOURS), dtype=np.int64)
    for start in range(0, len(x), BLOCK):
        sims = x[start : start + BLOCK].astype(np.float32) @ x.T.astype(np.float32)
        sims[documents[start : start + BLOCK, None] == documents[None, :]] = -np.inf  # the row's own document
        index[start : start + len(sims)] = np.argpartition(-sims, NEIGHBOURS, axis=1)[:, :NEIGHBOURS]
    same = topics[index] == topics[:, None]
    s_topic, s_cross = same.mean(axis=1), (same & (languages[index] != languages[:, None])).mean(axis=1)
    in_topic, in_document = Counter(topics.tolist()), Counter(documents.tolist())
    in_language = Counter(zip(topics.tolist(), languages.tolist(), strict=True))
    e_cross = np.array(
        [
            (in_topic[t] - in_language[t, la]) / max(1, in_topic[t] - in_document[d])
            for t, la, d in zip(topics.tolist(), languages.tolist(), documents.tolist(), strict=True)
        ]
    )
    return {
        "s_topic": round(float(s_topic.mean()), 4),
        "s_cross": round(float(s_cross.mean()), 4),
        "e_cross": round(float(e_cross.mean()), 4),
        "x_cross": round(float(s_cross.mean() / e_cross.mean()), 4) if e_cross.mean() else None,
    }


def labels(titles: np.ndarray, documents: np.ndarray, pattern: str) -> tuple[np.ndarray, np.ndarray]:
    """Each row's topic and language, from its document's title by `pattern`'s groups `topic` and `lang`."""
    found = [re.fullmatch(pattern, str(title)) for title in titles.tolist()]
    if missing := [str(t) for t, m in zip(titles.tolist(), found, strict=True) if m is None]:
        raise SystemExit(f"{len(missing)} titles do not match the label pattern, e.g. {missing[0]!r}")
    topic = np.array([m["topic"] for m in found if m is not None])
    language = np.array([m["lang"] for m in found if m is not None])
    return topic[documents], language[documents]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["card"])
    parser.add_argument("vectors", type=Path)
    parser.add_argument("--centre", action="store_true")
    parser.add_argument("--mean-batches", type=int)
    parser.add_argument("--components", type=int, default=0)
    parser.add_argument("--labels")
    args = parser.parse_args()
    with np.load(args.vectors) as data:
        loaded = dict(data)
    x, ends = loaded["x"], loaded["ends"]
    arm = {"centre": args.centre, "mean_batches": args.mean_batches, "components": args.components}
    y = transform(x, ends, arm)
    found = card(y, ends, x if args.centre else None)
    if args.labels:
        topics, languages = labels(loaded["titles"], loaded["documents"], args.labels)
        found |= crossing(y, loaded["documents"], topics, languages)
    print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
