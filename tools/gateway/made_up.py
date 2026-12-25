"""The made-up corpus of the A4 gate (`rounds.py`): its documents and chunks, two tools over them, the questions.

Nothing here is read from a corpus: the documents, their numbers, words and links are drawn from a fixed seed. The first
tool takes a scope, whose schema is the contract's of navigation (docs/agent/01-toolset-ssd.md §4) and whose meaning
`chosen` gives, so that a scope the model writes is judged by the chunks it selects and not by its wording.
"""

import json
import random
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

CONTRACT = Path(__file__).parents[2] / "docs" / "ssd" / "contracts" / "navigation.openapi.yaml"
KINDS, WORDS = ("report", "letter", "minutes"), ("lantern", "harbour", "ladder", "copper", "meadow", "window")
CODES = ("AB-14.02/C", "AB-14.03/C", "AB-15")
DOCUMENTS, CHAIN = 24, 12  # the documents also make two chains of twelve, each naming the next
GRAMMAR = """A scope is a set of chunks: {"all": [clause, ...]}, those that satisfy every clause; {} is the corpus.
A clause is one of:
{"in": [ref, ...]}: the chunk belongs to at least one of these: document:<uuid>, chunk:<n>, concept:<n>, community:<n>.
{"mentions": ["entity:<n>", ...], "link": "mention" | "name" | "any", "within": "document"}: the chunk is linked to at
least one of these entities: by a mention that was extracted from it (the default), by a known name of the entity that
stands in it, or by any of the two. "within" is left out, or widens the clause to every chunk of a document that has one
such chunk.
{"text": [word, ...], "within": "document"}: the chunk holds a word that begins with one of these, or a designation such
as AB-14.02/C, or one that begins so.
{"dated": {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}}: the chunk's document carries a date in this range, both bounds
included; a missing bound is open.
{"kind": [word, ...]}: the chunk's document is of one of these kinds.
{"any": [clause, clause, ...]}: at least one of two to four clauses "in", "mentions" or "text".
{"not": clause}: the chunk does not satisfy the clause, one of "in", "mentions", "text" or "kind".
Two clauses side by side hold together; the items of one clause's list are alternatives."""


@dataclass(frozen=True)
class Document:
    ref: str
    title: str
    date: str | None
    kind: str | None
    value: int


@dataclass(frozen=True)
class Chunk:
    ref: str
    document: Document
    nodes: frozenset[str]  # its concepts and the communities above them
    links: dict[str, frozenset[str]]  # the entities it is linked to, by link type
    text: str


@cache
def chunks() -> tuple[Chunk, ...]:
    """The corpus: three chunks a document, the same at every call."""
    rng = random.Random(14)
    out = []
    for n in range(DOCUMENTS):
        document = Document(
            ref=f"document:{uuid.UUID(int=rng.getrandbits(128), version=4)}",
            title=f"Paper {n + 1}",
            date=None
            if n % 8 == 7
            else f"{rng.choice((2022, 2023, 2024))}-{rng.randint(1, 12):02}-{rng.randint(1, 28):02}",
            kind=None if n % 6 == 5 else KINDS[n % 3],
            value=rng.randint(1000, 9999),
        )
        for part in range(3):
            concepts = rng.sample(range(1, 9), 2)
            words = [*rng.sample(WORDS, 2), *([rng.choice(CODES)] if rng.random() < 0.4 else [])]
            text = " ".join(f"The {word} is entered on line {rng.randint(10, 99)} of the list." for word in words)
            out.append(
                Chunk(
                    ref=f"chunk:{3 * n + part + 1}",
                    document=document,
                    nodes=frozenset(
                        [f"concept:{c}" for c in concepts]
                        + [f"community:{100 + (c + 1) // 2}" for c in concepts]
                        + [f"community:{200 + (c + 3) // 4}" for c in concepts]
                    ),
                    links={
                        link: frozenset(f"entity:{e}" for e in rng.sample(range(1, 10), most))
                        for link, most in (("mention", 2), ("name", 1))
                    },
                    text=text + (f" The value of {document.title} is {document.value}." if part == 1 else ""),
                )
            )
    return tuple(out)


def documents() -> list[Document]:
    return [chunk.document for chunk in chunks()[::3]]


