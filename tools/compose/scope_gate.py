"""The gate of increment A3 (docs/reports/scope-operations.md): the operations of a scope, asked through the proxy as a
reader, against counts made from the contract views by `scopes`.

    IG_API_URL=<proxy> IG_API_TOKEN=<reader's> IG_ADMIN_DATABASE_URL=<administrator> \\
        python scope_gate.py <corpus> <block> ...

The blocks, each a function here: `facets`, `documents`, `names`, `inside`, `reading`, `search`, `burst`, `same` (which
asks two releases, `IG_API_BEFORE` and `IG_API_AFTER`, without a proxy), and `timed` and `reported`, which decide
nothing. All of them read a quiet corpus. `mark` writes: a `date` and a `kind`, some of another form, on the documents
of a corpus that has none, so it is for a copy.

Prints counts and seconds, no name, title or text of the corpus's; exits 1 when a count of `wrong` is not zero.
"""

import functools
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import quantiles
from typing import Any

import httpx
import psycopg
import yaml
from jsonschema import Draft202012Validator
from scopes import CURRENT, Corpus, drawn

CONTRACT = Path(__file__).resolve().parents[2] / "docs" / "ssd" / "contracts" / "navigation.openapi.yaml"
SEED, SCOPES, PAGE = 20261225, 200, 200  # the scopes that select a chunk; the items of a page, as the API's most
WIDE = 20_000  # chunks; over a wider scope no facet is asked by both links, which the rules leave out
AT_ONCE = 8
EVERY_HIT = 2**31 - 1
GAP = "[…]"
DIMENSIONS: list[tuple[dict[str, Any], list[str]]] = [  # each with the orders it is asked in
    ({"by": "document"}, ["chunks", "of_item", "own", "date"]),
    ({"by": "concept"}, ["chunks", "of_item", "own"]),
    ({"by": "community", "level": 1}, ["chunks", "of_item", "own"]),
    ({"by": "community", "level": 2}, ["chunks", "of_item", "own"]),
    ({"by": "entity"}, ["own", "chunks", "of_item"]),
    ({"by": "label"}, []),
    ({"by": "chunk"}, []),
]
SIZES = (100, 1_000, 10_000, 10**9)  # the scopes' sizes that times are told by
# On half the documents a date and on one in five a value that is none: another form, a month 13, a number. On three in
# five a kind, of fourteen, and on one in ten an object or a text over the bound.
MARKS = """
UPDATE ingestion.documents d SET metadata = metadata || CASE
        WHEN at < 10 THEN jsonb_build_object('date', to_char(date '2020-01-01' + n %% 1800, 'YYYY-MM-DD'))
        WHEN at < 12 THEN '{"date": "15.03.2022"}'
        WHEN at = 12 THEN '{"date": "2022-13-01"}'
        WHEN at = 13 THEN '{"date": 2022}' ELSE '{}' END
    || CASE WHEN of < 12 THEN jsonb_build_object('kind', 'kind-' || n / 20 %% 14)
        WHEN of = 12 THEN '{"kind": {"of": 1}}'
        WHEN of = 13 THEN jsonb_build_object('kind', repeat('k', 33)) ELSE '{}' END
FROM (SELECT document_id, n, n %% 20 AS at, n / 7 %% 20 AS of FROM (
    SELECT document_id, (hashtextextended(document_id::text, 0) & 1073741823)::int AS n FROM ingestion.documents
    WHERE corpus_id = %s) h) x
WHERE x.document_id = d.document_id
"""


