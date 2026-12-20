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

S2's adaptive centring is the product's rule: `ig_common.centring`, its step 5 `ig_graph.adaptive.touch`."""

from __future__ import annotations

import dataclasses
import math
from typing import Any

import geometry
import numpy as np
from ig_graph.engine import Activation, ConceptStore
from scipy import sparse

SHIFTS = ("none", "raw", "scaled", "resultant")  # the simpler first: the order the decision breaks a tie in
LENGTH_FLOOR = 0.1  # `resultant`'s least members' mean length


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
