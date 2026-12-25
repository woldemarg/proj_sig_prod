"""A scope: which part of a corpus an operation works on (07 §7.5; docs/agent/01-toolset-ssd.md §4). Its grammar, its
references, and its statement.

A scope is a set of current chunks, those that satisfy every one of its clauses, and its statement is the algebra of
sets that the grammar names: each clause lists its chunks, `all` is their INTERSECT, `any` a union, `not` an EXCEPT. A
set operation hashes or sorts its inputs, so the time grows with what the clauses hold. A join of the same lists is the
planner's to choose, and on a table without statistics, as after a first load, it loops over one for each row of the
other: twenty seconds and more on 50,000 chunks.

It compiles to the common table expressions a statement begins with: `scope (chunk_id, document_id)`, read once and
first (`MATERIALIZED`), and `scope_size`, its size in one row. Each clause is constant text with bound parameters:
nothing a request holds reaches a statement's text.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from ig_common import http
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from ig_navigation import expand

UUID = "[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}"
DAY = "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"
REFERENCES, WORDS = 200, 20  # at most in a clause


def sendable(text: str) -> str:
    if "\0" in text:  # no text of the database holds one
        raise ValueError("a text holds no NUL character")
    text.encode()  # nor half of a surrogate pair, which raises a ValueError too
    return text


def _item(text: str) -> str:
    if sum(ch.isalpha() or ch.isdecimal() for ch in text) < 3:  # what the index keeps: not `²`, nor `½`
        raise ValueError("an item has three letters or digits at least")
    return sendable(text)


Member = Annotated[
    str, StringConstraints(pattern=f"^((chunk|concept|community):[1-9][0-9]*|document:{UUID})$")
]  # what a chunk may belong to
EntityRef = Annotated[str, StringConstraints(pattern="^entity:[1-9][0-9]*$")]
ChunkRef = Annotated[str, StringConstraints(pattern="^chunk:[1-9][0-9]*$")]
DocumentRef = Annotated[str, StringConstraints(pattern=f"^document:{UUID}$")]  # not a node of the graph
IsoDate = Annotated[str, StringConstraints(pattern=DAY)]
Item = Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^\S+$"), AfterValidator(_item)]
Word = Annotated[str, StringConstraints(min_length=1, max_length=32), AfterValidator(sendable)]
Label = Annotated[str, AfterValidator(sendable)]  # an entity type


class Strict(BaseModel):
    """A request's object: an unknown key is refused, since a misspelt clause would widen the scope."""

    model_config = ConfigDict(extra="forbid")


class In(Strict):
    in_: Annotated[list[Member], Field(alias="in", min_length=1, max_length=REFERENCES)]


class Mentions(Strict):
    mentions: Annotated[list[EntityRef], Field(min_length=1, max_length=REFERENCES)]
    link: Literal["mention", "name", "any"] = "mention"
    within: Literal["document"] | None = None


class Text(Strict):
    text: Annotated[list[Item], Field(min_length=1, max_length=WORDS)]
    within: Literal["document"] | None = None


class DateRange(Strict):
    from_: Annotated[IsoDate | None, Field(alias="from")] = None
    to: IsoDate | None = None


class Dated(Strict):
    dated: DateRange


class Kind(Strict):
    kind: Annotated[list[Word], Field(min_length=1, max_length=WORDS)]


Leaf = In | Mentions | Text


class AnyOf(Strict):
    any_: Annotated[list[Leaf], Field(alias="any", min_length=2, max_length=4)]


class Not(Strict):
    not_: Annotated[Leaf | Kind, Field(alias="not")]


class Scope(Strict):
    all: Annotated[list[Leaf | Dated | Kind | AnyOf | Not], Field(max_length=8)] = []


class ScopeSize(BaseModel):
    chunks: Annotated[int, Field(ge=0)]
    documents: Annotated[int, Field(ge=0)]
    undated: Annotated[int | None, Field(ge=0, exclude_if=lambda value: value is None)] = None


class DocumentBrief(BaseModel):
    """A document as an answer names it (`BRIEF`)."""

    ref: DocumentRef
    title: str
    date: str | None
    kind: str | None


class Resolved(BaseModel):
    from_: Annotated[expand.NodeRef, Field(alias="from")]
    to: list[expand.NodeRef]


# The conditions of a current chunk (10 §8), on `chunks_v1` read alone or joined to what has none of its columns.
CURRENT = "corpus_id = %(corpus)s AND batch_seq IS NOT NULL AND retired_batch_seq IS NULL"
# The current chunks among `{chunks}`, and those of `{documents}`, each with its document: a look-up by index a row.
# `OFFSET 0` keeps the planner from making a join of it.
OF_CHUNKS = f"""({{chunks}}) x CROSS JOIN LATERAL (
    SELECT chunk_id, document_id FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND chunk_id = x.chunk_id OFFSET 0) k"""
OF_DOCUMENTS = f"""({{documents}}) x CROSS JOIN LATERAL (
    SELECT chunk_id, document_id, ordinal FROM ingestion_api.chunks_v1
    WHERE {CURRENT} AND document_id = x.document_id OFFSET 0) k"""
