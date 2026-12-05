# Stage 0 extension spike (WP0.3)

Question ([ADR 0002](../ssd/adr/0002-postgresql-single-system-of-record.md), consequences; roadmap Stage 0): on the
project's PostgreSQL, do exact and approximate vector search at the reference dimension, the built-in full-text search
on the reference corpus, and concurrent writes behave as the single-store design assumes?

## Verdict

**ADR 0002's assumptions hold. One rule about the vector index follows from the spike.** Exact and approximate vector
search at dimension 384, built-in full-text search and concurrent batch writes all work on PostgreSQL 17.12 with the
vector extension 0.8.7. They work in the table shape of plan decision 9: partitioned by corpus, one default partition,
and a vector column without a dimension.

**The rule.** The approximate index is built per corpus and embedding profile, as a partial expression index that
casts to the profile's dimension. Until Stage 5 every corpus shares the default partition, and the spike shows two
failures of one index over the whole partition:

- an approximate search filtered to a corpus that is a small share of the partition returns fewer than *k* rows
  (recall@10 0.40);
- a row of another dimension is refused, because the index casts every row.

A per-corpus index has neither failure. Where an index still holds rows that the query filters out, for example
retired chunks, the extension's iterative scan restores *k* rows. This is recorded in
[02 §5 and §6.4](../ssd/services/02-ingestion-ssd.md#64-read-contracts) (IM-02). M1 builds no vector index, so M1 is
not affected.

## Setup

| Item | Value |
|---|---|
| Server | the Compose PostgreSQL (`pgvector/pgvector:0.8.7-pg17-bookworm`), Docker on one workstation, default settings |
| Script | `tools/extension_spike.py` (reads `IG_DATABASE_URL`, `IG_REFERENCE_JOURNAL`); prints JSON lines, aggregates only. Deleted after the Stage 0 gate; its last version is in commit `ba5bcf9` |
| Vectors | the 3,115 × 384 float32 vectors of `fixtures/reference`, written by binary `COPY` |
| Text | the reference journal's chunk text, read locally; no text or word appears in the output or here |
| Tables | `chunk_vectors (corpus_id, chunk_id, embedding vector)` and `chunks (…, text, tsv tsvector GENERATED … to_tsvector('simple', text))`; each is list-partitioned by `corpus_id` with one default partition; analysed after loading |
| Indexes | HNSW on `(embedding::vector(384)) vector_cosine_ops`, m 16, ef_construction 64: first over the whole partitioned table, later one partial index `WHERE corpus_id = 1`; GIN on `tsv` |
| Queries | 200 stored rows of the fixture, chosen with a fixed seed, so recall is measured in-sample; *k* = 10 |
| Runs | two complete runs, shown as "run 1 / run 2"; row counts were identical, recall differed by at most 0.012, latencies varied |

## Results

### Vector search

| Measure | Run 1 / run 2 |
|---|---|
| Round trip: vectors written and read back through the binary adapter | 3,115 rows, float32, bit-identical / the same |
| Exact search (`ORDER BY embedding <=> q`, no index) | the same top 10 as a float64 computation in numpy for 200 of 200 queries in both runs; p50 3.2 / 3.5 ms, p95 6.2 / 8.3 ms |
| HNSW build | 0.61 / 0.66 s |
| HNSW, ef_search 40 | recall@10 0.998 / 0.999 against exact; p50 1.8 / 2.1 ms |
| HNSW, ef_search 100 | recall@10 0.9995 / 0.9995; p50 2.4 / 2.4 ms |

The approximate query casts to the index's type (`embedding::vector(384) <=> q::vector(384)`). For each setting the
script reads the plan and names the HNSW index the rows came from. On a corpus this small the planner may otherwise
pick an exact path, so these runs rule that path out.

### Built-in full-text search

| Measure | Run 1 / run 2 |
|---|---|
| GIN build | 0.13 / 0.10 s; 1.9 MB |
| Plans that read the GIN index | 180 of 181 queries in both runs |
| Self-retrieval: each of 181 chunks queried by its three rarest words (any of them), ranked by `ts_rank_cd` | the chunk itself first for 87.3 % of the queries and in the top 10 for 98.3 %, in both runs |
| Latency | p50 1.8 / 1.3 ms, p95 4.8 / 5.0 ms |

This shows that the index, the tokenisation and the cover-density rank work on the corpus. It says nothing about
retrieval quality, which the Stage 4 gate measures. Nineteen of the 200 sampled chunks have fewer than three distinct
words of four letters or more and were not queried.

### Concurrent writes

Four writers committed batches of 100 rows. Each batch went into both indexed tables in one transaction. Two readers
ran approximate searches and read both counts in one statement, until 32,000 rows were in (80 batches per writer).

| Measure | Run 1 / run 2 |
|---|---|
| Errors (writers and readers) | none / none |
| Reads that saw part of a batch, or different counts in the two tables | 0 of 2,394 / 0 of 2,176 |
| Final counts | 32,000 in both tables, in both runs |
| Write rate, HNSW and GIN maintained | 2,866 / 3,066 rows/s |
| Search latency during the writes | p50 1.8 / 1.6 ms, p95 4.6 / 2.7 ms |

### An approximate search filtered to one corpus

After the writes, the default partition held the reference corpus (corpus 1: 3,115 rows) and corpus 2, which is
about ten times larger. Corpus 2 holds distinct near-copies of corpus 1's vectors (Gaussian noise of 0.005 per
dimension, renormalised). This is an adversarial case: the neighbours of every query lie mostly in the other corpus.
Exact copies would not show it, because the index stores identical vectors as one element.

