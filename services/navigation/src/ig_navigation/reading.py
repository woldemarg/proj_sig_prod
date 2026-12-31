"""Text within a budget of characters (07 §7.8; docs/agent/01-toolset-ssd.md §5.6).

A request chooses chunks, by references, by a scope or by both. One statement lists them document by document, in the
document's order and with their neighbours: a list is made first and is the same in every call, so that the budget and
the chunk an extract goes on from only move along it. The texts are read after that, document by document while the
budget lasts, and joined as a description's sources are (`ig_common.documents.extract`).

ponytail: a scope of a whole corpus lists each of its chunks to read a few; under a second for 45,000.
"""

import uuid
from bisect import bisect_right
from itertools import accumulate, batched
from typing import Annotated, Any

from ig_common import http
from ig_common.documents import extract
from ig_common.scope import REFERENCES, ChunkRef, ReadRef, Scope, Strict
from pydantic import Field

from ig_navigation.expand import parsed
from ig_navigation.scope import BRIEF, CURRENT, DOCUMENTS, OF_CHUNKS, OF_DOCUMENTS, Compiled, current
from ig_navigation.served import topics


class ReadRequest(Strict):
    refs: Annotated[list[ReadRef] | None, Field(min_length=1, max_length=REFERENCES)] = None
    scope: Scope | None = None
    from_: Annotated[ChunkRef | None, Field(alias="from")] = None
    around: Annotated[int, Field(ge=0, le=3)] = 0
    max_chars: Annotated[int | None, Field(ge=1)] = None


BATCH = 50  # chunks read at once, until an extract is full
START = f"""SELECT ordinal FROM ingestion_api.chunks_v1
    WHERE {CURRENT} AND document_id = %(document)s::uuid AND chunk_id = %(chunk)s::bigint"""
TEXTS = """SELECT k.* FROM unnest(%(chunks)s::bigint[]) WITH ORDINALITY AS x (chunk_id, place) CROSS JOIN LATERAL (
        SELECT section_id, ordinal, char_start, char_end, text FROM ingestion_api.chunks_v1
        WHERE corpus_id = %(corpus)s AND chunk_id = x.chunk_id OFFSET 0) k ORDER BY x.place"""


def checked(asked: ReadRequest) -> None:
    """`invalid_request` for a request that names no text, or a chunk to go on from without its document."""
    if asked.refs is None and asked.scope is None:
        raise http.ApiError("invalid_request", "a reading takes refs, a scope or both")
    if asked.from_ and not (asked.refs and len(asked.refs) == 1 and asked.refs[0].startswith("document:")):
        raise http.ApiError("invalid_request", "a reading goes on from a chunk of one document, alone in refs")


def statement(
    corpus: str, scope: Compiled | None, asked: ReadRequest, start: int, most: int
) -> tuple[str, dict[str, Any]]:
    """The statement of the lists, and its parameters: one row of the number of `documents` and of `chunks` in all of
    them, the first `most` of the `lists` and, with a `scope`, its `scope_size`. A list begins at the ordinal `start`;
    its `least` first chunks are those up to the first one that was chosen."""
    chosen = "SELECT chunk_id, document_id, NULL::integer AS place FROM scope"
    if asked.refs:  # a document inside the scope, where there is one; a chunk as it is
        whole = OF_DOCUMENTS.format(documents="SELECT DISTINCT unnest(%(documents)s::uuid[]) AS document_id")
        inside = "scope k WHERE k.document_id = ANY(%(documents)s::uuid[])" if scope else whole
        chunks = OF_CHUNKS.format(chunks="SELECT unnest(%(chunks)s::bigint[]) AS chunk_id")
        place = "array_position(%(refs)s::text[], '{}:' || k.{}_id)"
        chosen = f"""SELECT k.chunk_id, k.document_id, {place.format("document", "document")} AS place FROM {inside}
            UNION ALL SELECT k.chunk_id, k.document_id, {place.format("chunk", "chunk")} FROM {chunks}"""
    documents = OF_DOCUMENTS.format(documents="SELECT DISTINCT document_id FROM chosen")
    query = f"""
        WITH {f"{scope.ctes}, " if scope else ""}chosen AS MATERIALIZED ({chosen}), lists AS (
            SELECT document_id, array_agg(chunk_id ORDER BY ordinal) FILTER (WHERE kept) AS chunks,
                   count(*) FILTER (WHERE kept AND ordinal <= first) AS least,
                   row_number() OVER (ORDER BY min(place), count(*) FILTER (WHERE named) DESC, document_id) AS place
            FROM (
                SELECT *, ordinal >= %(start)s AND bool_or(named) OVER (
                    PARTITION BY document_id ORDER BY ordinal
                    ROWS BETWEEN %(around)s PRECEDING AND %(around)s FOLLOWING) AS kept,
                    min(ordinal) FILTER (WHERE named) OVER (PARTITION BY document_id) AS first
                FROM (
                    SELECT document_id, chunk_id, max(ordinal) AS ordinal, bool_or(named) AS named, min(place) AS place
                    FROM (
                        SELECT document_id, chunk_id, NULL::integer AS ordinal, true AS named, place FROM chosen
                        UNION ALL SELECT k.document_id, k.chunk_id, k.ordinal, false, NULL FROM {documents}
                    ) every GROUP BY document_id, chunk_id
                ) c
            ) n GROUP BY document_id HAVING bool_or(kept)
        )
        SELECT {"(SELECT to_jsonb(z) FROM scope_size z)" if scope else "NULL::jsonb"} AS scope_size,
               count(*) AS documents, coalesce(sum(cardinality(chunks)), 0)::bigint AS chunks, coalesce((
                   SELECT jsonb_agg(jsonb_build_object('document', b.brief, 'chunks', l.chunks, 'least', l.least)
                                    ORDER BY l.place)
                   FROM lists l CROSS JOIN LATERAL (
                       SELECT {BRIEF} AS brief FROM {DOCUMENTS} d WHERE document_id = l.document_id OFFSET 0) b
                   WHERE l.place <= %(most)s), '[]') AS lists
        FROM lists"""
    named = [ref.split(":") for ref in asked.refs or []]
    return query, (scope.params if scope else {"corpus": corpus}) | {
        "refs": asked.refs,
        "documents": [key for kind, key in named if kind == "document"],
        "chunks": [key for kind, key in named if kind == "chunk"],
        "around": asked.around,
        "start": start,
        "most": most,
    }


