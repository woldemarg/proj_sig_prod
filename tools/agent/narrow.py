"""The bench of narrow subjects (docs/plans/narrow-subjects.md, N1.1): of what bears on a question, the share that a way
of ranking passages puts first, and the nodes of the map that a way of grouping them leads to. No model is asked: the
questions and what bears on them are those of `places.py`.

    IG_ADMIN_DATABASE_URL=<administrator> IG_LLM_GATEWAY_URL=<gateway> IG_SERVICE_TOKEN=<navigation's> \\
        python narrow.py vectors <corpus> <cache> <unit> ...
        python narrow.py search <set> <corpus> <cache> <folder> <mode> <way> ...
    <the same> IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> \\
        python narrow.py nodes <set> <corpus> <cache> <folder> <the agent's search> <the pool's way>
        python narrow.py served <set> <corpus> <cache> <folder>
    IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> python narrow.py timed <set> <corpus> [<folder>]

`<set>` and `<folder>` are those of `places.py`. `<cache>`, a folder outside git, keeps the corpus's vectors and those
of its windows (`windows.py`) by unit, `<sentences>.<step>`: `vectors` writes them, embedded by the corpus's own
profile as passages are, and writes a unit again where the corpus or the cut is not what its file was made of.

**A way** is written `<fusion>:<weight>[@<unit>[+<feedback>]][/<dimensions>][*]`, of a passage's cosine `p`, its share
`w` of the best lexical score, and its best window's cosine `s`:

- `passage`: `p` + weight · `w`, as `POST /search` ranks today, `passage:0.1` in `bridge` and `passage:0.3` in `hybrid`;
- `window`: `s` + weight · `w`; `max`: the greater of `p` and `s`, + weight · `w`;
- `kept`: the greater of `p` + 0.3 · `w` and weight · `s`, so that a window without the question's
  words loses nothing by it;
- `ranks`: by the places in the three lists alone, reciprocal, the first of all being 1.

`+<feedback>` asks the windows a second time by the question's vector joined with the mean of its so many best windows,
the nearest as near as before. Each vector is cut to its first `<dimensions>` and has unit length again; windows are in
half precision. `*` asks each question in its other wordings too, those of
`<folder>/wordings.json` by the question's text, and takes the passages from the lists in turn.

The candidates are the best 200 by `p`, by `w` and, where a way has windows, by `s`. `<mode>` is `bridge`, by which the
candidates are ranked as the service's bridge query does, or `hybrid`, without it.

`search` prints for each way the share in the first 20, 50 and 200 and the median place, by group, and holds each to the
first way by the rules of `design.json` (`narrow`). Over the lifelong corpus, where thousands of passages bear on a
question, it prints how much of the first 20 and 50 bears on it. `served` reads the same of the running service.

`nodes` holds each way of grouping the pool to S0b, the planted sentences and the room (D6 of the plan), by the
functions of `places.py`: a pool of the best so many passages, and a node by its **count** of them, by the **share** of
the node that they are, or by its **surprise**, the count less what chance would give, in standard deviations. It begins
with the ranking by the topics' centres, the question embedded as a passage, as it is served, and as a query. Over the
lifelong corpus, where no sentence is planted, it reads S0b alone, of the questions off the ceiling.

`timed` asks the set's questions of the running service, 1, 4 and 8 at once: of the two routes that search, and of
the agent's `search` for twelve things in one call. It prints the seconds and judges nothing; `<folder>` is read for
the lifelong corpus alone, whose questions lie there.
"""

import atexit
import hashlib
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from fractions import Fraction
from functools import cached_property, partial
from itertools import batched, zip_longest
from pathlib import Path
from statistics import median, median_low
from typing import Any, NamedTuple

import httpx
import numpy as np
import places
from agent_gate import number, table
from ig_agent.catalogue import one_thing
from ig_agent.loop import NEAREST
from ig_common import gateway
from ig_common.forms import word_grams
from ig_common.http import Conn
from ig_navigation import nodes, search
from ig_navigation.api import bound
from planted import DESIGN, stored, told
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from score import ahead
from windows import windows

