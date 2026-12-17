"""Controlled experiments on the latent graph's topology under one corpus's vectors (#206: the design and its rules
in `docs/plans/gemini-topology-experiments.md`, the arms and every rule parameter in `design.json`; #260, multilingual
corpora: `docs/plans/multilingual-topology-experiments.md` and `design-multilingual.json`; #272, the entity weight of
the multilingual map: `docs/plans/entity-weight-experiments.md` and `design-entity.json`; the balance of the map's
top level: `docs/plans/domain-balance-experiments.md` and `design-domains.json`).

    topology.py export <corpus> <file> [--texts]   a corpus's added chunks in batch order, under its bound embedding
                                                   profile: vectors, batch bounds, documents and their titles, text
                                                   hashes, each chunk's language group (`geometry.group`), the
                                                   chunks' mentions of bridging anchors and every entity link of
                                                   either layer (IG_ADMIN_DATABASE_URL); with --texts, the texts
                                                   beside it in `<file>.texts.json`. Both files hold the texts'
                                                   content and stay outside the repository
    topology.py run <design> <dir> [arm ..] [--holdout | --alone]
                                                   each arm, or those named: its vectors (`<dir>/<vectors>.npz`)
                                                   transformed, its values fitted, fixed or transferred, then a
                                                   growth per seed with the marker panel along the growth curve;
                                                   `<dir>/<arm>.json`. --holdout fits on the first batches only
                                                   (`<dir>/<arm>.holdout.json`); --alone is the run that measures
                                                   a time limit's breach again, with nothing else running
                                                   (`<dir>/<arm>.alone.json`; #260's B2). The arm's own run keeps
                                                   each seed's final graph, `<dir>/<arm>.snapshot.npz` for the
                                                   first seed and `<dir>/<arm>.<seed>.snapshot.npz` for the others;
                                                   neither --holdout nor --alone writes them
    topology.py shape <design> <dir> <arm> [--seed SEED]
                                                   the arm's graph of its first seed, or of SEED, without regrowing,
                                                   under the design's grid of related peers and floors and analytics
                                                   profile values; a grid in two steps (#260) varies peers, the entity
                                                   weight, the hub caps and the name layer's weight first, then the
                                                   resolutions on step 1's best points; `<dir>/<arm>.shape.json`, or
                                                   `<dir>/<arm>.<seed>.shape.json`, its provenance beside it

An arm changes the vectors, the growth profile, the batches or the supergraph's values, never the engine. Each growth
runs the graph service's engine and the analytics service's supergraph, detection (cold, without a previous run) and
health markers, so its numbers are the stack's for the same inputs, under the graph image's numeric settings, which
`run` and `shape` require. A multilingual arm may take a set of the corpus's documents (by topic code), reorder them
and cut them into batches of its own size, as sealing would; the entity layers are then recounted over its rows.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import hashlib
import itertools
import json
import math
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from importlib import metadata
from importlib.resources import files
from pathlib import Path
from typing import Any

import geometry
import networkx as nx
import numpy as np
import verdict
from ig_analytics import detect, health, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_graph import engine
from ig_graph.snapshot import GraphSnapshot
from sklearn.metrics import adjusted_mutual_info_score

COSINE = (  # the growth profile's values on the cosine scale (04 §3.1; tests of the graph service's profiles)
    "min_assign_threshold",
    "max_assign_threshold",
    "soft_merge_low",
    "min_activation_alignment",
    "related_to_min_weight",
)
COARSE = [round(1.5 - step / 10, 2) for step in range(15)]  # 1.5 down to 0.1: centred vectors may need values below
# the parity profile's
PEERS = range(1, 61)
MODES = ("neighbor_search", "threshold_estimate", "weight_refresh_epsilon")  # the worker's, not the engine's
NUMERIC = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}  # the graph image's, and MKL
COVER = 0.95  # the share of memberships the largest top-level communities are counted to
LIBRARIES = ("numpy", "scipy", "scikit-learn", "networkx", "igraph", "leidenalg")
STACK_CAPS = (50, 100)  # the `absolute` structural profile's `max_degree` and `bridge_degree` (ig_graph/profiles.json)
CAP, CAP_ROWS, CAP_MAX = 200, 400, 500  # the sublinear concept cap: 200 at 400 rows a batch, √-scaled, at most 500
ORDERS = ("stack", "interleaved", "blocked")
SAVED = ("centroids", "act_chunk", "act_concept", "act_weight")  # a graph's arrays that `shape` reads

VECTORS = """
SELECT b.batch_seq, c.document_id::text, c.text_hash, c.text, v.vector::real[], d.title
FROM ingestion_api.batch_chunks_v1 b
JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (b.corpus_id, b.chunk_id)
JOIN ingestion_api.documents_v1 d ON d.document_id = c.document_id
JOIN pipeline_api.corpus_profiles_v1 p ON (p.corpus_id, p.kind) = (b.corpus_id, 'embedding')
JOIN ingestion_api.chunk_vectors_v1 v
  ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (b.corpus_id, b.chunk_id, p.profile_id)
WHERE b.corpus_id = %(corpus)s AND b.op = 'add' ORDER BY b.batch_seq, b.position
"""
MENTIONS = """
SELECT row - 1, e.entity_id FROM (
    SELECT chunk_id, row_number() OVER (ORDER BY batch_seq, position) AS row
    FROM ingestion_api.batch_chunks_v1 WHERE corpus_id = %(corpus)s AND op = 'add') b
JOIN graph_api.chunk_entities_v1 e ON (e.corpus_id, e.chunk_id, e.link_type) = (%(corpus)s, b.chunk_id, 'mention')
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = e.entity_id AND n.anchor_status = 'bridging'
ORDER BY 1, 2
"""  # as `ig_analytics.export.HOLDINGS`, by chunk: a corpus without retirements, so every added chunk is current
ANCHORS = """
SELECT entity_id, specificity FROM graph_api.entity_nodes_v1
WHERE corpus_id = %(corpus)s AND anchor_status = 'bridging' ORDER BY entity_id
"""
LINKS = """
SELECT row - 1, e.entity_id, (e.link_type = 'name')::int FROM (
    SELECT chunk_id, row_number() OVER (ORDER BY batch_seq, position) AS row
    FROM ingestion_api.batch_chunks_v1 WHERE corpus_id = %(corpus)s AND op = 'add') b
