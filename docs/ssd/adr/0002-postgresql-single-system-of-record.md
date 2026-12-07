# ADR 0002: PostgreSQL as the single system of record

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [01 §7](../01-target-architecture.md#7-data-ownership), [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts), [11 §5](../infrastructure/11-deployment-operations-ssd.md#5-data-stores) |

## Context

**What exists.** The prototype has no database of record. Its state is a set of files: an append-only chunk journal,
a memory-mapped matrix of vectors that is rewritten in full on every append, and a mention cache in one JSON-lines
file (lac: `v2_orchestrator/chunk_journal.py`; `v4_entity_bridges/mentions.py`). The graph is rebuilt in memory on
every run and then mirrored into a graph database that is cleared and rewritten each time (lac:
`v4_entity_bridges/publish.py`). The mirror is used for browsing; the validated retrieval runs on in-memory arrays,
where a two-hop expansion took 0.3 ms at the median against 9 ms through the graph database (lac:
`docs/v4-entity-bridges/query.md`).

**What is required.** From the specifications:

| Requirement | Source |
|---|---|
| Apply a batch incrementally and atomically, together with the marker that says it was applied | [04 §7](../services/04-graph-ssd.md#7-processing-logic-and-state-transitions) |
| Nearest-neighbour search over chunk vectors (retrieval) and over concept centroids (growth at scale) | [02](../services/02-ingestion-ssd.md), [04](../services/04-graph-ssd.md) |
| Lexical search with BM25 scoring (fusion, retro-projection) | [07 §7.3](../services/07-navigation-ssd.md#73-search), [03 §7.3](../services/03-entity-ssd.md#73-resolution) |
| One- and two-hop expansions over chunk–entity and chunk–concept links | [07 §7.4](../services/07-navigation-ssd.md#74-bounded-expansion) |
| A job queue and an event log whose entries commit atomically with the data they describe | [09](../infrastructure/09-orchestration-messaging-ssd.md) |
| A consistent bulk read for analytics | [05 §7.2](../services/05-analytics-ssd.md#72-steps-of-a-run) |
| Whole-graph algorithms (community detection) | [05](../services/05-analytics-ssd.md) |

**What the proposal intends.** One PostgreSQL core (versions 16 to 18) with a vector extension, a BM25 extension and,
with stated caveats, an in-database graph engine for the backbone (proposal §2). Its own comparison notes that no
candidate except a graph database with an analytics library runs community detection inside the store.

## Decision

1. **One PostgreSQL cluster is the system of record for every service.**
2. **Each service owns one schema and is its only writer.** Cross-service reads go only through versioned views and
   functions in a sibling `*_api` schema, enforced by database roles.
3. **Vector and lexical search run in PostgreSQL.** The vector extension must provide exact and approximate search.
   Lexical search starts on the built-in full-text search; a BM25 extension is adopted only if the Stage 4 retrieval
   gate requires it (open question O-3: two candidates with different licences). O-3 was decided on 2026-12-07
   (Status): the index stays the built-in one, its score is BM25 computed in SQL, and no extension is adopted.
4. **No graph database and no in-database graph engine at the start.** Traversals are indexed joins
   ([ADR 0010](0010-graph-navigation-and-visualisation.md)). Whole-graph algorithms run outside the database
   ([ADR 0006](0006-community-detection-on-analytical-projection.md)).
5. **Raw files live in a blob store**, not in the database.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Keep files plus a graph database as the store (the prototype's shape, hardened) | no migration of concepts; built-in graph algorithms | the prototype never used the graph database as a store of record, only as a mirror; vector and BM25 search would need further systems; a batch could not commit atomically across files and the database; the measured round trip was an order of magnitude slower than in-process arrays for the one validated query |
| Polyglot: relational database, dedicated vector database, graph database, broker | each engine is the specialist for its part | four systems to operate, back up and keep consistent; every batch becomes a distributed transaction or a reconciliation problem; nothing in the measured requirements needs a specialist yet |
| One PostgreSQL cluster per service | strongest isolation; independent failure | atomic "data plus event" needs an outbox and a relay per service; cross-service reads need replication or APIs for bulk data; much operational cost for isolation that roles and schemas already give |
| One cluster, shared tables without ownership rules | least work now | every service can break every other; no contract to version |

## Rationale

- The requirements list is covered by one engine with two extensions, except whole-graph algorithms, which are better
  run outside any operational store.
- One transactional store removes the hardest class of failure in a pipeline: "the data changed but the message was
  lost" (or the reverse). A batch, its applied marker, the job completion and the event commit together.
- A restore returns the whole system to one moment.
- The usual objection to a shared database is hidden coupling. Here it is replaced by explicit coupling: read
  contracts are named, versioned, tested and enforced by grants. A service that later needs its own cluster can keep
  its contracts and move.
- The existing graph database is not carried forward because nothing validated depends on it.

## Consequences

- PostgreSQL is a single point of failure and of contention. High availability and capacity are the operator's work
  ([11](../infrastructure/11-deployment-operations-ssd.md)).
- The design depends on the maturity of the vector extension, and of a BM25 extension if one is adopted. A Stage 0
  spike must confirm: exact and approximate vector search at the reference corpus's dimensions; the built-in
  full-text search on the reference corpus; behaviour under concurrent writes. The BM25 candidates are compared, and
  their licences judged, only if the Stage 4 retrieval gate asks for an extension (O-3).
- Heavy analytical reads and interactive reads share a cluster; a read replica is the first remedy.
- The proposal's sizing (one node for tens of millions of chunks) is an estimate. It is verified in Stage 5, and the
  decision is revisited if it fails.
- The prototype's Cypher queries are rewritten as SQL; they remain the specification of what the SQL must return.

## Reconsider when

- Measured vector search or write throughput on one node misses what the scale corpus needs: move chunk vectors to a
  dedicated store behind `ingestion`'s existing contracts.
- Interactive traversals deeper than two hops become a requirement and relational expansion misses its measured
  budget: pilot the graph engine or a graph database as a read model.
- Services must be operated by separate teams with separate availability targets: split clusters, keep contracts.

## Status

Accepted by the owner on 2026-12-04. The Stage 0 extension spike is an exit check of Stage 0: if it
fails, this decision is reopened before Stage 1. The licence decision for a BM25 extension is needed only if the
built-in full-text search fails the Stage 4 retrieval gate.

On 2026-12-07 the Stage 4 lexical spike found that the built-in cover-density rank fails the owner's rule at every
configuration, and the owner chose a BM25 score computed in SQL over the built-in index, with no extension (O-3;
PL-42 of the traceability matrix). The licence decision is not needed. Whether BM25 on PostgreSQL's tokens passes
the rule is measured in WP4.4; if it does not, the scorer returns to the owner.
