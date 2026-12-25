"""The agent's tools over a corpus's graph (13 §7.1; docs/agent/01-toolset-ssd.md §5, §8): of each the definition that a
model is sent, its call of navigation, and the form of its result.

The corpus, the reader and the bound of a result are arguments of every call and stand in no definition, so what the
model writes chooses none of them. The catalogue knows nothing of the loop that calls it: a server of the same tools for
another agent would be its second caller (§6.1).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from ig_common.http import ApiError
from ig_common.scope import REFERENCES, ChunkRef, ReadRef, Scope, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints, ValidationError

from ig_agent.navigation import Navigation, Reader

READINGS = 3  # at most, to bring a reading within its bound
# The forms of a scope's clause by the names pydantic gives them in an error's place, each with the key that makes it.
FORMS = {
    "In": "in",
    "Mentions": "mentions",
    "Text": "text",
    "Dated": "dated",
    "Kind": "kind",
    "AnyOf": "any",
    "Not": "not",
}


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
WHERE = Field(
    description="The part of the corpus to work in: the chunks that satisfy every clause of `all`. Left out, it is the"
    " whole corpus."
)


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
            description="Without `refs`, the text of every chunk that satisfies the clauses of `all`; with a document"
            " in `refs`, only its chunks that do."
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


def sized(answer: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    """What every answer over a scope opens with: its size and the references read as others, the same as counts, and
    those others."""
    head = {key: answer[key] for key in ("scope_size", "resolved") if answer.get(key)}
    counts = {f"scope_{name}": count for name, count in answer.get("scope_size", {}).items()}
    return head, counts, [listed(to) for one in answer.get("resolved", []) for to in one["to"]]


def spelt(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def fitted(head: dict[str, Any], name: str, items: list[dict[str, Any]], bound: int, less: str) -> tuple[str, int]:
    """The result `head` with as many of its `items` as keep it within `bound` characters, and their number; one that
    is cut says so, and `less` is how to ask for less."""
    for shown in range(len(items), -1, -1):
        cut = {"cut": f"The rest did not fit: {less}."} if shown < len(items) else {}
        content = spelt(head | {"of": len(items), "shown": shown} | cut | {name: items[:shown]})
        if len(content) <= bound:
            break
    return content, shown


def search(ask: Ask, asked: Search, bound: int) -> Result:
    answer = ask("search", asked.model_dump(by_alias=True, exclude_none=True))
    head, counts, successors = sized(answer)
    results = [
        {"chunk_ref": f"chunk:{one['chunk_id']}", "rank": one["rank"], "score": round(one["score"], 3)}
        | {key: one[key] for key in ("role", "via", "in_scope", "document", "snippet") if key in one}
        for one in answer["results"]
    ]
    head |= {"mode_used": answer["mode_used"]}
    content, shown = fitted(head, "results", results, bound, "ask with a smaller k, or in a narrower scope")
    kept, refs = results[:shown], []
    for one in kept:
        refs += [listed(one["chunk_ref"], one["document"]), *map(listed, one.get("via", []))]
    counts |= {"results": shown, "documents": len({one["document"]["ref"] for one in kept})}
    return Result(content, counts, refs + successors, answer["basis"])


def read(ask: Ask, asked: Read, bound: int) -> Result:
    """A text is not cut here, which would drop what was asked for. A tenth of the bound is left for the JSON around it;
    where that takes more, as around many short extracts, the text is asked for again with a smaller budget, so that it
    is navigation that says where to read on."""
    body = asked.model_dump(by_alias=True, exclude_none=True)
    most = min(asked.max_chars or bound, bound * 9 // 10)
    for _ in range(READINGS):
        answer = ask("chunks:read", body | {"max_chars": most})
        head, counts, successors = sized(answer)
        head |= {key: answer[key] for key in ("chars", "truncated", "left")}
        order = ("document", "chunks", "complete", "next", "text")
        content = spelt(head | {"extracts": [{key: one[key] for key in order} for one in answer["extracts"]]})
        if len(content) <= bound:
            break
        most = max(1, answer["chars"] * bound * 9 // (len(content) * 10))
    refs = [listed(ref, one["document"], read=True) for one in answer["extracts"] for ref in one["chunks"]]
    counts |= {"documents": len(answer["extracts"]), "chunks": len(refs), "chars": answer["chars"]}
    return Result(content, counts, refs + successors, answer["basis"])


@dataclass(frozen=True)
class Tool:
    arguments: type[Strict]
    does: str  # the description the model is sent
    call: Callable[[Ask, Any, int], Result]
    strict: bool = False  # not with a scope, which takes half of what a provider bounds (docs/agent/04 §6.3)


TOOLS = {
    "search": Tool(
        Search,
        "Find the passages (chunks) that answer a question or hold its words, best first, in the whole corpus or in a"
        " scope. A result is a listing: a chunk's reference, its document and its first 200 characters. Read a chunk"
        " before you say what it states. When `mode_used` is `lexical` and you asked for another mode, the ranking is"
        " by words alone.",
        search,
    ),
    "read": Tool(
        Read,
        "Read text: chunks by reference, a document, or everything in a scope, one extract per document. Name `refs`, a"
        " `scope` or both. Only what you have read can be cited for what it says. An extract that is not `complete`"
        " names in `next` the chunk to go on `from`; `left` counts what the budget did not reach.",
        read,
    ),
}


def slim(schema: Any) -> Any:
    """A JSON schema without the titles pydantic writes, and without the null of a field that may be left out."""
    if isinstance(schema, list):
        return [slim(one) for one in schema]
    if not isinstance(schema, dict):
        return schema
    kept = {key: slim(value) for key, value in schema.items() if not (key == "title" and isinstance(value, str))}
    if {"type": "null"} in kept.get("anyOf", []):
        del kept["default"]
        some = [one for one in kept.pop("anyOf") if one != {"type": "null"}]
        kept |= some[0] if len(some) == 1 else {"anyOf": some}
    return kept


def definitions(names: list[str]) -> list[dict[str, Any]]:
    """The `tools` of a request to the gateway (08 §6), in the order of `names`."""
    tools = [(name, TOOLS[name]) for name in names]
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": tool.does,
                "parameters": slim(tool.arguments.model_json_schema()),
                "strict": tool.strict,
            },
        }
        for name, tool in tools
    ]


def told(error: ValidationError) -> str:
    """The fields that are wrong and what each takes. A scope's clause was tried as every form of the grammar: it is
    told as the form whose key it holds, or, when it holds the key of none, once, by the keys it may."""
    found = error.errors(include_url=False, include_context=False, include_input=False)
    forms = {one["loc"][: n + 1] for one in found for n, step in enumerate(one["loc"]) if step in FORMS}
    unmet = {one["loc"][:-1] for one in found if one["type"] == "missing"}
    unmet |= {one["loc"] for one in found if one["type"] == "model_type"}
    said = []
    for one in found:
        loc, says = one["loc"], one["msg"]
        if form := next((loc[:n] for n in range(len(loc) + 1) if loc[:n] in forms & unmet), None):
            tried = [name for name in FORMS if (*form[:-1], name) in forms]
            if any((*form[:-1], name) not in unmet for name in tried):
                continue
            loc, says = form[:-1], f"takes one of the keys {', '.join(FORMS[name] for name in tried)}"
        steps = [f"[{step}]" if isinstance(step, int) else f".{step}" for step in loc if step not in FORMS]
        said.append(f"{''.join(steps).removeprefix('.')}: {says}")
    return "; ".join(dict.fromkeys(said))


def failed(code: str, message: str, details: dict[str, Any] | None = None, retryable: bool = False) -> Result:
    """A failure as the model reads it: the common error object (10 §7), with what to do about one that may pass."""
    error: dict[str, Any] = {"code": code, "message": message}
    if details:
        error["details"] = details
    if retryable:
        error["do"] = "It was asked twice. Narrow the scope, or go on with something else and ask again later."
    return Result(spelt({"error": error}), error={"code": code, "message": message})


def run(
    navigation: Navigation, name: str, arguments: dict[str, Any], corpus: str, reader: Reader, bound: int
) -> Result:
    """A call of the tool `name` with the `arguments` a model wrote, whatever its provider enforced: its result, within
    `bound` characters, or its failure as one."""
    tool = TOOLS[name]
    try:
        asked = tool.arguments.model_validate(arguments)
        return tool.call(lambda path, body: navigation.ask(corpus, reader, path, body), asked, bound)
    except ValidationError as error:
        return failed("invalid_arguments", told(error))
    except ApiError as error:
        return failed(error.code, error.message, error.details, bool(error.retryable))
