# M1 "Latent parity" — implementation plan (roadmap Stages 0–2)

## Context

The owner accepted ADRs 0001–0008, 0010 and 0011 on 2026-12-04 (0009 stays Proposed; it blocks Stage 7 only) and asked
for a detailed plan of the kick-off milestone the roadmap recommends: **M1, latent parity on the production core**
(`docs/ssd/12-implementation-roadmap.md` §6). At the end of M1, documents enter through the ingestion boundary, the
prototype's latent layer grows incrementally in PostgreSQL, driven only by jobs and events, and matches the prototype
after each of the eight batches of the reference corpus. M1 needs no GPU, no LLM and no open product decision.

Owner's choices for this plan (asked 2026-12-04):

- On approval: record the ADR acceptance, save this plan in the repo, start Stage 0; stop at every stage gate.
- Tracking: one GitHub milestone, an epic issue, one issue and one PR per work package.
- PRs target a new `develop` branch (from `main`); the owner merges `develop` into `main` at stage gates.
- Fixture: vectors, ids and batch boundaries are committed (no article text); tests that need text read the full
  journal from a local path given by an environment variable.
- Lean scope (after the second external re-review): the `regrow` campaign moves out of M1 to Stage 3, where the
  other campaigns arrive; the extension spike covers the vector extension and built-in full-text search and does not
  run the BM25 candidates. The M1 gate is per-batch parity.
- Plan review (2026-12-04, 14 findings): all accepted, one with a changed mechanism. Dispositions are at the end.

## What the exploration established

| Fact | Consequence |
|---|---|
| The repo (`main`, one commit) holds documentation only. | All code is new; the layout is chosen here. |
| The prototype's growth engine is two small modules (`v3_combined_graph/engine.py`, 288 lines: `run_batch`, `replay`, `_mint`, `extract_concepts`, `_omp_extract`, `repair_extraction`, `compute_adaptive_threshold`, `calculate_knn_topology`, `clamp_steps`, `ConceptStore`; and `graph.py`: `GraphSnapshot.from_state`, `concept_weights`). They import only numpy, scipy and scikit-learn. | Copied in once as project code with their synthetic tests; the store is replaced by a table-backed one (04 §11). All arithmetic stays in Python; PostgreSQL only stores. |
| Centroids and cosines are float32; pulls and repair run in float64 and are cast to float32. | pgvector `vector` (float4) with the binary adapter round-trips the engine's state exactly. |
| A full in-memory replay takes about 131 s on CPU (the first batch about 104 s) and is byte-identical run to run **on the one platform where the reference was produced** (Python 3.12, numpy 2.4.6 with OpenBLAS, scipy 1.18.0, scikit-learn 1.9.0). Other platforms, thread counts and versions are untested. The prototype has no lock file. | A parity spike runs before any service code (WP0.2). The numeric stack is pinned. Long jobs heartbeat from a background thread. |
| The three numeric pins resolve together for Linux x86-64 and Python 3.12 from wheels (dry resolve, 2026-12-04). | The Linux image can carry the reference versions. |
| The reference journal (3,115 × 384 float32 vectors, already centred and normalised; chunk text; no stored batch boundaries) exists only as local files outside version control, which a reset of the prototype's cache deletes. It cannot be regenerated. Both files were present and matched their recorded SHA-256 on 2026-12-04. | It is copied and verified before anything else (Step 0). |
| Batch boundaries are derived (five articles per batch, first-appearance order): 382, 668, 1,034, 1,584, 2,083, 2,435, 2,802, 3,115. | The import seals exactly these batches; the seal threshold is not used for it. |
| Per-batch reference (concepts / memberships / relations): 102/975/175, 172/1,515/319, 237/2,177/460, 307/3,265/590, 347/4,351/649, 358/4,998/675, 375/5,717/713, 387/6,400/731. | The numbers of the prototype's environment, checked there at the M1 gate (decision 6); the image's are in `fixtures/reference/pinned.json`. |
| The engine reads only vectors, row order and batch boundaries. | Latent parity runs in CI from the text-free fixture. |
| The reference corpus never exercises absorption, the lone-orphan fallback or a threshold above its floor. | The prototype's synthetic tests for those paths come with the engine. |
| The ADS gateway is chat-only (FastAPI, environment-configured, no caller authentication, no embeddings). | As 08 §2.1 says: the gateway is written new on its patterns; no code is imported. |

