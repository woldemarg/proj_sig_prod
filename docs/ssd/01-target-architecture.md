# 01. Target Architecture and Service Decomposition

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | Service boundaries, responsibility allocation, dependencies, communication, data ownership, orchestration, infrastructure, rationale |
| **Normative for** | every service SSD (02–08) and infrastructure SSD (09–11) |
| **Depends on** | [00 System Architecture Overview](00-system-architecture-overview.md) for the assessment of the existing system; [10 Contracts](infrastructure/10-contracts-and-data-models.md) for names |

Evidence tags used in this document set: **[Existing]** verified in the prototype's code, **[Intended]** stated in the
scaling proposal, **[Proposed]** introduced by this design, **[Open]** not resolvable from the available evidence.
Everything in this document is [Proposed] unless tagged otherwise.

---

## 1. Architectural principles

| # | Principle | Consequence |
|---|---|---|
| P1 | **One owner per datum.** Each table has exactly one service that writes it. | Schema-per-service in PostgreSQL; database roles enforce it. |
| P2 | **State is the source of truth, events are the wake-up.** Work is discovered from committed state (sealed batches, change feeds, watermarks); an event only tells a consumer that there is something to look at. | A lost or repeated event cannot lose or duplicate work. |
| P3 | **Every stage is idempotent on a declared key.** | Jobs can be retried and replayed; recovery is "run it again". |
| P4 | **Long work is asynchronous and pulled.** A worker claims a job when it has capacity; nothing calls a processing service synchronously. | No runtime coupling between processing services; back-pressure is the queue. |
| P5 | **Order only where the mathematics needs it.** The latent growth, entity resolution and the structural build are serial per corpus; everything else is parallel. | One writer per corpus for the stateful stages; horizontal scaling for the stateless ones. |
| P6 | **Derived data names its basis.** Each derived artefact records the profile that produced it and the epoch or run it was computed from. | Staleness is computable, never guessed. |
| P7 | **Map browsing never calls processing services.** The navigation service reads published read contracts; only search (query embedding) and on-demand summaries make synchronous calls, and both degrade (section 5). | The interactive path stays up while the pipeline is busy or down. |
| P8 | **No infrastructure without a job to do.** A component is added when a requirement cannot be met without it. | PostgreSQL carries data, queue and event log; no broker, no second database, no workflow engine in the initial architecture. |
| P9 | **Parity before scale.** The production core first reproduces the prototype's graph on the prototype's corpus, then changes algorithms. | Every scaling change is measured against a known baseline. |

---

## 2. Evaluation of the initial decomposition

The task brief proposed seven services plus orchestration. The table records what the investigation changed and why.

| Proposed in the brief | Verdict | Target | Reason |
|---|---|---|---|
| 3.1 Document Ingestion and Chunking | kept | `ingestion` | Also owns chunk vectors and the lexical index: both are attributes of a chunk and gate its eligibility for downstream work. |
| 3.2 Entity Extraction and Resolution | kept as **one service, two worker roles** | `entity` | Extraction is stateless and GPU-bound; resolution is stateful and corpus-level. They scale differently but share one contract (surface form → entity) that changes as a unit, and resolution is the only consumer of raw mentions. [ADR 0004](adr/0004-entity-service-boundary.md). |
| 3.3 Knowledge Graph Construction and Enrichment | kept, **scope widened to the whole dual graph** | `graph` | The brief has no owner for the latent concept layer, which is the core of the existing system (lac: `v3_combined_graph/engine.py`). The dual graph is one consistency boundary: one service owns both layers and publishes epochs. [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md). |
| 3.4 Community Detection and Graph Analytics | kept | `analytics` | Runs on a dedicated in-memory projection, not on the operational tables. Also takes the topology health markers the prototype computes in-process. [ADR 0006](adr/0006-community-detection-on-analytical-projection.md). |
| 3.5 Model Relationship and Reconciliation | **scope established and renamed** | `description` | The evidence supports three readings of "model-related representations"; each is assigned an owner. The dedicated component owns the descriptive representations of graph nodes and their reconciliation. The owner confirmed it on 2026-12-07 (reading C, PL-50). [ADR 0009](adr/0009-model-relationship-and-reconciliation-scope.md). |
| 3.6 Graph Navigation and Visualization | kept as **backend service + separate front-end application** | `navigation` | Read-only API over published read contracts, plus the validated retrieval path (the bridge query), which has no other home. [ADR 0010](adr/0010-graph-navigation-and-visualisation.md). |
| 3.7 LLM Gateway | kept, **capabilities widened to chat and embeddings** | `llm-gateway` | Query-time retrieval needs the same embedding model as ingestion; the gateway is the one place that pins it. Entity extraction stays in-process. [ADR 0008](adr/0008-llm-gateway.md). |
| 3.8 Workflow Orchestration and Messaging | kept as **one small coordinator on PostgreSQL** | `coordinator` | A fixed pipeline with ordered stages needs central scheduling and one place to see progress; it does not need a broker or a workflow engine at the stated scale. [ADR 0003](adr/0003-orchestration-and-messaging.md). |

Net result: eight components, the same number as the brief, with two responsibilities the brief did not name (the
latent layer; node descriptions) given explicit owners. [Proposed, PL-165] A ninth, `agent`, answers questions over
the graph; the brief did not ask for it, and the owner added it on 2026-12-25
([ADR 0012](adr/0012-question-answering-agent.md)).

---

## 3. Services and responsibility allocation

Full definitions are in the service SSDs. This table is the summary every SSD must agree with.

| Service | Purpose | Owns (system of record) | Explicitly excluded |
|---|---|---|---|
| `ingestion` | Turn source documents into stable, embedded chunks grouped into sealed batches. | documents, versions, sections, chunks, chunk vectors, batches, the lexical and vector indexes | entity interpretation; concept assignment; any graph structure |
| `entity` | Decide which named things a text refers to. | mentions (by text hash), the entity registry, surface forms, redirects, the link-change feed | graph degrees, statuses, relations; thresholds |
| `graph` | Build and maintain the dual graph and publish its consistent states. | concepts, `ACTIVATES`, `RELATED_TO`, concept redirects; entity node statuses, `MENTIONS`, `NAMES`, `CO_MENTIONED`; epochs | text interpretation; communities; descriptions |
| `analytics` | Compute structures over the whole graph. | analytics runs, the attractor supergraph, communities and hierarchy, lineage, topology health reports | modifying the graph; descriptions; layout |
| `description` | Make nodes readable and keep those descriptions consistent with the graph. | term statistics, passports, summaries and their staleness | graph or community structure; serving the map |
| `navigation` | Serve bounded, read-only views of the graph and the validated retrieval path to the user interface. | layouts (a visualisation read model) | any write to another service's data; LLM generation |
| `agent` | Answer a reader's question by working through navigation's operations, and cite what was read. | sessions, turns and their notes | reading the graph or a text from the database; ranking; any write to another service's data |
| `llm-gateway` | Give every service one stable interface to chat and embedding models. | nothing (stateless) | prompts, business logic, caching of results |
| `coordinator` | Schedule jobs from events, track progress, retry, and keep the event log. | corpora, profiles, jobs, events, campaigns | any domain logic of a stage |

