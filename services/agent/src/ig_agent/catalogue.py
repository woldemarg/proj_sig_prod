"""The agent's tools over a corpus's graph (13 §7.1; docs/agent/01-toolset-ssd.md §5, §8): of each the definition that a
model is sent, its call of navigation, and the form of its result.

The corpus, the reader and the bound of a result are arguments of every call and stand in no definition, so what the
model writes chooses none of them. The catalogue knows nothing of the loop that calls it: a server of the same tools for
another agent would be its second caller (§6.1).
"""

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from contextvars import copy_context
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from itertools import accumulate, batched, chain, product, zip_longest
from math import prod
from types import MappingProxyType
from typing import Annotated, Any, Literal

from ig_common.forms import CYRILLIC
from ig_common.http import ApiError
from ig_common.scope import BESIDE, CLAUSES, FORMS, REFERENCES, ChunkRef, Label, ReadRef, Scope, Strict, parts, sendable
from pydantic import AfterValidator, Field, StringConstraints, ValidationError, WrapValidator

from ig_agent.navigation import AT_ONCE, Navigation, Reader
from ig_agent.nodes import (
    CARDS,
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
    advised,
    clipped,
    ending,
    failed,
    fitted,
    given,
    held,
    leading,
    listed,
    listing,
    named,
    once,
    sized,
    spelt,
)
from ig_agent.transcript import storable

MENDED = 4  # times that a call's shapes are set right: a scope is no deeper
POSED = re.compile(r"^(?=[ \t]*(?:#|\[(?:chunk|entity|concept|community|document):))", re.MULTILINE)
PAGES = 3  # times that a facet's page is asked for, each shorter than the one that did not fit
TOLD = 3  # of a call's wrong fields, how many it is told
LONGER = (
    "the chunk is longer than its room, and `next` is the one after it: read it alone with a larger max_chars, or make"
    " fewer calls at once"
)
SHORT = "this call's room ended: fewer `refs`, or fewer calls at once, leave more for each"
FRAME = "what stands around the answer alone passes this call's room: make fewer calls at once"
THERE = (
    'Next call: `read` with a `scope` alone, {{"all": [{{"mentions": [{refs}]}}]}},'
    " with the `ref` of each that you need: it gives every passage that names any of them."
)
ONWARD = (
    "Not finished: {left} passages of this scope are left. Next call: `read` with the same `scope`, which gives those"
    " that follow."
)
MANY = (
    "{left} passages of this scope are left, too many to read one after another. Narrow it with one more clause, or"
    " `search` in it for the leading ones."
)
READ_ALL = (
    "Passages in this scope: {chunks}. You have read all of them: their text stands above, or what it says in your"
    " notes."
)
ABOVE = "you have read the others too"
PARTS = (
    "Only a part of each passage is shown. Next call: `read` with the `refs` of those that may speak of what you look"
    " for: each comes with what stands around it in its document, a short one whole."
)
DATED = (
    "Where what you have read gives one thing values of different dates, the first sentence of your answer, before any"
    ' list, gives the newest value with its date and then the earlier: "As of 2024-03-05 it is 40 [chunk:1203]; a'
    ' report of 2023-01-09 gave 35 [chunk:88]."'
)
FAR = 4  # times what a reading gives that has its step to itself: a scope with more is not read to its end
SEVERAL = re.compile(r"(?:^|\s)OR(?=\s|$)")  # what stands between the things that one query looks for
JOINS = re.compile(r'(?<![^\s()"])(?:AND|OR)(?![^\s()"])')  # the words that a model joins them with
SOUGHT = 12  # of them, how many a search looks for
SIGNS = re.compile(r'"[^"]*"|[()]|[^\s()"]+')  # of a query with an `AND`: a phrase, a bracket, a word
WAYS = 400  # things at most that brackets are multiplied out to: more than a query has room to name one by one
TOKEN = re.compile(r"\w(?:[\w./'’-]*\w)?")  # a word, or a designation with its signs
PHRASE = 4  # words of a name: a text with more is a sentence, and no thing to look for
SUCH = '{"all": [{"mentions": ["entity:5512"]}]}'  # a scope, for a tool that is not told the grammar of one
FORM = f'a scope is {{"all": [clause, ...]}}, a clause an object with one of the keys {", ".join(FORMS)}'


