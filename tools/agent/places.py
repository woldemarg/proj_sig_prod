"""Whether the map can place a question (docs/plans/agent-map-and-cases.md, S0): of what bears on it, the share that
lies in the few nodes of the map that lead for it. No model is asked.

    IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> [IG_ADMIN_DATABASE_URL=<administrator>] \\
        python places.py <set> <corpus> <folder> [<nodes>]

`<nodes>` is how many lead, five if left out. What bears on a question is told by the set:

- **a planted corpus**, by its name or its directory: the sentences that were planted for it, by the `where.json` that
  `ready.py check` left in `<folder>`. The rules read its sweeps that name no thing;
- **`lifelong`**: every current chunk of the documents of its rubrics, by the manifest in `<folder>`, the set that git
  ignores. A question over that corpus was written from the documents of some rubrics, whose codes are in
  `evals/suites/lifelong-places`; its text holds the corpus's words, so it stands in `<folder>/questions.json`, and the
  suite keeps its hash. The rules read them all.

The nodes are those that the agent's own tools give:

- **ranked**: the communities that `find_nodes` puts first for the question's words: those that hold the most of
  the best passages of a search for it;
- **passages**: the communities that hold the most of the passages nearest to the question, which a turn opens with, as
  `facet` counts them;
- **largest**: the largest communities, whatever is asked: what the other two have to beat;
- **topics**: the topics that `find_nodes` puts first;
- **oracle**: the communities that hold the most of what bears on it, taken one at a time, each by what those before it
  do not hold: a passage lies in up to three. About the best that any way of finding them could do.

Beside a share stands what the nodes hold of the whole corpus: five nodes of a small map hold much of anything. The
second table is the shape of a question by the oracle's nodes, what the first, the second and the third add and what
is outside all that lead, and what is found **without** the map: by the passages that a turn opens with and as many
found by the question's words alone. An overview has no planted passage and a comparison gives no list of what to find,
so neither is a part of it. The third has a line for each question that the rules read, in the set's order. Prints
shares, no name of the corpus's. A question that the service could not embed is not
read. It ends with 0 where both rules hold.

A planted corpus with `places` (`planted.py`) is read twice, by its sentences and by every current chunk of the papers
that hold them, as the lifelong one is, and ends with 0 where it is `accepted`. The room that is left to the map on the
build that ships (docs/plans/narrow-subjects.md, D6) is printed after it and decides no exit code: a better search finds
more without the map, for which the corpus was not frozen.
"""

import hashlib
import json
import os
import sys
import uuid
from collections.abc import Callable, Iterable
from fractions import Fraction
from pathlib import Path
from statistics import fmean, median
from typing import Any, NamedTuple

import httpx
import psycopg
from agent_gate import number, table
from ig_agent import catalogue
from ig_agent.loop import NEAREST
from ig_agent.navigation import Navigation, Reader
from planted import DESIGN, EVALS, told
from ready import CURRENT
from score import ahead

Json = dict[str, Any]
Facts = list[set[str]]  # what bears on a question, each by the references that give it
ROOM = 1_000_000  # characters of a result, so that none is cut
HALF, TWICE, CHANCE, QUARTER = 0.5, 2, 0.05, Fraction(1, 4)  # what S0 asks for, and a corpus that leaves the map room
CEILING = Fraction(1, 20)  # by which the largest nodes hold less than the best, where a way can be above them
UNNAMED = ("subject", "question")  # what a sweep goes by that names no thing
PRIMERS, WAYS = ("ranked", "passages"), ("ranked", "passages", "largest", "topics", "oracle")
SHAPE = ("first", "second", "third", "outside", "without the map")
LIFELONG = EVALS / "suites" / "lifelong-places" / "questions.json"


def nameless(asked: Json) -> bool:
    """Whether a question is a sweep that names no thing."""
    return bool(asked["family"] == "sweep" and asked["by"] in UNNAMED)


class Asked(NamedTuple):
    """A question, with what bears on it."""

    group: tuple[str, str]  # a line of the tables: its kind, and its language where its texts are of one
    judged: bool  # whether the rules read it
    text: str
    facts: Facts


class Row(NamedTuple):
    ways: dict[str, tuple[Fraction, Fraction]]  # what the nodes of each way hold of the question, and of the corpus
    first: list[Fraction]  # what the oracle's first, second and third node add of the question
    outside: Fraction  # what lies in none of the oracle's nodes
    without: Fraction  # what is found without the map


