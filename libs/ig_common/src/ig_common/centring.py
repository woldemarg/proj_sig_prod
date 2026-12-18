"""A growth profile's per-script centring (04 §3.3, step 3c; G-8, placement B): the vectors as the growth engine, and a
passport's choice of representative chunks, read them. A multilingual model places each script's texts around a mean
of their own, so the stored vectors group by script and language before subject; less their script's mean, they group
by subject.

A growth profile's `script_means` maps a script (`script`) to its mean, a list of floats, fitted once per embedding
model on a sample of its vectors (`docs/plans/multilingual-topology-experiments.md`, the run-book). A text of a script
the profile holds no mean of, or one without letters, loses the average of the profile's means. Behind the extra
`vectors` (numpy), which only the services that read the latent layer's vectors take.
"""

import functools
import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence

import numpy as np


@functools.cache
def _script(char: str) -> str:
    return unicodedata.name(char, "").split(" ", 1)[0] if char.isalpha() else ""


def script(text: str) -> str:
    """The script most of `text`'s letters are written in: the first word of their Unicode names (`LATIN`, `CYRILLIC`,
    `GREEK`, ...); of scripts with as many letters, the one met first; empty for a text without letters."""
    counts = Counter(map(_script, text))
    del counts[""]
    return max(counts, key=counts.__getitem__, default="")


ScriptMeans = Mapping[str, Sequence[float]]  # a growth profile's `script_means`: a script's mean


def centred(vectors: np.ndarray, texts: Sequence[str], script_means: ScriptMeans | None) -> np.ndarray:
    """`vectors`, a row for each of `texts`, as a growth under `script_means` reads them: each less the mean of its
    text's script, at unit length, in float64; as given without means or rows."""
    if not script_means or not len(vectors):
        return np.asarray(vectors)
    otherwise = [sum(values) / len(script_means) for values in zip(*script_means.values(), strict=True)]
    held = np.array([script_means.get(script(text), otherwise) for text in texts], dtype=np.float64)
    y = np.asarray(vectors, dtype=np.float64) - held
    norms = np.linalg.norm(y, axis=1, keepdims=True)
    unit: np.ndarray = y / np.where(norms == 0, 1, norms)
    return unit