class Api:
    """The navigation API of one corpus: what it refused, what broke the contract, and how long each answer took."""

    def __init__(self, client: httpx.Client, corpus: str) -> None:
        self.client, self.path = client, f"/v1/corpora/{corpus}"
        self.contract = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
        self.failed: list[str] = []
        self.broken: list[str] = []
        self.seconds: dict[str, list[tuple[int, float]]] = defaultdict(list)

    @functools.cache  # noqa: B019 -- one for a run
    def shape(self, method: str, path: str) -> Draft202012Validator:
        answer = self.contract["paths"][f"/v1/corpora/{{corpus_id}}{path}"][method]["responses"]["200"]
        schema = answer["content"]["application/json"]["schema"]
        return Draft202012Validator(schema | {"components": self.contract["components"]})

    def ask(self, path: str, body: dict[str, Any] | None = None, kind: str = "", chunks: int = 0, **of: Any) -> Any:
        """An answer, or none where it was refused; `kind` and `chunks`, the scope's, say what its time is of."""
        method = "post" if body is not None else "get"
        more: dict[str, Any] = {"json": body} if body is not None else {"params": of.pop("params", None)}
        started = time.monotonic()
        answer = self.client.request(method, self.path + path.format(**of), **more)
        self.seconds[kind or path].append((chunks, time.monotonic() - started))
        if answer.status_code != 200:
            self.failed.append(f"{kind or path}: {answer.json()['error']['code']}")
            return None
        found = answer.json()
        if not self.shape(method, path).is_valid(found):
            self.broken.append(kind or path)
        return found

    def told(self) -> dict[str, Any]:
        """The run's failures, and each kind's times by the size of the scope: how many, median, 95th, most."""

        def of(seconds: list[float]) -> list[float]:
            cut = quantiles(seconds, n=20, method="inclusive")
            return [len(seconds), round(cut[9], 2), round(cut[18], 2), round(max(seconds), 2)]

        times: dict[str, Any] = {}
        for kind, taken in sorted(self.seconds.items()):
            by: dict[int, list[float]] = defaultdict(list)
            for chunks, seconds in taken:
                by[next(size for size in SIZES if chunks <= size)].append(seconds)
            times[kind] = {f"to {size}" if size < SIZES[-1] else "over": of(by[size]) for size in sorted(by)}
        return {"failed": Counter(self.failed), "against_the_contract": Counter(self.broken), "seconds": times}


class Gate:
    """What the blocks read: the API, the corpus counted from the views once for all of them, and a connection for the
    rest."""

    releases: tuple[httpx.Client, ...] = ()  # the one before and this one, for `same`

    def __init__(self, api: Api, conn: psycopg.Connection, corpus: str, scopes: int = SCOPES) -> None:
        self.api, self.conn, self.corpus, self.wanted = api, conn, corpus, scopes
        self.oracle = Corpus(conn, corpus, api.ask("/status")["run_id"])  # the run the API serves
        self.oracle.holding = functools.cache(self.oracle.holding)  # type: ignore[method-assign]
        self.rng = random.Random(SEED)

    def words(self, chunk: int) -> list[str]:
        """The words and designations of a chunk that a scope may name, a long word sometimes by its beginning."""
        found = re.findall(r"[^\W_]+(?:[-./][^\W_]+)*", self.oracle.texts[chunk])
        named = [item for item in found if sum(ch.isalpha() or ch.isdecimal() for ch in item) >= 3 and len(item) <= 100]
        return [w[:5] if len(w) > 7 and w.isalpha() and self.rng.random() < 0.3 else w for w in named] or ["none"]

    @functools.cached_property
    def scopes(self) -> list[tuple[dict[str, Any], set[int], int | None]]:
        """Random scopes of one to four clauses with their chunks, drawn around a chunk each, until as many as wanted
        select one; those that select none on the way are kept too."""
        found: list[tuple[dict[str, Any], set[int], int | None]] = []
        self.rng.seed(SEED)
        while sum(bool(chunks) for _, chunks, _ in found) < self.wanted:
            near = self.rng.choice(sorted(self.oracle.document))
            scope = drawn(self.oracle, self.words(near), self.rng, len(found) % 4 + 1, near)
            found.append((scope, *self.oracle.scope(scope)))
        return found


def facets(g: Gate) -> dict[str, Any]:
    """Criteria 1, 8, 9 and 11: every dimension of every scope, its first page and a page anywhere in the list, in an
    order and by a link drawn at random; the scope's size with each."""
    wrong, items, pages = Counter[str](), 0, 0
    for scope, chunks, undated in g.scopes:
        documents = len({g.oracle.document[chunk] for chunk in chunks})
        size = {"chunks": len(chunks), "documents": documents} | ({} if undated is None else {"undated": undated})
        for dimension, orders in DIMENSIONS:
            body: dict[str, Any] = dimension | ({"order": g.rng.choice(orders)} if orders else {})
            if body["by"] in ("entity", "label"):
                body["link"] = g.rng.choice(["mention", "name", "any"][: 2 if len(chunks) > WIDE else 3])
            expected = g.oracle.facet(scope, **body)
            for at in dict.fromkeys([0, g.rng.randrange(max(len(expected), 1))]):
                asked = {"scope": scope, "limit": PAGE, "cursor": str(at)} | body
                kind = " ".join(str(v) for v in dimension.values())
                answer = g.api.ask("/chunks:facet", asked, f"facet by {kind}", len(chunks))
                if answer is None:
                    continue
                want = expected[at : at + PAGE]
                got = [
                    {key: item[key] for key in of}
                    for item, of in zip(answer["items"], want or [{}] * PAGE, strict=False)
                ]
                wrong["scope size"] += answer["scope_size"] != size
                wrong["items"] += got != want or len(answer["items"]) != len(want) or answer["total"] != len(expected)
                pages, items = pages + 1, items + len(want)
    empty = sum(not chunks for _, chunks, _ in g.scopes)
    return {"wrong": wrong, "scopes": len(g.scopes), "empty": empty, "pages": pages, "items": items}


