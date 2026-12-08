"""Lineage (05 §7.3; PL-55): a level's communities of this run matched with the previous run's, both as sets of
concepts, into events. The rules apply in the table's order: continuation (an expansion or a contraction by
`size_change`), merge and split (by `containment`), birth, death. A community placed by one rule is not considered by
a later one, so every community of either run is in exactly one event. Ties go to the higher Jaccard value, then to the
lower `community_id`, or, for a community of this run, which has no identifier yet, to its lower lowest concept; the
same order decides the merge or the split that takes a community two of them could take. Only pairs that share a
concept are compared, and the thresholds' products are exact."""

import dataclasses
import functools
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Mapping
from fractions import Fraction

from ig_analytics.profile import Lineage

CONTINUING = ("continuation", "expansion", "contraction")  # the community keeps its identifier
STATUS = {"merge": "merged", "split": "split", "death": "retired"}  # the previous communities' end


@dataclasses.dataclass(frozen=True)
class Event:
    event: str
    from_ids: tuple[int, ...]  # the previous run's communities
    to: tuple[int, ...]  # this run's, by their labels in `found`
    jaccard: float | None  # J(C, F) of a continuing event


def resolver(redirects: Mapping[int, Collection[int]]) -> Callable[[int], frozenset[int]]:
    """The concepts a concept's redirects end at (`concept_redirects_v1`, a concept to its successors): a split
    concept's all, a chain followed to its end, a concept without redirects itself."""

    @functools.cache
    def ends(concept: int) -> frozenset[int]:  # ponytail: recursive; an iterative walk if a chain nears a thousand
        targets = redirects.get(concept)
        return frozenset().union(*map(ends, targets)) if targets else frozenset((concept,))

    return ends


def formed(candidates: Mapping[int, list[int]], first: Callable[[int, list[int]], int]) -> dict[int, list[int]]:
    """The merges or splits that form: each member goes to the first (`first`) of its rows that can still form, with
    two members or more; a row left with fewer is dropped, and its members go again."""
    rows = {key: members for key, members in candidates.items() if len(members) > 1}
    while True:
        taken: defaultdict[int, list[int]] = defaultdict(list)
        for member in sorted({member for members in rows.values() for member in members}):
            taken[first(member, [key for key, members in rows.items() if member in members])].append(member)
        if all(len(members) > 1 for members in taken.values()):
            return taken
        # ponytail: the rows below two are dropped together, and none is retried once another is gone; an exact
        # assignment if a measured lineage ever misses a merge or a split by it
        rows = {key: members for key, members in rows.items() if len(taken.get(key, ())) > 1}


def match(
    found: Mapping[int, Collection[int]],
    previous: Mapping[int, Collection[int]],
    redirects: Mapping[int, Collection[int]],
    lineage: Lineage,
) -> list[Event]:
    """The events of one level. `found` maps a label of this run's community to its concepts, `previous` a previous
    community's id to its concepts, `redirects` a concept to its successors (`concept_redirects_v1`)."""
    ends = resolver(redirects)
    now = {c: frozenset(concepts) for c, concepts in found.items()}
    before = {f: frozenset().union(*map(ends, concepts)) for f, concepts in previous.items()}
    rank = {c: min(concepts) for c, concepts in now.items()}
    holders: defaultdict[int, list[int]] = defaultdict(list)
    for f, concepts in before.items():
        for x in concepts:
            holders[x].append(f)
    shared = Counter((c, f) for c, concepts in now.items() for x in concepts for f in holders.get(x, ()))
    by_c: defaultdict[int, list[int]] = defaultdict(list)
    by_f: defaultdict[int, list[int]] = defaultdict(list)
    for c, f in shared:
        by_c[c].append(f)
        by_f[f].append(c)

    def jaccard(c: int, f: int) -> float:
        return shared[c, f] / (len(now[c]) + len(before[f]) - shared[c, f])

    def first_f(c: int, fs: list[int]) -> int:
        return min(fs, key=lambda f: (-jaccard(c, f), f))

    def first_c(f: int, cs: list[int]) -> int:
        return min(cs, key=lambda c: (-jaccard(c, f), rank[c]))

    found_events: list[Event] = []
    placed_c: set[int] = set()
    placed_f: set[int] = set()
    for f in sorted(by_f):
        c = first_c(f, by_f[f])
        if first_f(c, by_c[c]) == f and (j := jaccard(c, f)) > lineage.theta:
            growth = len(now[c]) - len(before[f])
            event = "continuation"
            if lineage.size_change is not None and abs(growth) > Fraction(str(lineage.size_change)) * len(before[f]):
                event = "expansion" if growth > 0 else "contraction"
            found_events.append(Event(event, (f,), (c,), j))
            placed_c.add(c)
            placed_f.add(f)
    if lineage.containment is not None:
        share = Fraction(str(lineage.containment))
        into = {c: [f for f in by_c[c] if shared[c, f] >= share * len(before[f])] for c in by_c.keys() - placed_c}
        merges = formed({c: [f for f in fs if f not in placed_f] for c, fs in into.items()}, first_c)
        for c in sorted(merges, key=rank.__getitem__):
            found_events.append(Event("merge", tuple(merges[c]), (c,), None))
            placed_c.add(c)
            placed_f.update(merges[c])
        out = {f: [c for c in by_f[f] if shared[c, f] >= share * len(now[c])] for f in by_f.keys() - placed_f}
        splits = formed({f: [c for c in cs if c not in placed_c] for f, cs in out.items()}, first_f)
        for f in sorted(splits):
            found_events.append(Event("split", (f,), tuple(sorted(splits[f], key=rank.__getitem__)), None))
            placed_f.add(f)
            placed_c.update(splits[f])
    found_events += [Event("birth", (), (c,), None) for c in sorted(now.keys() - placed_c, key=rank.__getitem__)]
    return found_events + [Event("death", (f,), (), None) for f in sorted(before.keys() - placed_f)]


def outcome(events: list[Event]) -> tuple[dict[int, int], dict[int, str]]:
    """The identifiers this run's communities keep, by label (the others are minted), and the statuses of the previous
    communities that end."""
    kept = {event.to[0]: event.from_ids[0] for event in events if event.event in CONTINUING}
    ended = {f: STATUS[event.event] for event in events if event.event in STATUS for f in event.from_ids}
    return kept, ended
