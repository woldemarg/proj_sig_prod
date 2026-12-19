"""Adaptive centring's harness (S2.1, `docs/plans/adaptive-centring.md`): the rule of `online` (`Frame`, `before`,
`centre`, `after`, `trust`) around the engine's batch, on streams that add and retire rows, against the product
profile's static means (`profile`), the current rows' own means (`own`) and a regrow's held target (`regrown`).

- A stream (`stream_of`) is a set of an export in an order, as `topology.prepare` gives it, in segments that end at
  its marks: a set's first quarter (`q1`) and its end (`final`); or the waves of `mg`, a genre's topics each, forked
  after the wave the design retires after: the last wave (`w3`), and the retirement of the design's draw (`r`) then
  the last wave (`w3r`). A stream may take its prior from a wave's own means (`mgf`).
- A form (`form_of`): `profile`, the stream's prior, static; `adaptive-<N0>-<eps>`, the rule; `step-<N0>-<eps>`, the
  rule with the scales taken anew at every move; `own`, each final mark's current rows grown on their own means;
  `regrown-<N0>`, the main mark's current rows on the rule's target over them, held.
- A growth (`grow`), per batch: the frame counts the batch's added or retired rows and moves where the drift reaches
  `eps`; the engine takes the added rows centred on the active means, and the touched concepts' shares and scales
  follow their pulls, cut as the trust region cut them; a retired row's memberships leave and its concepts' counts
  fall, as the growth job applies a retirement, and the engine takes nothing. A fork goes on from a copy.
- At a mark (`read`): the view of the current rows (concepts without a member left out, the related pairs kept
  between the rest, as the analytics export reads a run), its panel at each detection seed under the product's
  analytics profile and their median, the alignment under the active means (rule 4b), the recount of the statistics
  (rule 6) and the tracking bound; at the first mark, rule 4a's carry to every final mark; the state saved.
- `stage0`, the means without growth and the stream's demands; `grow`, an arm at a seed; `need`, the arm seeds the
  cascade asks for next; `decide`, the controls, the tolerance, the rules, the cascade and the verdict.

    adaptive.py stage0 <design> <dir>
    adaptive.py grow <design> <dir> <arm> <seed>
    adaptive.py need <design> <dir>
    adaptive.py decide <design> <dir>

An arm is `<form>@<stream>`; `ctl.` before it grows a reused graph again, `rep.` an arm a second time. Its files are
`<arm>.<seed>.json` and `<arm>.<seed>.<mark>.state.npz` beside the exports and the reused graphs.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import itertools
import json
import math
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import geometry
import numpy as np
import online
import topology
import verdict
from entity_kernels import medians
from entity_layer import held_out
from ig_analytics.profile import Profile
from ig_common import centring
from ig_graph import engine
from ig_graph.adaptive import trust
from ig_graph.snapshot import GraphSnapshot
from scipy import sparse
from sklearn.metrics import adjusted_mutual_info_score

SHARE = "l2_largest_share"
LEVELS = verdict.LEVELS
CORE = ("floors.", "grouping.")  # readiness's parts the core holds
RETIRED = "r"  # the retirement's mark
Event = tuple[str, np.ndarray]  # ("add" or "retire", the stream's rows)
NONE = np.empty((0, 2), dtype=np.int64)  # the entity layers: the map weighs entities 0, and `mg` has no links
Found = dict[str, dict[int, dict[str, Any]]]  # arm -> seed -> result


def config(design: dict[str, Any], seed: int) -> engine.EngineConfig:
    """The growth profile's engine values, the product's, at `seed`."""
    values = topology.profiles("ig_graph", design["growth_profile"])
    names = {field.name for field in dataclasses.fields(engine.EngineConfig)}
    return engine.EngineConfig(**{k: v for k, v in values.items() if k in names} | {"random_seed": seed})


def analytics_of(design: dict[str, Any]) -> Profile:
    return Profile(**topology.profiles("ig_analytics", design["analytics_profile"]))


def prior_of(design: dict[str, Any]) -> tuple[list[str], np.ndarray]:
    """The growth profile's script means, the scripts lower-cased and sorted, as `online.keys_of` keys a row."""
    stored = {
        name.lower(): mean
        for name, mean in topology.profiles("ig_graph", design["growth_profile"])["script_means"].items()
    }
    names = sorted(stored)
    return names, np.array([stored[name] for name in names], dtype=np.float64)


@dataclasses.dataclass(frozen=True)
class Segment:
    mark: str
    parent: str  # the mark it goes on from, "" from the start
    events: list[Event]


@dataclasses.dataclass
class Stream:
    name: str
    data: dict[str, np.ndarray]  # the rows in the stream's order, as `topology.prepare` gives them
    keys: np.ndarray  # each row's script, `online.keys_of`
    prior: np.ndarray
    segments: list[Segment]
    finals: list[str]  # the marks a path ends at
    cells: list[str]  # the marks a rule reads: the waves, else the end
    waves: bool  # level 2's range from the topics at the mark

    def chain(self, mark: str) -> list[Segment]:
        """The segments from the start to `mark`."""
        by = {segment.mark: segment for segment in self.segments}
        found = []
        while mark:
            found.append(by[mark])
            mark = by[mark].parent
        return found[::-1]

    def current(self, mark: str) -> np.ndarray:
        """The rows added and not retired by `mark`."""
        held = np.zeros(len(self.keys), dtype=bool)
        for segment in self.chain(mark):
            for kind, rows in segment.events:
                held[rows] = kind == "add"
        return held

    def after(self, start: str, mark: str) -> list[Event]:
        """The events after `start` up to `mark`."""
        chain = self.chain(mark)
        first = [segment.mark for segment in chain].index(start) + 1
        return [event for segment in chain[first:] for event in segment.events]


def adds(ends: np.ndarray, start: int, end: int) -> list[Event]:
    """The batches of the rows from `start` to `end`, cut at the stream's batch ends."""
    bounds = [start, *(int(e) for e in ends.tolist() if start < e < end), end]
    return [("add", np.arange(a, b)) for a, b in itertools.pairwise(bounds)]


