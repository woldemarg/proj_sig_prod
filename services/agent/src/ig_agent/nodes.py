"""The agent's tools over the nodes of the map (13 §7.1; docs/agent/01-toolset-ssd.md §5.1, §5.2, §5.7, §5.9): a level
of it, what a node is about, the nodes where a subject lies, and those that a node is linked to."""

import dataclasses
import time
from collections import Counter
from collections.abc import Iterator
from typing import Annotated, Any, Literal

from ig_common.http import ApiError
from ig_common.scope import CommunityRef, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints

from ig_agent.results import (
    FEWER,
    TITLE,
    Call,
    Result,
    clipped,
    cut,
    fitted,
    given,
    held,
    listed,
    listing,
    once,
    progressive,
    spelt,
)

PAUSE = 2.0  # seconds between two readings of a node whose description is being written
TERMS = 5  # of a node in a list
LEAD = 160  # characters of a description's first paragraph in a list
FULL = 8  # of a list of nodes, those that are to have their cards before the cards say more
BORDERS = 10  # of a level's borders, the strongest, for which it keeps room before its nodes have their cards
STRONGEST = "the strongest"
PAPERS, PAPER = 2, 80  # titles of documents on a card of the map, and the characters of one
LESS = "a part of each node's terms, lead and documents, and the names of its entities"  # by such a card
APART = 3  # topics of one community at the most among the first `FULL`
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


def whole(node: dict[str, Any]) -> dict[str, Any]:
    """All that the map has of a node."""
    kinds = {
        label: held({"entities": of["entities"], "density": round(of["density"], 3), "top": of["top"]})
        for label, of in (node["entity_counts"] or {}).items()
    }
    more = {"terms": node["top_terms"], "entities": kinds, "at_least": node["entity_counts_partial"]}
    return line(node) | held(
        more | {"lead": node["lead"], "documents": node["documents"], "state": node["summary_state"]}
    )


def brief(node: dict[str, Any]) -> dict[str, Any]:
    """A node of the map as the card that it has where not all of a level come whole. Of its entities it says how dense
    each type is, by which the nodes of a level are compared, and not who they are."""
    papers = [clipped(title, PAPER) for title in node["documents"][:PAPERS]]
    kinds = {label: {"density": round(of["density"], 3)} for label, of in (node["entity_counts"] or {}).items()}
    return told(node | {"ref": node["node_ref"], "entity_counts": None}) | held(
        {"entities": kinds, "documents": papers}
    )


def map_(call: Call, asked: Map) -> Result:
    """A level of the map: its nodes whole where all of them fit beside the strongest `BORDERS` of its borders, else the
    largest by a `brief` card each, as many as fit, and every other by a line; then as many more borders as there is
    room for. Where not even the lines fit, the largest nodes."""
    found = call.ask("map", params=asked.model_dump(exclude_none=True))
    nodes, head, counts = found["nodes"], held({"truncated": found["truncated"]}), dict[str, int]()
    if not asked.parent:
        facts = call.ask("status/documents")
        head |= {"corpus": facts | {"entity_types": call.ask("status/entity-types")["labels"]}}
        counts = {"documents": facts["documents"], "chunks": facts["chunks"]}
    borders = [{"between": [one["source"], one["target"]], "weight": round(one["weight"], 3)} for one in found["edges"]]
    every, lines = len(borders), [line(node) for node in nodes]
    others = {"cut": cut(every, every, "borders", STRONGEST)}

    def room(**said: str) -> int:
        """What the nodes may take beside the borders that are kept and what the map says of the rest."""
        return call.bound - len(spelt(head | said | {"nodes": [], "borders": borders[:BORDERS]}))

    items, cards = progressive([whole(node) for node in nodes], lines, room(**others if every > BORDERS else {}))
    if cards < len(nodes):
        left = max(LESS, missing(len(nodes)), key=len)
        items, cards = progressive([brief(node) for node in nodes], lines, room(**others, left_out=left))
        head |= {"left_out": missing(cards) if cards < len(nodes) else LESS}
    content, drawn = fitted(head | {"nodes": items}, "borders", borders, call.bound, STRONGEST)
    shown = len(nodes)
    if len(content) > call.bound:
        head |= {"left_out": f"{missing(0)}, borders"} if borders else {}
        content, shown = fitted(head, "nodes", items, call.bound, "the largest")
    refs = [
        listed(one["ref"], read="lead" in one and one["lead"] == node["lead"], title=one.get("title"))
        for one, node in zip(items[:shown], nodes, strict=False)
    ]
    more_from = call.bound + 1 if "left_out" in head or drawn < every else None
    return Result(content, {"nodes": shown, "cards": cards} | counts, refs, found["basis"], more_from=more_from)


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


def over(node: dict[str, Any]) -> str:
    """The key by which a listed node names the community next above it: a topic's own, or a community's domain."""
    return "community" if node["ref"].startswith("concept:") else "domain"


def stands(node: dict[str, Any]) -> dict[str, Any]:
    """Why a node is on its list: its share of a search's passages, or the weight of its tie."""
    return {key: round(node[key], 3) for key in ("score", "weight") if key in node}


