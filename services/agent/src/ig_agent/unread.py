"""What a turn that would answer has left to look for (docs/agent/04 §7.2): the parts of the question that a check of
its draft names, and the passages that the graph has on each thing it looked for by a name and that nothing gave it."""

import re
from collections.abc import Collection, Iterable, Iterator
from functools import partial
from typing import Any

from ig_common.http import ApiError

from ig_agent import catalogue
from ig_agent.navigation import Navigation, Reader
from ig_agent.results import LEAST
from ig_agent.workspace import references

ENTITY = re.compile(r"entity:\d+")
NONE = re.compile(r"\W*none\b", re.IGNORECASE)  # how the model says that no part of a question is without an answer
WORD = re.compile(r"\w{4,}")  # which names a part of a question
WHOLE = 100  # passages on one thing: where there are more, a search of them serves, and not a reading of each
MOST = 12  # things that the model is told of at once, those with the most unread


def parts_in(question: str, said: str) -> list[str]:
    """The lines that a check `said`, each a part of the `question` in its words: one that has none of them, as "none"
    in another language, is no part of it."""
    asked = question.casefold()
    lines = [] if NONE.match(said) else [line.strip("-* ") for line in said.split("\n")]
    words = {line: [line.casefold(), *WORD.findall(line.casefold())] for line in lines if len(line) > 3}
    return [line for line, has in words.items() if any(one in asked for one in has)]


def sought(tool: str, given: dict[str, Any]) -> dict[str, None]:
    """What a call looks for: each name, or an entity by its reference where a scope asks for it."""
    given = catalogue.meant(tool, given)
    named = {"search": catalogue.things(str(given.get("query", ""))), "find_entities": [str(given.get("name", ""))]}
    scope = [ref for ref in references(given.get("scope") or {}, but="not") if ENTITY.fullmatch(ref)]
    return dict.fromkeys(filter(None, [*named.get(tool, []), *scope]))


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Iterable[str],
    had: Collection[str],
    told: Collection[str] = (),
    known: dict[str, dict[str, str]] | None = None,
) -> dict[str, tuple[str, int]]:
    """By the reference of an entity its name and how many passages mention it that are not among those the turn `had`:
    of each of the `things` that the graph knows by that very name, less those it was `told` of, where they are not too
    many to read. What a name is `known` as is kept there. An answer does not wait for navigation: once a call of it
    fails that might pass, no more is asked."""
    ask, known = partial(graph.ask, corpus, reader), {} if known is None else known

    def left() -> Iterator[tuple[str, tuple[str, int]]]:
        seen = {*told}
        for thing in things:
            if ENTITY.fullmatch(thing):
                known[thing] = {thing: thing}
            elif thing not in known:
                try:
                    items = ask("entities:search", {"name": thing, "limit": 10})["items"]
                except ApiError as failure:
                    if failure.retryable:
                        return
                    items = []  # a text that is no name
                known[thing] = {one["ref"]: one["name"] for one in items if one["match"] == "exact"}
            for ref, name in known[thing].items():
                if ref in seen:
                    continue
                seen.add(ref)
                given = {"scope": {"all": [{"mentions": [ref]}]}, "max_chars": 1}
                result = catalogue.run(graph, "read", given, corpus, reader, LEAST, had=had)
                if result.error and result.error["code"] != "not_found":
                    return
                count = result.counts.get("chunks", 0) + result.counts.get("left", 0)  # none of what is all read
                if 0 < count <= WHOLE:
                    yield ref, (name, count)

    return dict(sorted(left(), key=lambda one: -one[1][1])[:MOST])