def documents(g: Gate) -> dict[str, Any]:
    """Criterion 2: each community of the served run and as many concepts as scopes wanted, its documents by `facet`
    against the node's documents operation."""
    concepts = sorted(g.oracle.weight)
    refs = [f"community:{c}" for c in sorted(g.oracle.level)]
    refs += [f"concept:{c}" for c in g.rng.sample(concepts, min(g.wanted, len(concepts)))]
    wrong, listed = Counter[str](), 0
    for ref in refs:
        given = {"coverage": 1, "limit": PAGE}
        own = g.api.ask("/nodes/{node_ref}/documents", kind="a node's documents", node_ref=ref, params=given)
        counted: dict[str, int] = {}
        cursor: dict[str, str] = {}
        while cursor is not None and own is not None:
            asked = {"scope": {"all": [{"in": [ref]}]}, "by": "document", "limit": PAGE} | cursor
            page = g.api.ask("/chunks:facet", asked, "facet of a node by document")
            if page is None:
                break
            counted |= {item["ref"]: item["chunks"] for item in page["items"]}
            if page["next_cursor"] is None:
                break
            cursor = {"cursor": page["next_cursor"]}
        if own is None:
            continue
        there = {f"document:{item['document']['document_id']}": item["chunks"] for item in own["items"]}
        wrong["documents"] += own["total"] != len(counted) or any(counted.get(d) != n for d, n in there.items())
        listed += len(there)
    return {"wrong": wrong, "nodes": len(refs), "documents": listed}


def names(g: Gate) -> dict[str, Any]:
    """Criterion 3: each form the registry's contract shows gives its entities as `exact` matches, and each mentioned
    entity comes for its own name. Told beside them, since the rules ask nothing of it: how many `exact` matches of a
    form have neither it nor its words without an article, as a form or as a name."""
    forms = "SELECT form_words, array_agg(DISTINCT entity_id) FROM entity_api.forms_v1 WHERE corpus_id = %s GROUP BY 1"
    own = """SELECT canonical_form, array_agg(DISTINCT entity_id) FROM entity_api.entities_v1
        JOIN graph_api.chunk_entities_v1 l USING (corpus_id, entity_id) JOIN ingestion_api.chunks_v1 c
            USING (corpus_id, chunk_id)
        WHERE corpus_id = %s AND l.link_type = 'mention' AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
        GROUP BY 1"""
    named: dict[str, set[str]] = defaultdict(set)  # the entities by each form and each name
    every = f"{forms} UNION ALL SELECT lower(canonical_form), array_agg(entity_id) FROM entity_api.entities_v1"
    for name, ids in g.conn.execute(f"{every} WHERE corpus_id = %s GROUP BY 1", (g.corpus, g.corpus)):
        named[name] |= {f"entity:{entity}" for entity in ids}
    told: dict[str, Any] = {"wrong": Counter[str]()}
    for kind, query in (("form", forms), ("own name", own)):
        rows = g.conn.execute(query, (g.corpus,)).fetchall()
        asked = [(name, ids) for name, ids in rows if len(name) <= 200]

        def held(one: tuple[str, list[int]], kind: str = kind) -> tuple[int, int]:
            answer = g.api.ask("/entities:search", {"name": one[0], "limit": PAGE}, f"entities by {kind}")
            if answer is None:
                return 0, 0
            exact = {item["ref"] for item in answer["items"] if item["match"] == "exact"}
            meant = named[one[0]] | named[re.sub("^(the|a|an) ", "", one[0])]
            return sum(f"entity:{entity}" not in exact for entity in one[1]), len(exact - meant)

        with ThreadPoolExecutor(AT_ONCE) as threads:
            missed, beside = map(sum, zip(*threads.map(held, asked), strict=True))
        told["wrong"][kind] = missed
        told[kind] = {"names": len(asked), "too long to ask": len(rows) - len(asked)}
        told[kind] |= {"exact beside": beside} if kind == "form" else {}
    return told


