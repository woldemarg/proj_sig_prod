"""A scope: which part of a corpus an operation works on (07 §7.5; docs/agent/01-toolset-ssd.md §4). Its grammar, its
references, and its statement.

A scope is a set of current chunks, those that satisfy every one of its clauses. It compiles to the common table
expressions a statement begins with, the last one `scope (chunk_id, document_id)`, read once and first whatever the
tables' statistics say (`MATERIALIZED`). Each clause is constant text with bound parameters: nothing a request holds
reaches a statement's text.
"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from ig_common import http
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from ig_navigation import expand

UUID = "[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}"
DAY = "^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"
REFERENCES, WORDS = 200, 20  # at most in a clause


def _sendable(text: str) -> str:
    if "\0" in text:  # no text of the database holds one
        raise ValueError("a text holds no NUL character")
    return text


def _item(text: str) -> str:
    if sum(map(str.isalnum, text)) < 3:
        raise ValueError("an item has three letters or digits at least")
    return _sendable(text)


Member = Annotated[
    str, StringConstraints(pattern=f"^((chunk|concept|community):[1-9][0-9]*|document:{UUID})$")
]  # what a chunk may belong to
EntityRef = Annotated[str, StringConstraints(pattern="^entity:[1-9][0-9]*$")]
IsoDate = Annotated[str, StringConstraints(pattern=DAY)]
Item = Annotated[str, StringConstraints(min_length=3, max_length=100, pattern=r"^\S+$"), AfterValidator(_item)]
Word = Annotated[str, StringConstraints(min_length=1, max_length=32), AfterValidator(_sendable)]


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


class Resolved(BaseModel):
    from_: Annotated[expand.NodeRef, Field(alias="from")]
    to: list[expand.NodeRef]


# The conditions of a current chunk (10 §8), on `chunks_v1` read alone or joined to what has none of its columns.
CURRENT = "corpus_id = %(corpus)s AND batch_seq IS NOT NULL AND retired_batch_seq IS NULL"
CHUNKS = f"SELECT chunk_id FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND document_id"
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
# The chunks that belong to the nodes `{ids}` of each kind, current or not: a community of level 2 through those under
# it, in the served run.
BELONGING = {
    "document": f"{CHUNKS} = ANY({{ids}}::uuid[])",
    "chunk": "SELECT unnest({ids}::bigint[]) AS chunk_id",
    "concept": "SELECT chunk_id FROM graph_api.chunk_concepts_v1"
    " WHERE corpus_id = %(corpus)s AND concept_id = ANY({ids}::bigint[])",
    "community": """SELECT k.chunk_id
        FROM analytics_api.community_members_v1 m JOIN graph_api.chunk_concepts_v1 k USING (corpus_id, concept_id)
        WHERE m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id IN (
            SELECT unnest({ids}::bigint[]) UNION ALL
            SELECT community_id FROM analytics_api.communities_v1
            WHERE run_id = %(run)s AND parent_id = ANY({ids}::bigint[]))""",
}
LINKED = """SELECT chunk_id FROM graph_api.chunk_entities_v1
    WHERE corpus_id = %(corpus)s AND entity_id = ANY({ids}::bigint[]) AND link_type = ANY({links}::text[])"""
HOLDING = "SELECT chunk_id FROM ingestion_api.lexical_match_v1(%(corpus)s, {items}::text[])"
HELD = f"SELECT DISTINCT 'document:' || document_id AS ref FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND document_id"


@dataclass(frozen=True)
class Compiled:
    """A scope's statement: its common table expressions, their parameters, and the references read as others."""

    ctes: str
    params: dict[str, Any]
    resolved: list[Resolved]
    dated: bool


def leaves(scope: Scope) -> Iterator[Leaf | Kind]:
    """The scope's clauses with those inside `any` and `not` in their place, but for `dated`."""
    for clause in scope.all:
        if isinstance(clause, AnyOf):
            yield from clause.any_
        elif isinstance(clause, Not):
            yield clause.not_
        elif not isinstance(clause, Dated):
            yield clause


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