JOIN graph_api.chunk_entities_v1 e ON (e.corpus_id, e.chunk_id) = (%(corpus)s, b.chunk_id)
ORDER BY 3, 1, 2
"""  # every link of either layer (0 `mention`, 1 `name`), whatever its entity's status: the layers are recounted


def export(url: str, corpus: str, path: Path, texts: bool) -> None:
    import psycopg

    named = {"corpus": corpus}
    with psycopg.connect(url) as conn:
        rows = conn.execute(VECTORS, named, binary=True).fetchall()
        mentions = np.array(conn.execute(MENTIONS, named).fetchall(), dtype=np.int64).reshape(-1, 2)
        anchors = np.array(conn.execute(ANCHORS, named).fetchall(), dtype=np.float64).reshape(-1, 2)
        links = np.array(conn.execute(LINKS, named).fetchall(), dtype=np.int64).reshape(-1, 3)
    seqs = np.array([row[0] for row in rows])
    number = {document: i for i, document in enumerate(dict.fromkeys(row[1] for row in rows))}
    titles = dict(zip((row[1] for row in rows), (row[5] for row in rows), strict=True))
    np.savez_compressed(
        path,
        x=np.array([row[4] for row in rows], dtype=np.float32),
        ends=np.append(np.flatnonzero(np.diff(seqs)) + 1, len(seqs)),
        documents=np.array([number[row[1]] for row in rows], dtype=np.int64),
        titles=np.array([titles[document] for document in number]),
        hashes=np.array([row[2] for row in rows]),
        groups=np.array([geometry.group(row[3]) for row in rows]),
        mentions=mentions,
        anchors=anchors,
        links=links,
    )
    if texts:
        Path(f"{path}.texts.json").write_text(json.dumps([row[3] for row in rows]), encoding="utf-8")


def cut(documents: np.ndarray, cap: int) -> np.ndarray:
    """Batch ends over rows held in document runs, as sealing cuts (`ig_ingestion.sealing`'s `ADDED`): a batch takes
    its first document whole, then the next ones while its total stays within `cap`; a document is never split."""
    starts = np.flatnonzero(np.r_[True, documents[1:] != documents[:-1]])
    ends, total = [], 0
    for start, size in zip(starts.tolist(), np.diff(np.r_[starts, len(documents)]).tolist(), strict=True):
        if total and total + size > cap:
            ends.append(start)
            total = 0
        total += size
    return np.array([*ends, len(documents)])


def prepare(data: dict[str, np.ndarray], arm: dict[str, Any], design: dict[str, Any]) -> dict[str, np.ndarray]:
    """The arm's rows: with a `set`, its documents of the set's topics and languages; in its `order` (`stack`, as
    exported; `interleaved`, the k-th document of each topic and language in turn; `blocked`, by language, then
    topic); cut into batches of `batch_size` rows. The rows gain their topic and language (the design's `labels`
    pattern on the titles); the links follow the rows. Without any of the three keys the data is returned as it is.
    The batch ends are the stack's for a whole corpus in its own order, else there are none without a batch size."""
    if not {"set", "order", "batch_size"} & set(arm):
        return data
    if "set" not in arm:
        raise SystemExit(f"{arm.get('name')}: an order or a batch size needs a set")
    chosen = design["sets"][arm["set"]]
    topics, languages = geometry.labels(data["titles"], data["documents"], design["labels"][chosen["corpus"]])
    documents = data["documents"]
    starts = np.flatnonzero(np.r_[True, documents[1:] != documents[:-1]])
    runs = [(int(documents[s]), int(s), int(e)) for s, e in zip(starts, np.r_[starts[1:], len(documents)], strict=True)]
    if len({run[0] for run in runs}) != len(runs):
        raise SystemExit("a document's rows are not in one run: the export is not in batch order")
    wanted, tongues = chosen.get("topics"), chosen.get("languages")
    runs = [run for run in runs if wanted is None or topics[run[1]] in wanted]
    runs = [run for run in runs if tongues is None or languages[run[1]] in tongues]
    seen: Counter[tuple[str, str]] = Counter()
    keyed = []
    for position, (document, start, end) in enumerate(runs):
        topic, language = str(topics[start]), str(languages[start])
        rank, seen[topic, language] = seen[topic, language], seen[topic, language] + 1
        order = arm.get("order", "stack")
        key = {"stack": (position,), "interleaved": (rank, topic, language), "blocked": (language, topic, rank)}[order]
        keyed.append((key, document, start, end))
    rows = np.concatenate([np.arange(start, end) for _, _, start, end in sorted(keyed)])
    found: dict[str, np.ndarray] = {
        key: data[key][rows] for key in ("x", "documents", "groups", "hashes") if key in data
    }
    found |= {"topics": topics[rows], "languages": languages[rows], "titles": data["titles"]}
    if "links" in data:
        new = np.full(len(documents), -1)
        new[rows] = np.arange(len(rows))
        links = data["links"][new[data["links"][:, 0]] >= 0]
        found["links"] = np.column_stack([new[links[:, 0]], links[:, 1:]])
    if "batch_size" in arm:
        found["ends"] = cut(found["documents"], arm["batch_size"])
    elif wanted is None and tongues is None and arm.get("order", "stack") == "stack":
        found["ends"] = data["ends"]
    return found


def layer(links: np.ndarray, rows: int, cap: int) -> tuple[np.ndarray, dict[int, float]]:
    """One entity layer recounted over `rows` chunks (04 §7.3's status rule, migration 0021's specificity): the
    links `(row, entity)` of its bridging entities, those in 2 to `cap` chunks, and each one's `ln(1 + N / d)`."""
    degree = Counter(links[:, 1].tolist())
    bridging = {entity: math.log(1 + rows / d) for entity, d in degree.items() if 2 <= d <= cap}
    keep = np.fromiter((entity in bridging for entity in links[:, 1].tolist()), dtype=bool, count=len(links))
    return links[keep], bridging


def same_as_stack(data: dict[str, np.ndarray]) -> None:
    """A whole corpus's mention layer recounted at the stack's caps holds the stack's bridging anchors with their
    specificity, or the recount cannot stand in for the stack and the run stops."""
    links = data["links"]
    _, found = layer(links[links[:, 2] == 0][:, :2], len(data["x"]), STACK_CAPS[0])
    stored = {int(a): float(s) for a, s in data["anchors"].tolist()}
    if found.keys() != stored.keys() or any(not math.isclose(found[a], stored[a], rel_tol=1e-9) for a in stored):
        raise SystemExit("the entity layer recounted at the stack's caps differs from the stack's bridging anchors")


def caps_of(spec: Any, rows: int) -> tuple[int, int]:
    """The (`max_degree`, `bridge_degree`) pair a grid names: as given, or `sqrt`, (⌊√N⌋, 2⌊√N⌋) over N rows."""
    if spec == "sqrt":
        root = math.isqrt(rows)
        return root, 2 * root
    return int(spec[0]), int(spec[1])


def layers(data: dict[str, np.ndarray], caps: tuple[int, int]) -> dict[str, tuple[np.ndarray, dict[int, float]]]:
    """Both entity layers of the rows: recounted from every link at `caps` where the export holds them; else the
    stack's bridging mentions as exported, and no name layer."""
    if "links" not in data:
        return {"mention": (data["mentions"], {int(a): float(s) for a, s in data["anchors"].tolist()})}
    links, rows = data["links"], len(data["x"])
    return {
        kind: layer(links[links[:, 2] == flag][:, :2], rows, cap)
        for kind, flag, cap in (("mention", 0, caps[0]), ("name", 1, caps[1]))
    }


def sublinear(batch: int) -> dict[str, int]:
    """The concept cap of a batch size, `min(500, round(200·√(B/400)))`, and a K-sweep step of a tenth of it."""
    cap = min(CAP_MAX, round(CAP * math.sqrt(batch / CAP_ROWS)))
    return {"max_concept_count": cap, "dictionary_k_step": round(cap / 10)}


def config(
    parity: dict[str, Any], arm: dict[str, Any], factor: float | None, peers: int, seed: int, derived: dict[str, Any]
) -> engine.EngineConfig:
    """The parity profile with its cosine-scale values at `factor` (`v ↦ 1 − s · (1 − v)`, as the live profiles;
    none for a transfer arm), then the derived values (the transfer's, the cone ratio's rules), the sublinear cap of
    the arm's batch size (`cap: sublinear`), the arm's own `profile` values, the peers and the seed. An arm whose
    values are `frozen` (a calibration arm's, for a hold-out) takes them as they are, with the seed."""
    if frozen := arm.get("frozen"):
        return engine.EngineConfig(**(frozen | {"random_seed": seed}))
    values = {name: value for name, value in parity.items() if name not in MODES}
    if factor is not None:
        values |= {name: round(1 - factor * (1 - values[name]), 6) for name in COSINE}
    scaled = sublinear(arm["batch_size"]) if arm.get("cap") == "sublinear" else {}
    values |= (
        derived["values"] | scaled | arm.get("profile", {}) | {"related_to_peer_count": peers, "random_seed": seed}
    )
    return engine.EngineConfig(**values)


def derive(
    arm: dict[str, Any], reference_profile: dict[str, Any], parity: dict[str, Any], x: np.ndarray, reference: np.ndarray
) -> dict[str, Any]:
    """What an arm takes from the geometry of its fitting rows `x` against the reference's: the cone ratio, the
    reference profile's five cosine values transferred (`transfer`), and the cone ratio's named `rules`."""
    names = arm.get("rules", [])
    if not names and not arm.get("transfer"):
        return {"rho": None, "values": {}}
    rho = geometry.cone_ratio(x, reference)
    mapped = geometry.transfer(reference_profile, reference, x)
    values = {name: round(value, 6) for name, value in mapped.items()} if arm.get("transfer") else {}
    return {"rho": round(rho, 4), "values": values | geometry.rules(parity, rho, names, mapped)}


@dataclasses.dataclass
class Growth:
    final: GraphSnapshot
    shots: dict[int, GraphSnapshot]  # after the batches the curve names, counted from 1
    stats: list[dict[str, Any]]  # the engine's per batch
    sizes: list[int]  # concepts after each batch
    seconds: list[float] = dataclasses.field(default_factory=list)  # the engine's wall time per batch


def grow(x: np.ndarray, ends: np.ndarray, cfg: engine.EngineConfig, curve: Iterable[int] = ()) -> Growth:
    """The engine over the batches, as `engine.replay`, with a snapshot only where the curve asks for one."""
    store, acts, start, wanted = engine.ConceptStore(), [], 0, set(curve)
    found = Growth(GraphSnapshot.from_state(np.empty((0, 0)), [], []), {}, [], [])
    for batch, end in enumerate(ends.tolist()):
        started = time.perf_counter()
        new, stats = engine.run_batch(store, x[start:end], list(range(start, end)), cfg, batch)
        found.seconds.append(round(time.perf_counter() - started, 2))
        acts += new
        found.stats.append(stats)
        found.sizes.append(len(store.chunk_counts))
        if batch + 1 in wanted:
            found.shots[batch + 1] = GraphSnapshot.from_state(store.embeddings, acts, [])
        start = end
    found.final = GraphSnapshot.from_state(store.embeddings, acts, [])
    return found


def trace(growth: Growth, x: np.ndarray, ends: np.ndarray, cfg: engine.EngineConfig) -> dict[str, Any]:
    """The growth's mechanism: the first batch's atoms (the K-sweep, before the repair) and concepts, their share of
    the final memberships, the share of concepts that gain a member after their first batch, the orphan rate after
    the first batch, the clamped centroids, the batches and their wall time (the first's, the 95th percentile of the
    others', the total), and the engine's statistics per batch."""
    first = x[: ends[0]]
    atoms = len(engine._omp_extract(first * np.float32(cfg.dictionary_input_scale), cfg)[0])
    grown = growth.final
    born = np.searchsorted(np.array(growth.sizes), np.arange(len(grown.centroids)), side="right")
    batch_of_row = np.searchsorted(ends, grown.act_chunk, side="right")
    recruited = np.zeros(len(grown.centroids), dtype=bool)
    recruited[grown.act_concept[batch_of_row > born[grown.act_concept]]] = True
    later = growth.stats[1:]
    return {
        "first_atoms": atoms,
        "first_concepts": growth.sizes[0],
        "first_share": round(float(np.mean(grown.act_concept < growth.sizes[0])), 4),
        "recruiting_share": round(float(recruited.mean()), 4),
        "orphan_rate": round(sum(s["orphans"] for s in later) / max(1, int(len(x) - ends[0])), 4),
        "clamped": sum(s.get("clamped", 0) for s in growth.stats),
        "epochs": len(ends),
        "first_seconds": growth.seconds[0] if growth.seconds else None,
        "later_p95_seconds": round(float(np.percentile(growth.seconds[1:], 95)), 2) if growth.seconds[1:] else None,
        "total_seconds": round(sum(growth.seconds), 1),
        "batches": [
            {key: s.get(key) for key in ("orphans", "extracted", "kept", "max_step", "clamped")} | {"seconds": t}
            for s, t in zip(
                growth.stats, [*growth.seconds, *[None] * (len(growth.stats) - len(growth.seconds))], strict=True
            )
        ],
    }


def related(centroids: np.ndarray, cfg: engine.EngineConfig) -> list[tuple[int, int, float]]:
    return [(e["source"], e["target"], e["weight"]) for e in engine.calculate_knn_topology(centroids, cfg)]


def strongest(grown: GraphSnapshot) -> tuple[np.ndarray, np.ndarray]:
    """Each chunk with a membership and its strongest concept, the lower id on a tie."""
    order = np.lexsort((grown.act_concept, -grown.act_weight, grown.act_chunk))
    chunks, first = np.unique(grown.act_chunk[order], return_index=True)
    return chunks, grown.act_concept[order][first]


def holdings(grown: GraphSnapshot, links: np.ndarray) -> list[tuple[int, int, int]]:
    """`f(u, a)`: the member chunks of each concept that hold each entity, by the links `(row, entity)`."""
    held: defaultdict[int, list[int]] = defaultdict(list)
    for row, entity in links[:, :2].tolist():
        held[row].append(entity)
    found = Counter(
        (concept, a)
        for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True)
        for a in held[row]
    )
    return [(u, a, f) for (u, a), f in sorted(found.items())]