def inside(g: Gate) -> dict[str, Any]:
    """Criterion 8 of 07 §10, inside each scope: an entity that the scope mentions comes for its own name, and every
    entity that comes counts the scope's chunks as the facet by entity does; none that the scope does not mention."""
    query = "SELECT entity_id, canonical_form FROM entity_api.entities_v1 WHERE corpus_id = %s"
    own = {entity: name for entity, name in g.conn.execute(query, (g.corpus,)) if 0 < len(name) <= 200}
    wrong, listed = Counter[str](), 0
    for scope, chunks, _ in g.scopes:
        counts = {item["ref"]: item["chunks"] for item in g.oracle.facet(scope, "entity")}
        named = sorted(e for e in own if f"entity:{e}" in counts) or sorted(own)
        entity = g.rng.choice(named)
        body = {"name": own[entity], "scope": scope, "limit": PAGE}
        answer = g.api.ask("/entities:search", body, "entities inside a scope", len(chunks))
        if answer is not None:
            found = {item["ref"]: item["chunks"] for item in answer["items"]}
            wrong["chunks"] += any(counts.get(ref) != count for ref, count in found.items())
            wrong["own name"] += (f"entity:{entity}" in found) != (f"entity:{entity}" in counts)
            listed += len(found)
    return {"wrong": wrong, "scopes": len(g.scopes), "entities": listed}


def reading(g: Gate) -> dict[str, Any]:
    """Criteria 4 and 10: whole documents read on by `next`, half of them the longest of the corpus, and the scopes'
    texts with their neighbours, at budgets drawn at random. The text of an extract is told from its chunks' places in
    their sections: each character once, whatever the chunks share."""
    columns = "chunk_id, section_id, ordinal, char_start, text"
    wrong, told = Counter[str](), Counter[str]()

    def rows(document: Any) -> dict[int, tuple[Any, ...]]:
        query = f"SELECT {columns} FROM ingestion_api.chunks_v1 WHERE {CURRENT} AND document_id = %s ORDER BY ordinal"
        return {row[0]: row for row in g.conn.execute(query, (g.corpus, document))}

    def bare(text: str) -> str:
        return "".join(text.replace(GAP, "").split())

    def checked(answer: dict[str, Any], budget: int, held: dict[str, dict[int, tuple[Any, ...]]]) -> None:
        wrong["over the budget"] += sum(len(e["text"]) for e in answer["extracts"]) > budget or answer["chars"] > budget
        for extract in answer["extracts"]:
            places: dict[tuple[int, int], str] = {}  # in the order of the document: each place of a section once
            for ref in extract["chunks"]:
                _, section, _, start, text = held[extract["document"]["ref"]][int(ref.partition(":")[2])]
                places |= {(section, start + n): ch for n, ch in enumerate(text)}
            whole, given = bare("".join(places.values())), bare(extract["text"])
            cut = len(extract["chunks"]) == 1 and len(extract["text"]) == budget  # the one chunk that a budget may cut
            wrong["text"] += not whole.startswith(given) if cut else whole != given
            told["extracts"] += 1

    by_length = sorted(g.oracle.held, key=lambda d: (-len(g.oracle.held[d]), d))
    half = g.wanted // 2
    chosen = by_length[:half] + g.rng.sample(by_length[half:], min(half, len(by_length[half:])))
    for document in chosen:
        held = rows(document)
        ref, around = f"document:{document}", g.rng.randint(0, 3)
        budget = g.rng.randint(max(len(row[4]) for row in held.values()), PAGE * 100)
        read: list[int] = []
        going: dict[str, str] = {}
        while True:
            body = {"refs": [ref], "around": around, "max_chars": budget} | going
            answer = g.api.ask("/chunks:read", body, "read a document on")
            if answer is None or not answer["extracts"]:
                break
            checked(answer, budget, {ref: held})
            [extract] = answer["extracts"]
            read += [int(chunk.partition(":")[2]) for chunk in extract["chunks"]]
            told["readings"] += 1
            if extract["next"] is None:
                break
            going = {"from": extract["next"]}
        wrong["chunks of a document"] += read != list(held)
    query = f"SELECT document_id, array_agg(chunk_id ORDER BY ordinal) FROM ingestion_api.chunks_v1 WHERE {CURRENT}"
    ordered: dict[Any, list[int]] = dict(g.conn.execute(f"{query} GROUP BY 1", (g.corpus,)).fetchall())
    for scope, chunks, _ in g.scopes:
        budget, around = g.rng.choice([200, 2_000, PAGE * 100]), g.rng.randint(0, 3)
        body = {"scope": scope, "max_chars": budget, "around": around}
        answer = g.api.ask("/chunks:read", body, "read a scope", len(chunks))
        if answer is None:
            continue
        held_by = {e["document"]["ref"]: rows(e["document"]["ref"].partition(":")[2]) for e in answer["extracts"]}
        checked(answer, budget, held_by)
        want: dict[str, list[int]] = {}  # each document's chosen chunks and their neighbours, most chosen first
        for d in sorted({g.oracle.document[c] for c in chunks}, key=lambda d: (-len(g.oracle.held[d] & chunks), d)):
            near = {n + k for n, c in enumerate(ordered[d]) if c in chunks for k in range(-around, around + 1)}
            want[f"document:{d}"] = [c for n, c in enumerate(ordered[d]) if n in near]
        given = {e["document"]["ref"]: [int(c.partition(":")[2]) for c in e["chunks"]] for e in answer["extracts"]}
        left = {"documents": len(want) - len(given)}
        left["chunks"] = sum(map(len, want.values())) - sum(map(len, given.values()))
        in_order = list(given) == list(want)[: len(given)] and all(
            own == want[d][: len(own)] for d, own in given.items()
        )
        wrong["chunks of a scope"] += not in_order or answer["left"] != left or bool(given) != bool(chunks)
        for d, own in given.items():  # a chosen chunk in each, but in one that the whole budget does not bring to it
            to_first = want.get(d, [])[: next((n for n, c in enumerate(want.get(d, [])) if c in chunks), 0) + 1]
            fits = sum(len(held_by[d][c][4]) + len(GAP) + 4 for c in to_first) <= budget
            wrong["no chosen chunk"] += not chunks & set(own) and (len(given) > 1 or fits)
            told["with neighbours"] += not chunks >= set(own)
    return {"wrong": wrong, "documents": len(chosen)} | told


