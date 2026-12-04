# ADR 0001: Service decomposition

| | |
|---|---|
| **Status** | Proposed |
| **Date** | 2026-12-04 |
| **Specified in** | [01 §2–§3](../01-target-architecture.md#2-evaluation-of-the-initial-decomposition) |

## Context

The brief proposes eight components and asks that the list be evaluated, not adopted. The existing system is a
single-process prototype with no service boundary at all: one command replays the journal, builds both graph layers in
memory and rewrites a graph database (lac: `v4_entity_bridges/main.py`). The scaling proposal describes four contours
(rolling ingestion, a unified PostgreSQL core, a network-science worker, the map with on-demand descriptions) without
naming services.

A boundary is worth its cost only where at least one of these differs on its two sides: the data owned, the resource
that bounds the work (CPU, GPU, memory, an LLM), the failure mode, the pace of change, or the need to scale alone.

## Decision

Eight components, each the single writer of its data:

| Component | Owns | Bound by |
|---|---|---|
| `ingestion` | documents, sections, chunks, chunk vectors, batches, the lexical and vector indexes | CPU, the embedding endpoint |
| `entity` | mentions, the entity registry, forms, redirects, the link-change feed | GPU (extraction), CPU (resolution) |
| `graph` | the latent layer, the structural and name layers, epochs | CPU and memory, serial per corpus |
| `analytics` | supergraph, communities, lineage, health reports | memory |
| `description` | passports, summaries | the LLM |
| `navigation` | layouts; serves everything | request load |
| `llm-gateway` | nothing (stateless) | the model endpoints |
| `coordinator` | jobs, events, profiles, corpora, campaigns | nothing significant |

Changes against the brief's list:

1. **Chunking stays inside ingestion.** A chunk has no meaning apart from the document version it came from; a
   separate chunking service would own nothing.
2. **Graph construction is widened to the whole dual graph.** The brief has no owner for the latent concept layer,
   which is the core of the existing system.
3. **Entity extraction and resolution are one service with two worker roles** ([ADR 0004](0004-entity-service-boundary.md)).
4. **"Model Relationship and Reconciliation" becomes the description service**, pending confirmation
   ([ADR 0009](0009-model-relationship-and-reconciliation-scope.md)).
5. **Orchestration and messaging are one small coordinator** ([ADR 0003](0003-orchestration-and-messaging.md)).
6. **Worker roles, not more services**, where the data is the same and only the resource differs
   (`entity-extractor` and `entity-resolver`; `graph-latent` and `graph-structural`).

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| One deployable per item of the brief, plus one per sub-step (chunker, embedder, extractor, resolver, latent builder, structural builder, …) | independent scaling of every step | most steps own no data; each boundary adds a contract, a deployment and a failure mode; the steps that truly need to scale alone (extraction, analytics, the API) already do as roles or services |
| A modular monolith: one process, modules per responsibility | simplest to build and run; the prototype's shape | the GPU extractor, the memory-bound analytics run and the interactive API cannot share a process without one starving the others; a crash in one stage stops all |
| Fewer services: merge `entity` into `graph`, `description` into `navigation` | fewer contracts | `entity` is GPU-bound and its model changes on its own schedule; `description` depends on an LLM and must not make the read path depend on one |
| More services: separate "latent model" and "entity graph" services | mirrors the two layers | they are one consistency boundary; a reader needs both layers at the same batch ([ADR 0005](0005-dual-graph-ownership-and-incremental-construction.md)) |

## Rationale

Each of the eight differs from its neighbours on at least two of the criteria in the Context. Fewer would merge a GPU
job or an LLM dependency into a component that should not carry it; more would create components without data.
Packaging can still be coarser than the decomposition: on one node, the worker roles of a service run in one process
([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)).

## Consequences

- Eight contracts to keep stable instead of one code base to refactor freely. Contracts are fixed in Stage 0.
- The data dependency graph is acyclic ([01 §5](../01-target-architecture.md#5-service-dependency-map)); two candidate
  cycles in the proposal were removed and each removal has a cost stated in the specifications.
- The first milestone can be built with four components (`coordinator`, `ingestion`, `graph`, and `llm-gateway` for
  embeddings) and the others stubbed.

## Reconsider when

- A role inside a service needs a release cycle or a team of its own.
- Two services are found to change together in every release: merge them.

## Status

Proposed. Needs the owner's review of the responsibility table in
[01 §3](../01-target-architecture.md#3-services-and-responsibility-allocation).
