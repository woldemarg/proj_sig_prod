# 02. Document Ingestion and Chunking Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `ingestion` |
| **Deployables** | `ingestion-api` (HTTP), `ingestion-worker` (jobs) |
| **Schema** | `ingestion`; read contracts in `ingestion_api` |
| **Contract** | [`ingestion.openapi.yaml`](../contracts/ingestion.openapi.yaml) |
| **Follows** | [01 Target Architecture](../01-target-architecture.md), [10 Contracts](../infrastructure/10-contracts-and-data-models.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** Everything downstream works on chunks: a stable piece of text with an identity, a vector and a place
in an ordered batch. This service is the only producer of chunks and the only component that touches source files.

**Responsible for**

- Accepting, registering and versioning source documents; detecting exact duplicates.
- Fetching, parsing and normalising content and metadata.
- Chunking under the corpus's `chunking` profile; assigning stable section and chunk identifiers and `text_hash`.
- Detecting the language of each chunk.
- Embedding chunks under the corpus's `embedding` profile, through the LLM gateway.
- Persisting documents, versions, sections, chunks, vectors; maintaining the lexical and vector indexes.
- Sealing ready chunks, and retirements, into ordered batches.
- Tracking the state of every document version.

**Not responsible for**

- Entity mentions, concepts, any graph structure, descriptions.
- Deciding when downstream stages run (the coordinator does).
- Tracking how far downstream a chunk has got. That is derived: a chunk's batch and the job states of that batch
  ([section 7.5](#75-how-the-states-of-the-brief-are-distinguished)).
- Access control decisions beyond the corpus (none in this version: C-1, decided by the owner on 2026-12-06).

---

## 2. Context and architectural position

```mermaid
flowchart LR
    CL(["Curator or source system"]) -->|"POST documents"| API["ingestion-api"]
    API -->|"store upload"| BLOB[("Blob store")]
    API -->|"enqueue process_document"| Q[("pipeline.jobs")]
    Q --> W["ingestion-worker"]
    W -->|"read source"| BLOB
    W -->|"embeddings (passage)"| GW["llm-gateway"]
    W --> DB[("schema ingestion")]
    W -->|"events: document.ready / failed, batch.sealed"| EV[("pipeline.events")]
    DB -.->|"ingestion_api.*"| DOWN["entity, graph, description, navigation"]
```

Upstream: clients; the blob store; the gateway. Downstream: every other service, through read contracts only.

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| ING-1 | Register a document in a corpus from an upload or a URI, with `external_id`, title and free metadata. Registration is idempotent on (`corpus_id`, `external_id`, `content_hash`). | Proposed |
| ING-2 | A registration whose `content_hash` equals that of another current document in the corpus is recorded as `duplicate`, pointing at the first one, and is not processed. | Proposed |
| ING-3 | A registration with a known `external_id` and a new `content_hash` creates the next version. When the new version is `ready`, the previous one becomes `superseded`. | Proposed |
| ING-4 | Parse supported media types into normalised structured text: an ordered list of blocks (heading with level, paragraph, list, table, code) with the document title kept apart as metadata. The first version supports `text/plain` and `text/markdown`; further formats follow I-1. | Intended (proposal §6: "structural parser") |
| ING-5 | Chunk under the bound `chunking` profile. Two profile types are required: `recursive_char` (the prototype's splitter) and `adaptive_parent_child`. | Existing / Intended |
| ING-6 | Every chunk gets a `chunk_id` that is stable under re-execution of the same job, a `text_hash`, its ordinal, its character range in the normalised text, its parent `section_id`, and a detected language. | Proposed |
| ING-7 | The title is never part of the chunk text. | Existing (K6) |
| ING-8 | Embed every chunk under the bound `embedding` profile; store one vector per (chunk, profile). | Existing (in-process) / Proposed (through the gateway) |
| ING-9 | Refuse to embed if the gateway's route does not report the model label and dimension the profile expects. | Proposed |
| ING-10 | Seal batches: assign a gapless `batch_seq` per corpus; list the chunks added and the chunks retired, with a deterministic position for each added chunk. | Proposed (the prototype's batches are slices of the journal: `v3_combined_graph/main.py`, `batch_ends`) |
| ING-11 | Delete a document: mark it `deleted` and retire its chunks in the next batch. | Proposed |
| ING-12 | Expose lexical search (BM25 in the proposal; see section 6.4) and dense search over the current chunks of a corpus as read-contract functions. | Intended (proposal §2) |
| ING-13 | Import the prototype's journal as a corpus, preserving chunk order, text, vectors and batch boundaries (the parity fixture). | Proposed |
| ING-14 | Report per-document and per-submission progress. | Proposed |

### 3.1 Chunking profiles

| Profile type | Parameters | Behaviour | Source |
|---|---|---|---|
| `recursive_char` | `chunk_size` (characters), `chunk_overlap`, `separators` (tried in order; the splitter's default `["\n\n", "\n", " ", ""]`) | recursive character splitting; one section per document | [Existing] `corpus/wikipedia.py`, `chunk`: 1,024 / 128 |
| `adaptive_parent_child` | `l_embed`, `l_extractor`, `llm_budget`, `k_ctx`, `l_min`, `l_base`, `parent_max_tokens`, `tokenizer` | see below | [Intended] proposal §6 |

`adaptive_parent_child`, as the proposal defines it:

1. Upper bound: `l_max = min(0.9 · l_embed, 0.9 · l_extractor, floor(llm_budget / k_ctx))`, where `l_embed` and
   `l_extractor` are the token windows of the embedding and extraction models, `llm_budget` the input-token budget of a
   summary or answer, and `k_ctx` the number of chunks placed in one prompt.
2. Target length of a span `s`: `l_target(s) = clip(l_base · ρ_mean / ρ(s), l_min, l_max)`, where `ρ(s)` is the local
   information density (the share of distinct content words, numbers, abbreviations and capitalised names) and
   `ρ_mean` its corpus mean. Dense text closes a chunk earlier. [Proposed] `ρ_mean` is a constant of the profile,
   estimated once on a sample and frozen: a running corpus mean would make a document's chunks depend on the
   documents registered before it, which breaks ING-6 (the same defect as running-mean centring, section 3.2).
3. Chunk boundaries respect block boundaries (headings, paragraphs, lists, tables).
4. Overlap is zero. The single exception is one sentence when a forced split falls inside a paragraph.
5. Each chunk has a parent section (bounded by `parent_max_tokens`) stored once; generation contexts may use the
   parent, retrieval and the graph use the child.

The values the proposal mentions (`l_min` 120–150 tokens; `l_max` at most 450 tokens for the multilingual extractor and
512–600 for the English one; parents of 1,500–2,000 tokens) are the proposal's starting points, not validated
settings. They go into the first `adaptive_parent_child` profile and are tuned in Stage 5.

[Proposed, PL-97] The service registers its chunking profiles at start, with its embedding profiles (section 3.2).

[Proposed, PL-112] When the bound extractor profile states `max_chunk_chars` (L3.6), a `recursive_char` chunk must
fit it: 960 for the multilingual candidate on the probe's texts (L3.1a, [03 §3.1](03-entity-ssd.md#31-extractor-profile));
denser text can still pass the window and is counted as truncated. On the probe's
mixed texts of three languages, 960 / 128 with `parity`'s separators kept the map's topics within 0.05 of 1,024 / 128
by the report's rule, under the default profiles, and made 7 % more chunks. It becomes the demonstration's chunking
profile if the candidate model is adopted ([report](../../reports/demo-l3-probes.md), «Grouping and chunk size»).
[Proposed, PL-118] The model was adopted (PL-117), so `live.json` (section 3.2) holds that profile as `multilingual`,
which the model stack binds with the extractor of the same name; the binding of profiles to a corpus refuses a
chunking profile longer than the bound extractor profile's `max_chunk_chars`
([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).

### 3.2 Embedding profile

| Parameter | Meaning |
|---|---|
| `route` | the gateway route key for embeddings |
| `expected_model` | the `provider/model` label the route must report |
| `dimensions` | vector dimension |
| `normalise` | unit length (always true) |
| `query_prefix`, `passage_prefix` | the text the model expects before a question and before a passage, empty when left out; the gateway applies them, and the start-up check compares them with the route ([08 §8](08-llm-gateway-ssd.md#8-integration-requirements)) |
| `centring` | `none`, or `running_mean` for the journal import only |
| `storage` | full or half precision |

[Existing] The prototype centres vectors on a running global mean before normalising
(`v2_orchestrator/storage.py`, `update_global_mean`): each batch is centred on the mean of the batches before it, so
the same text embeds differently depending on when it arrived. The evaluation suites use uncentred vectors
(`evalkit/embedder.py`). [Proposed, pending O-2] New profiles use `centring = none`. The recommended profile is the
suites' own: Qwen3-Embedding-0.6B, 1,024 dimensions, `query_prefix` = `"Instruct: Given a web search query, retrieve
relevant passages that answer the query
Query:"`, no `passage_prefix` (lac: `eval_singlehop/config.yaml`; model
revision in [01 §16](../01-target-architecture.md#16-open-questions), O-2).

[Proposed, PL-64] O-2 is decided for M-demo's live corpus, the articles uploaded through the edge and embedded live:
it binds the Qwen3 profile above, 1,024 dimensions, without centring, the profile of the Stage 4 gate's live run. The
parity profile centres vectors on a running mean and cannot embed live. The ingestion worker embeds through the
gateway's route to the stack's embeddings server
([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)); until PL-96 that server ran on
the host. The live corpus also binds its
own growth profile, `qwen3`, fitted to these vectors
([04 §3.1](04-graph-ssd.md#31-growth-profile)), since the parity growth profile's cosine-scale values belong to the
centred 384-dimension vectors. O-2 stays open for production.

[Proposed, PL-97] **The service's profile sets.** Ingestion registers its profile sets at start, before its listener
answers, as every other service does: `profiles.json` (the parity chunking and embedding profiles) and `live.json`
beside it, which holds two embedding profiles ([Proposed, PL-118] and the `multilingual` chunking profile, section 3.1).
`live` is the stub's route without centring, the profile a corpus of the stub stack binds; `qwen3` is the Qwen3 profile
above, the model the stack serves under its model override. O-2 is thereby decided for a new corpus of this deployment:
Qwen3-Embedding-0.6B, 1,024 dimensions, no centring. A profile's id is its kind, its name and a hash of its content,
none of which changes, so the ids are those the M-demo live corpus bound. A deployment names which of them a new
corpus binds
([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin));
the retrieval gate's corpus keeps its own profiles with its tool.

[Proposed, PL-109] `live.json` holds a third embedding profile, `gemini`: gemini-embedding-001 on Vertex AI through
the gateway's `embedding_gemini` route, 768 dimensions (the model's 3,072 cut by the provider), unit length, since the
cut vector is not, no prefixes, since the route sends the input type as the model's task type
([08 §3.1](08-llm-gateway-ssd.md#31-route-configuration)), and no centring. [Proposed, PL-132] The model stack binds
it to a new corpus only where `IG_EMBEDDER` names `gemini`, and `qwen3` by default
([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)); `qwen3` stays registered, and
under `gemini` served for the corpora bound to it. A corpus bound to `gemini` sends its passages and
its questions to Google Cloud. It binds its own growth profile, also `gemini`, fitted to these vectors
([04 §3.1](04-graph-ssd.md#31-growth-profile)).

### 3.3 Windows profile

[Proposed, PL-202] A passage's vector is of all its sentences, so one that tells of something else than the rest is lost
in it. A corpus that binds a profile of the kind `windows` is searched by the vectors of short runs of each passage's
sentences too ([07 §7.3](07-navigation-ssd.md#73-search)).

| Parameter | Meaning |
|---|---|
| `sentences`, `step` | how many sentences a window holds, and how many the next one begins after |
| `least`, `most` | in characters: a piece shorter than `least` takes up what follows, one longer than `most` is cut at a space |

`live.json` holds one, `sentence`: a window is one sentence of 40 characters and more. It was chosen of five units, six
ways of joining the scores and two lengths of the vectors ([report](../../reports/narrow-subjects.md)). A window is
embedded as a passage is, under the corpus's `embedding` profile, whole and without centring; a corpus whose profile
centres is refused. The kind is optional, in no deployment's defaults, and bindable at any time, a sealed corpus
included, since nothing is derived from the windows
([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Document processing is independent per document version; `ingestion-worker` scales horizontally. Embedding throughput is bounded by the model endpoint, not by this service. |
| Reliability | Every step is idempotent on natural keys. A document version is processed at-least-once and stored exactly once. A failed document does not block others or the sealing of a batch. |
| Performance | No target is set. To measure: documents and chunks per minute per worker by media type; embedding requests per second and texts per request; index build and insert cost per batch. |
| Security | Uploads are size-limited and restricted to an allow-list of media types; file names are never used as paths; document text does not appear in logs, metrics or error messages. |
| Observability | Metrics: documents by state; stage durations; chunks per document; embedding call latency and failures; open-batch size and age; sealed batches. Every log line carries `corpus_id`, `document_id`, `job_id`, `correlation_id`. |
| Maintainability | Parsers and chunkers are plug-ins selected by media type and profile type. A new parser changes no contract. |

---

## 5. Data model and persistence

| Table | Key | Main columns |
|---|---|---|
| `documents` | `document_id`; unique (`corpus_id`, `external_id`) | `title`, `source_uri`, `media_type`, `metadata` (jsonb), `current_version`, `duplicate_of`, `submission_id`, `registered_at` |
| `document_versions` | (`document_id`, `document_version`) | `content_hash`, `byte_size`, `state`, `stage`, `error` (jsonb), `chunking_profile`, `embedding_profile`, `registered_seq`, `ready_at`, `sealed_batch_seq`, `retired_batch_seq` |
| `sections` | `section_id`; unique (`document_id`, `document_version`, `chunking_profile`, `section_ordinal`) | `heading_path` (text[]), `text`, `token_count`, `char_start`, `char_end` |
| `chunks` | (`corpus_id`, `chunk_id`); unique (`corpus_id`, `document_id`, `document_version`, `chunking_profile`, `ordinal`) | `corpus_id`, `section_id`, `text`, `text_hash`, `lang`, `token_count`, `char_start`, `char_end`, `batch_seq`, `retired_batch_seq`; generated: `lexemes`, `lexical_length` (Stage 4) |
| `chunk_vectors` | (`corpus_id`, `chunk_id`, `embedding_profile`) | `vector` |
| `chunk_windows` | [Proposed, PL-202] (`corpus_id`, `windows_profile`, `chunk_id`, `ordinal`) | `char_start`, `char_end` in the chunk's text; `vector`, unit length in half precision, kept in the row and not beside it, as the ids are, for a scan reads them all |
| `batches` | `batch_id`; unique (`corpus_id`, `batch_seq`) | `state` (`open`, `sealed`), `sealed_at`, `chunks_added`, `chunks_retired`, `documents` |
| `batch_chunks` | (`corpus_id`, `batch_seq`, `chunk_id`) | `op` (`add`, `retire`), `position` (for `add`: 0-based, deterministic) |
| `submissions` | `submission_id` | `corpus_id`, `label`, `declared_documents`, `created_at`; [Proposed, PL-99] `job_id`, the load job of a submission that `submissions:load` opened, null otherwise |
| `submission_titles` | [Proposed, PL-99] (`submission_id`, `ordinal`) | a load's rows, a document each: `title` as requested; [Proposed, PL-190] `external_id`, where the load's source declares its documents, by which the job finds one there (null for an article's title: the source gives its id only with the article); `document_id`, the document registered for it, whatever title the source returned it under, or `skipped`, why it holds none; written by the load job (section 7.7) |
| `failures` | (`document_id`, `document_version`, `stage`, `attempt`) | `error` (jsonb), `occurred_at` |

A document's state is its current version's: no column of `documents` copies it, and its readers join the current version (IM-36).

A chunk is current once sealed and until retired (`batch_seq IS NOT NULL AND retired_batch_seq IS NULL`): a chunk
never sealed, of a version deleted, superseded or failed before its seal, is never searched (IM-23).

[Proposed, PL-149] Two keys of a document's `metadata` have a meaning to readers, and a loader that knows them writes
them: `date`, the day the document gives for itself or, failing that, its file's, as `YYYY-MM-DD`; and `kind`, one short
word of the loader's choosing for what sort of document it is, of 1 to 32 characters. Ingestion checks neither: a value
of another form is none to the operations that read it ([07 §7.5](07-navigation-ssd.md#75-the-scope)). [Proposed,
PL-189] The corpus loader writes them from a file of records (section 6.5). They stand on the document and not on its version, so a registration changes them at once, before the batch
that seals its chunks.

A `token_count` counts with the chunking profile's `tokenizer`; under a profile without one, such as
`recursive_char`, it is null.

Indexes: a lexical index on `chunks.text` (section 6.4) and a vector index on `chunk_vectors.vector`, both restricted to the
current chunks of a corpus; B-tree indexes on `chunks.text_hash`, (`corpus_id`, `batch_seq`), and on
`document_versions.content_hash` for the duplicate lookup of ING-2. [Proposed] The lexical index is a generated
`tsvector` column on `chunks` (`lexemes`), computed from `text` under the text search configuration `simple`, with a
GIN index on it; the search function restricts it to current chunks (Stage 4; PL-30). A second generated column
(`lexical_length`) counts the chunk's word occurrences under that configuration, its length for BM25 (PL-43). The vector
index is one per corpus and embedding profile: a partial expression index that casts to the profile's dimension. The
column has no dimension, and one index over a partition that several corpora share would refuse rows of another
dimension and starve a filtered search ([Stage 0 extension spike](../../reports/stage0-extension-spike.md)).
[Proposed] Creating that index for a corpus is run-time DDL, which arrives with Stage 5's per-corpus partitions; until
then dense search is the exact scan, which also keeps an approximate index out of the Stage 4 retrieval gate (PL-30).

`chunks`, `chunk_vectors` and `chunk_windows` grow with the corpus and are list-partitioned by `corpus_id`, so their
keys include it; until Stage 5 each has one default partition ([11 §5.1](../infrastructure/11-deployment-operations-ssd.md#51-postgresql)).

**Identifiers.** `chunk_id` and `section_id` come from sequences; the unique natural keys make their creation
idempotent ([10 §2](../infrastructure/10-contracts-and-data-models.md#2-core-identifiers)).

**Relationships.** document 1—n version 1—n section 1—n chunk 1—n vector (one per embedding profile); batch n—n chunk
through `batch_chunks`.

**Lifecycle.** Rows are never deleted by normal operation, but those of `chunk_windows` (section 7.8). Retired chunks
keep their text and vectors until a retention job removes them (open: section 12, I-6). Source files in the blob store
are kept for as long as the document is not `deleted`; they are the input of a `rebuild_corpus` campaign.

**Position of added chunks in a batch.** `position` orders by (`registered_seq` of the document version, `ordinal`).
The latent growth depends on the order of rows within a batch (K5), so the order is part of the contract.

**Provenance and versioning.** Every section, chunk and vector names the profile that produced it. A chunk's
`char_start` and `char_end` locate it in the normalised text of its version.

---

## 6. Interfaces and contracts

### 6.1 HTTP API (`ingestion-api`)

Conventions: [10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions). Roles: `curator` for
writes, `reader` for reads.

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/corpora/{corpus_id}/documents` | JSON `{external_id, title, source_uri, content_hash, media_type?, metadata?, submission_id?}` or multipart with the same fields (without `source_uri` and `content_hash`) and a `file` part | `202` `{document_id, document_version, state}`; `200` with the same body when the same content is already registered |
| `GET /v1/corpora/{corpus_id}/documents/{document_id}` | — | document with its versions, states, `stage`, last error, chunk count, `sealed_batch_seq` |
| `GET /v1/corpora/{corpus_id}/documents` | `state?`, `submission_id?`, `cursor?`, `limit?` | page of documents |
| `DELETE /v1/corpora/{corpus_id}/documents/{document_id}` | — | `202`, also when repeated; chunks are retired in the next batch (section 7.4) |
| `POST /v1/corpora/{corpus_id}/documents/{document_id}:retry` | — | `202`; the current version returns to `registered` and its dead or cancelled job is retried (`pipeline.retry_document_job`, same job and key) |
| `POST /v1/corpora/{corpus_id}/submissions` | `{label, declared_documents?}` | `201` `{submission_id}` |
| `GET /v1/corpora/{corpus_id}/submissions/{submission_id}` | — | counts of documents by state |
| `POST /v1/corpora/{corpus_id}/submissions:load` | [Proposed, PL-99] `{label, titles}` (role `operator`): 1 to 1,000 titles, each as a document's title; [Proposed, PL-190] or `{label, demonstration}`, the name of one that the deployment has, never both | `202` `{submission_id, job_id}`: a submission that declares each document, its rows, and its load job (section 7.7); `conflict`, naming the job, while a load of the corpus is queued or running, and when the corpus binds no `chunking` or no `embedding` profile; `not_found` for a demonstration the deployment does not have, and `conflict`, with the reason, for one that cannot be loaded |
| `GET /v1/demonstrations` | [Proposed, PL-190] — (role `reader`) | the demonstrations of the deployment, by name (section 7.7): each with its card, or with the reason why it cannot be loaded |
| `GET /v1/corpora/{corpus_id}/submissions` | [Proposed, PL-99] `cursor?`, `limit?` (role `reader`) | page of the corpus's submissions, newest first, each with its documents by state against the number declared and, for a load, its job's state and result |
| `POST /v1/corpora/{corpus_id}/batches:seal` | — | `200` `{batch_id, batch_seq}` or `204` when there is nothing to seal (role `operator`) |
| `GET /v1/corpora/{corpus_id}/batches` | `cursor?`, `limit?` | page of batches |

Validation: `external_id` 1–256 characters; `title` up to 1,000; `media_type` in the allow-list; exactly one of
`source_uri` and `file`; upload size within the configured limit; `metadata` a JSON object within a size limit.

`content_hash`. For an upload the API computes it from the bytes. For `source_uri` the caller supplies it (hex
SHA-256 of the source bytes), because the API does not read the source synchronously and ING-1 to ING-3 are decided
at registration. The fetch step verifies it; a mismatch fails the version as not retryable.

Errors: `invalid_request`, `payload_too_large`, `unsupported_media_type`, `not_found`, `conflict` (retry of a document
whose current version has no dead or cancelled job to retry; deletion of a document whose current version is a
`duplicate`; idempotency key reused with another body).

[Proposed] Settled with the first implementation (IM-27):

- ING-2 decides a new `external_id` and ING-3 a known one: the next version of a known document is processed even when
  its content is that of another document. A duplicate points at the first document of the corpus, by registration
  time, whose current version has the content and is `registered`, `processing` or `ready`; it gets no job. The API
  names the one that is so when it is asked, or, while there is none, the one of the registration. The answer
  is `202` with state `duplicate`. A duplicate's content again changes nothing while such a document exists, and
  is its next version, processed, once none does.
- A registration's title, media type, metadata and submission replace the document's when it creates a version; the
  same content again changes nothing (`200`).
- A corpus without a bound `chunking` and `embedding` profile refuses registration with `conflict`. A `submission_id`
  of another corpus, or of none, is `invalid_request`.
- `metadata` is a JSON object of at most 16 KiB, as PostgreSQL's `jsonb` accepts it. The media type is the
  `media_type` field, or else the file part's content type, without its parameters. A field with a NUL character, or
  an empty title, is `invalid_request`; so is a submission whose label holds one or whose `declared_documents` is
  above 2,147,483,647. A body longer than `IG_INGESTION_MAX_UPLOAD_BYTES` and 64 KiB for the other fields, or one
  without a length, is `payload_too_large` before it is read. An empty file is `invalid_request` (IM-35); a file of
  white space only is a document without text, `ready` with no chunks (section 7.2).
- An upload is written to the blob store as `<content_hash>` in the transaction that registers its version, through
  a temporary file and a rename. A registration that fails after the write leaves an unreferenced file under its
  content hash, which a later upload of that content overwrites. Until an object store is needed the blob store is a
  directory, `IG_BLOB_STORE_URL` a `file://` URL.
- A retry needs the current version `registered`, `processing` or `failed` and its job `dead` or `cancelled`: an
  operator may cancel a document's job (09 §3.2), whose key then refuses a new one. A job that is neither, or is
  claimed while the retry runs, is `conflict`. A retry locks the document first and answers for the current version
  it finds then.
- `batches:seal` takes an `Idempotency-Key` like every `POST` that starts work (10 §9): the seal runs in the request's
  transaction, which records the key, and cuts at `seal.max_chunks` like every seal (section 7.3), so one call seals
  one batch. Its sealed event carries the request's correlation id as `correlation_id` and `causation_id`.
- `DELETE` (Stage 4) follows section 7.4: a repeat answers `202` again and changes nothing, and a document whose
  current version is a `duplicate`, which has no chunk and no job, is `conflict` (PL-35).

### 6.2 Consumed APIs

| API | Use | Failure handling |
|---|---|---|
| `llm-gateway` `POST /v1/embeddings` with `input_type = passage` ([08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)) | embed chunk texts in request batches of at most `IG_INGESTION_EMBED_REQUEST_TEXTS` texts and the route's `max_batch` | `retryable` errors: retry inside the job within its deadline, then fail the job for a queue retry; any other error, and vectors of another dimension (`profile_mismatch`): fail without retry. [Proposed, PL-96] After the deadline, `dependency_unavailable` (the gateway or the route's backend cannot be reached) is no queue retry: the job is released with its attempt unspent (`release_job`; section 7.2); only a time-out, a failure the backend answers or an answer of another shape fails it for a queue retry |
| `llm-gateway` `GET /v1/routes` | start-up and per-job check of the route against the profile: model label, dimension, normalisation, prefixes. [Proposed] The route's `model` is compared, not an embeddings response's, which names the provider's model and may be more precise | not ready until it succeeds; a job whose route differs fails at `embed` with `profile_mismatch`, not retryable |
| blob store | read source files; write uploads | retryable; a source missing from it is `not_found`, not retryable |

### 6.3 Jobs and events

| Direction | Name | Notes |
|---|---|---|
| consumes job | `ingestion.process_document` | input: `document_id`, `document_version`, `chunking_profile`, `embedding_profile`; the job's `profile_id` is the chunking profile (an embedding profile change is a new corpus, [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) |
| consumes job | `ingestion.copy_documents` | `rebuild_corpus` campaign; scope: the new corpus; input `{from_corpus_id}`; registers the current version of every document of the old corpus that is not `deleted`, from its stored source file, as at `POST documents`, and enqueues its `ingestion.process_document`; resumable by the natural key (`corpus_id`, `external_id`) |
| consumes job | `ingestion.load_articles` | [Proposed, PL-99] `submissions:load`; scope: the corpus, id the `submission_id`; input `{submission_id}`, [Proposed, PL-190] with the `demonstration` that the load names; result `{documents, skipped, batches}`; [Proposed, PL-107] completion event `ingestion.load.completed.v1` (section 7.7) |
| emits | `ingestion.document.ready.v1` | on completion of `ingestion.process_document` |
| emits | `ingestion.document.failed.v1` | on a final failure of `ingestion.process_document` (section 7.2) |
| emits | `ingestion.batch.sealed.v1` | by the sealing step (section 7.3) |
| emits | `ingestion.load.completed.v1` | [Proposed, PL-107] on completion of `ingestion.load_articles`, its result as payload (section 7.7) |

### 6.4 Read contracts

`ingestion_api.documents_v1`, `chunks_v1`, `sections_v1`, `chunk_vectors_v1`, `chunk_windows_v1`, `batches_v1`, `batch_chunks_v1`
(columns in [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts); `batch_chunks_v1` also
exposes `position`), and four functions:

| Function | Semantics |
|---|---|
| `lexical_search_v1(corpus_id, query, k)` | the `k` best current chunks by the lexical index's score; returns `chunk_id`, `score`. Until Stage 4 it raises `feature_not_supported` (12 Stage 1). [Proposed] The query is an OR of the question's words under the index's configuration `simple` (section 5; PL-30). Its score is BM25 computed in SQL (O-3, decided 2026-12-07: PL-42), as the evaluation kit scores: k1 1.5, b 0.75, the IDF ln(1 + (N − df + 0.5) / (df + 0.5)), and a word counted as often as the question holds it; ties fall by `chunk_id`. The Stage 4 lexical spike found that the built-in cover-density rank `ts_rank_cd` costs the bridge query recall beyond the owner's rule at every normalisation ([report](../../reports/stage4-lexical-spike.md)). No table is kept (PL-43): the chunks the query matches are every current chunk that holds a word of the question, so the document frequencies are counted on them, and N and the mean `lexical_length` on the corpus's current chunks, on each call. The statement is planned on each call with the question's words and is not compiled (JIT). The function reads the table with its owner's rights and only its callers of [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) may call it. On the development questions, BM25 on the configuration's lexemes keeps `bridge` within the owner's rule at every list size, within 0.002 of recall@5 of BM25 on the kit's `\w+` tokens ([report](../../reports/stage4-lexical-spike.md)). The spike selected a score of 0 for chunks outside the candidate list ([07 §7.3](07-navigation-ssd.md#73-search)), so no keyed score function is added. The tokenisation is that of the index; callers that need exact phrase matches verify them on the text. |
| `lexical_match_v1(corpus_id, words)` | [Proposed, PL-149] the current chunks whose text holds a word that begins with one of `words`, or a designation written as one of them; returns `chunk_id`, without a score or an order. Each item comes as a plain string and is split by the index's configuration. An item of several lexemes, a designation such as `AB-14.02/C`, is matched as it stands in the index: its lexemes at their distances, and those that end it by their beginning, so that `AB-14` meets `AB-14.02/C` and `AB-14/C` and not `AB-15`. A compound of letters is indexed whole and in its parts, so both the whole and the last part end it. A longer designation may be split in another way: a lexeme that begins with the whole item meets it too (`AB-14C`), and so does its last number without its sign before a point (`AB-14.02.03`; `AB 14.5` with it). A mark the index does not keep, such as an apostrophe, is not told from a space. An item without a lexeme matches nothing. The function is planned on each call and has its owner's rights, as `lexical_search_v1` |
| `dense_search_v1(corpus_id, vector, k)` | the `k` nearest current chunks by cosine under the corpus's active `embedding` profile; returns `chunk_id`, `cosine`. The index may be approximate. Where the approximate index also holds rows the query filters out (retired chunks), the query uses the extension's iterative scan, re-sorting its rows if the scan's order is relaxed; without it the search can return fewer than `k` rows. The scan stops at the extension's tuple limit ([Stage 0 extension spike](../../reports/stage0-extension-spike.md)). [Proposed] Until Stage 5 creates the per-corpus vector index (section 5), it is the exact scan (PL-30). |
| `window_search_v1(corpus_id, vector, k)` | [Proposed, PL-202] the `k` current chunks whose best window is the nearest to `vector`, of unit length, under the corpus's bound `windows` profile; returns `chunk_id`, `cosine`, and the window's `char_start` and `char_end` in the chunk's text; no row for a corpus that binds none. It is the exact scan: over 217,668 windows 95 of 100 calls end within the second with eight at once ([report](../../reports/narrow-subjects.md)). An index changes its body and not its signature |

### 6.5 Corpus loader (tool)

[Proposed] A command-line tool, not a service, for development and acceptance corpora:
`IG_API_TOKEN=<token> python -m ig_ingestion.loader <API URL> <corpus_id>`, through the edge proxy, with one of three
sources (IM-30, [Proposed, PL-189] the first of them). A source is a function that gives **records**: a document to
register (`external_id`, title, content, media type and, when it has any, `metadata`), or the retirement of one by its
`external_id`. The first two give the same records on every run; the third is live, since it needs the network and
gives the source's text of that day.

- `--jsonl`: a UTF-8 file of JSON lines, one record each, blank lines skipped. A document is `external_id`, `title`,
  optionally `metadata`, and either its `text`, a `text/plain` upload, or the `path` of its `.txt` or `.md` file,
  relative to the folder of the file of records and, links followed, inside it. A retirement is
  `{"op": "retire", "external_id": …}`. A line of another form, an unknown field or a second document of one
  `external_id` ends the load with the line's number, and without the values it holds.
- `--directory`: the directory's `.txt` and `.md` files at any depth, the suffix in any case, as `text/plain` and
  `text/markdown` uploads; `external_id` is the file's path below the directory, the title its name without the
  suffix.
- `--titles`: a UTF-8 file of article titles, one a line (blank lines skipped), each fetched with the prototype's
  fetch (lac: `corpus/wikipedia.py`, `fetch`): the article's plain text from the source's MediaWiki API, redirects
  followed and a disambiguation page refused; a pause of 1.5 seconds before every request but the first, doubled at
  each retry; three tries; a user agent, which the operator sets to name a contact. A title that fails every try is
  reported with its last failure and skipped. Each article is a `text/plain` upload whose `external_id` and title
  are the article's title as the source gives it.

Every document is registered through `POST /v1/corpora/{corpus_id}/documents` under one new submission. The loader
then reads the documents its registrations answered for, those an earlier run registered included, until none of
them is `registered` or `processing`. It calls `batches:seal` until it answers `204`, and reports those documents by
state and the batches it sealed itself; [Proposed, PL-105] the full batches were sealed as its documents finished
(section 7.3).

[Proposed, PL-189] The retirements of a source, wherever they stand in it, come after that: the documents they name are
found in the corpus's list and deleted, and the corpus is sealed until `204` once more, so they are a batch of their
own; a run that stopped among them, or before their seal, is finished by the next. They are reported as `deleted`. One
already deleted, or a duplicate, which has no chunk (section 7.4), needs nothing. One the corpus never held, and the
source does not give, ends the load before any is deleted. Each document of the source that stays and is a duplicate is
registered again after the deletions, so that one whose original went, as when a source gives a text a new `external_id`
and retires the old, holds the text itself. Where the source does not give a duplicate of a document that goes, the
load ends before any is deleted, since its text would be lost. Loaded again, a source does not bring back a document
that it retires: its content is a repeat, and the document stays deleted.

An error of the API ends it, with the document's `external_id` when it refuses a registration. It holds no state: run
again on an unchanged source, it registers nothing new (ING-1) and finishes what a stopped run left. The exception is a
duplicate whose original failed: the next run registers it as a version of its own (IM-27). It calls the API through the
edge proxy with the proxy's token of a role that registers and seals, read from `IG_API_TOKEN`, and sends no identity
header (PL-47). [Proposed, PL-189] Another format of document, or another source, is one more function that gives
records, not a loader of its own; the tools that load a corpus from the host register through this one.

[Proposed, PL-99] The loader's functions also run inside the service, as the load job (section 7.7); its wait on
`429` and the source's address and user agent hold for the command line too.

---

## 7. Processing logic and state transitions

### 7.1 Document version states

```mermaid
stateDiagram-v2
    [*] --> registered: POST documents
    registered --> duplicate: content hash already current in corpus
    registered --> processing: job claimed
    processing --> ready: all chunks stored and embedded
    processing --> failed: job dead (error not retryable, or last attempt)
    registered --> failed: job dead before its first step
    failed --> registered: retry
    failed --> processing: an operator retries the job (09 §3.2)
    processing --> registered: retry (job dead or cancelled)
    ready --> superseded: a newer version became ready
    registered --> superseded: a later version is current when its job finds it
    processing --> superseded: a later version is current when its job finds it
    failed --> superseded: a later version is current when its job finds it
    ready --> deleted: DELETE
    registered --> deleted: DELETE (job cancelled)
    processing --> deleted: DELETE (job cancelled)
    failed --> deleted: DELETE (dead job cancelled)
    superseded --> [*]
    duplicate --> [*]
    deleted --> [*]
```

While `processing`, the `stage` column moves through `fetch` → `parse` → `chunk` → `embed`. [Proposed] A `duplicate`
has no transition to `deleted`, and a repeated `DELETE` leaves a `deleted` version as it is (section 7.4; PL-35).

### 7.2 `ingestion.process_document`

| Step | Precondition | Action | Postcondition | Idempotency |
|---|---|---|---|---|
| fetch | version `registered`, `processing` or `failed`, and current | read the source; verify `content_hash` | bytes available | read-only |
| parse | bytes available | parse to normalised blocks; extract title and metadata | normalised text, kept as the section's text by the chunk step | none: recomputed from the bytes |
| chunk | normalised text | apply the chunking profile; insert sections and chunks | all chunks of the version exist | natural keys; `ON CONFLICT DO NOTHING` |
| embed | chunks exist; the gateway's route reports the embedding profile (ING-9) | for chunks without a vector under the profile: call the gateway in batches; insert vectors | every chunk has a vector | key (`chunk_id`, `embedding_profile`) |
| finish | every chunk has a vector | set `ready`; supersede the previous version; complete the job with `ingestion.document.ready.v1` | version `ready` | state check |

A version with zero chunks (an empty document) becomes `ready` with `chunk_count = 0`.

Each step sets the version `processing` at its `stage` before it runs. Every step but finish commits its own
writes; finish writes in the transaction that completes the job, which refuses a stale lease (09 §3.1). A transaction
that writes a document or a version locks the document's row first, as the API's retry does. [Proposed] A version that
is not, or no longer, its document's current version is set `superseded` unprocessed wherever its job finds it (when
the job starts, before a step, at finish), and the job completes without an event: the version can never be current
again. The worker embeds only under a profile with `centring = none` and full-precision `storage`; any other is
`profile_mismatch`, not retryable. Plain text and Markdown are parsed alike, as UTF-8 text without a byte-order mark,
line breaks as `\n`, until ING-4's blocks arrive with Stage 5; text with a NUL character is `content_rejected`.

**Failure.** [Proposed] The worker never sets `failed` itself: it fails the job (`fail_job` retries it or lets it die),
and a sweep run by the worker after each attempt to claim a job sets `failed`, with the version's `stage` (`fetch` if
none) and the job's `error`, every version still `registered` or `processing` whose job is `dead` in
`pipeline_api.jobs_v1`, and appends `ingestion.document.failed.v1`, in one transaction a version. A dead job is the
one sign of a final failure, whatever the cause (not retryable, last attempt, lease lost), so an attempt that an
operator cancelled cannot fail a version that a retry has queued again (IM-28).

**The route away.** [Proposed, PL-96] An embed step whose gateway call fails, once its deadline has passed, because
the gateway or the route's backend cannot be reached (`dependency_unavailable`: from the gateway's client when the
gateway is away, and from the gateway when it cannot connect to the backend, [08 §7](08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions))
gives the job back to the queue with its attempt unspent, as a job released at shutdown is, and clears the worker's
readiness (section 9): no worker claims again until the gateway serves the route. Only such an absence is treated so.
A time-out, a failure the backend answers and an answer of another shape may come from the input itself and spend an
attempt as before, so one document cannot hold the worker in a loop. A restart of the embeddings server in the middle
of a load therefore loses no document. Not bounded yet: a document whose own request brings the embeddings server
down is given back each time the server's restart outlasts the step's deadline; a cap on a job's releases comes
once that is seen.

**Earlier content again.** Content equal to the current version is a no-op (`200`). Content equal to an older,
superseded version gets a new version number; chunk texts and mentions are reused by `text_hash`.

### 7.3 Sealing

[Proposed, PL-105] Sealing is evaluated by the worker when a version becomes `ready` or `failed`, and by
`batches:seal`. It runs under a per-corpus transaction lock. Before it reads the versions it locks, in document order, every document
of the corpus with a `ready` version not sealed yet, as every transaction that writes a version locks its document
first (section 7.2), and it adds versions of those documents only: a finish that supersedes one of them commits
before the seal reads it, or waits for the seal (IM-29).

A batch is sealed when at least one change is pending and one of these holds: the pending added chunks reach
`seal.max_chunks`; [Proposed, PL-105] the load that registered the finished document has ended; an operator or a
client calls `batches:seal`. No timer runs, and a submission without titles is sealed by its client or an operator.

[Proposed, PL-105] **Automatic sealing.** The worker evaluates the predicate in the transaction that sets a version
`ready` (section 7.2), and in the sweep that sets one `failed`. A version superseded unprocessed changes nothing the
predicate reads: it adds no chunk and is not its document's current version. That transaction takes the corpus's seal
lock before it locks the document's row, and reads the pending chunks and the submission only then: a concurrent seal
cannot wait for the document while it holds the lock, and of two last documents finishing at once the second sees the
first finished. It seals one batch after another while the pending added chunks reach `seal.max_chunks`; then, if the
finished version belongs to a load that has ended, it seals the rest. A load has ended when none of its documents is
`registered` or `processing` and every title (`submission_titles`, section 5) holds a document or the reason it has
none. A submission without titles has no end the worker can see: an unchanged file answers `200` and stays in its
earlier submission, a new version moves its document into the newer one, a refused registration adds no document, and a
cancelled job leaves its version unfinished, so a declared count may never be reached. Its client seals the rest once
the documents it registered are no longer `registered` or `processing`, as the loader does, and an operator may seal at
any time. Each batch so sealed carries the correlation id of the document job whose finish sealed it, so the batches
that a load's documents seal are the load's (section 7.7). A deletion seals nothing by itself; the next seal retires the
chunks. The loader still seals what is left at its end (section 6.5): the rest of a load whose last title was skipped
after its last document finished, or whose last document finished before the loader recorded it under its title, which
it does once the registration has committed.

The sealing transaction:

1. takes the next `batch_seq`;
2. adds the chunks of versions that became `ready` since the previous seal, in `position` order, cutting at
   `seal.max_chunks` on a document boundary; a version above the cap is sealed alone. A version of a `deleted`
   document is never added, nor one older than a sealed version of its document: its chunks stay unsealed and are
   never current;
3. adds as `retire` the current chunks of versions that became `superseded`, and of every version that is `deleted`
   or older than a `deleted` version of its document, also when the document has a newer version since (PL-46). A
   supersession is sealed whole: the additions of the new version and the retirements of the old one are in the same
   batch;
4. stamps `batch_seq` on added chunks and `retired_batch_seq` on retired ones;
5. publishes `ingestion.batch.sealed.v1`, whose `documents` counts the versions the batch adds (IM-23).

A version without chunks (a file of white space only, section 6.1) is added like any other and counted in
`documents`. A batch may therefore add and retire no chunk; the latent growth applies it as it applies a batch of
retirements only (IM-35).

`seal.max_chunks` is this service's deployment configuration. Batch size matters to the
latent growth: the engine mints concepts from the orphans of one batch, and its dictionary sweep is sized for a range
of batch sizes ([04 §7.2](04-graph-ssd.md#72-latent-growth)). Batch boundaries are recorded with the batch, so a
regrow replays them as they were sealed; no other service's profile is read here. [Proposed] `dev` and `ci` start
with `seal.max_chunks = 400`, the size of the prototype's batches (3,115 chunks in eight batches on the reference
corpus; lac: `docs/v4-entity-bridges/health-markers.md`), a size never calibrated: [Proposed, PL-119] the
multilingual experiments measure 400 to 4,000 with a concept cap that grows with it
([plan](../../plans/multilingual-topology-experiments.md)), and [Proposed, PL-121] the model stack seals 1,000, the
size its multilingual growth profiles are fitted at
([04 §3.3](04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model), step 3c); [Proposed, PL-105] the
end of a load, the client of a submission without titles or an operator seals the rest.

### 7.4 Deletion

`DELETE` sets the document's current version `deleted`, so the document reads as `deleted` (section 5); its current
chunks are retired by the next seal. A version not yet `ready` is set `deleted` too, and its job is cancelled. Text and
vectors remain until retention removes them.

[Proposed] Settled for the first implementation (Stage 4; PL-35):

- Under the document's lock, `DELETE` sets `deleted` the document's current version and, when that version is still
  in flight (`registered`, `processing` or `failed`), an older version that is `ready`.
- The job of an in-flight version is cancelled through `pipeline.cancel_document_job`, the caller-scoped twin of
  `pipeline.retry_document_job` ([09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)):
  it sets a `queued`, `running` or `dead` job of type `ingestion.process_document` `cancelled`, as `cancel_job` does,
  in the transaction that sets the version `deleted`.
- A running worker re-checks its version under the document's lock, where it checks for a newer version (section 7.2),
  and stops when it finds it `deleted`. Its completion is refused as on a lost lease, since the job is no longer
  `running`, so the job neither waits for its lease to expire nor runs again.
- A repeated `DELETE` answers `202` again. A document whose current version is a `duplicate` cannot be deleted
  (`conflict`).
- The current chunks of a sealed version retire at the next seal (section 7.3, step 3), also when a new version of
  the document is registered before it; nothing of the in-flight version is ever sealed (step 2). Chunks its job
  wrote before the deletion stay, unsealed, as its text does. A worker's finish makes only a `processing` version
  `ready`, so a deleted one stays `deleted` even if its job's cancel did not take effect (PL-46).

### 7.5 How the states of the brief are distinguished

| Situation | How it is recognised |
|---|---|
| Newly ingested document | version `registered` or `processing` |
| Previously ingested document requiring reprocessing | a new version of an existing `document_id`; or a campaign under a new profile |
| Chunk not yet processed downstream | `batch_seq IS NULL` (not sealed), or `batch_seq` greater than the newest epoch's `through_batch_seq` |
| Chunk already represented in the graph | `batch_seq` at or below the newest epoch's `through_batch_seq`, and `retired_batch_seq IS NULL` |
| Failed or incomplete attempt | version `failed` (with `stage` and `error`); or `pipeline_api.batch_progress_v1` shows a stage of the chunk's batch as `failed` or `dead`; item-level failures are in the owning service's failure table |

### 7.6 Journal import

`python -m ig_ingestion.journal` imports the reference corpus (ING-13) from the text-free fixture: its vectors, its
document and batch boundaries, and the checksums of the journal it was captured from. Alone, the fixture gives each
chunk a placeholder text and each document an opaque name; where `IG_REFERENCE_JOURNAL` names the journal's
directory, whose files must match the checksums, the journal's texts and titles. The journal has no source files, so
an imported version's content is its one section: its chunk texts joined by a blank line, which the chunks locate
themselves in. `content_hash` and `byte_size` are those of that text's UTF-8 bytes, so every stored hash is the hash
of what is stored (10 §2); `token_count` and `lang` are null.

The import writes the store directly: it is not a registration, so ING-1 to ING-3 do not apply and no job runs. A
version is registered `ready` under the service's parity profiles (`profiles.json`: `recursive_char` 1,024 / 128
with the splitter's default separators, and the journal's 384-dimension model on route `embedding_parity` with
`centring = running_mean`), which the corpus must bind. `running_mean` describes the imported vectors only, which
the prototype centred; the ingestion worker refuses to embed under it. A corpus holding another document is refused,
so the journal's text goes into a corpus of its own, never over the placeholders.

Each recorded batch is one transaction that takes the corpus's seal lock first. It checks the corpus (the bound
profiles, no other document, its sealed batches the journal's first ones, chunk count for chunk count), registers the
batch's documents, seals them with no cap, and checks the corpus again. A stopped run therefore leaves nothing pending
for another seal to cut, a batch other than the journal's is never committed, and two runs on one corpus take its
batches in turn. A run skips the batches already sealed, so a second run changes nothing and a stopped one is
completed (IM-25).

### 7.7 A load (`ingestion.load_articles`)

[Proposed, PL-99] A load is a list of documents that the service fetches or reads, registers, processes and seals by
itself, so that a page can start one and a restart neither loses nor repeats it. A request gives article titles or,
[Proposed, PL-190], names a demonstration. The job and its table keep the names they had when titles were all they held.

1. **The request.** `POST /v1/corpora/{corpus_id}/submissions:load` (role `operator`) takes `{label}` with `titles` or a
   `demonstration`. In one transaction, under the corpus's advisory lock that registration takes, it refuses with
   `conflict` when the corpus binds no `chunking` or no `embedding` profile, which every registration needs, and, naming
   the job, when a load of the corpus is queued or running; otherwise it opens a submission declaring as many documents
   as there are titles, or as the demonstration's source declares, stores them as rows of `submission_titles` (section
   5), enqueues `ingestion.load_articles` through `pipeline.enqueue_load_job`
   ([09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)) under
   the corpus's bound `chunking` profile, scoped by the submission, and stores the job's id in the submission. Two
   requests at once start one load. The job's input names the submission and, of a demonstration, its name: the titles
   are data of the service, not of the job (10 §5).
2. **The job.** A second worker thread of the ingestion process runs it, so documents are processed while titles are
   still being fetched. Its handler is the loader (section 6.5), called on the service's own API over the loopback
   with the identity headers of an operator, which the proxy would otherwise set, and with the job's correlation id
   and trace, so that its documents and batches are the load's chain (10 §2); the thread claims only once that API
   answers, so a load a restart gave back is not claimed before the listener is up. A call of that API that finds the
   listener gone, as at shutdown, which closes it before the job is given back, gives the job back with its attempt
   unspent, and the thread claims again once the API answers; as in section 7.2, a cap on a job's releases is not
   built yet. It fetches each of the submission's
   titles that has no document, register it under the submission and record the document on the title's row (the
   source may return the article under another title, after a redirect or a normalisation), or record why it was
   skipped, a registration the API refuses (`4xx`, such as an empty article) included; then wait until no document job of the submission is `queued` or `running`, and seal until nothing is
   pending. The wait reads the jobs, not the versions: a document whose job an operator cancelled stays `registered`
   and would hold the load for ever, while a cancelled or dead job is finished for the load, and its retry is an
   operator's own action. The wait has no deadline: while the documents' route is away their jobs stay queued and the
   load waits; an operator who wants the corpus free cancels the load's job. Every wait, a `429`'s included, ends as
   soon as the lease is lost, and every `429` waits at least the fetch's pause, so the requests for a title stay
   bounded.
3. **Again after a failure or a restart.** The job fetches only the titles whose row has no document: nothing is
   registered twice (ING-1), the source is not asked again for what is stored, and an article edited meanwhile does
   not become a second version. A job that stopped after its last registration only waits and seals.
4. **The result.** `{documents, skipped, batches}`: the titles that hold a document, those that do not (no article, a
   disambiguation page, no answer after the tries, a document its source no longer has, or a registration the API
   refused), and the batches the job sealed on any of its attempts, read from their sealed events, which carry the
   load's correlation id. A job that ends with no title holding a document fails, so a machine without a route to the
   source ends in a dead job, which an operator retries with `POST /v1/jobs/{job_id}:retry`. A job that is queued,
   running or dead is unfinished work of the corpus, so a campaign is refused meanwhile
   ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)). [Proposed, PL-107] A job
   that succeeds completes with `ingestion.load.completed.v1`, its result as payload and `job:<job_id>` as subject, in
   the transaction that completes it, with automatic sealing or without; the pre-warm's rule listens to it
   ([09 §6.1](../infrastructure/09-orchestration-messaging-ssd.md#61-trigger-rules)).

A load is finished when its job is, not when the count of documents reaches the number declared. It seals as the
loader does, and [Proposed, PL-105] its documents as they finish (section 7.3).

**A demonstration** ([Proposed, PL-190]) is a preset over a load: a folder of `IG_INGESTION_DEMONSTRATIONS`, which the
service only reads, named `[a-z][a-z0-9-]*`, with a `demo.json`. It has no code of its own, so another one is another
folder.

| Field of `demo.json` | Holds |
|---|---|
| `title`, `about` | its name and, in a few plain sentences, what it shows |
| `corpus_id`, `documents` | the id suggested for its corpus, and how many documents it loads |
| `source` | `type`, one of the loader's three (section 6.5), and `path`, its file or folder |
| `entity_types` | optional: the file of the entity types to create the corpus with (09 §3.2) |
| `profiles` | optional: whole profiles (`kind`, `name`, `config`) to register and to bind over the deployment's defaults of their kinds; none is an `agent` or a `summary` profile, which are the deployment's to give |

- **What is listed.** `GET /v1/demonstrations` answers with each folder's card, its entity types and profiles inline, so
  that a page creates the corpus from the answer alone. A `demo.json` or a file of entity types that cannot be read or
  that no answer can hold, a field that is missing or not known, and a source that is not there or is a folder where a
  file is read, make that one demonstration `unavailable`, with the reason; the others are listed as before. The source
  is not read for the listing: what is wrong inside it, a document outside the bounds of a registration or none at all,
  is the answer to the load (`conflict`). A deployment without the folder has none.
- **What is loaded.** The documents that its source declares become the submission's rows in their order, each with its
  external id and title; those of an `articles` source, which declares titles, have no external id. The job, whose input
  names the demonstration, reads the source again, finds each row's document by its external id and registers it with
  its metadata: a row whose document the source no longer has, or whose file goes away meanwhile, is skipped with the
  reason, as a title without an article is. An `articles` source is fetched as titles are. What the source retires is
  deleted once the documents are sealed, and sealed after them, by the rules of section 6.5; a document that was skipped
  has nothing to delete, and a load that was cancelled before then deletes nothing.
- **When it fails for good.** A source that cannot be read any more, or that retires what neither the corpus nor the
  source ever held, ends the job as dead, and an operator retries it once the folder is right; a failure of the disk
  spends an attempt first. A file of records is read whole before the first registration, so a line of it that names a
  text which is not there is such a source.
- **What it may read.** Every file that a `demo.json` or a record names is resolved, links followed, and lies inside the
  demonstration's own folder, or it is not read.

### 7.8 The windows of a corpus

[Proposed, PL-202] `python -m ig_ingestion.windows <corpus_id>`, run in the service's environment after the corpus binds
a `windows` profile and after each load, brings `chunk_windows` to the corpus's current chunks:

1. the rows of retired chunks, and of any profile but the bound one, are removed; those of a corpus that binds none any
   more stay, unread, until it binds one again;
2. every current chunk without a row under the bound profile is cut and embedded, some hundreds of chunks at a time,
   each such page in one transaction, so that a run that is stopped keeps what it wrote and the next goes on from there;
3. the table is analysed: a planner that knows nothing of it can take a plan that does not end in time (issue #518).

A run that finds nothing to do changes no row, and a second run of a corpus waits for the first. It sends four requests
at once, half of what the gateway's embeddings route takes, so that searches go on beside it. A request that the
provider refuses for its content is halved down to the text at fault, whose window is left out and counted in what the
command prints; no other window is lost by it, and a chunk that has none is asked for again by the next run. A provider
that refuses any text, as by a wrong key, ends the command.

It is a command, and not a step of `ingestion.process_document`, since no map waits for it and a first map should not.
[Proposed] A job after each seal follows when a deployment binds the kind by default.

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `coordinator` | enqueues `process_document`; claims and completes jobs; publishes events | database unavailable: the API returns `dependency_unavailable`; nothing is half-registered because registration and enqueue are one transaction |
| `llm-gateway` | embeddings | down or rate-limited: jobs retry with back-off; documents stay `processing`; other documents are unaffected |
| blob store | source files | unavailable: fetch fails retryably; a source missing: fetch fails, not retryably |
| `entity`, `graph` | they read sealed batches | none at run time; ingestion does not know its consumers |

Sequence: registration to sealed batch is steps 1–7 of the diagram in
[01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | Requirement |
|---|---|
| Runtime | stateless containers; `ingestion-api` behind the proxy; `ingestion-worker` scaled by CPU |
| External dependencies | PostgreSQL with the vector extension (no BM25 extension: O-3); blob store; `llm-gateway` |
| Configuration | `IG_DATABASE_URL` (role `ingestion`), `IG_INGESTION_HTTP_HOST`, `IG_INGESTION_HTTP_PORT`, `IG_INGESTION_MAX_UPLOAD_BYTES` (default 16 MiB), `IG_INGESTION_ALLOWED_MEDIA_TYPES` (default `text/plain,text/markdown`), `IG_INGESTION_EMBED_REQUEST_TEXTS` (texts per gateway request; default 32), `IG_INGESTION_EMBED_DEADLINE_SECONDS` (default 120), `IG_INGESTION_SEAL_MAX_CHUNKS` (default 400), `IG_INGESTION_SEAL_MAX_OPEN_AGE_SECONDS` ([Proposed, PL-105] the sealing timer's, which does not run: section 7.3), `IG_INGESTION_WORKER_CONCURRENCY`, `IG_BLOB_STORE_URL`, `IG_LLM_GATEWAY_URL`, `IG_SERVICE_TOKEN` (the gateway's token for caller `ingestion`). [Proposed] The first worker reads neither `SEAL_MAX_OPEN_AGE_SECONDS` nor `WORKER_CONCURRENCY`: it runs one job at a time, on a thread of the API's process (plan decision 11). [Proposed, PL-99] A second thread runs the load job (section 7.7); `IG_INGESTION_SOURCE_URL` (the article source's API; the MediaWiki API by default) and `IG_INGESTION_SOURCE_USER_AGENT` (the user agent sent to it, which a deployment sets to name a contact; empty means the default). [Proposed, PL-190] `IG_INGESTION_DEMONSTRATIONS` (the folder of the deployment's demonstrations, section 7.7; unset, there are none). |
| Secrets | database credential (role `ingestion`); blob store credential; gateway service token |
| Health | `/health`; `/ready` requires the database, the blob store and, for the worker, a successful route check against the gateway: every bound embedding profile that the worker embeds under is reported by a route. [Proposed, PL-96] IM-35's latch is amended: the check is the gateway's own `/ready` together with the route check, asked at the worker's poll pace while it fails, and on every poll while no such profile is bound; once it holds with one bound it is asked again only after a document job finds the route away (section 7.2), which clears it; the document worker claims no job while it fails, so a job queued while a model loads keeps its tries, and the load worker claims once the service's own API answers (section 7.7). [Proposed, PL-132] A failing check is logged once for each reason, which names the route the gateway does not report |

Common variables and conventions: [11 §4](../infrastructure/11-deployment-operations-ssd.md#4-configuration).

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | chunkers: boundaries, zero overlap, title exclusion, the `l_max` formula; hashing; language detection; the sealing predicate |
| Integration | registration idempotency; duplicate detection; a `source_uri` whose bytes do not match `content_hash` fails at fetch; versioning and supersession in one batch; job retry after a crash at each step leaves one set of chunks; gapless `batch_seq` under concurrent sealing attempts |
| Contract | events and job results validate; every `ingestion_api` view has its columns; the embeddings request matches the gateway's OpenAPI |
| End-to-end | upload → `ready` → sealed batch visible to a consumer reading `batch_chunks_v1` |

Acceptance criteria:

1. **Parity import.** Importing the prototype's journal for the reference corpus yields 40 documents, 3,115 chunks
   and 8 sealed batches whose cumulative chunk counts are 382, 668, 1,034, 1,584, 2,083, 2,435, 2,802 and 3,115
   (lac: `docs/v4-entity-bridges/data-flow.md`), with chunk order and vectors identical to the journal.
2. Re-running any `process_document` job changes no row.
3. Registering identical content twice creates one document and one set of chunks.
4. Replacing a document produces exactly one batch that both adds the new chunks and retires the old ones.
5. The same `recursive_char` profile applied to the same text produces the chunks of the prototype's splitter.
6. A worker started against a gateway route with another model label does not become ready.
7. [Proposed, PL-202] A second run of the windows' command changes no row, and one that was stopped is completed.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable | the splitter configuration of `corpus/wikipedia.py`, `chunk`; the retry-with-back-off fetch of `fetch`; the in-process embedder of `v2_orchestrator/ingest.py`, `embed_chunks_raw`, as a local adapter of the embedding port for development and for the parity path |
| Not carried over | the running-mean centring, except as a description of the imported vectors; the JSONL journal and the memory-mapped matrix, except as the journal import's input; position-as-identifier; the per-article secondary label |
| New | the document registry and state machine; parsers; the adaptive chunker (the proposal's `chunker.py`); language detection; sealing; the two search functions; the journal import tool |
| Refactoring of the prototype | none: it is read as a fixture |
| Risk | parser quality on scanned or complex files dominates extraction quality and is unmeasured |
| Risk | tokeniser mismatch between the chunker, the embedder and the extractor; the 0.9 factor of the `l_max` formula is the proposal's margin for it |
| Risk | bulk embedding through HTTP may cost more than in-process inference; measured in Stage 1, with the local adapter as the fallback |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| I-1 | **Parser** for PDF, DOCX and similar formats. The proposal requires one and names none. | Open; choose in Stage 5 by a comparison on sample documents |
| I-2 | **Embedding model and centring** (O-2; recommendation in section 3.2). | Decided for M-demo's live corpus (PL-64): Qwen3-Embedding-0.6B, 1,024 dimensions, no centring, with its own growth profile `qwen3` (section 3.2); [Proposed, PL-97] decided the same way for a new corpus of the single-node deployment, whose default profiles name them (the model stack's default, section 3.2; [Proposed, PL-132] `gemini`, PL-109, where `IG_EMBEDDER` names it); open for production. [Proposed, PL-110] A new embedding model also needs its growth profile calibrated ([04 §3.3](04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)). [Proposed, PL-112] On mixed texts of three languages the `gemini` profiles' map, uncentred, groups mixed, the `qwen3` map by topic; topics shared across languages are not promised under them ([report](../../reports/demo-l3-probes.md), «Grouping and chunk size») |
| I-3 | **BM25 scoring** (O-3) and whether it supports phrase queries. | Decided 2026-12-07: a BM25 score computed in SQL, no extension (PL-42); phrase matches are verified on the text (section 6.4) |
| I-4 | **Vector index type and precision.** The proposal suggests a graph index in memory up to about 2 million chunks and a disk-based index above. | Open; decide from the Stage 5 benchmark |
| I-5 | **Overlay mode**: the customer already holds chunks and vectors in a vector database [Intended, proposal §2]. `chunk_vectors_v1` and `dense_search_v1` would be backed by that store. | Deferred; not in the initial scope |
| I-6 | **Retention** of retired chunks and superseded versions. | Open |
| I-7 | **Near-duplicate documents** (same text, different bytes). Only exact duplicates are detected. | Deferred |
| I-8 | **Malware scanning and content policy** for uploads. | Open; depends on the deployment |
| I-9 | **Language detector.** Needed by the extractor's routing. | Open; any detector that labels a chunk in microseconds is acceptable |
