"""A scope's chunks counted without the service (docs/agent/01-toolset-ssd.md §4, §10): the contract views read whole
into plain sets, each clause evaluated on them by the letter of the specification, and random scopes over what a corpus
holds. The fixture's tests hold navigation's statements to it, and the gate of increment A3 does on a corpus
(`scope_gate.py`).

It shares no statement and no function with the service. The words of a text are its lexemes, read from ingestion's
table: no contract shows them, so the connection is an administrator's. `written` reads the texts instead.
"""

import functools
import random
import re
import uuid
from bisect import bisect_left
from collections import defaultdict
from fractions import Fraction
from itertools import islice, takewhile
from operator import itemgetter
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
        self.score: dict[int, dict[int, float]] = defaultdict(dict)  # entity -> chunk -> its best link's score
        query = "SELECT link_type, entity_id, chunk_id, score FROM graph_api.chunk_entities_v1 WHERE corpus_id = %s"
        for link, entity, chunk, score in rows(query, corpus):
            if chunk in self.document:
                self.linked[link, entity].add(chunk)
                if score is not None:
                    self.score[entity][chunk] = max(score, self.score[entity].get(chunk, score))
        self.label = dict(rows("SELECT entity_id, label FROM entity_api.entities_v1 WHERE corpus_id = %s", corpus))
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

    @functools.cached_property
    def references(self) -> dict[str, list[Any]]:
        """What a scope may refer to, by its kind."""
        return {
            "concept": sorted(self.weight),
            "community": sorted(self.level),
            "document": sorted(self.held),
            "chunk": sorted(self.document),
            "entity": sorted({entity for _, entity in self.linked}),
        }

    def of(self, ref: str) -> set[int]:
        """The current chunks of a node or a document."""
        named, _, key = ref.partition(":")
        if named == "document":
            return self.held[uuid.UUID(key)]
        if named == "chunk":
            return {int(key)} & self.document.keys()
        concepts = {int(key)} if named == "concept" else self.concepts[int(key)]
        return {chunk for concept in concepts for chunk in self.weight.get(concept, ())}

    @functools.cached_property
    def texts(self) -> dict[int, str]:
        query = f"SELECT chunk_id, text FROM ingestion_api.chunks_v1 WHERE {CURRENT}"
        return dict(self.conn.execute(query, (self.corpus,)).fetchall())

    @functools.cached_property
    def lexemes(self) -> list[tuple[str, list[int]]]:
        """Every lexeme of the current chunks with the chunks that hold it, in the order of its letters."""
        query = f"SELECT lexeme, array_agg(chunk_id) FROM ingestion.chunks, unnest(lexemes) WHERE {CURRENT} GROUP BY 1"
        return sorted(self.conn.execute(query, (self.corpus,)).fetchall())

    def beginning(self, word: str) -> set[int]:
        """The current chunks with a lexeme that begins with `word`."""
        first = bisect_left(self.lexemes, word, key=itemgetter(0))
        begun = takewhile(lambda held: held[0].startswith(word), islice(self.lexemes, first, None))
        return {chunk for _, chunks in begun for chunk in chunks}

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
        begun = self.beginning(wanted[0][1])
        if [lexeme for _, lexeme in wanted] == [lower]:  # a word: nothing more to ask of its chunks
            return begun
        found = self.conn.execute(  # every lexeme of the chunks with one that begins as the first one does
            "SELECT chunk_id, (SELECT jsonb_object_agg(at, lexeme) FROM unnest(lexemes), unnest(positions) at)"
            " FROM ingestion.chunks WHERE chunk_id = ANY(%s)",
            (list(begun),),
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
        begins = re.compile(rf"(?<![^\W_]){re.escape(item)}", re.IGNORECASE)
        return {chunk for chunk, text in self.texts.items() if begins.search(text)}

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

    def weights(self, scope: dict[str, Any], chunks: set[int]) -> dict[int, float | None]:
        """What each of the scope's chunks weighs: its memberships in the concepts that the scope names, by themselves
        or through a community, summed by the concepts' ids; else its best link to the entities it names."""
        named: dict[str, set[int]] = defaultdict(set)
        for clause in scope.get("all", []):
            for leaf in clause.get("any", [clause]):
                for ref in leaf.get("in", []) + leaf.get("mentions", []):
                    kind, _, key = ref.partition(":")
                    if kind != "document":
                        named[kind].add(int(key))
        if named["concept"] or named["community"]:
            weights: dict[int, float | None] = {}
            concepts = named["concept"].union(*(self.concepts[community] for community in named["community"]))
            for chunk in chunks:
                total = 0.0  # added one by one, as the database adds them: `sum` corrects its rounding
                for concept in sorted(concepts & self.weight.keys()):
                    total += self.weight[concept].get(chunk, 0.0)
                weights[chunk] = total
            return weights
        scores = [self.score[entity] for entity in named["entity"] if entity in self.score]
        return {chunk: max((s[chunk] for s in scores if chunk in s), default=None) for chunk in chunks}

    def facet(
        self,
        scope: dict[str, Any],
        by: str,
        order: str | None = None,
        level: int = 2,
        link: str = "mention",
        labels: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """The items of a facet of the scope, all of them in their order (docs/agent/01-toolset-ssd.md §5.5): what each
        counts, by its reference."""
        chunks, _ = self.scope(scope)
        if by == "chunk":
            weights = self.weights(scope, chunks)
            heaviest = sorted(chunks, key=lambda c: (weights[c] is None, -(weights[c] or 0.0), c))
            return [{"ref": f"chunk:{chunk}", "weight": weights[chunk]} for chunk in heaviest]
        own: dict[Any, set[int]]  # an item's own current chunks
        if by == "document":
            own = dict(self.held)
        elif by == "concept":
            own = {concept: set(weights) for concept, weights in self.weight.items()}
        elif by == "community":
            own = {c: self.of(f"community:{c}") for c, at in self.level.items() if at == level}
        else:
            own = defaultdict(set)
            for (kind, entity), linked in self.linked.items():
                if kind in LINKS[link] and (labels is None or self.label[entity] in labels):
                    own[entity] |= linked
        held = {key: found for key, of in own.items() if (found := of & chunks)}
        if by == "label":
            entities: dict[str, set[int]] = defaultdict(set)
            for entity in held:
                entities[self.label[entity]].add(entity)
            counted = [
                {"label": label, "entities": len(those), "chunks": len(set().union(*(held[e] for e in those)))}
                for label, those in entities.items()
            ]
            return sorted(counted, key=lambda item: (-item["chunks"], item["label"]))
        order = order or ("own" if by == "entity" else "chunks")
        keys = sorted(key for key, found in held.items() if order != "of_item" or len(found) >= 2)
        if order == "date":
            keys.sort(key=lambda key: self.day[key] or "", reverse=True)  # stable: a tie stays in the ids' order
        else:
            power = {"chunks": 1, "of_item": 1, "own": 2}[order]
            keys.sort(key=lambda key: -Fraction(len(held[key]) ** power, 1 if order == "chunks" else len(own[key])))
        return [
            {
                "ref": f"{by}:{key}",
                "chunks": len(held[key]),
                "share": len(held[key]) / len(chunks),
                "of_item": len(held[key]) / len(own[key]),
            }
            for key in keys
        ]


def drawn(
    corpus: Corpus, words: list[str], rng: random.Random, clauses: int, near: int | None = None
) -> dict[str, Any]:
    """A random scope of `clauses` clauses of every kind, over what the corpus holds and the text items `words`. With
    `near`, each list of references outside a `not` names one that this chunk belongs to or mentions: on a large corpus
    clauses drawn apart from each other have no chunk in common."""
    kinds = sorted({k for k in corpus.kind.values() if k}) or ["none"]
    days = sorted({d for d in corpus.day.values() if d}) or ["2020-01-01"]
    of = corpus.references
    held: dict[str, list[Any]] = {}
    if near is not None:
        activated = {concept for concept, weights in corpus.weight.items() if near in weights}
        held = {
            "concept": sorted(activated),
            "community": [community for community in of["community"] if activated & corpus.concepts[community]],
            "document": [corpus.document[near]],
            "chunk": [near],
            "entity": [
                entity for (kind, entity), of_it in corpus.linked.items() if kind == "mention" and near in of_it
            ],
        }

    def some(values: list[Any], most: int, held: list[Any] | None = None) -> list[Any]:
        found = rng.sample(values, min(len(values), rng.randint(1, most)))
        return list(dict.fromkeys([rng.choice(held), *found[1:]])) if held else found

    def leaf(held: dict[str, list[Any]]) -> dict[str, Any]:
        which = rng.choice(["in", "in", "mentions", "mentions", "text"])
        if which == "in":
            kind = rng.choice([k for k, values in of.items() if values and k != "entity"])
            also = rng.choice(["chunk", kind])
            refs = [f"{kind}:{n}" for n in some(of[kind], 3, held.get(kind))]
            return {"in": refs + [f"{also}:{n}" for n in some(of[also], 1)]}
        found: dict[str, Any] = {"within": "document"} if rng.random() < 0.3 else {}
        if which == "mentions" and of["entity"]:
            link = {} if rng.random() < 0.5 else {"link": rng.choice(["mention", "name", "any"])}
            return {"mentions": [f"entity:{n}" for n in some(of["entity"], 4, held.get("entity"))]} | link | found
        return {"text": some(words, 3)} | found

    def clause() -> dict[str, Any]:
        which = rng.choice(["leaf", "leaf", "leaf", "any", "not", "dated", "kind"])
        if which == "any":
            return {"any": [leaf(held) for _ in range(rng.randint(2, 4))]}
        if which == "not":
            return {"not": {"kind": some(kinds, 2)} if rng.random() < 0.2 else leaf({})}
        if which == "kind":
            return {"kind": some(kinds, 2)}
        if which == "dated":
            low, high = sorted([rng.choice(days), rng.choice(days)])
            return {"dated": rng.choice([{"from": low}, {"to": high}, {"from": low, "to": high}, {}])}
        return leaf(held)

    return {"all": [clause() for _ in range(clauses)]}
