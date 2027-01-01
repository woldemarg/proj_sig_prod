"""What a call of a tool comes to (13 §7.1; docs/agent/01-toolset-ssd.md §8): short flat JSON within the call's bound,
counts first and references ready to use, and beside it what the caller keeps of it."""

import json
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from itertools import accumulate, takewhile
from typing import Any, Protocol

LEAST = 1000  # characters: the smallest bound that every result keeps to
RESOLVED = 20  # of the references read as others, how many a result shows, within a quarter of its bound
TITLE = 200  # characters of a title or a name in a result
FEWER = "make fewer calls at once"
NARROWER = f"ask in a narrower scope, or {FEWER}"
BARE = ("via", "parent", "community", "domain", "became", "links", "passages")  # keys of references without a name
QUIET = ("document", "names")  # keys that hold none: a chunk's document, and names by types of any name


@dataclass(frozen=True)
class Result:
    """What a call came to: `content`, the JSON a model reads; its sizes by name; the references it gave, each with
    whether its text was given too; what it was computed from; the code and message of a failure; the texts that it
    gave, an extract for each document, and in the same form the parts of texts that a list of it showed; the room from
    which the same call would give more, which is 0 where it goes on from what the context holds, and None where it
    gives the same; and what to do next."""

    content: str
    counts: dict[str, int] = field(default_factory=dict)
    refs: list[dict[str, Any]] = field(default_factory=list)
    basis: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    extracts: list[dict[str, Any]] = field(default_factory=list)
    excerpts: list[dict[str, Any]] = field(default_factory=list)
    more_from: int | None = None
    then: str = ""

    def message(self) -> str:
        """The result as the model is sent it."""
        return self.content + ending(self.then)

    def chunks(self) -> list[str]:
        """The passages that it named, in their order."""
        return [one["ref"] for one in self.refs if one["ref"].startswith("chunk:")]


