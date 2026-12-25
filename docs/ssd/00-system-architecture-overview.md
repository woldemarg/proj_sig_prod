# 00. System Architecture Overview

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | Purpose of the system, assessment of the current implementation, target direction, constraints, assumptions, open questions |
| **Next** | [01 Target Architecture](01-target-architecture.md) |

Evidence tags: **[Existing]** verified in the prototype's code, **[Intended]** stated in the scaling proposal,
**[Proposed]** introduced by this design, **[Open]** not resolvable from the available evidence.

---

## 1. Purpose and scope

**InsightGraph** (the name the scaling proposal uses for the system) builds a knowledge graph from a text corpus
without a predefined schema and lets people explore it. The graph has two layers over the same text passages:

- a **latent layer** of *concepts* (latent attractors): centroids in the embedding space that grow as text arrives.
  Every passage belongs to one to three concepts, so the layer covers the whole corpus;
- a **structural layer** of *entity anchors*: named entities extracted from the text, linked when they are mentioned
  together. It is sparse and selective, and it is what connects passages that share a specific thing.

A third structure, the **name layer**, projects every known entity form onto every passage's words and gives the
validated retrieval path (the *bridge query*) its links.

The target system must do this for tens of thousands of documents (the proposal's working range is 500 thousand to
10 million passages), incrementally, and present the result as an interactive, hierarchical map with readable
descriptions [Intended].

**In scope of this document set:** the target architecture and the specifications needed to build it.
**Out of scope:** implementation; changes to the prototype; any performance target that is not already stated in a
source.

---

## 2. Source material

| # | Source | What it is | Used for |
|---|---|---|---|
| S1 | The prototype: the `lac` research repository at commit `1a67665`, packages `v4_entity_bridges/`, `v3_combined_graph/`, `v2_orchestrator/`, `corpus/`, `evalkit/` | the existing implementation | everything tagged [Existing] |
| S2 | The prototype's documentation: `lac: docs/v4-entity-bridges/` (ten pages), `docs/architecture-decisions/003-entity-bridges.md`, `docs/graph-versions.md`, `docs/evaluation-summary.md` | the documented behaviour and the measured results | cross-checked against S1 |
| S3 | The scaling proposal: [`../raw/graph_scaling.md`](../raw/graph_scaling.md) (in Ukrainian; seven sections, an audit, a four-phase roadmap) | the intended production direction | everything tagged [Intended] |
| S4 | The task brief (the proposed decomposition into seven services plus orchestration) | additional requirements | the structure of this document set |
| S5 | The ADS project's LLM gateway: `ADS: llm/` at commit `d30440a1`, with its callers and deployment files | a reference implementation of a gateway | [08](services/08-llm-gateway-ssd.md) |

Limitations of the evidence:

- This repository contains no code. "The existing system" is the research prototype (S1), which lives in another
  repository and is referenced here by project name and path.
- The proposal's capacity and cost figures are model estimates by its author; several carry the proposal's own
  caveat that they need local verification. They are quoted as [Intended], never as facts.
- The proposal's external sources (benchmarks, papers, product claims) were not re-verified.
- No requirements document exists for users, access control, availability or data retention.

---

## 3. Current implementation

### 3.1 What exists

The prototype is a deterministic, single-process research pipeline. One command (`python -m v4_entity_bridges.main`)
rebuilds everything from a journal of prepared vectors.

```mermaid
flowchart LR
    subgraph v2["v2_orchestrator (must run first)"]
        W["Wikipedia fetch<br/>corpus/wikipedia.py"] --> CH["split 1024 chars, overlap 128"]
        CH --> EM["embed in-process<br/>sentence-transformers"]
        EM --> CEN["centre on running mean,<br/>normalise"]
        CEN --> J[("journal<br/>chunks.jsonl<br/>embeddings.mmap")]
    end
    subgraph v4["v4_entity_bridges.main"]
        J --> LS["load_source<br/>chunk id = row"]
        LS --> MF["chunk_forms<br/>GLiNER or cache"]
        MF --> MC[("mentions.jsonl")]
        LS --> RP["v3 engine.replay<br/>batch by batch"]
        RP --> DG["DualGraph.build<br/>per batch, in memory"]
        MF --> DG
        MF --> NL["EntityGraph.names<br/>after the last batch"]
        DG --> ST[("snapshot.npz<br/>batches.json<br/>health.md")]
        DG --> HT["sphere HTML<br/>latent layer only"]
        DG --> N4[("Neo4j ontologyv4<br/>cleared, rewritten")]
        NL --> N4
    end
```

