"""The preview of a passage (07 §7.3): of a chunk's text the part that holds most of what the chunk was asked by, which
is the words of a question, the items of a scope's `text` clauses and the names of the entities it mentions.

A passage is read token by token, a token being what stands between spaces, and is cut between two of them. The words of
a token are those the names are matched by (`ig_common.forms.plain`), so a letter written as two characters does not
part a word from its form, nor does another apostrophe; and a compound of letters is met by its parts too, as in the
index. What the index parts otherwise is not: `AB 14.5`, which it finds by `AB-14`, is not met here by that.

A preview only shows: what is found, counted and ranked is decided elsewhere. So a Cyrillic word may be met here by its
beginning too, which reaches the forms of a name that no dictionary holds and joins some words that are not akin.
"""

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Mapping

from ig_common.forms import APOSTROPHES, CYRILLIC, EDGE_PUNCT, lemma, plain, tokens
from ig_common.http import Conn
from ig_common.scope import Not, Scope, Text

from ig_navigation.scope import Compiled, leaves

LENGTH, CUT = 200, "…"  # characters of a preview; what stands at an end that was cut
ROOM = LENGTH - 2 * len(CUT)
SHARED, ENDING = 5, 4  # letters that two forms of a word begin with alike, at least; what each may end with, at most
TOLD = (" (", " )")  # no words: where what a passage was found by, told in other words, begins and ends
SHORT = 4  # letters of a word that names nothing where the text that asks has a longer one, at most

NAMES = """
SELECT entity_id, canonical_form AS name FROM entity_api.entities_v1
WHERE corpus_id = %(corpus)s AND entity_id = ANY(%(entities)s::bigint[])
"""


def items(scope: Scope) -> list[str]:
    """The items of a scope's `text` clauses, but for one under `not`: a result from outside the scope may hold it."""
    return [
        item
        for clause in scope.all
        if not isinstance(clause, Not)
        for leaf in leaves(clause)
        if isinstance(leaf, Text)
        for item in leaf.text
    ]


def words(text: str) -> list[str]:
    """The words of a text, and the parts of each that is a compound of letters."""
    whole = plain(text.translate(APOSTROPHES)).split()
    return whole + [part for word in whole if "-" in word and not re.search(r"\d", word) for part in word.split("-")]


def beginning(text: str) -> str:
    """A token, or an item of a `text` clause, as the one is read for a word that begins with the other."""
    return tokens(text.translate(APOSTROPHES)).lower()


class Asked:
    """What passages were asked by: `texts`, whose words may be met in another form, and `items` of `text` clauses, each
    met by a word that begins with it."""

    def __init__(self, texts: Iterable[str], items: Iterable[str] = ()) -> None:
        asked = [words(text) for text in texts]
        self.words = {word: lemma(word) if CYRILLIC.search(word) else word for of in asked for word in of}
        self.forms = {*self.words.values()}
        self.akin: dict[str, list[str]] = {}  # the Cyrillic words by the letters that another form begins with
        for word in self.words:
            if CYRILLIC.search(word) and word[:SHARED].isalpha():
                self.akin.setdefault(word[:SHARED], []).append(word)
        self.items = {item: re.compile(rf"(?<!\w){re.escape(EDGE_PUNCT.sub('', beginning(item)))}") for item in items}
        self.chief = {*self.items}  # what most likely names something: not a `when`, nor a `with`
        for of in asked:
            named = [word for word in of if len(word) > SHORT or not word.isalpha()]
            self.chief |= {self.words[word] for word in named or of}

    def __bool__(self) -> bool:
        return bool(self.words or self.items)

    def met(self, token: str) -> set[str]:
        """What of it a token of a passage holds, each word by its lemma."""
        said = beginning(token)
        found = {item for item, begins in self.items.items() if begins.search(said)}
        for word in words(token):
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
    end = len(text) if start + ROOM >= len(text) else max([ends, *(at for _, at in spans if at <= start + ROOM)])
    return f"{CUT if start else ''}{text[start:end]}{CUT if end < len(text) else ''}"


def previews[K](
    texts: Mapping[K, str],
    asked: Asked,
    own: Mapping[K, Asked] | None = None,
    told: Mapping[K, tuple[int, int]] | None = None,
) -> dict[K, str]:
    """The preview of each of the passages `texts` that were listed together, asked by `asked` and each by its `own`
    besides. A passage that holds a chief word of what was asked is searched for those alone: the others are the rare
    ones where a name found the passages, and one would choose the place over the name. A word met in few places weighs
    more than one met in many; of equal places the first is shown, and of a passage that holds nothing asked the
    beginning. What a passage was found by where it is `told` in other words, from one character to another, weighs as
    much as a word that it alone holds."""
    own, told = own or {}, told or {}
    if not asked and not own and not told:
        return {key: text[:LENGTH] for key, text in texts.items()}
    known: dict[str, set[str]] = {}
    spans = {key: [match.span() for match in re.finditer(r"\S+", text)] for key, text in texts.items()}
    held: dict[K, list[tuple[int, set[str]]]] = {}
    for key, text in texts.items():
        also, held[key], (begins, ends) = own.get(key), [], told.get(key, (-1, -1))
        for n, (start, end) in enumerate(spans[key]):
            token = text[start:end]
            if token not in known:
                known[token] = asked.met(token)
            ours = {mark for mark, at in zip(TOLD, (begins + 1, ends), strict=True) if start < at <= end}
            if found := known[token] | (also.met(token) if also else set()) | ours:
                held[key].append((n, found))
    often = {**Counter(word for of in held.values() for _, found in of for word in found)}
    often |= dict.fromkeys(TOLD, 4)  # the two together as a word that one passage holds, so that both are shown

    def preview(key: K) -> str:
        text, at = texts[key], spans[key]
        if not held[key] or len(text) <= LENGTH:
            return text[:LENGTH]
        chief = asked.chief | {*TOLD} | (own[key].chief if key in own else set())
        places = [(n, found & chief) for n, found in held[key] if found & chief] or held[key]
        ends = [at[n][1] for n, _ in places]
        best, place = 0.0, (0, 0)
        for m, (first, _) in enumerate(places):
            within = places[m : max(m + 1, bisect_right(ends, at[first][0] + ROOM))]
            weight = sum(often[word] ** -0.5 for word in {word for _, found in within for word in found})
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
    told: Mapping[K, tuple[int, int]] | None = None,
) -> dict[K, str]:
    """The previews of the passages that a `question`, or a `scope` as it was `compiled`, listed; one that came `via`
    entities is asked by their names too, and one that was found by a window by where it is `told`."""
    bridges = via or {}
    mentioned = [int(key) for key in compiled.named.get("entity", [])] if compiled else []
    entities = [*{*mentioned, *(one for of in bridges.values() for one in of)}]
    names = {row["entity_id"]: row["name"] for row in conn.execute(NAMES, {"corpus": corpus, "entities": entities})}
    asked = Asked([question, *(names[one] for one in mentioned)], items(scope) if scope else ())
    return previews(texts, asked, {key: Asked(names[one] for one in of) for key, of in bridges.items()}, told)