def merged(edges: list[supergraph.Edge], names: list[supergraph.Edge]) -> list[supergraph.Edge]:
    """The supergraph's edges with the name layer's term added to the entity term, pair by pair:
    `w = λ_sem·w_sem + λ_ent·w_mention + γ_name·w_name`."""
    total = {(lo, hi): [w, s, e] for lo, hi, w, s, e in edges}
    for lo, hi, w, _, e in names:
        cell = total.setdefault((lo, hi), [0.0, 0.0, 0.0])
        cell[0], cell[2] = cell[0] + w, cell[2] + e
    return [(lo, hi, w, s, e) for (lo, hi), (w, s, e) in sorted(total.items())]


def agreement(assigned: list[int], truth: np.ndarray) -> tuple[float, float]:
    """An assignment's adjusted mutual information with a labelling, and its purity: the rows of each group's
    majority label over all rows (L3.1b's `AMI` and `T` or `L`)."""
    best: defaultdict[int, int] = defaultdict(int)
    for (group, _), count in Counter(zip(assigned, truth.tolist(), strict=True)).items():
        best[group] = max(best[group], count)
    ami = float(adjusted_mutual_info_score(truth, assigned))
    return round(ami, 4), round(sum(best.values()) / len(assigned), 4)


def languages(grown: GraphSnapshot, data: dict[str, np.ndarray]) -> dict[int, tuple[str, float]]:
    """Each concept with members: its members' majority language and that language's share."""
    counts: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True):
        counts[concept][str(data["languages"][row])] += 1
    return {c: (seen.most_common(1)[0][0], seen.most_common(1)[0][1] / seen.total()) for c, seen in counts.items()}


