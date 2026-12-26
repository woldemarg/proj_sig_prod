"""What a text may cite (docs/agent/04 §7.5), an answer or a note: the references that the tools of a session gave, and
whether the text of each was given too."""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from itertools import chain
from types import MappingProxyType

from ig_common.scope import REFERENCE

from ig_agent.results import clipped
from ig_agent.transcript import Citation, StepRef

FORMED = re.compile(REFERENCE)
RUN = re.compile(r"chunk:([1-9]\d{0,17})\s*[-–]\s*(?:chunk:)?([1-9]\d{0,17})")  # neighbours, by the first and the last
RUNS = 10  # chunks in one, at the most
TIGHT = RUN.pattern.replace(r"\s*", "")  # in a line of text a dash with a space beside it is the text's own
LOOSE = re.compile(rf"(?<![\w:/.?#&=-])(?<!\]\()(?:{TIGHT}|{REFERENCE.strip('^$')})(?!\w)")  # and in no address
KIND = r"\b(?:chunk|entity|concept|community|document)"
NAMED = re.compile(rf"{KIND}:(?:\S|\s+\S{{0,40}}\d)", re.IGNORECASE)  # a reference, well formed or not
NUMBERED = re.compile(rf"{KIND}\W{{1,2}}\d+|\d+", re.IGNORECASE)  # one without its kind or its colon
YEAR = re.compile(r"[12]\d{3}")
BETWEEN = re.compile("[,;]")
TOKEN = re.compile(r"(?P<gap>\n[ \t]*\n)|[\[\]\n]|[^\[\]\n]+")
UNREAD, UNKNOWN, UNFORMED = "not read", "given by no tool", "no reference"  # why a mark fails


def parts(inside: str) -> list[str]:
    """What a mark names between its commas or semicolons, a run of chunks each by itself, and what follows a reference
    apart."""
    found = list[str]()
    for one in filter(None, map(str.strip, BETWEEN.split(inside))):
        first, last = map(int, run.groups()) if (run := RUN.fullmatch(one)) else (0, 0)
        ref, _, more = one.partition(" ")
        if 0 < last - first < RUNS:
            found += [f"chunk:{n}" for n in range(first, last + 1)]
        else:
            found += [ref, more] if more and FORMED.search(ref) and not NAMED.search(more) else [one]
    return found


def marks(text: str) -> list[tuple[int, int]]:
    """Where the marks of `text` begin and end, in their order: the brackets that name a reference, outside the brackets
    within them, or a footnote, and those of numbers alone, but for years and for the text of a link. A bracket within a
    mark is a part of it; one that its paragraph does not close is text."""
    found: list[tuple[int, int]] = []
    opened: list[tuple[int, list[str]]] = []
    for token in TOKEN.finditer(text):
        if token[0] == "[":
            opened.append((token.start(), []))
        elif token[0] == "]" and opened:
            start, pieces = opened.pop()
            own, link = "".join(pieces), text.startswith("(", token.end())
            numbers = all(NUMBERED.fullmatch(one) for one in parts(own)) and not all(map(YEAR.fullmatch, parts(own)))
            footnote = any(one.startswith("^") for one in parts(own))
            if NAMED.search(own) or footnote or (numbers and not link):
                while found and found[-1][0] > start:
                    found.pop()
                found.append((start, token.end()))
        elif token["gap"]:
            opened.clear()
        elif opened:
            opened[-1][1].append(token[0])
    return found


def bracketed(text: str, fault: Callable[[str], str | None] = lambda _: None) -> str:
    """The `text`, each reference that it leaves outside a mark given its brackets: a model writes some of them bare or
    in round ones, and each is a source that a reader opens. One in which there is a `fault` stays text, as a note's is
    that names what is still to be read; an answer's are all held to the rule."""
    held = marks(text)

    def given(one: re.Match[str]) -> str:
        inside = any(start <= one.start() < stop for start, stop in held)
        return one[0] if inside or any(map(fault, parts(one[0]))) else f"[{one[0]}]"

    return LOOSE.sub(given, text)