def row(node: dict[str, Any]) -> dict[str, Any]:
    """A listed node as a line: what it is called, how much of it there is, and the community next above it."""
    above = {over(node): node["parent"]["ref"]} if node["parent"] else {}
    return held({"ref": node["ref"], "title": called(node), "size": node["size"]} | stands(node) | above)


def told(node: dict[str, Any]) -> dict[str, Any]:
    """What a card says of a node on any list: what it is called and about, how it is described, and the names of its
    leading entities where there are any."""
    names = {label: of["top"] for label, of in (node["entity_counts"] or {}).items() if of["top"]}
    return placed(node) | held(
        {"state": node["summary_state"], "lead": clipped(node["lead"] or "", LEAD), "names": names}
    )


def card(node: dict[str, Any], papers: bool) -> dict[str, Any]:
    """A listed node with what the map shows of it, the community next above it by its name, and two passages to enter
    it by, each with its document's title where `papers` says so."""
    above = {key: node.get(key) for key in ("community", "domain")}
    if parent := node["parent"]:
        named = {"ref": parent["ref"], "title": called(parent), "state": parent["summary_state"]}
        above |= {over(node): held(named)}
    passages = [entry(one) if papers else one["ref"] for one in node["passages"]]
    return told(node) | held(stands(node) | above | {"concepts": node.get("concepts"), "passages": passages})


def entry(passage: dict[str, Any]) -> dict[str, Any]:
    """A passage of a listed node with its document, of which a list has room for the reference and the title."""
    document = passage["document"]
    return {"ref": passage["ref"], "document": {"ref": document["ref"], "title": clipped(document["title"], TITLE)}}


def spread(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The nodes in their order, but that a community has `APART` of the first `FULL` at the most, where there are
    others to take the places: the rest of its own follow."""
    first, after, of = list[dict[str, Any]](), list[dict[str, Any]](), Counter[str]()
    for node in nodes:
        above = node["community"]
        if len(first) < FULL and (not above or of[above] < APART):
            first.append(node)
            of[above] += 1
        else:
            after.append(node)
    return first + after


def missing(whole: int) -> str:
    """What a list leaves out of which the first `whole` nodes have their cards."""
    return "the cards of the nodes" + (f" after the first {whole}" if whole else "")


def carded(
    call: Call,
    answer: dict[str, Any],
    forms: list[list[dict[str, Any]]],
    lines: list[dict[str, Any]],
    advice: str,
    **more: Any,
) -> Result:
    """The list of nodes that `answer` holds, after `more`, the leading ones by their cards and every other by its line.
    `forms` are the cards, those that say more first: the first form of which the bound holds `FULL`, else the one it
    holds most of."""
    frame = len(listing(call, answer, "nodes", [], advice, **more, left_out=missing(len(lines))).content) - len("[]")
    tried = (progressive(cards, lines, call.bound - frame) for cards in forms)
    items, whole = max(tried, key=lambda one: min(one[1], FULL))
    left = {"left_out": missing(whole)} if whole < len(lines) else {}
    result = listing(call, answer, "nodes", items, advice, **more, **left)
    more_from = None if items == forms[0] else call.bound + 1
    return dataclasses.replace(result, counts=result.counts | {"cards": whole}, more_from=more_from)


def find_nodes(call: Call, asked: FindNodes) -> Result:
    """The nodes where a subject lies: of some more than were asked for, so that the first ones lie `spread`."""
    wide = asked.model_dump(exclude_none=True) | {"limit": asked.limit + FULL}
    found = call.ask("nodes:search", wide)
    nodes = spread(found["items"])[: asked.limit]
    found["truncated"] = found["total"] > len(nodes)
    forms = [[card(one, papers) for one in nodes] for papers in (True, False)]
    return carded(call, found, forms, [row(one) for one in nodes], f"name a `parent`, or {FEWER}")


def neighbors(call: Call, asked: Neighbors) -> Result:
    """What a node is tied to. A neighbour on the map comes with its card, less the names of entities: so the map leads
    on by what its parts are about, whatever an extractor found."""
    node = asked.node_ref
    relation = RELATIONS[node.partition(":")[0]]
    found = call.ask(f"nodes/{node}/neighbors", params={"relation": relation, "limit": asked.limit})
    weights = {(one["target"] if one["source"] == node else one["source"]): one["weight"] for one in found["edges"]}
    if relation == "CO_MENTIONED":
        items = [held({"ref": one["node_ref"], "title": one["label"], "size": one["size"]}) for one in found["nodes"]]
        return listing(call, found, "nodes", items, FEWER, relation=relation)
    near = [
        one["card"]
        | {"ref": one["node_ref"], "size": one["size"], "weight": weights[one["node_ref"]], "entity_counts": None}
        for one in found["nodes"]
    ]
    forms = [[card(one, papers) for one in near] for papers in (True, False)]
    return carded(call, found, forms, [row(one) for one in near], FEWER, relation=relation)
