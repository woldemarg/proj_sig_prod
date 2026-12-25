"""The agent's tools over a corpus's graph (13 §7.1; docs/agent/01-toolset-ssd.md §5, §8): of each the definition that a
model is sent, its call of navigation, and the form of its result.

The corpus, the reader and the bound of a result are arguments of every call and stand in no definition, so what the
model writes chooses none of them. The catalogue knows nothing of the loop that calls it: a server of the same tools for
another agent would be its second caller (§6.1).
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from itertools import accumulate
from types import MappingProxyType
from typing import Annotated, Any, Literal

from ig_common.http import ApiError
from ig_common.scope import FORMS, REFERENCES, ChunkRef, ReadRef, Scope, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints, ValidationError

from ig_agent.navigation import Navigation, Reader

LEAST = 1000  # characters: the smallest bound that every result keeps to
RESOLVED = 20  # of the references read as others, how many a result shows, within a quarter of its bound
TITLE = 200  # characters of a document's title in a result
TOLD = 3  # of a call's wrong fields, how many it is told
LONGER = (
    "the chunk is longer than its room, and `next` is the one after it: read it alone with a larger max_chars, or make"
    " fewer calls at once"
)
SHORT = "this call's room ended: fewer calls at once leave more"
FORM = f'a scope is {{"all": [clause, ...]}}, a clause an object with one of the keys {", ".join(FORMS)}'


@dataclass(frozen=True)
class Result:
    """What a call came to: `content`, the JSON a model reads; its sizes by name; the references it gave, each with
    whether its text was given too; what it was computed from; and the code and message of a failure."""

    content: str
    counts: dict[str, int] = field(default_factory=dict)
    refs: list[dict[str, Any]] = field(default_factory=list)
    basis: dict[str, Any] | None = None
    error: dict[str, str] | None = None


Ask = Callable[[str, dict[str, Any]], dict[str, Any]]  # navigation's answer to (path, body), for a corpus and a reader
WHERE = Field(description="The part of the corpus to work in; left out, the whole corpus.")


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
    scope: Annotated[Scope | None, WHERE] = None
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
        Scope | None,
        Field(
            description="Without `refs`, every chunk in it is read; with a document in `refs`, only its chunks in it."
        ),
    ] = None
    from_: Annotated[
        ChunkRef | None,
        Field(alias="from", description="With one document in `refs`, the chunk to begin at: an extract's `next`."),
    ] = None
    around: Annotated[
        int, Field(ge=0, le=3, description="So many chunks before and after each one, joined to it: a table's heading.")
    ] = 0
    max_chars: Annotated[
        int | None, Field(ge=1, description="At most so many characters of text, shared by the documents.")
    ] = None


def listed(ref: str, document: dict[str, Any] | None = None, read: bool = False) -> dict[str, Any]:
    """A reference as a result gave it (`StepRef` of the agent's contract): a chunk by its `document`, or a node."""
    title, of = (document["title"], document["ref"]) if document else (None, None)
    return {"ref": ref, "read": read, "title": title, "document": of}


def once(refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The references in the order given, each as it came first."""
    first: dict[str, dict[str, Any]] = {}
    for one in refs:
        first.setdefault(one["ref"], one)
    return [*first.values()]


def clipped(text: str, most: int) -> str:
    return text if len(text) <= most else f"{text[: most - 1]}…"


def named(document: dict[str, Any]) -> dict[str, Any]:
    return document | {"title": clipped(document["title"], TITLE)}


def sized(answer: dict[str, Any], bound: int) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    """What every answer over a scope opens with: its size and the first references read as others, which take a quarter
    of the bound at the most, since a node may have split into any number; the size as counts; and those others."""
    size, resolved = answer.get("scope_size", {}), answer.get("resolved", [])
    ends = accumulate(len(spelt(one)) + 1 for one in resolved[:RESOLVED])
    first = [one for one, end in zip(resolved, ends, strict=False) if end <= bound // 4]
    head = {key: value for key, value in (("scope_size", size), ("resolved", first)) if value}
    if len(resolved) > len(first):
        head["resolved_in_all"] = len(resolved)
    others = [listed(to) for one in first for to in one["to"]]
    return head, {f"scope_{name}": count for name, count in size.items()}, others


def spelt(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def fitted(head: dict[str, Any], name: str, items: list[dict[str, Any]], bound: int) -> tuple[str, int]:
    """The result `head` with as many of its `items` as keep it within `bound` characters, and their number; one that
    is cut says so, and what makes room."""
    for shown in range(len(items), -1, -1):
        says = f"{shown} of {len(items)} fit: ask in a narrower scope, or make fewer calls at once"
        cut = {"cut": says} if shown < len(items) else {}
        content = spelt(head | cut | {name: items[:shown]})
        if len(content) <= bound:
            break
    return content, shown


def search(ask: Ask, asked: Search, bound: int) -> Result:
    answer = ask("search", asked.model_dump(by_alias=True, exclude_none=True))
    head, counts, successors = sized(answer, bound)
    results: list[dict[str, Any]] = [
        {"chunk_ref": f"chunk:{one['chunk_id']}", "rank": one["rank"], "score": round(one["score"], 3)}
        | {key: one[key] for key in ("role", "via", "in_scope") if key in one}
        | {"document": named(one["document"]), "snippet": one["snippet"]}
        for one in answer["results"]
    ]
    head |= {"mode_used": answer["mode_used"]}
    content, shown = fitted(head, "results", results, bound)
    kept, refs = results[:shown], []
    for one in kept:
        refs += [listed(one["chunk_ref"], one["document"], read=True), *map(listed, one.get("via", []))]
    counts |= {"results": shown, "documents": len({one["document"]["ref"] for one in kept})}
    return Result(content, counts, once(refs + successors), answer["basis"])


def read(ask: Ask, asked: Read, bound: int) -> Result:
    """A text is not cut here, which would drop what was asked for. A tenth of the bound is left for the JSON around it;
    where that takes more, as around many short extracts, the text is asked for again with a smaller budget, so that it
    is navigation that says where to read on; and a second time with less than half in proportion, since the JSON around
    one text does not shrink with it. Navigation cuts one thing, a first chunk longer than the whole budget, and goes on
    after it: of the rest of that chunk the result tells by itself."""
    body = asked.model_dump(by_alias=True, exclude_none=True)
    most = min(asked.max_chars or bound, bound * 9 // 10)
    for part in (9, 4, 4):  # tenths of the budget in proportion that the next reading would get
        answer = ask("chunks:read", body | {"max_chars": most})
        head, counts, successors = sized(answer, bound)
        head |= {key: answer[key] for key in ("chars", "truncated", "left")}
        given = answer["extracts"]
        if answer["chars"] == most and not given[0]["complete"] and len(given[0]["chunks"]) == 1:
            head["cut"] = LONGER
        elif answer["truncated"] and most < (asked.max_chars or bound):
            head["cut"] = SHORT
        order = ("chunks", "complete", "next", "text")
        extracts = [{"document": named(one["document"])} | {key: one[key] for key in order} for one in given]
        content = spelt(head | {"extracts": extracts})
        if len(content) <= bound:
            break
        most = max(1, answer["chars"] * bound * part // (len(content) * 10))
    else:
        return failed("too_large", "the frame of a text alone passes this call's room: make fewer calls at once", bound)
    refs = [listed(ref, one["document"], read=True) for one in given for ref in one["chunks"]]
    counts |= {"documents": len(given), "chunks": len(refs), "chars": answer["chars"]}
    ahead = [listed(one["next"], one["document"]) for one in given if one["next"]]
    return Result(content, counts, once(refs + ahead + successors), answer["basis"])


@dataclass(frozen=True)
class Tool:
    arguments: type[Strict]
    does: str  # the description the model is sent
    call: Callable[[Ask, Any, int], Result]


TOOLS = {
    "search": Tool(
        Search,
        "Find the passages (chunks) that answer a question or hold its words, best first, in the whole corpus or in a"
        " scope. A result is a listing: a chunk's reference, its document and its first 200 characters. Read a chunk"
        " before you say more of it than those state. When `mode_used` is `lexical` and you asked for another mode, the"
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


def failed(code: str, message: str, bound: int, retryable: bool = False) -> Result:
    """A failure as the model reads it: the common error object (10 §7), with what to do about one that may pass."""
    error = {"code": code, "message": clipped(message, min(1000, bound // 2))}  # its quotes may double in JSON
    advice = "It was asked twice. Ask in a narrower scope, or go on with something else and ask again later."
    return Result(spelt({"error": error | ({"do": advice} if retryable else {})}), error=error)


def run(
    navigation: Navigation, name: str, arguments: dict[str, Any], corpus: str, reader: Reader, bound: int
) -> Result:
    """A call of the tool `name` with the `arguments` a model wrote, whatever its provider enforced: its result, or its
    failure as one, within `bound` characters, which are `LEAST` at the least."""
    tool = TOOLS[name]
    try:
        asked = tool.arguments.model_validate(arguments)
        return tool.call(lambda path, body: navigation.ask(corpus, reader, path, body), asked, bound)
    except ValidationError as error:
        return failed("invalid_arguments", told(error), bound)
    except ApiError as error:
        return failed(error.code, error.message, bound, bool(error.retryable))
