"""The entity layers of the topology experiments (`docs/plans/entity-weight-experiments.md`,
`docs/plans/joint-calibration-experiments.md`): a layer recounted over an arm's rows, a concept's holdings of each
entity, the name layer's term merged into the supergraph's, and the map's held-out entity cohesion; the links at an
extractor's threshold, another load's links on the same texts, and the card of the entity term over a labelled set."""

from __future__ import annotations

import dataclasses
import hashlib
import itertools
import math
from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

import networkx as nx
import numpy as np
from ig_analytics import detect, health, supergraph
from ig_analytics.export import Export
from ig_analytics.profile import Profile
from ig_graph.snapshot import GraphSnapshot
from scipy import stats


def layer(links: np.ndarray, rows: int, cap: int) -> tuple[np.ndarray, dict[int, float]]:
    """One entity layer recounted over `rows` chunks (04 §7.3's status rule, migration 0021's specificity): the
    links `(row, entity)` of its bridging entities, those in 2 to `cap` chunks, and each one's `ln(1 + N / d)`."""
    degree = Counter(links[:, 1].tolist())
    bridging = {entity: math.log(1 + rows / d) for entity, d in degree.items() if 2 <= d <= cap}
    keep = np.fromiter((entity in bridging for entity in links[:, 1].tolist()), dtype=bool, count=len(links))
    return links[keep], bridging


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


def entity_edges(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> list[supergraph.Edge]:
    """The supergraph's edges of the entity term alone, at weight 1, over the links of `anchors`."""
    found = Export(
        epoch=0, growth_run=0, concepts={}, related=[], anchors=anchors, holdings=holdings(grown, links), comention=[]
    )
    return supergraph.edges(found, 0.0, 1.0)


Term = Callable[[GraphSnapshot, np.ndarray, dict[int, float]], list[supergraph.Edge]]


def held_out(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float], kernel: Term = entity_edges) -> Held:
    """The halves of a graph's mention layer, their terms under `kernel` (the supergraph's by default) and their
    scoring graphs, built once per graph; the cross-chunk term is the supergraph's under every kernel."""
    nodes = range(len(grown.centroids))
    terms, scored, cross = [], [], []
    for part, kept in halves(links, anchors):
        terms.append(kernel(grown, part, kept))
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
    resolution_l2: float,
) -> dict[str, float]:
    """The map's held-out entity cohesion (`docs/plans/entity-weight-experiments.md`): for each half, the two levels
    detected with the mention term read from that half only, at the same weight, scored by modularity on the other
    half's term (`entity_cohesion`) and on its cross-chunk term (`cross_chunk_cohesion`); the mean over the halves.
    Weight 0 reads no entity, so both halves' levels are the map's own `levels`. `terms` are the supergraph's mention
    edges and the name layer's. Each half's level 2 is detected at the `resolution_l2` the map kept, with no share
    search of its own (`docs/plans/joint-calibration-experiments.md`), so that both halves and the map have level 2
    at one scale; without the share bound that is the profile's own."""
    mentions, names = terms
    analytics = analytics.model_copy(update={"resolution_l2": resolution_l2, "max_share_l2": None})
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


LINKED = ("links", "link_scores", "link_labels")  # an export's arrays of one row a link
ROWS = ("x", "documents", "groups", "scripts", "hashes", "topics", "languages")  # an export's arrays of one row a row


def mentioned(data: dict[str, Any], mention: np.ndarray) -> dict[str, Any]:
    """The data with the mention links `mention` marks, and the name links of the entities that keep one."""
    links = data["links"]
    keep = mention | ((links[:, 2] == 1) & np.isin(links[:, 1], links[mention, 1]))
    return data | {key: data[key][keep] for key in LINKED if key in data}


def kept(data: dict[str, Any], threshold: float | None) -> dict[str, Any]:
    """The rows' links at an extractor's `threshold`: the mention links scored at or above it, and the name links of
    the entities that keep a mention link; the data as it is without a threshold. The extractor keeps spans greedily
    by their score, so a lower threshold's links filtered by score are the links the threshold gives (the plan's
    control 3); the scores are stored at four decimals."""
    if threshold is None:
        return data
    if "link_scores" not in data:
        raise SystemExit("a threshold needs the links' scores: export the corpus again")
    return mentioned(data, (data["links"][:, 2] == 0) & (data["link_scores"] >= threshold))


def without(data: dict[str, Any], labels: list[str]) -> dict[str, Any]:
    """The rows' links less the mention links of the entities of `labels` (an entity has one label), and the name
    links of the entities left without a mention, as an extractor that does not ask for those labels would give them
    (`docs/plans/scale-rehearsal-experiments.md`, stage 3a); the data as it is without a label."""
    if not labels:
        return data
    return mentioned(data, (data["links"][:, 2] == 0) & ~np.isin(data["link_labels"], labels))


