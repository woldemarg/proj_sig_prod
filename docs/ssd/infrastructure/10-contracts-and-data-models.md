# 10. Cross-Service Contracts and Data Models

| | |
|---|---|
| **Status** | Proposed (normative for all other SSDs once approved) |
| **Scope** | Identifiers, processing profiles, states, job and event contracts, error model, read contracts, versioning |
| **Machine-readable** | [`../contracts/common.schema.json`](../contracts/common.schema.json), [`../contracts/jobs.schema.json`](../contracts/jobs.schema.json), [`../contracts/events.schema.json`](../contracts/events.schema.json), [`../contracts/llm-gateway.openapi.yaml`](../contracts/llm-gateway.openapi.yaml), [`../contracts/coordinator.openapi.yaml`](../contracts/coordinator.openapi.yaml) |

This document is the single place where shared names are defined. A service SSD may add detail to a contract it owns;
it must not rename or redefine anything listed here. Where this document and a JSON Schema file disagree, the schema
file is authoritative for field names and types and this document for semantics.

Requirement keywords (MUST, SHOULD, MAY) follow RFC 2119.

---

## 1. Service identifiers

| Service id | Name | SSD |
|---|---|---|
| `ingestion` | Document Ingestion and Chunking Service | [02](../services/02-ingestion-ssd.md) |
| `entity` | Entity Extraction and Resolution Service | [03](../services/03-entity-ssd.md) |
| `graph` | Knowledge Graph Construction and Enrichment Service | [04](../services/04-graph-ssd.md) |
| `analytics` | Community Detection and Graph Analytics Service | [05](../services/05-analytics-ssd.md) |
| `description` | Description and Reconciliation Service (the brief's "Model Relationship and Reconciliation Service") | [06](../services/06-description-reconciliation-ssd.md) |
| `navigation` | Graph Navigation and Visualization Service | [07](../services/07-navigation-ssd.md) |
| `agent` | Agent Service | [13](../services/13-agent-ssd.md) |
| `llm-gateway` | LLM Gateway Service | [08](../services/08-llm-gateway-ssd.md) |
| `coordinator` | Pipeline Coordinator (workflow orchestration and messaging) | [09](09-orchestration-messaging-ssd.md) |

The service id is used as the PostgreSQL schema name (`llm-gateway` owns no schema; the coordinator's schema is
`pipeline`), as the `producer` of events, as the prefix of job types and event types, and as the `service.name`
resource attribute in telemetry. [Proposed, PL-165] `agent` runs no job and publishes no event.

---

## 2. Core identifiers

| Identifier | Type | Assigned by | Uniqueness and stability | Natural key (idempotent creation) |
|---|---|---|---|---|
| `corpus_id` | string, `^[a-z][a-z0-9-]{0,39}$` | `coordinator` | permanent | — |
| corpus alias | string, same pattern as `corpus_id` | `coordinator` | names one corpus at a time; an operator switches it after a `rebuild_corpus` ([09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)); an HTTP path accepts it in place of `corpus_id`; aliases and corpus ids share one namespace, so creating either under a name the other uses is `conflict` | — |
| `document_id` | UUID | `ingestion` | permanent for a source document in a corpus | (`corpus_id`, `external_id`) |
| `document_version` | integer ≥ 1 | `ingestion` | increments when the content hash of a document changes, also back to earlier content | (`document_id`, `content_hash` of the current version) |
| `content_hash` | hex SHA-256 of the raw source bytes; of a version the journal import writes, of its one section's UTF-8 text (02 §7.6) | `ingestion` | content address of a document version | — |
| `section_id` | bigint | `ingestion` | parent section of a chunk (parent–child chunking) | (`document_id`, `document_version`, `chunking_profile`, `section_ordinal`) |
| `chunk_id` | bigint | `ingestion` | stable for the life of the corpus; never reused | (`document_id`, `document_version`, `chunking_profile`, `ordinal`) |
| `text_hash` | hex SHA-256 of the chunk text exactly as stored (UTF-8) | `ingestion` | content address of a chunk text; the key of the mention cache | — |
| `batch_id` / `batch_seq` | UUID / bigint | `ingestion` | `batch_seq` is gapless and strictly increasing per corpus, in sealing order, starting at 1 | — |
| `entity_id` | bigint | `entity` | stable; a merged entity keeps its id and carries `redirect_to` | (`corpus_id`, `canonical_key`) |
| `concept_id` | bigint | `graph` | stable within a growth run; never reused; merges and splits are recorded as redirects | — (minted) |
| `growth_run` | integer | `graph` | one deterministic growth of the latent layer; exactly one is active per corpus | — |
| `epoch` | bigint | `graph` | strictly increasing per corpus; a published, consistent state of the dual graph | — |
| `community_id` | bigint | `analytics` | stable across analytics runs through lineage matching | — (minted or continued) |
| `run_id` | UUID | `analytics` | one analytics run | the job's `job_id` while running; (`corpus_id`, `based_on_epoch`, `analytics_profile`) once succeeded |
| `job_id` | UUID | `coordinator` | one unit of asynchronous work | `idempotency_key` (section 5) |
| `event_id` | UUID | producer | one event; deterministic for job-emitted events (section 6) | — |
| `event_seq` | bigint | `coordinator` (event log) | gapless in commit order per corpus | — |
| `campaign_id` | UUID | `coordinator` | one reprocessing campaign | — |
| `profile_id` | string `<kind>:<name>@<hash12>` | owning service, registered with `coordinator` | immutable; `hash12` = first 12 hex digits of SHA-256 over the canonical JSON of the configuration: the UTF-8 text of its PostgreSQL `jsonb` value (keys ordered by length, then bytewise), computed only by `pipeline.register_profile` ([09 §3.1](09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)) | content-addressed |
| `correlation_id` | UUID | the first component that handles an external request or creates a root job | constant along one causal chain (a submission, a campaign, a user request) | — |
| `causation_id` | UUID | — | the `event_id`, `job_id` or request id that directly caused this message | — |

Rules:

1. Identifiers are opaque to every service except the one that assigns them. No service parses meaning out of another
   service's identifier.
2. Bigint identifiers are serialised as JSON numbers; they MUST stay below 2^53.
3. An identifier is never reused after its object is retired. Retirement is a status, not a deletion of the id.
4. Creation is idempotent on the natural key: a retried insert returns the existing id.

### 2.1 Node and edge references

Objects stored by different services are referenced across service boundaries by a typed reference, so that a
reference is unambiguous without knowing which table it came from.

`node_ref` = `<type>:<id>` with `type` ∈ `document`, `chunk`, `entity`, `concept`, `community`.

| Graph node (prototype name) | `node_ref` type | Owner of the node identity | Owner of the node's graph role |
|---|---|---|---|
| Chunk | `chunk` | `ingestion` | `graph` (edges only) |
| Concept (latent attractor) | `concept` | `graph` | `graph` |
| Anchor (entity in the structural layer) | `entity` | `entity` | `graph` (`anchor_status`) |
| Name (entity in the name layer) | `entity` | `entity` | `graph` (`name_status`) |
| Community (level 1 and above) | `community` | `analytics` | `analytics` |

The prototype numbers anchors and names separately, by first appearance (lac: `v4_entity_bridges/graph.py`,
`EntityGraph.build`). In the target system both are roles of one `entity_id`.

| Relationship | Key | Owner | Prototype counterpart |
|---|---|---|---|
| `ACTIVATES` | (`chunk_id`, `concept_id`) | `graph` | `ACTIVATES` (weight `W`) |
| `RELATED_TO` | (`concept_lo`, `concept_hi`), `concept_lo < concept_hi` | `graph` | `RELATED_TO` |
| `MENTIONS` | (`chunk_id`, `entity_id`, `link_type = 'mention'`) | `graph` | `MENTIONS` |
| `NAMES` | (`chunk_id`, `entity_id`, `link_type = 'name'`) | `graph` | `NAMES` |
| `CO_MENTIONED` | (`entity_lo`, `entity_hi`), `entity_lo < entity_hi` | `graph` | `CO_MENTIONED` |
| `BRIDGES` (supergraph edge; on the map also an edge between two communities of one level) | (`concept_lo`, `concept_hi`), or (`level`, `community_lo`, `community_hi`), per analytics run (PL-60) | `analytics` | — (new) |
| `PART_OF` | (child `node_ref`, parent `community_id`) per analytics run | `analytics` | — (new; v1 had `SUPER_CONCEPT_OF`) |

`edge_ref` = `<relationship>:<source id>:<target id>`, for example `RELATED_TO:120:455`.

---

## 3. Processing profiles and versions

Every derived row records the configuration that produced it. The prototype already does this in one place: the
mention cache's header holds `{model, labels, threshold}` and a different configuration starts the cache afresh
(lac: `v4_entity_bridges/mentions.py`, `read_cache`). The target system generalises that rule.

A **profile** is an immutable, content-addressed configuration of one processing stage.

| Profile kind | Owner | Stamped on | Changing it invalidates |
|---|---|---|---|
| `chunking` | `ingestion` | sections, chunks | chunk identity, and everything downstream |
| `embedding` | `ingestion` | chunk vectors | the vector space: the latent layer and dense retrieval |
| `windows` | `ingestion` | chunk windows | the windows' vectors; nothing is derived from them ([Proposed, PL-202]) |
| `extractor` | `entity` | mentions | mentions, resolution, the structural and name layers |
| `resolution` | `entity` | entities, forms, link changes | the structural and name layers |
| `growth` | `graph` | concepts, `ACTIVATES`, `RELATED_TO` | the latent layer, communities, descriptions |
| `structural` | `graph` | `structural_state` and every epoch (a corpus holds one structural profile at a time: a `restructure` is one set-based job) | the structural and name layers' statuses |
| `analytics` | `analytics` | runs, communities | community structure, descriptions of communities |
| `passport` | `description` | passports | Tier-0 descriptions |
| `summary` | `description` | summaries | LLM-generated descriptions |
| `layout` | `navigation` | layouts | layout coordinates |
| `agent` | `agent` | turns | nothing: an answer keeps the profile it was written under |

Rules:

1. A profile is registered once (`pipeline.profiles`) and never edited. A change of any parameter yields a new
   `profile_id`.
2. A corpus binds exactly one **active** profile per kind (`pipeline.corpus_profiles`). New work uses the active
   profile.
3. Changing the active profile does not reprocess existing data by itself. Existing rows keep the profile that produced
   them and stay valid for reading. Reprocessing is an explicit campaign
   ([09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)). After a corpus's first sealed batch, the
   profile of a per-batch kind (`extractor`, `resolution`, `structural`, `growth`) is changed only by its campaign,
   which binds the new profile at its switch (PL-20). [Proposed, PL-202] The windows of a corpus are the exception: they
   are read under the bound profile alone, and their command removes the others' ([02 §7.8](../services/02-ingestion-ssd.md#78-the-windows-of-a-corpus)).
4. A read contract that mixes rows from several profiles of one kind MUST expose the `profile_id` column, so that a
   consumer can tell.

The `profile_id` plays the role of the "processing version" in every contract below.

---

## 4. Common processing states

### 4.1 Job

`queued` → `running` → `succeeded` | `failed` → (`queued` after back-off | `dead`); `cancelled` from `queued`,
`running` or `dead`; a retry returns a `dead` job to `queued`, and a `cancelled` one without an ordering key or a
campaign. Defined in [09 §4](09-orchestration-messaging-ssd.md#4-job-lifecycle).

| State | Meaning |
|---|---|
| `queued` | waiting for `available_at`, for its ordering predecessor, or for a free worker |
| `running` | claimed under a lease that the worker extends by heartbeat |
| `succeeded` | terminal; the result and its events are recorded |
| `failed` | the attempt failed; transient state before the retry decision |
| `dead` | terminal until an operator acts: retries exhausted or the error is not retryable |
| `cancelled` | cancelled by an operator, by `pipeline.cancel_campaign` before the campaign's switch, or by a document's deletion (`pipeline.cancel_document_job`); terminal, except that a job without an ordering key or a campaign can be retried (09 §3.1) |

### 4.2 Document version

`registered` → `processing` → `ready`; side exits `duplicate`, `failed`; later `superseded`, `deleted`. Defined in
[02 §7](../services/02-ingestion-ssd.md#7-processing-logic-and-state-transitions). A document's `state` is the state
of its current version.

### 4.3 Batch

`open` → `sealed`. The downstream progress of a sealed batch is not a batch state: it is the set of job states for
that batch, exposed as `pipeline_api.batch_progress_v1`.

### 4.4 Node status (concept, entity, community)

| Status | Meaning |
|---|---|
| `active` | current |
| `merged` | absorbed into another node; `redirect_to` names it |
| `split` | replaced by several nodes (concepts and communities only); successors are listed in the redirect or lineage table |
| `dormant` | no members left; kept for references; becomes `active` again when it receives members |
| `retired` | removed from the current structure (communities: not continued by the latest run) |

### 4.5 Analytics run

`running` → `succeeded` | `failed`; a retried job reopens its `failed` run (`failed` → `running`); a succeeded run
becomes `superseded` when a later run succeeds. Defined in
[05 §7](../services/05-analytics-ssd.md#7-processing-logic-and-state-transitions).

### 4.6 Summary

`absent` | `fresh` | `stale` | `generating` | `failed` | `closed`. Defined in
[06 §7](../services/06-description-reconciliation-ssd.md#7-processing-logic-and-state-transitions).

### 4.7 Other enumerations

| Value set | Values | Defined in |
|---|---|---|
| growth run `state` | `building`, `active`, `retired` | [04 §7.7](../services/04-graph-ssd.md#77-regrowing) |
| `anchor_status`, `name_status` | `singleton`, `bridging`, `hub` | [04 §7.3](../services/04-graph-ssd.md#73-structural-build) |
| layout `status` | `building`, `ready`, `failed` | [07 §7.2](../services/07-navigation-ssd.md#72-layout-build-navigationbuild_layout) |

All value sets of this section are in [`common.schema.json`](../contracts/common.schema.json).

---

## 5. Job contract

Jobs are the only mechanism for asynchronous work. Schema: [`jobs.schema.json`](../contracts/jobs.schema.json).

| Field | Type | Required | Notes |
|---|---|---|---|
| `job_id` | UUID | yes | |
| `job_type` | string | yes | `<service>.<verb>`; catalogue in section 5.1 |
| `corpus_id` | string | yes | |
| `scope` | object `{kind, id, seq?}` | yes | `kind` ∈ `document_version`, `batch`, `epoch`, `run`, `corpus`. `id`: `<document_id>:<version>`, the `batch_seq`, the epoch, the `run_id`; for `corpus`, the `campaign_id` of a job that a campaign creates at its start, else the `event_id` of the triggering event or the firing time of a timer; [Proposed, PL-99] for the load job, which a request starts, the `submission_id` the request opened. A recurring corpus job therefore gets a new key per trigger, and one trigger handled twice gets the same key. |
| `profile_id` | string | yes | the bound profile of the kind given in section 5.1 |
| `idempotency_key` | string | yes | `job_type\|corpus_id\|scope.kind:scope.id\|profile_id[\|campaign_id]`; unique |
| `ordering_key` | string or null | yes | jobs sharing a key run one at a time, in `sequence` order, ties in enqueue order ([09 §3.1](09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)); the scheduler sets `<job_type>\|<corpus_id>`, naming the job type whose key the job shares (section 5.1); the replay jobs of a `regrow` and the job of a `reresolve` take `<job_type>\|<corpus_id>\|<campaign_id>` ([09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) |
| `sequence` | bigint or null | with `ordering_key` | normally `batch_seq`; `through_change_seq` for `graph.build_structural`; the epoch for epoch-scoped jobs and the run's `based_on_epoch` for run-scoped ones; the last `batch_seq` it replays for the job of a `reresolve`; any other corpus-scoped ordered job (a timer job, a corpus-scoped `graph.publish_epoch`, the build of a `restructure`, whose `through_change_seq` is the same value, the concept refresh of a `repassport`, whose `epoch` is) takes the key's highest sequence when it is enqueued ([09 §6.1](09-orchestration-messaging-ssd.md#61-trigger-rules)) |
| `status` | enum (section 4.1) | yes | |
| `attempt` / `max_attempts` | integer | yes | |
| `available_at` | timestamp | yes | earliest claim time (back-off) |
| `lease_owner` / `lease_expires_at` | string / timestamp | when `running` | |
| `input` | object | yes | per job type; references and watermarks only, never bulk data |
| `result` | object or null | when `succeeded` | per job type; becomes the payload of the completion event; [Proposed, PL-99] a job type without one (section 5.1) keeps it as the job's own |
| `error` | error object (section 7) or null | when `failed` or `dead` | |
| `correlation_id`, `causation_id` | UUID | yes | |
| `traceparent` | string | no | W3C trace context, when tracing is on |
| `campaign_id` | UUID or null | no | set for reprocessing work |
| `created_at`, `started_at`, `finished_at` | timestamps | | |

### 5.1 Job type catalogue

| Job type | Owner | Scope | Profile kind | Ordered per corpus | Triggered by | Completion event |
|---|---|---|---|---|---|---|
| `ingestion.process_document` | `ingestion` | `document_version` | `chunking` (the embedding profile is in `input`) | no | document registration (API); `ingestion.copy_documents` | `ingestion.document.ready.v1`; a final failure appends `ingestion.document.failed.v1` instead ([02 §7.2](../services/02-ingestion-ssd.md#72-ingestionprocess_document)) |
| `ingestion.copy_documents` | `ingestion` | `corpus` | `chunking` | no | a `rebuild_corpus` campaign | none; the documents' own jobs report |
| `ingestion.load_articles` | `ingestion` | `corpus` | `chunking` | no | `POST …/submissions:load` (API; [Proposed, PL-99]); [Proposed, PL-190] its input may name a demonstration, whose source gives the documents | [Proposed, PL-107] `ingestion.load.completed.v1`: the titles that hold a document, those skipped, and the batches the load sealed ([02 §7.7](../services/02-ingestion-ssd.md#77-a-load-ingestionload_articles)) |
| `entity.extract` | `entity` | `batch` | `extractor` | no | `ingestion.batch.sealed.v1`; a `reextract` campaign | `entity.batch.extracted.v1` |
| `entity.resolve` | `entity` | `batch`, or `corpus` for the one job of a `reresolve` campaign (input `cause = reresolve`) | `resolution` | yes; a `reresolve` on a key of its campaign | `entity.batch.extracted.v1`; a `reresolve` campaign | `entity.batch.resolved.v1` |
| `entity.consolidate` | `entity` | `corpus` | `resolution` | yes (shares the `entity.resolve` key) | timer | `entity.batch.resolved.v1` with `cause = consolidation` |
| `graph.grow_latent` | `graph` | `batch` | `growth` | yes; a `regrow` replay on a key of its campaign | `ingestion.batch.sealed.v1`; a `regrow` campaign | `graph.latent.grown.v1`; a replay job emits none and writes no pending change, except the last (`cause = rebuild`) |
| `graph.build_structural` | `graph` | `batch`, or `corpus` for `cause` `consolidation`, `threshold_sweep` or `reresolve` | `structural` | yes, by `through_change_seq` | `entity.batch.resolved.v1`; a `restructure` campaign | `graph.structural.built.v1` |
| `graph.consolidate_concepts` | `graph` | `corpus` | `growth` | yes (shares the `graph.grow_latent` key) | timer | `graph.latent.grown.v1` with `cause = consolidation` |
| `graph.publish_epoch` | `graph` | `batch` or `corpus` | `growth` | yes | both graph events for a batch (the latent event alone while no `structural` profile is bound); a graph event with a `cause` other than `batch` (the epoch that closes a campaign; [09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) | `graph.epoch.published.v1` |
| `analytics.detect_communities` | `analytics` | `epoch` | `analytics` | yes, coalesced | `graph.epoch.published.v1` (policy); `POST /v1/corpora/{corpus_id}/analytics:run` (PL-51) | `analytics.run.completed.v1` |
| `description.refresh_concepts` | `description` | `epoch`, or `corpus` for a `repassport` | `passport` | yes, coalesced | `graph.epoch.published.v1`; a `repassport` campaign | `description.passports.updated.v1` |
| `description.refresh_communities` | `description` | `run` | `passport` | yes | `analytics.run.completed.v1` joined with `description.passports.updated.v1` (concepts) at or beyond the run's epoch | `description.passports.updated.v1` |
| `description.prewarm` | `description` | `run` | `summary` | no | `description.passports.updated.v1` (community scope); [Proposed, PL-107] `ingestion.load.completed.v1`, for the newest run with community passports; either only on a settled corpus ([09 §6.1](09-orchestration-messaging-ssd.md#61-trigger-rules)) | `description.summaries.generated.v1` |
| `navigation.build_layout` | `navigation` | `run` | `layout` | no | `description.passports.updated.v1` (community scope) | `navigation.layout.built.v1` |

"Coalesced" means that a newer trigger raises the key's queued job of highest sequence to its epoch instead of adding
a job: one `UPDATE` in the scheduler's transaction, and if the job was claimed meanwhile, the trigger is enqueued
([09 §6.1](09-orchestration-messaging-ssd.md#61-trigger-rules)). A trigger at or below the key's highest sequence over
all its jobs changes nothing (PL-51). A key can still hold two queued jobs after a retryable failure; the claim rules
order them.

---

## 6. Event contract

Events are facts that have been committed. They carry references and counts, never bulk data: a consumer reads the
rows through the producer's read contract (section 8). Schema: [`events.schema.json`](../contracts/events.schema.json).

### 6.1 Envelope

| Field | Type | Required | Notes |
|---|---|---|---|
| `event_id` | UUID | yes | for an event emitted by a job: UUIDv5 with the `job_id` as namespace and `<event_type>\|<ordinal>` as name, the ordinal being the event's position among the job's completion events from 0, so a repeated completion yields the same id |
| `event_type` | string | yes | `<service>.<resource>.<past participle>.v<N>` |
| `event_seq` | bigint | assigned by the log | gapless in commit order per corpus |
| `occurred_at` | RFC 3339 timestamp, UTC | yes | |
| `producer` | service id | yes | |
| `corpus_id` | string | yes | |
| `subject` | string | yes | the resource the event is about, as a typed reference (`batch:17`, `epoch:42`, `run:<uuid>`, `document:<uuid>`) |
| `correlation_id` | UUID | yes | |
| `causation_id` | UUID | yes | |
| `traceparent` | W3C trace context | no | |
| `payload` | object | yes | per event type |

### 6.2 Event catalogue

| Event type | Producer | Consumers | Payload (required fields) |
|---|---|---|---|
| `ingestion.document.ready.v1` | `ingestion` | `coordinator` (progress) | `document_id`, `document_version`, `chunk_count`, `chunking_profile`, `embedding_profile` |
| `ingestion.document.failed.v1` | `ingestion` (the worker, on a job's final failure) | `coordinator` (progress, alerting) | `document_id`, `document_version`, `stage`, `error` |
| `ingestion.batch.sealed.v1` | `ingestion` | `coordinator` (triggers `entity.extract`, `graph.grow_latent`) | `batch_id`, `batch_seq`, `chunks_added`, `chunks_retired`, `documents`, `chunking_profile`, `embedding_profile` |
| `ingestion.load.completed.v1` | `ingestion` (the load job; [Proposed, PL-107]) | `coordinator` (triggers `description.prewarm` on a settled corpus) | `documents`, `skipped` (counts of titles), `batches` (the `batch_seq` of each batch the load sealed); subject `job:<job_id>` |
| `entity.batch.extracted.v1` | `entity` | `coordinator` (triggers `entity.resolve`) | `batch_id`, `batch_seq`, `texts_extracted`, `texts_cached`, `items_failed`, `extractor_profile` |
| `entity.batch.resolved.v1` | `entity` | `coordinator` (triggers `graph.build_structural`) | `batch_seq` (null for consolidation and `reresolve`), `cause` (`batch`, `consolidation`, `reresolve`), `through_change_seq`, `entities_created`, `entities_merged`, `links_added`, `links_removed`, `resolution_profile` |
| `graph.latent.grown.v1` | `graph` | `coordinator` (join for `graph.publish_epoch`) | `batch_seq` (null for consolidation), `cause` (`batch`, `consolidation`, `rebuild`), `growth_run`, `concepts_total`, `concepts_minted`, `concepts_merged`, `related_edges`, `growth_profile` |
| `graph.structural.built.v1` | `graph` | `coordinator` (join for `graph.publish_epoch`) | `batch_seq` (null unless `cause = batch`), `cause` (`batch`, `consolidation`, `threshold_sweep`, `reresolve`), `through_change_seq`, `anchors_bridging`, `names_bridging`, `comention_edges`, `structural_profile` |
| `graph.epoch.published.v1` | `graph` | `coordinator` (triggers `analytics.detect_communities`, `description.refresh_concepts`) | `epoch`, `cause`, `through_batch_seq`, `growth_run`, `counts`, `changed_concepts`, `changed_entities` |
| `analytics.run.completed.v1` | `analytics` | `coordinator` (first input of the join for `description.refresh_communities`) | `run_id`, `based_on_epoch`, `levels`, `communities_by_level`, `lineage` (counts per lineage event type), `analytics_profile` |
| `description.passports.updated.v1` | `description` | `coordinator` (community scope: triggers `navigation.build_layout`, and `description.prewarm` on a settled corpus, except as a `repassport`'s closing event, which starts nothing; concept scope: second input of the join for `description.refresh_communities`) | `scope` (`concepts` or `communities`), `basis` `{epoch, run_id?}` (community scope: the run and its `based_on_epoch`), `nodes_updated`, `summaries_staled`, `passport_profile`; `members_without_parts` (community scope, PL-76) |
| `description.summaries.generated.v1` | `description` | `coordinator` (progress, audit) | `origin` (`prewarm` or `on_demand`), `count`, `summary_profile`; `node_refs` when there are at most 100 |
| `navigation.layout.built.v1` | `navigation` | `coordinator` (progress, audit) | `run_id`, `levels`, `nodes`, `layout_profile` |
| `pipeline.job.dead.v1` | `coordinator` | operators (alerting) | `job_id`, `job_type`, `scope`, `error` |
| `pipeline.campaign.completed.v1` | `coordinator` (the read that meets the campaign's closing event) | operators (progress, audit); it starts no job | `campaign_id`, `kind`, `jobs_succeeded`, `jobs_dead` (always 0: a campaign with a dead job is not completed) |

Every event has at least one consumer. The coordinator consumes all events for the progress view and the audit log.

### 6.3 Delivery semantics

1. **Atomic publication.** An event is appended to the event log in the same database transaction as the state change
   it reports ([09 §5](09-orchestration-messaging-ssd.md#5-event-log)): no event exists without its state. A job that
   commits its work in portions makes part of its state visible before its completion event, which follows when the
   job completes or is retried; consumers act on the event.
2. **At-least-once consumption.** Each consumer keeps its own cursor (`event_seq` per corpus) and advances it after it
   has handled an event. A consumer may see an event twice after a crash and MUST be idempotent on `event_id`.
3. **Order.** Events of one corpus are totally ordered by `event_seq`. There is no order across corpora.
4. **Retention.** Events are kept for the audit window configured for the deployment (open:
   [09 §12](09-orchestration-messaging-ssd.md#12-open-questions-and-decisions)).

---

## 7. Error model

One error object is used in HTTP error responses, in `job.error` and in failure events. Schema: `common.schema.json`,
`#/$defs/error`. [Proposed] The reverse proxy's own refusals (no token, no route, upstream down, timeout) use the
same object (section 9; PL-36).

| Field | Type | Required | Notes |
|---|---|---|---|
| `code` | string, snake_case | yes | stable, machine-readable; catalogue below |
| `message` | string | yes | human-readable; MUST NOT contain document text, credentials or prompts |
| `retryable` | boolean | yes | whether repeating the same request can succeed |
| `details` | object | no | code-specific |
| `correlation_id` | UUID | yes | |
| `trace_id` | string | no | |

HTTP responses wrap it as `{"error": {...}}`.

| `code` | HTTP status | `retryable` | Used by |
|---|---|---|---|
| `invalid_request` | 400 | false | all APIs |
| `unauthenticated` | 401 | false | all APIs |
| `forbidden` | 403 | false | all APIs |
| `not_found` | 404 | false | all APIs |
| `conflict` | 409 | false | idempotency key reused with a different body; state transition not allowed |
| `payload_too_large` | 413 | false | `ingestion`, `llm-gateway` |
| `unsupported_media_type` | 415 | false | `ingestion` |
| `rate_limited` | 429 | true (false when the chat provider reports a spend limit, PL-62, one that its account's owner set too, PL-180) | `llm-gateway`, public APIs; carries `Retry-After` |
| `dependency_unavailable` | 503 | true | a required dependency is down |
| `upstream_error` | 502 | true (false when the provider refuses the gateway's configuration: 401, 402, 403 or 404, PL-62, or an account without credit, PL-180) | `llm-gateway`: the model provider failed |
| `upstream_timeout` | 504 | true | `llm-gateway`; the edge proxy, when a service does not answer in time |
| `content_rejected` | 422 | false | `llm-gateway`: a refusal, or an empty completion with no fallback left (a cut-off answer is `finish_reason = length`, PL-62); `ingestion`: unparseable document; `entity`: the failed texts of a batch exceed the extractor profile's `failure_ratio` ([03 §7.2](../services/03-entity-ssd.md#72-extraction-entityextract)); `description`: a generated summary failed validation |
| `profile_mismatch` | 409 | false | a stored row or a model endpoint does not match the bound profile |
| `lease_lost` | — (jobs only) | true | the worker lost its lease |
| `internal_error` | 500 | true (false when a growth job's replay of a batch's pulls misses the engine's centroids, [04 §7.2](../services/04-graph-ssd.md#72-latent-growth)) | anything else |

A job fails with `retryable = false` only when repeating the job with the same input cannot succeed.

[Proposed, PL-62] The gateway maps a chat provider's failures to these codes by the client library's exception class
and the provider's error type, not by the HTTP status alone, since an error inside a stream carries no useful status
([08 §7](../services/08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions)). An operation that declares
one of these codes keeps it in its generated OpenAPI document, `422` included; the generator drops only the
framework's own request-validation `422`.

---

## 8. Read contracts

Services read each other's data through **versioned database views**, not through tables. The owner of a schema `x`
publishes views and functions in schema `x_api`; other services hold `SELECT` on `x_api` only. The rationale is in
[ADR 0002](../adr/0002-postgresql-single-system-of-record.md) and [ADR 0007](../adr/0007-data-synchronisation.md).

| Contract | Owner | Columns (key first) | Consumers |
|---|---|---|---|
| `ingestion_api.documents_v1` | `ingestion` | `document_id`, `corpus_id`, `external_id`, `title`, `source_uri`, `current_version`, `state`, `metadata` | `description`, `navigation` |
| `ingestion_api.chunks_v1` | `ingestion` | `chunk_id`, `corpus_id`, `document_id`, `document_version`, `section_id`, `ordinal`, `char_start`, `char_end`, `text`, `text_hash`, `lang`, `token_count`, `batch_seq`, `retired_batch_seq`, `chunking_profile` | `entity`, `graph`, `description`, `navigation` |
| `ingestion_api.sections_v1` | `ingestion` | `section_id`, `corpus_id`, `document_id`, `document_version`, `heading_path`, `text` | `navigation`, `description` |
| `ingestion_api.chunk_vectors_v1` | `ingestion` | `chunk_id`, `corpus_id`, `embedding_profile`, `vector` | `graph`, `description`, `navigation` |
| `ingestion_api.chunk_windows_v1` | `ingestion` | `corpus_id`, `windows_profile`, `chunk_id`, `ordinal`, `char_start`, `char_end`, `vector` ([Proposed, PL-202]) | `navigation` |
| `ingestion_api.batches_v1` | `ingestion` | `batch_id`, `corpus_id`, `batch_seq`, `state`, `sealed_at`, `chunks_added`, `chunks_retired` | `coordinator`, all workers |
| `ingestion_api.batch_chunks_v1` | `ingestion` | `corpus_id`, `batch_seq`, `chunk_id`, `op` (`add` or `retire`), `position` (order of added chunks within the batch) | `entity`, `graph` |
| `ingestion_api.lexical_search_v1(corpus_id, query, k)` | `ingestion` | → `chunk_id`, `score` | `entity` (retro-projection), `navigation` (search) |
| `ingestion_api.lexical_match_v1(corpus_id, words)` | `ingestion` | → `chunk_id` | `navigation` (a scope's clause of words) |
| `ingestion_api.dense_search_v1(corpus_id, vector, k)` | `ingestion` | → `chunk_id`, `cosine` | `navigation` (search) |
| `ingestion_api.window_search_v1(corpus_id, vector, k)` | `ingestion` | → `chunk_id`, `cosine`, `char_start`, `char_end` ([Proposed, PL-202]) | `navigation` (search) |
| `entity_api.entities_v1` | `entity` | `entity_id`, `corpus_id`, `canonical_form`, `label`, `status`, `redirect_to`, `resolution_profile` | `graph`, `description`, `navigation` |
| `entity_api.forms_v1` | `entity` | `form_words`, `entity_id`, `corpus_id`, `resolution_profile` | `navigation` (a question's names, an entity by its name) |
| `entity_api.link_changes_v1` | `entity` | `change_seq`, `corpus_id`, `batch_seq`, `op` (`add`, `remove`, `merge`), `chunk_id`, `entity_id`, `link_type`, `label`, `score`, `resolution_profile`, `from_entity_id`, `to_entity_id` (both for `merge` only) | `graph` |
| `graph_api.concepts_v1` | `graph` | `concept_id`, `corpus_id`, `centroid`, `member_count`, `status`, `redirect_to`, `created_batch_seq`, `updated_batch_seq` (active growth run only) | `analytics`, `description`, `navigation` |
| `graph_api.chunk_concepts_v1` | `graph` | `chunk_id`, `concept_id`, `corpus_id`, `weight`, `activation` (a cosine or a scaled dictionary coefficient, 04 §7.2: rank and threshold on `weight`), `assigned_batch_seq` | `analytics`, `description`, `navigation` |
| `graph_api.concept_related_v1` | `graph` | `concept_lo`, `concept_hi`, `corpus_id`, `weight` | `analytics`, `description`, `navigation` |
| `graph_api.concept_redirects_v1` | `graph` | `from_concept_id`, `to_concept_id`, `corpus_id`, `kind` (`merge` or `split`), `epoch` (created in Stage 6, empty until consolidation writes it; PL-52) | `analytics`, `description`, `navigation` |
| `graph_api.entity_nodes_v1` | `graph` | `entity_id`, `corpus_id`, `mention_degree`, `name_degree`, `anchor_status`, `name_status`, `specificity`, `any_degree` | `analytics`, `description`, `navigation` |
| `graph_api.chunk_entities_v1` | `graph` | `chunk_id`, `entity_id`, `link_type`, `corpus_id`, `score` | `analytics`, `description`, `navigation` |
| `graph_api.entity_comention_v1` | `graph` | `entity_lo`, `entity_hi`, `corpus_id` | `analytics` (health report; PL-52), `navigation` |
| `graph_api.epochs_v1` | `graph` | `epoch`, `corpus_id`, `cause`, `through_batch_seq`, `growth_run`, `structural_profile`, `published_at`, `counts`, `thresholds` | all downstream |
| `graph_api.growth_runs_v1` | `graph` | `corpus_id`, `growth_run`, `growth_profile`, `applied_batch_seq`, `shifts` (the times its means moved), `script_means` (its own means under adaptive centring, 04 §3.3 step 3c; null: its profile's), `centring` (`prior_weight` and `pending_drift`, each the largest over the scripts; null without adaptive centring) (active growth run only) | `analytics`, `description`, `navigation` |
| `graph_api.epoch_changes_v1` | `graph` | `corpus_id`, `epoch`, `node_ref`, `change` (`created`, `members_changed`, `merged`, `split`, `status_changed`) | `description` |
| `analytics_api.runs_v1` | `analytics` | `run_id`, `corpus_id`, `based_on_epoch`, `status`, `current` (boolean), `analytics_profile`, `metrics`, `finished_at` | `description`, `navigation` |
| `analytics_api.communities_v1` | `analytics` | `run_id`, `community_id`, `corpus_id`, `level`, `parent_id`, `size` (concepts), `memberships` (the sum of its concepts' member counts: a chunk in several of them counts in each; PL-52), `status`, `born_run`, `last_run` (`run_id`, `parent_id`, `size` and `memberships` are null for a community with no kept run) | `description`, `navigation` |
| `analytics_api.community_members_v1` | `analytics` | `run_id`, `concept_id`, `corpus_id`, `community_id` (level 1) | `description`, `navigation` |
| `analytics_api.community_edges_v1` | `analytics` | `run_id`, `level`, `community_lo`, `community_hi`, `corpus_id`, `weight` | `description`, `navigation` |
| `analytics_api.supergraph_edges_v1` | `analytics` | `run_id`, `concept_lo`, `concept_hi`, `corpus_id`, `weight`, `w_semantic`, `w_entity` | `description`, `navigation` |
| `analytics_api.lineage_v1` | `analytics` | `run_id`, `ordinal`, `corpus_id`, `level`, `event` (`continuation`, `birth`, `expansion`, `contraction`, `merge`, `split`, `death`), `from_ids`, `to_ids`, `jaccard` | `description`, `navigation` |
| `analytics_api.health_reports_v1` | `analytics` | `run_id`, `layer`, `marker`, `corpus_id`, `value` | `navigation` (operators) |
| `description_api.passports_v1` | `description` | `node_ref`, `corpus_id`, `top_terms`, `top_entities`, `medoid_chunks`, `basis`, `passport_profile`, `updated_at`, `entity_profile` | `navigation` |
| `description_api.summaries_v1` | `description` | `node_ref`, `corpus_id`, `state`, `title`, `text`, `links`, `basis`, `summary_profile`, `generated_at`, `updated_at` (stamped on every change of the row; PL-58), `sources`, `upgradable` (06 §5; PL-138) | `navigation` |
| `pipeline_api.corpora_v1` | `coordinator` | `corpus_id`, `title`, `status`, `aliases` (text[]), `created_at` | all (`agent` reads this schema alone) |
| `pipeline_api.profiles_v1` | `coordinator` | `profile_id`, `kind`, `name`, `config`, `created_at` | all |
| `pipeline_api.corpus_profiles_v1` | `coordinator` | `corpus_id`, `kind`, `profile_id`, `bound_at` | all |
| `pipeline_api.jobs_v1` | `coordinator` | `job_id`, `corpus_id`, `job_type`, `scope`, `profile_id`, `ordering_key`, `sequence`, `status`, `attempt`, `max_attempts`, `available_at`, `input`, `result`, `error`, `campaign_id`, `correlation_id`, `created_at`, `started_at`, `finished_at` | `navigation` (operators), all workers |
| `pipeline_api.batch_progress_v1` | `coordinator` | `corpus_id`, `batch_seq`, `job_type`, `job_id`, `status`, `attempt`, `profile_id`, `started_at`, `finished_at` | `navigation` (operators) |
| `pipeline_api.events_v1` | `coordinator` | `corpus_id`, `event_seq`, `event_id`, `event_type`, `occurred_at`, `producer`, `subject`, `correlation_id`, `causation_id`, `payload` | `navigation` (operators), all workers |

Rules:

1. A consumer MUST NOT read a table outside an `*_api` schema. The database roles enforce it
   ([11 §6](11-deployment-operations-ssd.md#6-security)).
2. Only the owner writes to its schema. The single exception is the `pipeline` schema's functions for jobs and events
   ([09 §3](09-orchestration-messaging-ssd.md#3-interfaces)), which the service roles execute as the Caller column of
   [09 §3.1](09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service) allows.
3. A long read that must be consistent across several contracts (the analytics export, a layout build) runs in one
   `REPEATABLE READ` transaction and records the `epoch` it saw.
4. Every contract over corpus data exposes `corpus_id`, even where its key is unique across corpora, so that a
   consumer can filter by corpus and the planner can prune corpus partitions.
5. Per-run contracts (every `analytics_api` contract except `runs_v1`) return every kept run and carry `run_id`;
   `communities_v1` also returns, once, each community whose runs were all pruned, so an old id still resolves. A
   consumer names the run it reads: the run of its job, or the run `navigation` serves. Nothing reads "the current
   run" implicitly, because that pointer can move while a job runs; `runs_v1.current` is for display.
6. The consumers column is complete: a service reads an `*_api` schema only if a contract in it names the service, and
   the grants of [11 §5.1](11-deployment-operations-ssd.md#51-postgresql) follow it. "All" means every service; "all
   workers" every service that runs jobs: all but the coordinator and `agent`; "all downstream" `analytics`,
   `description` and `navigation`. `navigation` covers both its roles: the API's read-only `navigation_reader` and the
   layout worker's `navigation` (PL-59).

---

## 9. HTTP API conventions

| Aspect | Rule |
|---|---|
| Base path | `/v1/...`; a breaking change creates `/v2` next to it |
| Media type | `application/json`; streaming responses use `text/event-stream` |
| Corpus scope | `/v1/corpora/{corpus_id}/...` for every corpus-scoped resource; `{corpus_id}` may be a corpus alias, which the API resolves once at request entry through `pipeline_api.corpora_v1` and replaces by the `corpus_id` for the rest of the request; responses name the `corpus_id`. Exception: the coordinator's jobs are addressed by `job_id` (`/v1/jobs/...`, [09 §3](09-orchestration-messaging-ssd.md#3-interfaces)) |
| Idempotency | every `POST` that creates a resource or starts work accepts `Idempotency-Key` (≤ 128 characters); the same key from the same user with the same body returns the first response (a request answered with an error stores nothing, so the same key runs it again); with a different body or from another user, `409 conflict`. Each API keeps these records in its own schema. The summary request of [06 §6.1](../services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) is idempotent by its claim and takes no key (PL-88) |
| Pagination | `limit` (bounded per endpoint) and an opaque `cursor`; responses carry `next_cursor` or null |
| Bounded retrieval | every endpoint that returns graph structure enforces `max_nodes` and `max_edges` and reports `truncated: true` when it cut the result |
| Correlation | requests carry `traceparent` and MAY carry `X-Correlation-Id`; a missing correlation id is created at the first hop and returned in the response header |
| Caller identity between services | `Authorization: Bearer <service token>` and `X-Caller: <service id>`. `description`'s API is called by `navigation` only, with a service token both processes are given, and the reader's identity headers are forwarded for audit (PL-63) |
| User identity | [Proposed, provisional until O-5] the proxy forwards the verified subject in `X-User-Id` and the user's role claims in `X-User-Roles`, after removing both headers from the incoming request; an API accepts them only on its proxy-facing listener. Without an identity provider (development only), the proxy sets a fixed identity per role from its configuration, chosen by the bearer token the caller sends ([11 §6](11-deployment-operations-ssd.md#6-security)). Before the proxy is deployed (Stage 4), APIs listen on the loopback interface only and the caller sends both headers. [Proposed, PL-36] In the single-node Compose project the trust boundary is the project: the APIs publish no port, the proxy is the only way in from outside, and an API has one listener, which the project's other services also reach; a second listener per API is due with the first shared environment. `X-User-Roles` lists role names, separated by commas; until O-5 a role holds for every corpus ([11 §6](11-deployment-operations-ssd.md#6-security)) |
| Timestamps | RFC 3339, UTC |
| Freshness | read responses that depend on derived data carry `basis`: `{epoch, run_id?}`; `epoch` is null for a corpus that has no epoch, such as one without a `growth` profile (PL-33), and such a response carries no `ETag`. Navigation's graph reads carry one `ETag`, which also takes a digest of the served run and layout, the corpus's succeeded run, the bound passport and summary profiles, and the sums of the change stamps (`updated_at`) of the corpus's passports and of its summaries, so that it moves in whatever order the changes commit (PL-59, PL-80). An event that carries a basis keeps an integer epoch |
| Errors | section 7; the proxy's own refusals (no token, no route, upstream down, timeout) use the same body and carry `X-Correlation-Id` |

Endpoint tables are in the SSD of the service that exposes them: [02 §6](../services/02-ingestion-ssd.md#6-interfaces-and-contracts),
[06 §6](../services/06-description-reconciliation-ssd.md#6-interfaces-and-contracts),
[07 §6](../services/07-navigation-ssd.md#6-interfaces-and-contracts),
[08 §6](../services/08-llm-gateway-ssd.md#6-interfaces-and-contracts),
[09 §3](09-orchestration-messaging-ssd.md#3-interfaces),
[13 §6](../services/13-agent-ssd.md#6-interfaces-and-contracts).

---

## 10. Versioning and compatibility

| Artefact | Version carrier | Compatible change | Breaking change |
|---|---|---|---|
| Event | `.v<N>` suffix of `event_type` | adding an optional payload field | new `.v<N+1>` type; the producer publishes both for one release; consumers move; the old type is removed |
| Job input / result | `job_type` (no suffix) plus `profile_id` | adding an optional field | a new job type |
| HTTP API | `/v<N>` path prefix | adding an endpoint, an optional request field or a response field | new path prefix; both served for one release |
| Read contract | `_v<N>` suffix of the view or function | adding a column | a new view next to the old one |
| Profile | `profile_id` | — (immutable) | a new profile |
| JSON Schema files | `$id` with a version segment | as for the artefact they describe | as for the artefact they describe |

Consumers MUST ignore fields they do not know. Producers MUST NOT change the meaning or type of an existing field.

---

## 11. Validation

| Check | Where |
|---|---|
| Every event appended to the log validates against `events.schema.json` | `pipeline.publish_event` checks the envelope in every environment; the worker library validates the claimed job and the events it emits before it calls `complete_job`, when it is given a validator (tests and CI); contract tests in CI for every producer |
| Every job input validates against `jobs.schema.json`; a job result validates as the payload of its completion event in `events.schema.json` | contract tests in CI for the owner of the job type |
| Every `*_api` view exists with the listed columns | a schema contract test run against the migrated database in CI |
| HTTP APIs match their endpoint tables | OpenAPI documents generated from the service code and diffed against the committed contract (`llm-gateway.openapi.yaml`, `coordinator.openapi.yaml`, `ingestion.openapi.yaml`, `navigation.openapi.yaml`, `description.openapi.yaml` and `agent.openapi.yaml` are committed here; the OpenAPI document of every other HTTP API is committed at the start of the stage that introduces it, before its code). The diff covers the operations implemented so far, and the security schemes they name; an operation not yet implemented carries `x-implemented-in: <stage or milestone>` until it is |
| Names used in the SSDs exist in the catalogues of this document | `node tools/check-contract-names.mjs` (in this folder's parent: [`../tools/check-contract-names.mjs`](../tools/check-contract-names.mjs)) |

---

## 12. Open questions

| # | Question | Impact | Needed to resolve |
|---|---|---|---|
| C-1 | Is document-level access control required (per-document readers), or is corpus-level access enough? | adds an access attribute to `documents_v1` and `chunks_v1` and a filter to every read contract that returns chunk content | Decided by the owner (2026-12-06, PL-37): corpus-level access only in this version; a role holds for a whole corpus |
| C-2 | Are several corpora in one deployment a product requirement, or only a development convenience? | `corpus_id` is in every contract either way; the answer decides isolation testing and quotas | a requirement from the product owner |
| C-3 | Event retention and audit window | size of `pipeline.events` | an operational or compliance requirement |