def chosen(scope: dict[str, Any]) -> frozenset[str]:
    """The chunks a scope selects."""

    def holds(clause: dict[str, Any], chunk: Chunk) -> bool:
        if "any" in clause:
            return any(holds(branch, chunk) for branch in clause["any"])
        if "not" in clause:
            return not holds(clause["not"], chunk)
        if "in" in clause:
            return bool({chunk.ref, chunk.document.ref, *chunk.nodes} & set(clause["in"]))
        if "kind" in clause:
            return chunk.document.kind in clause["kind"]
        if "dated" in clause:
            date, bounds = chunk.document.date, clause["dated"]
            return date is not None and bounds.get("from", "") <= date <= bounds.get("to", "9999")
        if clause.get("within"):
            alone = {key: value for key, value in clause.items() if key != "within"}
            return any(holds(alone, other) for other in chunks() if other.document is chunk.document)
        if "mentions" in clause:
            types = {"any": ("mention", "name")}.get(clause.get("link", "mention"), (clause.get("link", "mention"),))
            return any(chunk.links[link] & set(clause["mentions"]) for link in types)
        return any(re.search(rf"(?<!\w){re.escape(item)}", chunk.text, re.IGNORECASE) for item in clause["text"])

    return frozenset(c.ref for c in chunks() if all(holds(clause, c) for clause in scope.get("all", [])))


