# Stage 0 queue note (WP0.5)

Question ([09 §12](../ssd/infrastructure/09-orchestration-messaging-ssd.md#12-open-questions-and-decisions), Q-1):
should the functions of 09 §3.1 be a thin layer over an existing PostgreSQL-backed queue library, or be written by hand
on `FOR UPDATE SKIP LOCKED`?

## Verdict

**By hand.** The two libraries compared cover the generic half of the contract (claim with skip-locked rows, leases or
heartbeats, retries, deduplication), and neither covers the half that is specific to this pipeline: claim rules 1 to 3
(one running job per ordering key, order by the caller's sequence, a batch job waits for its preceding batch), the
completion of a job in the caller's transaction together with its events, and the pause of a job type during a
campaign. A layer over either library would rewrite its claim query, which is most of the library. The hand-written
queue and event log are nine short functions around one candidate query, in
[`0004_coordinator_pipeline_functions.sql`](../../deploy/postgres/migrations/0004_coordinator_pipeline_functions.sql).

## Comparison

Both libraries are MIT-licensed, need no extension and keep their queue in tables. Read from their documentation and
source on 2026-12-04.

| Requirement (09 §3.1, §4, §8) | procrastinate 3.12.0 | PGQueuer 2.3.1 |
|---|---|---|
| Serial per key, in the caller's order (rules 1, 2) | a lock string serialises jobs by priority, then creation order; no caller-given sequence | a concurrency limit per entrypoint only; no per-key order |
| A batch job waits for its preceding batch (rule 3) | no | no |
| Enqueue in the caller's transaction | yes (a connection passed to the job manager) | yes |
| Complete with events in the caller's transaction | not documented | not documented |
| Lease and reclaim | heartbeat every 10 s; stalled jobs need a user-written periodic task to retry them | heartbeat timeout of 30 s, then picked up again |
| Exponential back-off with jitter, per job type | fixed, linear and exponential waits; no jitter found | retry executor, 1 s to 5 min doubling, 5 attempts; no jitter found |
| Pause a job type (campaigns, 09 §8 rule 3) | no | no |
| Deduplication returns the existing job | no: a queueing lock raises an error | yes: a deduplication key can return the existing id |

## What the hand-written queue costs

The claim rules are three subqueries over one index on (`ordering_key`, `sequence`, `enqueue_seq`); claims take one
transaction-level advisory lock, so each sees the claims before it. The event append takes a transaction-level advisory
lock per corpus, so `event_seq` has no gaps and commit order is sequence order (09 §5). Both need `READ COMMITTED`,
where each statement's snapshot is newer than the lock, and refuse any other isolation level. The integration tests of 09 §11 run against a real PostgreSQL in CI (`tests/test_pipeline.py`): no
double claim under four workers, one running job per key with ties in enqueue order, lease reclaim, a stale owner
refused, a gapless `event_seq` seen by a concurrent reader, back-off to its cap, and a dead ordered job that stops its
key only.