def question(g: Gate, chunk: int, words: int) -> str:
    """So many words of a chunk that follow one another."""
    held = g.oracle.texts[chunk].split()
    start = g.rng.randrange(max(len(held) - words, 0) + 1)
    return " ".join(held[start : start + words])[:2000] or "none"


def search(g: Gate) -> dict[str, Any]:
    """Criterion 7: inside each scope, `lexical` gives the scope's chunks in the order of their scores in the corpus."""
    wrong, hits = Counter[str](), 0
    for scope, chunks, _ in g.scopes:
        asked = question(g, g.rng.choice(sorted(chunks or g.oracle.document)), g.rng.randint(1, 8))
        query = "SELECT chunk_id, score FROM ingestion_api.lexical_search_v1(%s, %s, %s)"
        scored = g.conn.execute(query, (g.corpus, asked, EVERY_HIT)).fetchall()
        want = sorted(((c, s) for c, s in scored if c in chunks), key=lambda hit: (-hit[1], hit[0]))[:100]
        body = {"query": asked, "mode": "lexical", "k": 100, "scope": scope}
        answer = g.api.ask("/search", body, "search a scope, lexical", len(chunks))
        if answer is not None:
            wrong["results"] += [(r["chunk_id"], r["score"]) for r in answer["results"]] != want
            wrong["outside"] += not all(r["in_scope"] for r in answer["results"])
            hits += len(want)
    return {"wrong": wrong, "searches": len(g.scopes), "hits": hits}


