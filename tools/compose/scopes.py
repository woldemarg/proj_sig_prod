"""A scope's chunks counted without the service (docs/agent/01-toolset-ssd.md §4, §10): the contract views read whole
into plain sets, each clause evaluated on them by the letter of the specification, and random scopes over what a corpus
holds. The fixture's tests hold navigation's statements to it, and the gate of increment A3 does on a corpus
(docs/plans/scope-and-tool-calling.md, A3.7).

It shares no statement and no function with the service. The words of a text are its lexemes, read from ingestion's
table: no contract shows them, so the connection is an administrator's. `written` reads the texts instead.
"""

import random
import re
import uuid
from collections import defaultdict
from typing import Any

import psycopg

DAY = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])")
CURRENT = "corpus_id = %s AND batch_seq IS NOT NULL AND retired_batch_seq IS NULL"
LINKS = {"mention": ("mention",), "name": ("name",), "any": ("mention", "name")}


def day(metadata: dict[str, Any]) -> str | None:
    value = metadata.get("date")
    return value if isinstance(value, str) and DAY.fullmatch(value) else None


def kind(metadata: dict[str, Any]) -> str | None:
    value = metadata.get("kind")
    return value if isinstance(value, str) and 1 <= len(value) <= 32 else None


class Corpus:
    """What a corpus's contract views hold of its current chunks, under the analytics run `run`."""

    def __init__(self, conn: psycopg.Connection, corpus: str, run: str | uuid.UUID | None) -> None:
        self.conn, self.corpus = conn, corpus

        def rows(query: str, *params: Any) -> list[Any]:
            return conn.execute(query, params).fetchall()

        self.document = dict(rows(f"SELECT chunk_id, document_id FROM ingestion_api.chunks_v1 WHERE {CURRENT}", corpus))
        self.held: dict[uuid.UUID, set[int]] = defaultdict(set)  # a document's current chunks
        for chunk, document in self.document.items():
            self.held[document].add(chunk)
        metadata = dict(
            rows("SELECT document_id, metadata FROM ingestion_api.documents_v1 WHERE corpus_id = %s", corpus)
        )
        self.day = {document: day(metadata[document]) for document in self.held}
        self.kind = {document: kind(metadata[document]) for document in self.held}
        self.weight: dict[int, dict[int, float]] = defaultdict(dict)  # concept -> chunk -> weight
        query = "SELECT concept_id, chunk_id, weight FROM graph_api.chunk_concepts_v1 WHERE corpus_id = %s"
        for concept, chunk, weight in rows(query, corpus):
            if chunk in self.document:
                self.weight[concept][chunk] = weight
        self.linked: dict[tuple[str, int], set[int]] = defaultdict(set)  # (link type, entity) -> chunks
        query = "SELECT link_type, entity_id, chunk_id FROM graph_api.chunk_entities_v1 WHERE corpus_id = %s"
        for link, entity, chunk in rows(query, corpus):
            if chunk in self.document:
                self.linked[link, entity].add(chunk)
        self.concepts: dict[int, set[int]] = defaultdict(set)  # a community's, of either level, in the run
        self.level: dict[int, int] = {}
        parent = {}
        query = "SELECT community_id, level, parent_id FROM analytics_api.communities_v1 WHERE run_id = %s"
        for community, level, above in rows(query, run):
            self.level[community], parent[community] = level, above
        query = "SELECT community_id, concept_id FROM analytics_api.community_members_v1 WHERE run_id = %s"
        for community, concept in rows(query, run):
            self.concepts[community].add(concept)
            if parent[community] is not None:
                self.concepts[parent[community]].add(concept)

    def of(self, ref: str) -> set[int]:
        """The current chunks of a node or a document."""
        named, _, key = ref.partition(":")
        if named == "document":
            return self.held[uuid.UUID(key)]
        if named == "chunk":
            return {int(key)} & self.document.keys()
        concepts = {int(key)} if named == "concept" else self.concepts[int(key)]
        return {chunk for concept in concepts for chunk in self.weight.get(concept, ())}

    def holding(self, item: str) -> set[int]:
        """The current chunks that hold a word beginning with `item`, or `item` as a designation: a lexeme that begins
        with the whole of it, or its lexemes at the distances the index gives them, those that end it by their
        beginning; a signed number that is the last also without its sign and before a point."""
        query = "SELECT at, lexeme FROM unnest(to_tsvector('simple', ' ' || %s)), unnest(positions) at ORDER BY at"
        wanted = self.conn.execute(query, (item,)).fetchall()
        if not wanted:
            return set()
        first, last = wanted[0][0], wanted[-1][1]
        lower = item.lower()
        parts = [
            (at - first, lexeme, at == wanted[-1][0] or len(lexeme) > len(last) and lower.endswith(lexeme))
            for at, lexeme in wanted
        ]
        found = self.conn.execute(  # the chunks with a lexeme that begins as the first one does, every lexeme of each
            f"SELECT chunk_id, (SELECT jsonb_object_agg(at, lexeme) FROM unnest(lexemes), unnest(positions) at)"
            f" FROM ingestion.chunks WHERE {CURRENT}"
            f" AND EXISTS (SELECT FROM unnest(lexemes) WHERE starts_with(lexeme, %s))",
            (self.corpus, wanted[0][1]),
        ).fetchall()

        series = f"{last[1:]}." if re.match("-[0-9]", last) else None

        def at_place(held: dict[str, str], place: int, lexeme: str, begins: bool) -> bool:
            there = held.get(str(place), "")
            unsigned = lexeme == last and series is not None and there.startswith(series)
            return unsigned or (there.startswith(lexeme) if begins else there == lexeme)

        return {
            chunk
            for chunk, held in found
            if any(word.startswith(lower) for word in held.values())
            or any(all(at_place(held, int(start) + gap, w, begins) for gap, w, begins in parts) for start in held)
        }

    def written(self, item: str) -> set[int]:
        """The current chunks whose text holds `item` as it is written, letter case aside, where a word begins: told
        from the text alone, so that it does not share a mistake with what reads the index. The two differ where the
        index joins what stands before the item to it, as in a path or an address."""
        query = f"SELECT chunk_id, text FROM ingestion_api.chunks_v1 WHERE {CURRENT}"
        begins = re.compile(rf"(?<![^\W_]){re.escape(item)}", re.IGNORECASE)
        return {chunk for chunk, text in self.conn.execute(query, (self.corpus,)) if begins.search(text)}

    def clause(self, clause: dict[str, Any]) -> set[int]:
        """The current chunks that satisfy one clause."""
        if "any" in clause:
            return set().union(*(self.clause(branch) for branch in clause["any"]))
        if "not" in clause:
            return self.document.keys() - self.clause(clause["not"])
        if "in" in clause:
            return set().union(*(self.of(ref) for ref in clause["in"]))
        if "kind" in clause:
            return {chunk for chunk, document in self.document.items() if self.kind[document] in clause["kind"]}
        if "dated" in clause:
            low, high = clause["dated"].get("from", ""), clause["dated"].get("to", "9999-99-99")
            return {chunk for chunk, d in self.document.items() if (date := self.day[d]) and low <= date <= high}
        if "mentions" in clause:
            types = LINKS[clause.get("link", "mention")]
            entities = [int(ref.partition(":")[2]) for ref in clause["mentions"]]
            found = set().union(*(self.linked[t, e] for t in types for e in entities if (t, e) in self.linked))
        else:
            found = set().union(*(self.holding(item) for item in clause["text"]))
        if clause.get("within") == "document":
            found = set().union(*(self.held[self.document[chunk]] for chunk in found))
        return found

    def scope(self, scope: dict[str, Any]) -> tuple[set[int], int | None]:
        """The scope's chunks, and with a `dated` clause the documents without a date that satisfy its other clauses."""
        chunks = undated = set(self.document)
        clauses = scope.get("all", [])
        for clause in clauses:
            found = self.clause(clause)
            chunks = chunks & found
            if "dated" not in clause:
                undated = undated & found
        documents = {self.document[chunk] for chunk in undated}
        dated = any("dated" in clause for clause in clauses)
        return chunks, sum(self.day[document] is None for document in documents) if dated else None


