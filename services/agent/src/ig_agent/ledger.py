"""What a text may cite (docs/agent/04 §7.5): the references that the tools of a session gave, and whether the text of
each was given too. One rule for an answer and for a note."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ig_common.scope import REFERENCE

from ig_agent.catalogue import clipped
from ig_agent.transcript import Citation, StepRef

BRACKET = re.compile(r"[ \t]*\[([^\[\]\n]+)\]")
# What a bracket meant as a source holds: a reference, well formed or not; a footnote's id; or numbers alone, as those
# an article gives its sources, which have not the four digits of a year.
NAMED = re.compile(r"\b(?:chunk|entity|concept|community|document)(?::\S|\W{1,2}\d)|^\^", re.IGNORECASE)
NUMBERS = re.compile(r"\d{1,3}(?:\s*,\s*\d{1,3})*")
UNREAD, UNKNOWN, UNFORMED = "not read", "given by no tool", "no reference"  # why a mark fails


@dataclass
class Checked:
    text: str  # less the marks that failed
    citations: list[Citation]
    failed: list[tuple[str, str]]  # each reference, or whole bracket, that failed, and why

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
        if ref.startswith(("chunk:", "document:")):
            return None if ref in self.read else UNREAD
        return None if ref in self.given else UNKNOWN

    def citation(self, n: int, ref: str) -> Citation:
        one = self.read.get(ref) or self.given[ref]
        chunk = int(one.ref.removeprefix("chunk:")) if one.document else None
        return Citation(n=n, ref=ref, title=one.title, document=one.document, chunk_id=chunk)

    def checked(self, text: str) -> Checked:
        cited: dict[str, None] = {}
        failed: list[tuple[str, str]] = []

        def held(found: re.Match[str]) -> str:
            """What stands in a bracket's place: itself where all of it holds, or where it is no mark."""
            inside = found[1].strip()
            numbers = NUMBERS.fullmatch(inside) and text[found.end() : found.end() + 1] != "("  # no link's text
            if not (numbers or NAMED.search(inside)):
                return found[0]
            refs = [ref.strip() for ref in inside.split(",")]
            if not all(re.fullmatch(REFERENCE, ref) for ref in refs):
                failed.append((found[0].strip(), UNFORMED))
                return ""
            faults = {ref: why for ref in refs if (why := self.fault(ref))}
            failed.extend(faults.items())
            kept = [ref for ref in refs if ref not in faults]
            cited.update(dict.fromkeys(kept))
            if not faults:
                return found[0]
            return f"{found[0][: found[0].index('[')]}[{', '.join(kept)}]" if kept else ""

        left = BRACKET.sub(held, text)
        return Checked(left, [self.citation(n, ref) for n, ref in enumerate(cited, 1)], failed)
