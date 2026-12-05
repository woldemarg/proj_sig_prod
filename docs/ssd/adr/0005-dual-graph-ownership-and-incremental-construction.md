# ADR 0005: Dual graph ownership and incremental construction

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [04](../services/04-graph-ssd.md) |

## Context

[Existing] The prototype builds the graph by **deterministic replay**: every run feeds all batches through the growth
engine again and rebuilds the entity layer from the complete list of mention forms (lac:
`v3_combined_graph/engine.py`, `replay`; `v4_entity_bridges/graph.py`, `DualGraph.build`), then clears and rewrites
the mirror. Cost grows with the corpus on every run. Inside one batch the engine also computes all centroid pairs
twice: for the assignment threshold (`compute_adaptive_threshold`) and for the concept relation
(`calculate_knn_topology`). The proposal's audit lists the second and not the first.

The engine's result depends on the order of batches and on the order of rows inside a batch, because centroids move
by sequential averaging whose step depends on the member count at that moment.

The brief's decomposition has a component for the knowledge graph but none that owns the latent concept layer.

## Decision

1. **One service, `graph`, owns both layers** and is the only writer of concepts, memberships, concept relations,
   chunk–entity incidence, entity statuses and co-mention.
2. **The graph is built incrementally.** Each sealed batch is applied once, in order, in one transaction with its
   marker. The latent layer applies batches of chunks; the structural layer applies the entity service's link changes.
3. **The growth algorithm is ported, not redesigned.** A parity profile reproduces the prototype exactly; scale
   modes (approximate neighbour search over centroids, a sampled threshold estimate, bounded weight refresh) are
   separate profile settings validated against it.
4. **Epochs.** The service publishes a numbered epoch whenever both layers have applied the same batch; while a corpus
   has no `structural` profile bound (Stage 2), whenever the latent layer has applied it. Downstream
   work names the epoch it used. An epoch is a lower bound on what a reader sees, not a stored snapshot.
5. **Batch boundaries and row order are part of the input**: `ingestion` seals batches by its own thresholds and
   records them; rows carry a deterministic position; a replay uses the recorded batches.
6. **Rebuilding remains possible**: a new growth profile is applied by replaying all batches into a shadow run and
   switching atomically.
7. **Consolidation of concepts** (merge, split) is specified but off until its thresholds are validated.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Keep full replay per batch | exactly the validated behaviour; no incremental logic to get wrong | cost per batch grows with the corpus; the proposal's first phase exists to remove this |
| A separate "latent model" service beside an "entity graph" service | each layer scales alone | readers need both layers at the same batch; two owners would need a distributed agreement on that; the layers already scale alone as worker roles |
| Redesign the growth as an order-independent algorithm (for example periodic global clustering) | no ordering constraint; parallel growth | discards the validated engine and its measured behaviour; stable concept identity across updates, which the engine gives for free, would have to be reconstructed |
| Versioned graph tables (every row stamped with a validity range) for exact snapshots | a reader can ask for the graph "as of epoch E" | multiplies the largest tables and every query's complexity; no consumer needs an exact past state |
| Compute caps and statuses at read time | no status maintenance | every read would aggregate degrees; co-mention depends on statuses and must be materialised anyway |

## Rationale

The dual graph is one consistency boundary: the product's claims (bridges between passages, concepts related to
concepts) are about one set of passages. One owner makes "both layers at batch N" a local fact.

Porting the engine one to one, with a parity gate against the prototype, is the only way to keep the evidence the
prototype produced. Every departure (approximate search, sampling) is then a measured, reversible step instead of a
hidden change.

## Consequences

- The latent stage is serial per corpus. Throughput per corpus is bounded by one worker; this is inherent in the
  algorithm, not in the design.
- Removing a chunk cannot undo its effect on a centroid. Deletions are supported for links and counts; centroid
  drift after many deletions is corrected only by regrowing
  ([04 §7.4](../services/04-graph-ssd.md#74-retirement-of-chunks)).
- Different batch boundaries give a different graph. A change of the seal thresholds affects new batches only;
  recorded batches are never re-cut, so a regrow under a new growth profile replays the same boundaries. This is the
  one setting outside a profile that shapes the graph ([11 §4](../infrastructure/11-deployment-operations-ssd.md#4-configuration)).
- Incidence for singletons and hubs is stored, unlike in the prototype, so that statuses can change with the corpus.
- The exact mode keeps the two all-pairs computations and will stop being usable at some number of concepts; where,
  is to be measured.

## Reconsider when

- Per-corpus serial growth cannot keep up with ingestion at the measured batch duration: consider partitioning a
  corpus, or an order-independent growth, with a new validation campaign.
- A consumer needs to reproduce a past state exactly: introduce versioned rows for the tables it needs.

## Status

Accepted by the owner on 2026-12-04. The scale modes are not validated; each is accepted separately on the retrieval
suite when it is introduced.