def crossed(edges: list[supergraph.Edge], major: dict[int, tuple[str, float]], column: int) -> float | None:
    """The share of an edge term's weight on edges whose two concepts have different majority languages."""
    total = sum(edge[column] for edge in edges)
    if not total:
        return None
    cross = sum(edge[column] for edge in edges if major.get(edge[0], ("",))[0] != major.get(edge[1], ("",))[0])
    return round(float(cross / total), 4)


def panel(
    grown: GraphSnapshot,
    cfg: engine.EngineConfig,
    data: dict[str, np.ndarray],
    analytics: Profile,
    caps: tuple[int, int] = STACK_CAPS,
    name_weight: float = 0.0,
    pairs: list[tuple[int, int, float]] | None = None,
    entity_layers: dict[str, tuple[np.ndarray, dict[int, float]]] | None = None,
    held: Held | None = None,
) -> dict[str, Any]:
    """The marker panel of a grown graph: its members' spread, the latent layer, the supergraph's health and
    reach, the entity terms' share of its weight, the map's two levels and the agreement with the documents; where the
    rows have topics and languages, each level's agreement with both, the cross-language shares of each edge term, the
    language mixing inside the concepts and the map's held-out entity cohesion. The supergraph, the levels and the
    health markers are the analytics service's own; the entity layers are the stack's at `caps`, and the name layer
    adds its term at `name_weight`. `pairs`, `entity_layers` and the mention layer's halves `held` may come computed
    (a `shape` grid reuses them)."""
    members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
    pairs = related(grown.centroids, cfg) if pairs is None else pairs
    entity_layers = layers(data, caps) if entity_layers is None else entity_layers
    concepts_of = dict(enumerate(members.tolist()))
    exports = {
        kind: Export(
            epoch=0,
            growth_run=0,
            concepts=concepts_of,
            related=pairs if kind == "mention" else [],
            anchors=anchors,
            holdings=holdings(grown, links),
            comention=[],
        )
        for kind, (links, anchors) in entity_layers.items()
    }
    found = exports["mention"]
    mentions = supergraph.edges(found, analytics.lambda_sem, analytics.lambda_ent)
    names = supergraph.edges(exports["name"], 0.0, name_weight) if name_weight and "name" in exports else []
    edges = merged(mentions, names) if names else mentions
    (level1, level2), kept_at = detect.detected(found.concepts, edges, analytics, ({}, {}), {})
    report = health.report(found, edges, (level1, level2), kept_at)
    latent, markers = report["latent"], report["supergraph"]
    graph = health.graph(found.concepts, ((lo, hi, weight) for lo, hi, weight, _, _ in edges))
    giant = graph.subgraph(max(nx.connected_components(graph), key=len))
    n = len(members)
    top = np.sort(members)[::-1]
    held_l2 = Counter({community: 0 for community in level2.values()})
    for concept, community in level2.items():
        held_l2[community] += int(members[concept])
    sizes = sorted(held_l2.values(), reverse=True)
    cover = int(np.searchsorted(np.cumsum(sizes), COVER * sum(sizes)) + 1)
    chunks, concepts = strongest(grown)
    documents = data.get("documents")
    weight = sum(edge[2] for edge in edges)
    markers = {
        "concepts": n,
        "memberships": int(members.sum()),
        "related_pairs": len(pairs),
        "median_members": float(np.median(members)),
        "single_member_share": round(float(np.mean(members == 1)), 4),
        "top10_share": round(float(top[:10].sum() / top.sum()), 4),
        "latent_isolated_share": round(int(latent["isolated_concepts"] or 0) / n, 4),
        "latent_giant_share": round(int(latent["giant_component"] or 0) / n, 4),
        "isolated_concepts": markers["isolated_concepts"],
        "isolated_share": round(int(markers["isolated_concepts"] or 0) / n, 4),
        "components": markers["components"],
        "giant_share": round(giant.number_of_nodes() / n, 4),
        "efficiency": round(nx.global_efficiency(graph), 4),
        "mean_path": round(nx.average_shortest_path_length(giant), 3) if giant.number_of_nodes() > 1 else None,
        "degree_max_share": round(max(dict(graph.degree).values()) / max(1, n - 1), 4),
        "clustering": round(nx.average_clustering(graph), 4),
        "edges_entity": markers["edges_entity"],
        "entity_share": round(sum(edge[4] for edge in edges) / weight, 4) if weight else 0.0,
        "communities_l1": markers["communities_l1"],
        "communities_l2": markers["communities_l2"],
        "l2_cover95": cover,
        "l2_single": sum(len(group) == 1 for group in detect.groups(level2).values()),
        "l2_largest_share": float(markers["share_max_l2"] or 0),  # of the memberships, as `max_share_l2` compares it
        "l2_resolution": kept_at,
        "l1_l2_ratio": round(int(markers["communities_l1"] or 0) / max(1, int(markers["communities_l2"] or 0)), 3),
        "modularity_l1": round(float(markers["modularity_l1"] or 0), 4),
        "ami_documents": None
        if documents is None
        else round(float(adjusted_mutual_info_score(documents[chunks], [level1[c] for c in concepts.tolist()])), 4),
    }
    if "topics" not in data:
        return markers
    held = held_out(grown, *entity_layers["mention"]) if held is None else held
    terms = (mentions, names)
    return (
        markers
        | labelled(grown, data, (level1, level2), terms)
        | cohesion(found.concepts, terms, (level1, level2), analytics, held)
    )