def prefix(data: dict[str, Any], rows: int) -> dict[str, Any]:
    """The data of the first `rows` rows, as a growth that stopped there holds them: each row's values, the links of
    those rows and the batch ends within them; what is not a row's (the documents' titles) as it is."""
    found = data | {key: data[key][:rows] for key in ROWS if key in data}
    if "links" in data:
        held = data["links"][:, 0] < rows
        found |= {key: data[key][held] for key in LINKED if key in data}
    if "ends" in data:
        found["ends"] = data["ends"][data["ends"] <= rows]
    return found


def borrowed(data: dict[str, Any], donor: dict[str, Any]) -> tuple[dict[str, Any], list[int]]:
    """`data`'s rows with `donor`'s links, matched by text hash (a load of the same texts under another model: a text's
    mentions are the same in every chunk that holds it), each from the donor's first row of the text; and the rows of
    `data` no donor row matches."""
    first: dict[str, int] = {}
    for row, text in enumerate(donor["hashes"].tolist()):
        first.setdefault(text, row)
    targets: defaultdict[int, list[int]] = defaultdict(list)
    missing = []
    for row, text in enumerate(data["hashes"].tolist()):
        if text in first:
            targets[first[text]].append(row)
        else:
            missing.append(row)
    pairs = [(i, row) for i, source in enumerate(donor["links"][:, 0].tolist()) for row in targets.get(source, [])]
    index = np.array([i for i, _ in pairs], dtype=np.int64)
    links = donor["links"][index].copy()
    links[:, 0] = [row for _, row in pairs]
    order = np.lexsort((links[:, 1], links[:, 0], links[:, 2]))  # the export's order: layer, row, entity
    found = {"links": links[order]} | {key: donor[key][index][order] for key in LINKED[1:] if key in donor}
    return data | found, missing


def major(grown: GraphSnapshot, column: np.ndarray) -> dict[int, tuple[str, float]]:
    """Each concept with members: the value of `column` most of its members hold, the first met on a tie, and its
    share of them."""
    counts: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for row, concept in zip(grown.act_chunk.tolist(), grown.act_concept.tolist(), strict=True):
        counts[concept][str(column[row])] += 1
    return {c: (seen.most_common(1)[0][0], seen.most_common(1)[0][1] / seen.total()) for c, seen in counts.items()}


def term(grown: GraphSnapshot, links: np.ndarray, anchors: dict[int, float]) -> list[tuple[int, int, float]]:
    """The entity term at weight 1 of the links of `anchors`: `(lo, hi, weight)` per pair."""
    return [(lo, hi, w_ent) for lo, hi, _, _, w_ent in entity_edges(grown, links, anchors)]


def share(edges: list[tuple[int, int, float]], keep: Callable[[int, int], bool]) -> float | None:
    """The share of the edges' weight on the pairs `keep(lo, hi)` holds; none without weight."""
    total = sum(w for _, _, w in edges)
    return round(sum(w for lo, hi, w in edges if keep(lo, hi)) / total, 4) if total else None


def purity(links: np.ndarray, topics: np.ndarray) -> tuple[np.ndarray, dict[int, Counter[str]]]:
    """Each link's leave-one-out purity: the share of its entity's other links whose chunk is in the link's own topic;
    the links of entities in at least two chunks, others NaN; and each entity's links by topic."""
    seen: defaultdict[int, Counter[str]] = defaultdict(Counter)
    for row, entity in links[:, :2].tolist():
        seen[entity][str(topics[row])] += 1
    found = np.full(len(links), np.nan)
    for i, (row, entity) in enumerate(links[:, :2].tolist()):
        n = seen[entity].total()
        if n >= 2:
            found[i] = (seen[entity][str(topics[row])] - 1) / (n - 1)
    return found, seen


def incident(edges: list[tuple[int, int, float]], members: np.ndarray, name: str) -> dict[str, Any]:
    """A term's response to concept size: per concept its incident weight against its member count, as their rank
    correlation and the slope of their logarithms, over the concepts the term reaches; and its mean incident weight."""
    weight = np.zeros(len(members))
    for lo, hi, value in edges:
        weight[lo] += value
        weight[hi] += value
    reached = (weight > 0) & (members > 0)
    m, w = members[reached].astype(float), weight[reached]
    varied = reached.sum() >= 3 and len(set(m.tolist())) > 1 and len(set(w.tolist())) > 1
    return {
        f"incident_rho_{name}": round(float(stats.spearmanr(m, w).statistic), 4) if varied else None,
        f"incident_slope_{name}": round(float(np.polyfit(np.log(m), np.log(w), 1)[0]), 4) if varied else None,
        f"incident_mean_{name}": float(w.mean()) if len(w) else 0.0,
    }