class Placed:
    """A served corpus, by the agent's tools."""

    def __init__(self, client: httpx.Client, corpus: str, most: int) -> None:
        self.navigation, self.corpus, self.reader = Navigation(client), corpus, Reader("", "", str(uuid.uuid4()))
        self.most, self.held = most, dict[str, set[str]]()

    def asked(self, name: str, **given: Any) -> Json:
        result = catalogue.run(self.navigation, name, given, self.corpus, self.reader, ROOM)
        if result.error:
            raise SystemExit(f"{name}: {result.error['message']}")
        found: Json = json.loads(result.content)
        if found.get("mode_used") == "lexical" != given.get("mode"):
            raise SystemExit(f"{name}: answered by words alone, so the question was not embedded")
        return found

    def chunks(self, node: str) -> set[str]:
        """The passages that lie in a node."""
        if node not in self.held:
            refs = set[str]()
            more: dict[str, str] | None = {}
            while more is not None:
                page = self.asked("facet", by="chunk", scope={"all": [{"in": [node]}]}, limit=100, **more)
                refs |= {one["ref"] for one in page["items"]}
                more = {"cursor": page["next_cursor"]} if page.get("next_cursor") else None
            self.held[node] = refs
        return self.held[node]

    def ranked(self, query: str, level: int) -> list[str]:
        return [one["ref"] for one in self.asked("find_nodes", query=query, level=level, limit=self.most)["nodes"]]

    def level(self, **given: str) -> list[str]:
        """The nodes of a level of the map: all of them, or none is read."""
        found = self.asked("map", **given)
        if found.get("truncated"):
            raise SystemExit("map: a level was cut; raise IG_NAVIGATION_MAX_NODES and IG_NAVIGATION_MAX_EDGES")
        return [one["ref"] for one in found["nodes"]]

    def largest(self) -> list[str]:
        under = [node for domain in self.level() for node in self.level(parent=domain)]
        return sorted(under, key=lambda node: -len(self.chunks(node)))

    def near(self, query: str, **given: str) -> set[str]:
        """The passages that a turn opens with; by the words of the question alone in `lexical` mode."""
        found = self.asked("search", query=catalogue.one_thing(query), k=NEAREST, **given)
        return {one["ref"] for one in found["results"]}

    def leading(self, refs: set[str]) -> list[str]:
        """The communities that hold the most of some passages, by the call that a turn would make."""
        scope = {"all": [{"in": sorted(refs)}]}
        found = self.asked("facet", by="community", level=1, scope=scope, order="chunks", limit=self.most)
        return [one["ref"] for one in found["items"]]

    def holding(self, facts: Facts, among: list[str]) -> dict[str, Fraction]:
        """Of some nodes, those that together hold the most of the `facts`, each with the share that it adds to those
        before it; the one that stands first where two tie."""
        found, left = dict[str, Fraction](), facts
        while len(found) < self.most:
            rests = {node: [refs for refs in left if not refs & self.chunks(node)] for node in among}
            node = min(among, key=lambda one: len(rests[one]))
            if len(rests[node]) == len(left):
                break
            found[node], left = Fraction(len(left) - len(rests[node]), len(facts)), rests[node]
        return found


def share(facts: Facts, chunks: set[str]) -> Fraction:
    """Of what bears on a question, that which one of the `chunks` gives."""
    return Fraction(sum(bool(refs & chunks) for refs in facts), len(facts))


def held(placed: Placed, facts: Facts, nodes: list[str], whole: set[str]) -> tuple[Fraction, Fraction]:
    """What some nodes hold of what bears on a question, and of the passages of the map, the `whole`."""
    chunks = set[str]().union(*map(placed.chunks, nodes))
    return share(facts, chunks), Fraction(len(chunks & whole), len(whole))


def rows(placed: Placed, questions: Iterable[Asked]) -> list[Row]:
    among = placed.largest()
    whole = set[str]().union(*map(placed.chunks, among))
    found = list[Row]()
    for one in questions:
        near, best = placed.near(one.text), placed.holding(one.facts, among)
        nodes = {
            "ranked": placed.ranked(one.text, 1),
            "passages": placed.leading(near),
            "largest": among[: placed.most],
            "topics": placed.ranked(one.text, 0),
            "oracle": [*best],
        }
        ways = {way: held(placed, one.facts, nodes[way], whole) for way in WAYS}
        first = [*best.values(), *[Fraction(0)] * 3][:3]
        without = share(one.facts, near | placed.near(one.text, mode="lexical"))
        found.append(Row(ways, first, 1 - ways["oracle"][0], without))
    return found


def times(held: tuple[Fraction, Fraction]) -> Fraction:
    """How many times what nodes hold of the corpus they hold of a question."""
    mine, all_of = held
    return mine / all_of if all_of else Fraction(0)


def places(some: list[Row], way: str) -> tuple[bool, str]:
    """Whether the nodes of a way hold, at the median, half of what bears on a question and twice what they hold of the
    corpus."""
    held = median(row.ways[way][0] for row in some)
    lift = median(times(row.ways[way]) for row in some)
    return held >= HALF and lift >= TWICE, f"{way} {float(held):.2f}, {float(lift):.1f} times the corpus's"