### 3.1 Where the two "interpretation versus persistence" lines run

The brief asks which service owns entity interpretation and which owns the graph structure.

| Question | Owner | Example |
|---|---|---|
| Which spans of a text are mentions? | `entity` (extractor role) | a span with a label and a score |
| Which mentions are the same entity? | `entity` (resolver role) | two surface forms, one `entity_id` |
| Which chunks contain a known surface form the extractor missed? | `entity` (resolver role, name projection) | a `name` link candidate |
| How many chunks hold an entity, and is it a singleton, a bridging anchor or a hub? | `graph` (structural role) | `anchor_status` |
| Which anchors are co-mentioned? | `graph` (structural role) | a `CO_MENTIONED` edge |
| Which concepts does a chunk activate, and how do concepts relate? | `graph` (latent role) | `ACTIVATES`, `RELATED_TO` |

The `entity` service hands over **link changes** (add or remove a `mention` or `name` link between a chunk and an
entity, plus entity merges). The `graph` service turns them into persisted edges, degrees, statuses and relations. For
the latent layer there is no separate interpreter: assigning a chunk to a concept moves the concept's centroid, so
interpretation and graph state cannot be separated without splitting one transaction.

---

## 4. Target service architecture

```mermaid
flowchart TB
    subgraph EDGE["Edge"]
        UI["Mind Map UI<br/>(static web app)"]
        PROXY["Reverse proxy<br/>authentication"]
    end

    subgraph ONLINE["Online services"]
        NAV["navigation-api"]
        DESC_API["description-api"]
        ING_API["ingestion-api"]
        COORD["coordinator<br/>scheduler + ops API"]
        AGENT["agent-api"]
        GW["llm-gateway"]
    end

    subgraph WORKERS["Workers (pull jobs)"]
        ING_W["ingestion-worker"]
        ENT_X["entity-extractor<br/>(GPU)"]
        ENT_R["entity-resolver"]
        GR_L["graph-latent"]
        GR_E["graph-epochs"]
        GR_S["graph-structural"]
        AN_W["analytics-worker"]
        DESC_W["description-worker"]
        NAV_W["navigation-layout"]
    end

    subgraph DATA["PostgreSQL (one cluster, one schema per service)"]
        S_ING[("ingestion")]
        S_ENT[("entity")]
        S_GR[("graph")]
        S_AN[("analytics")]
        S_DESC[("description")]
        S_NAV[("navigation")]
        S_AGENT[("agent")]
        S_PIPE[("pipeline<br/>jobs + events")]
    end

    BLOB[("Blob store<br/>source files")]
    MODELS["Model endpoints<br/>(hosted or local)"]

    UI --> PROXY
    PROXY --> NAV
    PROXY --> ING_API
    PROXY --> COORD
    PROXY --> AGENT
    NAV -->|"on-demand summary"| DESC_API
    NAV -->|"query embedding"| GW
    DESC_API -->|"chat"| GW
    DESC_W -->|"chat"| GW
    ING_W -->|"embeddings"| GW
    GW --> MODELS

    ING_API --> S_ING
    ING_W --> S_ING
    ING_W --> BLOB
    ING_API --> BLOB
    ENT_X --> S_ENT
    ENT_R --> S_ENT
    GR_L --> S_GR
    GR_E --> S_GR
    GR_S --> S_GR
    AN_W --> S_AN
    DESC_W --> S_DESC
    DESC_API --> S_DESC
    NAV_W --> S_NAV
    AGENT --> S_AGENT
    NAV -.->|"read contracts"| DATA
    COORD --> S_PIPE
    WORKERS -.->|"claim, heartbeat, complete"| S_PIPE
```

Solid arrows are writes or synchronous calls; dotted arrows are reads through read contracts and job operations. Every
worker also reads the read contracts of the services upstream of it (section 5); those arrows are omitted for
legibility and listed in the dependency table.

---

## 5. Service dependency map

```mermaid
flowchart LR
    ING["ingestion"] --> ENT["entity"]
    ING --> GR["graph"]
    ENT --> GR
    GR --> AN["analytics"]
    GR --> DESC["description"]
    AN --> DESC
    ING --> DESC
    ENT --> DESC
    AN --> NAV["navigation"]
    GR --> NAV
    DESC --> NAV
    ING --> NAV
    ENT --> NAV
    GW["llm-gateway"] -.-> ING
    GW -.-> DESC
    GW -.-> NAV
    COORD["coordinator"] -.-> ING
    COORD -.-> ENT
    COORD -.-> GR
    COORD -.-> AN
    COORD -.-> DESC
    COORD -.-> NAV
```

An arrow `A --> B` means "B reads A's data" (a data dependency, upstream to downstream). Dotted arrows are runtime
dependencies on a shared capability. The data graph is acyclic. Reads of the `pipeline_api` registry (corpora, aliases,
profiles, bindings, jobs) are left out of the map: every service may make them, and they carry configuration and
progress, not derived data.

| Consumer | Data dependencies (read contracts) | Synchronous runtime dependencies | Behaviour when the synchronous dependency is down |
|---|---|---|---|
| `ingestion` | — | `llm-gateway` (embeddings), blob store | documents stay in `processing`; jobs retry with back-off |
| `entity` | `ingestion` | — (the extractor model is in-process) | — |
| `graph` | `ingestion`, `entity` | — | — |
| `analytics` | `graph` | — | — |
| `description` | `graph`, `analytics`, `ingestion`, `entity` | `llm-gateway` (chat) for Tier-1 and Tier-2 only | passports (Tier-0) are still produced; summaries stay `absent` or `stale` |
| `navigation` | all `*_api` schemas | `llm-gateway` (query embedding) for search only; `description-api` for on-demand summaries only | map browsing unaffected; search falls back to lexical ranking; summary requests return the passport with `summary.state` unchanged |
| `coordinator` | `ingestion_api.batches_v1` | — | — |
| `agent` | — (the registry of `pipeline_api` alone) | `navigation-api` and `llm-gateway` (chat) for a turn, from the package that builds it | sessions are listed and read; a turn is refused |