Json = dict[str, Any]
Array = np.ndarray[Any, Any]
FAR = 10**9  # the place of a passage that is not among the candidates
FIRST = (20, 50, 200)  # of the passages, those that the shares are read in
FLIGHTS = (1, 4, 8)  # calls at once
TIMES = {"POST /search": 48, "POST /nodes:search": 48, "a search for 12 things": 8}
MODES = {"bridge": True, "hybrid": False}  # whether the candidates are ranked by the service's bridge query
AT_ONCE = 8  # requests at the gateway, which its embeddings route takes at once, and questions read at once
RANKS = 60  # what a place is added to, so that the first does not outweigh the next ones
WAY = re.compile(r"(passage|window|max|kept|ranks):([\d.]+)(?:@(\d+\.\d+)(?:\+(\d+))?)?(?:/(\d+))?(\*)?")
DEPTHS, KINDS = (50, 100, 200, 400), ("count", "share", "surprise")  # the pools and the scores of a node
NAMED = "name a thing"
GROUPS = ("subjects", "share a word", "share no word", "by a question", NAMED)
FAMILIES = ("sweep", "focused", "profile", "roster", "chain", "follow-up")  # those that name one
# Words that ask, not what is asked about: a sentence that shares one of these alone shares none.
ASKING = frozenset(DESIGN["narrow"]["asking"].split())
VECTORS = """
SELECT c.chunk_id, c.text, v.vector FROM ingestion_api.chunks_v1 c
JOIN ingestion_api.chunk_vectors_v1 v USING (corpus_id, chunk_id)
JOIN pipeline_api.corpus_profiles_v1 p ON p.corpus_id = c.corpus_id AND p.profile_id = v.embedding_profile
WHERE c.corpus_id = %(corpus)s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL ORDER BY c.chunk_id
"""
# Which passages lie in which active topic, and in which community of the served run.
LYING = """
SELECT k.chunk_id, k.concept_id, m.community_id FROM graph_api.chunk_concepts_v1 k
JOIN graph_api.concepts_v1 t USING (corpus_id, concept_id)
JOIN analytics_api.runs_v1 r ON r.corpus_id = k.corpus_id AND r.current
LEFT JOIN analytics_api.community_members_v1 m ON (m.run_id, m.concept_id) = (r.run_id, k.concept_id)
WHERE k.corpus_id = %(corpus)s AND t.status = 'active'
"""


class Way(NamedTuple):
    """How a passage is scored, as it is written above."""

    fusion: str
    weight: float
    unit: str
    feedback: int
    dimensions: int
    reworded: bool

    @classmethod
    def read(cls, said: str) -> Way:
        found = WAY.fullmatch(said)
        if not found or bool(found[3]) != (found[1] != "passage"):
            raise SystemExit(f"{said}: no way to rank by")
        return cls(found[1], float(found[2]), found[3] or "", int(found[4] or 0), int(found[5] or 1024), bool(found[6]))


class Parts(NamedTuple):
    """What each passage of the corpus is to a question: its cosine, its share of the best lexical score, 0 for one that
    is not among the best, and its best window's cosine, if the way has windows."""

    dense: Array
    words: Array
    window: Array


class Fact(NamedTuple):
    """A sentence planted for a question: the question's place, the groups it is read in, and the passages it is in."""

    question: int
    groups: tuple[str, ...]
    passages: set[int]


def nearest(values: Array, n: int) -> Array:
    """The places of the `n` greatest, the first of a tie first."""
    return np.argsort(-values, kind="stable")[:n]


def unit(vectors: Array) -> Array:
    found: Array = vectors / np.linalg.norm(vectors, axis=-1, keepdims=True)
    return found


def fused(way: Way, parts: Parts, n: int) -> tuple[Array, Array]:
    """The candidates of `n` of each list, and the score of every passage, which tells of these alone."""
    dense, words, window = parts
    lists = [nearest(dense, n), nearest(words, min(n, int(np.count_nonzero(words))))]
    if way.unit:
        lists.append(nearest(window, n))
    if way.fusion == "passage":
        score = dense + way.weight * words
    elif way.fusion == "window":
        score = window + way.weight * words
    elif way.fusion == "max":
        score = np.maximum(dense, window) + way.weight * words
    elif way.fusion == "kept":
        score = np.maximum(dense + search.HYBRID * words, way.weight * window)
    else:
        score = np.zeros(len(dense))
        for one in lists:
            score[one] += (RANKS + 1) / len(lists) / (RANKS + 1 + np.arange(len(one)))
    return np.unique(np.concatenate(lists)), score