def current(conn: http.Conn, corpus: str, run: Any, refs: list[str]) -> dict[str, list[str]]:
    """The nodes each of `refs` is read as: itself, or a merged or split node's successors, followed to those that are
    current. `not_found` for a reference that leads to none: an unknown node, a retired chunk, a community outside the
    served run, a document without a current chunk."""
    ids = [ref.removeprefix("document:") for ref in refs if ref.startswith("document:")]
    held = {row["ref"] for row in conn.execute(f"{HELD} = ANY(%(ids)s::uuid[])", {"corpus": corpus, "ids": ids})}
    nodes: dict[str, dict[str, Any]] = {}
    wave = {ref for ref in refs if not ref.startswith("document:")}
    while wave:
        found = expand.shown(conn, corpus, [expand.parsed(ref) for ref in sorted(wave)], run)
        nodes |= {f"{kind}:{number}": row for (kind, number), row in found.items()}
        wave = {to for row in found.values() for to in row["redirect"] or []} - nodes.keys()

    def followed(ref: str, seen: frozenset[str]) -> list[str]:
        row = nodes[ref]
        if row["redirect"] and ref not in seen:
            return [end for to in row["redirect"] for end in followed(to, seen | {ref})]
        gone = row["status"] in ("retired", "merged", "split")
        return [] if gone or (row["type"] == "community" and row["counts"]["run_id"] != str(run)) else [ref]

    read = {}
    for ref in refs:
        read[ref] = list(dict.fromkeys(followed(ref, frozenset()))) if ref in nodes else [ref] if ref in held else []
        if not read[ref]:
            raise http.ApiError("not_found", f"no node {ref} in the corpus, or none that is current")
    return read


def compiled(conn: http.Conn, corpus: str, run: Any, scope: Scope) -> Compiled:
    """The scope's statement on the corpus's current chunks, its nodes read under the served run `run`.

    With a `dated` clause it has two steps: `base`, the chunks of the other clauses with their document's date, and
    `scope`, those within the range. The documents a range leaves out for want of a date are counted from `base`, and
    no clause is read twice."""
    refs = [ref for leaf in leaves(scope) for ref in getattr(leaf, "in_", getattr(leaf, "mentions", []))]
    read = current(conn, corpus, run, list(dict.fromkeys(refs)))
    params: dict[str, Any] = {"corpus": corpus, "run": run}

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

    def rows(leaf: Leaf | Kind) -> tuple[str, str]:
        """What a clause selects: the column it names, and the statement that lists its values."""
        if isinstance(leaf, Kind):
            return "document_id", f"SELECT document_id FROM {DOCUMENTS} d WHERE kind = ANY({bound(leaf.kind)}::text[])"
        if isinstance(leaf, In):
            chosen = [BELONGING[kind].format(ids=bound(keys)) for kind, keys in ids(leaf.in_).items()]
            return "chunk_id", " UNION ALL ".join(chosen)
        if isinstance(leaf, Mentions):
            links = ["mention", "name"] if leaf.link == "any" else [leaf.link]
            chunks = LINKED.format(ids=bound(ids(leaf.mentions)["entity"]), links=bound(links))
        else:
            chunks = HOLDING.format(items=bound(leaf.text))
        if leaf.within is None:
            return "chunk_id", chunks
        within = f"SELECT document_id FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND chunk_id IN ({chunks})"
        return "document_id", within

    def chunks_of(leaf: Leaf) -> str:
        key, chosen = rows(leaf)
        return chosen if key == "chunk_id" else f"{CHUNKS} IN ({chosen})"

    where, ranges = [CURRENT], []
    for clause in scope.all:
        if isinstance(clause, Dated):
            low, high = clause.dated.from_ or "0000-00-00", clause.dated.to or "9999-99-99"
            ranges.append(f"date BETWEEN {bound(low)} AND {bound(high)}")  # a null is in no range
        elif isinstance(clause, AnyOf):
            where.append(f"c.chunk_id IN ({' UNION ALL '.join(map(chunks_of, clause.any_))})")
        elif isinstance(clause, Not):
            key, chosen = rows(clause.not_)
            where.append(f"NOT EXISTS (SELECT FROM ({chosen}) x WHERE x.{key} = c.{key})")
        else:
            key, chosen = rows(clause)
            where.append(f"c.{key} IN ({chosen})")
    chunks = "ingestion_api.chunks_v1 c"
    if ranges:
        ctes = f"""base AS MATERIALIZED (
            SELECT c.chunk_id, c.document_id, d.date FROM {chunks} JOIN {DOCUMENTS} d USING (document_id)
            WHERE {" AND ".join(where)}
        ), scope AS MATERIALIZED (SELECT chunk_id, document_id FROM base WHERE {" AND ".join(ranges)})"""
    else:
        chosen = " AND ".join(where)
        ctes = f"scope AS MATERIALIZED (SELECT c.chunk_id, c.document_id FROM {chunks} WHERE {chosen})"
    resolved = [Resolved.model_validate({"from": ref, "to": to}) for ref, to in read.items() if to != [ref]]
    return Compiled(ctes, params, resolved, bool(ranges))


def sized(conn: http.Conn, scope: Compiled) -> ScopeSize:
    """The scope's chunks and their documents; with a `dated` clause, the documents of the other clauses that carry no
    date."""
    undated = ", (SELECT count(DISTINCT document_id) FROM base WHERE date IS NULL) AS undated" if scope.dated else ""
    counts = f"SELECT count(*) AS chunks, count(DISTINCT document_id) AS documents{undated} FROM scope"
    [row] = conn.execute(f"WITH {scope.ctes} {counts}", scope.params).fetchall()
    return ScopeSize(**row)