Two candidate cycles were found and removed:

1. **Entity resolution wants "graph neighbourhood overlap"** as a merge criterion [Intended, proposal §3]. Reading the
   graph from the `entity` service would close a loop `entity → graph → entity`. The resolver computes the same signal
   from its own data: the entities that co-occur in the same texts, taken from the mention store
   ([03 §7.3](services/03-entity-ssd.md#73-resolution)).
2. **The proposal's "local selectivity" rule** lets an entity that is a hub globally keep a bridging role inside one
   community [Intended, proposal §3]. Feeding community results back into the structural build would close a loop
   `graph → analytics → graph`. If the rule is adopted, it is computed by `analytics` as an additional edge set that
   `navigation` reads; it does not change `anchor_status` ([05 §12](services/05-analytics-ssd.md#12-open-questions-and-decisions)).

---

## 6. Communication patterns

Four kinds of interaction, each with one mechanism.

| Kind | Meaning | Mechanism | Completion semantics |
|---|---|---|---|
| **Command** | "do this work" | a job in the queue (`pipeline.jobs`); for user-initiated commands, an HTTP `POST` that creates the job and returns `202` with a resource to poll | the job reaches `succeeded` or `dead` |
| **Event** | "this happened" | a row in the event log (`pipeline.events`), appended in the transaction that made it true | none: an event needs no answer |
| **Query** | "give me data" | between services: a read contract (`*_api` view or function); from the user interface: an HTTP `GET` on `navigation-api` | the result set |
| **Result** | "the work finished, with this outcome" | the `result` of a job; published as the job's completion event | — |

Uniform rules, not repeated per interaction: every message carries `correlation_id` and `causation_id`
([10 §2](infrastructure/10-contracts-and-data-models.md#2-core-identifiers)); versioning follows
[10 §10](infrastructure/10-contracts-and-data-models.md#10-versioning-and-compatibility); errors follow
[10 §7](infrastructure/10-contracts-and-data-models.md#7-error-model); job retries follow
[09 §4](infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle).

### 6.1 Interaction catalogue

| # | Producer → Consumer | Kind | Purpose | Mechanism and contract | Idempotency | Timeout / retry |
|---|---|---|---|---|---|---|
| I-01 | client → `ingestion` | command | register a document | `POST /v1/corpora/{c}/documents` → `202` | `Idempotency-Key`; natural key (`external_id`, `content_hash`) | client retries on `5xx`, `429` |
| I-02 | `ingestion-api` → `ingestion-worker` | command | process a document version | job `ingestion.process_document` | natural keys of sections and chunks | job retry policy |
| I-03 | `ingestion` → `llm-gateway` | query | embed chunk texts | `POST /v1/embeddings`, `input_type = passage` | pure function of (route, texts) | caller deadline; caller retries `retryable` errors |
| I-04 | `ingestion` → all | event | a batch is sealed | `ingestion.batch.sealed.v1` | `batch_seq` unique per corpus | — |
| I-05 | `coordinator` → `entity` | command | extract mentions of a batch | job `entity.extract` | mention key (`text_hash`, `extractor_profile`) | job retry policy |
| I-06 | `coordinator` → `entity` | command | resolve a batch and project names | job `entity.resolve` (ordered) | resolved-batch marker; change feed keyed by `change_seq` | job retry policy |
| I-07 | `entity` → `graph` | query | read link changes | `entity_api.link_changes_v1` from the consumer's offset | consumer offset stored with the applied changes | — |
| I-08 | `coordinator` → `graph` | command | grow the latent layer by one batch | job `graph.grow_latent` (ordered) | applied-batch marker in the same transaction as the growth | job retry policy |
| I-09 | `coordinator` → `graph` | command | apply link changes | job `graph.build_structural` (ordered) | applied `change_seq` watermark | job retry policy |
| I-10 | `coordinator` → `graph` | command | publish an epoch | job `graph.publish_epoch` | epoch unique per (`corpus_id`, `through_batch_seq`, `cause`, causation) | job retry policy |
| I-11 | `graph` → all | event | a consistent graph state exists | `graph.epoch.published.v1` | `epoch` unique per corpus | — |
| I-12 | `coordinator` → `analytics` | command | detect communities on an epoch | job `analytics.detect_communities` (coalesced) | run key (`based_on_epoch`, `analytics_profile`) | job retry policy |
| I-13 | `analytics` → `graph` | query | export the graph at an epoch | `graph_api.*` in one `REPEATABLE READ` transaction | read-only | statement timeout |
| I-14 | `analytics` → all | event | a run is complete | `analytics.run.completed.v1` | `run_id` | — |
| I-15 | `coordinator` → `description` | command | refresh passports, reconcile summaries | jobs `description.refresh_concepts`, `description.refresh_communities` | one passport row per `node_ref`; skipped when it is already on the job's basis and profile | job retry policy |
| I-16 | `coordinator` → `description` | command | pre-generate summaries | job `description.prewarm` | one summary row per `node_ref`; only `absent` and `stale` summaries are generated; one claim per node | job retry policy; per-node failures do not fail the job |
| I-17 | `description` → `llm-gateway` | query | generate a summary | `POST /v1/chat/completions` (optionally streamed) | the claim on the summary row; a repeated call overwrites the same row | caller deadline; caller retries `retryable` errors |
| I-18 | `coordinator` → `navigation` | command | compute a layout for a run | job `navigation.build_layout` | layout key (`run_id`, `layout_profile`) | job retry policy |
| I-19 | user interface → `navigation` | query | browse, expand, search | `GET`/`POST /v1/corpora/{c}/...` | read-only | request timeout at the proxy |
| I-20 | `navigation` → `description-api` | command + result | summary on demand | `POST /v1/corpora/{c}/nodes/{ref}/summary` (server-sent events) | one claim per node across requests and pre-warming | request deadline; no automatic retry |
| I-21 | `navigation` → `llm-gateway` | query | embed a question | `POST /v1/embeddings`, `input_type = query` | pure | short deadline; on failure, lexical fallback |
| I-22 | operator → `coordinator` | command | retry, cancel, start a campaign; register profiles, bind them, switch aliases (`admin`) | `POST`/`PUT /v1/...` on the ops API | `Idempotency-Key` | — |
| I-23 | every worker → `coordinator` | command + result | claim, heartbeat, complete, fail a job | `pipeline` functions | lease owner check | lease expiry |
| I-24 | operator → `ingestion` | command | seal a batch now | `POST /v1/corpora/{c}/batches:seal` | the open batch is sealed once | — |

No processing service calls another processing service synchronously. The only synchronous calls are to the
`llm-gateway` (a shared capability) and from `navigation` to `description-api` (two online services, user-driven).

---

## 7. Data ownership

```mermaid
flowchart LR
    subgraph ingestion_s["schema ingestion · writer: ingestion"]
        D1["documents, document_versions"]
        D2["sections, chunks"]
        D3["chunk_vectors"]
        D4["batches, batch_chunks"]
    end
    subgraph entity_s["schema entity · writer: entity"]
        E1["mentions (text_hash, extractor_profile)"]
        E2["entities, forms, redirects"]
        E3["link_changes (change feed), links"]
    end
    subgraph graph_s["schema graph · writer: graph"]
        G1["concepts, chunk_concepts, concept_related, concept_redirects"]
        G2["entity_nodes, chunk_entities, entity_comention"]
        G3["epochs, epoch_changes, growth_log"]
    end
    subgraph analytics_s["schema analytics · writer: analytics"]
        A1["runs, supergraph_edges"]
        A2["communities, members, community_edges, lineage"]
        A3["health_reports"]
    end
    subgraph description_s["schema description · writer: description"]
        P1["term_stats, passports"]
        P2["summaries"]
    end
    subgraph navigation_s["schema navigation · writer: navigation"]
        N1["layouts, layout_nodes, served"]
    end
    subgraph pipeline_s["schema pipeline · writer: coordinator"]
        C1["corpora, corpus_aliases, profiles, corpus_profiles"]
        C2["jobs, events, campaigns, consumer_cursors, timers"]
    end

    ingestion_s -->|read| entity_s
    ingestion_s -->|read| graph_s
    entity_s -->|read| graph_s
    graph_s -->|read| analytics_s
    graph_s -->|read| description_s
    analytics_s -->|read| description_s
    analytics_s -->|read| navigation_s
```

| Data category | System of record | Sole writer | How others access it | Invalidated and rebuilt when |
|---|---|---|---|---|
| Source files | blob store (or the customer's own store, by reference) | `ingestion` | by `source_uri`, through `ingestion` only | never rebuilt; a changed file is a new document version |
| Document metadata, versions | `ingestion.documents`, `document_versions` | `ingestion` | `ingestion_api.documents_v1` | — |
| Sections, chunks | `ingestion.sections`, `chunks` | `ingestion` | `ingestion_api.chunks_v1`, `sections_v1` | `chunking` profile changes: rebuild into a new corpus ([09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) |
| Chunk vectors | `ingestion.chunk_vectors` | `ingestion` | `ingestion_api.chunk_vectors_v1`, `dense_search_v1` | `embedding` profile changes: rebuild into a new corpus |
| Chunk windows | `ingestion.chunk_windows` | `ingestion` | `ingestion_api.chunk_windows_v1`, `window_search_v1` | `windows` profile changes, or a chunk is sealed or retired: the windows' command ([02 §7.8](services/02-ingestion-ssd.md#78-the-windows-of-a-corpus)) |
| Mentions | `entity.mentions` | `entity` | not exposed (internal to `entity`) | `extractor` profile changes: re-extraction campaign |
| Entities, forms, redirects | `entity.entities`, `forms`, `redirects` | `entity` | `entity_api.entities_v1`, `forms_v1` | `resolution` profile changes: re-resolution campaign from stored mentions |
| Link changes | `entity.link_changes` | `entity` | `entity_api.link_changes_v1` | regenerated from mentions and the registry on request |
| Latent layer | `graph.concepts`, `chunk_concepts`, `concept_related`, `concept_redirects` | `graph` | `graph_api.concepts_v1` and related views | `growth` profile changes: shadow rebuild by ordered replay, then pointer switch |
| Structural and name layers | `graph.entity_nodes`, `chunk_entities`, `entity_comention` | `graph` | `graph_api.entity_nodes_v1` and related views | `structural` profile changes: in-place recomputation; link changes: incremental |
| Epochs | `graph.epochs`, `epoch_changes` | `graph` | `graph_api.epochs_v1`, `epoch_changes_v1` | — (append-only) |
| Communities, hierarchy, lineage | `analytics.*` | `analytics` | `analytics_api.*` | a new epoch (by policy) or a new `analytics` profile: a new run |
| Passports | `description.passports` | `description` | `description_api.passports_v1` | membership of the node changed, or a new `passport` profile |
| Summaries | `description.summaries` | `description` | `description_api.summaries_v1` | marked `stale` on membership drift, lineage events or a new `summary` profile; regenerated lazily |
| Layouts | `navigation.layouts` | `navigation` | served by `navigation-api` | a new analytics run or `layout` profile |
| Jobs, events, profiles, corpora | `pipeline.*` | `coordinator` (other services through `pipeline` functions only) | `pipeline_api.*` | — |

### 7.1 Cross-service consistency

| Mechanism | Guarantees | Used between |
|---|---|---|
| **Sealed batch** | an immutable set of chunk additions and retirements with a gapless sequence number | `ingestion` → `entity`, `graph` |
| **Change feed with consumer offset** | every link change is applied exactly once, in order | `entity` → `graph` |
| **Epoch** | a point at which both graph layers have applied the same batches; downstream work names the epoch it used | `graph` → `analytics`, `description`, `navigation` |
| **Basis stamp** | every derived artefact records the epoch or run and the profile it was computed from | all derived data |
| **Staleness flag** | derived text that may no longer match its node is served with a flag and regenerated on demand | `description` |
| **Redirects** | references to a merged or split node resolve to its successors | `entity`, `graph`, `analytics` (lineage) |

Cross-service consistency is eventual and observable: for any corpus, `pipeline_api.batch_progress_v1` and
`graph_api.epochs_v1` state exactly how far each stage has got. Within one service, a batch is applied in one
transaction or behind an applied-marker, so a reader never sees half a batch.

### 7.2 Provenance

| Question | Answer in the data |
|---|---|
| Which document does this chunk come from? | `chunks.document_id`, `document_version`, `ordinal`, character offsets |
| Why does this entity exist? | `mentions` rows by `text_hash` with span offsets, label, score, `extractor_profile`; `forms` rows with the resolution decision |
| Why are these two anchors related? | the chunks in which both appear: `chunk_entities` joined on `chunk_id` |
| Why is this chunk in this concept? | `chunk_concepts.activation`, `assigned_batch_seq`; the growth log of that batch |
| Which state was this community computed from? | `runs.based_on_epoch`, `analytics_profile` |
| What was this summary written from? | `summaries.basis` and `members_sketch` (the passport it was written from), `summary_profile`, `generated_at`, token usage |

---

## 8. Orchestration strategy

The pipeline is a fixed graph of stages. The coordinator holds it as a **trigger table**: when an event of a given
type appears in the log, enqueue a job of a given type. This is the only place where the workflow is defined. A
rule fires only for a corpus with a bound profile of its job's kind
([09 §6](infrastructure/09-orchestration-messaging-ssd.md#6-scheduling)).

| When this event is appended | The coordinator enqueues | Policy |
|---|---|---|
| `ingestion.batch.sealed.v1` | `entity.extract` (batch) and `graph.grow_latent` (batch) | extract: parallel; grow: ordered by `batch_seq` |
| `entity.batch.extracted.v1` | `entity.resolve` (batch) | ordered by `batch_seq` |
| `entity.batch.resolved.v1` | `graph.build_structural` (through `through_change_seq`; batch, or corpus for a consolidation or a `reresolve`) | ordered by `through_change_seq` |
| `graph.latent.grown.v1` and `graph.structural.built.v1` for the same batch | `graph.publish_epoch` (batch) | join; ordered; while no `structural` profile is bound (Stage 2), the latent event alone ([04 §7.5](services/04-graph-ssd.md#75-epoch-publication)) |
| `graph.latent.grown.v1` or `graph.structural.built.v1` with a `cause` other than `batch` (`consolidation`, `threshold_sweep`, `rebuild`, `reresolve`) | `graph.publish_epoch` (corpus, the same cause; the key's highest sequence) | ordered; a campaign's switch event leads here to the epoch that closes the campaign, a job of the campaign; events of campaign jobs take no part in the batch join, and `pipeline.campaign.completed.v1` starts no job ([09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns); PL-22) |
| `graph.epoch.published.v1` | `analytics.detect_communities` (epoch), if the run policy says so; `description.refresh_concepts` (epoch) | both coalesced |
| `analytics.run.completed.v1`, and `description.passports.updated.v1` with `scope = concepts` whose `basis` is at or beyond the run's `based_on_epoch` | `description.refresh_communities` (run) | join: fires on whichever of the two arrives second; community passports are built from concept passports |
| `description.passports.updated.v1` with `scope = communities` | `navigation.build_layout` (run); `description.prewarm` (run), if a `summary` profile is bound and the corpus is settled | the layout follows the passports, so a run reaches the map with its titles; [Proposed, PL-107] the pre-warm waits for a settled corpus ([09 §6.1](infrastructure/09-orchestration-messaging-ssd.md#61-trigger-rules)) |
| `ingestion.load.completed.v1` | `description.prewarm` (the newest run with community passports), if a `summary` profile is bound and the corpus is settled | [Proposed, PL-107] whichever of a load's end and its last run's passports comes second asks; the run's key keeps it to one |
| timer (from Stage 5) | `entity.consolidate`, `graph.consolidate_concepts` | per-corpus schedule in `pipeline.timers`; skipped while the same ordering key has queued or running work; the job takes the key's highest sequence, so the next batch waits for it |

```mermaid
flowchart LR
    SEAL(["batch sealed"]) --> EX["entity.extract"]
    SEAL --> GL["graph.grow_latent"]
    EX --> RES["entity.resolve"]
    RES --> GS["graph.build_structural"]
    GL --> PE["graph.publish_epoch"]
    GS --> PE
    PE --> AN["analytics.detect_communities"]
    PE --> RC["description.refresh_concepts"]
    AN --> RCM["description.refresh_communities"]
    RC --> RCM
    RCM --> LAY["navigation.build_layout"]
    RCM --> PW["description.prewarm"]
    LOAD(["load completed"]) --> PW
```

What runs concurrently: the entity branch (`extract` → `resolve` → `build_structural`) and the latent branch
(`grow_latent`) of one batch are independent and run in parallel; extraction of several batches runs in parallel;
`refresh_concepts` does not wait for analytics. What waits: `refresh_communities` waits for both the run and the
concept passports of the run's epoch; the layout waits for the community passports. What is serial: `grow_latent`, `resolve` and `build_structural` each process
the batches of one corpus in order.

A campaign's events are evaluated by the same table, except the closing event of a `repassport`, which starts no job;
every job derived from one, up to the campaign's last, carries the campaign, and while a campaign is open its corpus's
other events wait. The details (leases, retries, dead jobs, campaigns) are in
[09](infrastructure/09-orchestration-messaging-ssd.md).

---

## 9. End-to-end processing workflow

### 9.1 Normal flow: one document to an explorable graph

```mermaid
sequenceDiagram
    autonumber
    actor Client as Curator or source system
    participant ING as ingestion
    participant GW as llm-gateway
    participant CO as coordinator
    participant ENT as entity
    participant GR as graph
    participant AN as analytics
    participant DE as description
    participant NAV as navigation
    actor User as Analyst

    Client->>ING: POST document (202, document_id)
    ING->>CO: enqueue ingestion.process_document
    ING->>ING: fetch, parse, normalise, chunk
    ING->>GW: POST embeddings (passage)
    GW-->>ING: vectors
    ING->>CO: complete job, event document.ready
    ING->>CO: sealing policy met, event batch.sealed (batch_seq N)

    par entity branch
        CO->>ENT: job entity.extract (batch N)
        ENT->>ENT: mentions for texts not in the cache
        ENT->>CO: complete, event batch.extracted
        CO->>ENT: job entity.resolve (batch N, ordered)
        ENT->>ENT: resolve forms, project names, append link changes
        ENT->>CO: complete, event batch.resolved (through_change_seq)
        CO->>GR: job graph.build_structural (ordered)
        GR->>GR: apply link changes, degrees, statuses, co-mention
        GR->>CO: complete, event structural.built
    and latent branch
        CO->>GR: job graph.grow_latent (batch N, ordered)
        GR->>GR: assign, EMA, mint, trust region, RELATED_TO
        GR->>CO: complete, event latent.grown
    end

    CO->>GR: job graph.publish_epoch (batch N)
    GR->>CO: complete, event epoch.published (epoch E)

    par
        CO->>DE: job description.refresh_concepts (epoch E)
        DE->>CO: complete, event passports.updated (concepts)
    and
        CO->>AN: job analytics.detect_communities (epoch E, by policy)
        AN->>AN: export supergraph, Leiden hierarchy, lineage
        AN->>CO: complete, event run.completed (run R)
    end

    CO->>DE: job description.refresh_communities (run R), after both events above
    DE->>CO: complete, event passports.updated (communities)
    CO->>NAV: job navigation.build_layout (run R)
    NAV->>NAV: layout, switch the served run
    NAV->>CO: complete, event layout.built

    User->>NAV: GET map, expand node, search
    NAV-->>User: bounded subgraph with basis (epoch E, run R)
    User->>NAV: request summary of a node
    NAV->>DE: POST summary (stream)
    DE->>GW: POST chat completion
    GW-->>DE: tokens
    DE-->>NAV: tokens, then stored summary
    NAV-->>User: summary
```

### 9.2 Answers to the workflow questions of the brief

| Question | Answer |
|---|---|
| Which events or state changes trigger downstream processing? | The trigger table in section 8. The state changes behind the events are: a sealed batch, an advanced link-change high-water mark, an applied batch per graph layer, a published epoch, a completed run. |
| Which operations are synchronous and which asynchronous? | Synchronous: document registration (returns `202`), all `navigation` reads, embedding and chat calls to the gateway, on-demand summaries. Asynchronous (jobs): everything else. |
| How does a service discover work that has not been completed? | By claiming jobs of its types. Each job names its scope; inside the job the worker computes the remaining work from state: chunks of the batch without a mention row, link changes above its offset, batches above its applied marker. A missed event cannot hide work, because the coordinator re-derives missing jobs from the event log and the ledger ([09 §6](infrastructure/09-orchestration-messaging-ssd.md#6-scheduling)). |
| How is progress tracked? | `pipeline_api.batch_progress_v1` (job state per batch and stage), `graph_api.epochs_v1` (how far the graph has got), `analytics_api.runs_v1` (what the communities are based on), document states in `ingestion_api.documents_v1`. |
| How do services recover from partial failures? | A worker that dies loses its lease; the job returns to `queued` and is repeated. Each stage is idempotent on its key, or guards a non-idempotent step with an applied-marker written in the same transaction (section 9.4). |
| How is duplicate execution prevented from producing inconsistent results? | Unique idempotency keys on jobs; natural keys with upserts on data; applied-markers and offsets for the ordered, stateful stages; deterministic event ids. |
| How do graph updates invalidate or trigger dependent structures? | A published epoch triggers the concept passport refresh and, by policy, an analytics run. A run produces lineage; lineage and membership drift mark summaries `stale`; a new run triggers a new layout. Nothing downstream is deleted before its replacement exists. |
| How is reprocessing handled when content, extraction logic, algorithms or models change? | By profile kind: see the "invalidated and rebuilt when" column in section 7 and [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns). |
| How can new documents be processed without rebuilding the whole graph? | A batch touches only: its own chunks; the concepts those chunks join or mint, and the `RELATED_TO` edges of concepts that are new or moved; the entities those chunks mention, and the co-mention edges of those entities; and, for corpus-relative thresholds, the entities whose status flips because the corpus grew. |

### 9.3 Alternative flow: incremental update of a changed document

1. The client registers the document again with the same `external_id` and a different `content_hash`.
2. `ingestion` creates version *n + 1* and processes it. When it is `ready`, version *n* becomes `superseded`.
3. The next sealed batch lists the chunks of version *n + 1* as `add` and the chunks of version *n* as `retire`.
4. `entity.extract` extracts only texts whose `text_hash` has no mention row. Unchanged paragraphs cost nothing.
5. `entity.resolve` emits `remove` link changes for retired chunks and `add` for new ones.
6. `graph.build_structural` applies them; degrees fall and rise; statuses are re-evaluated for the touched entities.
7. `graph.grow_latent` removes the memberships of retired chunks, decrements the member counts and assigns the new
   chunks. Centroids are not moved back ([04 §7.4](services/04-graph-ssd.md#74-retirement-of-chunks)).
8. The epoch, and everything after it, proceeds as in the normal flow.

### 9.4 Alternative flow: failure and recovery

| Failure | What is left behind | Recovery |
|---|---|---|
| A worker crashes in the middle of a job | uncommitted work is rolled back; committed partial work (for example mention rows for part of a batch) remains | the lease expires; the job is claimed again; the worker skips what its keys show as done |
| A worker commits its data but crashes before completing the job | data present, job still `running` | the lease expires; the repeated job finds the applied-marker (ordered stages) or finds nothing left to do (keyed stages) and completes; the completion event has the same deterministic `event_id` |
| A job fails with a retryable error | job `failed`, then `queued` with back-off | automatic, up to `max_attempts` |
| A job fails permanently | job `dead`; `pipeline.job.dead.v1` | operator action. For an ordered stage, later batches of that corpus wait at that stage; other stages and other corpora continue. |
| The gateway or a model endpoint is down | embedding or summary calls fail | ingestion jobs retry; passports are unaffected; summaries stay `absent` or `stale`; navigation search falls back to lexical ranking |
| The analytics worker fails mid-run | run `failed`; the previous run stays current | the job is retried; readers keep the previous run and its basis |
| The database is restored from a backup | all schemas return to one consistent point | workers resume from the ledger; no cross-store reconciliation is needed, because jobs, events and data are in one cluster |
| One poisoned item (a chunk that crashes the extractor) | recorded in the owning service's failure table | the job completes and reports `items_failed`; above the profile's failure-ratio limit the job fails instead |

### 9.5 Alternative flow: reprocessing

Covered in [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns). In short: changes that
alter chunk identity or the vector space build a new corpus beside the old one and switch a corpus alias; changes to
extraction, resolution, thresholds, analytics, passports and summaries run as campaigns inside the corpus; the latent
layer is regrown in a shadow growth run by deterministic replay and switched atomically.

---

## 10. Infrastructure components

| Component | Responsibility | Why it is needed | Why nothing simpler |
|---|---|---|---|
| **PostgreSQL** (one cluster) with a vector extension and a lexical index (built-in full-text search with a BM25 score computed in SQL, O-3) | system of record for all schemas; vector and lexical search; job queue; event log | [Intended] the proposal's unified core; one transactional store makes batch application, job completion and event publication atomic | the prototype's files and in-memory arrays do not survive scale (see [00 §4](00-system-architecture-overview.md#4-limitations-of-the-current-implementation)) |
| **Blob store** | raw source files and parsed intermediate text | hundreds of gigabytes of source files do not belong in the database | a mounted volume satisfies the requirement on a single node; an S3-compatible store is required when workers run on several nodes |
| **Model endpoints** behind the gateway | embeddings and chat | models are a replaceable dependency | — |
| **Reverse proxy** | TLS, authentication, routing to the three public APIs | one entry point | — |
| **Telemetry collector and backends** | logs, metrics, traces | operations | — |
| **MLflow**, with a chat provider [Proposed, PL-195] | what a chat model was given and what it answered, call by call | the prompts are rebuilt between calls and kept nowhere else; why a text came out as it did is not told by its row | log lines may not hold text, and nobody reads a prompt of 100,000 characters in one |

Not introduced, with the condition that would change the decision:

| Component | Not needed because | Reconsider when |
|---|---|---|
| Message broker | events are coarse (per document, batch, epoch, run); all producers and consumers already share one database; the log in PostgreSQL gives ordering and atomic publication | services move to separate database clusters; external systems must subscribe; event volume makes the per-corpus append lock a bottleneck |
| Workflow engine | the workflow is one static trigger table with two ordering rules | workflows become user-defined, branch on human approval, or span systems outside this deployment |
| Graph database | the validated queries are one- and two-hop expansions; the prototype's database round trip was slower than in-process expansion (9 ms against 0.3 ms at p50; lac: `docs/v4-entity-bridges/query.md`) and the store was only ever a mirror | interactive traversals deeper than two or three hops become a requirement and bounded SQL does not meet the latency measured in the pilot |
| In-database graph extension | no independent benchmark exists and each connection holds a private copy of the compiled graph [Intended, with the proposal's own caveat] | the Stage 9 pilot shows relational expansion missing its latency budget |
| Separate vector database | the proposal's own sizing keeps up to 10–50 million chunks on one PostgreSQL node | the corpus exceeds that range, or a customer already operates a vector store (overlay mode: [02 §12](services/02-ingestion-ssd.md#12-open-questions-and-decisions)) |
| Cache server | read models are tables; HTTP caching with the epoch as validator covers the map | measured read latency requires it |

---

## 11. Scalability profile

| Stage | Bound by | Scaling unit | Independent scaling useful? | Known bottleneck |
|---|---|---|---|---|
| Parse and chunk | CPU | `ingestion-worker` replicas | yes | parser throughput on scanned or complex files [Open: no parser is chosen] |
| Embed | GPU at the model endpoint; network | model endpoint replicas; request batch size | yes, at the endpoint | bulk embedding over HTTP adds serialisation cost; to be measured |
| Extract mentions | GPU | `entity-extractor` replicas, one per GPU | yes | [Existing] about 20 chunks per second on a laptop GPU at batch size 16 (lac: `docs/v4-entity-bridges/mentions.md`) |
| Resolve and project | CPU, database I/O | one resolver per corpus | no (serial per corpus) | retro-projection of new forms onto old chunks |
| Grow the latent layer | CPU, memory (centroid matrix and its neighbour index) | one writer per corpus | no (serial per corpus) | [Existing] two dense K×K computations per batch (section 12) |
| Build the structural layer | database I/O | one writer per corpus | no | status sweeps when corpus-relative thresholds move |
| Detect communities | CPU, memory | one worker; runs are coalesced | yes, isolated from everything else | export and write-back of the supergraph |
| Passports | database I/O, CPU | `description-worker` replicas, one passport job per corpus at a time | across corpora | term statistics over large nodes |
| Summaries | network (LLM), GPU at the endpoint | concurrency limit per gateway route | yes, at the endpoint | provider rate limits |
| Navigation | database reads, memory | `navigation-api` replicas (stateless) | yes | wide expansions around hubs; bounded by `max_nodes` |

No throughput, latency or capacity target is set by this document. The targets that exist are the acceptance gates the
proposal states for its phases; they are quoted, with their source, in the
[roadmap](12-implementation-roadmap.md). Every other figure must come from benchmarking in the stage that introduces
the component; the metrics to establish are listed in
[11 §8](infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks).

---

## 12. Gaps between the proposal and the code that the design closes

| Finding | Evidence | Design response |
|---|---|---|
| A second dense K×K computation per batch, not listed in the proposal's audit | lac: `v3_combined_graph/engine.py`, `compute_adaptive_threshold` computes all centroid–centroid cosines to take a percentile | sample-based or index-based percentile estimate in the scale profile ([04 §7.2](services/04-graph-ssd.md#72-latent-growth)) |
| The embedding journal is rewritten in full on every append | lac: `v2_orchestrator/chunk_journal.py`, `_append_embeddings` | vectors are rows in `ingestion.chunk_vectors` |
| Stored vectors carry no model identity | lac: `embeddings_meta.json` holds rows and dimension only | `embedding_profile` on every vector row; start-up check against the gateway route |
| The product's vectors are centred on a running mean, the validated retrieval numbers were measured on uncentred vectors of another model | lac: `v2_orchestrator/storage.py`, `update_global_mean`; `evalkit/embedder.py` ("one uncentred frame") | the `embedding` profile states the centring rule; uncentred unit vectors are recommended; open decision O-2 |
| Anchor and name ids are positions by first appearance and change on every rebuild | lac: `v4_entity_bridges/graph.py`, `EntityGraph.build` | stable `entity_id` from the registry |
| The mention cache key is a 64-bit truncation of SHA-1 | lac: `v4_entity_bridges/main.py`, `chunk_forms` | full SHA-256 `text_hash` |
| Deleting or changing a document is not supported | the journal is append-only; concepts "are never removed" | retirement through batches; consequences for centroids documented as a limitation |
| There is no query service; BM25 fusion exists only in the evaluation kit | lac: `docs/v4-entity-bridges/query.md` ("v4 ships the graph ... not a query service"); `evalkit/bm25.py` | `navigation` search endpoint with the lexical index of `ingestion` |

---

## 13. Deployment boundaries and migration path

Not every service needs to be a separate process from the first day. The contracts are fixed from Stage 0; the
packaging can lag.

| Step | Packaging | What it proves |
|---|---|---|
| Stages 0–4 | one repository, one package per service, one container image per service; on a single node the deployables of one service run in one container ([11 §2.1](infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)) | schema ownership, contracts and parity |
| Stage 5 onwards | `entity-extractor` runs as its own replicas on GPU nodes; [Proposed, PL-132] before it, the extractor's model on a server of its own behind one address, the recommended placement | independent GPU scaling |
| Stage 6 onwards | `analytics-worker` runs on its own memory budget | isolation of memory-heavy runs |
| Stage 8 onwards | `llm-gateway` and model endpoints are deployed and scaled separately | provider independence |
| Stage 9 onwards | `navigation-api` replicas behind the proxy | interactive scaling |

The prototype is not refactored in place. It remains the reference implementation and the source of the parity
fixtures; the production services port its algorithms module by module, each port checked against the prototype's
outputs ([12](12-implementation-roadmap.md)).

---

## 14. Alternatives considered

Each is recorded as an ADR with its trade-offs and the conditions for reconsidering it.

| Topic | Chosen | Rejected | ADR |
|---|---|---|---|
| Decomposition | eight components, worker roles inside services | one deployable per brief item; a single modular monolith | [0001](adr/0001-service-decomposition.md) |
| Persistence | one PostgreSQL cluster, schema per service, read contracts as views | database per service; a graph database as system of record; files plus mirror (the prototype) | [0002](adr/0002-postgresql-single-system-of-record.md) |
| Orchestration and messaging | event-triggered coordinator, job queue and event log in PostgreSQL | broker-based choreography; a workflow engine | [0003](adr/0003-orchestration-and-messaging.md) |
| Entity processing | extraction and resolution in one service; graph persistence separate | three services; one large "entity and graph" service | [0004](adr/0004-entity-service-boundary.md) |
| Graph construction | one owner of both layers; ordered batches, change feed, epochs | separate latent-model service; full rebuild per batch (the prototype) | [0005](adr/0005-dual-graph-ownership-and-incremental-construction.md) |
| Graph analytics | in-memory projection of the attractor supergraph, loaded from a snapshot | algorithms inside the operational database; a graph database with an analytics library | [0006](adr/0006-community-detection-on-analytical-projection.md) |
| Data synchronisation | epochs, change feeds, basis stamps, staleness flags, redirects | synchronous cascade; dual writes; change-data-capture stream | [0007](adr/0007-data-synchronisation.md) |
| LLM integration | one gateway for chat and embeddings; entity extraction in-process | all models behind the gateway; no gateway (direct provider SDKs) | [0008](adr/0008-llm-gateway.md) |
| Model relationship management | descriptions and their reconciliation as a dedicated service; latent relations in `graph`; model-version reprocessing in the coordinator | a single "model" service for all three; no dedicated component | [0009](adr/0009-model-relationship-and-reconciliation-scope.md) |
| Graph navigation | read-only backend plus separate web application; relational traversal | front end querying the database; graph extension from the start | [0010](adr/0010-graph-navigation-and-visualisation.md) |
| Identity and reprocessing | stable ids on natural keys; immutable profiles; campaigns | positional ids; mutable configuration | [0011](adr/0011-identifiers-profiles-and-reprocessing.md) |
| Question answering | an agent as a service of its own, a client of navigation and the gateway | synthesis inside navigation; a router over fixed retrieval paths; no answers at all | [0012](adr/0012-question-answering-agent.md) |

---

## 15. Invariants

These hold at every commit and are testable.

1. A table is written by exactly one database role.
2. `batch_seq`, `change_seq`, `epoch` and `event_seq` are gapless and increasing per corpus, and no row with a lower
   number becomes visible after a row with a higher number.
3. An epoch with `through_batch_seq = N` exists only if every bound graph layer has applied every batch up to `N`
   (before Stage 3 only the latent layer is bound).
4. An analytics run, a passport, a summary and a layout each name a basis that exists.
5. A `node_ref` that was ever published resolves: to an active node, or through redirects or lineage to its successors,
   or to a node with a terminal status. For concepts this holds within a growth run; a regrow mints new concept ids
   and does not redirect the old ones ([04 §7.7](services/04-graph-ssd.md#77-regrowing)).
6. A job in `running` has an unexpired lease or is about to be reclaimed; no two workers hold the same job.
7. A consumer never reads outside `*_api` schemas.

---

## 16. Open questions

| # | Question | Blocks | Needed to resolve |
|---|---|---|---|
| O-1 | Confirm the scope of the brief's "Model Relationship and Reconciliation" component ([ADR 0009](adr/0009-model-relationship-and-reconciliation-scope.md)). Decided by the owner on 2026-12-07 (PL-50): reading C, the description service; Stage 7 builds it as [06](services/06-description-reconciliation-ssd.md) specifies. | nothing; it blocked Stage 7 | decided |
| O-2 | Embedding model and centring rule for production: the product code defaults to a 384-dimension multilingual model with running-mean centring; the confirmed retrieval result used a 1,024-dimension model, uncentred. Recommendation: the model of the confirmed result, uncentred, because the Stage 4 retrieval gate is defined on it: Qwen3-Embedding-0.6B at revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`, 1,024 dimensions, unit length, the model's own retrieval instruction before a question and nothing before a passage (lac: `eval_singlehop/config.yaml`, `eval_multihop/config.yaml`, `evalkit/embedder.py`). Decided for M-demo's live corpus (PL-64): it binds the recommended profile, uncentred, embedded live through the gateway, and its own growth profile `qwen3`, fitted to those vectors; the reference corpus keeps the parity profiles. Production stays open. [Proposed, PL-97] Decided the same way for a new corpus of the single-node deployment, whose model manifest pins the revision above ([11 §2.1](infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)). | Stage 1 (the `embedding` profile) for new corpora; not the parity import | for production: a decision, then a regression run of the retrieval suite; [Proposed, PL-110] and the calibration of the model's growth profile ([04 §3.3](services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)) |
| O-3 | BM25 scoring: the proposal names two extensions with different licences (permissive and AGPL) and different features (phrase search). Decided 2026-12-07 (PL-42): [the Stage 4 lexical spike](../reports/stage4-lexical-spike.md) found that PostgreSQL's built-in cover-density rank costs the bridge query recall beyond the owner's rule, and the owner chose a BM25 score computed in SQL: no extension, no licence question. Its document frequencies and lengths are counted on each call, with no table (PL-43). The contract of `lexical_search_v1` does not change. O-3 settles the scorer's form and that no extension is used, not the recall: the evaluation kit's BM25 rows used its `\w+` tokens, so WP4.4 measures BM25 on the `simple` configuration's lexemes on the development questions before the retrieval gate, and a miss of the owner's rule there returns the scorer to the owner. | Stage 4 (WP4.4); Stage 5 (retro-projection at scale) | decided |
| O-4 | Deployment platform for production (single node with Compose, or a cluster). | Stage 10 | the operator's platform |
| O-5 | Identity provider and the roles model. | Stage 4 for any shared environment | the operator's identity infrastructure |
| O-6 | Is retrieval for question answering (answer synthesis, query routing) in scope? The proposal's Phase 4 includes it; the brief does not. Decided by the owner on 2026-12-25: yes, as an agent in a service of its own ([ADR 0012](adr/0012-question-answering-agent.md)), designed in [`docs/agent`](../agent/README.md) and built as increment A5, outside the stages. | nothing | decided |