| Capability | Status | Evidence |
|---|---|---|
| Fetch documents | [Existing] Wikipedia articles only, with retries and back-off | `corpus/wikipedia.py`, `fetch` |
| Parse other formats (PDF, DOCX) | missing | — |
| Chunk | [Existing] fixed-size recursive character splitter, 1,024 characters with 128 overlap | `corpus/wikipedia.py`, `chunk`; `.env.sample` |
| Adaptive, parent–child chunking | [Intended] | proposal §6 |
| Register documents, track their state, detect duplicates | missing; a chunk is a dictionary `{id, text, source, article, article_label}` | `v2_orchestrator/main.py`, `_assign_global_chunk_ids` |
| Embed | [Existing] in-process; vectors centred on a running global mean, then normalised | `v2_orchestrator/ingest.py`, `embed_chunks_raw`; `storage.py`, `update_global_mean` |
| Persist chunks and vectors | [Existing] append-only JSONL plus a memory-mapped matrix that is rewritten in full on every append | `v2_orchestrator/chunk_journal.py` |
| Extract entities | [Existing] zero-shot GLiNER, seven labels, threshold 0.5, cached by a hash of the text; the title is not part of the input | `v4_entity_bridges/mentions.py`, `extract`, `refresh`; `main.py`, `chunk_forms` |
| Resolve entities | partial: exact match of a canonical surface form (`canon`); aliases are separate anchors by design | `mentions.py`, `canon`; `docs/architecture-decisions/003-entity-bridges.md`, "Out of scope" |
| Name projection | [Existing] every form located in every chunk as a word n-gram of up to six words, once, after the last batch | `mentions.py`, `projected_forms`; `graph.py`, `EntityGraph.names` |
| Grow the latent layer | [Existing] assign → EMA with inertia → orphans → OMP minting with signed repair → soft merge → trust region → mutual k-NN `RELATED_TO` | `v3_combined_graph/engine.py`, `run_batch`, `replay` |
| Build the structural layer | [Existing] in memory, from scratch after every batch; singletons and hubs (more than 50 passages) dropped; co-mention between anchors of at most 10 passages | `v4_entity_bridges/graph.py`, `EntityGraph.build`, `comention` |
| Persist the graph | partial: a snapshot file, and a Neo4j database that is cleared and rewritten on every run, then count-verified | `publish.py`, `publish`; `v3_combined_graph/publish.py`, `verify` |
| Walk the graph | [Existing] library function: two structural hops and one latent hop from seed passages | `graph.py`, `DualGraph.reach` |
| Retrieve (the bridge query) | [Existing] library function; the base ranking and the query vector are the caller's | `query.py`, `bridge_ranking`; `graph.py`, `EntityGraph.bridges`, `named_in` |
| Query service; lexical index | missing; BM25 exists only in the evaluation kit | `docs/v4-entity-bridges/query.md`; `evalkit/bm25.py` |
| Community detection | missing as a feature; Louvain is run only to compute a health marker | `health.py`, `entity_markers` |
| Descriptions of concepts or communities | missing; concepts are vectors with no text | — |
| LLM use | none anywhere in the prototype | repository search |
| Visualisation | partial: a static HTML sphere of the latent layer; the structural layer is browsed in the Neo4j browser | `viz.py`; `docs/v4-entity-bridges/operations.md` |
| Orchestration, messaging, job tracking | missing; one loop in one process | `main.py`, `run` |
| Resume after interruption | missing in v4 by design ("no resume: the run is a deterministic replay") | `docs/v4-entity-bridges/operations.md` |
| Health reporting | [Existing] counts per batch; topology markers on full runs | `graph.py`, `DualGraph.counts`; `health.py` |
| Configuration | [Existing] environment variables read from a root `.env` | `settings.py`; `v2_orchestrator/settings.py` |
| Deployment, containers, CI | missing | — |
| Tests | [Existing] unit and offline end-to-end tests; a check of the database expansion against the in-process one | `v4_entity_bridges/tests/` |
| Evaluation harness | [Existing] single-hop and multi-hop suites with paired bootstrap intervals | `eval_singlehop/`, `eval_multihop/`, `evalkit/` |

