"""Communities in two levels (05 §7.2 steps 4 and 5; AN-3, AN-4, AN-5, AN-11; plan decision 7): Leiden on modularity
through `leidenalg` (docs/reports/stage6-library-check.md), behind one function, `leiden`. Level 1 is detected on the
supergraph at `resolution_l1`, level 2 on the graph of level-1 communities at `resolution_l2`, the weight inside a
community on its self-loop; under `max_share_l2` it is detected again at higher resolutions while one community
holds more than that share of the memberships (PL-124). On a map wider than `reference_concepts` both levels are
detected finer, and the share narrows with level 2 (`scaled`, PL-128). With `warm_start` both start from the
previous run's partition, defined on concepts (PL-55). The concepts are numbered in order and the supergraph's edges
come sorted, so the membership does not depend on the order of the export's rows (AN-11)."""

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from typing import NamedTuple

import igraph
import leidenalg

from ig_analytics.lineage import resolver
from ig_analytics.profile import Profile
from ig_analytics.supergraph import Edge

Levels = tuple[dict[int, int], dict[int, int]]  # each concept's community of level 1 and of level 2
STEP = 0.05  # between the resolutions level 2 is detected at under `max_share_l2`: the search's grain


def groups(level: Mapping[int, int]) -> dict[int, list[int]]:
    """A level's communities, each to its concepts."""
    found: defaultdict[int, list[int]] = defaultdict(list)
    for concept, community in level.items():
        found[community].append(concept)
    return found


def graph(size: int, edges: list[tuple[int, int, float]]) -> igraph.Graph:
    """Nodes 0 to `size - 1` and the weighted edges, in order."""
    found = igraph.Graph(n=size, edges=[(u, v) for u, v, _ in edges])
    found.es["weight"] = [weight for _, _, weight in edges]
    return found


def connected(edges: list[tuple[int, int, float]], membership: Sequence[object]) -> list[int]:
    """The connected parts of a partition's communities, numbered in the order of their lowest node."""
    inside = [(u, v, weight) for u, v, weight in edges if membership[u] == membership[v]]
    return list(graph(len(membership), inside).connected_components().membership)


def leiden(starts: list[int | None], edges: list[tuple[int, int, float]], resolution: float, seed: int) -> list[int]:
    """Leiden on modularity at `resolution` over nodes 0 to `len(starts) - 1`, each started in its previous community,
    or alone for None; the communities are numbered in the order of their lowest node.

    The start's communities and the library's are cut into their connected parts (05 §10, criterion 2): the library
    moves a node only for a gain above its rounding threshold, so a part joined to the rest of its community by
    nothing, a node without an edge, or by weights too small to move it, would stay there. The library runs until an
    iteration changes nothing, but started again from its result it visits the nodes in another order and can still
    raise the quality. So it is started again while it gains more than a billionth of the edges' total weight, and
    then its start is returned: a run on an unchanged graph, started from that result, returns it (05 §10,
    stability). The quality grows by more than that at each restart, so the restarts end, also where exact ties
    would let the library go round partitions of equal quality."""
    flat = graph(len(starts), edges)
    found = connected(edges, [(0, start) if start is not None else (1, node) for node, start in enumerate(starts)])
    tolerance = 1e-9 * sum(weight for _, _, weight in edges)
    while True:
        partition = leidenalg.RBConfigurationVertexPartition(
            flat, initial_membership=found, weights="weight", resolution_parameter=resolution
        )
        before = partition.quality()
        optimiser = leidenalg.Optimiser()
        optimiser.set_rng_seed(seed)
        # ponytail: the library holds the interpreter lock, so the worker's heartbeat waits for it (05 §9); a child
        # process once a detection nears the lease
        optimiser.optimise_partition(partition, n_iterations=-1)
        if partition.quality() <= before + tolerance:
            return found
        found = connected(edges, partition.membership)  # cutting a community into parts never lowers the quality


def aggregate(edges: Iterable[Edge], community: Mapping[int, int]) -> dict[tuple[int, int], float]:
    """The supergraph's weights summed between communities and inside each, by pair of the values `community` maps a
    concept to, in order: given identifiers, the pairs with `lo < hi` are the level's `community_edges`."""
    summed: defaultdict[tuple[int, int], float] = defaultdict(float)
    for lo, hi, weight, _, _ in edges:
        a, b = sorted((community[lo], community[hi]))
        summed[a, b] += weight
    return dict(summed)


def most(votes: Counter[int]) -> int:
    return min(votes, key=lambda community: (-votes[community], community))


def carried(partition: Mapping[int, int], ends: Callable[[int], frozenset[int]]) -> dict[int, int]:
    """Each concept's community in a previous level (PL-55): the one it had, else the one that held the most of the
    previous concepts redirected to it, a tie to the lower id. A concept that had none is not a key."""
    votes: defaultdict[int, Counter[int]] = defaultdict(Counter)
    for concept, community in partition.items():
        for end in ends(concept):
            votes[end][community] += 1
    return {concept: partition.get(concept, most(held)) for concept, held in votes.items()}


def rungs(base: float) -> list[float]:
    """The resolutions a level 2 over its share is detected at, in turn, in the profile's units (each times level 2's
    factor for the library, `scaled`): `base`, then every `STEP` above it up to 1, and `base` alone when it is 1 or
    more. At 1 and factor 1 two communities join only when the weight between them is above what chance gives them,
    so a community over the share is cut no further than into parts tied no closer than that."""
    steps = math.ceil(round((1 - base) / STEP, 9))
    return [base, *(min(1.0, round(base + step * STEP, 9)) for step in range(1, steps + 1))]


