"""What a turn that would answer has left to look for (docs/agent/04 §7.2): the parts of the question that a check of
its draft names, and the passages on each thing that it looked for and that nothing gave it."""

import json
import re
from collections.abc import Collection, Iterable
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
PHRASE = 4  # words of a thing that is no name: a text with more is a sentence, and no thing to look for
Left = dict[str, tuple[str, int]]  # by the place of a thing, an entity or a scope, its name and how many passages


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


def stem(word: str) -> str:
    """What a `word` begins with in most of its forms: it less its last third, where the endings are, but for a short
    one and a designation, which has other signs than letters."""
    plain = len(word) > 4 and re.sub("['’-]", "", word).isalpha()
    return word[: len(word) - len(word) // 3] if plain else word


def bounds(place: str) -> dict[str, Any]:
    """The scope that has the passages of a `place`: an entity by its reference, or a scope as a text."""
    return {"all": [{"mentions": [place]}]} if ENTITY.fullmatch(place) else json.loads(place)


def places(graph: Navigation, corpus: str, reader: Reader, thing: str) -> dict[str, str]:
    """Where a `thing` is spoken of, and by which name: at the entities of that very name, or, where the graph knows
    none, in the passages that hold each of its words but those of one or two letters, which no scope asks for."""
    if ENTITY.fullmatch(thing):
        return {thing: thing}
    try:
        items = graph.ask(corpus, reader, "entities:search", {"name": thing, "limit": 10})["items"]
    except ApiError as failure:
        if failure.retryable:
            raise
        items = []  # a text that is no name
    if named := {one["ref"]: one["name"] for one in items if one["match"] == "exact"}:
        return named
    words = [word for word in TOKEN.findall(thing) if sum(map(str.isalnum, word)) > 2]
    if not 0 < len(words) <= PHRASE:
        return {}
    return {json.dumps({"all": [{"text": [stem(word)]} for word in words]}, ensure_ascii=False): thing}


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Iterable[str],
    had: Collection[str],
    known: dict[str, dict[str, str]] | None = None,
) -> Left:
    """By its place each of the `things`, and how many passages speak of it that are not among those the turn `had`.
    Where a thing is spoken of is kept in `known`, less a place that has nothing unread or that navigation does not
    count. An answer does not wait for navigation: once a call of it fails that might pass, no more is asked."""
    known, left = {} if known is None else known, Left()
    for thing in things:
        if thing not in known:
            try:
                known[thing] = places(graph, corpus, reader, thing)
            except ApiError:
                return left
        for place, name in [*known[thing].items()]:
            if place in left:
                continue
            asked = {"scope": bounds(place), "max_chars": 1}
            result = catalogue.run(graph, "read", asked, corpus, reader, LEAST, had=had)
            count = result.counts.get("chunks", 0) + result.counts.get("left", 0)  # none of what is all read
            if not count:
                del known[thing][place]
            if not result.error:
                left[place] = name, count
            elif result.error["code"] not in ("not_found", "invalid_arguments"):
                return left
    return left


def follows(given: dict[str, Any], place: str) -> bool:
    """Whether a `read` asks for the passages of a `place`, within whatever else."""

    def items(scope: dict[str, Any]) -> set[tuple[str, str]]:
        return {(form, one) for clause in scope["all"] for form in ("mentions", "text") for one in clause.get(form, [])}

    return items(bounds(place)) <= items(catalogue.meant("read", given).get("scope") or {"all": []})


def untouched(left: Left, told: dict[str, int], followed: Collection[str] = ()) -> tuple[Left, dict[str, int]]:
    """Of the things that have passages `left` those to tell of, and how many the model was `told` after that. A thing
    is told of until a `read` has `followed`, and what that leaves unread, now 0, is the model's own choice; and none,
    where the model was told of all of them and nothing was read since."""
    own = {place for place, count in told.items() if not count or place in followed}
    things = {place: one for place, one in left.items() if 0 < one[1] <= WHOLE and place not in own}
    counts = {place: count for place, (_, count) in left.items()}
    read = followed or any(counts.get(place, count) < count for place, count in told.items())
    if not read and things.keys() <= told.keys():
        return {}, told
    return things, told | counts | dict.fromkeys(own, 0)


def telling(things: Left) -> list[str]:
    """What the model is told of the `things`, those with the most passages."""
    if not things:
        return []
    most = sorted(things.items(), key=lambda one: -one[1][1])[:MOST]
    lines = "\n".join(f"- {name}, {place}: {count}" for place, (name, count) in most)
    return [prompt.MENTIONED.format(things=lines, scope=json.dumps(bounds(most[0][0]), ensure_ascii=False))]
