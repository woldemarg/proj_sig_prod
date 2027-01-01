"""What a text may cite (docs/agent/04 §7.5), an answer or a note: the references that the tools of a session gave, and
whether the text of each was given too."""

import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from ig_common.scope import REFERENCE, UUID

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
SPACED = re.compile(rf"({KIND}):[ \t]*(?=\d|{UUID})", re.IGNORECASE)  # a reference in another spelling
MISNAMED = re.compile(rf"\bchunk:(?={UUID})")  # a document's
YEAR = re.compile(r"[12]\d{3}")
BETWEEN = re.compile("[,;]")
TOKEN = re.compile(r"(?P<gap>\n[ \t]*\n)|[\[\]\n]|[^\[\]\n]+")
BRACKETS = str.maketrans("", "", "[]")
SAID = re.compile(r" \((?:[^()]|\([^()]*\))*\)")  # what a checked mark says of its sources
UNREAD, UNKNOWN, UNFORMED = "not read", "given by no tool", "no reference"  # why a mark fails
Sources = dict[str, str | None]  # what a text cites, each with its document


def parts(inside: str) -> list[str]:
    """What a mark names between its commas or semicolons, a run of chunks each by itself, and what follows a source
    apart."""
    found = list[str]()
    inside = MISNAMED.sub("document:", SPACED.sub(lambda kind: f"{kind[1].lower()}:", inside))
    for one in filter(None, map(str.strip, BETWEEN.split(inside))):
        ref, *more = [one] if RUN.fullmatch(one) else one.split(None, 1)
        if more and (NAMED.search(more[0]) or not (ref[0] == "^" or FORMED.search(ref) or RUN.fullmatch(ref))):
            ref, more = one, []
        first, last = map(int, run.groups()) if (run := RUN.fullmatch(ref)) else (0, 0)
        found += [f"chunk:{n}" for n in range(first, last + 1)] if 0 < last - first < RUNS else [ref]
        found += more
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


def stands(had: Sources, has: Sources) -> Literal["later", "both", "first"]:
    """Which of two answers of a turn stands, the first of which `had` these sources and the later one `has` those: the
    later, where it cites something and half of the first one's sources at the least; both, where it tells only of what
    was missing; the first, where it adds no source, as where a model writes what it will look for next. A passage and
    its document are one source, whichever of them either names."""
    beside = {of for ref, of in had.items() if of != ref}  # the documents that it names a passage of
    kept = [ref in has or of in has or ref in has.values() for ref, of in had.items() if ref not in beside]
    if has and 2 * sum(kept) >= len(kept):
        return "later"
    new = any(ref not in {*had, *had.values()} and of not in had for ref, of in has.items())
    return "both" if new else "first"


def settles(has: Sources, read: Collection[str], opening: Collection[str]) -> bool:
    """Whether a draft that cites the sources `has` is the answer as it is: it cites half at the least of the documents
    that the turn read, and so leaves out little that a second writing would put in. Of those that it was given to begin
    with, by their nearness alone (`opening`), the ones that it cites count."""
    cited = {of or ref for ref, of in has.items()}
    counted = {*read} | cited & {*opening}
    held = cited & counted
    return bool(held) and 2 * len(held) >= len(counted)


def bracketed(text: str, fault: Callable[[str], str | None] = lambda _: None) -> str:
    """The `text`, each reference that it leaves outside a mark given its brackets: a model writes some of them bare or
    in round ones, and each is a source that a reader opens. One in which there is a `fault` stays text, as a note's is
    that names what is still to be read; an answer's are all held to the rule."""
    held = marks(text)[::-1]  # the next one last

    def given(one: re.Match[str]) -> str:
        while held and held[-1][1] <= one.start():
            held.pop()
        inside = held and held[-1][0] < one.start()
        return one[0] if inside or any(map(fault, parts(one[0]))) else f"[{one[0]}]"

    return LOOSE.sub(given, text)


@dataclass
class Checked:
    text: str  # its marks in one form, less what failed
    cited: list[str]  # the references that hold, in the order they come first
    failed: list[tuple[str, str]]  # each part of a mark that failed, and why

    @property
    def bare(self) -> bool:
        """Whether it says nothing beside its marks and what they say of their sources."""
        end, left = 0, list[str]()
        for start, stop in marks(self.text):
            left.append(self.text[end:start])
            end = said.end() if (said := SAID.match(self.text, stop)) else stop
        return not re.search(r"\w", "".join([*left, self.text[end:]]))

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

    def numbered(self, failed: Iterable[tuple[str, str]]) -> list[str]:
        """The passages that marks which failed name by their numbers alone, of those that were read."""
        return [ref for name, _ in failed if (ref := f"chunk:{name}") in self.read]

    def turns(self, groups: Iterable[list[str]]) -> list[tuple[list[str], list[str]]]:
        """The sources of a mark, well formed or not, a few at a time with the words said of them, as a date and a kind:
        those after them, and before the first of what a semicolon sets apart. A number is a source until something is
        said, and next after a chunk it is the chunk of that number, where the session was given one."""
        found, chunk = [(list[str](), list[str]())], False  # whether the last source is one
        for names in groups:
            if found[-1][0]:
                found.append(([], []))
            near = chunk
            for name in names:
                one = name if NAMED.search(name) else name.translate(BRACKETS).strip()
                if near and f"chunk:{one}" in self.given:
                    one = f"chunk:{one}"
                number = one.isdecimal() and not YEAR.fullmatch(one) and not found[-1][1]
                if number or one[:1] == "^" or NAMED.search(one) or (NUMBERED.fullmatch(one) and not one.isdecimal()):
                    chunk = near = one.startswith("chunk:") or (near and number)
                    if all(found[-1]):
                        found.append(([], []))
                    found[-1][0].append(one)
                elif one:
                    near = False
                    found[-1][1].append(one)
            if not found[-1][0] and len(found) > 1:  # words alone are of the sources before them
                found[-2][1].extend(found.pop()[1])
        return found if found[0][0] else [(found[0][1], [])]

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
        says of a source that holds is set beside it, in round brackets, and goes with one that fails."""
        failed = list[tuple[str, str]]()
        # ponytail: a pass for each depth of marks nested in marks; read from the inside if a model ever writes such
        while True:  # until it stays as it is, since a bracket around a mark may read as one without it
            cited, left, end = dict[str, None](), list[str](), 0
            for start, stop in marks(text):
                groups = [parts(some) for some in text[start + 1 : stop - 1].split(";")]
                held = list[str]()
                for refs, words in self.turns([footnotes.get(one, one) for one in names] for names in groups):
                    faults = {ref: why for ref in refs if (why := self.fault(ref))}
                    failed.extend(faults.items())
                    if kept := [ref for ref in refs if ref not in faults]:
                        cited.update(dict.fromkeys(kept))
                        said = f" {', '.join(words)}" if words else ""
                        if said and not SAID.fullmatch(said):  # which has its brackets already
                            said = f" ({said[1:]})"
                        held.append(f"[{', '.join(kept)}]{said}")
                left += [text[end:start], ", ".join(held)] if held else [text[end:start].rstrip(" \t")]
                end = stop
            if (now := "".join([*left, text[end:]])) == text:
                return Checked(text, [*cited], failed)
            text = now
