"""The word forms shared by entities, chunk texts and questions (03 §3.2, §11; PL-29), ported unchanged from the
prototype's `v4_entity_bridges/mentions.py`: `entity` and `navigation` import this one copy, so that a question is
normalised by the same function as a text.
"""

import re

EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")
WORD = re.compile(r"\w+(?:[.'’-]\w+)*")
POSSESSIVE = re.compile(r"['’]s\b")
NUMBER = re.compile(r"[\d\s.,/:-]+")
ARTICLE = re.compile(r"^(?:the|a|an)\s+")


def canon(text: str) -> str:
    """The canonical key of a mention under `exact`: lower case, surrounding punctuation and quotes stripped, whitespace
    collapsed, a leading article dropped."""
    form = EDGE_PUNCT.sub("", " ".join(text.lower().split()))
    return ARTICLE.sub("", form).strip()


def words(text: str) -> str:
    """The word normal form: lower-case words, possessives and the punctuation between words dropped, single-spaced
    ("Washington, D.C." and "washington, d.c" both give "washington d.c")."""
    return " ".join(WORD.findall(POSSESSIVE.sub("", text.lower())))


def word_grams(text: str, longest: int = 6) -> set[str]:
    """The n-grams of up to `longest` words of `text` in the `words` normal form, never across a line break (lines are
    separate texts: a title, a paragraph)."""
    grams = set()
    for line in text.split("\n"):
        w = words(line).split()
        grams |= {" ".join(w[i : i + n]) for n in range(1, longest + 1) for i in range(len(w) - n + 1)}
    return grams