def burst(g: Gate) -> dict[str, Any]:
    """The timeout under eight scoped `bridge` searches at once, each a question of several words: none is cancelled.
    The same questions one at a time beside them, in `hybrid` mode too. Of criterion 10 of 07 §10: nothing outside the
    scope comes but a bridge of a search that may reach the corpus, and each result says whether it lies inside."""
    asked, hybrid = [], []
    for scope, chunks, _ in g.scopes:
        body = {"query": question(g, g.rng.choice(sorted(chunks or g.oracle.document)), 12), "scope": scope, "k": 50}
        asked.append((body | {"mode": "bridge", "reach": g.rng.choice(["scope", "corpus"])}, chunks))
        hybrid.append((body | {"mode": "hybrid"}, chunks))
    told = Counter[str]()

    def one(body: dict[str, Any], chunks: set[int], kind: str) -> Counter[str]:
        answer = g.api.ask("/search", body, kind, len(chunks))
        found = [(r["chunk_id"] in chunks, r["in_scope"], r["role"]) for r in (answer or {"results": []})["results"]]
        told.update(results=len(found), outside=sum(not held for held, _, _ in found))
        free = body.get("reach") == "corpus"
        return Counter(
            {
                "another mode": int(answer is not None and answer["mode_used"] != body["mode"]),
                "outside": sum(not held and not (free and role == "bridge") for held, _, role in found),
                "in_scope": sum(held != said for held, said, _ in found),
            }
        )

    wrong = Counter[str]()
    for kind, bodies in (("one scoped search", asked), ("one scoped search, hybrid", hybrid)):
        for body, chunks in bodies:
            wrong.update(one(body, chunks, kind))
    with ThreadPoolExecutor(AT_ONCE) as threads:
        for of in threads.map(lambda of: one(of[0], of[1], "eight scoped searches at once"), asked):
            wrong.update(of)
    return {"wrong": wrong, "searches": 3 * len(asked)} | told


def same(g: Gate) -> dict[str, Any]:
    """Criterion 5: a search without a scope answers as the release before did, but for a result's document and its
    topics, which a release before theirs did not name, and for its snippet, which only shows the passage."""
    wrong, results = Counter[str](), 0
    for n in range(g.wanted):
        asked = question(g, g.rng.choice(sorted(g.oracle.document)), g.rng.randint(1, 12))
        for mode in ("hybrid", "bridge", "lexical"):
            body = {"query": asked, "mode": mode, "k": 100 if n % 2 else 10, "explain": True}
            answers = [c.post(f"/v1/corpora/{g.corpus}/search", json=body).json() for c in g.releases]
            if not g.api.shape("post", "/search").is_valid(answers[1]):
                g.api.broken.append(mode)
            had = {key for result in answers[0].get("results", []) for key in ("document", "topics") if key in result}
            for result in (one for answer in answers for one in answer.get("results", [])):
                result.pop("snippet", None)
            for result in answers[1].get("results", []):
                wrong["no document"] += "document" not in result
                for key in {"document", "topics"} - had:
                    result.pop(key, None)
            wrong[mode] += answers[0] != answers[1]
            wrong["another mode"] += answers[0].get("mode_used") != mode  # nor was it refused
            results += len(answers[0].get("results", []))
    return {"wrong": wrong, "questions": g.wanted, "results": results}


def timed(g: Gate) -> dict[str, Any]:
    """Times that decide nothing, for a stand with nothing else to do: the corpus's facts, each facet of the whole
    corpus, the facets by many links that the rules leave out, and one search inside a scope and without one (TQ-2)."""
    whole = len(g.oracle.document)
    for _ in range(5):
        g.api.ask("/status/documents")
        for dimension, _ in DIMENSIONS:
            for link in ("mention", "any") if dimension["by"] in ("entity", "label") else (None,):
                body: dict[str, Any] = {"scope": {}} | dimension | ({"link": link} if link else {})
                kind = " ".join(str(v) for v in body.values() if v != {})
                g.api.ask("/chunks:facet", body, f"whole corpus by {kind}", whole)
    every: dict[str, Any] = {"all": [{"not": {"kind": ["none"]}}]}  # a clause that every chunk satisfies
    wide = [(every, whole)] * 3 + [(scope, len(chunks)) for scope, chunks, _ in g.scopes if len(chunks) > WIDE][:5]
    for scope, size in wide:
        of = "every chunk, by a clause" if scope is every else "a wide scope"
        for link in ("any", "name", "mention"):
            g.api.ask("/chunks:facet", {"scope": scope, "by": "label", "link": link}, f"{of}, label {link}", size)
            for order in ("own", "of_item", "chunks"):
                body = {"scope": scope, "by": "entity", "link": link, "order": order}
                g.api.ask("/chunks:facet", body, f"{of}, entity {link} {order}", size)
    common = """SELECT word FROM ts_stat(format('SELECT lexemes FROM ingestion.chunks WHERE corpus_id = %%L', %s::text))
        ORDER BY ndoc DESC, word LIMIT 1"""
    [(commonest,)] = g.conn.execute(common, (g.corpus,)).fetchall()
    for scope, chunks, _ in g.scopes[:100]:
        near = g.rng.choice(sorted(chunks or g.oracle.document))
        for asked, words_of in ((question(g, near, 8), "eight words"), (commonest, "the commonest word")):
            for inside in ({"scope": scope}, {}):
                body = {"query": asked, "mode": "lexical", "k": 100} | inside
                g.api.ask("/search", body, f"{words_of}, {'scoped' if inside else 'unscoped'}", len(chunks))
    return {"wrong": Counter[str]()}