def wave_ends(data: dict[str, np.ndarray], waves: dict[str, list[str]]) -> dict[str, int]:
    """Each wave's end row: the waves' rows in their order, each ending on a batch end (a load a wave)."""
    index = {topic: i for i, topics in enumerate(waves.values()) for topic in topics}
    wave = np.array([index[topic] for topic in data["topics"].tolist()])
    found = {name: int(np.searchsorted(wave, i, side="right")) for i, name in enumerate(waves)}
    if np.any(np.diff(wave) < 0) or not set(found.values()) <= set(data["ends"].tolist()):
        raise SystemExit("the waves are not loaded one after another, each ending on a batch")
    return found


def retired(data: dict[str, np.ndarray], design: dict[str, Any]) -> np.ndarray:
    """The rows of the design's draw: `share` of the documents of each topic and language of the retired wave, drawn
    by `random.Random("<seed>-<topic>-<language>")` from them in the stream's order."""
    spec, documents = design["retire"], data["documents"]
    groups: defaultdict[tuple[str, str], list[int]] = defaultdict(list)
    for start in np.flatnonzero(np.r_[True, documents[1:] != documents[:-1]]).tolist():
        if (topic := str(data["topics"][start])) in design["waves"][spec["wave"]]:
            groups[topic, str(data["languages"][start])].append(int(documents[start]))
    chosen = [
        document
        for (topic, language), held in sorted(groups.items())
        for document in random.Random(f"{spec['seed']}-{topic}-{language}").sample(held, int(len(held) * spec["share"]))
    ]
    return np.flatnonzero(np.isin(documents, chosen))


def own_means(
    stream_x: np.ndarray, keys: np.ndarray, rows: np.ndarray, prior: np.ndarray, n0: float = 0.0
) -> np.ndarray:
    """The rule's target over `rows` at `n0`: at 0, each script's mean of its rows, the prior's where it has none."""
    return centring.Frame.start(prior).counted(stream_x[rows], keys[rows]).target(n0)


def stream_of(design: dict[str, Any], directory: Path, name: str) -> Stream:
    spec = design["streams"][name]
    arm = {key: spec[key] for key in ("set", "order", "batch_size") if key in spec}
    corpus = design["sets"][spec["set"]]["corpus"]
    data = topology.prepare(topology.load(directory, f"{corpus}-{design['embedder']}"), arm, design)
    names, prior = prior_of(design)
    keys, ends, total = online.keys_of(data, names), data["ends"], len(data["x"])
    if "tails" not in spec:
        quarter = int(ends[np.searchsorted(ends, total / 4)])
        segments = [Segment("q1", "", adds(ends, 0, quarter)), Segment("final", "q1", adds(ends, quarter, total))]
        return Stream(name, data, keys, prior, segments, ["final"], ["final"], False)
    bounds, after = wave_ends(data, design["waves"]), design["retire"]["after"]
    *head, last = design["waves"]
    if head[-1] != after:
        raise SystemExit("the retirement comes after the wave before the last")
    segments, start, parent = [], 0, ""
    for wave in head:
        segments.append(Segment(wave, parent, adds(ends, start, bounds[wave])))
        start, parent = bounds[wave], wave
    tail = adds(ends, start, total)
    if "plain" in spec["tails"]:
        segments.append(Segment(last, after, tail))
    if "retired" in spec["tails"]:
        segments += [Segment(RETIRED, after, [("retire", retired(data, design))]), Segment(f"{last}r", RETIRED, tail)]
    if "prior" in spec:
        prior = own_means(data["x"], keys, np.arange(bounds[spec["prior"]]), prior)
    finals = [s.mark for s in segments if s.mark in (last, f"{last}r")]
    return Stream(name, data, keys, prior, segments, finals, [*head, *finals], True)


@dataclasses.dataclass(frozen=True)
class Form:
    kind: str  # profile, adaptive, step, own, regrown
    n0: float = 0.0
    eps: float = math.inf  # a static form never moves

    @property
    def learns(self) -> bool:
        return self.kind in ("adaptive", "step")


def form_of(name: str) -> Form:
    kind, *values = name.split("-")
    if kind in ("adaptive", "step") and len(values) == 2:
        return Form(kind, float(values[0]), float(values[1]))
    if kind == "regrown" and len(values) == 1:
        return Form(kind, float(values[0]))
    if kind in ("profile", "own") and not values:
        return Form(kind)
    raise SystemExit(f"no form {name!r}: profile, own, adaptive-<N0>-<eps>, step-<N0>-<eps> or regrown-<N0>")


def plan(stream: Stream, form: Form, main: str) -> list[tuple[Segment, np.ndarray]]:
    """The segments a form grows, each with the means a segment from the start starts on: the stream's own; for
    `own`, each final mark's current rows in the stream's order on their own means, for `regrown` the main mark's on
    the rule's target over them."""
    if form.kind not in ("own", "regrown"):
        return [(segment, stream.prior) for segment in stream.segments]
    found = []
    for mark in stream.finals if form.kind == "own" else [main]:
        held = stream.current(mark)
        events = [("add", r[held[r]]) for s in stream.chain(mark) for kind, r in s.events if kind == "add"]
        means = own_means(stream.data["x"], stream.keys, np.flatnonzero(held), stream.prior, form.n0)
        found.append((Segment(mark, "", [(kind, r) for kind, r in events if len(r)]), means))
    return found


@dataclasses.dataclass
class State:
    store: engine.ConceptStore
    acts: list[engine.Activation]
    frame: centring.Frame
    shares: np.ndarray  # concepts × scripts
    scales: np.ndarray
    batch: int = 0
    moves: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    @classmethod
    def start(cls, prior: np.ndarray) -> State:
        empty = np.zeros((0, len(prior)), dtype=np.float32)
        return cls(engine.ConceptStore(), [], centring.Frame.start(prior), empty, np.zeros(0))

    def graph(self) -> GraphSnapshot:
        return GraphSnapshot.from_state(self.store.embeddings, self.acts, [])

    def digest(self) -> str:
        parts = [self.store.embeddings, self.store.chunk_counts, self.frame.count, self.frame.total, self.frame.active]
        parts += [self.shares, self.scales, np.array([(a["chunk_id"], a["concept_id"]) for a in self.acts])]
        return hashlib.sha256(b"".join(np.ascontiguousarray(p).tobytes() for p in parts)).hexdigest()


