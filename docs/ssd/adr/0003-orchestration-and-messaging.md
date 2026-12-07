# ADR 0003: Orchestration and messaging

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [09](../infrastructure/09-orchestration-messaging-ssd.md), [01 §8](../01-target-architecture.md#8-orchestration-strategy), [11 §5.1](../infrastructure/11-deployment-operations-ssd.md#51-postgresql) |

## Context

The brief lists "Workflow Orchestration and Messaging" as a component and asks whether a central orchestrator,
event-driven choreography or a mixture is appropriate, and whether a broker or a workflow engine is justified.

Facts that shape the answer:

- The pipeline is **fixed**: about a dozen job types, connected by one static table of triggers
  ([10 §5.1](../infrastructure/10-contracts-and-data-models.md#51-job-type-catalogue)). No user defines workflows.
- Events are **coarse and thin**: one per document, batch, epoch, run or job failure, not one per chunk; each carries
  identifiers (`batch_seq`, `epoch`, `run_id`), not vectors or text. The heavy data (chunk vectors, mentions,
  chunk–concept links) stay in the owning service's schema, and every consumer reads its delta through the `*_api`
  views and writes its result back to the same database, whatever carries the event
  ([ADR 0002](0002-postgresql-single-system-of-record.md)).
- The work behind an event is **heavy**: one batch takes seconds to minutes (span extraction on a GPU, concept
  growth, community detection, LLM descriptions). Events therefore arrive at units to tens a minute per corpus,
  and the stage that handles one dwarfs its delivery.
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

### The two brokers, by criterion

The choice of transport is decided by event rate, payload size and consistency needs, not by the number of services.
The `pipeline` schema against a queue broker (RabbitMQ) and a log broker (Apache Kafka), for this workload:

| Criterion | PostgreSQL (`pipeline` schema) | RabbitMQ | Apache Kafka |
|---|---|---|---|
| Infrastructure in production | the cluster the system already runs on | a separate broker, its monitoring and a high-availability cluster | a separate cluster (KRaft or ZooKeeper) and a schema registry |
| Atomic "data plus event" | native: one local transaction ([09 §5](../infrastructure/09-orchestration-messaging-ssd.md#5-event-log), [09 §7.2](../infrastructure/09-orchestration-messaging-ssd.md#72-the-failure-the-brief-asks-about)) | an outbox table per service and a relay | an outbox table and a relay, or change-data capture |
| Order per corpus and dead letters | one queue per `ordering_key`; a `dead` job blocks its key and nothing else ([09 §4](../infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle)) | dynamic queues per corpus or a consistent-hash exchange; order across retries is the consumer's work | one partition per corpus; one failed batch blocks the whole partition unless dead-letter topics and re-ordering are built |
| Joins, coalescing, campaigns | trigger predicates in the coordinator and in SQL ([09 §6](../infrastructure/09-orchestration-messaging-ssd.md#6-scheduling), [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) | a state engine built on top of the queues | a stateful stream processor, or an own coordinator with a state store |
| Throughput and latency | hundreds to thousands of job transitions a second; latency is a `NOTIFY` or a poll interval, tens to hundreds of milliseconds | tens of thousands of messages a second; push delivery within milliseconds | millions of messages a second |
| Main bottleneck | contention for the cluster's I/O; MVCC bloat of `pipeline.jobs` when vacuum lags | state lost on restart without quorum queues; replay is not a native operation | operating weight out of proportion to a dozen coarse job types |

## Rationale

Four properties of the workload decide it:

1. **Coarse events, heavy work.** The queue is asked for units to tens of transitions a minute per corpus;
   PostgreSQL sustains thousands a second. A broker's headroom would not be used.
2. **Thin events, thick state.** Every worker must read its delta from, and write its result to, the same
   database whatever carries the event; a broker adds a hop without removing one.
3. **The outbox comes free.** Storing a result, completing the job and appending the event are one ACID transaction
   ([09 §7.2](../infrastructure/09-orchestration-messaging-ssd.md#72-the-failure-the-brief-asks-about)). With an
   external broker the same guarantee needs an outbox table, a relay or change-data capture, and deduplication in
   every consumer. A restore from backup returns data, queue and cursors to one consistent point; two systems cannot
   be restored to one.
4. **The orchestration is not what brokers ship.** Strict order inside one corpus without blocking the others, a join
   of two branches before an epoch, coalescing of analytics triggers, and a campaign that holds one corpus's
   scheduling ([09 §6](../infrastructure/09-orchestration-messaging-ssd.md#6-scheduling),
   [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) are native to neither
   broker; a stateful coordinator with a state store would be written on top of it anyway.

The properties a broker or an engine would add (fan-out to unknown subscribers, very high volume, user-defined or
long-lived branching workflows) are not requirements here. The properties the pipeline does need (atomic publication,
strict per-corpus order, a join, visible progress, safe retries, replay) come directly from a transactional store that
is already the system of record.

**Why the choice does not close the door.** The transport is not written into the services' logic. Workers never
touch the `pipeline` tables, only the functions of
[09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)
(`publish_event`, `claim_job`, `heartbeat`, `complete_job`, `fail_job`), and the event envelopes are fixed in
[`events.schema.json`](../contracts/events.schema.json). A relay, or a broker-backed queue behind the same functions
and schemas, changes no producer and no consumer.

## Consequences

- Workers poll the queue (with a notification as a hint). Latency between stages is a polling interval, which is
  immaterial for batch stages.
- The coordinator is a component to build and test, small but critical: its reconciliation loop is what guarantees
  that a missed trigger cannot lose work.
- External systems cannot subscribe to events directly. If that becomes a requirement, a relay publishes the log to a
  broker; the log remains the source.

Declining a broker moves its load onto PostgreSQL. The costs this creates in production, and the remedy for each:

| Cost | Where it shows | Remedy |
|---|---|---|
| Shared resources | the services are separated by schema and role but share one cluster's CPU, disk I/O, WAL and buffer cache; the bulk writes of `entity.resolve`, or the long `REPEATABLE READ` export of an analytics run ([05 §7.2](../services/05-analytics-ssd.md#72-steps-of-a-run)), can delay `navigation-api` reads | a read replica for `navigation-api` when measured load asks for it ([11 §5.1](../infrastructure/11-deployment-operations-ssd.md#51-postgresql)); a statement timeout bounds the export |
| An update-heavy queue table | a job is updated through `queued` → `running` → a heartbeat at every third of its lease (20 s at the start-up values of [09 §4](../infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle)) → `succeeded`; every update leaves a dead tuple; when `autovacuum` falls behind under peak load, `claim_job` degrades | aggressive `autovacuum` settings and `fillfactor = 70` on `pipeline.jobs`, start-up values to be tuned on measurement; retention of terminal jobs ([09 §12](../infrastructure/09-orchestration-messaging-ssd.md#12-open-questions-and-decisions), Q-2) |
| A serialised append per corpus | `publish_event` holds a transaction-level advisory lock on `corpus_id` until commit, so that `event_seq` is gapless ([09 §5](../infrastructure/09-orchestration-messaging-ssd.md#5-event-log)); a flood of small documents into one corpus queues on it | measured in Stage 1 at about 900 events a second on one corpus against about 4 documents a second from a worker (Q-3); if it ever contends, per-document events aggregate or the lock key becomes finer, and the consumer contract does not change |
| One cluster behind every pool | each process and replica holds its own connection pool against the same cluster | a connection pooler in transaction mode when replicas grow; every lock the design takes is transaction-scoped, so the design is compatible with one ([11 §5.1](../infrastructure/11-deployment-operations-ssd.md#51-postgresql)) |
| Coupling through views | cross-service reads through the `*_api` views are fast and transactional only while every schema lives on one cluster | the contracts are named and versioned; a service that moves keeps them ([ADR 0002](0002-postgresql-single-system-of-record.md)) |

## Reconsider when

- Services move to separate database clusters.
- External subscribers are required.
- Workflows become user-defined, need human approval steps, or span systems outside the deployment.
- Event volume makes the append lock measurable in stage latency.
- Keeping `pipeline.jobs` healthy (vacuum, bloat) stays a measurable operating cost after the settings above.

## Status

Accepted by the owner on 2026-12-04. The decision is unchanged; the broker comparison, the rationale and the costs moved
onto PostgreSQL were consolidated into this record on 2026-12-07.