@cache
def scope_schema() -> dict[str, Any]:
    """The contract's schema of a scope, its references written in place."""
    schemas = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))["components"]["schemas"]

    def resolved(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return resolved(schemas[node["$ref"].rpartition("/")[2]])
            return {key: resolved(value) for key, value in node.items()}
        return [resolved(item) for item in node] if isinstance(node, list) else node

    return dict(resolved(schemas["Scope"]))


def tool(name: str, description: str, properties: dict[str, Any], strict: bool = True) -> dict[str, Any]:
    """A tool of the gateway's contract, all of whose `properties` are required."""
    parameters = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    function = {"name": name, "description": description, "parameters": parameters, "strict": strict}
    return {"type": "function", "function": function}


def tools(strict: bool = True) -> list[dict[str, Any]]:
    """`count`, which takes a scope and is `strict` or not, and `read`."""
    return [
        tool(
            "count",
            f"Counts the chunks of a scope and lists their documents.\n{GRAMMAR}",
            {"scope": scope_schema()},
            strict,
        ),
        tool("read", "Reads one document whole.", {"ref": {"type": "string", "description": "document:<uuid>"}}),
    ]


def count(scope: dict[str, Any]) -> dict[str, Any]:
    held = chosen(scope)
    listed = [d for d in documents() if any(c.ref in held for c in chunks() if c.document is d)]
    return {
        "chunks": len(held),
        "documents": [{"ref": d.ref, "title": d.title, "date": d.date, "kind": d.kind} for d in listed],
    }


def read(ref: str) -> dict[str, Any]:
    """A document's text; its last line leads to the next one of its chain, or ends it."""
    place = [document.ref for document in documents()].index(ref)
    last = place % CHAIN == CHAIN - 1
    line = (
        f"The chain ends here, with the word {WORDS[place // CHAIN]}."
        if last
        else f"The chain goes on in {documents()[place + 1].ref}."
    )
    return {
        "title": documents()[place].title,
        "text": "\n".join([*(c.text for c in chunks()[3 * place : 3 * place + 3]), line]),
    }


CALLED: dict[str, Callable[..., dict[str, Any]]] = {"count": count, "read": read}


def answer(call: dict[str, Any]) -> tuple[str, bool]:
    """What a tool answers to `call`, and whether that is an error."""
    try:
        return json.dumps(CALLED[call["function"]["name"]](**json.loads(call["function"]["arguments"]))), False
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return f"The call failed: {type(error).__name__}. Check the arguments and call again.", True


# The questions. What each asks of its scope, and the scope that says it.
def scopes() -> list[tuple[str, dict[str, Any]]]:
    """Twenty-four sets of chunks, every clause of the grammar and their combinations among them."""
    a, b = documents()[2].ref, documents()[8].ref
    lantern, copper = {"text": ["lantern"]}, {"text": ["copper"]}
    second, fifth = {"in": ["concept:2"]}, {"in": ["concept:5"]}
    fourth, seventh = {"mentions": ["entity:4"]}, {"mentions": ["entity:7"]}
    either = fourth | {"link": "any"}
    since = {"dated": {"from": "2023-01-01"}}
    asked: list[tuple[str, list[dict[str, Any]]]] = [
        (f"that belong to {a}", [{"in": [a]}]),
        (f"that belong to {a} or to {b}", [{"in": [a, b]}]),
        ("that belong to concept:2", [second]),
        ("that belong to concept:2 and to concept:5 at once", [second, fifth]),
        ("that belong to concept:2 and not to concept:5", [second, {"not": fifth}]),
        ("of community:101 that mention entity:4", [{"in": ["community:101"]}, fourth]),
        ("that mention entity:4 and entity:7 together, in the same chunk", [fourth, seventh]),
        (
            "that mention at least one of entity:4, entity:7 and entity:9",
            [{"mentions": ["entity:4", "entity:7", "entity:9"]}],
        ),
        ("in which a known name of entity:4 stands", [fourth | {"link": "name"}]),
        ("linked to entity:4 in either way, by a mention or by a name", [either]),
        ("of every document that mentions entity:4 somewhere", [fourth | {"within": "document"}]),
        (
            "that mention entity:7 themselves, in documents that somewhere hold the word lantern",
            [seventh, lantern | {"within": "document"}],
        ),
        ("that hold a word beginning with lant", [{"text": ["lant"]}]),
        ("that hold the designation AB-14.02/C", [{"text": ["AB-14.02/C"]}]),
        ("that hold any designation of the series AB-14", [{"text": ["AB-14"]}]),
        ("that hold the word lantern or the word copper", [{"text": ["lantern", "copper"]}]),
        ("that hold both the word lantern and the word copper", [lantern, copper]),
        ("of the documents dated in 2024", [{"dated": {"from": "2024-01-01", "to": "2024-12-31"}}]),
        ("of the documents dated before July 2023", [{"dated": {"to": "2023-06-30"}}]),
        ("of the letters dated 2023 or later", [{"kind": ["letter"]}, since]),
        ("of all documents that are not letters", [{"not": {"kind": ["letter"]}}]),
        ("that are linked to entity:4 in either way, or hold the word lantern", [{"any": [either, lantern]}]),
        ("that hold the word lantern and are linked to entity:4 in no way", [lantern, {"not": either}]),
        (
            "of community:201 in documents that are not minutes and are dated 2023 or later",
            [{"in": ["community:201"]}, {"not": {"kind": ["minutes"]}}, since],
        ),
    ]
    return [(phrase, {"all": clauses}) for phrase, clauses in asked]


def largest() -> list[tuple[str, str]]:
    """Twenty questions that need a list and then the texts it names, each with the title that answers it: of the
    documents of one kind, entity or concept in one year, two to four of them, the one with the largest value."""
    out = []
    for year in ("2022", "2023", "2024"):
        dated = {"dated": {"from": f"{year}-01-01", "to": f"{year}-12-31"}}
        for phrase, clause in (
            *((f"of kind {kind}", {"kind": [kind]}) for kind in KINDS),
            *((f"with a chunk that mentions entity:{n}", {"mentions": [f"entity:{n}"]}) for n in range(1, 10)),
            *((f"with a chunk of concept:{n}", {"in": [f"concept:{n}"]}) for n in range(1, 9)),
        ):
            found = {c.document for c in chunks() if c.ref in chosen({"all": [dated, clause]})}
            if 2 <= len(found) <= 4:
                best = max(found, key=lambda document: document.value)
                question = (
                    f"Of the documents {phrase} and dated in {year}, which one states the largest value? Read each."
                )
                out.append((question, best.title))
    return random.Random(4).sample(out, 20)


def system() -> str:
    """The instructions, then made-up lines that no question needs: a prefix longer than any model's smallest cacheable
    one, 4,096 tokens, by half (`rounds.LEAST`)."""
    rng = random.Random(7)
    lines = [
        f"Note {n}: shelf {rng.choice(WORDS)}-{n} holds boxes {rng.randint(100, 499)} to {rng.randint(500, 999)}, was"
        f" counted on day {rng.randint(1, 365)} by hand {rng.randint(1, 9)} and is listed after shelf"
        f" {rng.choice(WORDS)}-{rng.randint(1, 170)}."
        for n in range(1, 171)
    ]
    return "\n".join(
        [
            "You answer questions about a small corpus of documents through your tools. A document is cut into chunks."
            " State only what a tool's answer says, and answer in one or two sentences.",
            "The notes below describe the shelves on which the paper copies stand; no question is about them.",
            *lines,
        ]
    )
