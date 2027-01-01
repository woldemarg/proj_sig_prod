"""Where the passages of a turn lie on the map (docs/agent/04 §7.2): of each community how many the turn was given and
how many of those it read, the communities that it read nothing of, and what the model is told of both. Navigation
counts them, by the facet that the model has too: a passage counts in each community that one of its topics lies in."""

import logging
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import batched
from typing import Any

from ig_common.http import ApiError
from ig_common.scope import REFERENCES

from ig_agent import prompt
from ig_agent.navigation import Navigation, Reader
from ig_agent.nodes import called
from ig_agent.results import clipped
from ig_agent.transcript import Covered

LEAST = 4  # passages of a community that a turn was given, before what it did not read there is worth telling of
SHARE = 0.2  # and of all that it was given
MOST = 3  # communities told of at once
WIDE = 3  # communities, those of a draft or a turn and the unopened ones together, from which a question is a wide one
NAMED = 6  # communities that the writer of an answer is told of, of those that the turn read in
LYING = 5  # and a turn that opens with passages, of those that they lie in
CALLED = 40  # characters of a community's title
PLACES = 600  # characters that the writer's block takes at the most, and the line of a turn that opens with passages
PAGE = 100  # communities that a request lists
log = logging.getLogger("ig_agent.coverage")
Passages = Mapping[str, bool]  # each with whether it was read, and not listed alone


def among(graph: Navigation, corpus: str, reader: Reader, refs: list[str]) -> Iterator[dict[str, Any]]:
    """The communities that these passages lie in, as a facet counts them, without those of the passages that were
    retired since, which no scope takes."""
    asked: dict[str, Any] = {"by": "community", "level": 1, "limit": PAGE}
    while refs:
        try:
            answer = graph.ask(corpus, reader, "chunks:facet", asked | {"scope": {"all": [{"in": refs}]}})
        except ApiError as failure:
            left = [ref for ref in refs if ref not in (failure.details or {}).get("refs", [])]
            if failure.code != "not_found" or left == refs:
                raise
            refs = left
            continue
        yield from answer["items"]
        if not answer["next_cursor"]:
            return
        asked["cursor"] = answer["next_cursor"]


def covers(graph: Navigation, corpus: str, reader: Reader, passages: Passages) -> list[Covered]:
    """The communities that the `passages` lie in, those of the most first."""
    listed, read, titles = defaultdict[str, int](int), defaultdict[str, int](int), dict[str, str | None]()
    for was_read in (True, False):
        for refs in batched((ref for ref, was in passages.items() if was == was_read), REFERENCES, strict=False):
            for one in among(graph, corpus, reader, [*refs]):
                titles[one["ref"]] = called(one)
                listed[one["ref"]] += one["chunks"]
                read[one["ref"]] += one["chunks"] * was_read
    areas = [Covered(ref=ref, title=titles[ref], listed=count, read=read[ref]) for ref, count in listed.items()]
    return sorted(areas, key=lambda one: -one.listed)


def unopened(areas: list[Covered], given: int) -> list[Covered]:
    """Of the `areas` that `given` passages lie in those that hold much of them and of which none was read."""
    least = max(LEAST, SHARE * given)
    return [one for one in areas if not one.read and one.listed >= least][:MOST]


def telling(areas: list[Covered]) -> list[str]:
    """What the model is told of the communities that it passed over, each with the scope that reads there."""
    lines = (f'- {one.title or one.ref}, {{"all": [{{"in": ["{one.ref}"]}}]}}: {one.listed}' for one in areas)
    return [prompt.UNOPENED.format(places="\n".join(lines))] if areas else []


def named(areas: Iterable[tuple[str | None, int]]) -> str:
    return ", ".join(f"{clipped(title or 'one without a title', CALLED)} ({count})" for title, count in areas)


def standing(areas: list[Covered], left: list[Covered]) -> str:
    """What the writer of an answer to a wide question is told, who has the passages and not where they lie: in which
    communities the turn read, and which of them it `left`. Places by their titles, since a reference would be taken for
    a source."""
    read = sorted((one for one in areas if one.read), key=lambda one: -one.read)
    if len(read) + len(left) < WIDE:
        return ""
    more = f" and {len(read) - NAMED} more" if len(read) > NAMED else ""
    said = [f"Read, by community: {named((one.title, one.read) for one in read[:NAMED])}{more}."] if read else []
    said += [f"Listed and not read: {named((one.title, one.listed) for one in left)}."] if left else []
    return "\n\n".join([prompt.PLACED, *said])


def lying(items: list[dict[str, Any]]) -> list[str]:
    """What a turn that opens with passages is told of where they lie, by the `items` of a facet."""
    said = (f"{one['ref']} {clipped(one.get('title') or '', CALLED)} ({one['chunks']})" for one in items[:LYING])
    return [prompt.LIE.format(places="; ".join(said))] if items else []


@dataclass
class Chart:
    """What a turn asks of this, each thing once. Nothing where its profile has no tool of the map, and no more once
    navigation failed: an answer does not wait for it."""

    graph: Navigation
    corpus: str
    reader: Reader
    on: bool
    found: dict[frozenset[tuple[str, bool]], list[Covered]] = field(default_factory=dict)

    def areas(self, passages: Passages) -> list[Covered]:
        key = frozenset(passages.items())
        if self.on and key not in self.found:
            try:
                self.found[key] = covers(self.graph, self.corpus, self.reader, passages)
            except ApiError as failure:
                log.warning("where the passages of a turn lie was not counted: %s", failure.code)
                self.on = False
        return self.found.get(key, [])

    def left(self, passages: Passages, cited: Iterable[str] | None = None) -> list[Covered]:
        """The communities to tell of: those `unopened`, where the question is a wide one by them and by those that the
        `cited` passages lie in, or by those that the turn read in."""
        areas = self.areas(passages)
        if not (left := unopened(areas, len(passages))):
            return []
        beside = [one for one in areas if one.read] if cited is None else self.areas(dict.fromkeys(cited, True))
        return left if len({one.ref for one in [*left, *beside]}) >= WIDE else []

    def standing(self, passages: Passages) -> str:
        areas = self.areas(passages)
        return standing(areas, unopened(areas, len(passages)))
