"""Online centring (`docs/plans/scale-mechanisms.md`, S1.4a): a growth run's script means learned from its own rows
while it grows, and its concepts moved with them. From the prior, a growth profile's `script_means`, per script and
per batch, before the batch is grown:

- a script that has taken fewer than `rows` (`N`) of its rows before the batch takes the batch's rows of it whole
  (their count `n`, sum and sum of squared lengths); from `n >= N` it is frozen;
- its mean is `(1 - w) · prior + w · m`, `m` the rows' mean and `w = min(1, n / N)`, and `r` is the rows'
  root-mean-square distance from that mean, `sqrt(q - 2<m, mean> + |mean|²)`, `q` their mean squared length;
- the batch is centred on the new means by `geometry.transform`, as a static arm on its own, a row of no script of
  the prior on the average of the means;
- a concept moves by each script's change of mean, weighted by the script's share of the concept's memberships so far,
  and is brought back to unit length: the change as it is (`raw`), over the script's `r` (`scaled`), or also over
  `L`, the length of the mean of the concept's members' rows as their batches centred them, at least 0.1
  (`resultant`); `none` moves no concept. A row of no script of the prior counts `1 / |S|` to each script.

The means depend on the rows alone, so they are computed once an arm (`walk`); the concepts' move needs the growth's
memberships, so it runs before each batch (`topology.grow`).

S2's rule (`docs/plans/adaptive-centring.md`), adaptive centring: a `Frame` keeps per script of the prior its current
rows' count and sum, retired rows subtracted, and the means rows are centred on now. Around each batch of the engine:
`Frame.counted` (step 1), `before` (step 2, the target, and step 3, the move where the largest drift reaches `eps`,
every concept re-projected from its anchor, `move`), `centre` (step 4's rows), then `after` (step 5, the touched
concepts' shares and scales), its cut learned by `trust`."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import geometry
import numpy as np
from ig_graph.engine import Activation, ConceptStore, EngineConfig, clamp_steps
from scipy import sparse

SHIFTS = ("none", "raw", "scaled", "resultant")  # the simpler first: the order the decision breaks a tie in
LENGTH_FLOOR = 0.1  # `resultant`'s least members' mean length
TINY = 1e-12  # S2: the least length a move divides by, and the least squared radius


@dataclasses.dataclass(frozen=True)
class Seen:
    """One script's rows taken so far."""

    rows: int
    total: np.ndarray
    squares: float

    def taken(self, x: np.ndarray, cap: int) -> Seen:
        if self.rows >= cap or not len(x):
            return self
        return Seen(self.rows + len(x), self.total + x.sum(axis=0), self.squares + float(np.einsum("ij,ij->", x, x)))

    def mean(self, prior: np.ndarray, cap: int) -> np.ndarray:
        if not self.rows:
            return prior
        w = min(1.0, self.rows / cap)
        mixed: np.ndarray = (1 - w) * prior + w * (self.total / self.rows)
        return mixed

    def radius(self, mean: np.ndarray) -> float:
        """1 before the first row: a script without rows keeps its prior, so it never moves a concept."""
        if not self.rows:
            return 1.0
        own = self.total / self.rows
        return math.sqrt(max(1e-12, self.squares / self.rows - 2 * float(own @ mean) + float(mean @ mean)))


@dataclasses.dataclass(frozen=True)
class Walk:
    """An arm's means and rows under online centring, and the concepts' move."""

    names: list[str]  # the prior's scripts
    keys: np.ndarray  # each row's index into `names`, `len(names)` for a row of none
    means: list[np.ndarray]  # per batch, scripts × dimensions: the means the batch is centred on
    radii: list[np.ndarray]  # per batch, each script's `r`
    rows: np.ndarray  # the rows as their batches were centred
    final: np.ndarray  # every row centred on the last batch's means
    shift: str
    summary: dict[str, Any]

    def move(self, store: ConceptStore, batch: int, acts: list[Activation]) -> None:
        """Before `batch` (counted from 0) is grown, the store's concepts moved by the change of means since the batch
        before; nothing when no mean moved, so a frozen run grows as one static space does."""
        if self.shift == "none" or not batch or store.is_empty:
            return
        change = self.means[batch] - self.means[batch - 1]
        if not change.any():
            return
        if self.shift != "raw":
            change = change / self.radii[batch][:, None]
        count = len(self.names)
        each = np.vstack([np.eye(count), np.full(count, 1 / count)]).astype(np.float32)  # a row's pull on each script
        chunks = np.fromiter((a["chunk_id"] for a in acts), dtype=np.int64, count=len(acts))
        concepts = np.fromiter((a["concept_id"] for a in acts), dtype=np.int64, count=len(acts))
        members = sparse.csr_array(
            (np.ones(len(acts), dtype=np.float32), (concepts, chunks)), shape=(len(store.chunk_counts), len(self.keys))
        )
        pulls = members @ each[self.keys]
        step = (pulls / np.maximum(pulls.sum(axis=1, keepdims=True), 1e-12)) @ change
        if self.shift == "resultant":
            length = np.linalg.norm(members @ self.rows, axis=1) / np.maximum(members.sum(axis=1), 1)
            step = step / np.maximum(length, LENGTH_FLOOR)[:, None]
        store.embeddings = geometry.unit(store.embeddings.astype(np.float64) - step)


