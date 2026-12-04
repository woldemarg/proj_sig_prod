# Architecture Decision Records

Each record states one decision of the target architecture: its context, the decision, the alternatives that were
weighed, the reasoning, the consequences, and its status.

## Status values

| Status | Meaning |
|---|---|
| **Proposed** | recommended by this specification set; not yet approved by the owner. Implementation that depends on it should not start before approval. |
| **Accepted** | approved by the owner. |
| **Superseded** | replaced by a later record, which it names. |

**Every record below is Proposed.** This specification set was prepared without a review round with the owner, so
nothing in it is marked Accepted. A record that rests on an unresolved assumption says so in its Status section and
names what is needed to resolve it.

## Index

| # | Decision | Status | Blocks | Needs before acceptance |
|---|---|---|---|---|
| [0001](0001-service-decomposition.md) | Eight components; worker roles inside services | Proposed | Stage 0 | owner review |
| [0002](0002-postgresql-single-system-of-record.md) | One PostgreSQL cluster, schema per service, read contracts as views | Proposed | Stage 0 | owner review (the extension spike is a Stage 0 exit check that can reopen it) |
| [0003](0003-orchestration-and-messaging.md) | Coordinator, job queue and event log in PostgreSQL; no broker, no workflow engine | Proposed | Stage 0 | owner review |
| [0004](0004-entity-service-boundary.md) | Extraction and resolution in one service; graph persistence elsewhere | Proposed | Stage 3 | owner review |
| [0005](0005-dual-graph-ownership-and-incremental-construction.md) | One owner of both graph layers; ordered batches, change feed, epochs | Proposed | Stage 2 | owner review |
| [0006](0006-community-detection-on-analytical-projection.md) | Community detection on an in-memory projection of the attractor supergraph | Proposed | Stage 6 | owner review; library check |
| [0007](0007-data-synchronisation.md) | Epochs, change feeds, basis stamps, staleness flags, redirects | Proposed | Stage 2 | owner review |
| [0008](0008-llm-gateway.md) | One gateway for chat and embeddings on the ADS pattern; extraction in-process | Proposed | Stage 1 | owner review |
| [0009](0009-model-relationship-and-reconciliation-scope.md) | "Model Relationship and Reconciliation" is the node description service | Proposed, **rests on an unresolved interpretation** | Stage 7 | the owner's confirmation of the intended meaning |
| [0010](0010-graph-navigation-and-visualisation.md) | Read-only backend plus web application; relational traversal first | Proposed | Stage 4 | owner review |
| [0011](0011-identifiers-profiles-and-reprocessing.md) | Stable identifiers, immutable profiles, reprocessing by campaigns | Proposed | Stage 0 | owner review |

## Decisions inherited from the prototype

These were decided and recorded in the prototype's repository before this work. The target architecture treats them
as constraints and does not reopen them.

| Decision | Source |
|---|---|
| The graph is a dual graph: a latent concept layer with `RELATED_TO`, and a structural entity layer with capped co-mention; no concept-level co-occurrence relation | lac: `docs/architecture-decisions/003-entity-bridges.md` |
| Entities come from a zero-shot span-extraction model, not from LLM triple extraction | lac: `docs/v4-entity-bridges/mentions.md`; restated by the scaling proposal (§3) |
| The bridge query over the name layer is the one retrieval method confirmed on held-out data; the graph walk as a ranking was rejected | lac: `docs/v4-entity-bridges/query.md` |
| A document's title is metadata and is not read by the extractor | lac: `v4_entity_bridges/main.py`; restated by the scaling proposal (§6) |

## Conventions

- One decision per record. An Accepted record is never edited to change its decision; a new record supersedes it.
  A Proposed record is a draft under review and is corrected in place.
- A record links to the specification sections that implement it, and those sections link back.
- "Reconsider when" names the observable condition that would reopen the decision.