class Grain(NamedTuple):
    """How finely the levels were detected, by the names of their health markers (05 §7.4)."""

    resolution_l2: float  # the resolution level 2 was detected at, in the profile's units
    resolution_factor_l1: float
    resolution_factor_l2: float
    share_bound_l2: float | None  # the share level 2 was held to; None: no bound, one detection


def scaled(profile: Profile, size: int) -> tuple[float, float, float | None]:
    """Each level's resolution factor and level 2's share bound on a map of `size` concepts (PL-128): `max(1, size /
    reference_concepts)`, level 2's at most `max_factor_l2`, and `max_share_l2` over the root of level 2's factor,
    rounded as the scale rehearsal's harness rounds it; without `reference_concepts`, 1, 1 and `max_share_l2`."""
    if profile.reference_concepts is None:
        return 1.0, 1.0, profile.max_share_l2
    factor = max(1.0, size / profile.reference_concepts)
    capped = min(factor, profile.max_factor_l2 or factor)
    share = profile.max_share_l2 and round(profile.max_share_l2 / math.sqrt(capped), 4)
    return factor, capped, share


def largest(level: Mapping[int, int], concepts: Mapping[int, int]) -> float:
    """The share of the memberships (a community's: its concepts' member counts summed, PL-52) that the largest
    community of `level`, by concept, holds; 0 without a membership."""
    held: Counter[int] = Counter()
    for concept, community in level.items():
        held[community] += concepts[concept]
    total = sum(held.values())
    return max(held.values()) / total if total else 0.0


def detected(
    concepts: Mapping[int, int],
    edges: list[Edge],
    profile: Profile,
    previous: tuple[Mapping[int, int], Mapping[int, int]],
    redirects: Mapping[int, Collection[int]],
) -> tuple[Levels, Grain]:
    """Each exported concept's community of level 1 and of level 2, by label, and how finely they were detected
    (`Grain`). `concepts` maps every exported concept to its member count, `previous` holds the previous run's two
    levels by concept (empty without one), `redirects` maps a concept to its successors (`concept_redirects_v1`);
    `edges` are the supergraph's, in its order.

    Each level is detected at its resolution times its factor (`scaled`). Level 2 is the first detection, by rising
    resolution (`rungs`, in the profile's units), whose largest community holds at most the share bound (`largest`);
    where none does, the first of those whose largest community holds the least, so a share that no resolution gives
    cuts the map no further than it helps. From a search's result as the start a lower resolution can be within the
    share, so with `warm_start` a search that went past its first resolution is repeated from its result until a
    result comes again. The rounds since it came first go round: of them, the one with the least largest share, then
    the lowest resolution, is kept, and a run on an unchanged graph, which starts there, goes round them too and keeps
    it (05 §10, stability)."""
    nodes = sorted(concepts)
    index = {concept: i for i, concept in enumerate(nodes)}
    ends = resolver(redirects)
    before = [carried(level, ends) if profile.warm_start else {} for level in previous]
    pairs = [(index[lo], index[hi], weight) for lo, hi, weight, _, _ in edges]
    factor_l1, factor_l2, bound = scaled(profile, len(nodes))
    first = leiden(
        [before[0].get(concept) for concept in nodes], pairs, profile.resolution_l1 * factor_l1, profile.seed
    )
    level1 = dict(zip(nodes, first, strict=True))
    members = groups(level1)
    starts: list[int | None] = []
    for community in range(len(members)):  # a level-1 community starts where most of its concepts were
        votes = Counter(before[1][concept] for concept in members[community] if concept in before[1])
        starts.append(most(votes) if votes else None)
    upper = [(a, b, weight) for (a, b), weight in sorted(aggregate(edges, level1).items())]
    share = bound or 1  # unset: the first detection, whatever its largest community holds
    rounds: list[tuple[float, float, list[int]]] = []  # each round's result, from the one before as its start
    while True:
        tried: list[tuple[float, float, list[int]]] = []
        for resolution in rungs(profile.resolution_l2):  # every one from the same start
            found = leiden(starts, upper, resolution * factor_l2, profile.seed)
            held = largest({concept: found[community] for concept, community in level1.items()}, concepts)
            tried.append((held, resolution, found))
            if held <= share:
                break
        kept = min(tried, key=lambda rung: rung[0])  # the first smallest: the last, within the share
        if len(tried) == 1 or not profile.warm_start:  # one detection returns its own result (PL-69)
            break
        returned = [found for _, _, found in rounds]
        if kept[2] in returned:  # the rounds since it came first go round; each run that starts in them keeps the least
            kept = min([*rounds[returned.index(kept[2]) + 1 :], kept])
            break
        rounds.append(kept)
        starts = [*kept[2]]
    _, resolution, found = kept
    levels = (level1, {concept: found[community] for concept, community in level1.items()})
    return levels, Grain(resolution, factor_l1, factor_l2, bound)


def levels(
    concepts: Mapping[int, int],
    edges: list[Edge],
    profile: Profile,
    previous: tuple[Mapping[int, int], Mapping[int, int]],
    redirects: Mapping[int, Collection[int]],
) -> Levels:
    """`detected`'s two levels."""
    return detected(concepts, edges, profile, previous, redirects)[0]
