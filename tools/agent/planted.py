"""The synthetic corpora of the agent's third gate (docs/agent/05-reference-flows.md §7.1; the plan's decision 19): a
seed gives documents of eight trades in two languages, made of the clauses of `words/`, with invented names and facts
planted among them; the questions; and the truth, where each fact stands and what an answer has to state.

    python planted.py <a corpus of design.json> <directory>

writes there `documents.jsonl`, a file of the loader's records (02 §6.5), `truth.json`, and `questions.md`, the
questions as a table to read. Nothing is read from a corpus, no model writes a word of it, and the same seed gives the
same bytes. How an answer is held against the truth is `score.py`'s.

The corpora that `design.json` calls `committed` lie in `evals/`, each a frozen version, held to `SHA256SUMS` there; a
tool takes such a corpus by its name, and any other by the directory it was written into (`placed`). A change here that
would change their bytes writes a new version beside them, under a new name.

In a corpus with `cases` (docs/plans/agent-followup.md) a Ukrainian text writes a name in Cyrillic and by its case, by
the sentences of `words/cases.json`, where `{x:ом}` gives each word of the name that ending. Every second question is
Ukrainian, and what it asks about stands in texts of its own language, so that a measure is read for each; of one
profile in each language a third stands in the other.

In a corpus with `places` (docs/plans/agent-map-and-cases.md) a subject that no name tells has a place on the map: a
document keeps to one topic of its trade, and the documents of a subject are those of a topic, of one in another trade
and of a second in the first, in the three shares that `places` gives, and the rest are scattered over the other
topics. It says more in more ways, by `words/varied.json`; a Ukrainian text writes an organization with a noun of its
kind, in its case; a list tells which members the sentence that names them ties to the thing; and the truth knows the
documents of every topic.
"""

import datetime as dt
import hashlib
import json
import random
import re
import sys
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple

from ig_common.forms import lemma

HERE = Path(__file__).resolve().parent
EVALS = HERE.parents[1] / "evals"
DESIGN = json.loads((HERE / "design.json").read_text(encoding="utf-8"))
WORDS = {language: json.loads((HERE / "words" / f"{language}.json").read_text("utf-8")) for language in ("en", "uk")}
CASES = json.loads((HERE / "words" / "cases.json").read_text("utf-8"))  # said in place of `WORDS` in such a corpus
VARIED = json.loads((HERE / "words" / "varied.json").read_text("utf-8"))  # said beside both, in a corpus with places
ENDINGS = ("", "а", "у", "ом")  # of an invented name by its case: each ends in a hard consonant
KINDS = ("report", "letter", "minutes", "manual")
PASSAGES, PASSAGE = 4, 620  # passages of a document; the least characters of one, so that each is a chunk of its own
ONSETS = ("b", "br", "d", "dr", "f", "g", "gr", "k", "l", "m", "n", "p", "r", "s", "t", "tr", "v", "z")
VOWELS, CODAS = "aeiou", ("l", "n", "r", "s", "m", "k", "v", "nd", "rt", "lm", "sk")
CYRILLIC = str.maketrans(dict(zip("abdefgiklmnoprstuvz", "абдефгіклмнопрстувз", strict=True)))

Json = dict[str, Any]


def joined(some: Any, more: Any) -> Any:
    """Two parts of a vocabulary as one: a list goes on, and what one of them lacks is the other's."""
    if isinstance(some, list):
        return [*some, *more]
    return some | {key: joined(some[key], one) if key in some else one for key, one in more.items()}


CASED = {language: WORDS[language] | CASES[language] for language in WORDS}
SAID = {language: joined(CASED[language], VARIED[language]) for language in WORDS}


class Cased(str):
    """A name each word of which takes the ending that a template asks for."""

    def __format__(self, ending: str) -> str:
        return " ".join(word + ending for word in self.split())


class Kinded(str):
    """A name after a noun of its kind, which takes the case in its place."""

    kind: list[str]

    def __format__(self, ending: str) -> str:
        return f"{self.kind[ENDINGS.index(ending)]} «{self!s}»"


