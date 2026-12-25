"""What a text may cite (docs/agent/04 §7.5): the references that the tools of a session gave, and whether the text of
each was given too."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ig_common.scope import REFERENCE

from ig_agent.catalogue import clipped
from ig_agent.transcript import Citation, StepRef

FORMED = re.compile(REFERENCE)
KIND = r"\b(?:chunk|entity|concept|community|document)"
NAMED = re.compile(rf"{KIND}:(?:\S|\s+\S{{0,40}}\d)", re.IGNORECASE)  # a reference, well formed or not
NUMBERED = re.compile(rf"{KIND}\W{{1,2}}\d+|\^.*|\d+", re.IGNORECASE)  # one without its kind or its colon; a footnote
YEAR = re.compile(r"[12]\d{3}")
TOKEN = re.compile(r"(?P<gap>\n[ \t]*\n)|[\[\]\n]|[^\[\]\n]+")
UNREAD, UNKNOWN, UNFORMED = "not read", "given by no tool", "no reference"  # why a mark fails


def parts(inside: str) -> list[str]:
    return [one for part in inside.split(",") if (one := part.strip())]


def marks(text: str) -> list[tuple[int, int]]:
    """Where the marks of `text` begin and end, in their order: the brackets that name a reference, outside the brackets
    within them, and those of numbers alone, but for years and for the text of a link. A bracket within a mark is a part
    of it; one that its paragraph does not close is text."""
    found: list[tuple[int, int]] = []
    opened: list[tuple[int, list[str]]] = []
    for token in TOKEN.finditer(text):
        if token[0] == "[":
            opened.append((token.start(), []))
        elif token[0] == "]" and opened:
            start, pieces = opened.pop()
            own, link = "".join(pieces), text.startswith("(", token.end())
            numbers = all(NUMBERED.fullmatch(one) for one in parts(own)) and not all(map(YEAR.fullmatch, parts(own)))
            if NAMED.search(own) or (numbers and not link):
                while found and found[-1][0] > start:
                    found.pop()
                found.append((start, token.end()))
        elif token["gap"]:
            opened.clear()
        elif opened:
            opened[-1][1].append(token[0])
    return found


@dataclass
class Checked:
    text: str  # its marks in one form, less what failed
    citations: list[Citation]
    failed: list[tuple[str, str]]  # each part of a mark that failed, and why
    bare: bool  # it says nothing beside its marks

    def faults(self) -> str:
        """The marks that failed by why they did, each once and none at length, for the model that wrote them."""
        names: dict[str, dict[str, None]] = {}
        for name, why in self.failed:
            names.setdefault(why, {})[clipped(name, 60)] = None
        return "; ".join(f"{why}: {', '.join(some)}" for why, some in names.items())


class Ledger:
    def __init__(self, refs: Iterable[StepRef]) -> None:
        self.given: dict[str, StepRef] = {}
        self.read: dict[str, StepRef] = {}  # and under a document the first of its chunks that was read
        for one in refs:
            self.given.setdefault(one.ref, one)
            if one.read:
                self.read.setdefault(one.ref, one)
                if one.document:
                    self.read.setdefault(one.document, one)

    def fault(self, ref: str) -> str | None:
        """Why `ref` cannot be cited, if it cannot: what a text says takes its reading, and what the graph says of a
        node takes a tool that gave it."""
        if not FORMED.search(ref):
            return UNFORMED
        if ref.startswith(("chunk:", "document:")):
            return None if ref in self.read else UNREAD
        return None if ref in self.given else UNKNOWN

    def citation(self, n: int, ref: str) -> Citation:
        one = self.read.get(ref) or self.given[ref]
        chunk = int(one.ref.removeprefix("chunk:")) if one.document else None
        return Citation(n=n, ref=ref, title=one.title, document=one.document, chunk_id=chunk)

    def checked(self, text: str) -> Checked:
        cited, failed = dict[str, None](), list[tuple[str, str]]()
        said, left, end = list[str](), list[str](), 0
        for start, stop in marks(text):
            named = parts(text[start + 1 : stop - 1])
            faults = {ref: why for ref in named if (why := self.fault(ref))}
            kept = [ref for ref in named if ref not in faults]
            failed.extend(faults.items())
            cited.update(dict.fromkeys(kept))
            said.append(text[end:start])
            left += [said[-1], f"[{', '.join(kept)}]"] if kept else [said[-1].rstrip(" \t")]
            end = stop
        said.append(text[end:])
        citations = [self.citation(n, ref) for n, ref in enumerate(cited, 1)]
        return Checked("".join([*left, said[-1]]), citations, failed, not re.search(r"\w", "".join(said)))
