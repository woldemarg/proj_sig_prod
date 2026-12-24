"""What a description of version 3 is written from (06 §7.5; `docs/agent/02` §5.2; PL-138): the numbered sources that
the prompt shows, that the text's marks `[n]` name, and that the summary's row stores.

A topic's sources are documents. Its documents are ranked as navigation lists them (`ig_common.documents`), by their
share of its membership weight; those with at least `context.document_floor` of their current chunks in the topic come
first, and the list is filled by share alone up to `context.documents`. A source's text is the document's current chunks
in the topic, in their order in the document: an overlap of two chunks once, chunks left out between two marked `[…]`.
A node without a document to rank, its chunks weighing nothing, takes the documents of its representative chunks, with
a share of 0; so does a community, until its own context is built (`docs/plans/node-descriptions.md`, A2.2)."""

import itertools
import re
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
from ig_common import documents
from psycopg.rows import dict_row

GAP = "\n[…]\n"  # chunks of the document between two of the topic's that are not in the topic
PLACED = """
SELECT c.document_id, d.title, c.chunk_id, c.section_id, c.ordinal, c.char_start, c.char_end, c.text
FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d USING (document_id)
WHERE c.corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
"""
# A topic's documents without navigation's `document_share`, whose join reads every membership of all of them; in the
# rank's order, which a subquery's own ORDER BY does not promise
RANKED = f"""SELECT document_id, title, chunks, share, current_chunks FROM ({documents.RANKED}) AS ranked
ORDER BY share DESC, document_id"""
MEMBERS = f"""{PLACED}
    AND c.document_id = ANY(%(documents)s)
    AND EXISTS (SELECT FROM graph_api.chunk_concepts_v1 m
                WHERE (m.corpus_id, m.chunk_id, m.concept_id) = (c.corpus_id, c.chunk_id, %(id)s))
ORDER BY c.document_id, c.ordinal
"""
REPRESENTATIVE = f"{PLACED} AND c.chunk_id = ANY(%(chunks)s) ORDER BY c.document_id, c.ordinal"

CLOSES = re.compile(r"<\s*/\s*source", re.IGNORECASE)
Row = dict[str, Any]


def closed(text: str) -> str:
    """Text of the corpus as the prompt holds it: untrusted, it closes no source (06 §4)."""
    return CLOSES.sub("<source", text)


@dataclass(frozen=True)
class Source:
    """One source: what the row stores of it, and what the prompt shows."""

    ref: str
    title: str
    share: float  # its part of the node, by membership weight
    of_item: float | None  # of a document: the part of its current chunks that is in the node, as the floor reads it
    figures: str
    pieces: list[str]  # its text, cut between two of them only

    def __len__(self) -> int:
        return sum(map(len, self.pieces))

    def shown(self, number: int, keep: int) -> str:
        """The source as the prompt numbers it, its text cut from its end to at most `keep` characters: to whole
        pieces, or within the first one when that alone is longer."""
        whole = bisect_right(list(itertools.accumulate(map(len, self.pieces))), keep)
        text = "".join(self.pieces[:whole]) if whole else self.pieces[0][:keep]
        title = " ".join(self.title.split())  # a title of several lines is no line of the prompt's own
        return f"[{number}] {closed(title)} ({self.figures})\n<source>\n{closed(text)}\n</source>"

    def stored(self) -> dict[str, Any]:
        given = {"ref": self.ref, "title": self.title, "share": self.share, "of_item": self.of_item}
        return {k: v for k, v in given.items() if v is not None}


def passes(document: Row, floor: float) -> bool:
    """Whether at least `floor` of a ranked document's current chunks are in the topic."""
    return bool(document["chunks"] / document["current_chunks"] >= floor)


def chosen(ranked: Sequence[Row], count: int, floor: float) -> list[Row]:
    """The `count` documents a topic is described from, of its documents in their rank: first those with at least
    `floor` of their current chunks in it, then by share alone; in their rank."""
    order = sorted(range(len(ranked)), key=lambda n: not passes(ranked[n], floor))
    return [ranked[n] for n in sorted(order[:count])]


def extract(chunks: Sequence[Row]) -> list[str]:
    """A document's `chunks`, in their order in it, as the pieces of one text."""
    pieces = [chunk["text"] for chunk in chunks[:1]]
    for before, chunk in itertools.pairwise(chunks):
        repeated = before["char_end"] - chunk["char_start"]
        if chunk["section_id"] == before["section_id"] and repeated >= 0:
            pieces.append(chunk["text"][repeated:])
        else:  # the splitter drops the white space between two chunks that follow each other
            pieces.append(("\n" if chunk["ordinal"] == before["ordinal"] + 1 else GAP) + chunk["text"])
    return pieces


def topic(conn: psycopg.Connection, named: dict[str, Any], given: dict[str, Any]) -> tuple[list[Source], str]:
    """The sources of the concept `named` names under the profile's `context`, and its figures for the prompt; no
    source when it has no document to rank."""
    rows = conn.cursor(row_factory=dict_row)
    every = named | {"type": "concept", "cover": 2, "limit": 2**31 - 1}  # no share before a document reaches 2
    ranked = rows.execute(RANKED, every).fetchall()
    count, floor = given["documents"], given["document_floor"]
    picked = chosen(ranked, count, floor)
    texts = _by_document(rows.execute(MEMBERS, named | {"documents": [r["document_id"] for r in picked]}).fetchall())
    made = [
        Source(
            f"document:{r['document_id']}",
            r["title"],
            r["share"],
            r["chunks"] / r["current_chunks"],
            f"{r['share']:.0%} of the subject; {r['chunks']} of its {r['current_chunks']} passages are in the subject",
            extract(texts[r["document_id"]]),
        )
        for r in picked
        if r["document_id"] in texts  # retired since the ranking was read
    ]
    passing = sum(passes(r, floor) for r in ranked)
    figures = (
        f"{sum(r['chunks'] for r in ranked)} passages of {len(ranked)} documents; the sources hold"
        f" {sum(s.share for s in made):.0%} of the subject; documents with at least {floor:.0%} of their passages in"
        f" it: {passing}"
    )
    return made, figures


def representative(
    conn: psycopg.Connection, named: dict[str, Any], given: dict[str, Any], chunks: Sequence[int]
) -> tuple[list[Source], str]:
    """The documents of a node's representative `chunks`, in the order the passport ranks them, as its sources."""
    listed = list(chunks[: given["chunks"]])
    rows = conn.cursor(row_factory=dict_row).execute(REPRESENTATIVE, named | {"chunks": listed}).fetchall()
    found = sorted(_by_document(rows).items(), key=lambda of: min(listed.index(c["chunk_id"]) for c in of[1]))
    made = [
        Source(f"document:{document}", of[0]["title"], 0.0, None, "passages that represent the subject", extract(of))
        for document, of in found[: given["documents"]]
    ]
    return made, "the sources are documents of the passages that represent the subject; their share of it is not known"


def _by_document(rows: Sequence[Row]) -> dict[Any, list[Row]]:
    return {key: list(of) for key, of in itertools.groupby(rows, key=lambda row: row["document_id"])}
