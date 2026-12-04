# 03. Entity Extraction and Resolution Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `entity` |
| **Deployables** | `entity-extractor` (GPU worker; CPU for development and small corpora), `entity-resolver` (one per corpus at a time) |
| **Schema** | `entity`; read contracts in `entity_api` |
| **Decision record** | [ADR 0004](../adr/0004-entity-service-boundary.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** The structural layer is what connects passages that share a specific thing. This service decides
what those things are: which spans are mentions, which mentions are the same entity, and which chunks contain a known
form that the extractor missed.

**Responsible for**

- Extracting mentions from chunk texts with a span-extraction model, once per distinct text and extractor profile.
- Normalising surface forms and resolving them to entities; maintaining the entity registry, its surface forms and its
  redirects.
- Projecting the dictionary of known forms onto chunk texts (the name layer's links).
- Publishing an ordered feed of **link changes** for the graph service.
- Publishing the form dictionary for query-side name lookup.

**Not responsible for**

- Counting how many chunks hold an entity, classifying it as singleton, bridging or hub, or relating entities to each
  other. Those are graph structure ([04](04-graph-ssd.md)).
- Serving the chunk–entity incidence. The graph service is its system of record for readers; this service keeps only
  the links it has emitted and not withdrawn (`links`), so that it can withdraw them, and can regenerate the feed
  from its mention store.
- Relationship (triple) extraction. The system has no typed relations between entities [Existing: K1, K3].
- Calling the LLM gateway.

---

## 2. Context and architectural position

```mermaid
flowchart LR
    ING[("ingestion_api<br/>chunks, batch_chunks,<br/>lexical_search")] --> X["entity-extractor<br/>(GPU)"]
    X --> M[("entity.mentions")]
    M --> R["entity-resolver"]
    ING --> R
    R --> REG[("entity.entities,<br/>forms, redirects")]
    R --> LC[("entity.link_changes")]
    LC -.->|"entity_api.link_changes_v1"| GR["graph"]
    REG -.->|"entity_api.entities_v1, forms_v1"| NAV["navigation, description"]
```

The two roles share one schema and one contract and differ in everything operational:

| | `entity-extractor` | `entity-resolver` |
|---|---|---|
| State | none (pure function of text and profile) | the registry of a corpus |
| Bound by | GPU | CPU and database I/O |
| Parallelism | across batches and across GPUs | one job at a time per corpus, in `batch_seq` order |
| Model | the extraction model, in-process | none |

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| ENT-1 | For a sealed batch, extract mentions for every distinct `text_hash` among its added chunks that has no mention row under the active `extractor` profile. | Existing (`mentions.py`, `refresh`: "the ids missing from the cache are extracted") |
| ENT-2 | The extractor's input is the chunk text only, never the document title. | Existing (K6) |
| ENT-3 | A mention row holds, per distinct canonical form in the text, the best-scored span: surface text, label, score, and its character offsets. | Existing (`extract` keeps the best-scored surface form per canonical form) / Proposed (offsets) |
| ENT-4 | Route each text to the model its language requires, as the profile defines. | Intended (proposal §3) |
| ENT-5 | Resolve every mention to an entity under the active `resolution` profile; create the entity on first sight. | Existing (exact match) / Intended (aliases) |
| ENT-6 | Maintain, per entity, the set of surface forms in the shared word normal form, for projection and for query-side lookup. | Existing (`mentions.py`, `words`; `graph.py`, `by_words`) |
| ENT-7 | Project the form dictionary onto chunk texts incrementally: new chunks against the whole dictionary, new forms against earlier chunks. | Intended (proposal §3, "two-sided delta projection") |
| ENT-8 | Append a link change for every added or removed link, with a gapless per-corpus `change_seq`. | Proposed |
| ENT-9 | Emit `remove` changes for the links of retired chunks. | Proposed |
| ENT-10 | Merge entities found to be the same; record a redirect; emit the link changes the merge implies. | Intended (proposal §3, `entity_aliases`) |
| ENT-11 | Regenerate the complete link-change feed of a corpus from stored mentions on request, without running the model. | Proposed (mirrors "a replay extracts nothing new") |
| ENT-12 | Record item-level extraction failures without failing the batch, up to the profile's failure ratio. | Proposed |

### 3.1 Extractor profile

Identity parameters (they define the output, and therefore the `profile_id`):

| Parameter | Prototype value |
|---|---|
| `models` | one model for all texts: `knowledgator/gliner-bi-base-v2.0`; the multilingual `urchade/gliner_multi-v2.1` was used for the Ukrainian evaluation |
| `routing` | language → model |
| `labels` | person, organization, location, event, creative work, product, date |
| `threshold` | 0.5 |
| `max_tokens` | the model's window; longer texts are truncated and counted |
| `failure_ratio` | — (new) |

Execution parameters (deployment configuration, not part of the profile): batch size (prototype: 16), numeric
precision, inference runtime. [Existing] The prototype keys its cache on model, labels and threshold only
(`mentions.py`, `MENTION_KEYS`). A change of runtime or precision must be shown to leave the extracted forms within an
agreed tolerance before it is rolled out (section 10).

### 3.2 Resolution profiles

| Profile type | Canonical key | Merging | Source |
|---|---|---|---|
| `exact` (parity) | `canon(surface)`: lower case, surrounding punctuation and quotes stripped, whitespace collapsed, a leading article dropped | none: "USA" and "United States" are two entities | [Existing] `mentions.py`, `canon` |
| `normalised` | `exact` plus: corporate suffixes removed; lemmatisation of noun phrases for inflected languages; deterministic keys for registry identifiers (URLs, domains, tickers, registration numbers with a checksum) | none beyond the key | [Intended] proposal §3 |
| `blocked` | as `normalised` | background merging inside blocks (first normalised word, character 3-gram MinHash, lexical neighbours of the name), block size capped; a pair merges only if both surface similarity and overlap of co-occurring entities agree | [Intended] proposal §3 |

The proposal also names vector neighbours and vector similarity of names for `blocked`. They need name vectors and an
embedding call, which this service does not have ([01 §5](../01-target-architecture.md#5-service-dependency-map));
adding them adds `llm-gateway` to the resolver's dependencies and is decided when `blocked` is built (Stage 9).

Projection parameters, in every profile: `max_form_words` (prototype: 6), minimum form length (prototype: more than two
characters), exclusion of numeric forms (prototype: `NUMBER` pattern), the retro-projection mode (`scan` or
`lexical`), and `retro_max`, the most earlier chunks one new form is projected onto (unset in the parity profile).

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Extraction scales with the number of GPU workers; each claims whole batches. Resolution is serial per corpus and must process a batch in time bounded by the batch and the number of *new* forms, not by the corpus. |
| Reliability | Mention rows are written with keyed inserts, so concurrent or repeated extraction of the same text is harmless. A resolver batch commits atomically with its marker. |
| Performance | No target is set here. The proposal's Phase 2 gates are quoted in the [roadmap](../12-implementation-roadmap.md): extractor throughput of 150–300 chunks per second on one GPU, and delta projection under 2 seconds for a 5,000-chunk batch. To measure: chunks per second per GPU by language and length; resolver time per batch against corpus size. |
| Security | Model weights are loaded from a local, verified cache; workers have no outbound network access after the model is present. Mention text is not logged. |
| Observability | Metrics: texts extracted and served from the store; extraction throughput; truncated texts; item failures; entities created and merged; links added and removed; resolver duration; `change_seq` high-water mark and the graph's lag behind it. |
| Maintainability | Normalisation and merge rules are pure functions with table-driven tests; the model runtime is behind one function (`extract(texts, profile) → spans`). |

---

## 5. Data model and persistence

| Table | Key | Main columns |
|---|---|---|
| `mentions` | (`text_hash`, `extractor_profile`) | `spans` (jsonb array of `{surface, label, score, start, end}`), `lang`, `truncated`, `extracted_at` |
| `extraction_failures` | (`text_hash`, `extractor_profile`) | `error` (jsonb), `attempts`, `last_attempt_at` |
| `entities` | `entity_id`; unique (`corpus_id`, `canonical_key`) | `canonical_form`, `label`, `status`, `redirect_to`, `resolution_profile` (the profile that last resolved it), `created_change_seq` |
| `forms` | (`corpus_id`, `form_words`, `entity_id`) | `origin` (`canonical`, `alias`), `projectable` (boolean), `resolution_profile` |
| `redirects` | (`from_entity_id`) | `to_entity_id`, `reason`, `change_seq`, `evidence` (jsonb) |
| `link_changes` | (`corpus_id`, `change_seq`) | `batch_seq`, `op` (`add`, `remove`, `merge`), `chunk_id`, `entity_id`, `link_type` (`mention`, `name`), `label`, `score`, `resolution_profile`; for `merge`: `from_entity_id`, `to_entity_id` |
| `links` | (`corpus_id`, `chunk_id`, `entity_id`, `link_type`) | the links emitted and not withdrawn; written in the transaction that appends their changes; partitioned by corpus |
| `applied` | the job's `idempotency_key` | `corpus_id`, `stage`, `batch_seq`, `campaign_id`, `through_change_seq`, `applied_at` |
| `cooccurrence` | (`corpus_id`, `entity_lo`, `entity_hi`) | `texts` (count); used only by the `blocked` profile |

Notes:

- `mentions` is not scoped by corpus: the same text in two corpora is extracted once. It is the service's most
  expensive artefact (GPU time) and is included in backups.
- A mention's span offsets refer to the chunk text; any chunk with that `text_hash` has the same text.
- `forms.form_words` is the word normal form shared by forms, texts and questions: lower-case words, possessives and
  the punctuation between words dropped ([Existing] `mentions.py`, `words`). Under the `exact` profile several entities
  may share one `form_words` (the prototype's `by_words` maps a form to several anchor columns); under the other
  profiles a form belongs to one entity.
- `link_changes` is a feed, not a store of record. It may be truncated below the graph's applied offset once the
  retention window has passed, and regenerated by a `reresolve` campaign.

**Identifier relationships.** `text_hash` (from `ingestion`) → `mentions`; a mention's surface → `canonical_key` →
`entity_id`; `entity_id` is the node identity the graph uses for both the structural and the name layer
([10 §2.1](../infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)).

**Provenance.** A link change of type `mention` is backed by a span in `mentions`; a link change of type `name` is
backed by a `forms` row and can be verified on the chunk text; a merge is backed by `redirects.evidence`.

---

## 6. Interfaces and contracts

The service has no HTTP API.

| Direction | Name | Contract |
|---|---|---|
| consumes job | `entity.extract` | scope: batch; input `{batch_id, batch_seq}`; result `{texts_extracted, texts_cached, items_failed}` |
| consumes job | `entity.resolve` | scope: batch; ordered; input `{batch_id, batch_seq}`; result `{through_change_seq, entities_created, entities_merged, links_added, links_removed}` |
| consumes job | `entity.consolidate` | scope: corpus; shares the ordering key of `entity.resolve`; result as `entity.resolve` with `cause = consolidation` |
| emits | `entity.batch.extracted.v1` | |
| emits | `entity.batch.resolved.v1` | carries `through_change_seq`, the high-water mark the graph must reach |
| reads | `ingestion_api.batch_chunks_v1`, `chunks_v1`, `lexical_search_v1` | |
| publishes | `entity_api.entities_v1` | `entity_id`, `corpus_id`, `canonical_form`, `label`, `status`, `redirect_to`, `resolution_profile` |
| publishes | `entity_api.forms_v1` | `form_words`, `entity_id`, `corpus_id`, `resolution_profile` (projectable forms only) |
| publishes | `entity_api.link_changes_v1` | `change_seq`, `corpus_id`, `batch_seq`, `op`, `chunk_id`, `entity_id`, `link_type`, `label`, `score`, `resolution_profile`, `from_entity_id`, `to_entity_id` |

**Link change semantics**

| `op` | Meaning for the consumer |
|---|---|
| `add` | the chunk has a link of `link_type` to the entity |
| `remove` | the link no longer exists (the chunk was retired, or re-resolution withdrew it) |
| `merge` | every link to `from_entity_id` is now a link to `to_entity_id`; a chunk linked to both keeps one link |

Changes are totally ordered per corpus by `change_seq`. The same (`chunk_id`, `entity_id`, `link_type`) is never added
twice without a `remove` between.

Errors: job errors use [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model);
`profile_mismatch` when stored mentions of a batch belong to another extractor profile than the one the resolver was
asked to use.

Versioning: [10 §10](../infrastructure/10-contracts-and-data-models.md#10-versioning-and-compatibility).

---

## 7. Processing logic and state transitions

### 7.1 Stages of a batch

```mermaid
stateDiagram-v2
    [*] --> sealed: ingestion.batch.sealed
    sealed --> extracted: entity.extract succeeded
    extracted --> resolved: entity.resolve succeeded (ordered)
    resolved --> [*]: graph.build_structural consumes link changes
```

### 7.2 Extraction (`entity.extract`)

1. Select the distinct `text_hash` values of the batch's added chunks that have no row in `mentions` for the profile
   and no row in `extraction_failures` above the attempt limit.
2. Group by model according to the profile's routing; order by length; run the model in batches.
3. For each text keep, per canonical form, the best-scored span.
4. Insert mention rows with `ON CONFLICT DO NOTHING`, in portions, with a heartbeat between portions.
5. A text that makes the model fail is recorded in `extraction_failures`; the job continues. If failed texts exceed
   `failure_ratio` of the batch, the job fails.

Precondition: the batch is sealed. Postcondition: every text of the batch has a mention row (possibly with no spans)
or a failure row. Idempotent by key; a repeated job extracts only what is missing.

### 7.3 Resolution

Job `entity.resolve`. One transaction per batch, ending with the `applied` marker.

0. **Order.** If the job's `idempotency_key` has an `applied` row, complete with its stored `through_change_seq`.
   Otherwise the preceding batch must have an `applied` row of the same `campaign_id` (none for normal work; the
   first batch excepted), or the job fails with `conflict` (retryable). The claim rule of
   [09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service) makes this
   rare; the check makes it safe.
1. **Mentions to entities.** For each added chunk, read the spans of its text; compute the canonical key of each
   surface under the profile; look up or create the entity; register the surface's `form_words` in `forms`.
2. **Mention links.** Append `add` changes of type `mention` for (chunk, entity).
3. **Name links for new chunks.** Match the automaton of all projectable forms against the word-normalised lines of
   each added chunk. A match is a form occurring as a sequence of whole words, of at most `max_form_words` words,
   within one line. Append `add` changes of type `name`.
4. **Name links for new forms.** For every form that became projectable in this batch, find earlier current chunks
   that contain it: candidates from `ingestion_api.lexical_search_v1` (mode `lexical`) or from a scan of the corpus
   (mode `scan`), each verified by the same word-sequence match. Append `add` changes of type `name`.
5. **Retirements.** For every retired chunk of the batch, append `remove` changes for its rows in `links`.
6. **Marker.** Insert the `applied` row for the job's `idempotency_key`, with `batch_seq` and `through_change_seq`;
   complete the job.

Every `add` inserts a `links` row and every `remove` deletes one, in the same transaction.

Equivalence required with the prototype: steps 3 and 4 together must yield, for any corpus state, exactly the links
that `projected_forms` yields when run over the whole corpus ([Existing] `mentions.py`, `projected_forms`:
the intersection of each text's word n-grams of up to six words with the vocabulary).

Retro-projection (step 4) stops for a form after `retro_max` earlier chunks, a `resolution` profile parameter, so the
resolver's work per batch is bounded by the profile, not by the corpus. The equivalence above holds for forms under
the bound and fully in the parity profile, which sets none. The resolver does not count degrees or read the graph's
profile; over-cap incidence is the graph's concern ([04 §3.2](04-graph-ssd.md#32-structural-profile)).

**Co-occurrence without the graph.** The `blocked` profile needs to know whether two candidate entities appear among
the same other entities. The resolver maintains `cooccurrence` from the mention spans it processes. It does not read
the graph service's tables; this keeps the dependency graph acyclic
([01 §5](../01-target-architecture.md#5-service-dependency-map)).

### 7.4 Consolidation (`entity.consolidate`)

Runs on a timer under the same ordering key as `entity.resolve`, so the two never interleave. It evaluates merge
candidates under the `blocked` profile, writes `redirects`, sets the absorbed entity's status to `merged`, moves its
forms, and appends one `merge` change per merged pair. With the `exact` and `normalised` profiles it does nothing but
the clean-up after a re-resolution (below).

**Re-resolution** (the `reresolve` campaign, [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)).
`entity.resolve` runs again over every sealed batch in order, from the stored mentions, under the new profile. Entity
identity is the canonical key, not the profile:

| The entity's key under the new profile | Effect |
|---|---|
| unchanged | the entity keeps its id; `resolution_profile` is updated |
| held by another entity | merged into that entity: a redirect and one `merge` change |
| new to the corpus | the entity is re-keyed in place and keeps its id |

Links in `links` that the new profile no longer yields get `remove` changes, new ones `add` changes; `graph.build_structural`
applies them as usual. The replay matches mentions and projects names against forms of the new profile only; forms
of the old profile stay readable until the campaign completes; the first `entity.consolidate` after it deletes them.
While the campaign runs, `entities_v1` and `forms_v1` mix two profiles and show which
([10 §3](../infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions), rule 4). A profile
whose keys are finer than the current one would need splits, which the change feed does not have: such a change is
a `rebuild_corpus`.

### 7.5 Idempotency, retry, recovery

| Stage | Key | Repeat behaviour |
|---|---|---|
| extract | (`text_hash`, `extractor_profile`) | extracts only missing texts |
| resolve | `applied` row for the job's `idempotency_key` (it carries the profile and the campaign, so a campaign's replay is new work) | sees the marker; completes with the stored `through_change_seq` |
| consolidate | `applied` row for the job's `idempotency_key` | as resolve |

A resolver that crashes mid-batch rolls back the whole batch: no partial link changes become visible.

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `ingestion` | reads batch contents and chunk texts; calls `lexical_search_v1` | a missing or unsealed batch: the job fails with `not_found` (not retryable); a slow lexical search: the batch takes longer, nothing is lost |
| `graph` | the graph reads `link_changes_v1` from its offset up to `through_change_seq` | the graph is behind: changes accumulate; nothing in this service waits for the graph |
| `coordinator` | jobs and events | [09 §7](../infrastructure/09-orchestration-messaging-ssd.md#7-reliability) |
| `navigation` | reads `forms_v1` to find the names a question mentions | none at run time |

Sequence: the entity branch of [01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | `entity-extractor` | `entity-resolver` |
|---|---|---|
| Runtime | container with GPU access, or CPU for development and small corpora; model weights in a mounted cache | CPU container |
| Replicas | one per GPU | one or more; the ordering key guarantees one active job per corpus |
| Configuration | `IG_ENTITY_DEVICE` (`cuda` or `cpu`), `IG_ENTITY_BATCH_SIZE`, `IG_ENTITY_PRECISION`, `IG_ENTITY_RUNTIME`, `IG_ENTITY_MODEL_CACHE` | none beyond the database; the retro-projection bound is in the profile, the consolidation schedule in `pipeline.timers` |
| Secrets | database credential (role `entity`); a model hub token only where the cache is filled at start-up | database credential |
| External dependencies | PostgreSQL; the model files | PostgreSQL |
| Health | `/ready` after the model is loaded and a one-sentence inference succeeds | `/ready` when the database is reachable |

[Existing] The model is about 750 MB and needs roughly 5 GB of GPU memory at batch size 16
(lac: `docs/v4-entity-bridges/configuration.md`). On CPU the same code runs more slowly; the throughput is to be
measured. A slow batch does not lose its lease, because mentions are written in portions with a heartbeat between
them (section 7.2). The device is deployment configuration: it must not change the extracted forms beyond the
tolerance of section 10.

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | `canon` and `words` behave as the prototype's (the prototype's own cases in `v4_entity_bridges/tests/test_entities.py` are ported); projection matching; link-change generation for add, retire and merge |
| Integration | repeated and concurrent extraction of one batch leaves one mention row per text; resolver crash rolls back the batch; `change_seq` is gapless |
| Contract | events, job results and the three read contracts |
| Equivalence | incremental projection (steps 3 and 4 over a sequence of batches) equals whole-corpus projection, on the reference corpus and on a generated corpus with planted forms |
| Model | a changed runtime or precision reproduces the canonical forms of a fixed sample within the agreed tolerance; the tolerance is set when the first optimised runtime is introduced |
| End-to-end | a batch flows from sealed to resolved and the graph applies its changes |

Acceptance criteria:

1. **Parity.** With the `exact` profile, the prototype's extractor profile and the prototype's mention cache imported
   for the reference corpus, the registry holds 2,396 entities after the eighth batch, and the feed's net `mention`
   links are those of the prototype's forms (lac: `docs/v4-entity-bridges/health-markers.md`).
2. **No model in CI.** The full test suite runs with imported or stubbed mentions.
3. A second extraction job for the same batch reports `texts_extracted = 0`.
4. Net `name` links after eight incremental batches equal the links of one whole-corpus projection.
5. Retiring a chunk removes exactly its links.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable as is | `canon`, `words`, `word_grams`, the patterns (`EDGE_PUNCT`, `WORD`, `POSSESSIVE`, `NUMBER`, `ARTICLE`) of `v4_entity_bridges/mentions.py`; the best-span-per-form rule of `extract` |
| Replaced | the single-file cache (`read_cache`, `refresh`) by the `mentions` table; the n-gram set intersection by a multi-pattern automaton with word-boundary checks; first-appearance ids by registry ids |
| New | language routing; the registry; redirects; the change feed; retro-projection; consolidation |
| Extraction speed-ups named by the proposal | precomputed label embeddings for the bi-encoder model; length-sorted batches; half precision; an exported runtime. Each is an execution change validated by the model test above. |
| Risk | the candidate generator of retro-projection (`lexical` mode) must return a superset of the true matches; a BM25 tokeniser that splits words differently from `words` could miss a chunk. The equivalence test is the guard; `scan` mode is the fallback. |
| Risk | lemmatisation quality for inflected languages decides whether the `normalised` profile helps or harms; measure on the evaluation corpus before adopting it |
| Risk | merges are hard to undo. A wrong merge is corrected by splitting the redirect and regenerating links for the affected entities; the redirect's `evidence` is kept for that purpose. |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| E-1 | Extraction and resolution in one service, with graph persistence elsewhere. | Accepted (2026-12-04): [ADR 0004](../adr/0004-entity-service-boundary.md) |
| E-2 | Which resolution profile is the first production profile: `exact` (validated) or `normalised` (intended)? | Open; `exact` until the evaluation suite shows a gain |
| E-3 | Is the title read by the extractor? The confirmed retrieval result read title and text; the product reads text only (K6); the proposal restates text only. | Kept as text only; the residual difference (0.002–0.004 recall@5 on the development splits: lac `docs/v4-entity-bridges/query.md`) is accepted unless the owner decides otherwise |
| E-4 | Storage of full incidence for forms above the hard cap. | Proposed: not stored; revisit if corpus-relative caps make former hubs bridging again |
| E-5 | Extending the label set with domain types. The proposal notes the bi-encoder's speed is nearly independent of the number of labels. | Open; a new label set is a new extractor profile and a re-extraction campaign |
| E-6 | Multilingual model choice and the token limit that goes with it. | Open; proposal names candidates |
