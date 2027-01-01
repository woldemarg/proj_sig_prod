"""What a context holds of the graph's tools, and what a call may still ask given that (docs/agent/04 §7.6): a reading
names what the session was given, and no call is run whose result stands above."""

import re
from collections.abc import Collection
from difflib import get_close_matches
from typing import Any, NamedTuple

from ig_agent import catalogue, prompt
from ig_agent.results import Result, failed

BETWEEN = re.compile(r"[][(),;]")  # what stands around references where one text names several, or is a citation
ALIKE = 0.95  # of a document's reference: one or two digits of its id may be copied wrong
LISTED = 6  # passages that a call made twice is told to read


class Had(NamedTuple):
    """What a context holds of a tool over the graph: the call as the model wrote it, or none of the loop's own."""

    call: tuple[str, str] | None
    result: Result


def texts(had: list[Had]) -> dict[str, None]:
    """The chunks whose text a context was given whole, in their order."""
    extracts = [extract for one in had for extract in one.result.extracts if "cut" not in extract]
    return dict.fromkeys(ref for extract in extracts for ref in extract["text"])


def documents(had: list[Had]) -> dict[str, None]:
    """The documents of those chunks."""
    extracts = [extract for one in had for extract in one.result.extracts if "cut" not in extract]
    return dict.fromkeys(extract["document"]["ref"] for extract in extracts)


def glimpsed(had: list[Had]) -> dict[str, dict[str, Any]]:
    """Of each chunk that a search of the context listed and nothing read, an extract of the parts that were shown."""
    read, found = texts(had), dict[str, tuple[dict[str, Any], dict[str, None]]]()
    for one in (one for each in had for one in each.result.excerpts):
        for ref, text in one["text"].items():
            if ref not in read:
                found.setdefault(ref, (one["document"], {}))[1][text] = None
    return {ref: {"document": of, "text": {ref: " ".join(parts)}} for ref, (of, parts) in found.items()}


def seen(had: list[Had]) -> dict[str, bool]:
    """The chunks that searches listed and readings gave, each with whether it was read, if only in part."""
    read = [ref for one in had for extract in one.result.extracts for ref in extract["text"]]
    return dict.fromkeys(glimpsed(had), False) | dict.fromkeys(read, True)


def material(had: list[Had]) -> str:
    """What the tools gave a context, to be written down before it is left: the passages by document, and of one that
    nothing read what was `glimpsed`; then each other result as it is."""
    rest = [one for one in had if one.call and one.call[0] not in ("search", "read") and not one.result.error]
    rows = catalogue.passages([*(one.result for one in had), Result("", extracts=[*glimpsed(had).values()])])
    return "\n".join([*rows, *(f"## `{' '.join(one.call or ())}`\n{one.result.content}" for one in rest)])


def meant(ref: Any, known: Collection[str]) -> Any:
    """The reference that a document's is, where its id was copied with a digit or two wrong: no other is so near. Any
    other reference is a number, and one with another digit, or a digit more, is another's."""
    if not isinstance(ref, str) or ref in known or not ref.startswith("document:"):
        return ref
    return next(iter(get_close_matches(ref, known, 1, ALIKE)), ref)


def grounded(given: dict[str, Any], known: Collection[str], had: Collection[str]) -> tuple[dict[str, Any], list[str]]:
    """What a reading asks for, less the references that are not `known`, to the session or from the question, and
    those. A model may make them up, and in one corpus they stand for nothing, in another for any passage. Beside a
    scope those that the context `had` go too: the scope is what is left to read. One without a clause holds the whole
    corpus, which nobody means who names what to read."""
    given = catalogue.mended(catalogue.Read.model_validate, given)  # so that each reference is seen as one
    if not isinstance(refs := given.get("refs"), list):  # a scope goes on by itself, from what is left of it
        return {key: value for key, value in given.items() if key != "from"}, []
    if refs and given.get("scope") == {"all": []}:
        given = {key: value for key, value in given.items() if key != "scope"}
    refs = [ref for one in refs for ref in (BETWEEN.sub(" ", one).split() if isinstance(one, str) else []) or [one]]
    known = {*known} - ({*had} if given.get("scope") else set())
    refs = [meant(ref, known) for ref in refs]
    lost = [ref for ref in refs if isinstance(ref, str) and ref not in known]
    kept = [ref for ref in refs if ref not in lost]
    return {key: value for key, value in given.items() if key != "refs"} | ({"refs": kept} if kept else {}), lost


def answered(had: list[Had], call: tuple[str, str], bound: int) -> Result | None:
    """The result that a context holds of this very `call`, where it would give no more within `bound` characters.
    `describe` may have a text by now that it had not, and a call that was refused may hold. ponytail: a graph that
    moved on in the middle of a context may answer another thing too; the model asks in other words then."""
    before = [one.result for one in had if one.call == call and not one.result.error]
    if not before or call[0] == "describe":
        return None
    last = before[-1]
    return last if last.more_from is None or bound < last.more_from else None


def repeated(before: Result, had: Collection[str], bound: int) -> Result:
    """What is said of a call whose result stands `before`: which of the passages it named are still to be read, or the
    way on from what it listed where that was no passage. A small model that is only told to do another thing asks for
    the same on and on. The passages that the cards of a list of nodes name are samples, and not what it listed."""
    listed = [] if "nodes" in before.counts else before.chunks()
    if unread := [ref for ref in listed if ref not in had][:LISTED]:
        onward = prompt.UNREAD.format(refs=", ".join(unread))
    else:
        onward = before.then if before.then and not listed else prompt.OTHERWISE
    return failed("repeated", f"{prompt.REPEATED} {onward}", bound)