## Technical baseline (implementation-level choices; no ADR is touched)

| Topic | Choice | Why |
|---|---|---|
| Language and packaging | Python 3.12; one uv workspace with a committed `uv.lock` | the prototype's runtime; one lock pins the numeric stack |
| Numeric stack (`graph` only) | numpy 2.4.6, scipy 1.18.0, scikit-learn 1.9.0, exact pins | the versions of the reference run |
| HTTP | FastAPI + uvicorn | the ADS pattern the gateway spec follows |
| Database access | psycopg 3 with its pool; the pgvector adapter in binary mode; SQL written by hand, no ORM | the queue and event log are SQL functions (09 §3.1) |
| Migrations | forward-only SQL files with one global order, each applied by its service's migration role through a small runner | 11 §5.1; `pipeline_api.batch_progress_v1` depends on an ingestion view, so order crosses services |
| PostgreSQL | image `pgvector/pgvector:pg17`; no other extension | 11 §5.1 |
| Contracts | `docs/ssd/contracts/*.schema.json` are read in place by a validator; never copied | one source of truth |
| Quality | ruff, mypy, pytest; database tests run on a real PostgreSQL | 09 §11 |
| Containers | one parametrised Dockerfile (two stages, uv sync from the lock, non-root, read-only root file system); one container per service and **one OS process per container**; no process supervisor | 11 §2.1; decision 11 |
| CI | GitHub Actions: lint and types; unit; integration with a PostgreSQL service container; contract checks (the consistency script, schema parse, view columns against the migrated database, generated OpenAPI against the committed one, every job and event produced in tests validated); a path-filtered and nightly parity job | 10 §11 |

```text
pyproject.toml, uv.lock        workspace root and development tools
libs/ig_common/                shared code, added by its first caller and not before: settings and JSON logs (0.1),
                               migration runner (0.4), job worker loop with a validator hook (0.6), pool and
                               HTTP base (0.8). No numeric library.
services/coordinator/          scheduler, operations API
services/llm_gateway/          embeddings endpoint, routes, one OpenAI-compatible backend
services/ingestion/            sealing, API, worker, journal import tool, corpus loader tool
services/graph/                the growth engine (the only copy), the latent worker, epoch publication
deploy/compose/                Compose project (postgres, coordinator, llm-gateway, ingestion, graph, embedding stub)
deploy/postgres/migrations/    every service's tables, functions and views as forward-only SQL in one global order;
                               the first file creates the roles and schemas (0.4)
tests/                         cross-service tests: stub pipeline, grants, parity, end-to-end
tools/parity/                  fixture capture; the reference run (imports the prototype's own modules from a path in
                               an environment variable); the replay imports the engine of services/graph
fixtures/reference/            committed: vectors, row-to-document index, batch boundaries, expected per-batch digests
docs/plans/, docs/reports/     this plan; spike, gate and milestone reports
.github/workflows/ci.yml
```

## Design decisions fixed before coding

1. **The queue is hand-written** on `FOR UPDATE SKIP LOCKED` (09 §12, Q-1, due in Stage 0). WP0.5 starts with a
   one-page comparison with existing PostgreSQL queue libraries; the claim rules, the campaign pause and the event
   append in the caller's transaction are what they lack.
2. **`claim_job` is one candidate query** over coordinator-owned tables. Rule 3 compares the batch number in `scope`,
   not `sequence`. Per-type settings (attempts, back-off, lease) live in a `job_type_config` table; the two
   concurrency-limit columns exist but are not enforced before a job type needs them. `campaign_id` is in the job
   contract and the idempotency key from the start; the campaign pause is added to the query with the first campaign
   (Stage 3).
3. **The trigger table is data in code** (09 §10: "shipped with the release"). One pure evaluator maps (rules, event,
   lookups) to actions; the three lookups (event by type and subject, corpus bindings, queued job by type) are fakes
   in unit tests and SQL in integration. Reconcile feeds the same evaluator. `pipeline.events` gets internal `job_id`
   and `campaign_id` columns and an index on (corpus, type, subject) for joins.
