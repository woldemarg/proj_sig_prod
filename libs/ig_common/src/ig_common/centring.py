"""A growth profile's per-script centring (04 §3.3, step 3c; G-8, placement B): the vectors as the growth engine, a
passport's choice of representative chunks and the search of topics read them. A multilingual model places each
script's texts around a mean of their own, so the stored vectors group by script and language before subject; less
their script's mean, they group by subject.

A growth profile's `script_means` maps a script (`script`) to its mean, a list of floats, fitted once per embedding
model on a sample of its vectors (`docs/plans/multilingual-topology-experiments.md`, the run-book). A text of a script
the profile holds no mean of, or one without letters, loses the average of the profile's means. Behind the extra
`vectors` (numpy), which only the services that read the latent layer's vectors take.

Adaptive centring (04 §3.3, step 3c; `docs/plans/adaptive-centring.md`), under a growth profile that also holds
`prior_strength_rows` (`N0`) and `centring_shift_threshold` (`eps`): a `Frame` keeps per script of the profile's
means (the prior), in the scripts' sorted order, its current rows' count and sum, retired rows subtracted, and the
means every row is centred on now. Around each batch of the engine: `Frame.counted` (step 1), `before` (step 2, the
target, and step 3, where the largest drift reaches `eps`, every concept re-projected from its anchor, `move`),
`centre` (step 4's rows), then `after` (step 5, the touched concepts' shares and scales)."""

from __future__ import annotations

import dataclasses
import functools
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np

TINY = 1e-12  # the least length a move divides by, and the least squared radius


@functools.cache
def _script(char: str) -> str:
    return unicodedata.name(char, "").split(" ", 1)[0] if char.isalpha() else ""


def script(text: str) -> str:
    """The script most of `text`'s letters are written in: the first word of their Unicode names (`LATIN`, `CYRILLIC`,
    `GREEK`, ...); of scripts with as many letters, the one met first; empty for a text without letters."""
    counts = Counter(map(_script, text))
    del counts[""]
    return max(counts, key=counts.__getitem__, default="")


ScriptMeans = Mapping[str, Sequence[float]]  # a growth profile's `script_means`: a script's mean


def centred(vectors: np.ndarray, texts: Sequence[str], script_means: ScriptMeans | None) -> np.ndarray:
    """`vectors`, a row for each of `texts`, as a growth under `script_means` reads them: each less the mean of its
    text's script, at unit length, in float64; as given without means or rows. The arithmetic of `centre`."""
    if not script_means or not len(vectors):
        return np.asarray(vectors)
    names = sorted(script_means)
    return _less(vectors, keys(texts, names), np.array([script_means[name] for name in names], dtype=np.float64))


def keys(texts: Sequence[str], names: Sequence[str]) -> np.ndarray:
    """Each text's script as an index into `names`, the prior's scripts in sorted order; `len(names)` for a text of a
    script the prior holds no mean of, or without letters."""
    index = {name: i for i, name in enumerate(names)}
    return np.array([index.get(script(text), len(names)) for text in texts], dtype=np.int64)


@dataclasses.dataclass(frozen=True)
class Frame:
    """A growth run's state under adaptive centring: per script of the prior, in the scripts' sorted order, the count
    and the sum (float64) of its current rows, and the means every row is centred on now, moved `shifts` times."""

    prior: np.ndarray  # scripts × dimensions
    count: np.ndarray  # scripts
    total: np.ndarray  # scripts × dimensions
    active: np.ndarray  # scripts × dimensions
    shifts: int = 0

    @classmethod
    def start(cls, prior: np.ndarray) -> Frame:
        held = np.asarray(prior, dtype=np.float64)
        return cls(held, np.zeros(len(held)), np.zeros_like(held), held.copy())

    def counted(self, x: np.ndarray, keys: np.ndarray, sign: int = 1) -> Frame:
        """Step 1: the rows `x` of the scripts `keys` (`keys`) added, or retired with `sign` -1; a row of no script of
        the prior is counted nowhere. The rows are summed in their given order."""
        rows = x.astype(np.float64)
        count = np.bincount(keys[keys < len(self.prior)], minlength=len(self.prior)).astype(np.float64)
        total = np.stack([rows[keys == s].sum(axis=0) for s in range(len(self.prior))]) if len(rows) else 0.0
        return dataclasses.replace(self, count=self.count + sign * count, total=self.total + sign * total)

    def target(self, n0: float) -> np.ndarray:
        """Step 2: `(n0 · prior + S) / (n0 + n)` per script; the prior itself for a script without rows."""
        held = self.count[:, None] > 0
        weight = np.where(held, n0 + self.count[:, None], 1.0)
        mixed: np.ndarray = np.where(held, (n0 * self.prior + self.total) / weight, self.prior)
        return mixed

    def radii(self, n0: float) -> np.ndarray:
        """Each script's `r`, the root mean square distance from its active mean of its rows and the prior's `n0`, all
        at unit length as stored vectors are: `sqrt(1 - 2<target, active> + |active|²)`."""
        squared = 1 - 2 * np.sum(self.target(n0) * self.active, axis=1) + np.sum(self.active**2, axis=1)
        root: np.ndarray = np.sqrt(np.maximum(TINY, squared))
        return root

    def drift(self, n0: float) -> float:
        """The largest distance of a script's target from its active mean."""
        return float(np.linalg.norm(self.target(n0) - self.active, axis=1).max(initial=0.0))