def keys_of(data: dict[str, np.ndarray], names: list[str]) -> np.ndarray:
    """Each row's script as an index into `names` (`len(names)` for none), as `geometry.transform` keys a row: the
    export's script where it records them, else the row's language group (English Latin, else Cyrillic)."""
    found = (
        np.char.lower(data["scripts"].astype(str)).tolist()
        if "scripts" in data
        else geometry.static_keys(data["groups"], "script")
    )
    index = {name: i for i, name in enumerate(names)}
    return np.array([index.get(key, len(names)) for key in found], dtype=np.int64)


def walk(
    data: dict[str, np.ndarray], ends: np.ndarray, arm: dict[str, Any], prior: dict[str, np.ndarray] | None
) -> Walk:
    """The static arm `arm`'s `online` rows and shift over its rows in their batches, from its means (`prior`,
    `topology.means_of`: its scripts, less `global`). Each batch is centred by `geometry.transform` on the means it
    starts with, a script without rows on the prior's own, so a run whose means never move is the static arm's."""
    rows, shift = int(arm["online"]["rows"]), arm["online"]["shift"]
    if shift not in SHIFTS or rows < 1 or prior is None or arm.get("centre") != "static":
        raise SystemExit(f"online centring takes a static arm's means, rows from 1 and a shift in {SHIFTS}")
    names = sorted(name for name in prior if name not in ("global", *geometry.LANGUAGES))
    keys, x, now = keys_of(data, names), data["x"].astype(np.float64), dict(prior)

    def centred(cut: slice) -> np.ndarray:
        parts = {key: data[key][cut] for key in ("groups", "scripts") if key in data}
        return geometry.transform(data["x"][cut], ends, arm, None, parts.get("groups"), now, parts.get("scripts"))

    seen = [Seen(0, np.zeros(x.shape[1]), 0.0) for _ in names]
    means, radii, batches, frozen, start = [], [], [], dict[str, int](), 0
    for batch, end in enumerate(ends.tolist(), start=1):
        held = keys[start:end]
        seen = [s.taken(x[start:end][held == i], rows) for i, s in enumerate(seen)]
        now |= {name: s.mean(prior[name], rows) for name, s in zip(names, seen, strict=True)}
        means.append(np.stack([now[name] for name in names]).astype(np.float64))
        radii.append(np.array([s.radius(now[name]) for name, s in zip(names, seen, strict=True)]))
        batches.append(centred(slice(start, end)))
        frozen |= {name: batch for name, s in zip(names, seen, strict=True) if s.rows >= rows and name not in frozen}
        start = end
    final = centred(slice(None))
    summary: dict[str, Any] = {
        name: {
            "frozen_after": frozen.get(name),  # the batch, counted from 1, after which the script took no row
            "rows": seen[i].rows,
            "moved": round(float(np.linalg.norm(means[-1][i] - prior[name])), 4),  # the last mean from the prior's
            "radius": round(float(radii[-1][i]), 4),
        }
        for i, name in enumerate(names)
    }
    if "scripts" in data:
        summary["residual_final"] = geometry.residual(final, data["scripts"])
    return Walk(names, keys, means, radii, np.vstack(batches), final, shift, summary)


@dataclasses.dataclass(frozen=True)
class Frame:
    """S2's state of a run: per script of the prior, in the scripts' sorted order, the count and the sum (float64) of
    its current rows, and the means every row is centred on now, moved `shifts` times."""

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
        """Step 1: the rows `x` of the scripts `keys` (`keys_of`) added, or retired with `sign` -1; a row of no script
        of the prior is counted nowhere."""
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
    `anew` (the path pair's `step`), the scales are taken from the radii before the move. Returns the frame, the
    centroids, the scales and whether they moved; the very objects given when nothing moved."""
    target = frame.target(n0)
    if replay or float(np.linalg.norm(target - frame.active, axis=1).max(initial=0.0)) < eps:
        return frame, centroids, scales, False
    if anew:
        scales = shares.astype(np.float64) @ frame.radii(n0)
    centroids, scales = move(centroids, shares, scales, frame.active, target)
    return dataclasses.replace(frame, active=target, shifts=frame.shifts + 1), centroids, scales, True


def centre(x: np.ndarray, keys: np.ndarray, active: np.ndarray) -> np.ndarray:
    """Step 4's rows: each less its script's active mean, a row of no script of the prior less the means' average, at
    unit length; `geometry.transform`'s static arm by script on those means."""
    means = np.vstack([active, active.mean(axis=0)])
    return geometry.unit(x.astype(np.float64) - means[keys])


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
    each; a concept's pulls are then cut as the trust region cut its step (`t`, `trust`). A minted concept, (concept,
    key, weight) for each activation, takes its weighted shares, evenly where its weights sum to zero. Every concept
    touched so takes the scale `Σ p_s r_s`; an untouched one keeps both."""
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