def near(vectors: Array, owner: Array, passages: int, query: Array, feedback: int) -> Array:
    """The cosine of each passage's best window to the question, -1 for a passage without one. `owner` tells whose each
    window is, in the passages' order."""
    one = vectors @ query
    if feedback:
        led = unit(query + vectors[nearest(one, feedback)].mean(axis=0))
        again = vectors @ led
        one = np.maximum(one, again - (again.max() - one.max()))
    found, begins = np.full(passages, -1.0), np.flatnonzero(np.diff(owner, prepend=-1))
    found[owner[begins]] = np.maximum.reduceat(one, begins)
    return found


def taken(kind: str, held: Array, size: Array, pool: int, corpus: int) -> Array:
    """The score of nodes of `size` passages each that hold `held` of a pool."""
    if kind == "count":
        return held.astype(float)
    if kind == "share":
        return held / size
    chance = size / corpus
    spread = np.sqrt(pool * chance * (1 - chance))
    beyond: Array = np.divide(held - pool * chance, spread, out=np.zeros(len(held)), where=spread > 0)
    return beyond


def noded(lying: dict[str, Array], pool: Array, kind: str, corpus: int) -> list[str]:
    """The nodes that hold a passage of the `pool`, the best first; a tie by the order that `lying` has them in."""
    refs = [*lying]
    held = np.array([np.isin(lying[ref], pool, assume_unique=True).sum() for ref in refs])
    score = taken(kind, held, np.array([len(lying[ref]) for ref in refs]), len(pool), corpus)
    return [refs[one] for one in nearest(score, len(refs)) if held[one]]


def in_turn(orders: list[list[int]]) -> list[int]:
    """The passages of several lists, the first of each, then the second, each passage once."""
    return [*dict.fromkeys(one for some in zip_longest(*orders) for one in some if one is not None)]


def placed(orders: list[list[int]], facts: list[Fact]) -> Array:
    """The place of each sentence, from 1: that of the first passage that holds it in its question's order."""
    at = [{passage: place for place, passage in enumerate(order, 1)} for order in orders]
    return np.array([min((at[one.question].get(ref, FAR) for ref in one.passages), default=FAR) for one in facts])


def shares(facts: list[Fact], at: Array, group: str, first: Iterable[int] = FIRST) -> list[Fraction]:
    """Of a group's sentences, those that stand in the `first` passages."""
    some = [int(place) for one, place in zip(facts, at, strict=True) if group in one.groups]
    return [Fraction(sum(place <= n for place in some), len(some)) for n in first]


def stems(text: str) -> set[str]:
    return {word[:5] for word in re.findall(r"[^\W\d_]{4,}", text.casefold()) if word not in ASKING}


def planted(documents: list[Json], truth: Json, folder: Path, at: dict[int, int]) -> tuple[list[str], list[Fact]]:
    """The questions that name what to find or tell of a subject, and the sentences planted for each; `at` is the place
    of each passage's id. A comparison and an overview have no list of what to find."""
    where = json.loads((folder / "where.json").read_text("utf-8"))
    texts = {one["external_id"]: one["text"] for one in documents}
    questions, facts = list[str](), list[Fact]()
    for one in truth["questions"]:
        said = dict.fromkeys(fact for item in one["items"] for fact in item["facts"])
        if one["family"] not in FAMILIES or not said:
            continue
        for fact in said:
            span = truth["facts"][fact]
            groups: tuple[str, ...] = (one["family"], NAMED)
            if one["family"] == "sweep" and one["by"] == "subject":
                sentence = texts[span["document"]][span["start"] : span["end"]]
                groups = "subjects", "share a word" if stems(sentence) & stems(one["question"]) else "share no word"
            elif one["family"] == "sweep" and one["by"] == "question":
                groups = ("by a question",)
            chunks = [int(ref.partition(":")[2]) for ref in where[fact] if ref.startswith("chunk:")]
            facts.append(Fact(len(questions), groups, {at[chunk] for chunk in chunks}))
        questions.append(one["question"])
    return questions, facts


def verdict(now: dict[str, list[Fraction]], found: dict[str, list[Fraction]]) -> list[tuple[str, bool, str]]:
    """The rules that a way of search holds by (D2 and D3 of the plan), against the way that ranks today: what subjects
    gain, all in the first 20 and those that share no word in the first 50, and what the questions that name a thing
    lose in the first 20, together and in any one family."""
    all_of = found["subjects"][0] - now["subjects"][0]
    none = found["share no word"][1] - now["share no word"][1]
    lost = {group: now[group][0] - found[group][0] for group in now if group in FAMILIES}
    worst = max(lost, key=lambda group: lost[group])
    named = now[NAMED][0] - found[NAMED][0]
    return [
        ("subjects", all_of >= number("subjects", "narrow"), f"{float(all_of):+.3f}"),
        ("share no word", none >= number("no_word", "narrow"), f"{float(none):+.3f}"),
        ("named, together", named <= number("named", "narrow"), f"{-float(named):+.3f}"),
        ("named, any one", lost[worst] <= number("family", "narrow"), f"{-float(lost[worst]):+.3f} {worst}"),
    ]