def stem(word: str) -> str:
    """What a `word` begins with in most of its forms: it less its last third, where the endings are, but for a short
    one, of which a Cyrillic word changes its last letter, and a designation, which has other signs than letters."""
    letters = re.sub("['’-]", "", word)
    plain = len(letters) > (3 if CYRILLIC.search(word) else 4) and letters.isalpha()
    return word[: len(word) - len(word) // 3] if plain else word


def tiny(word: str) -> bool:
    """Whether no scope can ask for the `word`."""
    return sum(map(str.isalnum, word)) < 3


def stems(name: str) -> list[str]:
    """What the words begin with that a passage holds which speaks of this `name`: each of its own, but the tiny ones.
    None, of a sentence."""
    words = [word for word in TOKEN.findall(name) if not tiny(word)]
    return [stem(word) for word in words] if len(words) <= PHRASE else []


def apart(item: Any) -> list[str]:
    """The stems of an item that is a name of several words and no more. A list is none, and neither is one with a tiny
    word that says which it is, a number or a capital, since the scope would then ask for less than that."""
    if not isinstance(item, str) or len(item.split()) < 2 or re.search("[,;]", item):
        return []
    return stems(item) if all(word.islower() for word in TOKEN.findall(item) if tiny(word)) else []


def worded(clause: Any) -> list[Any]:
    """The clauses that say what a clause `text` means which has names of several words among its items. It asks for any
    of its items, and of a name for each word: x, or both a and b, is x or a, and x or b."""
    items = clause.get("text") if isinstance(clause, dict) else None
    if not isinstance(items, list):
        return [clause]
    each = [apart(item) or [item] for item in items]
    return [clause | {"text": list(one)} for one in product(*each)] if prod(map(len, each)) < CLAUSES else [clause]


def whole(given: Any, read: Callable[[Any], Scope]) -> Scope:
    """The scope that is meant by a clause by itself, or by a list of words that has a name of several: models write
    them so, whatever the schema says. What is wrong is told of the scope as it was sent."""
    scope = {"all": [given]} if isinstance(given, dict) and given and "all" not in given else given
    if isinstance(scope, dict) and isinstance(scope.get("all"), list):
        said = [one for clause in scope["all"] for part in parts(clause) for one in worded(part)]  # as it is read
        if len(said) < CLAUSES:  # so that one more has room, by which a scope is read on
            with suppress(ValidationError):
                return read(scope | {"all": said})
    return read(scope)


def mended(read: Callable[[Any], object], given: dict[str, Any]) -> dict[str, Any]:
    """The arguments with their shapes set right where `read` does not take them and their meaning is plain. A model may
    know a tool's fields and not their shapes, the less the smaller it is, and a refusal costs it a reply or the
    thread."""
    for _ in range(MENDED):
        try:
            read(given)
        except ValidationError as error:
            given, before = reshaped(given, error), given
            if given != before:
                continue
        break
    return given


def reshaped(given: dict[str, Any], error: ValidationError) -> dict[str, Any]:
    """The arguments with each wrong shape set right that `error` found: one thing in the place of a list of it, a value
    under its own key once more, `{"text": {"text": ["a"]}}`, with what a clause says beside it, a result's item for its
    reference, JSON written as a text, and a clause that asks for nothing which the call does not ask for beside it.
    What is wrong otherwise is left as it is."""
    given = deepcopy(given)
    for one in reversed(error.errors(include_url=False, include_context=False)):  # the last first: a list may grow
        outer: Any = None  # what holds the `holder` of a wrong value, `held`
        holder: Any = None
        held: Any = given
        of: Any = None  # the key of the list that holds an item
        key: Any = None
        for step in one["loc"]:  # those that are not in what was sent name a form: a command, a clause
            if (isinstance(held, dict) and step in held) or (isinstance(held, list) and step in range(len(held))):
                outer, holder, held, of, key = holder, held, held[step], key, step
        if holder is None:
            continue
        takes = {"list_type": list, "model_type": dict, "string_type": str}.get(one["type"])
        if takes in (list, dict) and isinstance(meant := meaning(held), takes):
            holder[key] = meant
        elif one["type"] == "clause" and isinstance(held, dict) and held.items() <= given.items():
            del holder[key]
        elif takes is list and isinstance(held, dict) and key in held:
            if all(holder[name] == held[name] for name in holder.keys() & held.keys() - {key}):  # else two meanings
                del holder[key]
                holder |= held
        elif takes is list:
            holder[key] = [held]
        elif takes is str and isinstance(holder, list):
            inner = held.get(of, held.get("ref")) if isinstance(held, dict) else held  # a result's item has its `ref`
            beside = {name: held[name] for name in BESIDE if name in held} if isinstance(held, dict) else {}
            if isinstance(inner, str | list) and all(outer.get(name, one) == one for name, one in beside.items()):
                holder[key : key + 1] = [inner] if isinstance(inner, str) else inner
                outer |= beside
    return given


def meaning(text: Any) -> Any:
    """What a text of a model's says as JSON, if it is that and can be kept."""
    try:
        return storable(json.loads(text))
    except ValueError, TypeError, RecursionError:
        return None


Scoped = Annotated[Scope, WrapValidator(whole)]
WHERE = Field(description="The part of the corpus to work in; left out, the whole corpus.")
KEPT = Field(min_length=1, max_length=25, description="Only entities of these types.")


class Search(Strict):
    query: Annotated[
        str,
        StringConstraints(min_length=1, max_length=2000),
        AfterValidator(sendable),
        Field(
            description="A question or its key words, in the language of the texts. Several things at once, each looked"
            " for by itself: `first name OR second name OR third`."
        ),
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
            " anywhere."
        ),
    ] = None
    k: Annotated[int, Field(ge=1, le=100, description="How many chunks to return.")] = 10


