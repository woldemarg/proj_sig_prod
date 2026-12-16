"""A growth profile's per-script centring (04 §3.3, step 3c; G-8, placement B): the mean a chunk's vector loses before
the growth engine, or a passport's choice of representative chunks, reads it. A multilingual model places each script's
texts around a mean of their own, so the stored vectors group by script and language before subject; less their
script's mean, they group by subject.

A growth profile's `script_means` maps a script (`script`) to its mean, a list of floats, fitted once per embedding
model on a sample of its vectors (`docs/plans/multilingual-topology-experiments.md`, the run-book). A text of a script
the profile holds no mean of, or one without letters, loses the average of the profile's means. The subtraction is
the callers', which hold the vectors.
"""

import functools
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence


@functools.cache
def _script(char: str) -> str:
    return unicodedata.name(char, "").split(" ", 1)[0] if char.isalpha() else ""


def script(text: str) -> str:
    """The script most of `text`'s letters are written in: the first word of their Unicode names (`LATIN`, `CYRILLIC`,
    `GREEK`, ...); of scripts with as many letters, the one met first; empty for a text without letters."""
    counts: Counter[str] = Counter()
    for char, count in Counter(text).items():
        counts[_script(char)] += count
    del counts[""]
    return max(counts, key=counts.__getitem__, default="")


def means(texts: Sequence[str], script_means: Mapping[str, Sequence[float]]) -> list[Sequence[float]]:
    """Each text's mean under a profile's `script_means`, in the texts' order."""
    otherwise = [sum(values) / len(script_means) for values in zip(*script_means.values(), strict=True)]
    return [script_means.get(script(text), otherwise) for text in texts]
