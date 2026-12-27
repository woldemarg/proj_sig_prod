"""What a turn that would answer has not read (docs/agent/04 §7.2): of the things that it looked for by a name, the
passages that the graph has on each and that nothing gave it."""

import json
import re
from collections.abc import Callable, Collection
from functools import partial
from typing import Any

from ig_common.http import ApiError

from ig_agent import catalogue
from ig_agent.navigation import Navigation, Reader
from ig_agent.results import LEAST

ENTITY = re.compile(r"entity:\d+")
WHOLE = 100  # passages: of a thing that more of them mention no question asks to have each one read
MOST = 12  # things that the model is told of at once, those with the most unread


def sought(tool: str, given: dict[str, Any]) -> dict[str, None]:
    """What a call looks for: each name, or an entity by its reference where a scope has it."""
    names = {"search": catalogue.things(str(given.get("query", ""))), "find_entities": [str(given.get("name", ""))]}
    return dict.fromkeys(filter(None, [*names.get(tool, []), *ENTITY.findall(json.dumps(given.get("scope")))]))


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Collection[str],
    had: Collection[str],
    told: Collection[str] = (),
) -> dict[str, tuple[str, int]]:
    """By the reference of an entity its name and how many passages mention it that are not among those the turn `had`:
    of each of the `things` that the graph knows by that very name, less those it was `told` of, where they are not too
    many to read. What navigation does not answer for is left out: an answer does not wait for it."""
    ask, found = partial(graph.ask, corpus, reader), dict[str, tuple[str, int]]()
    for thing in things:
        for ref, name in _named(ask, thing).items():
            if ref in told or ref in found:
                continue
            given = {"scope": {"all": [{"mentions": [ref]}]}, "max_chars": 1}
            counts = catalogue.run(graph, "read", given, corpus, reader, LEAST, had=had).counts
            left = 0 if "already_read" in counts else counts.get("chunks", 0) + counts.get("left", 0)
            if 0 < left <= WHOLE:
                found[ref] = name, left
    return dict(sorted(found.items(), key=lambda one: -one[1][1])[:MOST])


def _named(ask: Callable[..., dict[str, Any]], thing: str) -> dict[str, str]:
    if ENTITY.fullmatch(thing):
        return {thing: thing}
    try:
        items = ask("entities:search", {"name": thing, "limit": 10})["items"]
    except ApiError:
        return {}
    return {one["ref"]: one["name"] for one in items if one["match"] == "exact"}
