"""Adaptive centring in a growth run (04 §3.3, step 3c; §7.2): a growth profile's two keys, the run's frame in its
columns, and step 5 around the engine's batch, whose cut is learned from the engine's own update (`trust`);
`ig_common.centring` holds the rest of the rule."""

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from ig_common.centring import TINY, Frame, after
from ig_common.worker import JobFailed
from psycopg.types.json import Jsonb

from ig_graph.engine import Activation, ConceptStore, EngineConfig, clamp_steps

KEYS = ("prior_strength_rows", "centring_shift_threshold")  # `N0` and `eps`, both or neither, with `script_means`


@dataclasses.dataclass(frozen=True)
class Centring:
    """A growth profile's adaptive centring: its scripts sorted, their means (the prior), `N0` and `eps`."""

    names: list[str]
    prior: np.ndarray
    n0: float
    eps: float

    def frame(self, stats: Mapping[str, Any] | None, means: Mapping[str, Sequence[float]] | None, shifts: int) -> Frame:
        """A run's frame from its columns: no statistics, no rows yet; no means, the prior's."""
        frame = Frame.start(self.prior)
        count, total = frame.count, frame.total
        if stats is not None:
            count = np.array([stats["count"][name] for name in self.names], dtype=np.float64)
            total = np.array([stats["total"][name] for name in self.names], dtype=np.float64)
        active = frame.active if means is None else np.array([means[name] for name in self.names], dtype=np.float64)
        return Frame(frame.prior, count, total, active, shifts)

    def columns(self, frame: Frame) -> dict[str, Any]:
        """A frame as its run's columns (`script_stats`, `script_means`, `shifts`), with the largest weight the prior
        keeps in a target and the largest drift the deadband leaves pending."""
        weights = [self.n0 / (self.n0 + n) if self.n0 + n else 1.0 for n in frame.count.tolist()]
        stats = {
            "count": dict(zip(self.names, map(int, frame.count.tolist()), strict=True)),
            "total": dict(zip(self.names, frame.total.tolist(), strict=True)),
            "prior_weight": max(weights),
            "pending_drift": frame.drift(self.n0),
        }
        means = dict(zip(self.names, frame.active.tolist(), strict=True))
        return {"stats": Jsonb(stats), "means": Jsonb(means), "shifts": frame.shifts}


def centring_of(config: Mapping[str, Any]) -> Centring | None:
    """A growth profile's adaptive centring; none without its keys. One key alone, a key that is no number, a negative
    `N0`, an `eps` not above 0, or the keys without `script_means` of one width fail the job as `profile_mismatch`."""
    if not any(key in config for key in KEYS):
        return None
    n0, eps = (config.get(key, -1) for key in KEYS)  # a key left out: below its bound
    numbers = all(isinstance(value, int | float) and not isinstance(value, bool) for value in (n0, eps))
    widths = {len(mean) for mean in (config.get("script_means") or {}).values()}
    if not (numbers and n0 >= 0 and eps > 0 and len(widths) == 1):
        message = "adaptive centring takes both of its keys, N0 from 0 and eps above 0, with script means of one width"
        raise JobFailed("profile_mismatch", message, False)
    names = sorted(config["script_means"])
    prior = np.array([config["script_means"][name] for name in names], dtype=np.float64)
    return Centring(names, prior, float(n0), float(eps))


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


@dataclasses.dataclass(frozen=True)
class Anchored:
    """A batch's adaptive centring for step 10: the frame it leaves, every concept's shares and scale, the drift the
    batch found and whether the means moved."""

    frame: Frame
    shares: np.ndarray
    scales: np.ndarray
    drift: float
    moved: bool

    def touched(
        self,
        centring: Centring,
        cfg: EngineConfig,
        start: ConceptStore,
        acts: list[Activation],
        x: np.ndarray,
        keys: np.ndarray,
        ids: list[int],
        total: int,
        batch: int,
    ) -> Anchored:
        """Step 5 after the engine's batch on the rows `x` of the chunks `ids` (scripts `keys`), from the store as the
        batch found it (`start`): the engine's acts on the concepts it found are their pulls, in its order; the others
        minted the store's `total` concepts."""
        size, at = len(start.chunk_counts), {chunk: row for row, chunk in enumerate(ids)}
        pulled = [(a["concept_id"], at[a["chunk_id"]]) for a in acts if a["concept_id"] < size]
        t, _ = trust(cfg, start.embeddings, start.chunk_counts, [(c, x[row]) for c, row in pulled], batch)
        minted = [
            (a["concept_id"], int(keys[at[a["chunk_id"]]]), float(a["weight"])) for a in acts if a["concept_id"] >= size
        ]
        pulls = [(concept, int(keys[row])) for concept, row in pulled]
        shares, scales = after(
            self.frame,
            centring.n0,
            self.shares,
            self.scales,
            size,
            pulls,
            minted,
            cfg.centroid_alpha,
            start.chunk_counts,
            t,
            total,
        )
        return dataclasses.replace(self, shares=shares, scales=scales)
