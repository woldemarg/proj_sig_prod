"""The preview of a passage (07 §7.3): of a chunk's text the part that holds most of what the chunk was asked by, which
is the words of a question, the items of a scope's `text` clauses and the names of the entities it mentions.

A passage is read token by token, a token being what stands between spaces, and is cut between two of them. The words of
a token are those the names are matched by (`ig_common.forms.plain`), so a letter written as two characters, or another
apostrophe, does not part a word from its form.

A preview only shows: what is found, counted and ranked is decided elsewhere. So a Cyrillic word may be met here by its
beginning too, which reaches the forms of a name that no dictionary holds and joins some words that are not akin.
"""

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping
from functools import cached_property
from itertools import chain

from ig_common.forms import CYRILLIC, lemma, plain, tokens
from ig_common.http import Conn
from ig_common.scope import Scope, Text

from ig_navigation.scope import Compiled, leaves

LENGTH, CUT = 200, "…"  # characters of a preview; what stands at an end that was cut
ROOM = LENGTH - 2 * len(CUT)
SHARED, ENDING = 5, 4  # letters that two forms of a word begin with alike, at least; what each may end with, at most

NAMES = """
SELECT entity_id, canonical_form AS name FROM entity_api.entities_v1
WHERE corpus_id = %(corpus)s AND entity_id = ANY(%(entities)s::bigint[])
"""


def begun(scope: Scope) -> list[str]:
    """The items of a scope's `text` clauses. No passage that it lists holds one that stands under `not`."""
    return [item for clause in scope.all for leaf in leaves(clause) if isinstance(leaf, Text) for item in leaf.text]


class Asked:
    """What passages were asked by: `texts`, any word of which may be met in another form, and `begun`, the items of
    `text` clauses, each met by what begins with it, as the index meets it."""

    def __init__(self, texts: Iterable[str], begun: Iterable[str] = ()) -> None:
        words = {word for text in texts for word in plain(text).split()}
        self.words = {word: lemma(word) if CYRILLIC.search(word) else word for word in words}
        self.begun = {item: re.compile(rf"(?<!\w){re.escape(tokens(item).lower())}") for item in begun}

    @cached_property
    def forms(self) -> set[str]:
        return {*self.words.values()}

    @cached_property
    def akin(self) -> dict[str, list[str]]:
        """The Cyrillic words by the letters that another form of them begins with."""
        found: dict[str, list[str]] = {}
        for word in self.words:
            if CYRILLIC.search(word) and word[:SHARED].isalpha():
                found.setdefault(word[:SHARED], []).append(word)
        return found

    def met(self, token: str) -> set[str]:
        """What of it a token of a passage holds, each word by its lemma."""
        found = {item for item, begins in self.begun.items() if begins.search(tokens(token).lower())}
        for word in plain(token).split():
            form = lemma(word) if CYRILLIC.search(word) else word
            if form in self.forms:
                found.add(form)
                continue
            for other in self.akin.get(word[:SHARED], ()):
                stem = max(len(word), len(other)) - ENDING
                if word[:stem] == other[:stem]:
                    found.add(self.words[other])
        return found


def window(text: str, spans: list[tuple[int, int]], first: int, last: int) -> str:
    """The part of `text` with the tokens `first` to `last` in its middle, cut between tokens."""
    begins, ends = spans[first][0], min(spans[last][1], spans[first][0] + ROOM)
    start = max(0, min(begins - (ROOM - (ends - begins)) // 2, len(text) - ROOM))
    start = start and next(at for at, _ in spans if at >= start)
    end = len(text) if start + ROOM >= len(text) else max(ends, *(at for _, at in spans if at <= start + ROOM))
    return f"{CUT if start else ''}{text[start:end]}{CUT if end < len(text) else ''}"


def previews[K](texts: Mapping[K, str], asked: Asked, own: Mapping[K, Asked] | None = None) -> dict[K, str]:
    """The preview of each of the passages `texts` that were listed together, asked by `asked` and each by its `own`
    besides. A word met in few of their places weighs more than one met in many, so that a common word does not choose
    the place; of equal places the first is shown, and of a passage that holds nothing asked the beginning."""
    known: dict[str, set[str]] = {}
    spans = {key: [match.span() for match in re.finditer(r"\S+", text)] for key, text in texts.items()}
    held: dict[K, list[tuple[int, set[str]]]] = {}
    for key, text in texts.items():
        also, held[key] = (own or {}).get(key), []
        for n, (start, end) in enumerate(spans[key]):
            token = text[start:end]
            if token not in known:
                known[token] = asked.met(token)
            if found := known[token] | (also.met(token) if also else set()):
                held[key].append((n, found))
    often = Counter(word for of in held.values() for _, found in of for word in found)

    def preview(key: K) -> str:
        text, at = texts[key], spans[key]
        if not held[key]:
            return text[:LENGTH]
        ends = [at[n][1] for n, _ in held[key]]
        best, place = 0.0, (0, 0)
        for m, (first, _) in enumerate(held[key]):
            within = held[key][m : max(m + 1, bisect_right(ends, at[first][0] + ROOM))]
            weight = sum(1 / often[word] for word in set[str]().union(*(found for _, found in within)))
            if weight > best:
                best, place = weight, (first, within[-1][0])
        return window(text, at, *place)

    return {key: preview(key) for key in texts}


def shown[K](
    conn: Conn,
    corpus: str,
    texts: Mapping[K, str],
    scope: Scope | None,
    compiled: Compiled | None,
    question: str = "",
    via: Mapping[K, list[int]] | None = None,
) -> dict[K, str]:
    """The previews of the passages that a `question`, or a `scope` as it was `compiled`, listed; one that came `via`
    entities is asked by their names too."""
    bridges, mentioned = via or {}, [int(key) for key in compiled.named.get("entity", [])] if compiled else []
    entities = [*{*mentioned, *chain.from_iterable(bridges.values())}]
    names = {row["entity_id"]: row["name"] for row in conn.execute(NAMES, {"corpus": corpus, "entities": entities})}
    asked = Asked([question, *(names[one] for one in mentioned)], begun(scope) if scope else ())
    return previews(texts, asked, {key: Asked(names[one] for one in of) for key, of in bridges.items()})
