"""How the model of a recorded turn works with its tools (docs/plans/graph-navigation.md, N4.1). `steps.py` and
`arms.py` print it with what they read; no model is asked. By some turns and the family of their questions, of each
tool:

- **reach**: the share of the turns whose model calls it, and its calls a turn;
- **yield**: the share of its calls that came to something. One of a tool over the graph, where a later call names a
  reference that it was the first to give, or the node that it described, and is given by it the text of a passage
  which the turn had not. One of `search` or `read`, where a passage whose text it was the first to give is cited by
  the answer or in a note, itself or its document;
- **refused** and **repeated**: the shares of its calls that the service did not take, and of those whose whole answer
  the context held already.

And of the documents that the answers cite, by the call that first gave each, itself or a passage of it: the turn's
**opening**, which the loop makes; a **plain** search or reading, which names nothing of the graph; a tool over the
map's nodes, or a call that names one of them (**graph**); a call that names an **entity**; or none of this turn's,
where the **session** gave it before.

The calls are the model's own: those of a turn's opening and the notes that the loop writes as it leaves a context
are none. The calls of one reply were written before any of them was answered: none is later than another. What a call
names is read as the service read it (`named`).
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from agent_gate import Json, said, table, tools
from ig_agent.catalogue import TOOLS, meant
from ig_agent.held import BETWEEN
from ig_agent.workspace import READ
from score import REF, folded, refs, whole

NODES, TEXTS = ("concept:", "community:"), ("chunk:", "document:")
ONE_FACT = ("focused", "follow-up")
RESEARCH = OVERVIEW, BRANCHES = ("overview", "multi-branch")  # the kinds of questions of `lifelong-research`
LAID = ("map", "find_nodes", "describe", "neighbors")  # the tools over the map's nodes
GRAPH = (*LAID, "facet", "find_entities")  # those that lead to a passage, and give the text of none
GIVES = ("search", "read")
SOURCES = ("opening", "plain", "graph", "entity", "session")


def asks(part: Any) -> set[str]:
    """The references that a call's input names, but those that a clause of its scope leaves out."""
    if isinstance(part, dict):
        return set[str]().union(*(asks(one) for key, one in part.items() if key != "not"))
    if isinstance(part, list):
        return set[str]().union(*map(asks, part))
    return {part} if isinstance(part, str) and re.fullmatch(REF, part) else set()


def named(row: Json) -> set[str]:
    """The references that a call names, as the service read it: its arguments with their shapes set right
    (`catalogue.meant`), and the references of a reading told apart where one text holds several. What the service
    would refuse, and a call of a tool that the catalogue has not, are read as they were written. What it does to a
    reading by what the context knew (`held.grounded`) is not repeated: a record does not keep that apart."""
    given = row["input"]
    read = (meant(row["tool"], given) if row["tool"] in TOOLS else {}) or given
    refs = given.get("refs") if isinstance(given.get("refs"), list) else [given.get("refs")]
    return asks(read) | asks(BETWEEN.sub(" ", " ".join(one for one in refs if isinstance(one, str))).split())


def texts(rows: Iterable[Json]) -> dict[str, str | None]:
    """The passages whose text some calls gave, whole or as the part that a listing shows, each with its document."""
    given = [ref for row in rows for ref in row["refs"] if ref["read"] and ref["ref"].startswith("chunk:")]
    return {ref["ref"]: ref["document"] for ref in given}


def cited(record: Json) -> set[str]:
    """The references that a turn's answer cites."""
    return {*refs(folded(whole(said(record))))}


def noted(row: Json) -> bool:
    """Whether a row is a note of what a context read, at the paths that the loop writes them to as it leaves one. The
    model may write to such a path too."""
    return row["kind"] == "tool" and row["tool"] == "notes" and str(row["input"].get("path", "")).startswith(READ)


def ordered(record: Json) -> list[Json]:
    """A turn's calls of the tools, the loop's among them, in their order."""
    return sorted(tools([record]), key=lambda row: row["seq"])


def own(rows: Iterable[Json]) -> list[Json]:
    """Those of some calls that the model made itself: one that looks into a note of the loop's is its own."""
    return [row for row in rows if row["call"] and not (noted(row) and row["input"].get("command") != "view")]