class Bench:
    """A served corpus with its vectors out of the cache, and the questions that are read over it."""

    def __init__(self, corpus: str, cache: str) -> None:
        self.corpus, self.cache = corpus, Path(cache) / corpus
        self.questions, self.wordings = list[str](), dict[str, list[str]]()
        url, rows = os.environ["IG_ADMIN_DATABASE_URL"], {"row_factory": dict_row}
        self.pool = ConnectionPool(url, min_size=1, max_size=AT_ONCE, connection_class=Conn, kwargs=rows)
        with self.pool.connection() as conn:
            embedding = bound(conn, corpus, "embedding")
            self.longest = bound(conn, corpus, "resolution")["config"].get("max_form_words")
        self.named = {"corpus": corpus, "profile": embedding["profile_id"]}
        self.profile = gateway.Embedding.model_validate(embedding["config"])
        atexit.register(self.pool.close)
        self.loaded = dict[tuple[str, int], tuple[Array, Array]]()

    @cached_property
    def embedder(self) -> tuple[gateway.Call, int]:
        """The gateway's call, and how many texts one takes."""
        client = gateway.client(os.environ["IG_LLM_GATEWAY_URL"], os.environ["IG_SERVICE_TOKEN"], "navigation")

        def call(method: str, path: str, body: Json | None = None) -> Json:
            return gateway.request(client, method, path, body, deadline=time.monotonic() + 120)

        return call, gateway.check_route(call, self.profile).get("max_batch") or 64

    def embedded(self, texts: list[str], input_type: str) -> Array:
        """The vectors of `texts`, of unit length; of a passage that the server refuses, no number."""
        call, most = self.embedder
        nothing = [np.nan] * self.profile.dimensions

        def ask(some: tuple[str, ...]) -> Array:
            found: Iterable[list[float] | None]
            if input_type == "query":
                found = gateway.vectors(call, self.profile, [*some], input_type)
            else:
                found = gateway.vectors_or_none(call, self.profile, [*some])
            return np.array([vector or nothing for vector in found], dtype=np.float32)  # a list of floats is 8 times it

        with ThreadPoolExecutor(AT_ONCE) as pool:
            return unit(np.concatenate([*pool.map(ask, batched(texts, most, strict=False))]))

    @cached_property
    def passages(self) -> tuple[Array, Array]:
        """The ids of the current passages, in their order, and their vectors."""
        at = self.cache / "passages.npz"
        with np.load(at) as held:
            return held["ids"], held["vectors"]

    @cached_property
    def at(self) -> dict[int, int]:
        return {int(chunk): place for place, chunk in enumerate(self.passages[0])}

    def ask(self, questions: Iterable[str], folder: Path) -> None:
        """Puts the questions to the corpus; what follows them are their wordings."""
        self.questions, at = [*questions], folder / "wordings.json"
        said = json.loads(at.read_text("utf-8")) if at.exists() else {}
        self.wordings = {one: said[one] for one in self.questions if one in said}
        self.asked = len(self.questions)
        self.questions += [text for some in self.wordings.values() for text in some]

    @cached_property
    def queries(self) -> Array:
        return self.embedded(self.questions, "query")

    def of_unit(self, said: str, dimensions: int) -> tuple[Array, Array]:
        """The vectors of the windows of a unit, or of the passages for none, and whose each is."""
        if (said, dimensions) not in self.loaded:
            if said:
                with np.load(self.cache / f"{said}.npz") as held:
                    if "ids" not in held or not np.array_equal(held["ids"], self.passages[0]):
                        raise SystemExit(f"{said}: its windows are of another state of the corpus; write them again")
                    owner, vectors = held["owner"], held["vectors"]
            else:
                owner, vectors = np.arange(len(self.passages[0])), self.passages[1]
            self.loaded[said, dimensions] = unit(vectors[:, :dimensions].astype(np.float32)), owner
        return self.loaded[said, dimensions]

    def parts(self, question: int, way: Way, n: int) -> Parts:
        ids, query = self.passages[0], unit(self.queries[question][: way.dimensions])
        words = np.zeros(len(ids))
        with self.pool.connection() as conn:
            found = conn.execute(search.LEXICAL, self.named | {"text": self.questions[question], "n": n}).fetchall()
        for row in found:
            words[self.at[row["chunk_id"]]] = row["score"] / found[0]["score"]
        window = np.zeros(0)
        if way.unit:
            window = near(*self.of_unit(way.unit, way.dimensions), len(ids), query, way.feedback)
        return Parts(self.of_unit("", way.dimensions)[0] @ query, words, window)

    def order(self, question: int, way: Way, n: int, bridge: bool) -> list[int]:
        """The passages for a question, the best first: the candidates, and in the bridge mode those that a bridge leads
        to, by the service's own query from the two best."""
        ids, query = self.passages[0], self.queries[question]
        pool, score = fused(way, self.parts(question, way, n), n)
        hits = {int(ids[one]): search.Hit(int(ids[one]), float(score[one])) for one in pool}
        if bridge:
            seeds = [hit.chunk_id for hit in search.best(hits, search.SEEDS)]
            grams = sorted(word_grams(self.questions[question], self.longest)) if self.longest else []
            named = self.named | {"query": str(query.tolist())}
            with self.pool.connection() as conn:
                ranked = search.pinned(conn, named, hits, seeds, query, grams)
            for chunk in ranked.keys() - hits.keys():  # a bridge from outside the candidates has its windows too
                hit = ranked[chunk]
                ranked[chunk] = replace(hit, score=float(score[self.at[chunk]]) + (hit.bonus or 0))
            hits = ranked
        return [self.at[hit.chunk_id] for hit in search.best(hits, len(hits))]

    def orders(self, way: Way, n: int, bridge: bool) -> list[list[int]]:
        self.of_unit(way.unit, way.dimensions), self.of_unit("", way.dimensions), self.queries  # once, not by each
        if way.reworded and not self.wordings:
            raise SystemExit("no other wordings: the folder has no `wordings.json` of these questions")
        others = self.wordings if way.reworded else {}
        texts = [[one, *others.get(one, [])] for one in self.questions[: self.asked]]
        each = [self.questions.index(text) for some in texts for text in some]
        with ThreadPoolExecutor(AT_ONCE) as pool:
            found = dict(zip(each, pool.map(lambda one: self.order(one, way, n, bridge), each), strict=True))
        return [in_turn([found[self.questions.index(text)] for text in some]) for some in texts]

    def write(self, units: list[str]) -> None:
        """The cache of a corpus: its passages, and the windows of each unit that it lacks or has of another cut, as
        after a document is loaded or retired, or the rule of `windows` is changed."""
        self.cache.mkdir(parents=True, exist_ok=True)
        with self.pool.connection() as conn:
            rows = conn.cursor(binary=True).execute(VECTORS, self.named).fetchall()
        vectors = np.stack([np.frombuffer(row["vector"], dtype=">f4", offset=4) for row in rows]).astype(np.float32)
        ids = np.array([row["chunk_id"] for row in rows])
        np.savez(self.cache / "passages.npz", ids=ids, vectors=vectors)
        for said in units:
            sentences, step = map(int, said.split("."))
            of, began = DESIGN["narrow"], time.monotonic()
            cut = [
                (place, row["text"][start:end])
                for place, row in enumerate(rows)
                for start, end in windows(row["text"], sentences, step, of["least"], of["most"])
            ]
            at, of_cut = self.cache / f"{said}.npz", hashlib.sha256(repr([*ids.tolist(), *cut]).encode()).hexdigest()
            if at.exists():
                with np.load(at) as there:
                    if "cut" in there and str(there["cut"]) == of_cut:
                        continue
            texts = {text: place for place, text in enumerate(dict.fromkeys(text for _, text in cut))}
            found = self.embedded([*texts], "passage").astype(np.float16)
            owner, found = np.array([place for place, _ in cut]), found[[texts[text] for _, text in cut]]
            held = ~np.isnan(found[:, 0])
            np.savez(at, ids=ids, cut=of_cut, owner=owner[held], vectors=found[held])
            told, took = f"{len(cut)} windows, {len(cut) / len(rows):.2f} a passage", time.monotonic() - began
            print(f"{said}: {told}, {len(texts)} apart, {np.sum(~held)} refused, {took:.0f} s")


