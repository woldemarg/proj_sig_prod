# ADR 0003: Orchestration and messaging

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [09](../infrastructure/09-orchestration-messaging-ssd.md), [01 §8](../01-target-architecture.md#8-orchestration-strategy) |

## Context

The brief lists "Workflow Orchestration and Messaging" as a component and asks whether a central orchestrator,
event-driven choreography or a mixture is appropriate, and whether a broker or a workflow engine is justified.

Facts that shape the answer:

- The pipeline is **fixed**: about a dozen job types, connected by one static table of triggers
  ([10 §5.1](../infrastructure/10-contracts-and-data-models.md#51-job-type-catalogue)). No user defines workflows.
- Events are **coarse**: one per document, batch, epoch or run, not one per chunk.
- Three stages must run **in strict order per corpus** (latent growth, resolution, structural build), because the
  latent growth is order-dependent ([Existing] lac: `v3_combined_graph/engine.py`) and the change feed is sequential.
- One step is a **join**: an epoch needs both graph layers at the same batch.
- All producers and consumers already share one database ([ADR 0002](0002-postgresql-single-system-of-record.md)).
- [Existing] The prototype has no orchestration: one command runs everything in sequence. The reference project ADS
  runs its services without a message broker.

## Decision

A **hybrid, kept small**:

1. **Events record facts; jobs carry work.** Services append events; a coordinator turns events into jobs by a
   static trigger table; workers claim jobs. Services never call each other to start work.
2. **The job queue and the event log are tables in PostgreSQL**, written through a few database functions
   (`enqueue_job`, `claim_job`, `heartbeat`, `complete_job`, `fail_job`, `publish_event`).
3. **An event commits in the same transaction as the state change it reports.** No outbox relay, no dual write.
4. **Ordering is a property of the job** (an ordering key and a sequence), enforced when a job is claimed.
5. **The coordinator owns scheduling, progress, retries and reprocessing campaigns, and no domain logic.**
6. **No message broker and no workflow engine.**

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Broker-based choreography: services publish to topics and subscribe to each other | loose coupling; fan-out to unknown consumers; high event volume | needs an outbox per service to stay consistent with the database; per-corpus ordering and the join must be rebuilt in every consumer; progress is visible nowhere in one place; a new system to operate, for a dozen coarse event types among eight known services |
| A workflow engine | durable workflows with timers, retries and visibility out of the box | a second stateful platform; the workflow here is one static graph with two ordering rules; the engine's history would duplicate the ledger the database already needs |
| Pure central orchestration with synchronous calls between services | simplest to follow | stages take minutes to hours; a synchronous chain couples availability end to end and cannot resume after a restart |
| A scheduler that polls state tables with no events | fewest concepts | every consumer must know every producer's tables; no audit trail; no way to add a consumer without a code change in the poller |

## Rationale

The properties a broker or an engine would add (fan-out to unknown subscribers, very high volume, user-defined or
long-lived branching workflows) are not requirements here. The properties the pipeline does need (atomic publication,
strict per-corpus order, a join, visible progress, safe retries, replay) come directly from a transactional store that
is already the system of record. Keeping events as a distinct concept, even inside the database, keeps the option of
moving them to a broker later without changing any producer's logic.

## Consequences

- Workers poll the queue (with a notification as a hint). Latency between stages is a polling interval, which is
  immaterial for batch stages.
- The event log's per-corpus sequence is assigned under a short lock; it bounds event throughput per corpus. With
  coarse events this is far from a limit, and it is the first thing to check if events ever become fine-grained.
- The coordinator is a component to build and test, small but critical: its reconciliation loop is what guarantees
  that a missed trigger cannot lose work.
- External systems cannot subscribe to events directly. If that becomes a requirement, a relay publishes the log to a
  broker; the log remains the source.

## Reconsider when

- Services move to separate database clusters.
- External subscribers are required.
- Workflows become user-defined, need human approval steps, or span systems outside the deployment.
- Event volume makes the append lock measurable in stage latency.

## Status

Accepted by the owner on 2026-12-04.
