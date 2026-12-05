# ADR 0007: Data synchronisation between services

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [01 §7.1](../01-target-architecture.md#71-cross-service-consistency), [10](../infrastructure/10-contracts-and-data-models.md) |

## Context

The brief asks how derived data stays consistent with its sources when the graph, the communities or the models
change, and what happens when a service changes its data and fails before telling anyone.

[Existing] The prototype has no synchronisation problem: it recomputes everything on every run. An incremental
system gives that up and must answer, for each derived artefact: *what was it computed from, and is that still
current?*

The derivation chain is long: document → chunks → mentions → entities → structural layer; chunks → latent layer;
both layers → communities → passports → summaries → layout.

## Decision

Five mechanisms, each for one kind of dependency. Nothing else is used.

| Mechanism | What it is | Used for |
|---|---|---|
| **Sealed batch** | an immutable, numbered set of added and retired chunks | the unit every stage applies exactly once |
| **Change feed with a consumer offset** | an ordered list of link changes; the consumer stores how far it has applied | `entity` → `graph` |
| **Epoch** | a number published when both graph layers have applied the same batch | `graph` → everything downstream |
| **Basis stamp** | every derived row records the epoch or run, and the profile, it was computed from | all derived data |
| **Staleness flag and redirect** | derived data is marked stale, not deleted, when its basis moves; a node that was merged or split points to its successors | summaries; concepts, entities, communities |

Supporting rules:

1. **Reads across services go through views, in the same database** ([ADR 0002](0002-postgresql-single-system-of-record.md)).
   No service keeps a copy of another's data, with one exception: the graph keeps chunk–entity incidence that it
   builds from the entity service's feed, because it is the system of record for that incidence.
2. **A state change and its event commit together** ([ADR 0003](0003-orchestration-and-messaging.md)).
3. **Every stage is idempotent** by one of three techniques: a keyed upsert, an applied marker in the same
   transaction, or a consumer offset.
4. **Nothing downstream is deleted before its replacement exists.** Readers see the previous run, the stale summary,
   the previous layout.
5. **Consistency is eventual and visible.** Every response names its basis; the pipeline's lag is a metric.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Synchronous cascade: an update recomputes everything that depends on it before it returns | always consistent | one document would trigger community detection and LLM calls; stages last from seconds to hours |
| Dual writes: a service writes its own data and its consumers' copies | consumers read locally | the classic source of divergence; every writer must know every reader |
| A change-data-capture stream from the database log to consumers | no cooperation needed from the producer | exposes table layouts as a contract; consumers must re-derive meaning (a batch, a merge) from row changes; another moving part |
| Versioned snapshots of all derived data per epoch | exact reproducibility | storage and complexity out of proportion to the need |
| Time-based invalidation (recompute every N hours) | trivial | either wasteful or stale, and never knows which |

## Rationale

Each mechanism matches a dependency of a different grain: chunks arrive in sets (batches); links change one by one
(a feed); "the graph" is too large to version but can be numbered (epochs); descriptions are expensive and tolerant of
age (staleness); identity changes are rare and must not break references (redirects). One uniform mechanism would be
either too heavy for the cheap cases or too weak for the expensive ones.

The failure the brief asks about (data changed, notification lost) cannot occur as stated, because the notification
is in the same transaction. The neighbouring failure (data committed, job not marked complete) is absorbed by
idempotency.

## Consequences

- Every table of derived data carries basis columns; every contract exposes them. This is a discipline to keep.
- Readers can see data of different ages side by side (a new concept without a community yet). The interface must
  show the basis instead of hiding it.
- An epoch is a lower bound, not a snapshot ([ADR 0005](0005-dual-graph-ownership-and-incremental-construction.md)).
- Redirect chains must be resolved by readers; they are kept short by pointing to the final successor.
- The same mechanisms carry reprocessing ([ADR 0011](0011-identifiers-profiles-and-reprocessing.md)).

## Reconsider when

- A consumer outside the database must stay in step: add a relay from the event log; the mechanisms stay.
- Users cannot work with visible lag: tighten the run policy before adding synchronous paths.

## Status

Accepted by the owner on 2026-12-04.