def read(of: str, folder: str, bench: Bench) -> list[Fact]:
    """The questions of a set put to the bench, and what bears on each."""
    documents, truth = stored(of)
    questions, facts = planted(documents, truth, Path(folder), bench.at)
    bench.ask(questions, Path(folder))
    return facts


def printed(ways: dict[str, Array], facts: list[Fact], first: tuple[int, ...] = FIRST) -> None:
    """The shares of each way by group, and what each comes to by the rules against the first."""
    groups = [*GROUPS, *(one for one in FAMILIES if any(one in fact.groups for fact in facts))]
    sizes = {group: sum(group in one.groups for one in facts) for group in groups}
    found = {said: {group: shares(facts, at, group, first) for group in groups} for said, at in ways.items()}
    lines = []
    for said, at in ways.items():
        cells = []
        for group in groups:
            middle = median_low(int(place) for one, place in zip(facts, at, strict=True) if group in one.groups)
            held = " / ".join(f"{float(one):.2f}" for one in found[said][group])
            cells.append(f"{held} ({'far' if middle == FAR else middle})")
        lines.append([said, *cells])
    print(f"\nthe share in the first {', '.join(map(str, first))}, and the median place\n")
    table(["way", *(f"{group}, {sizes[group]}" for group in groups)], lines)
    now, *others = found
    judged = [(said, verdict(found[now], found[said])) for said in others]
    if judged:
        head = [name for name, _, _ in judged[0][1]]
        rows = [[said, *(f"{'yes' if ok else 'NO'} {by}" for _, ok, by in rules)] for said, rules in judged]
        table(["way", *head], rows)


