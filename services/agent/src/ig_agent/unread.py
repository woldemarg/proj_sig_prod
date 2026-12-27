"""What a turn that would answer has left to look for (docs/agent/04 §7.2): the parts of the question that a check of
its draft names, and the passages on each thing that it looked for and that nothing gave it."""

import json
import re
from collections.abc import Collection, Iterable
from typing import Any

from ig_common.forms import CYRILLIC
from ig_common.http import ApiError

from ig_agent import catalogue, prompt
from ig_agent.navigation import Navigation, Reader
from ig_agent.profile import Limits
from ig_agent.results import LEAST
from ig_agent.workspace import references

ENTITY = re.compile(r"entity:\d+")
NONE = re.compile(r"\W*none\b", re.IGNORECASE)  # how the model says that no part of a question is without an answer
WORD = re.compile(r"\w{4,}")  # which names a part of a question
TOKEN = re.compile(r"\w(?:[\w./'’-]*\w)?")  # a word, or a designation with its signs
WHOLE = 100  # passages on one thing: where there are more, a search of them serves, and not a reading of each
WORTH = 5_000  # characters of a reading, some four passages: what a call of several in a step has to get
MOST = 12  # things that the model is told of at once, those with the most unread
COUNTED = 3 * MOST  # things that a look counts, a request or two each: the newest that the turn looked for
PHRASE = 4  # words of a thing that is no name: a text with more is a sentence, and no thing to look for
Left = dict[str, tuple[str, int]]  # by the scope that has its passages, a thing's name and how many are unread
Place = tuple[str, list[str]]  # a thing's name and where it is spoken of: at the entities of it, or in a scope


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
    one, of which a Cyrillic word changes its last letter, and a designation, which has other signs than letters."""
    plain = len(word) > (3 if CYRILLIC.search(word) else 4) and re.sub("['’-]", "", word).isalpha()
    return word[: len(word) - len(word) // 3] if plain else word


def scopes(at: list[str]) -> list[str]:
    """Those that have the passages of a place, the widest first: of entities by either link, since the names that were
    found in a passage are not all that stand in it, and by their mentions; or the scope that the place is."""
    if not ENTITY.fullmatch(at[0]):
        return at
    return [json.dumps({"all": [{"mentions": at, "link": link}]}) for link in ("any", "mention")]


def placed(graph: Navigation, corpus: str, reader: Reader, thing: str) -> Place:
    """Where a `thing` is spoken of: at all the entities of that very name, whose passages are largely the same, or,
    where the graph knows none, in the passages that hold each of its words but those of one or two letters, which no
    scope asks for."""
    if ENTITY.fullmatch(thing):
        return thing, [thing]
    try:
        items = graph.ask(corpus, reader, "entities:search", {"name": thing, "limit": 10})["items"]
    except ApiError as failure:
        if failure.retryable:
            raise
        items = []  # a text that is no name
    if named := [one for one in items if one["match"] == "exact"]:
        return named[0]["name"], [one["ref"] for one in named]
    words = [word for word in TOKEN.findall(thing) if sum(map(str.isalnum, word)) > 2]
    if not 0 < len(words) <= PHRASE:
        return thing, []
    return thing, [json.dumps({"all": [{"text": [stem(word)]} for word in words]}, ensure_ascii=False)]


def unread(
    graph: Navigation,
    corpus: str,
    reader: Reader,
    things: Iterable[str],
    had: Collection[str],
    known: dict[str, Place] | None = None,
    told: Collection[str] = (),
) -> Left:
    """By the scope that has them, how many passages speak of each of the `things` that are not among those the turn
    `had`: by the scope that the model was `told` of, or the widest that leaves no more than can be read. Where a thing
    is spoken of is kept in `known`, and nowhere once nothing of it is unread or navigation does not count it. An answer
    does not wait for navigation: once a call of it fails that might pass, no more is asked."""
    known, left, seen = {} if known is None else known, Left(), set[str]()
    for thing in things:
        if thing not in known:
            try:
                known[thing] = placed(graph, corpus, reader, thing)
            except ApiError:
                return left
        name, at = known[thing]
        if seen.issuperset(at):
            continue
        seen.update(at)
        for scope in sorted(scopes(at), key=lambda one: one not in told):
            asked = {"scope": json.loads(scope), "max_chars": 1}
            result = catalogue.run(graph, "read", asked, corpus, reader, LEAST, had=had)
            count = result.counts.get("chunks", 0) + result.counts.get("left", 0)  # none of what is all read
            if count <= WHOLE:
                break
        failed = result.error and result.error["code"]
        if failed and failed not in ("not_found", "invalid_arguments"):
            return left
        if not count:
            known[thing] = name, []
        if not failed:
            left[scope] = name, count
    return left


def follows(given: dict[str, Any], scope: str) -> bool:
    """Whether a `read` asks for the passages of a `scope`, within whatever else: either link has the mentions too."""

    def items(scope: dict[str, Any]) -> set[tuple[str, str | None]]:
        forms = [(clause.get(form, []), clause.get("link")) for clause in scope["all"] for form in ("mentions", "text")]
        return {(one, link) for named, link in forms for one in named}

    asked = items(catalogue.meant("read", given).get("scope") or {"all": []})
    return all((one, link) in asked or (one, "any") in asked for one, link in items(json.loads(scope)))


def untouched(left: Left, told: dict[str, int], followed: Collection[str] = ()) -> tuple[Left, dict[str, int]]:
    """Of the things that have passages `left` those to tell of, and how many the model was `told` after that. A thing
    is told of until a `read` has `followed`, and what that leaves unread, now 0, is the model's own choice; and none,
    where the model was told of all of them and nothing was read since."""
    own = {scope for scope, count in told.items() if not count or scope in followed}
    things = {scope: one for scope, one in left.items() if 0 < one[1] <= WHOLE and scope not in own}
    counts = {scope: count for scope, (_, count) in left.items()}
    read = followed or any(counts.get(scope, count) < count for scope, count in told.items())
    if not read and things.keys() <= told.keys():
        return {}, told
    return things, told | counts | dict.fromkeys(own, 0)


def telling(things: Left, limits: Limits) -> list[str]:
    """What the model is told of the `things`, those with the most passages: to read as many of them in one step as its
    bound gives a text worth reading."""
    if not things:
        return []
    most = sorted(things.items(), key=lambda one: -one[1][1])[:MOST]
    lines = "\n".join(f"- {name}, {scope}: {count}" for scope, (name, count) in most)
    at_once = min(limits.parallel, limits.step_chars // WORTH, len(most))
    said = prompt.READ_EACH if at_once > 1 else prompt.READ_ONE
    return [prompt.MENTIONED.format(things=lines, next=said.format(most=at_once, scope=most[0][0]))]