def drift_of(frame: centring.Frame, n0: float) -> float:
    return float(np.linalg.norm(frame.target(n0) - frame.active, axis=1).max(initial=0.0))


def step(state: State, stream: Stream, form: Form, event: Event, cfg: engine.EngineConfig) -> None:
    """One batch of the stream on the state: steps 1 to 5 of the rule around the engine, or a retirement."""
    kind, rows = event
    x, keys = stream.data["x"][rows], stream.keys[rows]
    state.frame = state.frame.counted(x, keys, 1 if kind == "add" else -1)
    size, drift = len(state.store.chunk_counts), drift_of(state.frame, form.n0)
    centroids = state.store.embeddings if size else np.empty((0, x.shape[1]), dtype=np.float32)
    state.frame, centroids, state.scales, moved = centring.before(
        state.frame, centroids, state.shares, state.scales, form.n0, form.eps, anew=form.kind == "step"
    )
    if moved:
        state.moves.append({"batch": state.batch, "drift": round(drift, 6)})
    if moved and size:
        state.store.embeddings = centroids
    if kind == "retire":
        gone = np.isin(np.array([a["chunk_id"] for a in state.acts], dtype=np.int64), rows)
        np.subtract.at(
            state.store.chunk_counts, [a["concept_id"] for a, g in zip(state.acts, gone, strict=True) if g], 1
        )
        state.acts = [a for a, g in zip(state.acts, gone, strict=True) if not g]
    else:
        state.acts += grown(state, form, rows, keys, centring.centre(x, keys, state.frame.active), cfg)
    state.batch += 1


def grown(
    state: State, form: Form, rows: np.ndarray, keys: np.ndarray, x: np.ndarray, cfg: engine.EngineConfig
) -> list[engine.Activation]:
    """The engine's batch on the centred rows `x`; for a form that learns, the shares and scales after it. The pulls,
    replayed through the engine's own update, must give its centroids: the acts on concepts the batch found are its
    pulls, in its order."""
    size = len(state.store.chunk_counts)
    found, counts = state.store.embeddings.copy(), state.store.chunk_counts.copy()
    acts, _ = engine.run_batch(state.store, x, rows.tolist(), cfg, state.batch)
    if not form.learns:
        return acts
    at = {row: i for i, row in enumerate(rows.tolist())}
    pulled = [(a["concept_id"], at[a["chunk_id"]]) for a in acts if a["concept_id"] < size]
    t, replayed = trust(cfg, found, counts, [(c, x[i]) for c, i in pulled], state.batch)
    if size and not np.array_equal(replayed, state.store.embeddings[:size]):
        raise SystemExit(f"batch {state.batch}: the pulls replayed through the engine's update miss its centroids")
    minted = [
        (a["concept_id"], int(keys[at[a["chunk_id"]]]), float(a["weight"])) for a in acts if a["concept_id"] >= size
    ]
    pulls, n = [(c, int(keys[i])) for c, i in pulled], len(state.store.chunk_counts)
    state.shares, state.scales = centring.after(
        state.frame, form.n0, state.shares, state.scales, size, pulls, minted, cfg.centroid_alpha, counts, t, n
    )
    return acts


def view(
    graph: GraphSnapshot, pairs: list[tuple[int, int, float]]
) -> tuple[GraphSnapshot, list[tuple[int, int, float]]]:
    """The current rows' map: the concepts with a member, renumbered in order, and the related pairs between them, as
    the analytics export reads a run (its active concepts and the pairs of two of them)."""
    held = np.bincount(graph.act_concept, minlength=len(graph.centroids)) > 0
    new = np.cumsum(held) - 1
    kept = [(int(new[a]), int(new[b]), w) for a, b, w in pairs if held[a] and held[b]]
    shown = GraphSnapshot(
        graph.centroids[held], graph.act_chunk, new[graph.act_concept], graph.act_weight, *[np.empty(0)] * 3
    )
    return shown, kept


def alignment(shown: GraphSnapshot, x: np.ndarray) -> float:
    """Rule 4b: the median cosine between a concept's centroid and its members' mean, the rows centred as `x`."""
    members = sparse.csr_array(
        (np.ones(len(shown.act_chunk)), (shown.act_concept, shown.act_chunk)), shape=(len(shown.centroids), len(x))
    )
    return float(np.median(np.sum(geometry.unit(members @ x) * shown.centroids, axis=1)))


def recounted(frame: centring.Frame, stream: Stream, held: np.ndarray, rule: dict[str, Any]) -> bool:
    """Rule 6: the statistics equal a recount over the current rows, the sums within `recount` of their length."""
    fresh = centring.Frame.start(frame.prior).counted(stream.data["x"][held], stream.keys[held])
    gaps = np.linalg.norm(frame.total - fresh.total, axis=1)
    sizes = np.maximum(np.linalg.norm(fresh.total, axis=1), centring.TINY)
    return bool(np.array_equal(frame.count, fresh.count) and np.all(gaps <= rule["recount"] * sizes))


def tracking(frame: centring.Frame, form: Form) -> bool:
    """The rule's bound: `|own - active| <= N0/(N0 + n)·|own - prior| + eps` for every script with rows."""
    held = frame.count > 0
    own = frame.total[held] / frame.count[held, None]
    bound = form.n0 / (form.n0 + frame.count[held]) * np.linalg.norm(own - frame.prior[held], axis=1) + form.eps
    return bool(np.all(np.linalg.norm(own - frame.active[held], axis=1) <= bound + 1e-9))