def rules(judged: list[Row], primers: Iterable[str] = PRIMERS) -> list[tuple[str, bool, str]]:
    """S0a: the map has places. S0b: one of the two ways that a turn has finds them, and is above the largest nodes on
    more questions than chance gives; of two that hold, the one with the greater share at the median is the primer."""
    found = {way: places(judged, way) for way in ("oracle", *primers)}
    said, holding = [found["oracle"]], list[str]()
    for way in primers:
        wins, differ, chance = ahead([(row.ways[way][0], row.ways["largest"][0]) for row in judged])
        said.append((found[way][0] and chance < CHANCE, f"{found[way][1]}, above the largest on {wins} of {differ}"))
        if said[-1][0]:
            holding.append(way)
    primer = max(holding, key=lambda way: median(row.ways[way][0] for row in judged), default="none")
    told_of = "; ".join(words for _, words in said[1:])
    return [("S0a", *said[0]), ("S0b", bool(holding), f"{told_of}; the primer: {primer}")]


def off_the_ceiling(judged: list[Row]) -> list[Row]:
    """The questions on which a way could be above the largest nodes: these hold less than the oracle's by over
    `CEILING`."""
    return [row for row in judged if row.ways["oracle"][0] - row.ways["largest"][0] > CEILING]


def room(sentences: list[Row], way: str, most: Fraction) -> tuple[str, bool, str]:
    """Whether a way leaves the map something to give: its nodes hold a quarter more of what was planted than a turn
    finds without them, and that is no more than `most`; both at the median."""
    held, without = median(row.ways[way][0] for row in sentences), median(row.without for row in sentences)
    return "room", without <= most and held >= without + QUARTER, f"{float(held):.2f}, without {float(without):.2f}"


def printed(questions: list[Asked], found: list[Row]) -> bool:
    """Prints the three tables and the rules: whether both hold."""
    lines: dict[tuple[str, str], list[Row]] = {}
    for one, row in zip(questions, found, strict=True):
        lines.setdefault(one.group, []).append(row)
    judged = [row for one, row in zip(questions, found, strict=True) if one.judged]
    of: list[tuple[str, str, list[Row], Callable[[Iterable[Fraction]], Any]]]
    of = [(*group, some, median) for group, some in lines.items()]
    of += [("those that the rules read", "", judged, median), ("all, the mean", "", found, fmean)]

    def told_in(head: list[str], values: Callable[[Row], Iterable[Fraction]]) -> None:
        told = [
            [name, language, len(some), *(f"{float(middle(one)):.2f}" for one in zip(*map(values, some), strict=True))]
            for name, language, some, middle in of
        ]
        table(["questions", "", "n", *head], [[*map(str, line)] for line in told])

    print("the median share of what bears on a question, and of the corpus, by way\n")
    told_in(
        [f"{way}{more}" for way in WAYS for more in ("", ", of the corpus")],
        lambda row: [value for way in WAYS for value in row.ways[way]],
    )
    print("its share in the communities that hold the most of it, outside all that lead, and found without the map\n")
    told_in([*SHAPE], lambda row: [*row.first, row.outside, row.without])
    print("each question that the rules read, by turns: its share by way (that of the corpus, how many times it)\n")
    each = [
        ["{:.2f} ({:.2f}, {:.1f})".format(*map(float, (*of, times(of)))) for of in one.ways.values()] for one in judged
    ]
    table(["question", *WAYS], [[str(n), *line] for n, line in enumerate(each, 1)])
    read = rules(judged)
    table(["rule", "holds", "read"], [[name, "yes" if holds else "NO", said] for name, holds, said in read])
    below, told = off_the_ceiling(judged), list[str]()
    for way in PRIMERS:
        wins, differ, chance = ahead([(row.ways[way][0], row.ways["largest"][0]) for row in below])
        told.append(f"{way} is above them on {wins} of the {differ} below it that differ (p {chance:.3f})")
    at = f"{len(judged) - len(below)} of the {len(judged)} questions stand at the ceiling"
    print(f"{at}, where the largest nodes hold as much as the best do; {'; '.join(told)}\n")
    return all(holds for _, holds, _ in read)


