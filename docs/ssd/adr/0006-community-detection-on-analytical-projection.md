# ADR 0006: Community detection on an analytical projection

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [05](../services/05-analytics-ssd.md) |

## Context

The brief asks whether graph analytics should run on the operational graph, on an analytical projection or on
exported data, and how results should be versioned and kept in step with a changing graph.

[Existing] The prototype stores no communities. It runs a community algorithm on two small graphs only to report
modularity as a health marker (lac: `v4_entity_bridges/health.py`).

[Intended] The proposal (§4) argues for detecting communities on a **supergraph of concepts**, not on chunks and not
on entities alone: clustering in the embedding space ignores the entity layer; the raw entity graph leaves most chunks
out (it cites the prototype's measurement that 73% of chunks hold no bridging anchor); the full three-part graph is far
larger (its estimate at 10 million chunks: 12.1 million nodes and 80 million edges, against about 100,000 nodes and
2.5 million edges for the supergraph). It proposes a Leiden-family method in a worker outside the database, warm-started from the previous
partition, with Jaccard matching to keep community identifiers stable.

## Decision

1. **Communities are detected on the attractor supergraph**: nodes are concepts; an edge combines the latent relation
   and the entities two concepts share, with the weight formula of the proposal.
2. **The computation runs in a dedicated worker on an in-memory projection**, loaded from the graph's read contracts
   in one consistent read. The chunk-level joins are aggregated in the database before export.
3. **Results are versioned by run.** A run names the epoch and the profile it used. Readers follow a pointer to the
   current run; the previous run stays current until the new one is completely written.
4. **Identity across runs comes from lineage matching.** A community that continues keeps its identifier; merges,
   splits, births and deaths are recorded as events.
5. **Runs are scheduled by policy and coalesced**, not after every batch.
6. **Analytics never writes to the graph.** Results that would influence graph construction are published as
   analytics data instead.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Run the algorithm inside the operational database | no export; one system | PostgreSQL has no such algorithm (the proposal's own comparison says so); an in-database implementation would hold locks and memory in the system of record |
| Adopt a graph database with a built-in analytics library | community detection out of the box | reintroduces a second store to keep consistent, for one periodic job; the projection is small enough to load in seconds by the proposal's estimate |
| Detect on the chunk-level graph | finest resolution | size; sensitivity to single chunks; most chunks have no entity links |
| Cluster concept centroids in the embedding space only | simple; no graph needed | ignores the entity layer, the system's most selective signal |
| Recompute from scratch each time, with fresh identifiers | simplest; no lineage | every description and bookmark is invalidated on every run; the proposal's on-demand description model depends on stable identifiers |
| A dynamic (incremental) algorithm from the start | fastest updates | more complex, fewer mature implementations; justified only if measured full runs are too slow |

## Rationale

A whole-graph computation has a resource profile unlike every other stage: it needs the graph in memory for a short
time and nothing in between. Isolating it protects the operational store and the interactive path. Working on
concepts, not chunks, keeps the projection small and gives every chunk a place on the map through its concepts.

Versioning by run with a single pointer makes the switch atomic and failure harmless. Lineage is what turns
"communities of this run" into "communities" that can carry a description over time.

## Consequences

- The supergraph's two weights, the resolutions and the lineage thresholds have no validated values; a calibration
  study is a prerequisite of Stage 6.
- Between runs the communities lag the graph. New concepts appear on the map only after the next run; the lag is
  bounded by the run policy and visible in the basis of every response.
- A regrow of the latent layer breaks lineage: concept identifiers are new, so all communities are new.
- The proposal's "local selectivity" rule cannot feed back into the structural build; if adopted it becomes an
  analytics output ([05 §12](../services/05-analytics-ssd.md#12-open-questions-and-decisions), A-4).
- The library must offer connected communities, a resolution parameter, warm start and deterministic seeding together;
  this is to be verified before one is chosen.

## Reconsider when

- A full warm-started run is measured to be too slow for the run policy: adopt a dynamic algorithm.
- The projection no longer fits the worker's memory: sparsify, or partition by connected component.

## Status

Accepted by the owner on 2026-12-04. The library check remains a prerequisite of Stage 6.

The library check (WP6.1) passed one candidate, `leidenalg` on `igraph`, under GPL-3.0-or-later. The owner accepted
that licence for the analytics service on 2026-12-08 (A-3, PL-72).
