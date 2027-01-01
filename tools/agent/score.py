"""How an answer is held against the truth of a synthetic corpus (docs/agent/05-reference-flows.md §7.3; the plan's
decision 19), by rules written down before any run of a model. No model judges an answer.

**When a planted item counts as stated.** Text is compared after Unicode NFKC and case folding, without the marks of
its sources and of its Markdown, and with each table that the answer includes in the place of its mark.

- A name is stated where its words are begun, in their order, by words that stand next to one another, nothing but
  spaces or a hyphen between them; any one of its spellings will do. A number, a date or a designation is stated whole.
- Several names together (a link, a part with its number) are stated where one sentence, table row or list item states
  them all. Each is read with what it stands under: the headings above it, the last line that leads to it (one that is
  bold throughout or ends in a colon) and, of a list, the items it lies under.
- A document is given by a mark that names it or one of the chunks where the fact stands.
- A topic is stated by a word of it or, where the truth knows its documents, given by a mark of one of them.

**Support.** A mark of a chunk or a document in a sentence, item or row that states a planted item holds where it names
that item's document or a chunk of it where the fact stands. A mark beside no planted item is left out. Where the items
are documents, which no words state, every mark is judged; a topic has no source to be judged by.

**The rows of a roster** are its table's rows, less the heading, and its list's items. An item under one that states a
name is a part of it; one that states none and has items under it is their heading; one that is a mark alone is no row.
A row that states a member, and not the bystander, is a member's; any other counts against. A member that stands only
after words that deny, as `Not confirmed:` does over it or before it, is stated, and is told apart as named with a
caveat. What such words deny no rule can say, so that is for a person to read, and decides nothing.

**An answer is led** by the newest of values with a date each where its opening gives that value with its day, and no
older value before it. One whose opening gives a value of another thing before any of the thing that is asked about,
the numbers of titles aside, is led by none, and tells no newest value either. The opening ends at the first empty line,
list or table; a heading before it is no part of it, nor is a line all in bold that states no value and is no sentence.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator
from fractions import Fraction
from functools import cache
from math import comb
from typing import Any, NamedTuple

from planted import WORDS

Json = dict[str, Any]
Where = dict[str, set[str]]  # of each fact, the references that give it: its document and the chunks that hold it whole

REF = r"(?:(?:chunk|entity|concept|community):\d+|document:[0-9a-f-]{36})"
MARK = re.compile(rf"\[({REF}(?:\s*,\s*{REF})*)\]")
ENDS = re.compile(rf"[.!?…]+[\"'»”)]*(?:\s*{MARK.pattern})*(?=\s|$)")
ITEM = re.compile(r"([ \t]*)(?:[-*+•]|\d+[.)])\s+(.*)")
BOLD = r"(\*\*|__)[^*_]+\1:?"
TITLE = r"(\*\*|__)[^*_]*[^*_.!?…]\1:?"  # in bold, and no sentence
LEAD = re.compile(rf"{BOLD}|.*:")
DENIES = re.compile(
    r"\b(?:not|no|without|cannot|\w+n['’]t|excluded|rejected|unclear|unconfirmed|unverified"
    r"|не|ні|без|немає|сумнів\w*|виключен\w*|відкинут\w*|непідтверджен\w*|неперевірен\w*)\b"
)
TITLES = [str(trade["title"]).casefold() for words in WORDS.values() for trade in words["groups"].values()]
TITLED = re.compile(rf"\b(?:{'|'.join(TITLES)})[^\w.]{{1,4}}\d+")  # a document's title, `Glassmaking, 417`
RULED = re.compile(r"\s*\|?[\s:|-]*-[\s:|-]*\|?\s*")  # the line between a table's heading and its rows
MONTHS = [
    ("january", "січня"), ("february", "лютого"), ("march", "березня"), ("april", "квітня"), ("may", "травня"),
    ("june", "червня"), ("july", "липня"), ("august", "серпня"), ("september", "вересня"), ("october", "жовтня"),
    ("november", "листопада"), ("december", "грудня"),
]  # fmt: skip


class Unit(NamedTuple):
    """A sentence, a table row or a list item: its text, after what it stands under; the references of its own marks;
    how deep an item lies, from 1, and 0 for a row; None for a sentence and for an item that is a mark alone."""

    text: str
    refs: list[str]
    depth: int | None = None


def folded(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold().replace("‐", "-")  # a hyphen that breaks no line is one too


def whole(answer: Json) -> str:
    """The stored text with the copies of the tables that it includes in the place of their marks."""
    bodies: dict[str, str] = {}
    for one in answer["inclusions"]:
        bodies[one["under"]] = f"{bodies.get(one['under'], '')}\n\n{one['body']}\n\n"
    return re.sub(r"^[ \t]*\[\[([^\[\]\n]+)\]\][ \t]*$", lambda m: bodies.get(m[1], ""), answer["text"], flags=re.M)


def refs(text: str) -> list[str]:
    return [ref for mark in MARK.finditer(text) for ref in re.findall(REF, mark[1])]


def bare(text: str) -> str:
    return re.sub(r"[*_`]", "", MARK.sub(" ", text))


def sentences(paragraph: str) -> Iterator[str]:
    start = 0
    for end in [*(one.end() for one in ENDS.finditer(paragraph)), len(paragraph)]:
        if said := paragraph[start:end].strip():
            yield said
        start = end


def units(text: str) -> list[Unit]:
    """The sentences, rows and items of a folded text, in their order."""
    found, lines, plain = list[Unit](), text.split("\n"), list[str]()
    above = list[tuple[int, str]]()  # what a line stands under, each its rank and its text: a heading's rank is below
    # 0, the less the higher it is, a lead's is 0 and an item's is over it, by its indent

    def under(rank: int) -> None:
        """What was read as plain text ends, and so does what a line of `rank` does not stand under."""
        for said in sentences(" ".join(plain)):
            held(said)
        plain.clear()
        above[:] = [one for one in above if one[0] < rank]

    def held(said: str, depth: int | None = None) -> None:
        over = " ".join(one for _, one in above)
        found.append(Unit(f"{over} {bare(said)}".strip(), refs(said), depth))

    for n, line in enumerate(lines):
        if mark := ITEM.fullmatch(line):
            under(rank := len(mark[1]) + 1)
            depth = sum(one[0] > 0 for one in above) + 1
            held(mark[2], depth if re.search(r"\w", bare(mark[2])) else None)
            above.append((rank, bare(mark[2])))
        elif line.lstrip().startswith("|"):
            under(1)
            heading = n + 1 < len(lines) and "|" in lines[n + 1] and RULED.fullmatch(lines[n + 1])
            if not heading and not RULED.fullmatch(line):
                held(line, 0)
        elif above and above[-1][0] > 0 and line.strip() and line[0] in " \t":  # an item goes on
            above[-1] = (above[-1][0], f"{above[-1][1]} {bare(line.strip())}")
            said = " ".join(said for _, said in above)
            found[-1] = found[-1]._replace(text=said, refs=[*found[-1].refs, *refs(line)])
        elif line.startswith("#") or LEAD.fullmatch(MARK.sub("", line).strip()):
            under(rank := len(line) - len(line.lstrip("#")) - 7 if line.startswith("#") else 0)
            for said in sentences(line.lstrip("# ")):
                held(said)
            above.append((rank, bare(line.lstrip("# "))))
        elif line.strip():
            if not plain:
                under(1)
            plain.append(line)
        elif plain:
            under(1)
    under(1)
    return found


@cache
def pattern(form: tuple[str, ...], exact: bool) -> re.Pattern[str]:
    """What a folded text states a name by, in one of its forms."""
    if exact:  # a unit may stand at a number without a space
        end = r"\d" if form[0].isdigit() else r"\w"
        return re.compile(rf"(?<![\w.,]){re.escape(folded(form[0]))}(?!{end}|[.,]\d)")
    return re.compile(r"(?<!\w)" + r"\w*[\s-]+".join(re.escape(folded(stem)) for stem in form))


def place(named: Json, text: str) -> int | None:
    """Where a folded text states a name of the truth first."""
    found = (pattern(tuple(form), named.get("exact", False)).search(text) for form in named["forms"])
    return min((at.start() for at in found if at), default=None)


def stated(named: Json, text: str) -> bool:
    return place(named, text) is not None


def bearing(item: Json, spoken: dict[str, str], names: Json) -> list[str]:
    """Of the planted sentences of an item those that give it by its names; the others tell of what stands beside it.
    None does where it is told over several."""
    return [fact for fact in item["facts"] if all(stated(names[key], spoken[fact]) for key in item["state"])]


def dated(iso: str, text: str) -> bool:
    """Whether a folded text gives a day, in any of the ways it is written in either language."""
    year, month, day = (int(part) for part in iso.split("-"))
    names = "|".join(rf"{name[:3]}[a-zа-яіїє]*\.?" for name in MONTHS[month - 1])
    ways = (
        iso,
        rf"0?{day}[./]0?{month}[./]{year}",
        rf"0?{day}(?:st|nd|rd|th|-го)?\s+(?:of\s+)?(?:{names}),?\s+{year}",
        rf"(?:{names})\s+0?{day}(?:st|nd|rd|th)?,?\s+{year}",
    )
    return re.search(rf"(?<!\d)(?:{'|'.join(ways)})(?!\d)", text) is not None


def opening(text: str, values: list[Json]) -> str:
    """How a folded text begins: up to an empty line, a list or a table, its headings before that left out."""
    kept = list[str]()
    for line in text.split("\n"):
        if ITEM.fullmatch(line) or line.lstrip().startswith("|"):
            break
        titled = re.fullmatch(TITLE, line.strip()) and not any(stated(one, line) for one in values)
        if line.startswith("#") or titled or not re.search(r"\w", line):
            if kept:
                break
            continue
        kept.append(bare(line))
    return " ".join(kept)


def astray(text: str, names: Json, sides: list[Json]) -> bool:
    """Whether the opening of a folded text gives a value that is none of `sides` before any of them."""
    own = [names[one["value"]] for one in sides]
    said = TITLED.sub("", opening(text, own))
    ends = [at for one in own if (at := place(one, said)) is not None]
    before = said[: min(ends, default=len(said))]
    return any(stated(one, before) for one in names.values() if one["label"] == "value")


def led(text: str, names: Json, sides: list[Json]) -> bool:
    """Whether the opening of a folded text gives the newest value of `sides`, with its day, before any other."""
    *older, newest = (names[one["value"]] for one in sorted(sides, key=lambda one: one["date"]))
    said = opening(text, [*older, newest])
    at = place(newest, said)
    day = max(one["date"] for one in sides)
    return at is not None and dated(day, said) and not any(stated(one, said[:at]) for one in older)


def looked(question: Json, papers: dict[str, list[str]], where: Where, answer: Json) -> Json:
    """Where an answer looks over a corpus whose documents carry labels, by its marks: `documents`, how many of those of
    the question's `rubrics` it cites, each once; `rubrics`, how many of them; `inside`, the marks that lie in them of
    all. That is where it looked, and not whether it is right."""
    marks = [ref for ref in refs(folded(whole(answer))) if ref.startswith(("chunk:", "document:"))]
    of = {code: [where.get(paper, set()) for paper in papers[code]] for code in question["rubrics"]}
    cited = {code: sum(bool(given.intersection(marks)) for given in papers) for code, papers in of.items()}
    inside = set[str]().union(*(given for papers in of.values() for given in papers))
    return {
        "documents": sum(cited.values()),
        "rubrics": [sum(map(bool, cited.values())), len(cited)],
        "inside": [sum(ref in inside for ref in marks), len(marks) if of else 0],  # of no rubric none is asked for
    }


def rows(found: list[Unit], names: list[Json]) -> list[Unit]:
    """The rows of a roster, `names` being its members and bystanders."""
    kept, under = list[Unit](), None  # `under` is the depth of the last item that stated a name
    for n, one in enumerate(found):
        if one.depth is None:
            continue
        if one.depth and under and one.depth > under:
            continue
        under = one.depth if one.depth and any(stated(name, one.text) for name in names) else None
        after = found[n + 1] if n + 1 < len(found) else None
        if one.depth and not under and after and after.depth and after.depth > one.depth:
            continue
        kept.append(one)
    return kept


def score(question: Json, names: Json, where: Where, answer: Json) -> Json:
    """The measures of an answer: `recall` as the items stated of those planted, `support` as the marks that hold of
    those judged, each a pair of counts; `held`, whether each item is stated; of a roster `rows`, the members' of all,
    `caveat`, how many of the stated are named with one alone, and `near`, the recall of those whom the sentence that
    names them ties to the thing, where the truth tells them; of two things of one name `mixed`; of a comparison
    `cited`, both sources, `told`, the dates of a difference or the newest value of a state, and `led` where one value
    is the newest.
    """
    text = folded(whole(answer))
    found, given = units(text), set(refs(text))
    said = [bare(line) for line in text.split("\n")]
    sides = question.get("sides", [])
    items = question["items"] or [{"state": [one["value"]], "facts": [one["fact"]]} for one in sides]

    def bear(item: Json) -> set[str]:
        return {ref for fact in item["facts"] for ref in where[fact]}

    def states(item: Json, unit: Unit) -> bool:
        return all(stated(names[key], unit.text) for key in item["state"])

    def held_by(item: Json) -> bool:
        if not item["state"]:
            return bool(bear(item) & given)
        papers = where[item["papers"]] if item.get("papers") else set[str]()
        return bool(papers & given) or any(states(item, unit) for unit in found)

    held = [held_by(one) for one in items]
    judged = supported = 0
    for unit in found:
        cited = [ref for ref in unit.refs if ref.startswith(("chunk:", "document:"))]
        if cited and (near := [one for one in items if one["facts"] and states(one, unit)]):
            holding = {ref for one in near for ref in bear(one)}
            judged, supported = judged + len(cited), supported + sum(ref in holding for ref in cited)
    result: Json = {"recall": [sum(held), len(held)] if question["items"] else None, "support": [supported, judged]}
    result["held"] = held
    if question["family"] == "roster":
        members = [names[one["state"][0]] for one in question["items"]]
        before = [[unit.text[:at] for unit in found if (at := place(one, unit.text)) is not None] for one in members]
        result["caveat"] = sum(bool(texts) and all(map(DENIES.search, texts)) for texts in before)
        others = [names[key] for key in question["bystanders"]]
        table = rows(found, members + others)
        theirs = [
            one
            for one in table
            if any(stated(name, one.text) for name in members) and not any(stated(name, one.text) for name in others)
        ]
        result["rows"] = [len(theirs), len(table)]
        if near := [told for one, told in zip(items, held, strict=True) if one.get("tie") == "near"]:
            result["near"] = [sum(near), len(near)]
    if "mixed" in question:
        result["mixed"] = any(stated(names[key], unit.text) for key in question["mixed"] for unit in found)
    if sides:
        strays = astray(text, names, sides)
        result["led"] = question["by"] in ("dated", "state") and led(text, names, sides) and not strays
        newest = max(sides, key=lambda one: one["date"] or "")
        if question["by"] == "state":
            result["cited"] = bool(where[newest["fact"]] & given)
            dates = any(dated(newest["date"], line) for line in said)
            result["told"] = held[sides.index(newest)] and dates and not strays
        else:
            result["cited"] = all(where[one["fact"]] & given for one in sides)
            result["told"] = question["by"] == "dated" and all(
                any(dated(one["date"], line) for line in said) for one in sides
            )
    return result


def share(pair: Iterable[int]) -> Fraction:
    part, of = pair
    return Fraction(part, of) if of else Fraction(0)


def ahead(pairs: list[tuple[Fraction, Fraction]]) -> tuple[int, int, float]:
    """The sign test of rule 1: of the questions whose two recalls differ, on how many the first is the greater, how
    many they are, and how likely as many are by chance (one-sided, exact binomial)."""
    apart = [first > second for first, second in pairs if first != second]
    wins, n = sum(apart), len(apart)
    return wins, n, sum(comb(n, k) for k in range(wins, n + 1)) / 2**n


def gained(pairs: list[tuple[Fraction, Fraction]]) -> tuple[Fraction, float]:
    """The exact paired test of the mean: by how much the first recalls are the greater, and how likely as much or more
    is by chance, were each pair's two as likely to have stood the other way round (one-sided, over every way)."""
    apart = [first - second for first, second in pairs]
    sums = Counter({Fraction(0): 1})
    for one in apart:
        turned = Counter[Fraction]()
        for total, ways in sums.items():
            turned[total + one] += ways
            turned[total - one] += ways
        sums = turned
    as_much = sum(ways for total, ways in sums.items() if total >= sum(apart))
    return sum(apart, Fraction(0)) / len(apart), as_much / 2 ** len(apart)


def truthful(question: Json, names: Json, where: Where) -> Json:
    """An answer that states all that was planted and no more, each item with its sources: the scorer gives it 1."""

    def line(state: list[str], facts: list[str], day: str | None = None) -> str:
        cited = ", ".join(sorted({ref for fact in facts for ref in where[fact] if ref.startswith("chunk:")}))
        said = [*(names[key]["form"] for key in state), *([day] if day else [])]
        return f"- {', '.join(said)}" + (f" [{cited}]" if cited else "")

    told = [line(one["state"], one["facts"]) for one in question["items"]]
    told += [line([one["value"]], [one["fact"]], one["date"]) for one in question.get("sides", [])]
    return {"text": "\n".join(told), "inclusions": []}
