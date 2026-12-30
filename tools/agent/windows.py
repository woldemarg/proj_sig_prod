"""The windows of a passage: runs of a few of its sentences, each with where it stands in the text. A passage's vector
is of all its sentences, so one that tells of something else than the rest is lost in it; the vector of a window is of
its own few.

A sentence ends at `.`, `!`, `?` or `…` with what closes it before a space, and at a line break. A piece longer
than `most` characters is cut at a space. One shorter than `least`, a heading, a line of a list or the torn end that the
overlap of two chunks leaves, takes up what follows until it is long enough, and the last joins the one before it."""

import re

SENTENCE = re.compile(r"\S.*?(?:[.!?…]+[\"'»”“’)\]]*(?=\s)|$)", re.MULTILINE)

Span = tuple[int, int]


def windows(text: str, sentences: int, step: int, least: int, most: int) -> list[Span]:
    """Runs of `sentences` sentences of `text`, one beginning every `step`; the last holds as many as are left."""
    if step > sentences:
        raise ValueError(f"runs of {sentences} that begin every {step} leave sentences out")
    found = list[Span]()
    for piece in SENTENCE.finditer(text):
        for start, end in _cut(text, piece.start(), piece.start() + len(piece[0].rstrip()), most):
            if found and found[-1][1] - found[-1][0] < least:
                start = found.pop()[0]
            found.append((start, end))
    if len(found) > 1 and found[-1][1] - found[-1][0] < least:
        end = found.pop()[1]
        found[-1] = found[-1][0], end
    begins = range(0, max(len(found) - sentences, 0) + step, step) if found else ()
    return [(found[at][0], found[at : at + sentences][-1][1]) for at in begins]


def _cut(text: str, start: int, end: int, most: int) -> list[Span]:
    parts = list[Span]()
    while end - start > most:
        space = text.rfind(" ", start + 1, start + most + 1)
        at = start + most if space < 0 else space
        parts.append((start, at))
        start = at + (space >= 0)
    return [*parts, (start, end)]
