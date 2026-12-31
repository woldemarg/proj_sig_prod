"""The agent's tools over the nodes of the map (13 §7.1; docs/agent/01-toolset-ssd.md §5.1, §5.2, §5.7, §5.9): a level
of it, what a node is about, the nodes where a subject lies, and those that a node is linked to."""

import dataclasses
import time
from collections.abc import Iterator
from typing import Annotated, Any, Literal

from ig_common.http import ApiError
from ig_common.scope import CommunityRef, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints

from ig_agent.results import FEWER, TITLE, Call, Result, clipped, fitted, given, held, listed, listing, once, spelt

PAUSE = 2.0  # seconds between two readings of a node whose description is being written
TERMS = 5  # of a node in a list
LEAD = 160  # characters of a lead in a list: at 8,000 a recorded list of ten keeps all ten, were each node described
RELATIONS = {"community": "BRIDGES", "concept": "RELATED_TO", "entity": "CO_MENTIONED"}  # 10 §2.1, of nodes of one kind
clock = time.monotonic

Limit = Annotated[int, Field(ge=1, le=100, description="How many to list.")]


class Map(Strict):
    parent: Annotated[
        CommunityRef | None, Field(description="The community whose parts to show; left out, the top of the map.")
    ] = None


class Describe(Strict):
    node_ref: Annotated[
        str,
        StringConstraints(pattern="^(concept|community):[1-9][0-9]*$"),
        Field(description="A concept or a community."),
    ]
    refresh: Annotated[bool, Field(description="Write it again, which helps where it is `upgradable`.")] = False


class FindNodes(Strict):
    query: Annotated[
        str,
        StringConstraints(min_length=1, max_length=2000),
        AfterValidator(sendable),
        Field(description="The subject, in any language."),
    ]
    level: Annotated[
        Literal[0, 1, 2], Field(description="0 for concepts, 1 for the communities of them, 2 for the domains.")
    ] = 0
    parent: Annotated[CommunityRef | None, Field(description="Only what lies under this community.")] = None
    limit: Limit = 10


class Neighbors(Strict):
    node_ref: Annotated[
        str,
        StringConstraints(pattern="^(entity|concept|community):[1-9][0-9]*$"),
        Field(description="An entity, a concept or a community."),
    ]
    limit: Limit = 20


def called(node: dict[str, Any]) -> str | None:
    """What a node is called: its title or, without one, its three leading terms."""
    return node["title"] or ", ".join(node["top_terms"][:3]) or None


def placed(node: dict[str, Any]) -> dict[str, Any]:
    """A concept or a community as an item of a list."""
    return held({"ref": node["ref"], "title": called(node), "terms": node["top_terms"][:TERMS], "size": node["size"]})


def line(node: dict[str, Any]) -> dict[str, Any]:
    return held({"ref": node["node_ref"], "size": node["size"], "title": called(node)})


def brief(node: dict[str, Any], names: bool = False) -> dict[str, Any]:
    kinds = {
        label: held({"entities": of["entities"], "density": round(of["density"], 3), "top": names and of["top"]})
        for label, of in (node["entity_counts"] or {}).items()
    }
    return line(node) | held({"terms": node["top_terms"], "entities": kinds, "at_least": node["entity_counts_partial"]})


def whole(node: dict[str, Any]) -> dict[str, Any]:
    more = {"lead": node["lead"], "documents": node["documents"], "state": node["summary_state"]}
    return brief(node, names=True) | held(more)


FORMS = (  # of the nodes of a level, the fullest first, each with what it says is left out
    (whole, None),
    (brief, "leads, documents, states, the names of entities"),
    (line, "terms, entities, leads, documents, states"),
)