def bearing(orders: dict[str, list[list[int]]], facts: list[set[int]]) -> None:
    """Over the lifelong corpus: how much of what stands first bears on the question."""
    print("\nof the first passages, those of the documents of a question's rubrics: the mean, and the least\n")
    lines = []
    for said, some in orders.items():
        cells = []
        for n in FIRST[:2]:
            held = [len(facts[one] & set(order[:n])) / n for one, order in enumerate(some)]
            cells.append(f"{sum(held) / len(held):.3f} ({min(held):.2f})")
        lines.append([said, *cells])
    table(["way", *(f"the first {n}" for n in FIRST[:2])], lines)


def written(corpus: str, cache: str, *units: str) -> int:
    Bench(corpus, cache).write([*units])
    return 0


def searched(of: str, corpus: str, cache: str, folder: str, mode: str, *said: str) -> int:
    bench, n = Bench(corpus, cache), DESIGN["narrow"]["candidates"]
    if of == "lifelong":
        chunks = places.current(os.environ["IG_ADMIN_DATABASE_URL"], corpus)
        asked = places.lifelong(Path(folder), chunks)
        bench.ask([one.text for one in asked], Path(folder))
        held = [{bench.at[int(ref.partition(":")[2])] for refs in one.facts for ref in refs} for one in asked]
        bearing({one: bench.orders(Way.read(one), n, MODES[mode]) for one in said}, held)
        return 0
    facts = read(of, folder, bench)
    printed({one: placed(bench.orders(Way.read(one), n, MODES[mode]), facts) for one in said}, facts)
    return 0


def served(of: str, corpus: str, cache: str, folder: str) -> int:
    """The shares that the running service gives, up to the 100 passages it may be asked for."""
    bench = Bench(corpus, cache)
    facts = read(of, folder, bench)
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as client:

        def order(mode: str, question: str) -> list[int]:
            answer = client.post(f"/v1/corpora/{corpus}/search", json={"query": question, "mode": mode, "k": 100})
            found = answer.raise_for_status().json()
            if found["mode_used"] != mode:
                raise SystemExit(f"answered in {found['mode_used']}: the question was not embedded")
            return [bench.at[one["chunk_id"]] for one in found["results"]]

        with ThreadPoolExecutor(4) as pool:
            ways = {
                f"served, {mode}": placed([*pool.map(partial(order, mode), bench.questions[: bench.asked])], facts)
                for mode in MODES
            }
    printed(ways, facts, FIRST[:2])
    return 0


Arm = Callable[[str, int], list[str]]  # the nodes for a question at a level: 0 the topics, 1 the communities