# The corpus's documents, with the two keys of their metadata that have a meaning (02 §5). A value of another form is
# none, told by a pattern and never by a cast, so that no value a loader wrote fails a statement; both compare by code
# point.
DOCUMENTS = f"""(
    SELECT document_id, title,
           CASE WHEN metadata->>'date' ~ '{DAY}' THEN metadata->>'date' END COLLATE "C" AS date,
           CASE WHEN jsonb_typeof(metadata->'kind') = 'string' AND length(metadata->>'kind') BETWEEN 1 AND 32
                THEN metadata->>'kind' END COLLATE "C" AS kind
    FROM ingestion_api.documents_v1 WHERE corpus_id = %(corpus)s
)"""
# A document as an answer names it, from a row of these.
BRIEF = "jsonb_build_object('ref', 'document:' || document_id, 'title', title, 'date', date, 'kind', kind)"
# The communities `{ids}` and those under them, in the served run.
UNDER = """SELECT unnest({ids}::bigint[]) UNION ALL
            SELECT community_id FROM analytics_api.communities_v1
            WHERE run_id = %(run)s AND parent_id = ANY({ids}::bigint[])"""
# The chunks that belong to the nodes `{ids}` of each kind, current or not: a community of level 2 through those under
# it.
BELONGING = {
    "document": f"SELECT chunk_id FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND document_id = ANY({{ids}}::uuid[])",
    "chunk": "SELECT unnest({ids}::bigint[]) AS chunk_id",
    "concept": "SELECT chunk_id FROM graph_api.chunk_concepts_v1"
    " WHERE corpus_id = %(corpus)s AND concept_id = ANY({ids}::bigint[])",
    "community": f"""SELECT k.chunk_id
        FROM analytics_api.community_members_v1 m JOIN graph_api.chunk_concepts_v1 k USING (corpus_id, concept_id)
        WHERE m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id IN ({UNDER})""",
}
# The link types that a request's `link` means.
OF_LINK = {"mention": ["mention"], "name": ["name"], "any": ["mention", "name"]}
LINKED = """SELECT chunk_id FROM graph_api.chunk_entities_v1
    WHERE corpus_id = %(corpus)s AND entity_id = ANY({ids}::bigint[]) AND link_type = ANY({links}::text[])"""
HOLDING = "SELECT chunk_id FROM ingestion_api.lexical_match_v1(%(corpus)s, {items}::text[])"
HELD = f"SELECT DISTINCT 'document:' || document_id AS ref FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND document_id"


@dataclass(frozen=True)
class Compiled:
    """A scope's statement: its common table expressions, their parameters, the references read as others, and the ids
    of the nodes that its clauses name, by kind: alone or inside `any`, since a `not` names nothing."""

    ctes: str
    params: dict[str, Any]
    resolved: list[Resolved]
    named: dict[str, list[str]]


def leaves(clause: Leaf | Dated | Kind | AnyOf | Not) -> list[Leaf | Kind]:
    """The clauses that list chunks and make up `clause`: itself, or those inside `any` and `not`."""
    if isinstance(clause, AnyOf):
        return list(clause.any_)
    if isinstance(clause, Not):
        return [clause.not_]
    return [] if isinstance(clause, Dated) else [clause]


def shape(scope: Scope) -> list[str]:
    """What a log may say of a scope: the kinds of its clauses and how many references or words each holds."""

    def said(clause: dict[str, Any]) -> str:
        [name, value] = next(iter(clause.items()))
        if name == "any":
            return " or ".join(map(said, value))
        if name == "not":
            return f"not {said(value)}"
        if name == "dated":
            return str(name)
        return f"{name} {len(value)}" + (" within document" if "within" in clause else "")

    return [said(clause) for clause in scope.model_dump(by_alias=True, exclude_none=True)["all"]]


def current(conn: http.Conn, corpus: str, run: uuid.UUID | None, refs: list[str]) -> dict[str, list[str]]:
    """The nodes each of `refs` is read as: itself, or a merged or split node's successors, followed to those that are
    current. `not_found`, naming one, for a reference that leads to none: an unknown node, a retired chunk, a community
    outside the served run, a document without a current chunk."""
    ids = [ref.removeprefix("document:") for ref in refs if ref.startswith("document:")]
    held = {row["ref"] for row in conn.execute(f"{HELD} = ANY(%(ids)s::uuid[])", {"corpus": corpus, "ids": ids})}
    nodes: dict[str, dict[str, Any]] = {}
    wave = {ref for ref in refs if not ref.startswith("document:")}
    while wave:
        found = expand.shown(conn, corpus, [expand.parsed(ref) for ref in sorted(wave)], run)
        nodes |= {f"{kind}:{number}": row for (kind, number), row in found.items()}
        wave = {to for row in found.values() for to in row["redirect"] or []} - nodes.keys()

    def live(ref: str) -> bool:
        row = nodes[ref]
        gone = row["status"] in ("retired", "merged", "split")
        return not gone and (row["type"] != "community" or row["counts"]["run_id"] == str(run))

    read = {}
    for ref in refs:
        reached = [ref] if ref in nodes else []
        for at in reached:  # it grows as it is read
            reached += [to for to in nodes[at]["redirect"] or [] if to not in reached]
        read[ref] = [ref] if ref in held else [at for at in reached if live(at)]
        if not read[ref]:
            raise http.ApiError("not_found", f"no node {ref} in the corpus, or none that is current")
    return read