def filled(conn: http.Conn, corpus: str, chunks: list[int], part: int, left: int, least: int) -> tuple[int, list[str]]:
    """How many of the first of `chunks` `part` characters hold whole, and the piece of the text that each adds: `least`
    at least where `left` characters hold them, else none, with the piece of the first."""
    rows: list[dict[str, Any]] = []
    for some in batched(chunks, BATCH, strict=False):
        rows += conn.execute(TEXTS, {"corpus": corpus, "chunks": list(some)})
        pieces = extract(rows)
        ends = list(accumulate(map(len, pieces)))
        if ends[-1] > part:
            break
    held = bisect_right(ends, part)
    if held < least:
        held = least if ends[least - 1] <= left else 0
    return held, pieces[: held or 1]


def read(
    conn: http.Conn,
    corpus: str,
    run: uuid.UUID | None,
    scope: Compiled | None,
    asked: ReadRequest,
    most: int,
    budget: int,
) -> dict[str, Any]:
    """The answer to `asked`, but for its basis and what its scope resolved to: at most `most` extracts and `budget`
    characters. The first document whose first chosen chunk no longer fits ends it, so its documents are the first of
    those asked for."""
    refs = asked.refs or []
    current(conn, corpus, run, refs)  # `not_found` for one that is not, or no longer
    start = 0
    if asked.from_:
        named = {"corpus": corpus, "document": refs[0].split(":")[1], "chunk": parsed(asked.from_)[1]}
        if (row := conn.execute(START, named).fetchone()) is None:
            raise http.ApiError("not_found", f"no chunk {asked.from_} in {refs[0]}")
        start = row["ordinal"]
    [found] = conn.execute(*statement(corpus, scope, asked, start, most)).fetchall()
    extracts: list[dict[str, Any]] = []
    passages: list[list[int]] = []
    reached, left, cut = 0, budget, False
    for number, listed in enumerate(found["lists"]):
        chunks, part = listed["chunks"], left // (len(found["lists"]) - number)
        held, pieces = filled(conn, corpus, chunks, part, left, listed["least"])
        if not held:
            if extracts:
                break
            held, pieces = filled(conn, corpus, chunks, left, left, 1)  # as far towards that chunk as the budget goes
        if not held:
            held, pieces, cut = 1, [pieces[0][:left]], True
        *starts, length = accumulate(map(len, pieces), initial=0)
        after = f"chunk:{chunks[held]}" if held < len(chunks) else None
        extracts.append(
            {
                "document": listed["document"],
                "chunks": [f"chunk:{chunk}" for chunk in chunks[:held]],
                "starts": starts,
                "text": "".join(pieces),
                "complete": after is None and not cut,
                "next": after,
            }
        )
        passages.append(chunks[:held])
        reached, left = reached + held, left - length
    for one, lying in zip(extracts, topics(conn, corpus, run, passages), strict=True):
        one["topics"] = lying
    rest = {"documents": found["documents"] - len(extracts), "chunks": found["chunks"] - reached}
    return {
        "scope_size": found["scope_size"],
        "extracts": extracts,
        "chars": budget - left,
        "truncated": cut or rest["chunks"] > 0,
        "left": rest,
    }