class Read(Strict):
    refs: Annotated[
        list[ReadRef] | None,
        Field(
            min_length=1,
            max_length=REFERENCES,
            description="Chunks, or documents to read from their beginning, as a result gave them. Leave it out to read"
            " all that a `scope` holds.",
        ),
    ] = None
    scope: Annotated[
        Scoped | None,
        Field(
            description="Alone, all of it is read, such as every chunk that names an entity. With a document in `refs`,"
            " only its chunks in it."
        ),
    ] = None
    from_: Annotated[
        ChunkRef | None,
        Field(alias="from", description="With one document in `refs`, the chunk to begin at: an extract's `next`."),
    ] = None
    around: Annotated[
        int | None,
        Field(
            ge=0,
            le=3,
            description="So many chunks before and after each. Left out, 3 for `refs`, a short document whole, and none"
            " for a `scope`.",
        ),
    ] = None
    max_chars: Annotated[int | None, Field(ge=1, description="At most so many characters of text.")] = None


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
            " by the 200 characters nearest what the scope asks for."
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


def things(query: str) -> list[str]:
    """What a query looks for: the things that an `OR` stands between, or the whole of it; brackets are read only
    beside an `AND`."""
    signs = SIGNS.findall(query)
    named_in = conjoined(signs) if "AND" in signs else map(str.strip, SEVERAL.split(query))
    return [*dict.fromkeys(filter(None, named_in))] or [query]


def conjoined(signs: list[str]) -> list[str]:
    """The things of a query that holds an `AND`, in turn from each of its alternatives: brackets are read first, then
    `AND`, which stands also between what is merely side by side, then `OR`. The words that it joins are one thing. Of
    two brackets that are joined the first words of both come first, so that each word is looked for early. A bracket
    that is not closed ends with the query, and one that closes none is passed over."""
    opened = [[[""]]]  # of the query and of each bracket that is open: its alternatives, each the things it comes to
    for sign in signs + [")"] * signs.count("("):
        if sign == "(":
            opened.append([[""]])
        elif sign == "OR":
            opened[-1].append([""])
        elif sign != "AND" and (sign != ")" or len(opened) > 1):
            more = [*filter(None, chain.from_iterable(opened.pop()))][:WAYS] or [""] if sign == ")" else [sign]
            ways = sorted(product(enumerate(opened[-1][-1]), enumerate(more)), key=lambda way: way[0][0] + way[1][0])
            opened[-1][-1] = [f"{before} {after}".strip() for (_, before), (_, after) in ways[:WAYS]]
    return [thing for turn in zip_longest(*opened[0], fillvalue="") for thing in turn]


