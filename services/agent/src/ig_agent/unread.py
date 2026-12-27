"""What a turn that would answer has not read (docs/agent/04 §7.2): of the things that it looked for by a name, the
passages that the graph has on each and that nothing gave it."""

import json
import re
from collections.abc import Collection, Iterable, Iterator
from functools import partial
from typing import Any

from ig_common.http import ApiError

from ig_agent import catalogue
from ig_agent.navigation import Navigation, Reader
from ig_agent.results import LEAST

ENTITY = re.compile(r"entity:\d+")
NOT = re.compile(r'"not\\?": \{[^}]*')  # the clause of a scope that leaves out what it names
WHOLE = 100  # passages on one thing: where there are more, a search of them serves, and not a reading of each
MOST = 12  # things that the model is told of at once, those with the most unread


def sought(tool: str, given: dict[str, Any]) -> dict[str, None]:
    """What a call looks for: each name, or an entity by its reference where a scope asks for it."""
    names = {"search": catalogue.things(str(given.get("query", ""))), "find_entities": [str(given.get("name", ""))]}
    scope = NOT.sub("", json.dumps(given.get("scope")))
    return dict.fromkeys(filter(None, [*names.get(tool, []), *ENTITY.findall(scope)]))


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Iterable[str],
    had: Collection[str],
    told: Collection[str] = (),
) -> dict[str, tuple[str, int]]:
    """By the reference of an entity its name and how many passages mention it that are not among those the turn `had`:
    of each of the `things` that the graph knows by that very name, less those it was `told` of, where they are not too
    many to read. An answer does not wait for navigation: once a call of it fails that might pass, no more is asked."""
    ask = partial(graph.ask, corpus, reader)

    def left() -> Iterator[tuple[str, tuple[str, int]]]:
        seen = {*told}
        for thing in things:
            items = [{"ref": thing, "name": thing, "match": "exact"}]
            if not ENTITY.fullmatch(thing):
                try:
                    items = ask("entities:search", {"name": thing, "limit": 10})["items"]
                except ApiError as failure:
                    if failure.retryable:
                        return
                    continue  # a text that is no name
            for ref, name in {one["ref"]: one["name"] for one in items if one["match"] == "exact"}.items():
                if ref in seen:
                    continue
                seen.add(ref)
                given = {"scope": {"all": [{"mentions": [ref]}]}, "max_chars": 1}
                result = catalogue.run(graph, "read", given, corpus, reader, LEAST, had=had)
                if result.error and result.error["code"] != "not_found":
                    return
                counts = result.counts
                count = 0 if "already_read" in counts else counts.get("chunks", 0) + counts.get("left", 0)
                if 0 < count <= WHOLE:
                    yield ref, (name, count)

    return dict(sorted(left(), key=lambda one: -one[1][1])[:MOST])