### 3.2 What has been measured

All figures are from the prototype's documentation (S2) and are the baseline the production system must reproduce
before it changes any algorithm.

| Measurement | Value | Source |
|---|---|---|
| Reference corpus | 40 Wikipedia articles, 3,115 chunks, 8 batches of 5 articles | `docs/v4-entity-bridges/README.md` |
| Latent layer on it | 387 concepts, 6,400 passage–concept links, 731 `RELATED_TO` edges | same |
| Structural layer on it | 2,396 anchor forms, 522 bridging anchors, 1,681 attachments, 1,198 co-mention edges; 73 % of chunks hold no bridging anchor | `docs/v4-entity-bridges/health-markers.md` |
| Name layer on it | 815 bridging names | `docs/v4-entity-bridges/mentions.md` |
| Bridge query, 1,600 held-out multi-hop questions over 31,869 passages | recall@5 0.603 against 0.554 (dense) and 0.585 (BM25 fusion); +0.018 [+0.010, +0.026] over BM25 fusion; first rank kept; about 6 ms per question | `docs/v4-entity-bridges/query.md` |
| Where the gain is | two-hop questions (+0.028); three-hop level; four-hop below in point estimate | same |
| Extraction speed | about 20 passages per second on a laptop GPU | `docs/v4-entity-bridges/mentions.md` |
| Bridge expansion latency | 0.3 / 0.6 ms in process; 9 / 43 ms through Neo4j (p50 / p95) | `docs/v4-entity-bridges/query.md` |

Three properties of the prototype that the documentation and the code state differently, or that only the code shows:

1. **Vectors.** `docs/graph-versions.md` says all four graph versions embed with a 1,024-dimension model. The product
   code defaults to a 384-dimension multilingual model (`v2_orchestrator/settings.py`, `EMBEDDING_MODEL`) and centres
   the vectors on a running mean before storing them. The 1,024-dimension, uncentred vectors are those of the
   evaluation suites (`evalkit/embedder.py`). The confirmed retrieval numbers therefore belong to the suite's
   configuration, not to the product's default.
2. **Title in the extractor's input.** The product reads a chunk's text without its title; the suite that confirmed
   the bridge query read title and text. The documentation states this deviation itself
   (`docs/v4-entity-bridges/query.md`, "One deviation from the confirmed configuration").
3. **Determinism instead of persistence.** Nothing in v4 is updated in place. Correctness comes from replaying the
   whole journal; the mention cache is the only artefact reused between runs.

---

## 4. Limitations of the current implementation

| # | Limitation | Evidence | Consequence at the target scale |
|---|---|---|---|
| L1 | The whole corpus is in memory and the dual graph is rebuilt after every batch. | `graph.py`, `DualGraph.build` uses dense `W` (passages × concepts) | batch time and memory grow with the corpus [Intended: proposal §1 calls this critical] |
| L2 | `RELATED_TO` is recomputed over all centroids after every batch with a dense K×K similarity. | `engine.py`, `calculate_knn_topology` | 6–37 GB of memory per batch at 40–100 thousand concepts [Intended: proposal §1] |
| L3 | The assignment threshold is a percentile over the same dense K×K similarity, every batch. | `engine.py`, `compute_adaptive_threshold` | a second quadratic step; not in the proposal's audit |
| L4 | Degree caps are absolute counts (50, 10, 100). | `settings.py`; `docs/v4-entity-bridges/dual-graph.md` §5 | at millions of chunks every meaningful entity exceeds the cap and is dropped [Intended: proposal §1]; already observed as a 6 % loss when anchors crossed the cap in a later batch [Existing: `dual-graph.md` §5] |
| L5 | The mention cache is one file rewritten in full; the extractor runs single-stream. | `mentions.py`, `refresh`, `extract` | gigabytes of I/O per batch; days of extraction [Intended: proposal §1] |
| L6 | Entity identity is an exact string match. | `mentions.py`, `canon` | aliases and inflected forms split one entity into several anchors |
| L7 | The name layer is built once, after the last batch, by intersecting every chunk's n-grams with the vocabulary. | `main.py`; `mentions.py`, `projected_forms` | incompatible with rolling ingestion |
| L8 | Publication clears and rewrites the graph database. | `publish.py`, `publish` | downtime proportional to the graph on every update |
| L9 | Two existing concepts are never merged and no concept is removed (only a newly extracted atom can be absorbed, at minting time); chunks are never removed. | `engine.py` docstring ("Concepts are never removed, so a concept's id is its row") and `_mint`; the journal is append-only | duplicate topics accumulate; documents cannot be changed or deleted |
| L10 | Identifiers are positions (chunk id = row, concept id = row, anchor id = order of first appearance). | `v3_combined_graph/main.py`, `load_source`; `graph.py`, `EntityGraph.build` | no stable reference survives a rebuild; nothing external can point into the graph |
| L11 | No service surface: no API, no job state, no access control, no telemetry beyond printed lines. | section 3.1 | not operable |
| L12 | Concepts have no human-readable representation; there is no hierarchy above them. | section 3.1 | the graph cannot be presented as a map |
| L13 | The visualisation is one static file of the latent layer. | `viz.py` | does not scale and omits entities |