def first(rows: Iterable[Json]) -> dict[str, Json]:
    """Of each reference that some calls gave, a passage's document among them, the call that gave it first."""
    found = dict[str, Json]()
    for row in rows:
        for name in (name for ref in row["refs"] for name in (ref["ref"], ref["document"]) if name):
            found.setdefault(name, row)
    return found


def fruitful(record: Json) -> list[int]:
    """The calls of a turn's model that came to something, by their place among its rows."""
    rows = [row for row in ordered(record) if not row["error"]]
    came, found = first(rows), list[int]()
    notes = [row["input"].get("content") for row in rows if row["tool"] == "notes"]
    used = cited(record) | {ref for text in notes if isinstance(text, str) for ref in refs(folded(text))}
    for row in own(rows):
        had = texts(one for one in rows if one["seq"] < row["seq"])
        if row["tool"] in GIVES:
            new = {ref: document for ref, document in texts([row]).items() if ref not in had}
            fruit = bool(used & {*new, *new.values()})
        elif row["tool"] in GRAPH:
            gave = {name for name, by in came.items() if by is row}
            gave |= {row["input"]["node_ref"]} if row["tool"] == "describe" else set()
            later = [one for one in rows if one["call"] > row["call"] and gave & named(one)]
            fruit = any({*texts([one])} - {*texts(two for two in rows if two["seq"] < one["seq"])} for one in later)
        else:
            continue
        found += [row["seq"]] if fruit else []
    return found


def source(row: Json) -> str:
    """By what a call found what it gave."""
    if not row["call"]:
        return "opening"
    names = named(row)
    if row["tool"] in LAID or any(name.startswith(NODES) for name in names):
        return "graph"
    return "entity" if any(name.startswith("entity:") for name in names) else "plain"


def reached(record: Json) -> Counter[str]:
    """The documents that a turn's answer cites, itself or a passage of each, by what first gave them."""
    rows = [row for row in ordered(record) if not row["error"]]
    came, held = first(rows), texts(rows)
    marks = (held.get(ref, ref) for ref in cited(record) if ref.startswith(TEXTS))
    return Counter(source(came[one]) if one in came else "session" for one in {*marks} if one)


def family(record: Json) -> str:
    return "one fact" if (of := record["asked"]["family"]) in ONE_FACT else of


def rows(records: list[Json]) -> list[list[Any]]:
    """Of some turns and each tool that their model called, those of the catalogue first: the turns that called it, its
    calls a turn, the shares refused and repeated, and the share that came to something."""
    turns = [(own(ordered(one)), fruitful(one)) for one in records]
    found = []
    used = {row["tool"] for made, _ in turns for row in made}
    for name in [*(one for one in TOOLS if one in used), *sorted(used - {*TOOLS})]:
        calls = [(row, row["seq"] in fruits) for made, fruits in turns for row in made if row["tool"] == name]
        codes = Counter("repeated" if code == "repeated" else "refused" for row, _ in calls if row["error"]
                        for code in [row["error"]["code"]])  # fmt: skip
        shares = [codes["refused"], codes["repeated"], sum(fruit for _, fruit in calls)]
        each = [f"{count / len(calls):.0%}" for count in shares]
        reach = sum(any(row["tool"] == name for row in made) for made, _ in turns) / len(turns)
        each[2] = each[2] if name in (*GIVES, *GRAPH) else ""
        found.append([name, f"{reach:.0%}", f"{len(calls) / len(turns):.1f}", *each])
    return found


def printed(groups: Mapping[str, list[Json]]) -> None:
    """Prints both tables of some groups of turns, each by the families of its questions."""
    used, sources = list[list[Any]](), list[list[Any]]()
    for name, records in groups.items():
        by = defaultdict[str, list[Json]](list)
        for record in records:
            by[family(record)].append(record)
        for of, some in by.items():
            used += [[name, of, len(some), *row] for row in rows(some)]
            count = sum(map(reached, some), Counter[str]())
            every = count.total()
            shares = [f"{count[one] / every:.0%}" if every else "" for one in SOURCES]
            sources.append([name, of, len(some), f"{every / len(some):.1f}", *shares])
    heads = ["turns of", "questions", "turns"]
    print("the tools that the model called: the share of its turns, its calls, and what came of them\n")
    table([*heads, "tool", "reach", "calls a turn", "refused", "repeated", "came to something"], used)
    print("the documents that the answers cite, by what first gave them\n")
    table([*heads, "cited a turn", *SOURCES], sources)