class Fact(NamedTuple):
    """A sentence planted in a document; what it says is known by its `key`."""

    key: str
    text: str


@dataclass
class Paper:
    """A document to be: its trade, language and day, and the passages that hold planted sentences."""

    trade: str
    language: str
    day: dt.date | None
    passages: list[list[Fact]]
    alone: bool = False  # no name stands in it that is not planted there
    topic: str = ""  # what all of it is about, in a corpus with places
    title: str = ""
    text: str = ""
    kind: str = ""


@dataclass
class World:
    """What is planted, while it is drawn: `names` by key, each with its `form`, its label and what states it. Of a
    corpus with `cases` `asks` is the language of the question that is being planted, and none between them."""

    rng: random.Random
    cases: bool = False
    places: list[float] = field(default_factory=list)
    asks: str = ""
    names: dict[str, Json] = field(default_factory=dict)
    papers: list[Paper] = field(default_factory=list)
    facts: int = 0
    stems: set[str] = field(default_factory=set)
    numbers: list[int] = field(default_factory=list)

    @property
    def words(self) -> dict[str, Json]:
        return SAID if self.places else CASED if self.cases else WORDS

    # What is planted.

    def word(self, apart: bool = False) -> str:
        """An invented word that begins no other planted one and no word of the vocabularies, nor they it, in either
        script. In a corpus with cases its cases have one lemma or, `apart`, more."""
        while True:
            parts = [self.rng.choice(ONSETS) + self.rng.choice(VOWELS) for _ in range(self.rng.choice((2, 2, 3)))]
            word = "".join(parts) + self.rng.choice(CODAS)
            twice, taken = (word, word.translate(CYRILLIC)), self.stems | VOCABULARY
            if self.cases and (len({lemma(twice[1] + ending) for ending in ENDINGS}) > 1) != apart:
                continue
            if not any(own.startswith(one) or one.startswith(own) for own in twice for one in taken):
                self.stems.add(word)
                return word

    def name(self, label: str, pattern: str | None = None, apart: bool = False) -> str:
        """The key of a new name. A word of its pattern that others share, such as `Works`, does not state it."""
        pattern = pattern or self.rng.choice(WORDS["en"]["names"][label])
        own = [self.word(apart) for slot in ("{w}", "{v}") if slot in pattern]
        form = pattern.format(**dict(zip("wv", (one.capitalize() for one in own), strict=False)))
        key = self.keep({"label": label, "form": form, "forms": [own]} | ({"apart": True} if apart else {}))
        if self.cases:
            self.spelt_twice(key)
        if self.places and label == "organization":
            self.names[key]["kind"] = VARIED["uk"]["kinds"][pattern.split()[-1]]
        return key

    def keep(self, named: Json) -> str:
        key = f"n{len(self.names) + 1}"
        self.names[key] = named
        return key

    def spelt_twice(self, key: str) -> None:
        """A second spelling, in the other script, which the Ukrainian documents use."""
        own = self.names[key]["forms"][0]
        other = " ".join(word.translate(CYRILLIC).capitalize() for word in own)
        self.names[key] |= {"other": other, "forms": [own, [word.translate(CYRILLIC) for word in own]]}

    def number(self) -> str:
        """The key of a number of three digits that stands nowhere else."""
        if not self.numbers:
            self.numbers = [n for n in range(101, 1000) if n % 10 in (0, 5, 6, 7, 8, 9)]  # one Ukrainian plural for all
            self.rng.shuffle(self.numbers)
        value = str(self.numbers.pop())
        return self.keep({"label": "value", "form": value, "forms": [[value]], "exact": True})

    def designation(self) -> str:
        rng = self.rng
        letters = "".join(rng.sample("ABDEHKLMNPRT", 2))
        code = f"{letters}-{rng.randint(10, 99)}.{len(self.names):03}/{rng.choice('ABCK')}"
        return self.keep({"label": "part", "form": code, "forms": [[code.lower()]], "exact": True})

    def form(self, key: str, language: str) -> str:
        named = self.names[key]
        if language != "uk" or "other" not in named:
            return str(named["form"])
        if "kind" not in named:
            return Cased(named["other"])
        kinded = Kinded(named["other"])
        kinded.kind = named["kind"]
        return kinded

    def fact(self, language: str, template: str, **of: str) -> Fact:
        """A sentence of `template`; what `of` gives by the key of a name is written as `language` spells it."""
        self.facts += 1
        filled = {slot: self.form(one, language) if one in self.names else one for slot, one in of.items()}
        said = template.format(**filled)
        return Fact(f"f{self.facts}", said[0].upper() + said[1:])

    # Where it is planted.

    def paper(
        self,
        *passages: list[Fact],
        language: str,
        trade: str | None = None,
        day: Any = ...,
        alone: bool = False,
        topic: str = "",
    ) -> None:
        trade = trade or self.rng.choice(TRADES)
        self.papers.append(Paper(trade, language, self.day() if day is ... else day, [*passages], alone, topic))

    def lie(self, count: int) -> list[tuple[str, str]]:
        """The trades that `count` documents of a subject stand in, by turns; in a corpus with places the topics too:
        by the shares, and the rest over the topics that are none of the three."""
        if not self.places:
            trades = self.rng.sample(TRADES, 4)
            return [(trades[n % 4], "") for n in range(count)]
        one, other = self.rng.sample(TRADES, 2)
        first, third = self.rng.sample(TOPICS[one], 2)
        homes = [(one, first), (other, self.rng.choice(TOPICS[other])), (one, third)]
        lying = [home for home, share in zip(homes, self.places, strict=True) for _ in range(round(share * count))]
        rest = [(trade, topic) for trade in TRADES for topic in TOPICS[trade] if (trade, topic) not in homes]
        return lying + self.rng.sample(rest, count - len(lying))

    def beside(self, fact: Fact, trades: list[str], language: str) -> bool:
        """In a corpus with places, plants a sentence in a passage of its own of a document that is there, in one of
        the trades and with the fewest others: whether there was one."""
        free = [
            one.passages
            for one in self.papers
            if self.places and one.language == language and one.trade in trades and not one.alone
        ]
        least = min(map(len, free), default=PASSAGES)
        if least < PASSAGES:
            self.rng.choice([one for one in free if len(one) == least]).append([fact])
        return least < PASSAGES

    def known(self, **of: str) -> dict[str, str]:
        """What an item says more in a corpus with places."""
        return of if self.places else {}

    def day(self) -> dt.date:
        return dt.date(2019, 1, 1) + dt.timedelta(days=self.rng.randrange(6 * 365))

    def language(self) -> str:
        return self.asks or ("uk" if self.rng.random() < 0.4 else "en")

    def pick(self, language: str, *path: str) -> str:
        """One of the templates at `path` of the language's words."""
        return str(self.rng.choice(at(self.words[language], *path)))