def map_(call: Call, asked: Map) -> Result:
    """A level in the fullest of the `FORMS` that the bound holds, with the heaviest of its borders that fit beside it;
    where even a line a node is too much, the largest nodes."""
    found = call.ask("map", params=asked.model_dump(exclude_none=True))
    nodes, head, counts = found["nodes"], held({"truncated": found["truncated"]}), dict[str, int]()
    if not asked.parent:
        facts = call.ask("status/documents")
        head |= {"corpus": facts | {"entity_types": call.ask("status/entity-types")["labels"]}}
        counts = {"documents": facts["documents"], "chunks": facts["chunks"]}
    borders = [{"between": [one["source"], one["target"]], "weight": round(one["weight"], 3)} for one in found["edges"]]
    for form, without in FORMS:
        items, head = [form(node) for node in nodes], head | held({"left_out": without})
        content, drawn = fitted(head | {"nodes": items}, "borders", borders, call.bound, "the strongest")
        shown = len(nodes)
        if len(content) <= call.bound:
            break
    else:
        head |= {"left_out": f"{without}, borders"} if borders else {}
        content, shown = fitted(head, "nodes", items, call.bound, "the largest")
    refs = [listed(one["ref"], read="lead" in one, title=one.get("title")) for one in items[:shown]]
    more_from = call.bound + 1 if "left_out" in head or drawn < len(borders) or shown < len(items) else None
    return Result(content, {"nodes": shown} | counts, refs, found["basis"], more_from=more_from)


def source(n: int, one: dict[str, Any]) -> dict[str, Any]:
    """A source of a description, by the number that its marks have in the text."""
    share = round(one["share"], 3)
    return {"n": n, "ref": one["ref"], "title": one["title"], "share": share} | held({"as": one.get("as")})


def leading(entity: dict[str, Any]) -> dict[str, Any]:
    return {"ref": f"entity:{entity['entity_id']}", "name": entity["form"], "chunks": entity["chunks"]}