class Ask(Protocol):
    """Navigation's answer, for a corpus and a reader: to a `POST` of `body`, or to a `GET` where there is none."""

    def __call__(
        self, path: str, body: dict[str, Any] | None = None, params: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Call:
    """What a tool is called with beside its arguments, none of it of the model's choosing."""

    ask: Ask
    bound: int  # characters of its result
    wait: float = 0  # seconds that a description may take to be written
    look: Callable[[], object] = lambda: None  # called before each reading of that wait: what it raises ends the call
    had: Collection[str] = ()  # the chunks whose text the model has before it
    full: int = 0  # characters that the result of such a call has where no other shares its step


def listed(ref: str, document: dict[str, Any] | None = None, read: bool = False, title: str | None = None) -> Any:
    """A reference as a result gave it (`StepRef` of the agent's contract): a chunk by its `document`, a node or a
    document by its title."""
    title, of = (document["title"], document["ref"]) if document else (title, None)
    return {"ref": ref, "read": read, "title": title, "document": of}


def given(part: Any, bare: bool = False) -> Iterator[dict[str, Any]]:
    """The references that a part of a result names, in their order: the `ref` of an item, by its name, a chunk's with
    its document and as read where its snippet is; and under the keys `BARE`, as `bare` says of `part`, one that stands
    by itself, or an item without its name, since what a result lists is told by that from what it names beside it."""
    if isinstance(part, dict):
        if "ref" in part:
            name = None if bare else part.get("title") or part.get("name")
            yield listed(part["ref"], part.get("document"), "snippet" in part, name)
        for key, value in part.items():
            if key not in QUIET:
                yield from given(value, key in BARE)
    elif isinstance(part, list):
        for one in part:
            yield from given(one, bare)
    elif bare and part:
        yield listed(part)


def once(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The references in the order given, each as it came first."""
    first: dict[str, dict[str, Any]] = {}
    for one in refs:
        first.setdefault(one["ref"], one)
    return [*first.values()]


def clipped(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[: most - 1]}…"


def named(document: dict[str, Any]) -> dict[str, Any]:
    return document | {"title": clipped(document["title"], TITLE)}


def held(item: dict[str, Any]) -> dict[str, Any]:
    """The item less the fields that say nothing; a zero says something."""
    return {key: value for key, value in item.items() if value or type(value) in (int, float)}


def spelt(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def ending(then: str) -> str:
    """What to do next, as a result ends: a model of modest size goes by what it read last, and passes over the same
    words before the items (13 §7.1)."""
    return then and f"\n\n{then}"


def advised(then: str, bound: int) -> str:
    """Advice for a result's end, where it takes a tenth of its room at the most: what was found comes first."""
    return then if len(then) * 10 <= bound else ""


def sized(answer: dict[str, Any], bound: int) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    """What every answer over a scope opens with: its size and the first references read as others, which take a quarter
    of the bound at the most, since a node may have split into any number; the size as counts; and those others."""
    size, resolved = answer.get("scope_size", {}), answer.get("resolved", [])
    ends = accumulate(len(spelt(one)) + 1 for one in resolved[:RESOLVED])
    first = [one for one, end in zip(resolved, ends, strict=False) if end <= bound // 4]
    head = {key: value for key, value in (("scope_size", size), ("resolved", first)) if value}
    if len(resolved) > len(first):
        head["resolved_in_all"] = len(resolved)
    others = [listed(to) for one in first for to in one["to"]]
    return head, {f"scope_{name}": count for name, count in size.items()}, others


def cut(shown: int, every: int, name: str, more: str) -> str:
    return f"{shown} of {every} {name} fit: {more}"


def fitted(
    head: dict[str, Any], name: str, items: list[dict[str, Any]], bound: int, more: str = NARROWER
) -> tuple[str, int]:
    """The result `head` with as many of its `items` as keep it within `bound` characters, and their number; one that
    is cut says so, and `more`: what shows the others, or which these are."""
    whole = spelt(head | {name: items})
    if len(whole) <= bound:
        return whole, len(items)

    def first(shown: int) -> str:
        return spelt(head | {"cut": cut(shown, len(items), name, more), name: items[:shown]})

    room = bound - len(first(0)) - len(str(len(items)))  # what the number of those shown may take
    shown = sum(end <= room for end in accumulate(len(spelt(one)) + 1 for one in items))
    return first(shown), shown


def progressive(
    cards: list[dict[str, Any]], lines: list[dict[str, Any]], room: int
) -> tuple[list[dict[str, Any]], int]:
    """The items of a list, each as its card or as its line, and how many are cards: the leading ones, as many as leave
    the list within `room` characters with a line for every other. No card is cut, and none costs the list an item."""
    left = room - len(spelt(lines))
    more = accumulate(len(spelt(card)) - len(spelt(line)) for card, line in zip(cards, lines, strict=True))
    whole = len([*takewhile(lambda end: end <= left, more)])
    return cards[:whole] + lines[whole:], whole


def listing(
    call: Call,
    answer: dict[str, Any],
    name: str,
    items: list[dict[str, Any]],
    advice: str = NARROWER,
    then: str = "",
    **more: Any,
) -> Result:
    """The result that is a list: `items`, made of navigation's `answer`, after what it says of all of them, and
    `more`; where they do not all fit, `advice` says what makes room. `then` is what may be done with them."""
    opens, counts, others = sized(answer, call.bound)
    then = advised(then, call.bound)
    of_all = held({key: answer.get(key) for key in ("mode_used", "total", "truncated", "next_cursor")})
    content, shown = fitted(opens | of_all | more, name, items, call.bound - len(ending(then)), advice)
    documents = {one["document"]["ref"] for one in items[:shown] if "document" in one}
    counts |= {name: shown} | ({"total": answer["total"]} if "total" in answer else {})
    counts |= {"documents": len(documents)} if documents else {}
    refs, more_from = once([*given(items[:shown]), *others]), call.bound + 1 if shown < len(items) else None
    return Result(content, counts, refs, answer["basis"], more_from=more_from, then=then)


def failed(code: str, message: str, bound: int, retryable: bool = False) -> Result:
    """A failure as the model reads it: the common error object (10 §7), with what to do about one that may pass."""
    error = {"code": code, "message": clipped(message, min(1000, bound // 2))}  # its quotes may double in JSON
    advice = (
        "It was asked twice. Ask in a narrower scope or for less, or go on with something else and ask again later."
    )
    return Result(spelt({"error": error | ({"do": advice} if retryable else {})}), error=error)