class Grouped(places.Placed):
    """The served map, its nodes found by an arm of the bench. `near` is what a turn opens with, by its search."""

    def __init__(self, client: httpx.Client, bench: Bench, opened: Way) -> None:
        super().__init__(client, bench.corpus, 5)
        self.bench, self.way, self.pool = bench, opened, dict[str, list[int]]()
        ids = bench.passages[0]
        lying: tuple[dict[str, set[int]], dict[str, set[int]]] = ({}, {})
        with bench.pool.connection() as conn:
            for row in conn.execute(LYING, bench.named):
                if (place := bench.at.get(row["chunk_id"])) is not None:
                    lying[0].setdefault(f"concept:{row['concept_id']}", set()).add(place)
                    if row["community_id"] is not None:
                        lying[1].setdefault(f"community:{row['community_id']}", set()).add(place)
        self.lying = [{node: np.array(sorted(of[node])) for node in sorted(of)} for of in lying]
        self.held = {node: {f"chunk:{ids[one]}" for one in some} for of in self.lying for node, some in of.items()}

    def ranked(self, query: str, level: int) -> list[str]:
        return []  # `led` puts in what each arm finds

    def pooled(self, depth: int, kind: str, query: str, level: int) -> list[str]:
        """The topics or communities by the first `depth` passages of the question's `pool`."""
        return noded(self.lying[level], np.array(self.pool[query][:depth]), kind, len(self.bench.at))

    def led(self, arm: Arm, questions: list[places.Asked], rows: list[places.Row]) -> list[places.Row]:
        """The `rows` of some questions, with the nodes that an arm finds for each."""
        whole = set[str]().union(*map(self.chunks, self.lying[1]))
        return [
            row._replace(
                ways=row.ways
                | {
                    way: places.held(self, one.facts, arm(one.text, level)[: self.most], whole)
                    for way, level in (("ranked", 1), ("topics", 0))
                }
            )
            for one, row in zip(questions, rows, strict=True)
        ]

    def near(self, query: str, **given: str) -> set[str]:
        ids, n = self.bench.passages[0], DESIGN["narrow"]["candidates"]
        question = self.bench.questions.index(query)
        if given.get("mode") == "lexical":
            words = self.bench.parts(question, self.way, n).words
            order = nearest(words, min(NEAREST, int(np.count_nonzero(words)))).tolist()
        else:
            order = self.bench.order(question, self.way, n, True)[:NEAREST]
        return {f"chunk:{ids[one]}" for one in order}


def locates(papers: list[places.Row], sentences: list[places.Row]) -> list[tuple[str, bool, str]]:
    """The rules that a way of finding nodes is taken by: S0b, the planted sentences and the room (D6 of the plan). Of
    the lifelong corpus, which has none planted, S0b on the questions off the ceiling."""
    if not sentences:
        return places.rules(places.off_the_ceiling(papers), ["ranked"])[1:]
    room = places.room(sentences, "ranked", number("without", "places"))
    return [*places.rules(papers, ["ranked"])[1:], ("the sentences", *places.places(sentences, "ranked")), room]


def grouped(of: str, corpus: str, cache: str, folder: str, opened: str, way: str) -> int:
    """Each way of grouping the pool, held to the rules of the map; 0 where one holds them all."""
    bench = Bench(corpus, cache)
    chunks = places.current(os.environ["IG_ADMIN_DATABASE_URL"], corpus)
    if of == "lifelong":
        sentences, papers = [], places.lifelong(Path(folder), chunks)
    else:
        truth = told(of)
        sentences = [one for one in places.planted(truth, Path(folder)) if one.judged]
        papers = places.of_papers(truth, chunks)
    bench.ask(dict.fromkeys(one.text for one in [*sentences, *papers]), Path(folder))
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60) as client:
        map_ = Grouped(client, bench, Way.read(opened))
        orders = bench.orders(Way.read(way), max(DEPTHS), False)
        map_.pool = dict(zip(bench.questions[: bench.asked], orders, strict=True))
        asked = [some for some in (sentences, papers) if some]
        base = [places.rows(map_, some) for some in asked]
        arms: dict[str, Arm] = {f"centres, {how}": partial(centred, bench, how) for how in ("passage", "query")}
        arms |= {f"{kind} of {depth}": partial(map_.pooled, depth, kind) for depth in DEPTHS for kind in KINDS}
        found = {name: [map_.led(arm, *some) for some in zip(asked, base, strict=True)] for name, arm in arms.items()}
    today, holds, lines = [row.ways["ranked"][0] for row in found["centres, passage"][0]], dict[str, bool](), []
    for name, rows in found.items():
        read = rows[0]
        rules = locates(rows[-1], read if sentences else [])
        holds[name] = all(ok for _, ok, _ in rules)
        wins, differ, _ = ahead([(row.ways["ranked"][0], one) for row, one in zip(read, today, strict=True)])
        topics = float(median(row.ways["topics"][0] for row in read))
        said = [f"{'yes' if ok else 'NO'}: {by.partition('; the primer')[0]}" for _, ok, by in rules]
        lines.append([name, "yes" if holds[name] else "NO", *said, f"{wins} of {differ}", f"{topics:.2f}"])
    print(f"\n{of}: the pool by {way}, a turn's opening by {opened}\n")
    head = [name for name, _, _ in rules]
    table(["the nodes by", "holds", *head, "above today's", "the best five topics hold"], lines)
    return 0 if any(holds[name] for name in found if not name.startswith("centres")) else 1