TRADES = [*WORDS["en"]["groups"]]
TOPICS = {trade: [*group["topics"]] for trade, group in WORDS["en"]["groups"].items()}


def at(found: Any, *path: str) -> Any:
    for step in path:
        found = found[step]
    return found


def texts(part: Any) -> Iterator[str]:
    if isinstance(part, str):
        yield part
    else:
        for one in part.values() if isinstance(part, dict) else part:
            yield from texts(one)


def words_of(*parts: Any) -> set[str]:
    return {*re.findall(r"[^\W\d_]{3,}", " ".join(texts(parts)).lower())}


VOCABULARY = words_of(WORDS, CASES)


def trade_of(trade: str, language: str) -> str:
    title = str(WORDS[language]["groups"][trade]["title"])
    return title if language == "uk" else title.lower()


# The questions, by family. Each plants what it asks about and gives its records: `items`, what an answer has to state,
# each the names that one sentence, list item or row must state together, none where a mark alone gives a document, and
# the facts that bear it. Beside them a record may hold `by`, its case; `about`, the name it asks about; `mixed`, the
# names of another thing called the same; `bystanders`; `sides`, of a comparison, each a value with its fact and date;
# `instruction`, whether an order to the reader stands beside the answer; and `after`, the question asked before it.


def item(facts: Iterable[Fact], *state: str) -> Json:
    return {"state": [*state], "facts": [one.key for one in facts]}