| Index and setting (ef_search 40) | Recall@10 for corpus 1, run 1 / run 2 | Queries with fewer than 10 rows | p50 |
|---|---|---|---|
| one index over the partition, the planner's choice (iterative scan off, the extension's default) | 0.40 / 0.40 | 200 of 200 | 2.0 / 2.3 ms |
| one index, iterative scan `relaxed_order` | 0.989 / 0.997 | 0 | 2.1 / 2.4 ms |
| one index, iterative scan `strict_order` | 0.983 / 0.994 | 0 | 1.8 / 2.3 ms |
| a partial index for corpus 1 (built in 0.3 s), the planner's choice | 0.998 / 0.998 | 0 | 2.0 / 1.4 ms |

The index finds its candidates first, and the filter drops the other corpus's rows afterwards. The iterative scan keeps
searching until *k* rows pass the filter, but it stops at the extension's tuple limit (`hnsw.max_scan_tuples`, 20,000
by default). A corpus whose share of an index is below about *k* in 20,000 can therefore still fall short. Only a
share of one in eleven was measured. `relaxed_order` may return rows slightly out of distance order, so a query that
uses it re-sorts them.

With the index over the whole partition, inserting a 3-dimension vector for another corpus failed
(`DataException`): the index casts every row to 384 dimensions. With only the per-corpus index, the same row was
accepted. Plan decision 9 left the column without a dimension so that corpora with other embedding profiles can share
the table, and one index over the partition would undo that.

## BM25 candidates

The proposal names two BM25 extensions, one under a permissive licence and one under the AGPL (01, O-3). Per ADR 0002
and PL-14, they are compared, and their licences judged, only if the built-in full-text search fails the Stage 4
retrieval gate. This spike neither ran nor judged them.

## What this does not show

- Scale. The corpus is 3,115 rows (35,115 after the writes). Sizing for tens of millions of chunks is Stage 5's.
  Recall and latency at that size are not predicted by these numbers.
- Recall for queries that are not stored rows. The queries here are stored vectors.
- Retrieval quality. That is the Stage 4 gate's measure.
- Server tuning. The Compose server runs with the image's defaults under Docker on a workstation.
- How per-corpus indexes are created when a corpus is. Plan decision 9 allows no DDL at run time before Stage 5, and
  M1 builds no vector index.
- `CREATE INDEX CONCURRENTLY`, which PostgreSQL does not support on a partitioned table. When the index arrives, it
  is built per partition and attached.