def centred(bench: Bench, input_type: str, query: str, level: int) -> list[str]:
    """The nodes by the topics' centres, as `find_nodes` ranks them today, for a question embedded as `input_type`."""
    [vector] = bench.embedded([query], input_type)
    asked = nodes.NodeSearchRequest(query=query, level=1 if level else 0)
    with bench.pool.connection() as conn:
        run = conn.execute(
            "SELECT run_id FROM analytics_api.runs_v1 WHERE corpus_id = %(corpus)s AND current", bench.named
        ).fetchone()
        assert run is not None
        found = nodes.search(conn, bench.corpus, run["run_id"], asked, vector.tolist(), 5)
    return [one["ref"] for one in found["items"]]


def clocked(call: Callable[[int], object], flight: int, times: int) -> list[float]:
    """The seconds that each of so many calls takes, `flight` of them at once; the slowest last."""

    def one(at: int) -> float:
        began = time.perf_counter()
        call(at)
        return time.perf_counter() - began

    with ThreadPoolExecutor(flight) as pool:
        return sorted(pool.map(one, range(times)))


def by_words(answer: httpx.Response) -> None:
    """Ends a reading at an answer by words alone, which leaves out the embedding and the scan of the vectors. Every
    answer is looked at: the agent's search tells of its first thing alone how it was answered."""
    answer.read()
    if answer.is_success and answer.json().get("mode_used") == "lexical":
        raise SystemExit(f"{answer.url.path}: answered by words alone, so the question was not embedded")


def timed(of: str, corpus: str, folder: str = "") -> int:
    """How long the searches of a served corpus take, some at once."""
    texts = [text for _, text in places.suite(Path(folder))] if of == "lifelong" else []
    asked = texts or [one["question"] for one in told(of)["questions"]]
    headers = {"Authorization": f"Bearer {os.environ['IG_API_TOKEN']}"}
    hooks = {"response": [by_words]}
    with httpx.Client(base_url=os.environ["IG_API_URL"], headers=headers, timeout=60, event_hooks=hooks) as client:
        agents = [places.Placed(client, corpus, 5) for _ in range(2)]  # a process asks four things at once at most

        def post(route: str, at: int, **given: Any) -> None:
            body = {"query": asked[at % len(asked)]} | given
            client.post(f"/v1/corpora/{corpus}/{route}", json=body).raise_for_status()

        def twelve(at: int) -> None:
            things = [one_thing(asked[(at + more) % len(asked)]) for more in range(12)]
            agents[at % 2].asked("search", query=" OR ".join(things))

        calls: list[Callable[[int], object]] = [partial(post, "search", mode="bridge", k=20)]
        calls += [partial(post, "nodes:search", level=1), twelve]
        lines = []
        for (name, times), call in zip(TIMES.items(), calls, strict=True):
            for flight in FLIGHTS:
                took = clocked(call, flight, times)
                middle, most = (float(np.quantile(took, one, method="inverted_cdf")) for one in (0.5, 0.95))
                lines.append([name, str(flight), str(times), *(f"{one:.2f}" for one in (middle, most, took[-1]))])
    table(["what", "at once", "calls", "the median, seconds", "of 95 in 100", "the slowest"], lines)
    return 0


def main(what: str, *given: str) -> int:
    ways: dict[str, Callable[..., int]] = {"vectors": written, "search": searched, "nodes": grouped, "served": served}
    ways["timed"] = timed
    return ways[what](*given)


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
