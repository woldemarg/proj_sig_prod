"""What a turn that would answer has left to look for (docs/agent/04 §7.2): the parts of the question that a check of
its draft names, and the passages on each thing that it looked for and that nothing gave it."""

import json
import re
from collections.abc import Collection, Iterable, Iterator
from functools import partial
from typing import Any

from ig_common.http import ApiError

from ig_agent import catalogue, prompt
from ig_agent.navigation import Navigation, Reader
from ig_agent.results import LEAST
from ig_agent.workspace import references

ENTITY = re.compile(r"entity:\d+")
NONE = re.compile(r"\W*none\b", re.IGNORECASE)  # how the model says that no part of a question is without an answer
WORD = re.compile(r"\w{4,}")  # which names a part of a question
TOKEN = re.compile(r"\w(?:[\w./'’-]*\w)?")  # a word, or a designation with its signs
WHOLE = 100  # passages on one thing: where there are more, a search of them serves, and not a reading of each
MOST = 12  # things that the model is told of at once, those with the most unread
Left = dict[str, tuple[str, int]]  # by the place of a thing, an entity or clauses, its name and how many passages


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


def holding(thing: str) -> list[dict[str, list[str]]]:
    """The clauses that a passage meets which holds each word of a `thing`, in whichever form: without its last third,
    where its endings are, but for a short one and a designation. A sentence is no thing to look for."""
    words = [word for word in TOKEN.findall(thing) if len(word) > 3]
    cut = (0 if len(word) < 5 or any(map(str.isdigit, word)) else len(word) // 3 for word in words)
    return [{"text": [word[: len(word) - n]]} for word, n in zip(words, cut, strict=True)] if len(words) < 5 else []


def clauses(place: str) -> list[dict[str, list[str]]]:
    """Those of a scope that has the passages of a `place`: an entity by its reference, or its clauses as a text."""
    return [{"mentions": [place]}] if ENTITY.fullmatch(place) else json.loads(place)


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Iterable[str],
    had: Collection[str],
    known: dict[str, dict[str, str]] | None = None,
) -> Left:
    """By their place the name of a thing and how many passages speak of it that are not among those the turn `had`: of
    each of the `things` the entities of that very name, by their reference, or, where the graph knows none, the
    passages that hold its words, by the clauses that say so; those with the most first, where they are not too many to
    read. Where a thing is `known` to be is kept there. An answer does not wait for navigation: once a call of it fails
    that might pass, no more is asked."""
    ask, known = partial(graph.ask, corpus, reader), {} if known is None else known

    def left() -> Iterator[tuple[str, tuple[str, int]]]:
        seen = set[str]()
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
                if not known[thing] and (words := holding(thing)):
                    known[thing] = {json.dumps(words, ensure_ascii=False): thing}
            for place, name in known[thing].items():
                if place in seen:
                    continue
                seen.add(place)
                given = {"scope": {"all": clauses(place)}, "max_chars": 1}
                result = catalogue.run(graph, "read", given, corpus, reader, LEAST, had=had)
                if result.error and result.error["code"] != "not_found":
                    return
                count = result.counts.get("chunks", 0) + result.counts.get("left", 0)  # none of what is all read
                if 0 < count <= WHOLE:
                    yield place, (name, count)

    return dict(sorted(left(), key=lambda one: -one[1][1]))


def untouched(left: Left, told: dict[str, int]) -> tuple[Left, dict[str, int]]:
    """Of the things that have passages `left` those to tell of, and what the model was `told` after that. A thing is
    told of until the model reads on it, and what it leaves unread then is its own choice; and none, where it was told
    of all of them and has read on none since."""
    begun = {place for place, count in told.items() if left.get(place, ("", 0))[1] < count}
    things = {place: one for place, one in left.items() if told.get(place, one[1]) == one[1]}
    if not begun and things.keys() <= told.keys():
        return {}, told
    return things, told | dict.fromkeys(begun, 0) | {place: count for place, (_, count) in things.items()}


def telling(left: Left) -> list[str]:
    """What the model is told of the things that have passages `left`, those with the most."""
    if not left:
        return []
    things = [f"- {name}, {place}: {count}" for place, (name, count) in left.items()][:MOST]
    scope = json.dumps({"all": clauses(next(iter(left)))}, ensure_ascii=False)
    return [prompt.MENTIONED.format(things="\n".join(things), scope=scope)]