def labelled(
    grown: GraphSnapshot,
    data: dict[str, np.ndarray],
    levels: tuple[dict[int, int], dict[int, int]],
    terms: tuple[list[supergraph.Edge], list[supergraph.Edge]],
) -> dict[str, Any]:
    """The markers that need the rows' topics and languages: per level, `AMI_t`, `AMI_l`, `T` and `L` (L3.1b's,
    each chunk through its strongest concept); the cross-language shares of the semantic, mention and name terms;
    the language mixing inside the concepts, 1 − the mean majority-language share of their members."""
    chunks, concepts = strongest(grown)
    found: dict[str, Any] = {}
    for level, assigned in zip(("l1", "l2"), levels, strict=True):
        groups = [assigned[c] for c in concepts.tolist()]
        for name, key in (("topic", "topics"), ("language", "languages")):
            found[f"ami_{name}_{level}"], found[f"{name}_purity_{level}"] = agreement(groups, data[key][chunks])
    major = languages(grown, data)
    mentions, names = terms
    return found | {
        "cross_semantic": crossed(mentions, major, 3),
        "cross_mention": crossed(mentions, major, 4),
        "cross_name": crossed(names, major, 4),
        "language_mixing": round(1 - float(np.mean([share for _, share in major.values()])), 4),
    }


@dataclasses.dataclass(frozen=True)
class Held:
    """A graph's mention layer in two halves (`halves`): each half's entity term at weight 1, and the graphs of every
    concept a partition is scored on, each half's term and its cross-chunk term (`apart`)."""

    terms: tuple[list[supergraph.Edge], list[supergraph.Edge]]
    scored: tuple[nx.Graph, nx.Graph]
    apart: tuple[nx.Graph, nx.Graph]


def halves(links: np.ndarray, anchors: dict[int, float]) -> list[tuple[np.ndarray, dict[int, float]]]:
    """The layer's bridging entities in two halves, dealt in turn in order of their chunk count (ties by a hash of the
    identifier), so that rare and common entities split evenly: each half's links and anchors."""
    degree = Counter(links[:, 1].tolist())
    order = sorted(anchors, key=lambda a: (degree[a], hashlib.blake2b(str(a).encode(), digest_size=8).digest()))
    found = []
    for half in (set(order[0::2]), set(order[1::2])):
        keep = np.fromiter((entity in half for entity in links[:, 1].tolist()), dtype=bool, count=len(links))
        found.append((links[keep], {a: anchors[a] for a in sorted(half)}))
    return found