@dataclass
class Checked:
    text: str  # its marks in one form, less what failed
    cited: list[str]  # the references that hold, in the order they come first
    failed: list[tuple[str, str]]  # each part of a mark that failed, and why

    @property
    def bare(self) -> bool:
        """Whether it says nothing beside its marks."""
        ends = [0, *chain(*marks(self.text)), len(self.text)]
        return not any(re.search(r"\w", self.text[start:end]) for start, end in zip(ends[::2], ends[1::2], strict=True))

    def faults(self) -> str:
        """The marks that failed by why they did, each once and none at length, for the model that wrote them."""
        names: dict[str, dict[str, None]] = {}
        for name, why in self.failed:
            names.setdefault(why, {})[clipped(name, 60)] = None
        return "; ".join(f"{why}: {', '.join(some)}" for why, some in names.items())


class Ledger:
    def __init__(self, refs: Iterable[StepRef]) -> None:
        self.given: dict[str, StepRef] = {}  # each as it came first with a title, under a document the first such chunk
        self.read: dict[str, StepRef] = {}  # the same of those whose text was given
        for one in refs:
            for ref in filter(None, (one.ref, one.document)):
                for held in (self.given, self.read) if one.read else (self.given,):
                    if ref not in held or (one.title and not held[ref].title):
                        held[ref] = one

    def fault(self, ref: str) -> str | None:
        """Why `ref` cannot be cited, if it cannot: what a text says takes its reading, and what the graph says of a
        node takes a tool that gave it."""
        if not FORMED.search(ref):
            return UNFORMED
        if ref.startswith(("chunk:", "document:")):
            return None if ref in self.read else UNREAD
        return None if ref in self.given else UNKNOWN

    def aside(self, names: list[str]) -> dict[str, None]:
        """What a mark says of its sources beside their references, as a date and a kind: its parts that are no
        reference, well formed or not, unless they are numbers alone."""
        rest = [one for one in names if not (one.startswith("^") or NAMED.search(one))]
        digits = [one for one in rest if one.isdigit() and not YEAR.fullmatch(one)]
        rest = [one for one in rest if one.isdigit() or not NUMBERED.fullmatch(one)]
        return {} if len(digits) == len(rest) else dict.fromkeys(rest)

    def citations(self, text: str) -> list[Citation]:
        """The references of a `text` that was checked, numbered."""
        found = []
        for n, ref in enumerate(self.checked(text).cited, 1):
            one = self.read.get(ref) or self.given[ref]
            chunk = int(one.ref.removeprefix("chunk:")) if one.document else None
            found.append(Citation(n=n, ref=ref, title=one.title, document=one.document, chunk_id=chunk))
        return found

    def checked(self, text: str, footnotes: Mapping[str, str] = MappingProxyType({})) -> Checked:
        """`footnotes` is what those of a note stand for, each a reference by its id; an answer has none. What a mark
        says of a source that holds is set beside it, in round brackets."""
        cited, failed = dict[str, None](), list[tuple[str, str]]()
        left, end = list[str](), 0
        for start, stop in marks(text):
            named = [footnotes.get(one, one) for one in parts(text[start + 1 : stop - 1])]
            if any(map(FORMED.search, named)):  # beside a reference the number of a chunk that was given is one too
                named = [ref if (ref := f"chunk:{one}") in self.given else one for one in named]
            said = self.aside(named)
            faults = {ref: why for ref in named if ref not in said and (why := self.fault(ref))}
            kept = [ref for ref in named if ref not in faults and ref not in said]
            failed.extend(faults.items())
            cited.update(dict.fromkeys(kept))
            held = f"[{', '.join(kept)}]{f' ({", ".join(said)})' if said else ''}"
            left += [text[end:start], held] if kept else [text[end:start].rstrip(" \t")]
            end = stop
        return Checked("".join([*left, text[end:]]), [*cited], failed)