def read(
    state: State, stream: Stream, form: Form, mark: str, cfg: engine.EngineConfig, design: dict[str, Any]
) -> dict[str, Any]:
    """A mark: the view's panel at every detection seed and their median, the alignment, the recount, the bound."""
    graph = state.graph()
    shown, pairs = view(graph, topology.related(graph.centroids, cfg))
    layers: dict[str, tuple[np.ndarray, dict[int, float]]] = {"mention": (NONE, {}), "name": (NONE, {})}
    profiles = [analytics_of(design).model_copy(update={"seed": seed}) for seed in design["detections"]]
    halves = held_out(shown, NONE, {})
    panels = [
        topology.panel(shown, cfg, stream.data, p, pairs=pairs, entity_layers=layers, held=halves, reach=False)
        for p in profiles
    ]
    held, frame = stream.current(mark), state.frame
    weight = form.n0 / (form.n0 + frame.count) if form.n0 else np.zeros(len(frame.count))
    return {
        "panels": panels,
        "median": medians(panels),
        "alignment": alignment(shown, centring.centre(stream.data["x"], stream.keys, frame.active)),
        "recount": recounted(frame, stream, held, design["rule"]),
        "tracking": tracking(frame, form) if form.learns else None,
        "shifts": frame.shifts,
        "moved": state.moves,  # each move's batch and drift
        "pending": round(drift_of(frame, form.n0), 6),
        "prior_weight": round(float(weight.max(initial=0.0)), 4),
        "rows": int(held.sum()),
        "topics": len(set(stream.data["topics"][held].tolist())),
        "concepts": len(graph.centroids),  # the run's, those without a member included
    }