def card(
    grown: GraphSnapshot,
    data: dict[str, Any],
    anchors: dict[int, float],
    pairs: list[tuple[int, int, float]],
    cap: int,
    spread: float = 0.8,
) -> dict[str, Any]:
    """The entity term at weight 1 over a labelled set's graph, at the threshold `data`'s links were kept at, with its
    bridging `anchors` at the mention cap `cap` (`docs/plans/joint-calibration-experiments.md`, stage 2 and the
    read-out):

    - the two terms' summed weights, so that any weight's entity share follows;
    - each term's topic precision, the share of its weight between concepts of one majority topic;
    - the share of concepts with an entity edge;
    - the entity weight between concepts of different majority languages, of the same topic and of others;
    - the entities in two or more chunks over the cap (hubs): their share of those entities and of their links, and
      the share of hubs and of bridging entities whose links lie in one topic, at least `spread` of them;
    - the leave-one-out purity of the mention links by score band of 0.1;
    - per label, its share of the bridging links, their purity, and the term its own links give: its topic precision
      and its weight against the whole term's;
    - each term's response to concept size, and the ratio of their mean incident weights."""
    topics, links = data["topics"], data["links"]
    mention = links[:, 2] == 0
    links, scores, labels = links[mention][:, :2], data["link_scores"][mention], data["link_labels"][mention]
    bridging = np.isin(links[:, 1], list(anchors))
    entity, semantic = term(grown, links[bridging], anchors), pairs
    topic, language = (
        {c: value for c, (value, _) in major(grown, column).items()} for column in (topics, data["languages"])
    )

    def same(lo: int, hi: int) -> bool:
        return lo in topic and topic[lo] == topic.get(hi)

    def crossed(lo: int, hi: int) -> bool:
        return language.get(lo) != language.get(hi)

    members = np.bincount(grown.act_concept, minlength=len(grown.centroids))
    degree = Counter(links[:, 1].tolist())
    counted = [a for a, d in degree.items() if d >= 2]
    hubs = [a for a in counted if degree[a] > cap]
    pure, rows = purity(links, topics)

    def one(entities: list[int]) -> float | None:
        held = [rows[a].most_common(1)[0][1] / rows[a].total() >= spread for a in entities]
        return round(float(np.mean(held)), 4) if held else None

    bands: defaultdict[str, list[float]] = defaultdict(list)
    for score, value in zip(scores.tolist(), pure.tolist(), strict=True):
        if not math.isnan(value):
            bands[f"{math.floor(round(score * 10, 6)) / 10:.1f}"].append(value)
    total = sum(w for _, _, w in entity)
    by_label = {}
    for label in sorted(set(labels[bridging].tolist())):
        chosen = bridging & (labels == label)
        held = set(links[chosen, 1].tolist())
        own = term(grown, links[chosen], {a: s for a, s in anchors.items() if a in held})
        by_label[label] = {
            "links": round(int(chosen.sum()) / int(bridging.sum()), 4),
            "purity": round(float(np.nanmean(pure[chosen])), 4),
            "precision": share(own, same),
            "weight": round(sum(w for _, _, w in own) / total, 4) if total else None,
        }
    found: dict[str, Any] = {
        "weight_semantic": round(sum(c for _, _, c in semantic), 4),
        "weight_entity": round(total, 4),
        "topic_precision_entity": share(entity, same),
        "topic_precision_semantic": share(semantic, same),
        "entity_concepts": round(len({u for lo, hi, _ in entity for u in (lo, hi)}) / len(members), 4),
        "cross_language_same_topic": share(entity, lambda lo, hi: crossed(lo, hi) and same(lo, hi)),
        "cross_language_other_topic": share(entity, lambda lo, hi: crossed(lo, hi) and not same(lo, hi)),
        "hub_entities": round(len(hubs) / len(counted), 4) if counted else None,
        "hub_links": round(sum(degree[a] for a in hubs) / sum(degree[a] for a in counted), 4) if counted else None,
        "hub_one_topic": one(hubs),
        "bridging_one_topic": one([a for a in counted if degree[a] <= cap]),
        "purity": {band: round(float(np.mean(values)), 4) for band, values in sorted(bands.items())},
        "labels": by_label,
    }
    found |= incident(entity, members, "entity") | incident(semantic, members, "semantic")
    mean_entity = found.pop("incident_mean_entity")
    found["incident_ratio"] = round(found.pop("incident_mean_semantic") / mean_entity, 4) if mean_entity else None
    return found