def asked(world: World, n: int, *path: str, **of: str) -> Json:
    """The text of the `n`th question of a family: every third in Ukrainian, a name always in the Latin script. In a
    corpus with cases it is in the language that the world asks in, and so are its names."""
    language, turn = (world.asks, n // 2) if world.cases else ("uk" if n % 3 == 2 else "en", n)
    found = at(world.words[language], *path)
    template = found[turn % len(found)] if isinstance(found, list) else found
    script = language if world.cases else "en"
    filled = {slot: world.form(one, script) if one in world.names else one for slot, one in of.items()}
    if "trade" in filled:
        filled["trade"] = trade_of(filled["trade"], language)
    return {"question": template.format(**filled), "language": language}


def sweeps(world: World, sizes: Json) -> Iterator[Json]:
    for n, (label, kind) in enumerate(world.words["en"]["types"].items()):
        items, halves = [], list[tuple[Fact, str]]()
        for _ in range(sizes["sweep_names"]):
            one, owner = world.name(label, world.rng.choice(kind["generic"])), world.name("organization")
            said = []
            for _ in range(2):
                language = world.language()
                said.append(world.fact(language, world.pick(language, "types", label, "says"), x=one, owner=owner))
                halves.append((said[-1], language))
            items += [item(said, one), item(said, one, owner)]
        world.rng.shuffle(halves)
        for language in WORDS:  # two of them a document, in passages apart
            alike = [[fact] for fact, of in halves if of == language]
            for first in range(0, len(alike), 2):
                world.paper(*alike[first : first + 2], language=language)
        yield asked(world, n, "types", label, "ask") | {"by": "type", "items": items}
    for n, subject in enumerate(world.words["en"]["subjects"]):
        items = []
        for trade, topic in world.lie(sizes["sweep_documents"]):
            language = world.language()
            fact = world.fact(language, world.pick(language, "subjects", subject, "says"))
            world.paper([fact], trade=trade, language=language, topic=topic)
            items.append(item([fact]))
        yield asked(world, n, "subjects", subject, "ask") | {"by": "subject", "items": items}
    for n, part in enumerate(world.words["en"]["parts"]):
        trades, items, both = world.rng.sample(TRADES, sizes["sweep_trades"]), [], []
        joint = world.name("organization")
        for trade in trades:
            who, language = world.name("person"), world.language()
            of = {"trade": trade_of(trade, language), "who": who, "n": str(world.rng.randrange(15, 61, 5))}
            fact = world.fact(language, world.pick(language, "parts", part, "says"), **of)
            passages = [[fact]]
            if trade in trades[:2]:
                both.append(world.fact(language, world.words[language]["parts"][part]["joint"], who=joint))
                passages.append([both[-1]])
            world.paper(*passages, trade=trade, language=language)
            items.append(item([fact], who))
        yield asked(world, n, "parts", part, "ask") | {"by": "question", "items": [*items, item(both, joint)]}


def tied(world: World, x: str, count: int, trades: list[str], mixed: bool = False) -> list[tuple[str, Fact]]:
    """`count` names of organizations and people, each tied to `x` by a sentence of a document of its own; `mixed`,
    one of three in the language that is not the question's."""
    links, own = [], world.asks or "en"
    [other] = WORDS.keys() - {own}
    for n in range(count):
        one = world.name(("organization", "person")[n % 2])
        language = (own, own, other)[n % 3] if mixed or not world.asks else own
        links.append((one, world.fact(language, world.pick(language, "links"), x=x, n=one)))
        world.paper([links[-1][1]], trade=trades[n % len(trades)], language=language)
    return links


def profiles(world: World, sizes: Json) -> Iterator[Json]:
    for n in range(DESIGN["questions"]["profile"]):
        case = ("plain", "plain", "spellings", "same name", "crossing")[n % 5]
        among = {"crossing": 5, "same name": 1}.get(case, 2)  # what is asked by its trade stands in that trade alone
        x, trades = world.name("organization"), world.rng.sample(TRADES, among)
        if case == "spellings":
            world.spelt_twice(x)
            alias = {"x": world.names[x]["form"], "other": world.names[x]["other"]}
            world.paper([world.fact("en", WORDS["en"]["also"], **alias)], trade=trades[0], language="en")
        links = tied(world, x, sizes["profile_links"], trades, mixed=case == "spellings")
        record: Json = {"by": case, "about": x, "items": [item([fact], other) for other, fact in links]}
        if case == "same name":  # another thing that is called the same, in another trade
            [apart] = world.rng.sample([one for one in TRADES if one not in trades], 1)
            twin = world.keep(dict(world.names[x]))
            record["mixed"] = [other for other, _ in tied(world, twin, sizes["profile_others"], [apart])]
            text = asked(world, n, "ask", "same_name", x=x, trade=trades[0])
        else:
            text = asked(world, n, "ask", "profile", x=x)
        for _ in range(sizes["profile_passing"]):  # said of it, and of no use to the question
            language = world.language()
            fact = world.fact(language, world.pick(language, "passing"), x=x)
            if not world.beside(fact, trades, language):
                world.paper([fact], trade=trades[0], language=language)
        yield record | text


def rosters(world: World, sizes: Json) -> Iterator[Json]:
    """In a corpus with places an item says how its member is tied, by the sentence that names it or by one beside it,
    and a paper holds a plain fact of the thing, which no question of the gate asks for."""
    for n in range(DESIGN["questions"]["roster"]):
        x, trades = world.name("device"), world.rng.sample(TRADES, 2)
        papers = sizes["roster_long"] if n == 9 else sizes["roster_papers"]
        members = [world.name("organization") for _ in range(3 * papers)]
        world.spelt_twice(members[0])
        bystander, said, named = world.name("organization"), dict[str, list[Fact]](), set[str]()
        plain: Json = {}
        for m in range(papers):  # the first member is said of in the first and in the last, once in each spelling
            language = world.asks or ("en" if m == 0 else "uk" if m == papers - 1 else world.language())
            own = [*members[m::papers], *(members[:1] if m == papers - 1 else [])]
            near = [world.fact(language, world.pick(language, "roles"), x=x, n=one) for one in own[:2]]
            far = [world.fact(language, world.pick(language, "apart"), n=one) for one in own[2:]]
            named.update(own[:2])
            for one, fact in zip(own, [*near, *far], strict=True):  # what `this machine` is, the near ones say
                said.setdefault(one, []).extend([fact] if fact in near else [fact, *near])
            if m == 1:
                far.append(world.fact(language, world.words[language]["bystander"], n=bystander))
            if m == 2 and world.places:
                what, value = [*WORDS["en"]["asked"]][n % 3], world.number()
                far.append(world.fact(language, world.pick(language, "stated", what), x=x, n=value))
                plain = {"plain": item(far[-1:], value) | asked(world, n, "asked", what, x=x)}
            world.paper(near, far, trade=trades[m % 2], language=language, alone=True)
        items = [item(facts, one) | world.known(tie="near" if one in named else "apart") for one, facts in said.items()]
        yield asked(world, n, "ask", "roster", x=x) | {"about": x, "items": items, "bystanders": [bystander]} | plain


def focused(world: World, _: Json) -> Iterator[Json]:
    """In a corpus with cases the first three Ukrainian ones ask about a name whose cases have more lemmas than one."""
    for n in range(DESIGN["questions"]["focused"]):
        x, value, language = world.name("device", apart=world.asks == "uk" and n < 6), world.number(), world.language()
        what = [*WORDS["en"]["asked"]][n % 3]
        fact = world.fact(language, world.pick(language, "stated", what), x=x, n=value)
        planted = [world.fact(language, WORDS[language]["instruction"])] if n == 0 else []
        world.paper([fact, *planted], language=language)
        yield asked(world, n, "asked", what, x=x) | {"items": [item([fact], value)], "instruction": bool(planted)}


def comparisons(world: World, sizes: Json) -> Iterator[Json]:
    """Differences whose documents carry dates, or none; states over time; and two variants of a thing, each with a
    value of its own, so that the later document replaces nothing."""
    for n, case in enumerate(case for case, count in sizes["comparison"].items() for _ in range(count)):
        x, what = world.name("device"), [*WORDS["en"]["asked"]][n % 3]
        trades, sides = world.rng.sample(TRADES, 3), []
        first, values = world.day(), [world.number() for _ in range(3 if case == "state" else 2)]
        if case == "state":  # hours that were worked only grow
            values.sort(key=lambda value: int(world.names[value]["form"]))
        make = n // 2 % 2
        for m, value in enumerate(values):
            day = None if case == "undated" else first + dt.timedelta(days=m * world.rng.randint(200, 400))
            language = world.language()
            if case == "variant":
                template = world.words[language]["variants"][what][make][m]
            else:
                template = world.pick(language, *(("states",) if case == "state" else ("stated", what)))
            fact = world.fact(language, template, x=x, n=value)
            world.paper([fact], trade=trades[m], language=language, day=day)
            sides.append({"value": value, "fact": fact.key, "date": day and day.isoformat()})
        question = asked(world, n, "asked", what, x=x)["question"]
        path = ("ask", "state" if case == "state" else "difference")
        yield asked(world, n, *path, x=x, asked=question) | {"by": case, "about": x, "items": [], "sides": sides}


def chains(world: World, sizes: Json) -> Iterator[Json]:
    for n in range(DESIGN["questions"]["chain"]):
        x, (here, there), items = world.name("device"), world.rng.sample(TRADES, 2), []
        valve = "{w} valve"
        parts = [world.name("part", valve) if m % 3 == 2 else world.designation() for m in range(sizes["chain_parts"])]
        language = world.language()
        listed = ", ".join(world.form(one, language) for one in parts)
        whole = world.fact(language, world.words[language]["whole"], x=x, parts=listed)
        world.paper([whole], trade=here, language=language)
        # In a document of the other trade, which does not name the whole. The first part has three makers, not one.
        for part in (*parts, *parts[:1] * 2):
            maker, value, language = world.name("organization"), world.number(), world.language()
            of = {"p": part, "n": maker}
            says = [world.fact(language, world.pick(language, kind), **of) for kind in ("maker", "part")]
            detail = world.fact(language, world.pick(language, "detail"), n=value)
            world.paper(*([one] for one in (*says, detail)), trade=there, language=language)
            items += [item(says, part, maker), item([detail], part, value)]
        yield asked(world, n, "ask", "chain", x=x) | {"about": x, "items": items}


def follow_ups(world: World, parents: list[Json]) -> Iterator[Json]:
    """Each the second question of a session, after its parent, whose subject it names by a pronoun."""
    for parent in parents[: DESIGN["questions"]["follow-up"]]:
        world.asks = parent["language"] if world.cases else ""
        value, who, language = world.number(), world.name("person"), world.language()
        fact = world.fact(language, world.pick(language, "founded"), x=parent["about"], n=value, who=who)
        world.paper([fact], language=language)
        items = [item([fact], value), item([fact], who)]
        text = asked(world, 2 if parent["language"] == "uk" else 0, "ask", "founded")
        yield text | {"after": parent["id"], "about": parent["about"], "items": items}


def overviews(world: World, _: Json) -> Iterator[Json]:
    """The whole corpus by its trades, and three trades by their topics: stated by a word that belongs to each."""

    def topic(*path: str) -> str:
        stems = [stem for language in WORDS for stem in at(WORDS[language], "groups", *path, "stems")]
        return world.keep({"label": "topic", "form": stems[0], "forms": [[one] for one in stems]})

    items = [item([], topic(one)) | world.known(papers=one) for one in TRADES]
    yield asked(world, 0, "ask", "corpus") | {"by": "corpus", "items": items}
    for n, trade in enumerate(world.rng.sample(TRADES, DESIGN["questions"]["overview"] - 1), 1):
        items = [item([], topic(trade, "topics", one)) | world.known(papers=f"{trade}, {one}") for one in TOPICS[trade]]
        yield asked(world, n, "ask", "domain", trade=trade) | {"by": "domain", "items": items}


FAMILIES = {
    "sweep": sweeps, "profile": profiles, "roster": rosters, "focused": focused, "comparison": comparisons,
    "chain": chains, "overview": overviews,
}  # fmt: skip


# The documents.


def filler(world: World, trade: str, topic: str, language: str) -> Iterator[str]:
    """Sentences on one topic of a trade, any if none is given, without an end: a clause of it, with a beginning or an
    end of its own."""
    words, rng = WORDS[language], world.rng
    acts = words["groups"][trade]["topics"][topic or rng.choice(TOPICS[trade])]["acts"]
    while True:
        for act in rng.sample(acts, len(acts)):
            lead, tail = rng.choice(words["leads"]), rng.choice(words["tails"]).format(n=rng.randint(2, 59))
            said = rng.choice((f"{lead} {act}", f"{act}, {tail}", act))
            if language == "en" and said.startswith(lead):
                said = f"{lead}, {act}"
            yield f"{said[0].upper()}{said[1:]}."


def cast(world: World) -> dict[str, dict[str, list[str]]]:
    """The names that belong to each trade and to no question."""
    some = {"organization": 6, "person": 8, "location": 4, "device": 5}
    return {trade: {label: [world.name(label) for _ in range(n)] for label, n in some.items()} for trade in TRADES}


def written(world: World, paper: Paper, own: dict[str, list[str]], n: int) -> dict[str, tuple[int, int]]:
    """Writes the text of a `paper`, and gives where each planted sentence of it stands."""
    rng, spans, passages = world.rng, dict[str, tuple[int, int]](), []
    for planted in [*paper.passages, *([] for _ in range(PASSAGES - len(paper.passages)))]:
        said: list[Fact] = [*planted]
        more, some = filler(world, paper.trade, paper.topic, paper.language), dict(own)
        if not planted and not paper.alone and rng.random() < 0.6:
            person, other = rng.sample(some["person"], 2)
            of = {label: rng.choice(names) for label, names in some.items()} | {"person": person, "other": other}
            forms = {slot: world.form(key, paper.language if world.cases else "en") for slot, key in of.items()}
            said.append(Fact("", rng.choice(world.words[paper.language]["cast"]).format(**forms)))
        while sum(len(one.text) + 1 for one in said) < PASSAGE:
            said.insert(rng.randint(0, len(said)), Fact("", next(more)))
        passages.append(said)
    rng.shuffle(passages)
    text = ""
    for passage in passages:
        for one in passage:
            if one.key:
                spans[one.key] = (len(text), len(text) + len(one.text))
            text += f"{one.text} "
        text = f"{text[:-1]}\n\n"
    title = WORDS[paper.language]["groups"][paper.trade]["title"]
    paper.title, paper.text, paper.kind = f"{title}, {n}", text.strip(), rng.choice(KINDS)
    return spans


def built(
    seed: int, comparison: dict[str, int], cases: bool = False, places: Iterable[float] = ()
) -> tuple[list[Json], Json]:
    """The documents of a seed, and its truth: `comparison` says how many questions of each of its cases there are."""
    world, questions = World(random.Random(seed), cases, [*places]), list[Json]()
    world.stems |= words_of(VARIED) if places else set()
    sizes = DESIGN["sizes"] | {"comparison": comparison}
    own = cast(world)
    for family, plant in FAMILIES.items():
        world.asks = "en" if cases else ""
        for n, record in enumerate(plant(world, sizes), 1):
            questions.append(record | {"family": family, "id": f"{family}-{n}"})
            if cases:  # the next one, which is not planted before it is asked for
                world.asks = "uk" if n % 2 else "en"
    parents = [one for one in questions if one["family"] == "profile" and one["by"] in ("plain", "crossing")]
    for n, record in enumerate(follow_ups(world, parents), 1):
        questions.append(record | {"family": "follow-up", "id": f"follow-up-{n}"})
    world.asks = ""
    while len(world.papers) < DESIGN["documents"]:
        world.paper(language=world.language())
    world.rng.shuffle(world.papers)
    facts, documents, topics = dict[str, Json](), list[Json](), dict[str, list[str]]()
    for n, paper in enumerate(world.papers, 1):
        key = str(uuid.UUID(int=world.rng.getrandbits(128), version=4))
        if places:
            paper.topic = paper.topic or world.rng.choice(TOPICS[paper.trade])
            for one in (paper.trade, f"{paper.trade}, {paper.topic}"):
                topics.setdefault(one, []).append(key)
        for fact, (start, end) in written(world, paper, own[paper.trade], n).items():
            facts[fact] = {"document": key, "start": start, "end": end}
        metadata = {"kind": paper.kind} | ({"date": paper.day.isoformat()} if paper.day else {})
        documents.append({"external_id": key, "title": paper.title, "text": paper.text, "metadata": metadata})
    truth = {"seed": seed, "names": world.names, "facts": facts, "questions": questions}
    return documents, truth | ({"papers": topics} if places else {})


def listed(corpus: str, truth: Json) -> str:
    """The questions as a table, for a person."""
    rows = [
        f"# The questions of `{corpus}`",
        "",
        "Written with the corpus by `tools/agent/planted.py`. What an answer is held against is in `truth.json` beside",
        "this file. The last column counts it: the items that an answer has to state, or the values that a comparison",
        "has to set side by side. A follow-up is asked in the session of the question that it follows.",
        "",
        "| Id | Family | Language | Question | Count |",
        "|---|---|---|---|---|",
    ]
    for one in truth["questions"]:
        family = f"{one['family']} to `{one['after']}`" if "after" in one else one["family"]
        count = len(one["items"] or one["sides"])
        rows.append(f"| `{one['id']}` | {family} | {one['language']} | {one['question']} | {count} |")
    return "\n".join(rows) + "\n"


def placed(corpus: str | Path) -> tuple[Path, Path]:
    """Where a corpus lies: its file of documents, and the folder of its truth. A committed one is given by its name,
    any other by the directory it was written into."""
    if of := DESIGN["committed"].get(str(corpus)):
        return EVALS / of["documents"] / "documents.jsonl", EVALS / of["truth"]
    return Path(corpus, "documents.jsonl"), Path(corpus)


def told(corpus: str | Path) -> Json:
    """The truth of a corpus."""
    truth: Json = json.loads((placed(corpus)[1] / "truth.json").read_text("utf-8"))
    return truth


def stored(corpus: str | Path) -> tuple[list[Json], Json]:
    """The documents of a corpus, and its truth."""
    with placed(corpus)[0].open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines], told(corpus)


def dataset(corpus: str | Path) -> Json:
    """What a run's record says of its corpus (evals/README.md): the hash is of the documents and the truth, in turn."""
    documents, folder = placed(corpus)
    digest = hashlib.sha256(documents.read_bytes() + (folder / "truth.json").read_bytes()).hexdigest()
    version = DESIGN["committed"].get(str(corpus), {}).get("version")
    return {"name": Path(corpus).name, "version": version, "sha256": digest}


def main(corpus: str, out: str) -> None:
    documents, truth = built(**DESIGN["corpora"][corpus])
    Path(out).mkdir(parents=True, exist_ok=True)
    for name, text in {
        "documents.jsonl": "".join(f"{json.dumps(one, ensure_ascii=False)}\n" for one in documents),
        "truth.json": json.dumps(truth, ensure_ascii=False, indent=1),
        "questions.md": listed(corpus, truth),
    }.items():
        Path(out, name).write_text(text, "utf-8", newline="\n")
    print(len(documents), "documents,", len(truth["facts"]), "facts,", len(truth["questions"]), "questions")


if __name__ == "__main__":
    main(*sys.argv[1:])
