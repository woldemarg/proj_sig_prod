"""The word forms shared by entities, chunk texts and questions (03 §3.2, §11; PL-29), ported unchanged from the
prototype's `v4_entity_bridges/mentions.py`: `entity` and `navigation` import this one copy, so that a question is
normalised by the same function as a text. Text with a Cyrillic letter takes the demonstration's Cyrillic rules as
well (03 §3.2, PL-113): one Unicode form and one apostrophe in each of its tokens, a key without quotes, and `words`
gives the lemmas of its Cyrillic words. Text without a Cyrillic letter gives the prototype's forms, byte for byte.
"""

import functools
import re
import unicodedata

import pymorphy3

EDGE_PUNCT = re.compile(r"^[\W_]+|[\W_]+$")
WORD = re.compile(r"\w+(?:[.'’-]\w+)*")
POSSESSIVE = re.compile(r"['’]s\b")
NUMBER = re.compile(r"[\d\s.,/:-]+")
ARTICLE = re.compile(r"^(?:the|a|an)\s+")
CYRILLIC = re.compile(r"[\u0400-\u0481\u048a-\u04ff]")  # the Cyrillic block's letters, not its signs and marks
QUOTES = re.compile(r'[«»„“”"]')
APOSTROPHES = str.maketrans(dict.fromkeys("’ʼ‘′`", "'"))


def tokens(text: str) -> str:
    """`text` single-spaced, each token with a Cyrillic letter in one Unicode form (NFC) and with one apostrophe."""
    return " ".join(
        unicodedata.normalize("NFC", token).translate(APOSTROPHES) if CYRILLIC.search(token) else token
        for token in text.split()
    )


def canon(text: str) -> str:
    """The canonical key of a mention under `exact`: lower case, surrounding punctuation and quotes stripped, whitespace
    collapsed (`tokens`, before the strip, so that a decomposed letter keeps its mark), a leading article dropped; in a
    key with a Cyrillic letter each quote is also a space, so that a quote between two words keeps them apart."""
    form = ARTICLE.sub("", EDGE_PUNCT.sub("", tokens(text).lower())).strip()
    return " ".join(QUOTES.sub(" ", form).split()) if CYRILLIC.search(form) else form


@functools.cache
def analyser(language: str) -> pymorphy3.MorphAnalyzer:
    """`pymorphy3`'s analyser of `uk` or `ru`, its dictionary loaded once from its installed package."""
    return pymorphy3.MorphAnalyzer(lang=language)


def dictionary(word: str) -> str:
    """The dictionary of a Cyrillic word: Ukrainian for і, ї, є or ґ, Russian for ы, э, ъ or ё, else the one that
    alone knows the word, else Ukrainian."""
    letters = set(word)
    if letters & set("іїєґ"):
        return "uk"
    if letters & set("ыэъё"):
        return "ru"
    return "ru" if analyser("ru").word_is_known(word) and not analyser("uk").word_is_known(word) else "uk"


@functools.lru_cache(maxsize=1 << 16)
def lemma(word: str) -> str:
    """A lower-case Cyrillic word's lemma: the normal form of its first parse, followed until a form repeats, so the
    chain's fixed point or, when it cycles, the cycle's smallest form; a word of one letter as it is."""
    if len(word) == 1:
        return word
    chain = [word]
    while (form := str(analyser(dictionary(chain[-1])).parse(chain[-1])[0].normal_form)) not in chain:
        chain.append(form)
    return form if form == chain[-1] else min(chain[chain.index(form) :])


def lemmas(text: str) -> str:
    """`text` with each word that holds a Cyrillic letter replaced by its lemma."""
    return WORD.sub(lambda word: lemma(word[0]) if CYRILLIC.search(word[0]) else word[0], text)


def plain(text: str) -> str:
    """The words of `text` before their lemmas: lower case, possessives and the punctuation between words dropped,
    single-spaced ("Bransk, Q.V." and "bransk, q.v" both give "bransk q.v"), after `tokens`."""
    return " ".join(WORD.findall(POSSESSIVE.sub("", tokens(text).lower())))


def words(text: str) -> str:
    """The word normal form: `plain`, with Cyrillic words as their lemmas."""
    return lemmas(plain(text))


def word_grams(text: str, longest: int = 6) -> set[str]:
    """The n-grams of up to `longest` words of `text` in the `words` normal form, never across a line break (lines are
    separate texts: a title, a paragraph)."""
    grams = set()
    for line in text.split("\n"):
        w = words(line).split()
        grams |= {" ".join(w[i : i + n]) for n in range(1, longest + 1) for i in range(len(w) - n + 1)}
    return grams