def apart(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> list[tuple[int, int, float]]:
    """The entity term at weight 1 counted only through chunks that are not members of both concepts: per anchor,
    `idf(a) · min(|S_u − S_v|, |S_v − S_u|)` over each concept's member chunks `S` that hold it, divided as the
    supergraph divides, by `sqrt(|A(u)| · |A(v)|)`."""
    held: defaultdict[int, list[int]] = defaultdict(list)
    for row, entity in links[:, :2].tolist():
        held[row].append(entity)
    chunks: defaultdict[int, defaultdict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True):
        for a in held[row]:
            chunks[a][concept].add(row)
    count = Counter(concept for holders in chunks.values() for concept in holders)  # |A(u)|
    shared: defaultdict[tuple[int, int], float] = defaultdict(float)
    for a in sorted(chunks):
        for (u, s_u), (v, s_v) in itertools.combinations(sorted(chunks[a].items()), 2):
            if f := min(len(s_u - s_v), len(s_v - s_u)):
                shared[u, v] += anchors[a] * f
    return [(u, v, s / math.sqrt(count[u] * count[v])) for (u, v), s in sorted(shared.items())]


def held_out(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> Held:
    """The halves of a graph's mention layer, their terms and their scoring graphs, built once per graph."""
    nodes = range(len(grown.centroids))
    terms, scored, cross = [], [], []
    for part, kept in halves(links, anchors):
        found = Export(
            epoch=0, growth_run=0, concepts={}, related=[], anchors=kept, holdings=holdings(grown, part), comention=[]
        )
        terms.append(supergraph.edges(found, 0.0, 1.0))
        scored.append(health.graph(nodes, ((lo, hi, w) for lo, hi, w, _, _ in terms[-1])))
        cross.append(health.graph(nodes, apart(grown, part, kept)))
    return Held((terms[0], terms[1]), (scored[0], scored[1]), (cross[0], cross[1]))


def modularity(graph: nx.Graph, level: dict[int, int]) -> float:
    """A level's modularity on a weighted graph of every concept; 0 on a graph without weight."""
    if not graph.size(weight="weight"):
        return 0.0
    return float(nx.community.modularity(graph, detect.groups(level).values(), weight="weight"))


def cohesion(
    concepts: dict[int, int],
    terms: tuple[list[supergraph.Edge], list[supergraph.Edge]],
    levels: detect.Levels,
    analytics: Profile,
    held: Held,
) -> dict[str, float]:
    """The map's held-out entity cohesion (`docs/plans/entity-weight-experiments.md`): for each half, the two levels
    detected with the mention term read from that half only, at the same weight, scored by modularity on the other
    half's term (`entity_cohesion`) and on its cross-chunk term (`cross_chunk_cohesion`); the mean over the halves.
    Weight 0 reads no entity, so both halves' levels are the map's own `levels`. `terms` are the supergraph's mention
    edges and the name layer's."""
    mentions, names = terms
    semantic = [(lo, hi, s, s, 0.0) for lo, hi, _, s, _ in mentions if s > 0]
    scores: defaultdict[str, list[float]] = defaultdict(list)
    for k, term in enumerate(held.terms):
        own = levels
        if analytics.lambda_ent:
            scaled = [(lo, hi, analytics.lambda_ent * w, 0.0, analytics.lambda_ent * w) for lo, hi, w, _, _ in term]
            own = detect.levels(concepts, merged(semantic, names + scaled), analytics, ({}, {}), {})
        for name, graphs in (("entity_cohesion", held.scored), ("cross_chunk_cohesion", held.apart)):
            for tag, level in zip(("l1", "l2"), own, strict=True):
                scores[f"{name}_{tag}"].append(modularity(graphs[1 - k], level))
    return {key: round(float(np.mean(found)), 4) for key, found in scores.items()}


def fit_peers(centroids: np.ndarray, cfg: engine.EngineConfig, target: int) -> int:
    """The peer count whose related pairs are nearest `target`, the smaller on a tie (the report's rule)."""
    counts = {k: len(related(centroids, dataclasses.replace(cfg, related_to_peer_count=k))) for k in PEERS}
    return min(PEERS, key=lambda k: (abs(counts[k] - target), k))


def fit_factor(count: Callable[[float], dict[str, Any]], target: int) -> tuple[float, list[dict[str, Any]]]:
    """Stage 9's rule on a grid: by 0.1 from the top down to the first factor that grows at least `target` concepts,
    then by 0.01 above it; the count nearest `target` among the factors that leave a related pair, the larger factor
    on a tie. Returns the factor and the grid."""
    grid: list[dict[str, Any]] = []
    for coarse in COARSE:
        grid.append(count(coarse))
        if grid[-1]["concepts"] >= target:
            break
    if len(grid) > 1:
        grid += [count(round(grid[-1]["factor"] + step / 100, 2)) for step in range(1, 10)]
    kept = [point for point in grid if point["related_pairs"] > 0] or grid
    return min(kept, key=lambda point: (abs(point["concepts"] - target), -point["factor"]))["factor"], grid


def profiles(package: str, name: str) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for listed in ("profiles.json", "live.json"):
        path = files(package).joinpath(listed)
        if path.is_file():
            found |= {p["name"]: p["config"] for p in json.loads(path.read_text(encoding="utf-8"))}
    return dict(found[name])


def analytics_of(design: dict[str, Any], arm: dict[str, Any]) -> Profile:
    """The design's analytics profile under the design's own `analytics` values, then the arm's."""
    named = profiles("ig_analytics", design["analytics_profile"])
    return Profile(**(named | design.get("analytics", {}) | arm.get("analytics", {})))


def vectors_of(design: dict[str, Any], arm: dict[str, Any]) -> str:
    """The vectors file an arm reads (`<dir>/<name>.npz`): its `vectors`, else `<corpus>-<embedder>` of its set."""
    if "set" not in arm:
        return str(arm["vectors"])
    return f"{design['sets'][arm['set']]['corpus']}-{arm['embedder']}"


def reference_of(design: dict[str, Any], arm: dict[str, Any]) -> tuple[str, str]:
    """The reference's vectors of the arm's rows, and the reference arm the rule compares it with: one per set, none
    (an empty name) for a set the rule does not judge."""
    if "set" not in arm:
        return design["reference"]["vectors"], design["reference"]["arm"]
    vectors = vectors_of(design, arm | {"embedder": design["reference"]["embedder"]})
    return vectors, design["reference"]["arms"].get(arm["set"], "")


def resolved(arm: dict[str, Any], arms: dict[str, dict[str, Any]], directory: Path) -> dict[str, Any]:
    """An arm `like` a calibration arm: that arm's keys, its own on top, and the calibration result's engine values
    `frozen` (a hold-out fits nothing)."""
    if "like" not in arm:
        return arm
    calibrated = json.loads((directory / f"{arm['like']}.json").read_text(encoding="utf-8"))
    base = {key: value for key, value in arms[arm["like"]].items() if key not in ("name", "expect", "stage")}
    return base | arm | {"frozen": calibrated["config"]}


def curve_of(design: dict[str, Any], ends: np.ndarray) -> list[int]:
    """The batches the panel is read after: the design's list, or `quarters`, the first batch to reach each quarter
    of the rows (counted from 1)."""
    if design["curve"] != "quarters":
        return list(design["curve"])
    return sorted({int(np.searchsorted(ends, q * int(ends[-1]) / 4)) + 1 for q in (1, 2, 3, 4)})


def run_arm(
    arm: dict[str, Any],
    design: dict[str, Any],
    data: dict[str, np.ndarray],
    reference: dict[str, np.ndarray],
    log: Callable[[dict[str, Any]], None],
    holdout: dict[str, int] | None = None,
    means: dict[str, np.ndarray] | None = None,
    stop: Callable[[dict[str, Any]], bool] | None = None,
    targets: dict[str, int] | None = None,
) -> tuple[dict[str, Any], dict[int, GraphSnapshot]]:
    """One arm: its rows (`prepare`), its vectors (a static transform takes `means`), its values (fixed, fitted at
    the first seed on the fitting batches, transferred, or `frozen` from a calibration arm), then one growth per seed
    on every batch with the panel along the curve, under the arm's entity caps, name weight and analytics values.
    `holdout` holds the reference's concepts and related pairs after the hold-out's last fitting batch: the targets of
    a fit on those batches only; else `targets` (the reference's of the same set), else the design's. After the first
    seed, `stop` may end the arm (the seed gate). Returns the result and each grown seed's final graph."""
    parity, analytics = profiles("ig_graph", "parity"), analytics_of(design, arm)
    data, reference = prepare(data, arm, design), prepare(reference, arm, design)
    if "ends" not in data:
        raise SystemExit(f"{arm['name']}: a set of some topics or an order needs a batch size")
    ends, seeds, curve = data["ends"], design["seeds"], curve_of(design, data["ends"])
    holdout_batches = design["rule"].get("holdout_batches")
    if curve[-1] != len(ends) or (holdout_batches is not None and not 0 < holdout_batches < len(ends)):
        raise SystemExit(
            f"{arm['name']}: the vectors hold {len(ends)} batches; design.json's curve must end at the last and its "
            "hold-out end before it"
        )
    batches = holdout_batches if holdout else len(ends)
    upto, reference_upto = int(ends[batches - 1]), int(reference["ends"][batches - 1])
    x = geometry.transform(data["x"], ends, arm, upto, data.get("groups"), means)
    reference_x = reference["x"][:reference_upto]
    frozen = arm.get("frozen")
    reference_profile = profiles("ig_graph", design["reference"]["profile"])
    derived = {"rho": None, "values": {}} if frozen else derive(arm, reference_profile, parity, x[:upto], reference_x)
    targets = holdout or targets or design.get("target")
    base = parity["related_to_peer_count"]
    caps = caps_of(arm.get("caps", STACK_CAPS), len(x))
    entity_layers = layers(data, caps)

    def count(factor: float) -> dict[str, Any]:
        cfg = config(parity, arm, factor, base, seeds[0], derived)
        started, grown = time.perf_counter(), grow(x, ends[:batches], cfg).final
        point = {
            "factor": factor,
            "concepts": len(grown.centroids),
            "related_pairs": len(related(grown.centroids, cfg)),
        }
        log(point | {"arm": arm["name"], "seconds": round(time.perf_counter() - started, 1)})
        return point

    if frozen:
        factor, grid, peers = None, list[dict[str, Any]](), int(frozen["related_to_peer_count"])
    else:
        if "factor" in arm or arm.get("transfer"):
            factor, grid = arm.get("factor"), list[dict[str, Any]]()
        else:
            assert targets is not None, f"{arm['name']}: a fitted arm needs a target"
            factor, grid = fit_factor(count, targets["concepts"])
        if arm.get("peers") is not None:
            peers = int(arm["peers"])
        else:
            assert targets is not None, f"{arm['name']}: fitted peers need a target"
            cfg = config(parity, arm, factor, base, seeds[0], derived)
            peers = fit_peers(grow(x, ends[:batches], cfg).final.centroids, cfg, targets["related_pairs"])
    result: dict[str, Any] = {
        "arm": arm,
        "holdout": bool(holdout),
        "mean_cosine": round(geometry.mean_cosine(x), 4),
        "derived": derived,
        "factor": factor,
        "peers": peers,
        "caps": list(caps),
        "rows": len(x),
        "config": dataclasses.asdict(config(parity, arm, factor, peers, seeds[0], derived)),
        "grid": grid,
        "runs": [],
    }
    if "topics" in data:
        result["card"] = geometry.crossing(x, data["documents"], data["topics"], data["languages"])
        result["groups"] = {
            "agreement": round(float(np.mean(data["groups"] == data["languages"])), 4),
            "ties": round(float(np.mean(data["groups"] == "cyrillic")), 4),
        }
    finals: dict[int, GraphSnapshot] = {}
    for seed in seeds:
        cfg = config(parity, arm, factor, peers, seed, derived)
        growth = grow(x, ends, cfg, curve)
        shown = {
            str(b): panel(shot, cfg, data, analytics, caps, arm.get("name_weight", 0.0), None, entity_layers)
            for b, shot in sorted(growth.shots.items())
        }
        result["runs"].append({"seed": seed, "trace": trace(growth, x, ends, cfg), "curve": shown})
        log({"arm": arm["name"], "seed": seed, "final": shown[str(len(ends))]})
        finals[seed] = growth.final
        if stop is not None and seed == seeds[0] and stop(result):
            result["gated"] = True  # the seed gate: the first seed already fails the rule
            break
    if expect := arm.get("expect"):
        final = result["runs"][0]["curve"][str(len(ends))]
        result["control"] = {name: [value, final[name]] for name, value in expect.items()}
        result["control_passed"] = all(value == got for value, got in result["control"].values())
    return result, finals


def ranked(points: list[dict[str, Any]], rule: dict[str, Any]) -> list[dict[str, Any]]:
    """`shape`'s best points of its first step: those whose level 1 is by topic (`AMI_t` ≥ `ratio` × `AMI_l`) and
    whose isolated share is at most `isolated`, by `AMI_t` − `AMI_l`, the first `count`."""
    kept = [
        p
        for p in points
        if p["ami_topic_l1"] >= rule["ratio"] * p["ami_language_l1"] and p["isolated_share"] <= rule["isolated"]
    ]
    return sorted(kept, key=lambda p: p["ami_language_l1"] - p["ami_topic_l1"])[: rule["count"]]


def shape(design: dict[str, Any], directory: Path, name: str, seed: int | None = None) -> list[dict[str, Any]]:
    """The design's `shape` grid on an arm's saved graph of its first seed, or of `seed`, without regrowing: related
    peers, a shift of the related floor, the entity caps, the name weight and the analytics values. A grid in two
    steps varies the supergraph's values first (`step1`), then the resolutions on its `best` points (`step2`, level 2
    below level 1). The related pairs are computed once per peer count, and the entity layers and their halves once
    per caps."""
    result = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
    with np.load(directory / f"{verdict.stem(design, name, seed)}.snapshot.npz") as saved:
        grown = GraphSnapshot(*(saved[key] for key in SAVED), *([np.empty(0)] * 3))
    arm = result["arm"]
    data = prepare(load(directory, vectors_of(design, arm)), arm, design)
    cfg, analytics = engine.EngineConfig(**result["config"]), analytics_of(design, arm)
    pairs: dict[tuple[int, float], list[tuple[int, int, float]]] = {}
    entity: dict[tuple[int, int], dict[str, tuple[np.ndarray, dict[int, float]]]] = {}
    held: dict[tuple[int, int], Held] = {}

    def point(values: dict[str, Any]) -> dict[str, Any]:
        floor = round(cfg.related_to_min_weight + values.get("floor_shift", 0.0), 6)
        moved = dataclasses.replace(
            cfg, related_to_peer_count=values.get("peers", cfg.related_to_peer_count), related_to_min_weight=floor
        )
        caps = caps_of(values.get("caps", arm.get("caps", STACK_CAPS)), len(data["x"]))
        key = (moved.related_to_peer_count, floor)
        pairs[key] = pairs[key] if key in pairs else related(grown.centroids, moved)
        if caps not in entity:
            entity[caps] = layers(data, caps)
            held[caps] = held_out(grown, *entity[caps]["mention"])
        chosen = analytics.model_copy(update={k: v for k, v in values.items() if k in Profile.model_fields})
        weight = values.get("name_weight", arm.get("name_weight", 0.0))
        found = panel(grown, moved, data, chosen, caps, weight, pairs[key], entity[caps], held[caps])
        return values | {"caps": list(caps)} | found

    grid = design["shape"]
    if "step1" not in grid:
        return [point(dict(zip(grid, v, strict=True))) for v in itertools.product(*grid.values())]
    first = [
        point(dict(zip(grid["step1"], v, strict=True))) | {"step": 1}
        for v in itertools.product(*grid["step1"].values())
    ]
    levels = [(r1, r2) for r1 in grid["step2"]["resolution_l1"] for r2 in grid["step2"]["resolution_l2"] if r2 < r1]
    second = [
        point({k: best[k] for k in grid["step1"]} | {"resolution_l1": r1, "resolution_l2": r2}) | {"step": 2}
        for best in ranked(first, grid["best"])
        for r1, r2 in levels
    ]
    return first + second


def load(directory: Path, name: str) -> dict[str, np.ndarray]:
    with np.load(directory / f"{name}.npz") as loaded:
        return dict(loaded)


def provenance(design: Path) -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=Path(__file__).parent).stdout.strip()

    return {
        "design_sha256": hashlib.sha256(design.read_bytes()).hexdigest(),
        "commit": git("rev-parse", "HEAD") or None,
        "modified": bool(git("status", "--porcelain")),  # the tree differs from the commit
        "variables": {name: os.environ.get(name) for name in [*NUMERIC, "OPENBLAS_CORETYPE"]},
        "libraries": {name: metadata.version(name) for name in LIBRARIES},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    out = commands.add_parser("export")
    out.add_argument("corpus")
    out.add_argument("file", type=Path)
    out.add_argument("--texts", action="store_true")
    run = commands.add_parser("run")
    run.add_argument("design", type=Path)
    run.add_argument("dir", type=Path)
    run.add_argument("arms", nargs="*")
    mode = run.add_mutually_exclusive_group()
    mode.add_argument("--holdout", action="store_true")
    mode.add_argument("--alone", action="store_true")
    shown = commands.add_parser("shape")
    shown.add_argument("design", type=Path)
    shown.add_argument("dir", type=Path)
    shown.add_argument("arm")
    shown.add_argument("--seed", type=int)
    args = parser.parse_args()
    if args.command == "export":
        export(os.environ["IG_ADMIN_DATABASE_URL"], args.corpus, args.file, args.texts)
        return 0
    if unset := [f"{name}={value}" for name, value in NUMERIC.items() if os.environ.get(name) != value]:
        parser.error(f"the graph image's numeric settings are required: {' '.join(unset)}")
    design = json.loads(args.design.read_text(encoding="utf-8"))
    if args.command == "shape":
        found = shape(design, args.dir, args.arm, args.seed)
        stem = verdict.stem(design, args.arm, args.seed)
        (args.dir / f"{stem}.shape.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        made = json.dumps(provenance(args.design), indent=1)  # the grid is a bare list, which the verdicts read
        (args.dir / f"{stem}.shape.provenance.json").write_text(made, encoding="utf-8")
        return 0
    arms = {arm["name"]: arm for arm in design["arms"]}
    if unknown := set(args.arms) - set(arms):
        parser.error(f"no such arm: {', '.join(sorted(unknown))}")
    for listed in design["arms"]:
        if args.arms and listed["name"] not in args.arms:
            continue
        arm = resolved(listed, arms, args.dir)
        reference, reference_arm = reference_of(design, arm)
        holdout = None
        if args.holdout:
            own = json.loads((args.dir / f"{reference_arm}.json").read_text(encoding="utf-8"))
            at = own["runs"][0]["curve"][str(design["rule"]["holdout_batches"])]
            holdout = {"concepts": at["concepts"], "related_pairs": at["related_pairs"]}
        means = None
        if arm.get("centre") == "static":  # the means of another set's rows, shipped with the profile
            source = {"set": arm["means"], "embedder": arm["embedder"]}
            rows = prepare(load(args.dir, vectors_of(design, source)), source, design)
            means = geometry.static_means(rows["x"], rows["groups"])
            stored: dict[str, Any] = dict(means)
            np.savez_compressed(args.dir / f"{arm['name']}.means.npz", **stored)
        stop, targets = None, None
        path = args.dir / f"{reference_arm}.json"
        if reference_arm and arm["name"] != reference_arm and path.exists():
            own = json.loads(path.read_text(encoding="utf-8"))
            final = own["runs"][0]["curve"][max(own["runs"][0]["curve"], key=int)]
            targets = {"concepts": final["concepts"], "related_pairs": final["related_pairs"]}
            if design["rule"].get("seed_gate"):
                stop = functools.partial(gated, reference=own, design=design, arm=arm)
        data, reference_data = load(args.dir, vectors_of(design, arm)), load(args.dir, reference)
        if "links" in data and "set" in arm and design["sets"][arm["set"]].get("topics") is None:
            same_as_stack(data)
        result, grown = run_arm(arm, design, data, reference_data, print_line, holdout, means, stop, targets)
        result["provenance"] = provenance(args.design)
        stem = arm["name"] + (".holdout" if holdout else "") + (".alone" if args.alone else "")
        (args.dir / f"{stem}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        if not holdout and not args.alone:  # `shape` reads the graphs of the arm's own run
            for seed, final in grown.items():
                arrays = {key: getattr(final, key) for key in SAVED}
                np.savez_compressed(args.dir / f"{verdict.stem(design, arm['name'], seed)}.snapshot.npz", **arrays)
    return 0


def gated(result: dict[str, Any], reference: dict[str, Any], design: dict[str, Any], arm: dict[str, Any]) -> bool:
    """The seed gate: the rule's verdict on the seeds grown so far is already "no"."""
    return verdict.ready(result, reference, design, arm)["verdict"] is False


def print_line(line: dict[str, Any]) -> None:
    print(json.dumps(line), flush=True)


if __name__ == "__main__":
    sys.exit(main())