def one_thing(query: str) -> str:
    """A reader's words as one thing to look for: what a model joins several with is a word there."""
    return JOINS.sub(lambda word: word[0].lower(), query)


def way_on(by: str, items: list[dict[str, Any]]) -> str:
    """How to go on from the `items` of a listing by chunk or by entity; the entities may be many, and two show how."""
    if by == "entity" and items:
        return THERE.format(refs=", ".join([f'"{one["ref"]}"' for one in items[:2]] + ["…"] * (len(items) > 2)))
    return PARTS if by == "chunk" and items else ""


def search(call: Call, asked: Search) -> Result:
    """Each of the things that a query names is looked for by itself, since one search for all of them finds what is
    near to none; the best of each come first, and each result says what it was found `for`. They are asked for in as
    many requests as the client has places, at once and in equal parts, since navigation reads its vectors once for the
    things of a request; each request runs in a copy of the call's context, as the calls of a reply do. Of those that
    were left out it names as many as the query itself has room for: joined words stand in many things, and in one
    query once. With cards the topics are told in the room that the passages leave, and take no passage's: each
    passage's and those that hold the most of them, or each passage's alone."""
    body = asked.model_dump(by_alias=True, exclude_none=True, exclude={"query"})
    named_in = things(asked.query)
    several = len(named_in) > 1
    if asked.scope is None or asked.mode != "bridge":  # where it means nothing and is refused
        body.pop("reach", None)
    if several:
        body["k"] = max(2, asked.k // len(named_in))
    sought = named_in[:SOUGHT]

    def looked_for(some: tuple[str, ...]) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = call.ask("search:batch", body | {"queries": some})["answers"]
        return found

    with ThreadPoolExecutor(AT_ONCE) as requests:
        parts = batched(sought, -(-len(sought) // AT_ONCE), strict=False)
        asked_for = [requests.submit(copy_context().run, looked_for, some) for some in parts]
        answers = [one for part in asked_for for one in part.result()]
    found = dict[int, dict[str, Any]]()
    for at in zip_longest(*[answer["results"] for answer in answers]):
        for thing, one in zip(named_in, at, strict=False):
            if one and one["chunk_id"] not in found:
                found[one["chunk_id"]] = one | ({"for": thing} if several else {})
    ends = accumulate(len(thing) + len(" OR ") for thing in named_in[SOUGHT:])
    fit = SOUGHT + sum(end <= len(asked.query) for end in ends)
    rest = [*named_in[SOUGHT:fit], *([f"… and {len(named_in) - fit} more"] if fit < len(named_in) else [])]
    left: dict[str, Any] = {"not_looked_for": rest} if rest else {}

    def told(lain: bool, **more: Any) -> Result:
        results = [
            {"ref": f"chunk:{one['chunk_id']}", "rank": one["rank"], "score": round(one["score"], 3)}
            | {key: one[key] for key in ("for", "role", "via", "in_scope") if key in one}
            | ({"in": one["topics"][0]["ref"]} if lain and one["topics"] else {})
            | {"document": named(one["document"]), "snippet": one["snippet"]}
            for one in found.values()
        ]
        result = listing(call, answers[0], "results", results, then=way_on("chunk", results), **left, **more)
        of = [{"document": one["document"], "text": {one["ref"]: one["snippet"]}} for one in results]
        return replace(result, excerpts=of[: result.counts["results"]])

    plain = told(False)
    if not call.cards:
        return plain
    shown = plain.counts["results"]
    topics = {"topics": leading(one["topics"] for one in [*found.values()][:shown])}
    richer = (told(True, **held(more)) for more in (topics, {}))
    return next((one for one in richer if one.counts["results"] == shown), plain)


def find_entities(call: Call, asked: FindEntities) -> Result:
    answer = call.ask("entities:search", asked.model_dump(by_alias=True, exclude_none=True))
    keys = ("label", "match", *(["chunks"] if asked.scope else []), "mention_degree", "name_degree", "anchor_status")
    items = [
        {"ref": one["ref"], "name": clipped(one["name"], TITLE)}
        | {key: one[key] for key in keys}
        | ({} if one["status"] == "active" else held({"status": one["status"], "became": one["redirect"]}))
        for one in answer["items"]
    ]
    return listing(call, answer, "entities", items, then=way_on("entity", items))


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
        result = listing(call, answer, "items", items, then=way_on(asked.by, items))
        if not (shown := result.counts["items"]):
            return listing(call, answer | {"next_cursor": None}, "items", items)
        if shown == len(items):
            break
        body["limit"] = shown
    return replace(result, more_from=call.bound + 1) if body["limit"] < asked.limit else result


def passages(results: Iterable[Result]) -> list[str]:
    """The texts that `results` gave as rows of plain text, by document: its title, and its chunks in their order, each
    under its reference, in the longest form that it was given in. A line of a text that begins as one of these rows
    does is quoted, so that no text of the collection stands there as another document's."""
    documents = dict[str, tuple[dict[str, Any], dict[str, str]]]()
    for one in (one for result in results for one in result.extracts):
        _, texts = documents.setdefault(one["document"]["ref"], (one["document"], {}))
        texts |= {ref: max(text, texts.get(ref, ""), key=len) for ref, text in one["text"].items()}
    rows = list[str]()
    for of, texts in documents.values():
        about = ", ".join(filter(None, (of["ref"], of["date"], of["kind"])))
        rows.append(f"## {' '.join(of['title'].split())} ({about})")
        for ref in sorted(texts, key=lambda ref: int(ref.removeprefix("chunk:"))):
            rows.append(f"[{ref}] {POSED.sub('> ', texts[ref])}")
    return rows


def by_chunk(extract: dict[str, Any], lain: bool = False) -> dict[str, Any]:
    """An extract with its text chunk by chunk, so that a statement can be cited by the chunk that makes it; `lain`,
    with the topic that holds the most of it."""
    text, starts = extract["text"], extract["starts"]
    ends = [*starts[1:], len(text)]
    pieces = {ref: text[start:end] for ref, start, end in zip(extract["chunks"], starts, ends, strict=True)}
    head = {"document": named(extract["document"]), "complete": extract["complete"], "next": extract["next"]}
    return head | ({"in": extract["topics"][0]["ref"]} if lain and extract["topics"] else {}) | {"text": pieces}


def missed(refs: list[str], extracts: list[dict[str, Any]]) -> bool:
    """Whether a reading of the chunks `refs` ended before any of them, in what stands before one."""
    of_chunks = refs and all(ref.startswith("chunk:") for ref in refs)
    return bool(of_chunks and extracts and not {*refs} & {*extracts[0]["chunks"]})


def dated(parts: list[dict[str, Any]], bound: int) -> str:
    """What to do with values of different dates, where one of the texts `parts` has a date."""
    return advised(DATED, bound) if any(one["document"]["date"] for one in parts) else ""


def already_read(call: Call, answer: dict[str, Any]) -> Result:
    """A scope of which the context holds every passage, from navigation's reading of it as it was asked for: its size,
    and its passages by document without their text a second time. A reading that says only that nothing is left a model
    of modest size takes for a thing that is nowhere, and looks for it elsewhere or gives up (13 §7.1)."""
    (head, counts, others), parts, size = sized(answer, call.bound), answer["extracts"], answer["scope_size"]
    items = [{"document": named(one["document"]), "chunks": one["chunks"]} for one in parts]
    then = f"{READ_ALL.format(**size)} {dated(parts, call.bound)}".rstrip()
    content, shown = fitted(head, "already_read", items, call.bound - len(ending(then)), ABOVE)
    refs = once([listed(ref, one["document"]) for one in parts[:shown] for ref in one["chunks"]] + others)
    return Result(content, counts | {"already_read": size["chunks"]}, refs, answer["basis"], then=then)


def read(call: Call, asked: Read) -> Result:
    """A text is not cut here, which would drop what was asked for. A tenth of the bound is left for the JSON around it;
    where that takes more, as around many short extracts, the text is asked for again with a smaller budget, so that it
    is navigation that says where to read on; and a second time with less than half in proportion, since the JSON around
    one text does not shrink with it. Navigation cuts one thing, a first chunk longer than the whole budget, and goes on
    after it: of the rest of that chunk the result tells by itself, and its extract is marked `cut`. A scope alone is
    read on from call to call: what the context `had` of it is left out, and where that is all of it, the result names
    them as `already_read`. Where the first passage asked for has no room beside what stands around it, it is read
    without that. With cards the topics are told in the room that the text leaves, as a search tells them."""
    alone = asked.scope is not None and not asked.refs
    body: dict[str, Any] = {"around": 0 if alone else 3} | asked.model_dump(by_alias=True, exclude_none=True)
    bound, clauses, had = call.bound, body["scope"]["all"] if alone else [], [*call.had] if alone else []
    spare = CLAUSES - len(clauses)  # ponytail: a context that they do not hold is not read on, but narrowed

    def ask(most: int) -> dict[str, Any]:
        while True:
            above = [{"not": {"in": [*some]}} for some in batched(had, REFERENCES, strict=False)][:spare]
            scope = {"scope": {"all": clauses + above}} if above else {}
            try:
                return call.ask("chunks:read", body | scope | {"max_chars": most})
            except ApiError as error:
                gone = {*had} & {*(error.details or {}).get("refs", [])}  # retired since, which no scope takes
                if error.code != "not_found" or not gone:
                    raise
            had[:] = [ref for ref in had if ref not in gone]

    most, more_from = min(asked.max_chars or bound, bound * 9 // 10), None
    for part in (9, 4, 4):  # tenths of the budget in proportion that the next reading would get
        answer = ask(most)
        if had and not answer["extracts"]:  # nothing of it is unread: what it holds, as it was asked for
            whole = call.ask("chunks:read", body | {"max_chars": most, "around": 0})  # and no more than that
            if whole["extracts"]:
                return already_read(call, whole)
        if asked.around is None and body["around"] and missed(asked.refs or [], answer["extracts"]):
            body["around"] = 0
            answer = ask(most)
        head, counts, successors = sized(answer, bound)
        head |= {key: answer[key] for key in ("chars", "truncated", "left")}
        parts = answer["extracts"]
        then, left, some = "", answer["left"]["chunks"], sum(len(one["chunks"]) for one in parts)
        roomier, onward = most < (asked.max_chars or bound), alone and left and len(had) <= spare * REFERENCES
        extracts = [by_chunk(one) for one in parts]
        if answer["chars"] == most and not parts[0]["complete"] and len(parts[0]["chunks"]) == 1:
            head["cut"] = LONGER
            extracts[0]["cut"] = True
        elif alone and left:
            near = left * bound <= FAR * some * (call.full or bound)
            then = (ONWARD if onward and near else MANY).format(left=left)
        elif answer["truncated"] and roomier:
            head["cut"] = SHORT
        then = then or dated(parts, bound)
        more_from = 0 if onward else bound + 1 if "cut" in head and roomier else None
        content = spelt(head | {"extracts": extracts})
        if (size := len(content) + len(ending(then))) <= bound:
            break
        most = max(1, answer["chars"] * bound * part // (size * 10))
    topical = list[dict[str, Any]]()
    if call.cards:
        marks = [{key: one[key] for key in one if key == "cut"} for one in extracts]
        lain = [by_chunk(one, True) | cut for one, cut in zip(parts, marks, strict=True)]
        for more in ({"topics": leading(one["topics"] for one in parts)}, {}):
            richer = spelt(head | held(more) | {"extracts": lain})
            if len(richer) + len(ending(then)) <= bound:
                content, topical = richer, [*given(lain), *given(more)]
                break
    refs = [listed(ref, one["document"], read=True) for one in parts for ref in one["chunks"]]
    counts |= {"documents": len(parts), "chunks": len(refs), "chars": answer["chars"]}
    counts |= {"left": left} if alone and left else {}
    ahead = [listed(one["next"], one["document"]) for one in parts if one["next"]]
    ahead += [listed(ref) for ref in asked.refs or [] if ref.startswith("chunk:")]  # those that had no room
    refs = once(refs + ahead + successors + topical)
    return Result(content, counts, refs, answer["basis"], extracts=extracts, more_from=more_from, then=then)


@dataclass(frozen=True)
class Tool:
    arguments: type[Strict]
    does: str  # the description the model is sent
    call: Callable[[Call, Any], Result]


TOOLS = {
    "search": Tool(
        Search,
        "Find the passages (chunks) that answer a question or hold its words, best first. A result is a listing: a"
        " chunk, its document and the 200 characters nearest your words. More may stand beside them: read the leading"
        " ones whole. A `mode_used` of `lexical` is a ranking by words alone.",
        search,
    ),
    "read": Tool(
        Read,
        "Read text: chunks by reference, a document, or everything in a scope, one extract per document. Only a text"
        " you were given can be cited for what it says. An extract that is not `complete` names in `next` the chunk to"
        " go on `from`; `left` counts what was not reached; `cut` says what makes room for more.",
        read,
    ),
    "find_entities": Tool(
        FindEntities,
        "Find the entities (people, places and whatever types the collection has) that carry a name. Each comes with"
        " its `match`: `exact`, `words` (a longer name holds them all) or `prefix`. One thing may stand under several"
        " forms, and two things under one. Take the ones you mean together in one `mentions` clause of a scope. A"
        " `name_degree` far above the `mention_degree` says that `link: any` reaches more chunks.",
        find_entities,
    ),
    "find_nodes": Tool(
        FindNodes,
        "Find the topics (concepts) in which the best passages for a subject lie, or with `level` 1 or 2 the"
        " communities that hold them: the way in for a subject that has no name. Use what it gives in the `in` clause"
        " of a scope. `score` is a node's share of the best passages, 50 at the most; `concepts` counts a"
        " community's topics that hold one. Where a term is used, `facet` counts under a `text` clause.",
        find_nodes,
    ),
    "facet": Tool(
        Facet,
        "Count the chunks of the whole corpus, or of a `scope`, over its documents, topics, communities, entities or"
        ' types of entity. Every entity of a type: {"by": "entity", "labels": ["person"]}. Of each item `chunks` counts'
        " its chunks in the scope, `share` is their part of the scope, and `of_item` the part of the item that lies in"
        " the scope. It makes a list complete where a search shows only the best: go on with `cursor` until no"
        " `next_cursor` comes.",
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
        kept.pop("default", None)
        some = [one for one in kept.pop("anyOf") if one != {"type": "null"}]
        kept |= some[0] if len(some) == 1 else {"anyOf": some}
    return kept


# What the description of a tool that gives passages says of their topics, where a result has them.
LAIN = (
    "Where the room holds them, each {part} comes with `in`, the topic that it lies in, and the result with `topics`,"
    " the three that hold the most of what it shows, each with the community above it."
)
# The tools that say more where a listed node comes with its card, and a passage with its topic, as a profile's
# `context.cards` has it.
CARDED: dict[str, Described] = {
    "find_nodes": (f"{TOOLS['find_nodes'].does} {CARDS}", FindNodes.model_json_schema()),
    "search": (f"{TOOLS['search'].does} {LAIN.format(part='passage')}", Search.model_json_schema()),
    "read": (f"{TOOLS['read'].does} {LAIN.format(part='extract')}", Read.model_json_schema()),
}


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
                scoped |= {"type": "object", "description": f"{scoped['description']} Written as in `{first}`: {SUCH}"}
            first = first or name
        function = {"name": name, "description": does, "parameters": schema, "strict": not scoped}
        tools.append({"type": "function", "function": function})
    return tools


QUOTED = re.compile(r"(?<!`)`{1,2}[^`\n]+`{1,2}(?!`)")  # code inside a line, and no block of it


def writes(tools: list[dict[str, Any]]) -> Callable[[str], bool]:
    """What tells whether a text writes out a call of one of the `tools`, which nothing runs: a tool's name with an
    argument of its own, a line that begins with a tool's name and an object, or an object that names a tool and its
    arguments; and a tag of calls that opens any, since a model makes tools up too. A tool's name in a sentence is none,
    and a call that is set as code inside a line is told of; but one that is the whole of the last line, as a model
    copies it from its log, is written."""
    own = {one["function"]["name"]: "|".join(one["function"]["parameters"]["properties"]) for one in tools}
    names = "|".join(own)
    called = "|".join(
        rf"""{name}(?:\(\s*(?:{keys})\s*=|["']?\s*+(?:[:(]\s*+)?\{{\s*["'](?:{keys})["']\s*:)"""
        for name, keys in own.items()
    )
    forms = (
        rf"(?<![\w.])(?:(?:default_api|functions)\.)?(?:{called})",  # as code of some models has it
        rf"""^[ \t]*+(?:{names})\s*+\{{\s*["']\w+["']\s*:""",  # an argument may be made up where its line is a call
        rf"""<\|?(?:tool_calls?|tool_code|function_calls?)\|?>\s*+(?:[\[{{]\s*["'{{]|<(?!/)|(?:{names})\s*[\n({{<])""",
        rf"\bcall:(?:{names})[({{]",
        rf"""<(?:\w+:)?invoke name=["'](?:{names})\b""",
        rf'"name"\s*:\s*"(?:{names})"\s*,\s*"(?:arguments|parameters|input)"',
    )
    call = re.compile("|".join(forms), re.MULTILINE)

    def holds(text: str) -> bool:
        before, _, last = text.rstrip().rpartition("\n")
        if QUOTED.fullmatch(last.strip()):
            last = last.strip("` \t")
        return bool(call.search(QUOTED.sub("", f"{before}\n{last}")))

    return holds


def form(pattern: str) -> str:
    """What a text of this pattern is, in words, since a model is to write one."""
    if kinds := [kind for kind in ("chunk", "entity", "concept", "community", "document") if kind in pattern]:
        own = "a short id without a space, such as a1, or " if "{1,50}" in pattern else ""  # a source's
        return f"should be {own}a reference as a result gave it: {', '.join(f'{kind}:<id>' for kind in kinds)}"
    if "findings" in pattern:
        return (
            "should be `findings/<name>.md`, `entities/<name>.md` or `nodes/<name>.md`, in lower-case words and hyphens"
        )
    return "should be one word, without a space" if "\\S" in pattern else "should be a day, 2024-03-05"


def told(error: ValidationError) -> str:
    """The first of the fields that are wrong and what each takes, and the form of a scope where one lies in it."""
    found = error.errors(include_url=False, include_input=False)
    said = []
    for one in found[:TOLD]:  # a step in brackets is a clause's form, not a key of what was sent
        steps = [f"[{step}]" if isinstance(step, int) else f".{step}" for step in one["loc"] if str(step)[:1] != "<"]
        says = "should be an object" if one["type"] == "model_type" else one["msg"]
        if one["type"] == "string_pattern_mismatch":
            says = form(one["ctx"]["pattern"])
        said.append(clipped(f"{''.join(steps).removeprefix('.') or 'the arguments'}: {says}", 200))
    if len(found) > TOLD:
        said.append(f"and {len(found) - TOLD} more")
    if any("scope" in one["loc"][:2] for one in found):  # of `notes` a command's name comes first
        said.append(FORM)
    return "; ".join(said)


def meant(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The `arguments` as a call of the tool `name` reads them; none, where it would refuse them."""
    try:
        asked = TOOLS[name].arguments.model_validate(mended(TOOLS[name].arguments.model_validate, arguments))
    except ValidationError:
        return {}
    return asked.model_dump(mode="json", by_alias=True, exclude_none=True)


def run(
    navigation: Navigation,
    name: str,
    arguments: dict[str, Any],
    corpus: str,
    reader: Reader,
    bound: int,
    wait: float = 0,
    look: Callable[[], object] = lambda: None,
    had: Collection[str] = (),
    full: int = 0,
    cards: bool = False,
) -> Result:
    """A call of the tool `name` with the `arguments` a model wrote, whatever its provider enforced: its result, or its
    failure as one, within `bound` characters, which are `LEAST` at the least. `wait` is the seconds that a description
    may take to be written, and `look` is called as it waits: what it raises ends the call. `had` names the chunks whose
    text the model has before it, and `full` is the bound of such a call that shares its step with no other. With
    `cards` a listed node comes with its card, and a passage with its topic."""
    tool = TOOLS[name]
    try:
        asked = tool.arguments.model_validate(mended(tool.arguments.model_validate, arguments))
        result = tool.call(Call(partial(navigation.ask, corpus, reader), bound, wait, look, had, full, cards), asked)
        return result if len(result.message()) <= bound else failed("too_large", FRAME, bound)
    except ValidationError as error:
        return failed("invalid_arguments", told(error), bound)
    except ApiError as error:
        return failed(error.code, error.message, bound, bool(error.retryable))