def carry(state: State, stream: Stream, form: Form, rule: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Rule 4a, at the first mark: its concepts, with their shares and scales and no pull, carried to each final mark
    through the means at the carry's `eps`, against their direct projection onto that mark's means."""
    found = {}
    first = stream.chain(stream.finals[0])[0].mark
    for final in stream.finals:
        frame, centroids, scales, moves = state.frame, state.store.embeddings, state.scales, 0
        for kind, rows in stream.after(first, final):
            frame = frame.counted(stream.data["x"][rows], stream.keys[rows], 1 if kind == "add" else -1)
            frame, centroids, scales, moved = centring.before(
                frame, centroids, state.shares, scales, form.n0, rule["carry"]["eps"]
            )
            moves += moved
        direct, _ = centring.move(state.store.embeddings, state.shares, state.scales, state.frame.active, frame.active)
        gap = float(np.abs(centroids.astype(np.float64) - direct).max(initial=0.0))
        found[final] = {"moves": moves, "gap": gap, "holds": gap <= rule["carry"]["per_move"] * max(1, moves)}
    return found


def restored(path: Path, stream: Stream) -> State:
    """A reused graph as the state of a static growth over the stream's rows."""
    with np.load(path) as saved:
        centroids, chunks, concepts, weights = (saved[key] for key in topology.SAVED)
    state = State.start(stream.prior)
    state.store.embeddings, state.store.chunk_counts = centroids, np.bincount(concepts, minlength=len(centroids))
    state.acts = [
        {"chunk_id": c, "concept_id": k, "weight": w}
        for c, k, w in zip(chunks.tolist(), concepts.tolist(), weights.tolist(), strict=True)
    ]
    held = stream.current(stream.finals[0])
    state.frame = state.frame.counted(stream.data["x"][held], stream.keys[held])
    return state


def save(state: State, path: Path) -> None:
    graph, frame = state.graph(), state.frame
    arrays: dict[str, Any] = {key: getattr(graph, key) for key in topology.SAVED}
    arrays |= {"chunk_counts": state.store.chunk_counts, "prior": frame.prior, "count": frame.count}
    arrays |= {"total": frame.total, "active": frame.active, "shifts": np.array(frame.shifts)}
    np.savez(path, **arrays, shares=state.shares, scales=state.scales)


def grow(design: dict[str, Any], path: Path, directory: Path, arm: str, seed: int) -> dict[str, Any]:
    """An arm at a seed (the module's growth, above), its marks read and saved as `<arm>.<seed>...`."""
    base = arm.removeprefix("ctl.").removeprefix("rep.")
    name, _, chosen = base.partition("@")
    form, stream, cfg = form_of(name), stream_of(design, directory, chosen), config(design, seed)
    stem, started = f"{arm}.{seed}", time.perf_counter()
    result: dict[str, Any] = {"arm": arm, "seed": seed, "config": dataclasses.asdict(cfg), "marks": {}, "carry": None}
    result |= {"finals": stream.finals, "cells": stream.cells, "fork": None}
    if arm == base and (reused := design["reuse"].get(base)):
        state = restored(directory / f"{verdict.stem(design, reused, seed)}.snapshot.npz", stream)
        result |= {"reused": reused, "marks": {m: read(state, stream, form, m, cfg, design) for m in stream.finals}}
    else:
        states: dict[str, tuple[State, str]] = {}
        forks: list[bool] = []
        main = design["cascade"]["main"].get(chosen, "")
        for segment, means in plan(stream, form, main):
            if segment.parent:
                parent, sealed = states[segment.parent]
                forks.append(parent.digest() == sealed)  # an earlier tail left the state it went on from as it was
                state = copy.deepcopy(parent)
            else:
                state = State.start(means)
            for event in segment.events:
                step(state, stream, form, event, cfg)
            states[segment.mark] = state, state.digest()
            if form.learns and not segment.parent:
                result["carry"] = carry(state, stream, form, design["rule"])
            if segment.mark in stream.cells or segment.mark == RETIRED:
                result["marks"][segment.mark] = read(state, stream, form, segment.mark, cfg, design)
                save(state, directory / f"{stem}.{segment.mark}.state.npz")
        result["fork"] = all(forks) if forks else None
    result |= {"seconds": round(time.perf_counter() - started, 1), "provenance": topology.provenance(path)}
    (directory / f"{stem}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    return result


def walk(stream: Stream, n0: float, eps: float) -> dict[str, dict[str, Any]]:
    """The means alone over the stream's segments: per mark, its segment's moves, their largest drift, the prior's
    weight by script, the current rows' residual under the active means, the frame."""
    x, scripts = stream.data["x"], stream.data["scripts"]
    none, shares = np.empty((0, x.shape[1]), np.float32), np.zeros((0, len(stream.prior)), np.float32)
    found: dict[str, dict[str, Any]] = {}
    for segment in stream.segments:
        frame: centring.Frame = found[segment.parent]["frame"] if segment.parent else centring.Frame.start(stream.prior)
        moves, largest = 0, 0.0
        for kind, rows in segment.events:
            frame = frame.counted(stream.data["x"][rows], stream.keys[rows], 1 if kind == "add" else -1)
            drift = drift_of(frame, n0)
            frame, _, _, moved = centring.before(frame, none, shares, np.zeros(0), n0, eps)
            moves, largest = moves + moved, max(largest, drift if moved else 0.0)
        held = stream.current(segment.mark)
        residual = geometry.residual(centring.centre(x[held], stream.keys[held], frame.active), scripts[held])
        weight = [round(n0 / (n0 + n), 4) for n in frame.count.tolist()]
        found[segment.mark] = {"moves": moves, "largest": round(largest, 6), "prior_weight": weight, "frame": frame}
        found[segment.mark]["residual"] = residual
    return found


def stage0(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """Stage 0, no growth: per stream and form, the means' moves and the residual; on the wave streams the rows by
    script, language and wave, the waves' means apart, and the demands; the path pair's `eps`; the retirement's draw."""
    demand, cascade, failed = design["stage0"], design["cascade"], list[str]()
    grid = [(n0, eps) for n0 in cascade["n0"] for eps in cascade["eps"]]
    path = cascade["path"]
    forms = sorted(
        {*grid, *((n0, design["rule"]["carry"]["eps"]) for n0 in cascade["n0"])}
        | {(path["n0"], e) for e in path["eps"]}
    )
    report: dict[str, Any] = {}
    for name, spec in design["streams"].items():
        stream = stream_of(design, directory, name)
        shown = {}
        for n0, eps in forms:
            walked = walk(stream, n0, eps)
            shown[f"{n0:g}-{eps:g}"] = {m: {k: v for k, v in w.items() if k != "frame"} for m, w in walked.items()}
            if stream.waves and "prior" not in spec:
                label, carrying = f"{name} {n0:g}-{eps:g}", eps == design["rule"]["carry"]["eps"]
                failed += demands(stream, walked, (n0, eps) in grid, carrying, demand, label)
        report[name] = {"forms": shown}
        if stream.waves:
            report[name] |= waves_of(stream, design, demand, failed)
        if name == path["stream"]:
            mg = stream
    plain, walked = [s.mark for s in mg.chain(mg.finals[0])], report[path["stream"]]["forms"]
    moves = {e: sum(walked[f"{path['n0']:g}-{e:g}"][m]["moves"] for m in plain) for e in path["eps"]}
    rows = np.flatnonzero(mg.current(RETIRED) != mg.current(mg.chain(RETIRED)[-2].mark))
    titles = sorted(set(mg.data["titles"][mg.data["documents"][rows]].tolist()))
    (directory / "retired.json").write_text(json.dumps(titles, ensure_ascii=False, indent=1), encoding="utf-8")
    path_eps = max((e for e, n in moves.items() if n >= path["moves"]), default=path["fallback"])
    return {"ok": not failed, "failed": failed, "path_eps": path_eps, "streams": report}


def demands(
    stream: Stream, walked: dict[str, dict[str, Any]], gridded: bool, carrying: bool, demand: dict[str, Any], label: str
) -> list[str]:
    """Stage 0's moves: a grid form moves `moves` times on every path and `per_wave` in every wave (the retirement
    counted in the wave after it); the carry's `eps` moves `carry_moves` times after the first wave, or at every batch
    after it where fewer batches follow (a move is a batch's at most)."""
    failed = []
    for final in stream.finals:
        chain = stream.chain(final)
        per = [walked[s.mark]["moves"] for s in chain if s.mark != RETIRED]
        if RETIRED in walked and final.endswith("r"):
            per[-1] += walked[RETIRED]["moves"]
        if gridded and (sum(per) < demand["moves"] or min(per) < demand["per_wave"]):
            failed.append(f"{label}: {per} moves by wave to {final}")
        after = min(demand["carry_moves"], sum(len(s.events) for s in chain[1:]))
        if carrying and sum(walked[s.mark]["moves"] for s in chain[1:]) < after:
            failed.append(f"{label}: fewer than {after} moves after the first wave to {final}")
    return failed


def waves_of(stream: Stream, design: dict[str, Any], demand: dict[str, Any], failed: list[str]) -> dict[str, Any]:
    """A wave stream's rows by wave, script and language, its waves' means apart by script, and the agreement of the
    current rows' topics with their languages and scripts at every mark."""
    data, names = stream.data, prior_of(design)[0]
    wave = {topic: w for w, topics in design["waves"].items() for topic in topics}
    found: dict[str, Any] = {"rows": {}, "apart": {}, "ami": {}}
    labels = np.array([wave[t] for t in data["topics"].tolist()])
    rows = Counter(zip(labels.tolist(), data["scripts"].tolist(), data["languages"].tolist(), strict=True))
    found["rows"] = {f"{w}/{s}/{lang}": n for (w, s, lang), n in sorted(rows.items())}
    for w in design["waves"]:
        for s in names:
            got = sum(n for (v, script, _), n in rows.items() if v == w and script.lower() == s)
            if abs(got - demand["rows"]) > demand["within"] * demand["rows"]:
                failed.append(f"{stream.name}: {w} holds {got} {s} rows")
    means = {w: own_means(data["x"], stream.keys, np.flatnonzero(labels == w), stream.prior) for w in design["waves"]}
    means["prior"] = stream.prior
    found["apart"] = {
        f"{a}-{b}": [round(float(d), 4) for d in np.linalg.norm(means[a] - means[b], axis=1)]
        for a, b in itertools.combinations(means, 2)
    }
    for mark in stream.cells + [RETIRED]:
        held = stream.current(mark)
        topics = data["topics"][held]
        pair = [adjusted_mutual_info_score(topics, data[key][held]) for key in ("languages", "scripts")]
        found["ami"][mark] = [round(float(v), 4) for v in pair]
        if max(pair) >= demand["ami"]:
            failed.append(f"{stream.name}: the topics at {mark} agree with the languages or scripts at {max(pair):.3f}")
    return found


# The rules, the cascade and the verdict, on the saved results.


def results(directory: Path) -> Found:
    found: Found = defaultdict(dict)
    for path in directory.glob("*@*.json"):
        result = json.loads(path.read_text(encoding="utf-8"))
        if "marks" in result:
            found[result["arm"]][int(result["seed"])] = result
    return found


def point(found: Found, arm: str, seed: int, mark: str) -> dict[str, Any]:
    shown = found[arm][seed]["marks"][mark]
    return dict(shown["median"]) | {"alignment": shown["alignment"]}


def derangements(count: int) -> list[tuple[int, ...]]:
    return [p for p in itertools.permutations(range(count)) if all(i != j for i, j in enumerate(p))]


def tolerance(values: list[float], floor: float, quantile: float) -> float:
    """The null of a median paired difference from the base: over every pairing of the base's seeds with one another
    that pairs none with itself, the `quantile` of the median difference's absolute value, linear between the
    ordered values; at least `floor`."""
    nulls = [abs(statistics.median(values[j] - values[i] for i, j in enumerate(p))) for p in derangements(len(values))]
    return max(floor, float(np.quantile(nulls, quantile))) if nulls else floor


def parts(
    mine: dict[str, Any],
    bases: list[dict[str, Any]],
    owns: list[dict[str, Any]] | None,
    rule: dict[str, Any],
    chosen: str,
) -> dict[str, bool]:
    """Readiness's parts (`verdict.ready`'s) at one seed's point: each primary marker within the loosest of the base's
    one-sided bound, `own`'s and the healthy level; the absolute floors; the grouping; the concept guard one-sided
    against the base's first seed; level 1's topic agreement not below the base's lowest by more than the margin."""
    wrapped, found = verdict.wrapped, {}
    looser = verdict.bounds(wrapped(owns), rule) if owns else {}
    for marker, (low, high) in verdict.bounds(wrapped(bases), rule).items():
        low, high = min(low, looser.get(marker, (low, high))[0]), max(high, looser.get(marker, (low, high))[1])
        found[f"holds.{marker}"] = low <= mine[marker] <= max(high, rule["healthy"].get(marker, high))
    found |= {f"floors.{m}": ok for m, ok in verdict.scores(wrapped([mine]), rule["absolute"]).items()}
    found |= {f"grouping.{k}": ok for k, ok in verdict.grouping(wrapped([mine]), rule, chosen).items()}
    found["guards.concepts"] = mine["concepts"] >= (1 - rule["concepts_band"]) * bases[0]["concepts"]
    found["guards.topic"] = mine["ami_topic_l1"] >= min(b["ami_topic_l1"] for b in bases) - rule["topic_margin"]
    return found


def ready(
    mine: list[dict[str, Any]],
    bases: list[dict[str, Any]],
    owns: list[dict[str, Any]] | None,
    rule: dict[str, Any],
    chosen: str,
) -> dict[str, Any]:
    """Rule 1, seed by seed: each part the base passes at most of its seeds, held by the form at every seed but one at
    most; the core, its floors and grouping."""
    base = [parts(b, bases, owns, rule, chosen) for b in bases]
    form = [parts(m, bases, owns, rule, chosen) for m in mine]
    held = {key: sum(not f[key] for f in form) <= 1 for key in base[0] if 2 * sum(b[key] for b in base) > len(base)}
    return {"parts": held, "ready": all(held.values()), "core": all(v for k, v in held.items() if k.startswith(CORE))}


def cell(design: dict[str, Any], found: Found, arm: str, mark: str, seeds: list[int]) -> dict[str, Any]:
    """Rules 1 to 6 for an arm against `profile` on its stream at a mark, over `seeds`, and the core it holds."""
    chosen = arm.partition("@")[2]
    spec, rule, floors, q = (
        design["streams"][chosen],
        design["rule"],
        design["rule"]["floors"],
        design["rule"]["quantile"],
    )
    mine, bases = (
        [point(found, arm, s, mark) for s in seeds],
        [point(found, f"profile@{chosen}", s, mark) for s in seeds],
    )
    own = design["own"].get(chosen)
    owns = [point(found, own, s, mark) for s in seeds] if own and mark in found[own][seeds[0]]["marks"] else None
    first, pairs = found[arm][seeds[0]], list(zip(mine, bases, strict=True))
    if "tails" in spec:  # a wave stream: level 2's range from the topics at the mark
        topics = int(first["marks"][mark]["topics"])
        rule = rule | {"grouping": rule["grouping"] | {"l2_range": {spec["set"]: [math.ceil(topics / 4), 2 * topics]}}}

    def tol(key: str, floor: str, less: str | None = None) -> float:
        return tolerance([b[key] - (b[less] if less else 0.0) for b in bases], floors[floor], q)

    def moved(key: str, less: str | None = None) -> float:
        return float(verdict.moved(pairs, key, less))

    one = ready(mine, bases, owns, rule, spec["set"])
    reads = {f"topic_{level}": (moved(f"ami_topic_{level}"), tol(f"ami_topic_{level}", "topic")) for level in LEVELS}
    reads["share"] = moved(SHARE), tol(SHARE, "share")
    if mark in first["finals"]:
        reads["aligned"] = moved("alignment"), tol("alignment", "alignment")
    if chosen == design["cascade"]["thin"]:
        purity, balance = "language_purity_l2", ("ami_topic_l2", "ami_language_l2")
        reads["purity"] = moved(purity), tol(purity, "purity")
        reads["balance"] = moved(*balance), tol(balance[0], "balance", balance[1])
    agreement = [reads.pop(f"topic_{level}") for level in LEVELS]
    rules = {"ready": one["ready"], "topic": all(d >= -t for d, t in agreement)}
    # the share and the purity must not rise beyond their tolerance; the rest must not fall beyond theirs
    rules |= {key: d <= t if key in ("share", "purity") else d >= -t for key, (d, t) in reads.items()}
    reads |= {f"topic_{level}": read for level, read in zip(LEVELS, agreement, strict=True)}
    if form_of(arm.partition("@")[0].removeprefix("ctl.").removeprefix("rep.")).learns:
        rules["recount"] = all(found[arm][s]["marks"][mark]["recount"] for s in seeds)
        if mark in first["finals"]:
            rules["carry"] = all(found[arm][s]["carry"][mark]["holds"] for s in seeds)
    core = one["core"] and rules.get("recount", True) and rules.get("carry", True)
    return {"rules": rules, "core": core, "parts": one["parts"], "reads": reads}


def gain(design: dict[str, Any], found: Found, arm: str, mark: str, seeds: list[int]) -> dict[str, Any]:
    """Rule 7 on a main stream at its last mark: per level, the form's median difference of topic agreement from
    `profile` (`gain`) and `own`'s (`ceiling`); a level judges where the ceiling is `judge` tolerances at least; the
    form gains on a judging level by one tolerance, or by `half` the ceiling with the difference above zero at every
    seed but one at most; or, on a judging stream, when its topic agreement holds and its largest share falls beyond
    its tolerance. None where no level judges."""
    chosen, rule = arm.partition("@")[2], design["rule"]
    q, floors = rule["quantile"], rule["floors"]
    mine, bases = (
        [point(found, arm, s, mark) for s in seeds],
        [point(found, f"profile@{chosen}", s, mark) for s in seeds],
    )
    owns = [point(found, design["own"][chosen], s, mark) for s in seeds]
    levels = {}
    for level in LEVELS:
        key = f"ami_topic_{level}"
        t = tolerance([b[key] for b in bases], floors["topic"], q)
        diffs = [m[key] - b[key] for m, b in zip(mine, bases, strict=True)]
        g, c = statistics.median(diffs), statistics.median(o[key] - b[key] for o, b in zip(owns, bases, strict=True))
        judges = c >= rule["judge"] * t
        gains = judges and (g >= t or (g >= rule["half"] * c and sum(d <= 0 for d in diffs) <= 1))
        levels[level] = {"gain": g, "ceiling": c, "tolerance": t, "judges": judges, "gains": gains}
        levels[level] |= {"share": g / c if judges else None, "slack": t / c if judges else None}
    fall = statistics.median(m[SHARE] - b[SHARE] for m, b in zip(mine, bases, strict=True))
    lower = fall <= -tolerance([b[SHARE] for b in bases], floors["share"], q)
    judging = [level for level in LEVELS if levels[level]["judges"]]
    holding = all(levels[level]["gain"] >= -levels[level]["tolerance"] for level in LEVELS)
    gains = (any(levels[level]["gains"] for level in judging) or (holding and lower)) if judging else None
    best = max(judging, key=lambda level: levels[level]["share"], default=None)
    weakest = None if best is None else {"share": levels[best]["share"], "slack": levels[best]["slack"]}
    return {"levels": levels, "share_fall": fall, "gains": gains, "weakest": weakest}


def outcome(core: bool, holds: bool, gains: list[bool | None]) -> str:
    """The verdict's partition: without the core outside the oracle, `leave`; with it, `build` when every cell holds
    and some main stream judges and every judging one gains, `leave` when a stream judges and none gains, else
    `review`."""
    judging = [g for g in gains if g is not None]
    if not core:
        return "leave"
    if holds and judging and all(judging):
        return "build"
    return "leave" if judging and not any(judging) else "review"


def missed(cells: dict[str, dict[str, Any]], rules: list[str]) -> int:
    return sum(not c["rules"][r] for c in cells.values() for r in rules if r in c["rules"])


def broken(cells: dict[str, dict[str, Any]], oracle: str) -> bool:
    """The core broken in a cell outside the oracle's stream."""
    return any(not c["core"] for key, c in cells.items() if key.split("/")[0] != oracle)


def picks(eligible: list[str], count: dict[str, int]) -> list[str]:
    """Stage A's two: the fewest missed cells, ties to the larger `eps`, then the larger `N0`; then among the rest the
    fewest, ties to the smaller `N0`, then the smaller `eps`."""
    if not eligible:
        return []
    first = min(eligible, key=lambda f: (count[f], -form_of(f).eps, -form_of(f).n0))
    rest = [f for f in eligible if f != first]
    return [first] + ([min(rest, key=lambda f: (count[f], form_of(f).n0, form_of(f).eps))] if rest else [])


def finalist(forms: list[str], count: dict[str, int], weakest: dict[str, dict[str, float] | None]) -> str:
    """Stage B1's: the fewest missed cells; then the larger share of the ceiling on the weakest main stream, two
    shares within the smaller one's slack (the tolerance over the ceiling) tied, as two forms without a judging
    stream; ties to the larger `eps`, then the larger `N0`."""
    best = min(count[f] for f in forms)
    tied = [f for f in forms if count[f] == best]
    shared = {f: w for f in tied if (w := weakest[f]) is not None}
    if shared:
        top = max(w["share"] for w in shared.values())
        tied = [f for f, w in shared.items() if top - w["share"] <= w["slack"]]
    return max(tied, key=lambda f: (form_of(f).eps, form_of(f).n0))


def controls(design: dict[str, Any], directory: Path, found: Found) -> dict[str, Any]:
    """The exports' hashes; a reused graph grown again; an arm grown twice; every fork's tails from one state; the
    tracking bound at every mark."""
    given, seed = design["controls"], design["seeds"][0]
    checks: dict[str, Any] = {"exports": exported(design, directory)}

    def same(left: str, right: str, keys: tuple[str, ...]) -> bool:
        with np.load(directory / left) as one, np.load(directory / right) as other:
            return all(np.array_equal(one[key], other[key]) for key in keys)

    for arm, saved in given["regrow"].items():
        final, snapshot = found[arm][seed]["finals"][-1], f"{verdict.stem(design, saved, seed)}.snapshot.npz"
        checks[arm] = same(f"{arm}.{seed}.{final}.state.npz", snapshot, topology.SAVED)
    for arm, base in given["repeat"].items():
        marks, keys = found[arm][seed]["marks"], ("centroids", "shares", "scales", "total")
        states = all(same(f"{arm}.{seed}.{m}.state.npz", f"{base}.{seed}.{m}.state.npz", keys) for m in marks)
        checks[arm] = states and all(marks[m]["median"] == found[base][seed]["marks"][m]["median"] for m in marks)
    every = [r for seeds in found.values() for r in seeds.values()]
    checks["forks"] = all(r["fork"] is not False for r in every)
    checks["tracking"] = all(m["tracking"] is not False for r in every for m in r["marks"].values())
    checks["passed"] = all(v for v in checks.values() if isinstance(v, bool))
    return checks


def exported(design: dict[str, Any], directory: Path) -> bool:
    """Every set's export has a hash in the design, and each export its hash."""
    given = design["controls"]["exports"]
    names = {f"{spec['corpus']}-{design['embedder']}" for spec in design["sets"].values()}
    sums = {name: hashlib.sha256((directory / f"{name}.npz").read_bytes()).hexdigest() for name in given}
    return names <= set(given) and sums == given


def decide(design: dict[str, Any], directory: Path) -> dict[str, Any]:
    """The controls, then the cascade (stages A, B1, B2) and the verdict; `need` lists the arm seeds a stage lacks."""
    zero = json.loads((directory / "stage0.json").read_text(encoding="utf-8"))
    if not zero["ok"]:
        return {"stage": "0", "failed": zero["failed"], "need": []}
    found, cascade, need = results(directory), design["cascade"], list[tuple[str, int]]()
    three, five = design["seeds"], design["seeds"] + design["new_seeds"]
    oracle, main, thin = cascade["oracle"], cascade["main"], cascade["thin"]

    def have(arms: list[str], seeds: list[int]) -> bool:
        missing = [(a, s) for a in arms for s in seeds if s not in found.get(a, {})]
        need.extend(m for m in missing if m not in need)
        return not missing

    checked = [*design["controls"]["regrow"], *itertools.chain(*design["controls"]["repeat"].items())]
    grid = [f"adaptive-{n0}-{eps}" for n0 in cascade["n0"] for eps in cascade["eps"]]
    if not (have(checked, three[:1]) & have([f"{f}@{s}" for f in [*grid, "profile"] for s in cascade["A"]], three)):
        return {"stage": "A", "need": need}
    checks = controls(design, directory, found)
    if not checks["passed"]:
        return {"stage": "controls", "controls": checks, "need": []}

    def cells(form: str, streams: list[str], seeds: list[int]) -> dict[str, dict[str, Any]]:
        return {
            f"{s}/{m}": cell(design, found, f"{form}@{s}", m, seeds)
            for s in streams
            for m in found[f"{form}@{s}"][seeds[0]]["cells"]
        }

    stage_a = {form: cells(form, cascade["A"], three) for form in grid}
    count_a = {form: missed(stage_a[form], cascade["count_a"]) for form in grid}
    chosen = picks([form for form in grid if not broken(stage_a[form], oracle)], count_a)
    decided: dict[str, Any] = {"controls": checks, "stage_a": {"cells": stage_a, "missed": count_a, "picks": chosen}}
    if not chosen:
        return decided | {"stage": "A", "outcome": "leave", "need": []}
    if not have([f"{f}@{s}" for f in [*chosen, "profile"] for s in cascade["B"]] + ["own@mg"], three):
        return decided | {"stage": "B1", "need": need}
    stage_b = {form: cells(form, cascade["B"], three) for form in chosen}
    left = [form for form in chosen if not broken(stage_b[form], oracle)]
    gains = {form: {s: gain(design, found, f"{form}@{s}", m, three) for s, m in main.items()} for form in left}
    count_b = {form: missed(stage_a[form] | stage_b[form], cascade["count_b"]) for form in left}
    weakest = {
        form: min((g["weakest"] for g in gains[form].values() if g["weakest"]), key=lambda w: w["share"], default=None)
        for form in left
    }
    decided["stage_b1"] = {"cells": stage_b, "missed": count_b, "gains": gains, "weakest": weakest}
    if not left:
        return decided | {"stage": "B1", "outcome": "leave", "need": []}
    final = finalist(left, count_b, weakest)
    n0 = int(form_of(final).n0)
    pair = [f"{kind}-{cascade['path']['n0']}-{zero['path_eps']:g}@mg" for kind in ("adaptive", "step")]
    one = [cascade["readout_seed"]]
    ready_b2 = have([f"{f}@{s}" for f in (final, "profile") for s in cascade["B"]] + ["own@mg"], design["new_seeds"])
    ready_b2 &= have([f"{f}@{thin}" for f in (final, "profile")], three) & have([f"regrown-{n0}@mg", *pair], one)
    decided["finalist"] = final
    if not ready_b2:
        return decided | {"stage": "B2", "need": need}
    every = cells(final, [s for s in cascade["A"]] + [thin], three) | cells(final, cascade["B"], five)
    core = not broken(every, oracle)
    holds = all(all(c["rules"].values()) and c["core"] for c in every.values())
    judged = {s: gain(design, found, f"{final}@{s}", m, five) for s, m in main.items()}
    new = {s: gain(design, found, f"{final}@{s}", m, design["new_seeds"]) for s, m in main.items()}
    shown = [f"{final}@mg", "profile@mg", "own@mg", f"regrown-{n0}@mg", *pair]
    reads = {arm: point(found, arm, one[0], main["mg"]) for arm in shown}
    verdict_is = outcome(core, holds, [g["gains"] for g in judged.values()])
    decided |= {"verdict": {"cells": every, "core": core, "holds": holds, "gains": judged, "new_seeds": new}}
    return decided | {"stage": "verdict", "outcome": verdict_is, "read_outs": reads, "need": []}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("stage0", "need", "decide", "grow"):
        command = commands.add_parser(name)
        command.add_argument("design", type=Path)
        command.add_argument("dir", type=Path)
        if name == "grow":
            command.add_argument("arm")
            command.add_argument("seed", type=int)
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "grow":
        grow(design, args.design, args.dir, args.arm, args.seed)
    elif args.command == "stage0":
        found = stage0(design, args.dir) | {"provenance": topology.provenance(args.design)}
        (args.dir / "stage0.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(json.dumps({"ok": found["ok"], "failed": found["failed"], "path_eps": found["path_eps"]}))
    else:
        found = decide(design, args.dir)
        if args.command == "need":
            print("\n".join(f"{arm} {seed}" for arm, seed in found["need"]))
        else:
            found["provenance"] = topology.provenance(args.design)
            (args.dir / "decide.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
            print(json.dumps({k: found.get(k) for k in ("stage", "outcome", "finalist", "need")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