def compiled(conn: http.Conn, corpus: str, run: uuid.UUID | None, scope: Scope) -> Compiled:
    """The scope's statement on the corpus's current chunks, its nodes read under the served run `run`.

    With a `dated` clause it has two steps: `base`, the chunks of the other clauses, and `scope`, those of documents
    within the range. The documents a range leaves out for want of a date, the size's `undated`, are counted from
    `base`, and no clause is read twice."""
    params: dict[str, Any] = {"corpus": corpus, "run": run}

    def references(clauses: list[Any]) -> list[str]:
        named = [leaf for clause in clauses for leaf in leaves(clause) if isinstance(leaf, In | Mentions)]
        return [ref for leaf in named for ref in (leaf.in_ if isinstance(leaf, In) else leaf.mentions)]

    read = current(conn, corpus, run, list(dict.fromkeys(references(scope.all))))

    def bound(value: Any) -> str:
        name = f"s{len(params)}"
        params[name] = value
        return f"%({name})s"

    def ids(asked: list[str]) -> dict[str, list[str]]:
        """The ids of the nodes these references are read as, by kind."""
        by: dict[str, list[str]] = defaultdict(list)
        for kind, _, key in (node.partition(":") for ref in asked for node in read[ref]):
            by[kind].append(key)
        return by

    def chunks(clause: Leaf | Kind) -> str:
        """The statement that lists the chunks of a clause."""
        if isinstance(clause, Kind):
            kinds = f"SELECT document_id FROM {DOCUMENTS} d WHERE kind = ANY({bound(clause.kind)}::text[])"
            return f"SELECT k.chunk_id FROM {OF_DOCUMENTS.format(documents=kinds)}"
        if isinstance(clause, In):
            return " UNION ALL ".join(BELONGING[kind].format(ids=bound(keys)) for kind, keys in ids(clause.in_).items())
        if isinstance(clause, Mentions):
            links = OF_LINK[clause.link]
            found = LINKED.format(ids=bound(ids(clause.mentions)["entity"]), links=bound(links))
        else:
            found = HOLDING.format(items=bound(clause.text))
        if clause.within is None:
            return found
        documents = f"SELECT DISTINCT k.document_id FROM {OF_CHUNKS.format(chunks=found)}"
        return f"SELECT k.chunk_id FROM {OF_DOCUMENTS.format(documents=documents)}"

    kept: list[str] = []
    left: list[str] = []
    ranges: list[str] = []
    for clause in scope.all:
        if isinstance(clause, Dated):
            low, high = clause.dated.from_ or "0000-00-00", clause.dated.to or "9999-99-99"
            ranges.append(f"date BETWEEN {bound(low)} AND {bound(high)}")  # a null is in no range
        else:
            of = " UNION ALL ".join(map(chunks, leaves(clause)))
            (left if isinstance(clause, Not) else kept).append(f"({of})")
    chosen = f"SELECT chunk_id, document_id FROM ingestion_api.chunks_v1 WHERE {CURRENT}"
    if kept or left:
        sets = " EXCEPT ".join([" INTERSECT ".join(kept or [f"(SELECT chunk_id FROM ({chosen}) c)"]), *left])
        once = f"SELECT DISTINCT chunk_id FROM ({sets}) c"
        chosen = f"SELECT k.chunk_id, k.document_id FROM {OF_CHUNKS.format(chunks=once)}"
    ctes, undated = f"scope AS MATERIALIZED ({chosen})", ""
    if ranges:
        within = f"SELECT document_id FROM {DOCUMENTS} d WHERE {' AND '.join(ranges)}"
        ctes = f"""base AS MATERIALIZED ({chosen}), scope AS MATERIALIZED (
            SELECT chunk_id, document_id FROM base
            INTERSECT SELECT k.chunk_id, k.document_id FROM {OF_DOCUMENTS.format(documents=within)})"""
        dateless = f"SELECT document_id FROM {DOCUMENTS} d WHERE date IS NULL"
        undated = f", (SELECT count(*) FROM (SELECT document_id FROM base INTERSECT {dateless}) b) AS undated"
    size = f"SELECT count(*) AS chunks, count(DISTINCT document_id) AS documents{undated} FROM scope"
    named = ids(references([clause for clause in scope.all if not isinstance(clause, Not)]))
    resolved = [Resolved.model_validate({"from": ref, "to": to}) for ref, to in read.items() if to != [ref]]
    return Compiled(f"{ctes}, scope_size AS ({size})", params, resolved, named)