def forms(said: dict[str, Any], passport: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """What a description and a passport hold, from the whole of it down to the beginning of the text alone."""
    text, sources = said.get("text") or "", said.get("sources") or []
    told = {
        "text": text,
        "sources": [source(n, one) for n, one in enumerate(sources, 1)],
        "coverage": round(sum(one["share"] for one in sources), 2) if sources else None,
        "links": said.get("links"),
        "terms": [one["term"] for one in passport.get("top_terms") or []],
    }
    more = told | {"passages": [f"chunk:{one['chunk_id']}" for one in passport.get("medoid_chunks") or []]}
    kinds = (of := passport.get("entity_profile") or {}).get("labels", [])
    more |= {"at_least": of.get("capped")}
    types = [{key: kind[key] for key in ("label", "entities", "chunks")} for kind in kinds]
    yield more | {"entities": [one | {"top": [*map(leading, of["top"])]} for one, of in zip(types, kinds, strict=True)]}
    yield more | {"entities": types}
    yield told
    yield from ({"text": clipped(text, most)} for most in (4000, 2000, 1000, 500, 200))


CUT = "not all of it fits: the names, the passages, the sources, then the end of the text are left out"


def describe(call: Call, asked: Describe) -> Result:
    """A node's description, which is written first where it has none, and waited for; and its passport, with which
    alone a node answers whose description is not there in time, or cannot be written, with why. Of a text that is there
    a refusal to write another matters only where one was asked for."""
    path, why, until = f"nodes/{asked.node_ref}", None, clock() + call.wait
    try:
        call.ask(f"{path}/summary", {"refresh": asked.refresh})
    except ApiError as error:  # of a node that is not there, the next request says so
        why = clipped(error.message, 200)
    while (node := call.ask(path))["summary"] and node["summary"]["state"] == "generating" and clock() < until:
        time.sleep(PAUSE)
        call.look()
    said = node["summary"] or {"state": "absent"}
    if said.get("text") and not asked.refresh:
        why = None
    head = held({
        "ref": node["node_ref"], "title": node["label"], "size": node["size"], "parent": node["parent"],
        "status": node["status"], "became": node["redirect"],
        "state": said["state"], "why": why, "upgradable": said.get("upgradable"),
    })  # fmt: skip
    for n, form in enumerate(forms(said, node["passport"] or {})):
        result = head | ({"cut": CUT} if n else {}) | held(form)
        if len(content := spelt(result)) <= call.bound:
            break
    counts = {"chars": len(said.get("text") or ""), "sources": len(said.get("sources") or [])}
    itself = listed(node["node_ref"], read="text" in result, title=node["label"])
    return Result(content, counts, once([itself, *given(result)]), node["basis"])


# What a list of nodes with their cards says is left out, from the whole of a card down (`card`) to none of it: in the
# last a node is as a list without cards has it.
LEFT = (
    None,
    "the documents of passages",
    "leads, the documents of passages",
    "leads, the names of entities, passages",
    "states, leads, the names of entities, passages, the titles above",
)
# What the description of `find_nodes` says of a card: the fields, and what an undescribed node has.
CARDS = (
    "Each node comes with the `state` of its description and the `lead` of one that is written; `names`, its leading"
    " entities by type; `passages`, the best two of those passages that lie in it; and the community above it by its"
    " title. `left_out` says what a short room left no place for. A node whose `state` is `absent` has raw terms, no"
    " text: `describe` writes its text and gives its entities, passages and links."
)


def card(node: dict[str, Any], less: int) -> dict[str, Any]:
    """A listed node with the card that the map shows of it, cut to a list's room: the state of its description and its
    lead, the names of its leading entities by type, its best passages by their documents, and the community next above
    it by what it is called. At each step of `less` it says less, as `LEFT` names."""
    names = {label: of["top"] for label, of in (node["entity_counts"] or {}).items() if of["top"]}
    passages = [one["ref"] if less else lying(one) for one in node["passages"]]
    over = {"community": node["community"], "domain": node["domain"]}
    if above := node["parent"]:
        told = {"ref": above["ref"], "title": called(above), "state": above["summary_state"]}
        over |= {("community", "domain")[node["level"]]: held(told)}
    shown = placed(node) | {"state": node["summary_state"], "lead": less < 2 and clipped(node["lead"] or "", LEAD)}
    shown |= {"names": less < 3 and names, "score": round(node["score"], 3)} | over
    return held(shown | {"concepts": node["concepts"], "passages": less < 3 and passages})


def lying(passage: dict[str, Any]) -> dict[str, Any]:
    """A passage of a listed node by its document, of which a list has room for the reference and the title."""
    document = {"ref": passage["document"]["ref"], "title": clipped(passage["document"]["title"], TITLE)}
    return {"ref": passage["ref"], "document": document}


def find_nodes(call: Call, asked: FindNodes) -> Result:
    """The nodes where a subject lies: as a list places them or, with cards, each in the fullest form of its card that
    the bound holds for all of them. Where no form of a card does, they are as the list without cards has them, so that
    a card costs a list no node."""
    found = call.ask("nodes:search", asked.model_dump(exclude_none=True))
    advice = f"name a `parent`, or {FEWER}"
    plain = [
        placed(one) | held({"score": round(one["score"], 3)} | {k: one[k] for k in ("community", "domain", "concepts")})
        for one in found["items"]
    ]
    result = listing(call, found, "nodes", plain, advice)
    if not call.cards:
        return result
    for less, without in enumerate(LEFT):
        items = [card(one, less) for one in found["items"]] if without != LEFT[-1] else plain
        fuller = listing(call, found, "nodes", items, advice, **held({"left_out": without}))
        if fuller.counts["nodes"] == len(items):
            return dataclasses.replace(fuller, more_from=call.bound + 1) if less else fuller
    return dataclasses.replace(result, more_from=call.bound + 1)


def neighbors(call: Call, asked: Neighbors) -> Result:
    node = asked.node_ref
    relation = RELATIONS[node.partition(":")[0]]
    found = call.ask(f"nodes/{node}/neighbors", params={"relation": relation, "limit": asked.limit})
    weights = {(one["target"] if one["source"] == node else one["source"]): one["weight"] for one in found["edges"]}
    items = [
        held({"ref": one["node_ref"], "title": one["label"], "size": one["size"], "weight": weights[one["node_ref"]]})
        for one in found["nodes"]
    ]
    return listing(call, found, "nodes", items, FEWER, relation=relation)
