"""The agent's tools over a corpus's graph (13 §7.1; docs/agent/01-toolset-ssd.md §5, §8): of each the definition that a
model is sent, its call of navigation, and the form of its result.

The corpus, the reader and the bound of a result are arguments of every call and stand in no definition, so what the
model writes chooses none of them. The catalogue knows nothing of the loop that calls it: a server of the same tools for
another agent would be its second caller (§6.1).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from typing import Annotated, Any, Literal

from ig_common.http import ApiError
from ig_common.scope import FORMS, REFERENCES, ChunkRef, Label, ReadRef, Scope, Strict, sendable
from pydantic import AfterValidator, BeforeValidator, Field, StringConstraints, ValidationError

from ig_agent.navigation import Navigation, Reader
from ig_agent.nodes import (
    Describe,
    FindNodes,
    Limit,
    Map,
    Neighbors,
    describe,
    find_nodes,
    map_,
    neighbors,
    placed,
)
from ig_agent.results import (
    TITLE,
    Call,
    Result,
    clipped,
    failed,
    held,
    listed,
    listing,
    named,
    once,
    sized,
    spelt,
)

PAGES = 3  # times that a facet's page is asked for, each shorter than the one that did not fit
TOLD = 3  # of a call's wrong fields, how many it is told
LONGER = (
    "the chunk is longer than its room, and `next` is the one after it: read it alone with a larger max_chars, or make"
    " fewer calls at once"
)
SHORT = "this call's room ended: fewer calls at once leave more"
FRAME = "what stands around the answer alone passes this call's room: make fewer calls at once"
FORM = f'a scope is {{"all": [clause, ...]}}, a clause an object with one of the keys {", ".join(FORMS)}'


def whole(given: Any) -> Any:
    """The scope that a clause by itself stands for: models write one so, whatever the schema says."""
    return {"all": [given]} if isinstance(given, dict) and given and "all" not in given else given


Scoped = Annotated[Scope, BeforeValidator(whole)]
WHERE = Field(description="The part of the corpus to work in; left out, the whole corpus.")
KEPT = Field(min_length=1, max_length=25, description="Only entities of these types.")


class Search(Strict):
    query: Annotated[
        str,
        StringConstraints(min_length=1, max_length=2000),
        AfterValidator(sendable),
        Field(description="A question or its key words, in the language of the texts."),
    ]
    mode: Annotated[
        Literal["bridge", "hybrid", "lexical"],
        Field(
            description="`bridge`: by meaning and words, with chunks that share a name with the two best, each telling"
            " the entities it came `via`; `hybrid`: the same without those; `lexical`: by words alone."
        ),
    ] = "bridge"
    scope: Annotated[Scoped | None, WHERE] = None
    reach: Annotated[
        Literal["scope", "corpus"] | None,
        Field(
            description="With a scope in `bridge` mode, where the chunks that share a name may lie: in the scope, or"
            " anywhere, to see what it leads to."
        ),
    ] = None
    k: Annotated[int, Field(ge=1, le=100, description="How many chunks to return.")] = 10


class Read(Strict):
    refs: Annotated[
        list[ReadRef] | None,
        Field(min_length=1, max_length=REFERENCES, description="Chunks, or documents to read from their beginning."),
    ] = None
    scope: Annotated[
        Scoped | None,
        Field(
            description="Without `refs`, every chunk in it is read; with a document in `refs`, only its chunks in it."
        ),
    ] = None
    from_: Annotated[
        ChunkRef | None,
        Field(alias="from", description="With one document in `refs`, the chunk to begin at: an extract's `next`."),
    ] = None
    around: Annotated[
        int,
        Field(
            ge=0,
            le=3,
            description="With so many chunks before and after each: the next may go on without the name.",
        ),
    ] = 0
    max_chars: Annotated[
        int | None, Field(ge=1, description="At most so many characters of text; left out, all there is room for.")
    ] = None


class FindEntities(Strict):
    name: Annotated[
        str,
        StringConstraints(min_length=1, max_length=200),
        AfterValidator(sendable),
        Field(description="A name as the texts write it, in one of its languages, or the beginnings of its words."),
    ]
    labels: Annotated[list[Label] | None, KEPT] = None
    scope: Annotated[Scoped | None, WHERE] = None
    limit: Limit = 10


class Facet(Strict):
    by: Annotated[
        Literal["document", "concept", "community", "entity", "label", "chunk"],
        Field(
            description="What to count over; `label` is the type of an entity, and `chunk` lists the scope itself, each"
            " by its first 200 characters: what the scope asks for may stand after them."
        ),
    ]
    scope: Annotated[Scoped | None, WHERE] = None
    level: Annotated[
        Literal[1, 2] | None, Field(description="With `community`: 2, the domains, or 1, their parts; 2 if left out.")
    ] = None
    labels: Annotated[list[Label] | None, KEPT] = None
    link: Annotated[
        Literal["mention", "name", "any"] | None,
        Field(
            description="With `entity` and `label`, what ties an entity to a chunk: a `mention` that was recognized in"
            " it, if left out; a form of its `name` found there; or `any` of the two."
        ),
    ] = None
    order: Annotated[
        Literal["chunks", "of_item", "own", "date"] | None,
        Field(
            description="`chunks`: the largest first; `of_item`: those that lie most wholly in the scope; `own`: by"
            " both, as entities come if it is left out; `date`: documents, the newest first."
        ),
    ] = None
    limit: Limit = 20
    cursor: Annotated[str | None, Field(description="The `next_cursor` of the page before.")] = None


def search(call: Call, asked: Search) -> Result:
    answer = call.ask("search", asked.model_dump(by_alias=True, exclude_none=True))
    results = [
        {"ref": f"chunk:{one['chunk_id']}", "rank": one["rank"], "score": round(one["score"], 3)}
        | {key: one[key] for key in ("role", "via", "in_scope") if key in one}
        | {"document": named(one["document"]), "snippet": one["snippet"]}
        for one in answer["results"]
    ]
    return listing(call, answer, "results", results)


def find_entities(call: Call, asked: FindEntities) -> Result:
    answer = call.ask("entities:search", asked.model_dump(by_alias=True, exclude_none=True))
    keys = ("label", "match", *(["chunks"] if asked.scope else []), "mention_degree", "name_degree", "anchor_status")
    items = [
        {"ref": one["ref"], "name": clipped(one["name"], TITLE)}
        | {key: one[key] for key in keys}
        | ({} if one["status"] == "active" else held({"status": one["status"], "became": one["redirect"]}))
        for one in answer["items"]
    ]
    return listing(call, answer, "entities", items)


def counted(item: dict[str, Any]) -> dict[str, Any]:
    """An item of a facet, of any dimension."""
    shares = {key: round(item[key], 3) for key in ("share", "of_item", "specificity", "weight") if item.get(key)}
    if "top_terms" in item:
        return placed(item) | {"chunks": item["chunks"]} | shares
    if "document" in item:
        return item | {"document": named(item["document"])} | shares
    return (named(item) if "title" in item else item) | shares


def facet(call: Call, asked: Facet) -> Result:
    """A page that does not fit is asked for again as long as what fits of it, so that its `next_cursor` goes on from
    the last item shown. One of which nothing fits has none, since that would pass over the whole page."""
    body: dict[str, Any] = {"scope": {"all": []}} | asked.model_dump(by_alias=True, exclude_none=True)
    for _ in range(PAGES):
        answer = call.ask("chunks:facet", body)
        items = [counted(one) for one in answer["items"]]
        result = listing(call, answer, "items", items)
        if not (shown := result.counts["items"]):
            return listing(call, answer | {"next_cursor": None}, "items", items)
        if shown == len(items):
            break
        body["limit"] = shown
    return result


def by_chunk(extract: dict[str, Any]) -> dict[str, Any]:
    """An extract with its text chunk by chunk, so that a statement can be cited by the chunk that makes it."""
    text, starts = extract["text"], extract["starts"]
    ends = [*starts[1:], len(text)]
    pieces = {ref: text[start:end] for ref, start, end in zip(extract["chunks"], starts, ends, strict=True)}
    head = {"document": named(extract["document"]), "complete": extract["complete"], "next": extract["next"]}
    return head | {"text": pieces}


def read(call: Call, asked: Read) -> Result:
    """A text is not cut here, which would drop what was asked for. A tenth of the bound is left for the JSON around it;
    where that takes more, as around many short extracts, the text is asked for again with a smaller budget, so that it
    is navigation that says where to read on; and a second time with less than half in proportion, since the JSON around
    one text does not shrink with it. Navigation cuts one thing, a first chunk longer than the whole budget, and goes on
    after it: of the rest of that chunk the result tells by itself."""
    body, bound = asked.model_dump(by_alias=True, exclude_none=True), call.bound
    most = min(asked.max_chars or bound, bound * 9 // 10)
    for part in (9, 4, 4):  # tenths of the budget in proportion that the next reading would get
        answer = call.ask("chunks:read", body | {"max_chars": most})
        head, counts, successors = sized(answer, bound)
        head |= {key: answer[key] for key in ("chars", "truncated", "left")}
        parts = answer["extracts"]
        if answer["chars"] == most and not parts[0]["complete"] and len(parts[0]["chunks"]) == 1:
            head["cut"] = LONGER
        elif answer["truncated"] and most < (asked.max_chars or bound):
            head["cut"] = SHORT
        content = spelt(head | {"extracts": [by_chunk(one) for one in parts]})
        if len(content) <= bound:
            break
        most = max(1, answer["chars"] * bound * part // (len(content) * 10))
    refs = [listed(ref, one["document"], read=True) for one in parts for ref in one["chunks"]]
    counts |= {"documents": len(parts), "chunks": len(refs), "chars": answer["chars"]}
    ahead = [listed(one["next"], one["document"]) for one in parts if one["next"]]
    return Result(content, counts, once(refs + ahead + successors), answer["basis"])


@dataclass(frozen=True)
class Tool:
    arguments: type[Strict]
    does: str  # the description the model is sent
    call: Callable[[Call, Any], Result]


TOOLS = {
    "search": Tool(
        Search,
        "Find the passages (chunks) that answer a question or hold its words, best first, in the corpus or in a scope."
        " A result is a listing: a chunk, its document and its first 200 characters. What it was found for may stand"
        " after those: read the leading ones whole. When `mode_used` is `lexical` and you asked for another mode, the"
        " ranking is by words alone.",
        search,
    ),
    "read": Tool(
        Read,
        "Read text: chunks by reference, a document, or everything in a scope, one extract per document. Name `refs`, a"
        " `scope` or both. Only a text you were given can be cited for what it says. An extract that is not `complete`"
        " names in `next` the chunk to go on `from`; `left` counts what was not reached; `cut` says what makes"
        " room for more.",
        read,
    ),
    "find_entities": Tool(
        FindEntities,
        "Find the entities (people, organizations, places and whatever types the collection has) that carry a name."
        " Each comes with its `match`: `exact`, `words` (a longer name holds them all) or `prefix`. One thing may"
        " stand under several forms, and two things under one. Take the ones you mean together in one `mentions` clause"
        " of a scope. A `name_degree` far above the `mention_degree` says that `link: any` reaches more chunks.",
        find_entities,
    ),
    "find_nodes": Tool(
        FindNodes,
        "Find the topics (concepts) nearest to a subject, or with `level` 1 or 2 the communities that hold them: the"
        " way in for a subject that has no name. Use what it gives in the `in` clause of a scope. It knows meaning, not"
        " words: where a term is used, `facet` counts under a `text` clause. `concepts` counts a community's topics"
        " among the 50 nearest.",
        find_nodes,
    ),
    "facet": Tool(
        Facet,
        "Count the chunks of a scope over its documents, topics, communities, entities or types of entity. Of each item"
        " `chunks` counts its chunks in the scope, `share` is their part of the scope, and `of_item` the part of the"
        " item that lies in the scope. It makes a list complete where a search shows only the best: go on with"
        " `cursor` until no `next_cursor` comes.",
        facet,
    ),
    "map": Tool(
        Map,
        "Show the top of the collection's map, or with `parent` the parts of a community: of each its size, title,"
        " leading terms, and its entities by type with their `density`, the mentions a chunk; `left_out` says what a"
        " short room left no place for. `borders` are the ties between those shown, the strongest first. The numbers of"
        " a community count a passage once for each of its topics that holds it: `facet` counts passages.",
        map_,
    ),
    "describe": Tool(
        Describe,
        "Say what a topic or a community is about: a text written from its `sources`, whose marks `[n]` number them,"
        " and its leading terms, passages and entities. The first call for a node may take a while; one that comes back"
        " `generating` has its text later. It is a summary: for what the documents say, read them.",
        describe,
    ),
    "neighbors": Tool(
        Neighbors,
        "List what a node is tied to: the communities that border a community and the topics near a topic, the closest"
        " first; the entities named together with an entity, in no order: which of them matter most, `facet` by"
        " `entity` tells in a scope that mentions it.",
        neighbors,
    ),
}


Described = tuple[str, dict[str, Any]]  # what a tool does, and the JSON schema of its arguments


def slim(schema: Any) -> Any:
    """A JSON schema without the titles pydantic writes and the null of a field that may be left out, and with `anyOf`
    for `oneOf`, which fewer servers take."""
    if isinstance(schema, list):
        return [slim(one) for one in schema]
    if not isinstance(schema, dict):
        return schema
    kept = {key: slim(value) for key, value in schema.items() if not (key == "title" and isinstance(value, str))}
    if "oneOf" in kept:
        kept["anyOf"] = kept.pop("oneOf")
    if {"type": "null"} in kept.get("anyOf", []):
        del kept["default"]
        some = [one for one in kept.pop("anyOf") if one != {"type": "null"}]
        kept |= some[0] if len(some) == 1 else {"anyOf": some}
    return kept


def definitions(names: list[str], more: Mapping[str, Described] = MappingProxyType({})) -> list[dict[str, Any]]:
    """The `tools` of a request to the gateway (08 §6), in the order of `names`; `more` is what those of the caller's
    own do and take. The grammar of a scope, most of a definition's length, stands in the first of them that takes one.
    Such a tool is not strict: a scope takes half of what a provider bounds over all the strict ones (docs/agent/04
    §6.3)."""
    tools, first = [], None
    for name in names:
        does, schema = more[name] if name in more else (TOOLS[name].does, TOOLS[name].arguments.model_json_schema())
        schema = slim(schema)
        if scoped := schema["properties"].get("scope"):
            if first:
                del schema["$defs"], scoped["$ref"]
                scoped |= {"type": "object", "description": f"{scoped['description']} Written as in `{first}`."}
            first = first or name
        function = {"name": name, "description": does, "parameters": schema, "strict": not scoped}
        tools.append({"type": "function", "function": function})
    return tools


def told(error: ValidationError) -> str:
    """The first of the fields that are wrong and what each takes, and the form of a scope where one lies in it."""
    found = error.errors(include_url=False, include_context=False, include_input=False)
    said = []
    for one in found[:TOLD]:  # a step in brackets is a clause's form, not a key of what was sent
        steps = [f"[{step}]" if isinstance(step, int) else f".{step}" for step in one["loc"] if str(step)[:1] != "<"]
        says = "should be an object" if one["type"] == "model_type" else one["msg"]
        said.append(clipped(f"{''.join(steps).removeprefix('.') or 'the arguments'}: {says}", 200))
    if len(found) > TOLD:
        said.append(f"and {len(found) - TOLD} more")
    if any("scope" in one["loc"][:2] for one in found):  # of `notes` a command's name comes first
        said.append(FORM)
    return "; ".join(said)


def run(
    navigation: Navigation,
    name: str,
    arguments: dict[str, Any],
    corpus: str,
    reader: Reader,
    bound: int,
    wait: float = 0,
    look: Callable[[], object] = lambda: None,
) -> Result:
    """A call of the tool `name` with the `arguments` a model wrote, whatever its provider enforced: its result, or its
    failure as one, within `bound` characters, which are `LEAST` at the least. `wait` is the seconds that a description
    may take to be written, and `look` is called as it waits: what it raises ends the call."""
    tool = TOOLS[name]
    try:
        asked = tool.arguments.model_validate(arguments)
        result = tool.call(Call(partial(navigation.ask, corpus, reader), bound, wait, look), asked)
        return result if len(result.content) <= bound else failed("too_large", FRAME, bound)
    except ValidationError as error:
        return failed("invalid_arguments", told(error), bound)
    except ApiError as error:
        return failed(error.code, error.message, bound, bool(error.retryable))