def drawn(corpus: Corpus, words: list[str], rng: random.Random, clauses: int) -> dict[str, Any]:
    """A random scope of `clauses` clauses of every kind, over what the corpus holds and the text items `words`."""
    kinds = sorted({k for k in corpus.kind.values() if k}) or ["none"]
    days = sorted({d for d in corpus.day.values() if d}) or ["2020-01-01"]
    concepts, communities = sorted(corpus.weight), sorted(corpus.level)
    entities = sorted({entity for _, entity in corpus.linked})
    documents, chunks = sorted(corpus.held), sorted(corpus.document)

    def some(values: list[Any], most: int) -> list[Any]:
        return rng.sample(values, min(len(values), rng.randint(1, most)))

    def leaf() -> dict[str, Any]:
        which = rng.choice(["in", "in", "mentions", "mentions", "text"])
        if which == "in":
            refs: dict[str, list[Any]] = {
                "concept": concepts,
                "community": communities,
                "document": documents,
                "chunk": chunks,
            }
            of = rng.choice([k for k, values in refs.items() if values])
            also = rng.choice(["chunk", of])
            return {"in": [f"{of}:{n}" for n in some(refs[of], 3)] + [f"{also}:{n}" for n in some(refs[also], 1)]}
        found: dict[str, Any] = {"within": "document"} if rng.random() < 0.3 else {}
        if which == "mentions" and entities:
            link = {} if rng.random() < 0.5 else {"link": rng.choice(["mention", "name", "any"])}
            return {"mentions": [f"entity:{n}" for n in some(entities, 4)]} | link | found
        return {"text": some(words, 3)} | found

    def clause() -> dict[str, Any]:
        which = rng.choice(["leaf", "leaf", "leaf", "any", "not", "dated", "kind"])
        if which == "any":
            return {"any": [leaf() for _ in range(rng.randint(2, 4))]}
        if which == "not":
            return {"not": {"kind": some(kinds, 2)} if rng.random() < 0.2 else leaf()}
        if which == "kind":
            return {"kind": some(kinds, 2)}
        if which == "dated":
            low, high = sorted([rng.choice(days), rng.choice(days)])
            return {"dated": rng.choice([{"from": low}, {"to": high}, {"from": low, "to": high}, {}])}
        return leaf()

    return {"all": [clause() for _ in range(clauses)]}