4. **A long job computes outside its write transaction.** `graph.grow_latent` claims, reads the batch and the run
   state, computes in memory, then in one transaction locks the `growth_runs` row, re-checks `applied_batch_seq` and
   `state_version`, writes every row of step 10 of 04 §7.2 and completes the job with its event. The batch stays
   atomic; a reclaimed worker fails the marker or owner check and rolls back whole. The worker loop heartbeats from a
   background thread on its own connection, at one third of the lease (09 §4); a false heartbeat sets a flag the
   handler checks before writing. The lease of `graph.grow_latent` is **twice** the first batch's duration measured in
   the container, rounded up, so a stalled heartbeat does not cost the batch; the owner check on completion stays.
   `growth_log` stores the result payload, so a repeated completion is identical.
5. **No in-memory state cache in M1.** The worker loads centroids and counts from the tables for every job, so every
   batch proves the round trip; `state_version` is still maintained. The cache of 04 §7.2 arrives when load time
   matters; 04 says so after Step A (PL-15).
6. **Parity has two layers.** (a) In every environment the service path equals an in-memory replay of the same engine
   in the same container, per batch, on counts and on digests of centroids, memberships and relations: criterion 1 of
   04 §10 as written ("a fresh prototype run on the same environment"). (b) The in-memory replay equals the committed
   per-batch reference. If the spike shows that Linux differs from the reference platform, a Linux reference is
   committed for CI, the documented numbers are asserted on the reference environment at the gate, and the first
   divergence is reported to the owner (12 §7) before any tolerance is discussed.
7. **Numeric threads and kernel selection are pinned** in the `graph` image (`OPENBLAS_NUM_THREADS`,
   `OMP_NUM_THREADS`, `OPENBLAS_CORETYPE`) with the values the spike selects, and recorded in `growth_log`.
8. **Row identity against the prototype.** A chunk maps to (`batch_seq`, `position`); a concept to a `run_ordinal`
   column (the engine's row), unique per growth run. `batch_seq` starts at 1.
9. **Partitioned tables, one default partition, no DDL at run time.** `ingestion.chunks`,
   `ingestion.chunk_vectors` and `graph.chunk_concepts` are list-partitioned by `corpus_id`; their keys include it;
   ids come from global sequences. Each migration creates the parent and one default partition. Per-corpus partitions,
   and the way they are created, arrive with the first operation that drops or replaces a corpus (Stage 5); the key
   shape makes that a move of rows, not a redesign. Vector columns carry no dimension; the writer checks the length
   against the embedding profile. No vector or lexical index in M1.
10. **Database roles.** The migration role of a service owns its schemas and objects; the runtime role has usage and
    data rights only.
11. **One process per container.** The HTTP server runs on the main thread and the job worker on a thread (the
    handlers are synchronous and one of them computes for about 100 s, so it cannot be an event-loop task). An
    entry-point flag selects API, worker or both; splitting a container later changes that flag only.
12. **Identity without the proxy.** Every API rejects a request without the identity headers of 10 §9. No default
    identity exists in application code. Until the proxy arrives (Stage 4), Compose publishes API ports on the
    loopback interface only, and tests and operator commands send the headers themselves.

## Step 0. Save the reference journal (first action after approval)

Copy the four journal files into a local folder outside the prototype and outside this repository, and verify the
two SHA-256 values recorded during planning. Tools and tests find the folder through an environment variable.
Nothing else starts before this is done. Done on 2026-12-04: both values matched. An off-machine copy is the owner's call (the journal
holds article text).

## Step A. Record the decisions and open the milestone (one docs PR, before any code)