def accepted(papers: list[Row], sentences: list[Row]) -> list[tuple[str, bool, str]]:
    """What a corpus in which a subject has a place is taken by, read by the primer that `design.json` names: that way
    finds the chunks of a subject's papers, as S0b asks, and what was planted in them, by the same two numbers; as much
    of a subject lies outside the nodes that lead as on the corpus that its shares were measured on; and room, that the
    nodes hold a quarter more of what was planted than a turn finds without them, and that this is no more than half."""
    of = DESIGN["places"]
    outside = median(row.outside for row in papers)
    _, shaped, shape = rules(papers, [of["primer"]])[1]
    near = abs(outside - number("outside", "places")) <= number("outside_by", "places")
    return [
        ("S0b, of its papers' chunks", shaped and near, f"{shape}; outside {float(outside):.2f} for {of['outside']}"),
        ("its sentences", *places(sentences, of["primer"])),
        room(sentences, of["primer"], Fraction(HALF)),
    ]


def of_papers(truth: Json, chunks: Iterable[tuple[str, str]]) -> list[Asked]:
    """The sweeps of a planted corpus that name no thing, each with those of the `chunks`, told with their documents'
    ids, that the papers of its planted sentences hold."""
    held, found = dict[str, Facts](), list[Asked]()
    for ref, document in chunks:
        held.setdefault(document, []).append({ref})
    for one in truth["questions"]:
        if nameless(one):
            papers = dict.fromkeys(truth["facts"][fact]["document"] for item in one["items"] for fact in item["facts"])
            facts = [fact for paper in papers for fact in held[paper]]
            found.append(Asked(("its papers' chunks", one["language"]), True, one["question"], facts))
    return found


def planted(truth: Json, folder: Path) -> list[Asked]:
    """The questions that something was planted for, each with its sentences."""
    where = {fact: set(refs) for fact, refs in json.loads((folder / "where.json").read_text("utf-8")).items()}
    found = list[Asked]()
    for one in truth["questions"]:
        facts = dict.fromkeys(fact for item in one.get("items", []) for fact in item["facts"])
        bare = nameless(one)
        if facts:
            kind = "sweep of no name" if bare else one["family"]
            found.append(Asked((kind, one["language"]), bare, one["question"], [where[fact] for fact in facts]))
    return found


def suite(folder: Path, of: Path | None = None) -> list[tuple[Json, str]]:
    """The questions over the lifelong corpus, each with its text, which is the one that the suite names: those of its
    places, or of another suite `of` that is kept so."""
    texts, questions = (
        json.loads((folder / "questions.json").read_text("utf-8")),
        json.loads((of or LIFELONG).read_text("utf-8")),
    )
    for one in questions:
        if hashlib.sha256(texts[one["id"]].encode()).hexdigest() != one["sha256"]:
            raise SystemExit(f"{one['id']}: the text is not the one that the suite names")
    return [(one, texts[one["id"]]) for one in questions]


def lifelong(folder: Path, chunks: Iterable[tuple[str, str]]) -> list[Asked]:
    """The questions over the lifelong corpus, each with those of the `chunks`, told with their documents' ids, that its
    rubrics hold."""
    rubric = {one["id"]: one["topic"] for one in json.loads((folder / "manifest.json").read_text("utf-8"))["documents"]}
    held = dict[str, Facts]()
    for ref, document in chunks:
        held.setdefault(rubric[document], []).append({ref})
    found = list[Asked]()
    for one, text in suite(folder):
        kind = "one rubric" if len(one["rubrics"]) == 1 else "several rubrics"
        facts = [fact for code in one["rubrics"] for fact in held[code]]
        found.append(Asked((kind, ""), True, text, facts))
    return found


def current(url: str, corpus: str) -> list[tuple[str, str]]:
    """The current chunks of a corpus, each with its document's id."""
    with psycopg.connect(url) as conn:
        return [(f"chunk:{chunk}", paper) for paper, _, chunk, *_ in conn.execute(CURRENT, {"corpus": corpus})]


def main(of: str, corpus: str, folder: str, most: str = "5") -> int:
    at, truth = Path(folder), {} if of == "lifelong" else told(of)
    chunks = current(os.environ["IG_ADMIN_DATABASE_URL"], corpus) if not truth or "papers" in truth else []
    questions = planted(truth, at) if truth else lifelong(at, chunks)
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as client:
        placed = Placed(client, corpus, int(most))
        found = rows(placed, questions)
        if "papers" not in truth:
            return 0 if printed(questions, found) else 1
        papers = of_papers(truth, chunks)
        beside = rows(placed, papers)
    printed(papers, beside)
    printed(questions, found)
    sentences = [row for one, row in zip(questions, found, strict=True) if one.judged]
    read = accepted(beside, sentences)
    table(["accepted by", "holds", "read"], [[name, "yes" if holds else "NO", said] for name, holds, said in read])
    _, holds, said = room(sentences, DESIGN["places"]["primer"], number("without", "places"))
    print(f"on the build that ships, by D6 of the plan: room, {'yes' if holds else 'NO'} ({said})")
    return 0 if all(holds for _, holds, _ in read) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