---

## 5. Target architecture in one page

The detailed design is in [01](01-target-architecture.md).

```mermaid
flowchart TB
    CUR(["Curator or<br/>source system"])
    ANA(["Analyst"])
    OPS(["Operator"])
    IDP["Identity provider"]
    MP["Model providers<br/>(hosted or local)"]
    SRC[("Source document stores")]

    subgraph IG["InsightGraph"]
        direction TB
        ING["Ingestion"]
        ENT["Entity"]
        GR["Graph"]
        AN["Analytics"]
        DE["Description"]
        NAV["Navigation + Mind Map UI"]
        GW["LLM Gateway"]
        CO["Coordinator"]
        DB[("PostgreSQL")]
    end

    CUR -->|"register documents"| ING
    SRC -->|"files"| ING
    ANA -->|"explore, search"| NAV
    OPS -->|"monitor, retry, reprocess"| CO
    IDP -.->|"tokens"| IG
    GW -->|"chat, embeddings"| MP
```

The diagram above is the **system context**: three human or system actors, three external dependencies.

| Service | One-line responsibility |
|---|---|
| Ingestion | documents in, stable embedded chunks out, in sealed batches |
| Entity | mentions, entities, name projection; hands over link changes |
| Graph | the dual graph: concepts and their relations, entity statuses and co-mention; publishes epochs |
| Analytics | community hierarchy over the concept supergraph, with stable ids; topology health |
| Description | passports and summaries of concepts and communities, kept consistent with the graph |
| Navigation | read-only API for the map, bounded traversal and the bridge query; the web application |
| LLM Gateway | one interface to chat and embedding models, provider-independent |
| Coordinator | turns events into jobs, tracks them, retries them, keeps the event log |

### 5.1 Major principles