Specification corrections found while planning, applied first because an Accepted ADR is no longer edited (none of
them changes an ADR's decision). Each is recorded in `docs/ssd/traceability-matrix.md` §5 as PL-01 to PL-18. PL-01,
PL-05 and the campaign part of PL-12 correct the specification of `regrow` now and are implemented in Stage 3.

| # | Correction | Files |
|---|---|---|
| PL-01 | The shadow run of a `regrow` is created by the first replay job (the coordinator cannot write `graph`'s schema): `growth_runs.campaign_id`; the ordering key carries the campaign; `growth_run` leaves the job input | 04 §5, §6, §7.7; 09 §8; 10 §5.1; `jobs.schema.json` |
| PL-02 | Stage 0 creates `ingestion.batches` and `ingestion_api.batches_v1` (the scheduler and the progress view read it) | 12 Stage 0 |
| PL-03 | The migration role owns schemas and objects; the runtime role holds data rights | 11 §5.1 |
| PL-04 | Keys of partitioned tables include `corpus_id`; `chunk_vectors` gains `corpus_id`; `concepts.run_ordinal`; until Stage 5 each partitioned table has one default partition, created by its migration | 02 §5; 04 §5; 11 §5.1 |
| PL-05 | Paused jobs resume when the campaign's own jobs of the paused stage are done; for `regrow`, at the switch | 04 §7.7; 09 §8 |
| PL-06 | `publish_event` checks the envelope; payloads are validated by the worker library outside production | 10 §11; 09 §5 |
| PL-07 | The coordinator's progress summary and lag metric come from event payloads | 09 §3.2, §10 |
| PL-08 | The OpenAPI diff covers implemented operations; later ones are allow-listed until their stage | 10 §11 |
| PL-09 | A long job either commits in portions or computes outside a transaction and commits once; it heartbeats beside the handler. `graph.grow_latent` computes outside and applies the batch in one transaction: lock the run row, re-check step 1 and `state_version`, write step 10, complete | 09 §4; 04 §4, §7.2 |
| PL-10 | `batch_seq` starts at 1 | 10 §2 |
| PL-11 | Each API stores `Idempotency-Key` records in its own schema | 10 §9 |
| PL-12 | `job_type_config`, `campaigns.paused_job_types`, the internal event columns | 09 §9 |
| PL-13 | `regrow` is delivered with Stage 3, with `reresolve` and `restructure` (only it needs Stage 2); criterion 5 of 04 §10 moves to the Stage 3 validation | 12 §2, Stage 2, Stage 3 |
| PL-14 | The Stage 0 spike confirms the vector extension, built-in full-text search and concurrent writes; the BM25 candidates are compared, and their licences decided, only if the Stage 4 gate asks for an extension (O-3) | 12 Stage 0; ADR 0002 (consequences wording, before its status changes) |
| PL-15 | Until Stage 5 the latent worker keeps no centroid cache and loads the run state for every job | 04 §7.2 (working state), §9 |
| PL-16 | The end-to-end test runs to an epoch from Stage 2 and to an epoch and a run from Stage 6 | 09 §11; 12 Stage 2, Stage 6 |
| PL-17 | The proxy container is a Stage 4 component; before it, API ports are published on loopback and callers send the identity headers. The deployables of one service run as threads of one process | 11 §2.1, §6 |
| PL-18 | The corpus loader is a Stage 1 output outside the stage gate | 12 Stage 1 |

Then:

- ADR files 0001–0008, 0010, 0011: header `Status` and the `## Status` section become "Accepted (owner, 2026-12-04)";
  conditions stay (0002: the extension spike remains a Stage 0 exit check; 0006: the library check). 0009 untouched.
- `docs/ssd/adr/README.md` (status paragraph and index), `docs/ssd/README.md` ("Status of the architectural
  decisions"), `docs/ssd/12-implementation-roadmap.md` §5 and §6, `docs/ssd/traceability-matrix.md` (X-01, X2-01).
  Run `node docs/ssd/tools/check-contract-names.mjs`.
- Save this plan as `docs/plans/m1-latent-parity.md`.
- Create `develop` from `main`. Create the GitHub milestone "M1 Latent parity", an epic issue and one issue per work
  package below.

## Stage 0. Foundations and the coordinator core

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 0.1 Skeleton and CI | the workspace; settings that refuse a bad value; JSON logs; the Dockerfile; a Compose file with PostgreSQL; the CI workflow. Nothing else shared is written here | 11 §4, §7 | CI green; a process with a missing variable exits naming it |
| 0.2 Reference capture and parity spike (beside 0.3) | the capture tool (reads the Step 0 copy, re-verifies checksums, writes the text-free fixture); the engine and its synthetic tests copied once into `services/graph`, with the numeric pins in `uv.lock`; the reference run in the prototype's environment (environment freeze, engine configuration and seed, per-batch counts and digests, and per batch a digest of every engine function's inputs and outputs). The spike replays in the prototype's environment, in this workspace on the reference platform and in the Linux container, across thread counts and kernel types, and times the eight batches in the container | 12 §6 prerequisite 2, §7 first risk; 04 §10 | `docs/reports/stage0-parity-spike.md`: equal or first divergence, by batch and function; the pinned settings; the measured first batch |
| 0.3 Extension spike (beside 0.2) | exact and approximate vector search at the reference dimension; built-in full-text search on the local journal's text; behaviour under concurrent writes; a short licence note on the BM25 candidates (not run) | 12 Stage 0; ADR 0002 | `docs/reports/stage0-extension-spike.md`; a failure reopens ADR 0002. **0.4 is not merged before this report exists** |
| 0.4 Database foundation | role and schema bootstrap, grants, the migration runner; ingestion's first migration (`batches`, `batches_v1`) | 11 §5.1, §6; 01 §15 invariants 1 and 7 | the grants matrix test of 11 §10, driven by the catalogue; migrations on an empty database |
| 0.5 The `pipeline` schema | the queue comparison note; the tables of 09 §9 (including aliases, timers, campaigns, audit, per-type settings); the functions of 09 §3.1 with claim rules 1 to 3, `pipeline.job.dead.v1`, envelope checks, the append lock and `NOTIFY`; profile hashing inside `register_profile`; the six `pipeline_api` views | 09 §3.1, §4, §5, §9; 10 §5, §6.1, §8 | the integration row of 09 §11 (no double claim; one running job per key; ties in enqueue order; lease reclaim; a stale owner refused; gapless `event_seq`; no lower sequence later); view columns |
| 0.6 Worker loop | claim, background heartbeat, handler, completion with events or failure; UUIDv5 event ids; validation of inputs, results and events; stop on a lost or cancelled lease | 09 §4, §7; 10 §6.1, §11 | a worker stopped after its data commit: one completion event, unchanged output after the retry |
| 0.7 Scheduler | the rule list of 01 §8 and its evaluator; the loop of 09 §6 by polling (cursor, enqueue, lease reclaim, reconcile, per-corpus advisory lock); the unbound-stage rule; database mechanics for direct, fan-out, key-join and conditional rules | 09 §6, §6.1 | the unit row of 09 §11 for every rule kind on the evaluator; the scheduler stopped between reading and enqueuing: reconcile creates the job |
| 0.8 Operations API | the HTTP base, written here for its first caller (`/health`, `/ready`, `/metrics` with the metrics of 09 §10, the error model, required identity headers, idempotency keys); `POST /v1/profiles`; `PUT`/`GET /v1/corpora` (refusing an alias name and late binding of per-batch kinds); progress; jobs list, get, retry, cancel (`conflict` for an ordered job); events list; audit rows; roles. OpenAPI committed first | 09 §3.2, §4, §6, §10; 10 §7, §9 | endpoint tests, including a request without identity headers refused; the generated OpenAPI equals the committed one |
| 0.9 Stub pipeline and the gate | a stub sealer (as role `ingestion`) and stub handlers for `graph.grow_latent` and `graph.publish_epoch` on a three-batch synthetic corpus; the parity profile files, registered at start-up | 12 Stage 0 | **Stage 0 gate**: criteria 1 to 3 of 09 §11; the grants test; both spike reports; `docker compose up --wait` |

## Stage 1. Ingestion boundary and the embeddings gateway

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 1.1 Gateway, embeddings only (after 0.8) | a routes file; one OpenAI-compatible backend with split timeouts; `POST /v1/embeddings`, `GET /v1/routes`; the start-up probe that gates `/ready`; service tokens, `X-Caller`, per-route callers; the error mapping; `max_concurrency` and `max_batch`; prefixes and normalisation; one upstream attempt; usage in responses and metrics; correlation id. An embedding stub (deterministic unit vectors) for `dev` and `ci` | 08 §3, §3.1, §6, §7, §9 | the rows of 08 §10 for embeddings; acceptance criteria 1, 2, 3, 5, 6; the implemented operations match `llm-gateway.openapi.yaml` |
| 1.2 Ingestion schema and sealing | the tables of 02 §5 (decision 9); the sealing routine (02 §7.3) with `position`; the six `ingestion_api` views; `dense_search_v1` exact; `lexical_search_v1` as a stub that reports "not available before Stage 4" | 02 §5, §6.4, §7.3; 10 §8 | view columns; gapless `batch_seq` under concurrent sealing |
| 1.3 Import tools (critical path) | the journal import (documents, chunks, vectors as stored, the eight recorded batches, an `embedding` profile with `centring = running_mean`); the same import from the text-free fixture. **Every stored hash is the hash of what is stored**: the fixture import stores placeholder text and the hashes of those placeholders; original text and its hashes come only from the local journal | 02 ING-13; 10 §2 (`text_hash`) | acceptance criterion 1 of 02 §10: 40 documents, 3,115 chunks, 8 batches with the documented cumulative counts, vectors bit-identical; a second run changes nothing; a test recomputes every `text_hash` from the stored text on both imports |
| 1.4 Ingestion API | upload registration, document get and list, retry, submissions, batches list and seal; validation; idempotency keys; registration and enqueue in one transaction; roles. OpenAPI committed first | 02 ING-1 to ING-3, ING-14, §6.1 | registration idempotency; duplicate detection; versioning; the error cases of 02 §6.1 |
| 1.5 Ingestion worker | `ingestion.process_document` (parse plain text and Markdown, chunk with the prototype's splitter settings, embed through the gateway after the route check with in-job retry inside the deadline, finish); the failure path and its timer for dead jobs; the blob store on a volume, addressed by content hash | 02 §3.1, §3.2, §6.2, §7.1, §7.2 | acceptance criteria 2 to 6 of 02 §10; a crash at each step leaves one set of chunks; the embeddings client matches the gateway's OpenAPI |
| 1.6 The gate | upload → `ready` → sealed batch read through `batch_chunks_v1` by a consumer connected as role `graph`; the progress contract; measurements (embedding throughput by request size, chunk insert rate, append-lock contention) | 12 Stage 1; 11 §8; 09 §12 Q-3 | **Stage 1 gate**: 02 §10; criterion 4 of 09 §11; `docs/reports/stage1-ingestion.md` |
| 1.7 Corpus loader (after the gate, beside Stage 2) | the loader of 02 §6.5: a directory of text files or a list of titles, one submission, then seal | 02 §6.5 | a directory loaded twice registers nothing new; the fetch path on a recorded transport. Needed to close M1, not to pass a gate |

## Stage 2. The latent layer on the production core

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 2.1 The `graph` schema and store | latent and publication tables of 04 §5; the latent views of `graph_api`, `epochs_v1`, `epoch_changes_v1`; the table-backed store (load by `run_ordinal`, write deltas). The engine is the module of WP0.2, unchanged | 04 §5, §6, §11 | view columns; the store round trip is bit-exact; concept row order |
| 2.2 `graph.grow_latent` | steps 1 to 10 of 04 §7.2 as decided above; retirement of chunks (04 §7.4); weights and `weights_centroid`; the growth log; pending changes; `graph.latent.grown.v1`; errors `conflict`, `profile_mismatch`, a missing vector as not retryable | 04 §6, §7.2, §7.4, §7.8, §8 | a batch applied twice leaves one result; a crash before commit leaves none; a reclaimed worker is fenced; retirement decrements counts |
| 2.3 `graph.publish_epoch` (beside 2.2) | steps 1 to 4 of 04 §7.5 with the latent-only rule; `counts` under the prototype's keys; `thresholds`; `graph.epoch.published.v1` | 04 §5 notes, §7.5; 01 §15 invariant 3 | eight epochs with `cause = batch`; with batch *N + 1* grown first, epoch *N* holds nothing of it |
| 2.4 Parity and the gate | the parity test through the service path, per batch (layers (a) and (b)); a first-divergence report; on the three-batch synthetic corpus with the real handlers: criteria 1 to 3 of 09 §11, each process stopped once, a batch applied twice, the same final counts; the Compose demonstration; the benchmark of `grow_latent` duration and memory against concept count | 04 §10; 09 §11 criteria 1 to 3; 11 §8, §10 | **M1 gate**: acceptance criteria 1 and 4 of 04 §10; eight epochs; `docs/reports/m1-latent-parity.md`. No analytics run is part of this gate (PL-16) |

Order: Step 0 → Step A → 0.1 → 0.2 beside 0.3 → 0.4 (after the 0.3 report) → 0.5 → 0.6 and 0.7 → 0.8 → 0.9 →
1.2 → 1.3 → 2.1 → 2.2 and 2.3 → 2.4. Beside that line: 1.1 after 0.8; 1.4 and 1.5 after 1.2 (1.5 also after 1.1);
1.7 after 1.6. A stage gate needs every work package of its stage except 1.7.

## Left out of M1 on purpose

| Item | Arrives with | Why it is safe |
|---|---|---|
| The reverse proxy container | Stage 4 | no Stage 0–2 check exercises the edge; decision 12 keeps the APIs closed without it; the identity provider (O-5) is due at Stage 4 |
| Per-corpus partitions and the function that creates them | Stage 5 | decision 9; M1 removes and replaces no corpus |
| `PUT /v1/aliases`, `ingestion.copy_documents`, `rebuild_corpus` | Stage 5 | the first new chunking or embedding profile appears there (12 §2); the alias table exists from Stage 0 |
| Every campaign kind, including `regrow`, with the campaign endpoints and the pause in `claim_job`; `analytics:run` | Stages 3, 5, 6, 7 | the parity gate compares against an in-memory replay and needs no campaign; `CREATE OR REPLACE` of one function adds the pause later |
| Running the BM25 candidates | only if the Stage 4 gate fails on built-in search | O-3; ADR 0002's status note already says the licence decision waits for that |
| Database mechanics of coalesced rules, the bound join, the run policy and timer firing | Stages 3, 6, 7 | no M1 corpus binds those kinds, and an unbound stage creates no jobs (09 §6); the evaluator already tests them |
| Enforced per-type concurrency limits | Stage 3 | ordered types are serial by key; document jobs are bounded by worker concurrency |
| The event stream endpoint; `LISTEN` wake-ups | Stage 9; when polling delay matters | additive (10 §10); a lost notification only delays (09 §5) |
| `DELETE` of a document; registration by `source_uri` | Stage 4; Stage 5 | not in the Stage 1 outputs or in 02 §10; supersession already exercises retirement |
| Real lexical search; vector and lexical indexes | Stage 4 | 12 Stage 1 allows a stub; exact dense search is one query |
| Language detection (`lang` stays null); the gateway's `max_input_tokens` check | Stage 5 | the parity profile does not route by language; the field is optional |
| The in-memory state cache | Stage 5 | decision 5 |
| Chat, streaming and fallback in the gateway | Stage 8 | 08 §11 |
| Tracing export; a real embedding model server | when a collector exists; before the first non-fixture corpus (O-2, L-5) | optional in every contract; `dev` and `ci` use the stub (11 §3) |

## Working rules for every PR

- One issue, one branch and one PR per work package. Branches `m1/<id>-<slug>` (for example `m1/wp0.1-skeleton`),
  each PR against `develop`; an issue stays open while its PR is in review and is closed when the PR is merged; dependent branches are built on each other and rebased after
  each merge; no stacked PR bases.
- Local gate before a PR: ruff, mypy, pytest (in one process, no parallel workers), the contract-name check, and a
  scan of the branch diff for machine paths and for wording that is not data-agnostic.
- Documents, code, commits and pull requests in English; issue titles and bodies in Ukrainian.
- The prototype repository is read-only. Its location reaches tools through an environment variable and never appears
  in the repo. No `.env` is read or printed. M1 calls no model.
- A deviation from an SSD found while coding is fixed in the SSD in the same PR and recorded in the traceability
  matrix.
- Where code goes: the engine stays its own module; DDL and SQL functions live in migration files; a handler imports
  both and absorbs neither. No module grows past 1,000 lines.
- At each stage gate: a full code review and an over-engineering audit of the stage, fixes, the gate re-run, then a
  stop for the owner, who merges `develop` into `main`.

## Verification

| Gate | How it is proven |
|---|---|
| Every PR | `uv run ruff check`, `uv run mypy`, `uv run pytest` (unit; integration against the Compose PostgreSQL), `node docs/ssd/tools/check-contract-names.mjs`, the contract checks of the CI row above |
| Stage 0 | the stub-pipeline tests (criteria 1 to 3 of 09 §11: scheduler stopped and restarted; completion order of an ordered type; a dead job blocks only its key); the grants matrix; the unit and integration rows of 09 §11; both spike reports; `docker compose up --wait` |
| Stage 1 | the import tests (criterion 1 of 02 §10) from the text-free fixture in CI and from the full journal locally; the ingestion integration and crash tests; the gateway tests of 08 §10; the end-to-end upload through the Compose stack with the embedding stub |
| Stage 2 / M1 | the parity tests per batch; the resilience run on the synthetic corpus; then `docker compose up`, the import tool, and the operations API shows eight epochs whose `counts` equal the image reference after every batch (last: 387 concepts, 6,400 memberships and 730 relations); a fresh prototype run on the reference environment shows the documented 387, 6,400 and 731 (decision 6; the Stage 0 parity spike found that the image cannot reproduce the reference environment bit for bit) |

## Risks

| Risk | Handling |
|---|---|
| The Linux container does not reproduce the reference platform bit for bit | found by WP0.2 before any service code; parity layer (a) holds regardless; layer (b) and the owner's decision follow the first-divergence report |
| The journal is lost before capture | Step 0 copies and verifies it before any other work; the files and their checksums were confirmed on 2026-12-04 |
| The first batch outlives its lease | background heartbeat at one third of the lease; the lease is twice the measured first batch |
| An extension fails the spike | 0.3 runs right after the skeleton, and 0.4 is not merged before its report, so ADR 0002 is reopened before any schema depends on it |
| Contracts fixed too early | additive change only (10 §10); deviations are corrected in the SSD in the same PR |

## Plan review of 2026-12-04: dispositions

Each finding was checked against the specification text before it was accepted.

| # | Finding | Checked against | Disposition |
|---|---|---|---|
| 1 | The journal is captured after the skeleton | the journal folder (files present, both SHA-256 match) | accepted: Step 0 |
| 2 | The extension spike does not gate the schema | this plan's order and risk row | accepted: 0.3 beside 0.2; 0.4 waits for the report |
| 3 | The text-free fixture breaks `text_hash` | 10 §2: "SHA-256 of the chunk text exactly as stored" | accepted: WP1.3 rule and test |
| 4 | The M1 gate cites an analytics run | 09 §11 end-to-end row: "to an epoch and a run" | accepted: WP2.4 proof; PL-16 |
| 5 | 04 says one transaction covers the compute | 04 §7.2: "one transaction per batch", steps 1 to 10 | accepted: PL-09 extended to 04 |
| 6 | The shared library is a platform before any caller | this plan's WP0.1 | accepted: each piece lands with its first caller |
| 7 | Run-time partition creation for one corpus | 11 §5.1 asks for partitioning, not for how partitions are created | accepted: decision 9; the dimension check moves to the writer |
| 8 | Two processes per container | 11 §2.1 | accepted, mechanism changed: a thread, not an event-loop task, because the handler is synchronous and computes for about 100 s (decision 11) |
| 9 | No identity path without the proxy | 11 §6 puts the fixed identity in the proxy | accepted: decision 12; PL-17 |
| 10 | The engine is copied twice | this plan's WP0.2 and former WP2.1 | accepted: one copy in `services/graph`; former WP2.1 removed |
| 11 | The lease equals the measured first batch | 09 §4 (heartbeat at one third of the lease) | accepted: decision 4 |
| 12 | No-cache M1 deviates from 04 silently | 04 §7.2 "Working state" | accepted: PL-15 |
| 13 | No file-size rule | — | accepted: working rule |
| 14 | The loader sits on the Stage 1 gate path | 12 Stage 1 lists it as an output; 02 §10 does not measure it | accepted: WP1.7; PL-18 |

The review's three unchecked items: the journal's presence and checksums are confirmed; the three numeric pins resolve
together for the Linux image; a fresh prototype replay is the first act of WP0.2.
