"""Stage 0 extension spike (plan WP0.3; ADR 0002, consequences; roadmap Stage 0).

On the Compose PostgreSQL: exact and approximate (HNSW) vector search at the reference dimension on the fixture's
vectors; built-in full-text search on the reference journal's text; batches written concurrently into both indexes
while searches run; then an approximate search filtered to one corpus, with an index over the whole partition and
with one per corpus. The tables have the shape of plan decision 9: partitioned by corpus with one default partition,
and a vector column without a dimension, which the index casts to the profile's dimension.

    IG_DATABASE_URL=postgresql://... IG_REFERENCE_JOURNAL=<journal folder> python tools/extension_spike.py

Prints one JSON line per measurement, aggregates only (no text, no words). Works in schema `spike` and drops it; the
vector extension it creates stays in the database.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from ig_common.settings import load
from pgvector.psycopg import register_vector

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reference"
K = 10
QUERIES = 200
WRITERS, BATCHES, BATCH_ROWS = 4, 80, 100  # corpus 2 ends at about ten times corpus 1, in the same partition
NEAR_COPY = 0.005  # per-dimension noise: corpus 2 holds distinct near-copies (HNSW stores identical vectors once)
WORD = re.compile(r"[^\W\d_]{4,}")  # what the query builder treats as a word; the index tokenises by itself

DDL = """
DROP SCHEMA IF EXISTS spike CASCADE;
CREATE SCHEMA spike;
CREATE TABLE spike.chunk_vectors (
    corpus_id bigint, chunk_id bigint, embedding vector NOT NULL, PRIMARY KEY (corpus_id, chunk_id)
) PARTITION BY LIST (corpus_id);
CREATE TABLE spike.chunk_vectors_default PARTITION OF spike.chunk_vectors DEFAULT;
CREATE TABLE spike.chunks (
    corpus_id bigint, chunk_id bigint, text text NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED, PRIMARY KEY (corpus_id, chunk_id)
) PARTITION BY LIST (corpus_id);
CREATE TABLE spike.chunks_default PARTITION OF spike.chunks DEFAULT;
"""
EXACT = "SELECT chunk_id FROM spike.chunk_vectors WHERE corpus_id = 1 ORDER BY embedding <=> %b LIMIT %s"
APPROX = (
    "SELECT chunk_id FROM spike.chunk_vectors WHERE corpus_id = 1"
    " ORDER BY embedding::vector(384) <=> %b::vector(384) LIMIT %s"
)
LEXICAL = (
    "SELECT chunk_id FROM spike.chunks, to_tsquery('simple', %s) q WHERE corpus_id = 1 AND tsv @@ q"
    " ORDER BY ts_rank_cd(tsv, q) DESC, chunk_id LIMIT %s"
)
HNSW = (
    "CREATE INDEX {name} ON spike.chunk_vectors USING hnsw ((embedding::vector(384)) vector_cosine_ops)"
    " WITH (m = 16, ef_construction = 64) {where}"
)
HNSW_PATH = "Order By: ((embedding)::vector(384) <=>"  # in a plan: the rows come out of the HNSW index in order
FORCE_HNSW = "SET enable_seqscan = off; SET enable_sort = off"  # rules out the exact paths (a scan with a sort)
SERVER = "SELECT current_setting('server_version'), extversion FROM pg_extension WHERE extname = 'vector'"
COUNTS = (
    "SELECT (SELECT count(*) FROM spike.chunk_vectors WHERE corpus_id = 2),"
    " (SELECT count(*) FROM spike.chunks WHERE corpus_id = 2)"
)


@dataclass(frozen=True)
class Settings:
    database_url: str
    reference_journal: str


def report(name: str, **values: Any) -> None:
    print(json.dumps({"measure": name} | values), flush=True)


def latency(seconds: Sequence[float]) -> dict[str, float]:
    return {f"p{p}_ms": round(float(np.percentile(seconds, p)) * 1000, 2) for p in (50, 95)}


def search(cur: psycopg.Cursor[Any], sql: str, param: Any) -> tuple[list[int], float]:
    start = time.perf_counter()
    rows = cur.execute(sql, (param, K)).fetchall()
    return [row[0] for row in rows], time.perf_counter() - start


def plan(cur: psycopg.Cursor[Any], sql: str, param: Any) -> str:
    return "\n".join(row[0] for row in cur.execute("EXPLAIN " + sql, (param, K)).fetchall())


def hnsw_index(cur: psycopg.Cursor[Any], sql: str, param: Any) -> str:
    """The HNSW index the plan reads its rows from, or "exact"."""
    text = plan(cur, sql, param)
    found = re.search(r"Index Scan using (\S+)", text)
    return found.group(1) if found and HNSW_PATH in text else "exact"


def recall(got: list[list[int]], exact: list[list[int]]) -> float:
    return float(np.mean([len(set(a) & set(e)) / K for a, e in zip(got, exact, strict=True)]))


def connect(url: str) -> psycopg.Connection[Any]:
    conn = psycopg.connect(url, autocommit=True)
    register_vector(conn)
    return conn


def write(conn: psycopg.Connection[Any], corpus: int, ids: Sequence[int], x: np.ndarray, texts: list[str]) -> None:
    with conn.cursor() as cur:
        with cur.copy("COPY spike.chunk_vectors (corpus_id, chunk_id, embedding) FROM STDIN (FORMAT BINARY)") as copy:
            copy.set_types(["int8", "int8", "vector"])
            for chunk, vector in zip(ids, x, strict=True):
                copy.write_row([corpus, chunk, vector])
        with cur.copy("COPY spike.chunks (corpus_id, chunk_id, text) FROM STDIN") as copy:
            for chunk, text in zip(ids, texts, strict=True):
                copy.write_row([corpus, chunk, text])


def vectors(cur: psycopg.Cursor[Any], x: np.ndarray, queries: np.ndarray) -> list[list[int]]:
    stored = cur.execute("SELECT embedding FROM spike.chunk_vectors ORDER BY chunk_id", binary=True).fetchall()
    got = np.stack([row[0].to_numpy() for row in stored])
    report("round_trip", rows=len(got), dtype=str(got.dtype), bit_identical=bool(np.array_equal(got, x)))
    x64 = x.astype(np.float64)
    truth = [list(np.argsort(-(x64 @ x64[q]), kind="stable")[:K]) for q in queries]
    exact = [search(cur, EXACT, x[q]) for q in queries]
    agree = np.mean([set(ids) == set(map(int, t)) for (ids, _), t in zip(exact, truth, strict=True)])
    report("exact", queries=len(queries), equals_numpy=float(agree), **latency([s for _, s in exact]))
    start = time.perf_counter()
    cur.execute(HNSW.format(name="chunk_vectors_hnsw", where=""))
    report("hnsw_build", seconds=round(time.perf_counter() - start, 2))
    cur.execute(FORCE_HNSW)
    for ef in (40, 100):
        cur.execute(f"SET hnsw.ef_search = {ef}")
        approx = [search(cur, APPROX, x[q]) for q in queries]
        index = hnsw_index(cur, APPROX, x[queries[0]])
        found = recall([a for a, _ in approx], [e for e, _ in exact])
        report("hnsw", ef_search=ef, index=index, recall_at_10=found, **latency([s for _, s in approx]))
    cur.execute("RESET enable_seqscan; RESET enable_sort; RESET hnsw.ef_search")
    return [ids for ids, _ in exact]


def lexical(cur: psycopg.Cursor[Any], texts: list[str], queries: np.ndarray) -> None:
    start = time.perf_counter()
    cur.execute("CREATE INDEX chunks_tsv ON spike.chunks USING gin (tsv)")
    size = cur.execute("SELECT sum(pg_relation_size(relid)) FROM pg_partition_tree('spike.chunks_tsv')").fetchone()
    report("gin_build", seconds=round(time.perf_counter() - start, 2), bytes=int(size[0]) if size else None)
    words = [set(WORD.findall(text.lower())) for text in texts]
    frequency = Counter(w for chunk in words for w in chunk)
    asked = [q for q in queries if len(words[q]) >= 3]
    ranks, seconds, gin = [], [], 0
    for q in asked:  # the chunk's three rarest words, any of them: where does the chunk itself rank?
        query = " | ".join(sorted(words[q], key=lambda w: (frequency[w], w))[:3])
        ids, s = search(cur, LEXICAL, query)
        ranks.append(ids.index(int(q)) + 1 if int(q) in ids else None)
        seconds.append(s)
        gin += "Index Cond: (tsv @@" in plan(cur, LEXICAL, query)  # the plan text holds the words: never printed
    report(
        "lexical",
        queries=len(asked),
        plans_on_gin=gin,
        self_at_1=float(np.mean([r == 1 for r in ranks])),
        self_at_10=float(np.mean([r is not None for r in ranks])),
        **latency(seconds),
    )


def concurrent(url: str, x: np.ndarray, texts: list[str], queries: np.ndarray) -> None:
    errors: list[str] = []
    observed: list[tuple[int, int]] = []
    seconds: list[float] = []
    done = threading.Event()

    def writer(n: int) -> None:
        try:
            with connect(url) as conn:
                for b in range(BATCHES):
                    first = (n * BATCHES + b) * BATCH_ROWS
                    rows = [(first + i) % len(x) for i in range(BATCH_ROWS)]
                    near = x[rows] + np.random.default_rng(first).normal(0, NEAR_COPY, (BATCH_ROWS, x.shape[1]))
                    near = (near / np.linalg.norm(near, axis=1, keepdims=True)).astype(np.float32)
                    with conn.transaction():  # one batch, one transaction
                        write(conn, 2, range(first, first + BATCH_ROWS), near, [texts[r] for r in rows])
        except Exception as error:  # reported, not raised
            errors.append(f"writer: {type(error).__name__}")

    def reader() -> None:
        try:
            with connect(url) as conn, conn.cursor() as cur:
                cur.execute(FORCE_HNSW)
                while not done.is_set():
                    seconds.append(search(cur, APPROX, x[queries[len(seconds) % len(queries)]])[1])
                    row = cur.execute(COUNTS).fetchone()
                    observed.append((int(row[0]), int(row[1])) if row else (-1, -1))
        except Exception as error:  # reported, not raised
            errors.append(f"reader: {type(error).__name__}")

    writers = [threading.Thread(target=writer, args=(n,)) for n in range(WRITERS)]
    readers = [threading.Thread(target=reader) for _ in range(2)]
    start = time.perf_counter()
    for thread in writers + readers:
        thread.start()
    for thread in writers:
        thread.join()
    elapsed = time.perf_counter() - start
    done.set()
    for thread in readers:
        thread.join()
    rows = WRITERS * BATCHES * BATCH_ROWS
    report(
        "concurrent_writes",
        writers=WRITERS,
        rows=rows,
        batch_rows=BATCH_ROWS,
        rows_per_second=round(rows / elapsed, 1),
        errors=errors,
        reads=len(observed),
        partial_or_mismatched_reads=sum(v != t or v % BATCH_ROWS for v, t in observed),
        **{f"search_during_writes_{k}": v for k, v in latency(seconds).items()},
    )


def filtered(url: str, x: np.ndarray, queries: np.ndarray, exact: list[list[int]]) -> None:
    """Corpus 1 is now about a tenth of the default partition, whose index covers both corpora."""
    with connect(url) as conn, conn.cursor() as cur:
        final = cur.execute(COUNTS).fetchone()
        report("after_writes", counts=list(final) if final else None, expected=WRITERS * BATCHES * BATCH_ROWS)
        cur.execute("ANALYZE spike.chunk_vectors")

        def measure(setting: str, sql: str) -> None:
            cur.execute(sql)
            runs = [search(cur, APPROX, x[q]) for q in queries]
            report(
                "filtered_search",
                setting=setting,
                index=hnsw_index(cur, APPROX, x[queries[0]]),
                recall_at_10=recall([ids for ids, _ in runs], exact),
                fewer_than_k=sum(len(ids) < K for ids, _ in runs),
                **latency([s for _, s in runs]),
            )

        measure("one index, the planner's choice (iterative scan off)", "SET hnsw.iterative_scan = off")
        measure("one index, iterative scan relaxed_order", FORCE_HNSW + "; SET hnsw.iterative_scan = relaxed_order")
        measure("one index, iterative scan strict_order", FORCE_HNSW + "; SET hnsw.iterative_scan = strict_order")
        start = time.perf_counter()
        cur.execute(HNSW.format(name="chunk_vectors_hnsw_corpus_1", where="WHERE corpus_id = 1"))
        report("hnsw_build_per_corpus", seconds=round(time.perf_counter() - start, 2))
        measure("an index per corpus, the planner's choice", "RESET ALL")

        def other_dimension() -> str | None:  # a corpus whose profile has another dimension
            try:
                cur.execute("INSERT INTO spike.chunk_vectors VALUES (3, 0, '[1, 0, 0]')")
            except psycopg.Error as error:
                return type(error).__name__
            return None

        refused_by_whole = other_dimension()
        cur.execute("DROP INDEX spike.chunk_vectors_hnsw")
        report("other_dimension_row", refused_by_whole_index=refused_by_whole, refused_by_per_corpus=other_dimension())


def main() -> None:
    settings = load(Settings)
    x = np.load(FIXTURE / "vectors.npy")
    with (Path(settings.reference_journal) / "chunks.jsonl").open(encoding="utf-8") as lines:
        texts = [json.loads(line)["text"] for line in lines]
    queries = np.random.default_rng(42).choice(len(x), QUERIES, replace=False)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    with connect(settings.database_url) as conn, conn.cursor() as cur:
        server = cur.execute(SERVER).fetchone()
        report("server", postgres=server[0] if server else None, vector=server[1] if server else None)
        cur.execute(DDL)
        write(conn, 1, range(len(x)), x, texts)
        cur.execute("ANALYZE spike.chunk_vectors; ANALYZE spike.chunks")
        exact = vectors(cur, x, queries)
        lexical(cur, texts, queries)
    concurrent(settings.database_url, x, texts, queries)
    filtered(settings.database_url, x, queries, exact)
    with connect(settings.database_url) as conn:
        conn.execute("DROP SCHEMA spike CASCADE")


if __name__ == "__main__":
    main()