The nine principles are stated in [01 §1](01-target-architecture.md#1-architectural-principles). The three that shape
everything else:

1. **One PostgreSQL cluster, one schema per service.** Ownership is enforced by database roles; services read each
   other through versioned views.
2. **Sealed batches, change feeds and epochs** carry consistency between services; events only wake consumers up.
3. **Parity before scale.** The first milestone reproduces the prototype's numbers in section 3.2 on the production
   core.

### 5.2 High-level processing lifecycle

1. A document is registered; ingestion parses, chunks and embeds it.
2. Ready chunks are sealed into a batch with a sequence number.
3. In parallel: mentions are extracted and resolved into link changes; the latent layer grows by the batch.
4. The structural layer applies the link changes.
5. When both layers have applied the batch, the graph publishes an epoch.
6. Concept passports are refreshed; by policy, communities are recomputed, their passports refreshed, summaries marked
   stale, and a layout built.
7. The navigation service serves the map, traversals and search, each response naming the epoch and run it is based on.
8. Summaries are generated before use for the top of the hierarchy and on demand for everything else.

The sequence diagram and the failure, incremental and reprocessing variants are in
[01 §9](01-target-architecture.md#9-end-to-end-processing-workflow).

---

## 6. External dependencies

| Dependency | Needed by | Nature |
|---|---|---|
| Model endpoints for chat and embeddings | `llm-gateway` | replaceable; hosted initially, local later [task brief]; the proposal's end state is local inference [Intended] |
| The entity extraction model (a GLiNER model, downloaded once) | `entity` | in-process; the proposal keeps it [Intended, with the measurement that entity links connect evidence 80–126 times more often than chance] |
| Source document stores | `ingestion` | by URI or upload |
| Identity provider | the edge, all public APIs | [Open] |
| PostgreSQL extensions for vectors and BM25 | `ingestion` | [Intended]; the choice between the two BM25 candidates is open |

---

## 7. Key architectural constraints

| # | Constraint | Origin |
|---|---|---|
| K1 | The graph composition is fixed: latent concepts with `RELATED_TO`; entity anchors with capped co-mention; the name layer. No concept-level co-occurrence relation. | [Existing] accepted decision in the prototype (`docs/architecture-decisions/003-entity-bridges.md`) |
| K2 | The bridge query is the retrieval path. No model other than the question embedder runs at query time. The agent that answers questions is a chat model above retrieval, and adds no ranking ([ADR 0012](adr/0012-question-answering-agent.md)). | [Existing] the only mechanism confirmed above the strongest non-graph baseline |
| K3 | Entity extraction is by a span-extraction model, not by LLM triple extraction. | [Intended] proposal §3 |
| K4 | LLM calls happen for descriptions, not during indexing of every chunk. | [Intended] proposal §5 |
| K5 | The latent growth is order-dependent: the same batches in a different order give a different graph. | [Existing] EMA updates in `engine.py` |
| K6 | The title of a document is metadata; it is not part of the extractor's input. | [Existing] `main.py`, `chunk_forms`; restated in proposal §6 |
| K7 | Chunk overlap inflates entity degrees; the adaptive chunker uses none. | [Intended] proposal §6 |
| K8 | Every graph change that claims an improvement is checked against dense and BM25-fusion controls with paired intervals. | [Existing] the prototype's evaluation discipline; restated in proposal §7 |
| K9 | This task changes documentation only. | task brief |

---

## 8. Assumptions

| # | Assumption | If it is wrong |
|---|---|---|
| A1 | The target range is 500 thousand to 10 million chunks on one database node [Intended]. | above roughly 10–50 million chunks the proposal itself expects sharding or an external vector store; [ADR 0002](adr/0002-postgresql-single-system-of-record.md) names this as a reconsideration trigger |
| A2 | Ingestion is batch-oriented (documents arrive in sets), not a low-latency stream. | sealing policy and the serial stages would need a different design |
| A3 | A graph that lags the newest documents by one pipeline pass is acceptable to users, as long as the lag is visible. | cross-service transactions would be required |
| A4 | One team operates the whole system. | schema-per-service on one cluster becomes a coordination cost; move towards database-per-service |
| A5 | Corpus-level access control is sufficient initially. | see C-1 in [10 §12](infrastructure/10-contracts-and-data-models.md#12-open-questions) |
| A6 | The prototype's artefacts (journal, mention cache, snapshot) are available as parity fixtures. | parity would have to be re-established from a fresh prototype run |

---

## 9. Unresolved questions

The full register is in [01 §16](01-target-architecture.md#16-open-questions) and in section 12 of each SSD. The
questions that need the owner before work can start on the stage they block:

| # | Question | Blocks |
|---|---|---|
| O-1 | Scope of the "Model Relationship and Reconciliation" component: decided 2026-12-07, reading C, the description service (ADR 0009, PL-50) | Stage 7 |
| O-2 | Embedding model and centring rule for production corpora (recommended: the evaluation suites' Qwen3-Embedding-0.6B, uncentred); decided for M-demo's live corpus: Qwen3, uncentred (PL-64) | Stage 1 for new corpora |
| O-3 | BM25 scoring: decided 2026-12-07, a BM25 score computed in SQL, no extension (PL-42) | Stage 4 |
| O-5 | Identity provider and roles | any shared environment |

None of them blocks the first milestone (Stages 0–2).
