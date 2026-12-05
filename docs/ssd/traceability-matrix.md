# Traceability Matrix

| | |
|---|---|
| **Status** | Proposed |
| **Purpose** | Show that every existing function, every requirement of the scaling proposal and every requirement of the task brief has a place in the target architecture, a specification section and a roadmap stage, or is named as a gap. |

Reading the tables: **Component** is the target service; **Specified in** is the section that addresses the item;
**Stage** refers to the [roadmap](12-implementation-roadmap.md). Source paths are in the `lac` repository unless
marked otherwise. A dash in the Stage column means the item is not scheduled; the reason is in section 4.

---

## 1. Existing functionality and source-code components

| # | Existing function | Source | Component | Specified in | Stage | Change |
|---|---|---|---|---|---|---|
| X-01 | Loading a source corpus | `corpus/wikipedia.py`; `v3_combined_graph/main.py`, `load_source` | `ingestion` | [02 §3](services/02-ingestion-ssd.md#3-functional-requirements), [§6.1](services/02-ingestion-ssd.md#61-http-api-ingestion-api) | 1 | replaced by document registration through an API |
| X-02 | Chunking by recursive character splitting | `corpus/wikipedia.py`, `chunk` | `ingestion` | [02 §3.1](services/02-ingestion-ssd.md#31-chunking-profiles) | 1 | kept as the parity chunking profile |
| X-03 | Embedding with running-mean centring | `v2_orchestrator/ingest.py`; `storage.py`, `update_global_mean` | `ingestion`, `llm-gateway` | [02 §3.2](services/02-ingestion-ssd.md#32-embedding-profile), [08 §7](services/08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions) | 1 | the model moves behind the gateway; centring is a profile setting, open (O-2) |
| X-04 | Chunk journal and memory-mapped vectors | `v2_orchestrator/chunk_journal.py` | `ingestion` | [02 §5](services/02-ingestion-ssd.md#5-data-model-and-persistence) | 1 | tables; a one-time import tool for the reference journal |
| X-05 | Batches as slices of the journal | `v3_combined_graph/main.py`, `batch_ends` | `ingestion` | [02 §7.3](services/02-ingestion-ssd.md#73-sealing) | 1 | sealed batches with `batch_seq` and `position` |
| X-06 | Growth step: assignment, inertial centroid update, orphans, minting with repair, absorption, trust region | `v3_combined_graph/engine.py`, `run_batch`, `_mint`, `extract_concepts`, `repair_extraction`, `clamp_steps` | `graph` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth) | 2 | ported one to one; state in tables |
| X-07 | Adaptive assignment threshold | `engine.py`, `compute_adaptive_threshold` | `graph` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth), step 3 | 2 (exact), 5 (sampled) | second all-pairs step, not listed in the proposal |
| X-08 | `RELATED_TO` as mutual nearest centroids | `engine.py`, `calculate_knn_topology` | `graph` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth), step 8 | 2 (exact), 5 (index) | — |
| X-09 | Passage–concept weights | `v3_combined_graph/graph.py`, `concept_weights` | `graph` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth), step 9 | 2 | refreshed for touched concepts instead of all |
| X-10 | Replay of all batches on every run | `engine.py`, `replay`; `v4_entity_bridges/main.py` | `graph`, `coordinator` | [04 §7.7](services/04-graph-ssd.md#77-regrowing), [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns) | 2, 3 | the normal path becomes incremental (Stage 2); replay remains as the `regrow` campaign (Stage 3) |
| X-11 | Mention extraction with a per-text cache | `v4_entity_bridges/mentions.py`, `extract`, `refresh`, `read_cache` | `entity` | [03 §7.2](services/03-entity-ssd.md#72-extraction-entityextract), [§5](services/03-entity-ssd.md#5-data-model-and-persistence) | 3 | cache becomes a table keyed by full text hash and profile |
| X-12 | Canonical form and word normal form | `mentions.py`, `canon`, `words`, `word_grams` | `entity` | [03 §3.2](services/03-entity-ssd.md#32-resolution-profiles) | 3 | kept as the `exact` resolution profile |
| X-13 | Projection of known forms onto all texts | `mentions.py`, `projected_forms` | `entity` | [03 §7.3](services/03-entity-ssd.md#73-resolution) | 3 | incremental in both directions; must equal the whole-corpus result |
| X-14 | Anchor layer: degrees, singleton and hub exclusion, specificity | `v4_entity_bridges/graph.py`, `EntityGraph.build` | `graph` | [04 §7.3](services/04-graph-ssd.md#73-structural-build) | 3 | maintained from the link-change feed; stable entity ids |
| X-15 | Co-mention between specific anchors | `graph.py`, `comention` | `graph` | [04 §7.3](services/04-graph-ssd.md#73-structural-build), step 5 | 3 | maintained for touched entities |
| X-16 | Name layer | `graph.py`, `EntityGraph.names` | `entity` (links), `graph` (status) | [03 §7.3](services/03-entity-ssd.md#73-resolution), [04 §7.3](services/04-graph-ssd.md#73-structural-build) | 3 | — |
| X-17 | Per-batch counts | `graph.py`, `DualGraph.counts` | `graph` | [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence) (`epochs.counts`) | 2, 3 | same keys, stored per epoch |
| X-18 | Topology health markers | `v4_entity_bridges/health.py` | `analytics` | [05 §7.4](services/05-analytics-ssd.md#74-health-reports) | 6 | markers that need labels are not carried (G-08) |
| X-19 | One- and two-hop expansion; the dual reach | `graph.py`, `EntityGraph.expand`, `neighbours`; `DualGraph.reach` | `navigation` | [07 §7.4](services/07-navigation-ssd.md#74-bounded-expansion) | 4 | SQL over read contracts; reach as a ranking is not offered (rejected by the prototype's evaluation) |
| X-20 | Bridge query | `v4_entity_bridges/query.py`; `graph.py`, `EntityGraph.bridges`, `named_in` | `navigation` | [07 §7.3](services/07-navigation-ssd.md#73-search) | 4 | a service endpoint; regression gate |
| X-21 | Dense plus BM25 fusion (evaluation baseline) | `evalkit/bm25.py` | `ingestion` (index), `navigation` (ranking) | [07 §7.3](services/07-navigation-ssd.md#73-search) | 4 | — |
| X-22 | Graph database mirror, cleared and rewritten | `v4_entity_bridges/publish.py`; `cypher/` | — | [ADR 0002](adr/0002-postgresql-single-system-of-record.md) | 4 (retired) | not carried; its queries specify the SQL that replaces them |
| X-23 | Static sphere view | `v4_entity_bridges/viz.py` | `navigation` | [07](services/07-navigation-ssd.md) | 9 | replaced by the map |
| X-24 | Settings from environment keys | `v4_entity_bridges/settings.py`; `v3_combined_graph` settings | `coordinator` (profiles) | [10 §3](infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions), [11 §4](infrastructure/11-deployment-operations-ssd.md#4-configuration) | 0 | content-deciding keys become profile parameters |
| X-25 | Evaluation suites and their kit | `eval_singlehop/`, `eval_multihop/`, `evalkit/` | outside the services | [07 §10](services/07-navigation-ssd.md#10-testing-and-acceptance-criteria) | 4 | kept as the regression harness, pointed at the service |
| X-26 | Unit tests and the bridge verification | `v4_entity_bridges/tests/` (`test_entities.py`, `test_graph.py`, `verify_bridges.py`) | each service's tests | §10 of [03](services/03-entity-ssd.md#10-testing-and-acceptance-criteria), [04](services/04-graph-ssd.md#10-testing-and-acceptance-criteria) | 2, 3 | ported as unit and equivalence tests |

---

## 2. Requirements from the scaling proposal

| # | Requirement (proposal section) | Component | Specified in | Stage | Status |
|---|---|---|---|---|---|
| S-01 | One PostgreSQL core with vector and BM25 search (§2) | all | [ADR 0002](adr/0002-postgresql-single-system-of-record.md), [11 §5](infrastructure/11-deployment-operations-ssd.md#5-data-stores) | 0–4 | adopted |
| S-02 | Transactional batch upserts instead of clear-and-rewrite (§7, Phase 1) | `graph`, `entity` | [04 §7](services/04-graph-ssd.md#7-processing-logic-and-state-transitions), [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md) | 2, 3 | adopted |
| S-03 | In-database graph engine for the backbone (§2, Phase 3) | — | [ADR 0010](adr/0010-graph-navigation-and-visualisation.md), [01 §10](01-target-architecture.md#10-infrastructure-components) | 9 (pilot decides) | **deferred** (G-03) |
| S-04 | Keep the span extractor; speed it up (label cache, half precision, sorted batches, exported runtime) (§3) | `entity` | [03 §3.1](services/03-entity-ssd.md#31-extractor-profile), [§11](services/03-entity-ssd.md#11-implementation-considerations) | 5 | adopted as execution settings with an equivalence test |
| S-05 | Language routing between two extractor models (§3) | `entity`, `ingestion` (language label) | [03 §3](services/03-entity-ssd.md#3-functional-requirements) ENT-4 | 5 | adopted |
| S-06 | Multi-pattern automaton and two-sided delta projection for the name layer (§3) | `entity` | [03 §7.3](services/03-entity-ssd.md#73-resolution) | 3 (incremental), 5 (at scale) | adopted |
| S-07 | Alias resolution: normalisation, lemmatisation, blocking, redirects (§3) | `entity` | [03 §3.2](services/03-entity-ssd.md#32-resolution-profiles), [§7.4](services/03-entity-ssd.md#74-consolidation-entityconsolidate) | 5 | adopted as later profiles; neighbourhood signal from the mention store |
| S-08 | "Local selectivity" of hubs inside a community (§3) | `analytics` | [05 §12](services/05-analytics-ssd.md#12-open-questions-and-decisions) A-4 | — | **open** (G-04) |
| S-09 | Corpus-relative degree caps and IDF weighting (§4) | `graph` | [04 §3.2](services/04-graph-ssd.md#32-structural-profile) | 5 | adopted; parameter values open |
| S-10 | Index over centroids instead of all-pairs relation (§4, Phase 1) | `graph` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth) (`ann`) | 5 | adopted, moved after parity |
| S-11 | Background merge and split of concepts with redirects (§4) | `graph` | [04 §7.6](services/04-graph-ssd.md#76-consolidation) | 10 (enable or defer) | specified, off by default; thresholds open |
| S-12 | Multiplex attractor supergraph (§4) | `analytics` | [05 §3](services/05-analytics-ssd.md#3-functional-requirements) AN-1, AN-2 | 6 | adopted; weights open |
| S-13 | Leiden-family communities in an external worker, levels L0 → L1 → L2, warm start (§4) | `analytics` | [05 §7.2](services/05-analytics-ssd.md#72-steps-of-a-run) | 6 | adopted; a dynamic algorithm is deferred until measurement asks for it |
| S-14 | Jaccard lineage and stable community identifiers (§4) | `analytics` | [05 §7.3](services/05-analytics-ssd.md#73-lineage-matching) | 6 | adopted; merge and split rules added |
| S-15 | Tier 0: passports without an LLM for every node (§5) | `description` | [06 §7.2](services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts), [§7.3](services/06-description-reconciliation-ssd.md#73-passports-and-summaries-of-communities-descriptionrefresh_communities) | 7 | adopted |
| S-16 | Tier 1: pre-generated summaries for the top level and the largest nodes (§5) | `description` | [06 §7.4](services/06-description-reconciliation-ssd.md#74-pre-warming-descriptionprewarm) | 8 | adopted; pre-warming by visits deferred |
| S-17 | Tier 2: summaries on demand, cached, with a staleness flag (§5) | `description` | [06 §7.1](services/06-description-reconciliation-ssd.md#71-summary-states), [§7.5](services/06-description-reconciliation-ssd.md#75-generation-step-shared) | 8 | adopted |
| S-18 | Deep analysis of a large node by map-reduce over claims (§5) | — | [06 §12](services/06-description-reconciliation-ssd.md#12-open-questions-and-decisions) D-4 | — | **open** (G-02) |
| S-19 | On-premises inference server with continuous batching (§5) | behind `llm-gateway` | [08 §9](services/08-llm-gateway-ssd.md#9-deployment-and-configuration) | 8 | operational choice; the gateway requires only a compatible endpoint |
| S-20 | WebGL map, server-side layout, semantic zoom (§5) | `navigation` | [07 §6.1](services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy), [§7.2](services/07-navigation-ssd.md#72-layout-build-navigationbuild_layout) | 9 | adopted; algorithm and renderer open |
| S-21 | Query router over three paths: hybrid, bridge, corpus-wide synthesis (§5) | `navigation` (first two paths) | [07 §7.3](services/07-navigation-ssd.md#73-search) | 4 (two paths) | router and third path **not scheduled** (G-02) |
| S-22 | Reranker after hybrid search (§5) | — | — | — | **gap** (G-05) |
| S-23 | Adaptive chunk size: system upper bound, density-driven target, zero overlap, parent–child (§6) | `ingestion` | [02 §3.1](services/02-ingestion-ssd.md#31-chunking-profiles) | 5 | adopted as a second chunking profile |
| S-24 | The title is not read by the extractor (§6) | `entity` | [03 §3](services/03-entity-ssd.md#3-functional-requirements) ENT-2 | 3 | adopted (existing behaviour) |
| S-25 | Late chunking as an optional enhancement (§6) | — | — | — | **not planned** (G-06) |
| S-26 | Overlay mode on a customer's existing vector store (§2) | `ingestion` | [02 §12](services/02-ingestion-ssd.md#12-open-questions-and-decisions) I-5 | — | **deferred** (G-07) |
| S-27 | Phase 1 gate: no recall regression; batch time not linear in corpus size; no full rewrite | `navigation`, `graph`, `ingestion` | [12 Stage 4](12-implementation-roadmap.md#stage-4-read-path-v0-and-the-retrieval-gate), [Stage 5](12-implementation-roadmap.md#stage-5-scale-mechanics) | 4, 5 | quoted as gates |
| S-28 | Phase 2 gate: extractor throughput; evidence completeness; delta projection time | `entity`, `graph` | [12 Stage 5](12-implementation-roadmap.md#stage-5-scale-mechanics) | 5 | quoted as gates |
| S-29 | Phase 3 gate: hierarchy update time; Jaccard continuation; expansion p95 | `analytics`, `navigation` | [12 Stage 6](12-implementation-roadmap.md#stage-6-communities), [Stage 9](12-implementation-roadmap.md#stage-9-the-mind-map) | 6, 9 | quoted as gates |
| S-30 | Phase 4 gate: passports for all nodes; pre-warm time; time to first token; summary time | `description`, `llm-gateway` | [12 Stage 7](12-implementation-roadmap.md#stage-7-passports-and-reconciliation), [Stage 8](12-implementation-roadmap.md#stage-8-summaries) | 7, 8 | quoted as gates; the gate on question-answering gain is not scheduled (G-02) |

---

## 3. Requirements of the task brief

| # | Requirement | Addressed in | Stage | Note |
|---|---|---|---|---|
| T-01 | Document ingestion and chunking service | [02](services/02-ingestion-ssd.md) | 1, 5 | — |
| T-02 | Entity extraction and resolution service; one service or two | [03](services/03-entity-ssd.md), [ADR 0004](adr/0004-entity-service-boundary.md) | 3, 5 | one service, two roles |
| T-03 | Knowledge graph construction and enrichment service | [04](services/04-graph-ssd.md), [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md) | 2, 3 | scope widened to both layers |
| T-04 | Community detection and graph analytics service | [05](services/05-analytics-ssd.md), [ADR 0006](adr/0006-community-detection-on-analytical-projection.md) | 6 | — |
| T-05 | Model relationship and reconciliation: establish its meaning from evidence | [06 §1](services/06-description-reconciliation-ssd.md#1-purpose-and-scope), [ADR 0009](adr/0009-model-relationship-and-reconciliation-scope.md) | 7 | **interpretation unresolved**; owner's confirmation needed |
| T-06 | Graph navigation and visualisation service | [07](services/07-navigation-ssd.md), [ADR 0010](adr/0010-graph-navigation-and-visualisation.md) | 4, 9 | — |
| T-07 | LLM gateway; study the ADS gateway as a reference | [08](services/08-llm-gateway-ssd.md), [ADR 0008](adr/0008-llm-gateway.md) | 1, 8 | pattern reused, code not |
| T-08 | Workflow orchestration and messaging; broker or engine justified? | [09](infrastructure/09-orchestration-messaging-ssd.md), [ADR 0003](adr/0003-orchestration-and-messaging.md) | 0 | neither introduced |
| T-09 | Critically evaluate the proposed decomposition | [01 §2](01-target-architecture.md#2-evaluation-of-the-initial-decomposition), [ADR 0001](adr/0001-service-decomposition.md) | — | — |
| T-10 | Assessment of the existing system and its limitations | [00 §3](00-system-architecture-overview.md#3-current-implementation), [§4](00-system-architecture-overview.md#4-limitations-of-the-current-implementation) | — | — |
| T-11 | Service responsibilities and boundaries | [01 §3](01-target-architecture.md#3-services-and-responsibility-allocation) | — | — |
| T-12 | Dependency map without cycles | [01 §5](01-target-architecture.md#5-service-dependency-map) | — | two candidate cycles removed |
| T-13 | Communication patterns: commands, events, queries | [01 §6](01-target-architecture.md#6-communication-patterns) | — | — |
| T-14 | Data ownership and synchronisation | [01 §7](01-target-architecture.md#7-data-ownership), [ADR 0007](adr/0007-data-synchronisation.md) | — | — |
| T-15 | End-to-end workflow, including the workflow questions | [01 §9](01-target-architecture.md#9-end-to-end-processing-workflow) | — | — |
| T-16 | Failure recovery, idempotency, duplicate and out-of-order events | [09 §7](infrastructure/09-orchestration-messaging-ssd.md#7-reliability), [01 §9.4](01-target-architecture.md#94-alternative-flow-failure-and-recovery), §7 of each service specification | — | — |
| T-17 | Reprocessing after a model or configuration change | [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), [ADR 0011](adr/0011-identifiers-profiles-and-reprocessing.md) | 2, 3, 5, 6, 7 | each campaign kind ships with the stage that first needs it ([12 §2](12-implementation-roadmap.md#2-stages-at-a-glance)) |
| T-18 | Cross-service contracts: identifiers, APIs, events, commands and queries, states, errors, correlation, versioning | [10](infrastructure/10-contracts-and-data-models.md) | 0 | — |
| T-19 | Machine-readable contracts where appropriate | [`contracts/`](contracts/) | 0 | JSON Schema for jobs and events; OpenAPI for the gateway; every other HTTP API's OpenAPI document is committed at the start of the stage that introduces it |
| T-20 | Deployment, operations, observability, security | [11](infrastructure/11-deployment-operations-ssd.md) | 10; conventions from 0 | — |
| T-21 | Implementation roadmap with stages, prerequisites, gates, risks | [12](12-implementation-roadmap.md) | — | — |
| T-22 | Decision records with alternatives and status | [`adr/`](adr/README.md) | — | ten Accepted (2026-12-04); 0009 Proposed |
| T-23 | Required diagrams (context, services, sequence, dependencies, data ownership, deployment, states) | [README](README.md#diagram-index) | — | — |
| T-24 | Standard twelve-section structure for service specifications | [02](services/02-ingestion-ssd.md)–[08](services/08-llm-gateway-ssd.md) | — | 09–11 are cross-cutting and follow their own outline |
| T-25 | Distinguish existing, intended, proposed and open | tags throughout; defined in [00 §1](00-system-architecture-overview.md#1-purpose-and-scope) | — | — |
| T-26 | No invented performance or capacity targets | [11 §8](infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks), [01 §11](01-target-architecture.md#11-scalability-profile) | — | only the proposal's gates are quoted |
| T-27 | No database technology without evaluating the existing implementation and the requirements | [ADR 0002](adr/0002-postgresql-single-system-of-record.md) | 0 (spike) | — |
| T-28 | No overengineering of the initial design | [01 §10](01-target-architecture.md#10-infrastructure-components) ("not introduced"), [11 §5.3](infrastructure/11-deployment-operations-ssd.md#53-what-is-deliberately-absent) | — | — |
| T-29 | Testing strategy and acceptance criteria per service | §10 of each specification | — | — |
| T-30 | Consistency review of the document set | [section 5](#5-consistency-review) | — | — |
| T-31 | No change to code, configuration or running systems | — | — | this set consists of documentation and specification files only |

---

## 4. Gaps

Items that cannot be mapped to an existing component or a scheduled stage. Each is stated so that it can be decided,
not hidden.

| # | Gap | Origin | Why it is not covered | What is needed |
|---|---|---|---|---|
| G-01 | **Document-level access control** | implied by any multi-reader deployment; not in the proposal | not required by any source; it would touch every read contract that returns text, and communities and summaries that mix documents | a product decision (C-1), due at Stage 4 ([12 §5](12-implementation-roadmap.md#5-decisions-and-inputs-needed-by-stage)) |
| G-02 | **Question answering**: answer synthesis, a query router, a corpus-wide path over communities, deep analysis of a node | proposal §5 and Phase 4 | the brief's component list has no place for it; its acceptance figures depend on models and budgets not yet chosen | a scope decision (O-6); if in scope, a further specification and stage |
| G-03 | **In-database graph engine** | proposal §2, Phase 3 | the validated traversals do not need it; the proposal lists its own caveats | the Stage 9 pilot |
| G-04 | **Local selectivity of hubs** | proposal §3 | would create a dependency cycle if applied in the graph build | evidence of benefit; then an analytics output (A-4) |
| G-05 | **Reranking** of search results | proposal §5 | no reranking model or interface is specified; the confirmed result does not use one | a decision with G-02; the gateway can gain a reranking capability without contract breakage |
| G-06 | **Late chunking** | proposal §6 (optional) | optional in the proposal; it changes the embedding call from per chunk to per document | evidence of benefit on the evaluation corpora |
| G-07 | **Overlay on an existing vector store** | proposal §2 | no such customer environment is described | a concrete deployment that needs it |
| G-08 | **Health markers that need labels** (purity, agreement of communities with article fields) | prototype (`health.py`) | production corpora have no labels | they stay in the evaluation harness |
| G-09 | **A scale corpus** | prerequisite of every per-million gate in the proposal | none exists in the examined material | data and its owner (P-1) |
| G-10 | **Parsers for document formats** | proposal §6 ("a quality structure parser") | the proposal names none; the prototype reads prepared text | a comparison on sample documents (I-1) |
| G-11 | **Multilingual processing choices**: lemmatiser, tokeniser and stop words per language, the multilingual extractor's window | proposal §3, §6 | named as needs, not chosen | measurements on the evaluation corpus of each language |
| G-12 | **Validated values** for: corpus-relative caps, supergraph weights, community resolutions, lineage thresholds, consolidation thresholds, staleness threshold | proposal (ranges or none) | the proposal gives ranges or formulas without values | calibration in Stages 5, 6 and 8 |
| G-13 | **Operator inputs**: platform, identity provider, GPU inventory, recovery objectives, retention | deployment | outside the examined material | the operator (P-2 to P-5) |
| G-14 | **Meaning of "Model Relationship and Reconciliation"** | brief | the sources do not use the term | the owner's confirmation (ADR 0009) |

---

## 5. Consistency review

The review required by the brief was carried out over the whole set after the last document was written. Its method
and results are recorded here.

**Method.** (1) A script ([`tools/check-contract-names.mjs`](tools/check-contract-names.mjs)) verifies that every
relative link and heading anchor resolves, that every event type, job type and read-contract name used in any
document exists in the catalogues of [10](infrastructure/10-contracts-and-data-models.md), that the catalogues agree
with the JSON Schema files, and that the machine-readable files parse. (2) An external architecture review of
documents 01 to 10 (findings R-01 to R-14 below). (3) An independent reading of the full set against the ten
questions below (findings I-01 to I-33). (4) A second external review of the full set (findings X-01 to X-12). (5) A third external review, of the revised
set (findings R2-01 to R2-08). (6) A re-review by the second reviewer (findings X2-01 to X2-08). (7) Planning the first
milestone against the set (findings PL-01 to PL-18). (8) Implementing it (findings IM-01 onward). Every
finding was checked against the text before it was accepted; the script was re-run after the fixes.

| Question of the brief | Result |
|---|---|
| Conflicting service responsibilities | Five found and fixed: the read-only navigation API was also the writer of the served layout (R-10); no deployable claimed `graph.publish_epoch` (R-07); `ingestion` read the batch size out of `graph`'s growth profile (R-12, completed by I-04); the seal command was placed on two services (I-13); the resolver bounded its work by a cap of `graph`'s profile (I-05). |
| Circular dependencies | None in the data graph. Reads of the `pipeline_api` registry, which every service makes, are now stated as outside it (I-29); the two candidate cycles are removed by design ([01 §5](01-target-architecture.md#5-service-dependency-map)). |
| Unclear data ownership | Five found and fixed: the batch size (R-12, I-04); which analytics run a consumer reads (R-03); the corpus alias had no owner (I-07); timer schedules had three homes (I-28); the links a resolver withdraws were stored nowhere it could read (I-14). |
| Missing event consumers or producers | Five found and fixed: an entity consolidation produced an event that no job contract could consume, and the `restructure` campaign had no job that produced its event (R-07); no job switched a regrow or emitted its `rebuild` cause (I-06); the document failure event had no producing step (I-03); jobs were enqueued for stages with no bound profile and no worker (X2-04). `navigation` consumes no events (R-10). |
| Inconsistent identifiers | Ten found and fixed: the entity key (R-09); the run key (R-11, I-09); per-corpus numbers without `corpus_id` (R-03); one `profile_id` for two profiles (R-12); a column named twice (R-14); recurring corpus jobs shared one idempotency key (I-02); applied markers had no profile or campaign part (I-08); profile stamps were named but absent (I-10); an alias could equal a corpus id (R2-05); `basis` had two shapes (R2-04). |
| Unspecified state transitions | Eleven found and fixed: which pending changes an epoch takes (R-01); the order of concept and community passports (R-02); coalescing against reconcile (R-08); re-resolution under a new profile (R-09); a split concept's redirect (R-14); resolver order under parallel extraction (I-01); the analytics run row (I-09); `dead` → `cancelled`, summary `closed`, deletion of unfinished documents (I-25); claims on equal sequences (R2-01); when a campaign is complete (R2-07); the epoch that carries a consolidation's changes (R2-08). |
| Hidden synchronous dependencies | One found: vector neighbours of names in the `blocked` resolution profile would need an embedding call; they are left out until that profile is built (I-27). One near miss: registration by URI (R-05). |
| Missing failure recovery | Five found and fixed: community passports before concept passports (R-02); reconcile against coalescing (R-08); the document failure and retry path (I-03); stale in-memory growth state across replicas (I-15); retention could delete the job that a claim waits for (R2-01). |
| Unjustified infrastructure complexity | Five reduced: a BM25 extension on the first day (R-06); thirteen containers on one node (R-13); an event cursor in the navigation API (R-10); description scale-out by node partition with no job contract (I-19); corpus-wide component and degree statistics at every epoch (I-23). |
| Unresolved assumptions presented as established facts | Four found and fixed: a running corpus mean in the adaptive chunker (R-14); paraphrased gates labelled as quotes, and roles and centring stated as settled (I-32); ADR 0002 and Stage 0 each waiting for the other (I-20); ADR 0005 still required both layers for every epoch, and the ADR convention forbade the in-place corrections made to Proposed records (X2-05). Parameters without validated values stay Open (G-12); requests to pin them were declined for lack of evidence (R-06, R2-03); the O-2 recommendation now names the evaluated model (R2-03). |

**Findings and their disposition**

| # | Finding | Disposition | Where |
|---|---|---|---|
| R-01 | An epoch moved every pending change, including those of a later batch the latent role had already applied | fixed: pending changes carry `batch_seq`; an epoch takes those at or below its `through_batch_seq`, under a per-corpus lock | [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence), [04 §7.5](services/04-graph-ssd.md#75-epoch-publication) |
| R-02 | Community passports could be built before the concept passports of their epoch existed; the stated repair did not exist | fixed: the community refresh is a join on the run and on concept passports at or beyond its epoch, with a checked precondition | [01 §8](01-target-architecture.md#8-orchestration-strategy), [06 §7.3](services/06-description-reconciliation-ssd.md#73-passports-and-summaries-of-communities-descriptionrefresh_communities) |
| R-03 | Read contracts lacked `corpus_id`, `run_id`, `level`, `assigned_batch_seq`, `basis`, `links`; per-run contracts showed only the current run | fixed; also `epoch_changes_v1`, whose epoch numbers repeat across corpora; rules 4 and 5 added | [10 §8](infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| R-04 | Companion documents and schema files missing | not a defect of the set: the review was given documents 01 to 10 only | [README](README.md) |
| R-05 | Registration by URI had no `content_hash` | fixed: required with `source_uri`, verified at fetch | [02 §6.1](services/02-ingestion-ssd.md#61-http-api-ingestion-api) |
| R-06 | Undecided parameters block the first day | partly: built-in full-text search until O-3; baseline media types; a recommendation on O-2. Numeric weights, resolutions, prompt and layout stay Open: they are not needed before Stages 6 to 9 and have no evidence yet | [01 §16](01-target-architecture.md#16-open-questions), [12 §5](12-implementation-roadmap.md#5-decisions-and-inputs-needed-by-stage) |
| R-07 | Consolidation and threshold sweeps had no structural job contract; `publish_epoch` had no deployable | fixed: `graph.build_structural` takes `cause` and corpus scope, ordered by `through_change_seq`; `restructure` uses it; `graph-latent` publishes epochs | [04 §6](services/04-graph-ssd.md#6-interfaces-and-contracts), [04 §7.3](services/04-graph-ssd.md#73-structural-build) |
| R-08 | Reconcile would re-enqueue a job that coalescing had moved to a newer epoch | fixed: coalesced and conditional rules are reconciled against the newest event only | [09 §6](infrastructure/09-orchestration-messaging-ssd.md#6-scheduling) |
| R-09 | The entity key differed between documents; re-resolution would mix two registries | fixed: the key is (`corpus_id`, `canonical_key`); re-resolution keeps identity, merges or re-keys; `entities_v1` shows the profile | [03 §5](services/03-entity-ssd.md#5-data-model-and-persistence), [03 §7.4](services/03-entity-ssd.md#74-consolidation-entityconsolidate) |
| R-10 | The read-only navigation API switched the served layout and kept an event cursor | fixed: the layout worker switches it in its own transaction; validators come from the basis | [07 §7.2](services/07-navigation-ssd.md#72-layout-build-navigationbuild_layout) |
| R-11 | A nullable `campaign_id` in the run's unique key | fixed: removed from the key, which now matches [10 §2](infrastructure/10-contracts-and-data-models.md#2-core-identifiers) | [05 §5](services/05-analytics-ssd.md#5-data-model-and-persistence) |
| R-12 | One `profile_id` for a job with two profiles; the batch size read from another service's profile | fixed: the chunking profile is the job's; the batch size is `ingestion` configuration and batches are replayed as recorded | [02 §6.3](services/02-ingestion-ssd.md#63-jobs-and-events), [02 §7.3](services/02-ingestion-ssd.md#73-sealing) |
| R-13 | No CPU option for the extractor; thirteen processes on one node | fixed: `IG_ENTITY_DEVICE`; a single-node table with one container per service | [03 §9](services/03-entity-ssd.md#9-deployment-and-configuration), [11 §2.1](infrastructure/11-deployment-operations-ssd.md#21-reference-packaging) |
| R-14 | `passport_fingerprint` vs `members_sketch`; `redirect_to` of a split concept; a running mean in the chunker | fixed | [01 §7.2](01-target-architecture.md#72-provenance), [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence), [02 §3.1](services/02-ingestion-ssd.md#31-chunking-profiles) |

Not adopted from the external review: numeric defaults for the analytics weights and resolutions (no evidence;
G-12); a separate `graph.restructure` job type (the structural job with `cause = threshold_sweep` does the same);
`NULLS NOT DISTINCT` on the run key (removing the column is simpler); a `run_id` parameter on the map (no requirement
yet; the per-run contracts now allow it without a contract change).

**Independent reading (I-01 to I-33).** All 33 findings were confirmed against the text and fixed.

| # | Finding | Fix | Where |
|---|---|---|---|
| I-01 | The resolver could take batch *n + 1* before batch *n* had a job | claim rule 3 (numbered 2 before R2-01); the resolver's own predecessor check | [09 §3.1](infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service), [03 §7.3](services/03-entity-ssd.md#73-resolution) |
| I-02 | Every firing of a corpus-scoped job had the same idempotency key | `scope.id` defined per kind; a corpus job's id is its trigger | [10 §5](infrastructure/10-contracts-and-data-models.md#5-job-contract) |
| I-03 | No step set a document `failed`; document retry could not restart its job | failure step and a lease-loss timer; retry calls `retry_job` | [02 §7.2](services/02-ingestion-ssd.md#72-ingestionprocess_document), [09 §3.1](infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service) |
| I-04 | R-12 had not reached ADR 0005, 04 §9 or 11 §4 | batch boundaries are recorded input; the one exception is written down | [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md), [11 §4](infrastructure/11-deployment-operations-ssd.md#4-configuration) |
| I-05 | Retro-projection was bounded by `graph`'s cap; the candidate limit was deployment configuration | `retro_max` in the `resolution` profile | [03 §3.2](services/03-entity-ssd.md#32-resolution-profiles) |
| I-06 | Nothing switched a regrow or carried `cause = rebuild`; the job input named no growth run | the last replay job switches and emits `rebuild`; `growth_run` and `switch` in the input (the run left the input with PL-01) | [04 §7.7](services/04-graph-ssd.md#77-regrowing), [`jobs.schema.json`](contracts/jobs.schema.json) |
| I-07 | The corpus alias had no owner, table or endpoint; no actor could copy documents | `pipeline.corpus_aliases`, `PUT /v1/aliases/{alias}`; job `ingestion.copy_documents` | [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), [02 §6.3](services/02-ingestion-ssd.md#63-jobs-and-events) |
| I-08 | A `reresolve` replay looked already applied; its changes had no epoch | markers keyed by the idempotency key; a closing epoch with `cause = reresolve` | [03 §7.5](services/03-entity-ssd.md#75-idempotency-retry-recovery), [01 §8](01-target-architecture.md#8-orchestration-strategy) |
| I-09 | The run row was keyed on an epoch not yet known; lost lease and `failed` disagreed | the row is opened by `job_id`; `failed` → `running` on retry; the time limit is not retryable | [05 §7](services/05-analytics-ssd.md#7-processing-logic-and-state-transitions) |
| I-10 | Tables said to carry a profile stamp had none | columns where profiles mix; the state row where one profile holds at a time | [10 §3](infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions), [03 §5](services/03-entity-ssd.md#5-data-model-and-persistence), [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence) |
| I-11 | Embedding prefixes were outside the profile; 07 hard-coded the route | prefixes in the profile and in the check; the route comes from the profile | [02 §3.2](services/02-ingestion-ssd.md#32-embedding-profile), [07 §6.2](services/07-navigation-ssd.md#62-jobs-and-events) |
| I-12 | No endpoint registered a profile; the corpus role differed | `POST /v1/profiles` and corpus binding as `admin` | [09 §3.2](infrastructure/09-orchestration-messaging-ssd.md#3-interfaces) |
| I-13 | The seal command sat on two services | ingestion only (I-24) | [01 §6.1](01-target-architecture.md#61-interaction-catalogue) |
| I-14 | The resolver could not know which links to withdraw | table `entity.links` | [03 §5](services/03-entity-ssd.md#5-data-model-and-persistence) |
| I-15 | A second replica could leave the in-memory centroids stale | `growth_runs.state_version` | [04 §7.2](services/04-graph-ssd.md#72-latent-growth) |
| I-16 | Rule 3 and R-2 disagreed on whether `regrow` blocks | `regrow` pauses latent growth, not readers; its replay has its own key | [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns) |
| I-17 | Invariant 5 could not hold across a regrow | scoped to a growth run | [01 §15](01-target-architecture.md#15-invariants) |
| I-18 | Community details read a different run than the map; the map could show untitled communities | community endpoints read the served run; the layout follows community passports | [07 §7.1](services/07-navigation-ssd.md#71-which-run-is-on-the-map), [01 §8](01-target-architecture.md#8-orchestration-strategy) |
| I-19 | Description replicas "partitioned by node" had no job contract | one job per corpus; scope `node` removed | [06 §9](services/06-description-reconciliation-ssd.md#9-deployment-and-configuration), [10 §5](infrastructure/10-contracts-and-data-models.md#5-job-contract) |
| I-20 | Stage 0 needed ADR 0002, and ADR 0002 needed Stage 0 | acceptance on review; the spike is a Stage 0 exit check | [ADR 0002](adr/0002-postgresql-single-system-of-record.md), [12 Stage 0](12-implementation-roadmap.md#stage-0-foundations-and-decisions) |
| I-21 | Stage 0 validation needed Stages 1 to 3; no stage delivered campaigns | criteria split by stage; campaign kinds assigned to stages | [12 §2](12-implementation-roadmap.md#2-stages-at-a-glance) |
| I-22 | L-5 was due at Stage 8 though Stage 1 embeds; O-5 had two due stages | L-5 at Stage 1; O-5 at Stage 4 | [12 §5](12-implementation-roadmap.md#5-decisions-and-inputs-needed-by-stage) |
| I-23 | Corpus-wide components and degree statistics at every epoch | `counts` holds incremental counters; the rest is in the health report | [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence) |
| I-24 | Job inputs and results missing from the schema; profile kind per job unstated | inputs added; results validate as event payloads; profile-kind column | [10 §5.1](infrastructure/10-contracts-and-data-models.md#51-job-type-catalogue) |
| I-25 | Missing transitions and value sets | added to 09 §4, 02 §7.1, 06 §7.1, 10 §4.7 and the common schema | [10 §4](infrastructure/10-contracts-and-data-models.md#4-common-processing-states) |
| I-26 | "No window" between a state change and its event did not hold for portioned jobs | restated: no event without its state | [10 §6.3](infrastructure/10-contracts-and-data-models.md#63-delivery-semantics), [09 §5](infrastructure/09-orchestration-messaging-ssd.md#5-event-log) |
| I-27 | Vector neighbours of names needed an embedding call; P7 overstated | left out until `blocked` is built; P7 scoped to map browsing | [03 §3.2](services/03-entity-ssd.md#32-resolution-profiles), [01 §1](01-target-architecture.md#1-architectural-principles) |
| I-28 | Timer schedules in three places; corpus removal against shared blobs | `pipeline.timers` only; removal keeps the row and shared blobs | [09 §9](infrastructure/09-orchestration-messaging-ssd.md#9-data-model), [11 §9](infrastructure/11-deployment-operations-ssd.md#9-operations) |
| I-29 | The acyclic claim ignored registry reads | stated | [01 §5](01-target-architecture.md#5-service-dependency-map) |
| I-30 | Wording left by R-03 and R-10; two text models claimed | corrected | [05 §5](services/05-analytics-ssd.md#5-data-model-and-persistence), [07 §5](services/07-navigation-ssd.md#5-data-model-and-persistence), [08 §1](services/08-llm-gateway-ssd.md#1-purpose-and-scope) |
| I-31 | Roadmap inconsistencies (first-milestone components, branch order, O-6, C-1) | aligned | [12](12-implementation-roadmap.md), [ADR 0001](adr/0001-service-decomposition.md) |
| I-32 | Gates paraphrased; roles and centring stated as settled; the default tag unstated | literal quotes; marked provisional; README rule | [12 Stage 4](12-implementation-roadmap.md#stage-4-read-path-v0-and-the-retrieval-gate), [README](README.md) |
| I-33 | Error codes, the `/v1/jobs` paths, `max_form_words`, chunk offsets | aligned in 08, 10 and 07; `char_start`, `char_end` in `chunks_v1` | [10 §7](infrastructure/10-contracts-and-data-models.md#7-error-model), [10 §9](infrastructure/10-contracts-and-data-models.md#9-http-api-conventions) |

**Second external review (X-01 to X-12).**

| # | Finding | Disposition | Where |
|---|---|---|---|
| X-01 | No ADR is accepted | closed: the owner accepted ADRs 0001 to 0008, 0010 and 0011 on 2026-12-04; 0009 stays Proposed | [ADR index](adr/README.md) |
| X-02 | O-2 blocks a non-fixture corpus | the owner's decision; a recommendation stands; M1 does not need it | [01 §16](01-target-architecture.md#16-open-questions) |
| X-03 | No path to load a small real corpus | a corpus loader tool over the ingestion API, reusing the prototype's fetch | [02 §6.5](services/02-ingestion-ssd.md#65-corpus-loader-tool) |
| X-04 | Stage 2 epochs had no structural marker | the latent event alone triggers the epoch until a structural profile is bound | [04 §7.5](services/04-graph-ssd.md#75-epoch-publication) |
| X-05 | Missing job schemas | as I-24 | [`jobs.schema.json`](contracts/jobs.schema.json) |
| X-06 | ADR 0005 still put the batch size in the growth profile | as I-04 | [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md) |
| X-07 | HTTP contracts only at implementation time | each OpenAPI document is committed at the start of its stage | [10 §11](infrastructure/10-contracts-and-data-models.md#11-validation) |
| X-08 | No analytics run policy before Stage 6 | [Proposed] a run after every epoch, coalesced | [09 §6.2](infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy) |
| X-09 | No first layout profile | [Proposed] nested circle packing | [07 §5](services/07-navigation-ssd.md#5-data-model-and-persistence) |
| X-10 | No milestone shows the whole product early | M-demo: Stages 0–4 and 6–9 on a small corpus | [12 §2](12-implementation-roadmap.md#2-stages-at-a-glance) |
| X-11 | `traceparent` required everywhere | optional | [10 §5](infrastructure/10-contracts-and-data-models.md#5-job-contract) |
| X-12 | No start-up values for leases and sealing | [Proposed] `dev`/`ci` values; the seal size from the prototype's batches | [09 §4](infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle), [02 §7.3](services/02-ingestion-ssd.md#73-sealing) |

**Third external review (R2-01 to R2-08).** Six findings fixed, two partly; the parts not adopted are named.

| # | Finding | Disposition | Where |
|---|---|---|---|
| R2-01 | A job whose `sequence` equals a queued or running one (a timer job), or a late job with a lower sequence, could run beside a running job on the key; retention could delete the predecessor job that claim rule 3 waits for | fixed: no other job on the key may be running; ties broken by `enqueue_seq`; retention keeps the highest-sequence succeeded job per ordering key and scope kind | [09 §3.1](infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service), [09 §9](infrastructure/09-orchestration-messaging-ssd.md#9-data-model) |
| R2-02 | Companion files missing; `pipeline_api` views without column lists | partly: the files are in the set (as R-04); the six views now list their columns | [10 §8](infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| R2-03 | Embedding, analytics, language-detection and description defaults unpinned | partly: the O-2 recommendation names the evaluated model, revision and prefixes; the first `analytics` profile is an output of Stage 6's calibration, needed by M-demo; the prototype's only community detection is recorded. Not adopted: analytics numbers (no evidence, G-12), a language detector (parity does not route by language), passport and summary defaults (set in Stages 7 and 8) | [01 §16](01-target-architecture.md#16-open-questions), [02 §3.2](services/02-ingestion-ssd.md#32-embedding-profile), [05 §3.1](services/05-analytics-ssd.md#31-analytics-profile), [12 Stage 6](12-implementation-roadmap.md#stage-6-communities) |
| R2-04 | `basis` of the passports event differed from its schema; the stream's `summary` event lacked `links`; a corpus-scoped `graph.publish_epoch` had no sequence | fixed: `{epoch, run_id?}` everywhere; `links` added; corpus-scoped ordered jobs take the key's highest sequence; `through_batch_seq` is null in the input for a cause other than `batch` | [10 §5](infrastructure/10-contracts-and-data-models.md#5-job-contract), [10 §6.2](infrastructure/10-contracts-and-data-models.md#62-event-catalogue), [04 §6](services/04-graph-ssd.md#6-interfaces-and-contracts), [06 §6.1](services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) |
| R2-05 | No header carried the user's identity and roles; an alias could shadow a corpus id; where an alias resolves was unstated | fixed: [Proposed] `X-User-Id` and `X-User-Roles` set by the proxy, a fixed identity in development only; one namespace for aliases and corpus ids; resolution once at request entry | [10 §2](infrastructure/10-contracts-and-data-models.md#2-core-identifiers), [10 §9](infrastructure/10-contracts-and-data-models.md#9-http-api-conventions), [11 §6](infrastructure/11-deployment-operations-ssd.md#6-security) |
| R2-06 | Pruning runs hid communities whose runs were all pruned, so an old id stopped resolving | fixed: `communities_v1` left-joins identity with the kept runs | [05 §5](services/05-analytics-ssd.md#5-data-model-and-persistence), [10 §8](infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| R2-07 | Re-resolution could match forms of the old profile; nothing defined when a campaign is complete | fixed: the replay uses forms of the new profile only, and the first consolidation after the campaign deletes the old ones; a completion rule | [03 §7.4](services/03-entity-ssd.md#74-consolidation-entityconsolidate), [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns) |
| R2-08 | Changes of a consolidation or sweep were stamped above the epoch they trigger; `description` was not listed as a reader of `concept_related_v1` and `community_edges_v1` | fixed: stamped with the lower of the two markers; consumers listed | [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence), [10 §8](infrastructure/10-contracts-and-data-models.md#8-read-contracts) |

Found while fixing R2-05: documents registered on the old corpus while `ingestion.copy_documents` runs may not reach the
rebuilt corpus. Recorded as Open in [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), rule 4.

**Re-review by the second reviewer (X2-01 to X2-08).** Five fixed, one partly; two are the owner's.

| # | Finding | Disposition | Where |
|---|---|---|---|
| X2-01 | All ADRs Proposed; Stage 0 cannot start | closed with X-01 | [ADR index](adr/README.md) |
| X2-02 | O-2 and L-5 block a live corpus | the owner's decision; the reference corpus does not need them | [01 §16](01-target-architecture.md#16-open-questions), [12 §5](12-implementation-roadmap.md#5-decisions-and-inputs-needed-by-stage) |
| X2-03 | M-demo needs an analytics profile that only the Stage 6 study produces | fixed: a [Proposed] uncalibrated demo profile that sets only values needing no calibration (one weight term, the quality function's default resolution, a lineage threshold in the proposal's range); no gate is measured on it; the calibrated values stay Open | [05 §3.1](services/05-analytics-ssd.md#31-analytics-profile), [12 §2](12-implementation-roadmap.md#2-stages-at-a-glance) |
| X2-04 | Reconcile enqueued extraction for every sealed batch even with no `extractor` profile bound | fixed: a rule fires only with a bound profile of its job's kind; per-batch kinds cannot be bound after the first sealed batch | [09 §6](infrastructure/09-orchestration-messaging-ssd.md#6-scheduling), [01 §8](01-target-architecture.md#8-orchestration-strategy) |
| X2-05 | ADR 0005 decision 4 required both layers for an epoch | partly: decision 4 corrected in place. Not adopted: a superseding record, because the record is Proposed; the convention now says that only Accepted records are superseded | [ADR 0005](adr/0005-dual-graph-ownership-and-incremental-construction.md), [ADR index](adr/README.md) |
| X2-06 | Stage 9 required Stage 8 although the map works with passports alone | fixed: Stage 8 optional for Stage 9 and for M-demo | [12 Stage 9](12-implementation-roadmap.md#stage-9-the-mind-map) |
| X2-07 | 05 A-6 disagreed with the run policy default | fixed | [05 §12](services/05-analytics-ssd.md#12-open-questions-and-decisions) |
| X2-08 | 04 §7.5 step 1 did not state the Stage 2 exception | fixed | [04 §7.5](services/04-graph-ssd.md#75-epoch-publication) |

**Planning the first milestone (PL-01 to PL-18).** Found while planning M1
([`docs/plans/m1-latent-parity.md`](../plans/m1-latent-parity.md)) and fixed before its code. None changes an ADR's
decision; PL-14 corrected the wording of ADR 0002's consequences before its acceptance. PL-01, PL-05 and the campaign
part of PL-12 are implemented with Stage 3.

| # | Finding | Disposition | Where |
|---|---|---|---|
| PL-01 | The coordinator was to create a regrow's shadow run, a row of `graph`'s schema it cannot write; the job input named the run | the first replay job creates the run; `growth_runs.campaign_id`; the ordering and idempotency keys carry the campaign; `growth_run` left the job input. Implemented with Stage 3 | [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence), [04 §6](services/04-graph-ssd.md#6-interfaces-and-contracts), [04 §7.7](services/04-graph-ssd.md#77-regrowing), [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), [10 §5.1](infrastructure/10-contracts-and-data-models.md#51-job-type-catalogue), [`jobs.schema.json`](contracts/jobs.schema.json) |
| PL-02 | The Stage 0 scheduler and progress view read `ingestion_api.batches_v1`, which only Stage 1 created | Stage 0 creates `ingestion.batches` and the view | [12 Stage 0](12-implementation-roadmap.md#stage-0-foundations-and-decisions) |
| PL-03 | The runtime role owned its schema, so a running process held DDL rights | the migration role owns schemas and objects; the runtime role holds data rights | [11 §5.1](infrastructure/11-deployment-operations-ssd.md#51-postgresql) |
| PL-04 | Keys of tables partitioned by corpus lacked the partition key; `chunk_vectors` had no `corpus_id`; a concept had no engine row number | keys include `corpus_id`; `concepts.run_ordinal`; one default partition per table until Stage 5 | [02 §5](services/02-ingestion-ssd.md#5-data-model-and-persistence), [04 §5](services/04-graph-ssd.md#5-data-model-and-persistence), [11 §5.1](infrastructure/11-deployment-operations-ssd.md#51-postgresql) |
| PL-05 | 04 resumed paused jobs at the regrow switch, 09 at campaign completion, which waits for every job derived from the campaign | when the campaign's own jobs of the paused stage are done; for `regrow`, at the switch | [04 §7.7](services/04-graph-ssd.md#77-regrowing), [09 §8](infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns) |
| PL-06 | Payload validation was placed in a database function that cannot read the schema files | `publish_event` checks the envelope; the worker library validates payloads outside production | [09 §5](infrastructure/09-orchestration-messaging-ssd.md#5-event-log), [10 §11](infrastructure/10-contracts-and-data-models.md#11-validation) |
| PL-07 | The progress summary and the lag metric needed other services' tables | both come from event payloads | [09 §3](infrastructure/09-orchestration-messaging-ssd.md#3-interfaces), [09 §10](infrastructure/09-orchestration-messaging-ssd.md#10-deployment-and-configuration) |
| PL-08 | The OpenAPI diff would fail on operations of later stages | it covers implemented operations; later ones are listed as not yet implemented | [10 §11](infrastructure/10-contracts-and-data-models.md#11-validation) |
| PL-09 | 04 held one write transaction across a compute of about 100 s | compute outside; apply in one transaction that locks the run row and re-checks the marker and `state_version` | [04 §4](services/04-graph-ssd.md#4-non-functional-requirements), [04 §7.2](services/04-graph-ssd.md#72-latent-growth), [09 §4](infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle) |
| PL-10 | The first `batch_seq` was undefined | starts at 1 | [10 §2](infrastructure/10-contracts-and-data-models.md#2-core-identifiers) |
| PL-11 | No home for `Idempotency-Key` records | each API, in its own schema | [10 §9](infrastructure/10-contracts-and-data-models.md#9-http-api-conventions) |
| PL-12 | Per-type job settings, the paused types of a campaign and the producing job of an event had no columns | `job_type_config`, `campaigns.paused_job_types`, internal `job_id` and `campaign_id` on events | [09 §9](infrastructure/09-orchestration-messaging-ssd.md#9-data-model), [09 §10](infrastructure/09-orchestration-messaging-ssd.md#10-deployment-and-configuration) |
| PL-13 | `regrow` was due in Stage 2, whose parity needs no campaign | delivered with Stage 3, with `reresolve` and `restructure`; only it needs Stage 2; criterion 5 of 04 §10 is validated there | [12 §2](12-implementation-roadmap.md#2-stages-at-a-glance), [12 Stage 3](12-implementation-roadmap.md#stage-3-entities-the-structural-layer-and-the-name-layer-parity) |
| PL-14 | The Stage 0 spike compared BM25 candidates whose licence decision waits for the Stage 4 gate | the spike covers the vector extension, built-in full-text search and concurrent writes; the candidates are compared only if the Stage 4 gate asks | [12 Stage 0](12-implementation-roadmap.md#stage-0-foundations-and-decisions), [ADR 0002](adr/0002-postgresql-single-system-of-record.md) |
| PL-15 | The in-memory centroid cache was required from the first batch | none until Stage 5; the run state is loaded for every job | [04 §7.2](services/04-graph-ssd.md#72-latent-growth), [04 §9](services/04-graph-ssd.md#9-deployment-and-configuration), [11 §2](infrastructure/11-deployment-operations-ssd.md#2-deployment-topology) |
| PL-16 | The end-to-end test required an analytics run, which exists only from Stage 6 | to an epoch from Stage 2; to an epoch and a run from Stage 6 | [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria), [12 Stage 2](12-implementation-roadmap.md#stage-2-latent-layer-on-the-production-core-parity), [12 Stage 6](12-implementation-roadmap.md#stage-6-communities) |
| PL-17 | Without the proxy (Stage 4) no stage before it had an identity path; two processes per container implied a supervisor | the proxy is a Stage 4 component; until then loopback ports and caller-sent identity headers, no default identity; deployables run as threads of one process | [10 §9](infrastructure/10-contracts-and-data-models.md#9-http-api-conventions), [11 §2.1](infrastructure/11-deployment-operations-ssd.md#21-reference-packaging), [11 §6](infrastructure/11-deployment-operations-ssd.md#6-security), [12 Stage 4](12-implementation-roadmap.md#stage-4-read-path-v0-and-the-retrieval-gate) |
| PL-18 | The corpus loader sat on the Stage 1 gate path that does not measure it | an output of the stage, outside its gate | [12 Stage 1](12-implementation-roadmap.md#stage-1-ingestion-boundary-and-the-embeddings-gateway) |

**Implementing the first milestone (IM-01 onward).** Found while coding M1 and fixed in the change that found it.

| # | Finding | Disposition | Where |
|---|---|---|---|
| IM-01 | The prototype's reference ran on other builds of the pinned versions, so no image reproduces it bit for bit; on the pinned builds the result depends on the BLAS thread count, which 04 listed as configuration | the image pins one thread and the Haswell kernels; CI compares against a prototype run in the image; the documented numbers are checked on the prototype's environment (plan decision 6) | [04 §4](services/04-graph-ssd.md#4-non-functional-requirements), [04 §9](services/04-graph-ssd.md#9-deployment-and-configuration), [12 Stage 2](12-implementation-roadmap.md#stage-2-latent-layer-on-the-production-core-parity), [Stage 0 parity spike](../reports/stage0-parity-spike.md) |
| IM-02 | 02 did not say what one vector index covers. One index over a partition that several corpora share returned fewer than `k` rows to a search filtered to a small corpus (recall@10 0.40), and refused a row of another dimension | the vector index is one per corpus and embedding profile, a partial expression index (recall@10 0.998); where an index still holds rows the query filters out, the search uses the iterative scan (recall@10 0.98–0.997) | [02 §5](services/02-ingestion-ssd.md#5-data-model-and-persistence), [02 §6.4](services/02-ingestion-ssd.md#64-read-contracts), [Stage 0 extension spike](../reports/stage0-extension-spike.md) |
| IM-03 | 11 §5.1 named neither the migration role nor how the migrations of several services are ordered, while a view of one service reads another's contract | the runtime role is named after its service, the migration role is `<service>_migrator`; the migrations of all services form one sequence, each file run as its service's migration role, the first by the cluster administrator; a role reads the `*_api` schemas whose contracts list it as a consumer in 10 §8, whose consumers column is now complete and defines its three phrases (rule 6); a migration role holds the rights of its runtime role; the grants test acts as each role (`SET ROLE`) | [11 §5.1](infrastructure/11-deployment-operations-ssd.md#51-postgresql), [11 §9, §10](infrastructure/11-deployment-operations-ssd.md#9-operations), [10 §8](infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| IM-04 | 10 §2 did not define the canonical JSON that a `profile_id` hashes, and two serialisers give one configuration two ids | the canonical JSON is the UTF-8 text of the configuration as a PostgreSQL `jsonb` value; only `register_profile` computes the id. The owner confirms this definition | [10 §2](infrastructure/10-contracts-and-data-models.md#2-core-identifiers) |
| IM-05 | 09 gave lease reclaim to the scheduler loop, which cannot fail a job it does not own, and left the lease of a `claim_job` call to the caller although per-type leases are configuration | `reclaim_expired_leases()` fails each expired job as its owner would; a null `lease_seconds` means the job type's lease; the error codes of the functions are named | [09 §3.1](infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service), [09 §4](infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle) |
| IM-06 | The event append and the claim read under a snapshot that must be newer than their lock, which only `READ COMMITTED` gives, while 05 §7.2 completed a job inside its `REPEATABLE READ` export transaction: a completion then reused a sequence number whenever another event of the corpus had committed since the export began | both functions refuse any other isolation level; 05 completes that job in a `READ COMMITTED` transaction after the export | [09 §3.1](infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service), [05 §7.2](services/05-analytics-ssd.md#72-steps-of-a-run) |
| IM-07 | 10 §6.1 named the parts of a job's event id but not the UUIDv5 namespace or the ordinal | namespace = the `job_id`, name = `<event_type>\|<ordinal>`, ordinal = the position among the job's completion events from 0 | [10 §6.1](infrastructure/10-contracts-and-data-models.md#61-envelope) |
| IM-08 | Validation "outside production" assumed every non-production process can read the contract files and the validation library; images carry neither | the worker library validates the claimed job and its events when it is given a validator; tests and CI give it one, images do not | [09 §3.1, §5](infrastructure/09-orchestration-messaging-ssd.md#5-event-log), [10 §11](infrastructure/10-contracts-and-data-models.md#11-validation) |
| IM-09 | 10 §5 did not say how an ordering key is formed, and two job types each run under another job type's key | `<job_type>\|<corpus_id>`, with the job type whose key the job shares | [10 §5](infrastructure/10-contracts-and-data-models.md#5-job-contract) |
| IM-10 | Reconcile re-derived jobs on a timer from `ingestion_api.batches_v1` and each succeeded job, a second statement of the trigger table. A pass already enqueues an event's jobs in the transaction that moves the cursor, and re-deriving after a profile was rebound would enqueue done work again under the new profile | no separate reconcile: the cursor never passes an event whose jobs are not enqueued, and a stopped scheduler reads the same events again. ADR 0003's consequence that a missed trigger cannot lose work holds by this; the ADR is not edited | [09 §6](infrastructure/09-orchestration-messaging-ssd.md#6-scheduling), [§7.4](infrastructure/09-orchestration-messaging-ssd.md#74-recovery-and-replay), [§11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria); [10 §5.1](infrastructure/10-contracts-and-data-models.md#51-job-type-catalogue); [11 §9](infrastructure/11-deployment-operations-ssd.md#9-operations); [12 Stage 0](12-implementation-roadmap.md#stage-0-foundations-and-decisions) |
| IM-11 | 09 §9 kept a subject index for the joins, but 10 §6.1 fixes no subject per event type, and a join on epochs needs "at or beyond" | joins match payload fields that the contracts require, outside campaigns; the index serves their corpus and type | [09 §9](infrastructure/09-orchestration-messaging-ssd.md#9-data-model) |
| IM-12 | 11 §6 gives roles per corpus, provisional until O-5, while the identity header of 10 §9 carries role claims in no stated form and names no corpus | `X-User-Roles` lists role names, separated by commas; until O-5 a role holds for every corpus | [10 §9](infrastructure/10-contracts-and-data-models.md#9-http-api-conventions), [11 §6](infrastructure/11-deployment-operations-ssd.md#6-security) |
| IM-13 | Readiness compares the migrations with the version a release needs (09 §10), but no runtime role could read the migration ledger, and a database migrated beyond that version is still compatible (10 §10) | every runtime role reads `public.schema_migrations`; `/ready` needs the ledger at the last migration the release reads or beyond | [09 §10](infrastructure/09-orchestration-messaging-ssd.md#10-deployment-and-configuration), [11 §5.1](infrastructure/11-deployment-operations-ssd.md#51-postgresql) |
| IM-14 | 09 §10 listed the coordinator's metrics without names, and a duration histogram needs the process that runs the jobs, which is not the coordinator | gauges read from the database at each scrape, named in 09 §10; job duration and attempts are totals over succeeded jobs, with their count; every replica reports the same values, read as `max` | [09 §10](infrastructure/09-orchestration-messaging-ssd.md#10-deployment-and-configuration) |
| IM-15 | 12 listed the parity profiles among the Stage 0 outputs, but the values of the chunking and embedding profiles belong to Stage 1 code (the parity chunker; the journal import's embedding profile), and no Stage 0 service starts that could register them | Stage 0 ships the growth parity profile with the graph service, registered by the service's start-up (a stub worker's until Stage 2); the chunking and embedding parity profiles arrive with WP1.3 and WP1.5 | [12 Stage 0](12-implementation-roadmap.md#stage-0-foundations-and-decisions), [04 §3.1](services/04-graph-ssd.md#31-growth-profile) |