def move(
    centroids: np.ndarray, shares: np.ndarray, scales: np.ndarray, old: np.ndarray, new: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Every concept re-projected from its anchor `k·c + Σ p·old` onto the means `new`: `v = k·c + Σ_s p_s(old_s -
    new_s)`, the centroid `v/|v|` (kept where `|v|` < `TINY`) and the scale `max(|v|, TINY)`, so the anchor stays."""
    v = scales[:, None] * centroids.astype(np.float64) + shares.astype(np.float64) @ (old - new)
    length = np.linalg.norm(v, axis=1)
    kept = length >= TINY
    moved = centroids.copy()
    moved[kept] = (v[kept] / length[kept, None]).astype(np.float32)
    return moved, np.maximum(length, TINY)


def before(
    frame: Frame,
    centroids: np.ndarray,
    shares: np.ndarray,
    scales: np.ndarray,
    n0: float,
    eps: float,
    replay: bool = False,
    anew: bool = False,
) -> tuple[Frame, np.ndarray, np.ndarray, bool]:
    """Steps 2 and 3 on a frame that has counted its batch: where the largest drift of the target from the active means
    reaches `eps`, and the job is no regrow's replay, every concept moved onto the target and the means replaced. With
    `anew` (the harness's `step` form), the scales are taken from the radii before the move. Returns the frame, the
    centroids, the scales and whether they moved; the very objects given when nothing moved."""
    if replay or frame.drift(n0) < eps:
        return frame, centroids, scales, False
    target = frame.target(n0)
    if anew:
        scales = shares.astype(np.float64) @ frame.radii(n0)
    centroids, scales = move(centroids, shares, scales, frame.active, target)
    return dataclasses.replace(frame, active=target, shifts=frame.shifts + 1), centroids, scales, True


def _less(x: np.ndarray, keys: np.ndarray, means: np.ndarray) -> np.ndarray:
    """Each row less the mean of its script (`keys`), a row of no script less the means' average, at unit length, in
    float64."""
    y = np.asarray(x, dtype=np.float64) - np.vstack([means, means.mean(axis=0)])[keys]
    norms = np.linalg.norm(y, axis=1, keepdims=True)
    unit: np.ndarray = y / np.where(norms == 0, 1, norms)
    return unit


def centre(x: np.ndarray, keys: np.ndarray, active: np.ndarray) -> np.ndarray:
    """Step 4's rows, float32: each less its script's active mean, a row of no script of the prior less the means'
    average, at unit length."""
    return _less(x, keys, active).astype(np.float32)


def after(
    frame: Frame,
    n0: float,
    shares: np.ndarray,
    scales: np.ndarray,
    size: int,
    pulls: list[tuple[int, int]],
    minted: list[tuple[int, int, float]],
    alpha: float,
    counts: np.ndarray,
    t: np.ndarray,
    total: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Step 5: the shares (float32) and scales of the store's `total` concepts after a batch that started with `size`.
    A pull, (concept, script key) in the engine's order on a concept of `counts` memberships, moves its shares as the
    engine moves its centroid, `p <- (1 - a)p + a·e`, `a = max(0.01, alpha/√(n + 1))`, a row of no script `1/|S|` to
    each; a concept's pulls are then cut as the trust region cut its step (`t`). A minted concept, (concept, key,
    weight) for each activation, takes its weighted shares, evenly where its weights sum to zero. Every concept touched
    so takes the scale `Σ p_s r_s`; an untouched one keeps both."""
    count = len(frame.prior)
    each = np.vstack([np.eye(count), np.full(count, 1 / count)])
    p, k = np.zeros((total, count)), np.zeros(total)
    p[:size], k[:size] = shares[:size], scales[:size]
    start, memberships = p[:size].copy(), counts.astype(np.float64).copy()
    for concept, key in pulls:
        a = max(0.01, alpha / np.sqrt(memberships[concept] + 1))
        p[concept] = (1 - a) * p[concept] + a * each[key]
        memberships[concept] += 1
    pulled = np.unique(np.array([concept for concept, _ in pulls], dtype=np.int64))
    p[pulled] = start[pulled] + t[pulled, None] * (p[pulled] - start[pulled])
    weighted, plain = np.zeros((total, count)), np.zeros((total, count))
    for concept, key, weight in minted:
        weighted[concept] += weight * each[key]
        plain[concept] += each[key]
    born = np.unique(np.array([concept for concept, _, _ in minted], dtype=np.int64))
    sums = weighted[born].sum(axis=1, keepdims=True)
    evenly = plain[born] / plain[born].sum(axis=1, keepdims=True)
    p[born] = np.where(sums > 0, weighted[born] / np.where(sums > 0, sums, 1), evenly)
    held = p.astype(np.float32)
    touched = np.union1d(pulled, born)
    k[touched] = held[touched].astype(np.float64) @ frame.radii(n0)
    return held, k
