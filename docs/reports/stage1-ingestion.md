# Stage 1 gate: the ingestion boundary and the embeddings gateway (WP1.6)

> M-run removed `tools/compose/measure.py` (PL-103); the history at M-demo's merge (`f95cd48`) keeps it.

Question ([12 Stage 1](../ssd/12-implementation-roadmap.md#stage-1-ingestion-boundary-and-the-embeddings-gateway)):
do documents become chunks with vectors in PostgreSQL, in sealed batches that a consumer reads, with the prototype's
journal imported unchanged? And how fast does that path run?

## Verdict

**Stage 1 passes its gate.** Every acceptance criterion of
[02 §10](../ssd/services/02-ingestion-ssd.md#10-testing-and-acceptance-criteria) and criterion 4 of
[09 §11](../ssd/infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) has a test that
runs in CI. The end-to-end path runs twice:

- in one process, with the scheduler and the Stage 0 stub graph workers;
- through the Compose project, with the real gateway and the embedding stub.

In both, a consumer connected as role `graph` reads every sealed batch through `ingestion_api.batch_chunks_v1`.

**Q-3 is answered: per-document events stay.**
- **Capacity:** the per-corpus append lock takes about 800 to 1,000 events a second from concurrent writers on one corpus, against about 1,000 to 1,150 a second on separate corpora.
- **Load:** one worker makes about 4 documents a second `ready` against the stub, so the lock has two orders of magnitude of headroom.

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 02 §10.1 parity import: 40 documents, 3,115 chunks, 8 batches with the documented cumulative counts, order and vectors identical | `tests/test_journal_import.py`: the fixture import in CI; the full journal's text and vectors where `IG_REFERENCE_JOURNAL` is set (locally) |
| 02 §10.2 re-running any `process_document` job changes no row | `tests/test_ingestion_worker.py::test_a_job_that_runs_again_changes_no_row_and_one_after_a_crash_finds_what_was_written` |
| 02 §10.3 identical content twice: one document, one set of chunks | `test_identical_content_twice_makes_one_document_and_one_set_of_chunks`; registration in `tests/test_ingestion_api.py` |
| 02 §10.4 replacing a document: one batch adds the new chunks and retires the old | `test_a_new_version_supersedes_the_ready_one_in_one_batch_that_adds_and_retires`; `tests/test_stage1_gate.py`; `tools/compose/e2e.py` |
| 02 §10.5 the `recursive_char` profile gives the prototype splitter's chunks | `services/ingestion/tests/test_splitter.py`, against the pinned library, at the parity profile's size and at sizes that stress the merge |
| 02 §10.6 a worker against a route of another model is not ready | `test_the_worker_is_ready_once_the_gateway_reports_every_bound_embedding_profile` |
| 02 §10, end to end: upload → `ready` → sealed batch visible to a consumer reading `batch_chunks_v1` | `tests/test_stage1_gate.py` (as role `graph`); `tools/compose/e2e.py`, run by CI inside the Compose project |
| 09 §11.4 the progress contract shows, for any chunk, which stages its batch has completed | `tests/test_stage1_gate.py`: every chunk of batch 1 shows `graph.grow_latent` and `graph.publish_epoch` succeeded; every chunk of batch 2 shows its growth queued |
| 12 Stage 1 integration: sealed batches visible through `batch_chunks_v1` to a test consumer | as the end-to-end row |

### The rest of 02 §10's table

| Level | Covered | Not yet, and when |
|---|---|---|
| Unit | the `recursive_char` chunker; content hashing | other chunker types, with zero overlap, title exclusion and the `l_max` formula: Stage 5 with their profiles. Language detection: Stage 5. The sealing predicate: not evaluated (#40, decision 5) |
| Integration | registration idempotency; duplicates; versioning and supersession in one batch; a re-run after a crash in the embed step; gapless `batch_seq` under concurrent sealing, and a seal that waits for a finish superseding a version it would add (`tests/test_ingestion_store.py`); a gateway down at the route check, waited for inside the embed step's deadline | a `source_uri` whose bytes differ: registration by `source_uri` is Stage 5. A blob whose bytes differ from `content_hash` already fails at fetch (`content_rejected`) |
| Contract | every job and event validated in the tests; view columns (`tests/test_database.py`); the embeddings request against the gateway's OpenAPI (the fake gateway of the worker's tests) | — |

On crashes, each step was examined:
- **fetch and parse** write nothing;
- **chunk** writes its section and chunks in one transaction;
- **embed** commits one request's vectors at a time, and a re-run embeds only the chunks still without one. A crash there is the tested case.
- **finish** writes with the job's completion, in one transaction.
- **a gateway that is down** at the route check or an embeddings request is asked again inside the embed step's deadline, the version still `processing` (02 §8); after it, the job fails for a queue retry.

## Measurements

**Setup.**
- **Host:** the Compose project at this branch's head, on one development host with 16 CPUs and 16 GB.
- **How it was run:** `tools/compose/measure.py` inside the ingestion container. It was run three times, the last after the gate review's fixes; each value below is the range of the three runs.
- **Vectors:** they come from the embedding stub, not a model. The numbers measure the path; a model's throughput is open with its choice (O-2).

**Embedding throughput by request size.** The gateway forwarded 256 texts of about 1,000 characters to the stub, one request at a time, as the worker sends them.

| texts a request | texts a second | ms a request |
|---|---|---|
| 1 | 132–143 | 7.0–7.6 |
| 8 | 579–689 | 11.6–13.8 |
| 32 | 998–1,135 | 28.2–32.1 |
| 64 | 1,125–1,310 | 48.9–56.9 |

A request costs about 7 ms before its texts. At the worker's default of 32 texts a request, throughput is within about a quarter of 64's.

**Inserts.** Each figure is one statement of 1,000 rows, written as the worker writes it, in a transaction rolled back.

| chunks a second | vectors a second (384 dimensions, text literals) |
|---|---|
| 17,581–21,155 | 5,088–5,588 |

**The append lock (Q-3).** Each writer appends 200 events, one transaction each, as a document's finish does.

| writers | events a second, one corpus | events a second, a corpus each |
|---|---|---|
| 1 | 449–778 | 668–791 |
| 2 | 898–998 | 866–1,032 |
| 4 | 786–861 | 998–1,132 |
| 8 | 870–912 | 1,097–1,155 |

**Documents through the whole path.** 40 uploads of 70,000 characters each went through the parity chunking profile. The reference corpus is 40 documents and 3,115 chunks.

| chunks | registration, s | until all `ready`, s | documents a second | chunks a second |
|---|---|---|---|---|
| 3,680 | 0.9–1.0 | 9.2–10.9 | 3.7–4.3 | 339–399 |

## Findings

1. **Per-document events stay (Q-3).** One corpus levels off at about 900 events a second from two writers on. One worker makes about 4 documents a second `ready`, and a model will be slower than the stub. Aggregation is worth considering only if a corpus must take hundreds of documents a second; 09 §12 records the measurement.
2. **One document takes about 250 ms of the worker's time.** About 90 ms of it is the stub's embeddings, in three requests; the rest is the Python splitter, the steps' transactions, and a route check per job.
   - With a model, the embeddings will dominate.
   - Where one worker is not enough, `IG_INGESTION_WORKER_CONCURRENCY` (02 §9) is the next step. It is not read yet (#40, decision 6).
3. **Vectors are inserted as text literals,** at about 5,000 a second, more than ten times what the worker produces against the stub. Binary transfer stays unneeded until a model or the corpus loader needs more.

## Open for the owner

- **The sealing predicate of 02 §7.3** is not evaluated, because its submission rule is undefined (#40, decision 5). Until it is settled, an operator or the corpus loader (WP1.7, #18) seals.
- **An embedding model for new corpora (O-2), and whether corpus text may go to a hosted endpoint (L-5).** Both are due before any non-fixture corpus is embedded.
- **The diagnostics endpoint of 11 §4 (IM-20)** is not in Stage 1: no contract defines it, and `GET /v1/routes` already shows the gateway's routes. Proposed: with Stage 4, when the edge decides who reaches the services.
- **The ingestion metrics of 02 §4** are not there yet. Only documents by state is: stage durations, chunks per document, embedding latency and failures, open-batch size and age and sealed batches are not. The worker's log lines carry `job_id`, `corpus_id` and `correlation_id`, not `document_id`. The roadmap applies observability conventions from Stage 0 and brings dashboards and alerts with Stage 10; when these metrics are due is open.