def reported(g: Gate) -> dict[str, Any]:
    """What else decides nothing: the topic that a chunk's own text finds first, and where a word's chunks by the index
    are not those by the text."""
    leads: Counter[str] = Counter()
    for chunk in g.rng.sample(sorted(g.oracle.document), min(g.wanted, len(g.oracle.document))):
        weights = {c: w[chunk] for c, w in g.oracle.weight.items() if chunk in w}
        answer = g.api.ask(
            "/nodes:search", {"query": g.oracle.texts[chunk][:2000], "limit": 1}, "topics by a chunk's text"
        )
        if not (answer and answer["items"] and weights):
            leads["no topic"] += 1
            continue
        [first] = answer["items"]
        leads["dense" if answer["mode_used"] == "dense" else "lexical"] += 1
        leads["its heaviest topic"] += first["ref"] == f"concept:{max(weights, key=lambda c: (weights[c], -c))}"
        leads["one of its topics"] += int(first["ref"].partition(":")[2]) in weights
    words = Counter[str]()
    for scope, _, _ in g.scopes[:50]:
        leaves = [leaf for clause in scope["all"] for leaf in clause.get("any", [clause.get("not", clause)])]
        for item in {item for leaf in leaves for item in leaf.get("text", [])}:
            index, text = g.oracle.holding(item), g.oracle.written(item)
            words["items"] += 1
            words["differ"] += index != text
            words["chunks by the index alone"] += len(index - text)
            words["chunks by the text alone"] += len(text - index)
    return {"wrong": Counter[str](), "first topic": leads, "words": words}


BLOCKS: dict[str, Callable[[Gate], dict[str, Any]]] = {
    f.__name__: f for f in (facets, documents, names, inside, reading, search, burst, same, timed, reported)
}


def failing(block: str, found: dict[str, Any], api: Api) -> bool:
    """Whether what a block found fails the gate: an answer against the contract in any of them, and in one that decides
    a rule a wrong count or a refused request."""
    decides = block not in ("timed", "reported")
    return bool(api.broken) or decides and bool(any(found["wrong"].values()) or api.failed)


def mark(conn: psycopg.Connection, corpus: str) -> int:
    """The documents that a copy's made-up dates and kinds were written on; none where the corpus has any already."""
    own = "SELECT count(*) FROM ingestion.documents WHERE corpus_id = %s AND metadata ?| ARRAY['date', 'kind']"
    [(held,)] = conn.execute(own, (corpus,)).fetchall()
    if held:
        sys.exit(f"{held} documents of the corpus have a date or a kind already, which the marks would replace")
    return conn.execute(MARKS, (corpus,)).rowcount


def main(corpus: str, *blocks: str) -> int:
    broken = False
    reader = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with psycopg.connect(os.environ["IG_ADMIN_DATABASE_URL"]) as conn:
        if blocks == ("mark",):
            print(json.dumps({"documents": mark(conn, corpus)}))
            return 0
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        with httpx.Client(base_url=os.environ["IG_API_URL"], headers=reader, timeout=60) as client:
            gate = Gate(Api(client, corpus), conn, corpus)
            print(json.dumps({"scopes": len(gate.scopes)}), flush=True)
            for block in blocks:
                gate.api, gate.rng = Api(client, corpus), random.Random(f"{SEED} {block}")
                if block == "same":
                    as_reader = {"X-User-Id": "gate", "X-User-Roles": "reader"}
                    urls = os.environ["IG_API_BEFORE"], os.environ["IG_API_AFTER"]
                    gate.releases = tuple(httpx.Client(base_url=url, headers=as_reader, timeout=60) for url in urls)
                found = BLOCKS[block](gate)
                told = {"block": block} | found | gate.api.told()
                print(json.dumps(told, ensure_ascii=False), flush=True)
                broken |= failing(block, found, gate.api)
    return int(broken)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
