# 09. Workflow Orchestration and Messaging Specification

| | |
|---|---|
| **Status** | Proposed |
| **Component** | `coordinator` (schema `pipeline`) |
| **Decision record** | [ADR 0003](../adr/0003-orchestration-and-messaging.md) |
| **Contracts** | [10 §5 Jobs](10-contracts-and-data-models.md#5-job-contract), [10 §6 Events](10-contracts-and-data-models.md#6-event-contract), [`coordinator.openapi.yaml`](../contracts/coordinator.openapi.yaml) |

Orchestration and messaging are specified together because they are one component: a job queue and an event log in
the `pipeline` schema, and one small process that turns events into jobs.

---

## 1. Purpose and scope

**Purpose.** Make the pipeline's stages cooperate without calling each other: schedule work, guarantee that it is
done once in effect, show how far it has got, and recover it when it fails.

**Responsibilities**

- The corpus registry and the profile registry.
- The job queue: enqueue, claim under a lease, heartbeat, complete, fail, retry with back-off, dead-letter, cancel.
- The event log: atomic append, per-corpus order, consumer cursors.
- Scheduling: the trigger table that maps events to jobs, ordering and coalescing rules, timers.
- Reprocessing campaigns.
- The operations API and the progress read contracts.

**Outside its scope**

- Any knowledge of what a stage does. The coordinator never reads a domain table other than
  `ingestion_api.batches_v1`.
- Delivering bulk data. Jobs and events carry references.
- Synchronous request routing (that is the reverse proxy's job).

---

## 2. Context and architectural position

```mermaid
flowchart LR
    subgraph producers["Any service"]
        TX["domain transaction"]
    end
    subgraph pipeline["schema pipeline"]
        EV[("events")]
        JQ[("jobs")]
        CUR[("consumer_cursors")]
    end
    SCHED["coordinator<br/>scheduler loop"]
    WK["worker of any service"]
    OPS(["Operator"])

    TX -->|"publish_event, same transaction"| EV
    EV -->|"read from cursor"| SCHED
    SCHED -->|"enqueue by trigger table"| JQ
    SCHED --> CUR
    JQ -->|"claim_job"| WK
    WK -->|"heartbeat, complete_job + events, fail_job"| JQ
    WK -->|"same transaction as complete_job"| EV
    OPS -->|"ops API"| SCHED
```

Upstream: every service (as event producer). Downstream: every service (as job consumer). The coordinator has no
synchronous dependency other than the database.

If the coordinator process is down, workers keep claiming and completing jobs that are already queued and events keep
being appended; only the creation of new jobs waits. When it restarts it continues from its positions (the corpus cursor, or an open campaign's `event_position`).

---

## 3. Interfaces

### 3.1 Database functions (used by every service)

All functions are in schema `pipeline`. A service role may execute the functions the Caller column below gives it (every
service registers its default profiles, and every one but `agent` runs workers) and has no other privilege on the schema
(IM-18). They run with the rights of the coordinator's migration role, and no other role may execute them.

- **Errors.** An envelope, job or error object the functions cannot act on raises `invalid_parameter_value`; a malformed
  value (such as an invalid uuid) or a broken table constraint (such as an unknown corpus) raises PostgreSQL's own
  error. The functions check what they act on; the full contract is checked by the worker library when it is given a
  validator (section 5). A call by a worker that does not hold the job's lease raises `object_not_in_prerequisite_state`.
- **Leases.** A `lease_seconds` of null means the job type's configured lease (section 9).
- **Isolation.** `publish_event` (and so `complete_job` and `fail_job`) and `claim_job` take a lock, then read under a
  snapshot that must be newer than the lock, so they run only in `READ COMMITTED` transactions; in any other isolation
  level they raise `invalid_transaction_state`. Claims run one at a time, each seeing the claims committed before it, so
  rule 1 below cannot miss a job another claim has just started; workers therefore claim outside long transactions.

| Function | Caller | Effect | Idempotency |
|---|---|---|---|
| `publish_event(event jsonb)` | any service, inside its own transaction | validates the envelope, takes the per-corpus append lock, assigns `event_seq`, inserts the row | unique `event_id`: a repeated call is a no-op |
| `lock_events(corpus_id text)` | `coordinator` (a request that must exclude seals) | takes the per-corpus append lock of `publish_event` until the transaction ends | — |
| `enqueue_job(job jsonb)` | `coordinator` | inserts a job in `queued` | unique `idempotency_key`: a repeated call returns the existing `job_id` |
| `enqueue_document_job(job jsonb)` | `ingestion` (the API on registration, the worker in `ingestion.copy_documents`) | `enqueue_job` for a job of type `ingestion.process_document`; any other type raises `insufficient_privilege` (IM-34) | as `enqueue_job` |
| `enqueue_load_job(job jsonb)` | `ingestion` (the API on `submissions:load`) | [Proposed, PL-99] `enqueue_job` for a job of type `ingestion.load_articles`; any other type raises `insufficient_privilege` | as `enqueue_job` |
| `claim_job(job_types text[], worker_id text, lease_seconds int)` | workers | returns one claimable job and marks it `running`, or returns nothing | row lock with skip-locked semantics |
| `heartbeat(job_id uuid, worker_id text, lease_seconds int)` | workers | extends the lease; returns false if the lease is no longer the caller's | — |
| `complete_job(job_id uuid, worker_id text, result jsonb, events jsonb[])` | workers | marks `succeeded`, stores `result`, clears the error of an earlier attempt, appends the events, all in the caller's transaction | lease owner check; deterministic event ids |
| `fail_job(job_id uuid, worker_id text, error jsonb)` | workers | records the error, which needs `code`, `message` and `retryable` and takes the job's `correlation_id` when it carries none or null (IM-19); decides `queued` with back-off or `dead` | lease owner check |
| `release_job(job_id uuid, worker_id text)` | workers, at shutdown (section 4), and with a job that meets its route or the service's own API away (02 §7.2, §7.7) | `running` → `queued`, available now, with the attempt the claim counted given back; returns false if the lease is no longer the caller's | lease owner check |
| `reclaim_expired_leases()` | `coordinator` (scheduler loop) | fails every `running` job whose lease has expired as its owner would, with `error.code = lease_lost` (retryable); returns how many | a reclaimed job is no longer `running` |
| `retry_job(job_id uuid)` | `coordinator` (operations API) | `dead` → `queued`, attempt counter reset; so is a `cancelled` job without an `ordering_key` or a `campaign_id`, whose key refuses a new job (IM-27) | any other job is returned unchanged |
| `retry_document_job(job_id uuid)` | `ingestion-api` (document retry) | `retry_job` for a job of type `ingestion.process_document`; returns null for any other (IM-34) | as `retry_job` |
| `cancel_job(job_id uuid)` | `coordinator` (operations API) | `queued`, `running` or `dead` → `cancelled` for a job without an `ordering_key` | any other job is returned unchanged |
| `cancel_document_job(job_id uuid)` | `ingestion-api` (document deletion) | `cancel_job` for a job of type `ingestion.process_document`; returns null for any other (PL-35) | as `cancel_job` |
| `cancel_campaign(campaign_id uuid)` | `coordinator` (operations API) | waits for the corpus's scheduler lock and locks the campaign's jobs; then, in a separate statement, refuses if the campaign has an event (the API answers `conflict`), and otherwise sets its unfinished jobs and the campaign `cancelled` (section 8; PL-20) | a cancelled or completed campaign is returned unchanged (the API answers `conflict` for a completed one); null for an unknown one |
| `register_profile(kind text, name text, config jsonb)` | `coordinator` (operations API); services at start-up for their default profile sets only (`profiles.json`; [Proposed, PL-97] and `live.json` where a service has one); [Proposed, PL-165] `agent`, which runs no job, may execute this function alone | inserts the profile if its hash is new; returns `profile_id` | content-addressed |

A job is **claimable** when `status = queued`, `available_at <= now()`, and, if it has an `ordering_key`:

1. no other job with the same key is `running`;
2. no job with the same key and a lower `sequence`, or an equal `sequence` and a lower `enqueue_seq`, is in a state
   other than `succeeded` or `cancelled`. Equal sequences occur because a timer job takes the key's highest sequence
   (section 6.1); `enqueue_seq` (section 9) breaks the tie in enqueue order; and
3. for a batch-scoped job, a job of the preceding batch exists on the key (the first batch excepted). Rule 2 only sees
   jobs that exist; `entity.resolve` jobs are created when extraction finishes, which happens out of order, so
   without rule 3 the resolver could take batch *n + 1* before batch *n* has a job. Rule 1 covers the same late
   creation for a job that is already running with a higher sequence.

`complete_job` and the worker's own data changes MAY be in one transaction while all schemas live in one cluster; this
makes the stage's effect and its completion atomic. Workers MUST NOT rely on it for correctness: the idempotency rule
of section 7.1 holds regardless.

### 3.2 Operations API (HTTP, behind the proxy, role `operator` unless marked `admin`)

| Method and path | Purpose |
|---|---|
| `POST /v1/profiles` | (`admin`) register a profile; body `{kind, name, config}`; returns `profile_id`. [Proposed, PL-138] A `summary` profile whose `prompt.version` is none of 1, 2 and 3, or is 3 while its `language` lacks a `tag`, a `name` or a `script`, names a `script` that begins no letter's Unicode name, or its `context` gives `part_selection` or `missing_parts` a value they do not have ([06 §3.2](../services/06-description-reconciliation-ssd.md#32-summary-profile)), is `invalid_request`; no other kind's configuration is read here |
| `PUT /v1/corpora/{corpus_id}` | (`admin`) create a corpus or change its bound profiles; body: `{title, profiles: {kind: profile_id}}`; the changes it refuses are in section 6. [Proposed, PL-98] `profiles` may be left out: a corpus the request creates then binds the deployment's default profiles (below), and a corpus that exists keeps its bindings. [Proposed, PL-118] `invalid_request` for a `chunking` profile whose `chunk_size` exceeds the `max_chunk_chars` of the `extractor` profile bound with it, naming both profiles and both numbers (`details`: `chunking`, `chunk_size`, `extractor`, `max_chunk_chars`); an extractor profile without the field is not checked, nor a pair the corpus already binds, and the default profiles are held to it as well. [Proposed, PL-134] `entity_types`, only for a corpus the request creates and without `profiles`: the default extractor profile under the corpus's own labels ([03 §3.1](../services/03-entity-ssd.md#31-extractor-profile)), registered as `custom` and bound in its place in the same transaction; `conflict` for a corpus that exists |
| `PUT /v1/aliases/{alias}` | (`admin`) point a corpus alias at a corpus (section 8, `rebuild_corpus`); `conflict` if the name is a `corpus_id`, and `PUT /v1/corpora/{corpus_id}` refuses a name that is an alias ([10 §2](10-contracts-and-data-models.md#2-core-identifiers)) |
| `GET /v1/corpora`, `GET /v1/corpora/{corpus_id}` | corpus registry with progress summary: last sealed batch, last epoch, last run, read from the payloads of the corpus's newest `ingestion.batch.sealed.v1`, `graph.epoch.published.v1` and `analytics.run.completed.v1`. [Proposed, PL-98] Role `reader`: access is by corpus for every reader in this version (C-1), so the list tells a reader nothing the status endpoint would not, and the page lists the corpora with a reader's token |
| `GET /v1/corpora/{corpus_id}/progress` | per batch and stage: job state, attempts, durations |
| `GET /v1/jobs?corpus_id=&job_type=&status=&cursor=&limit=` | list jobs |
| `GET /v1/jobs/{job_id}` | one job with its error and events |
| `POST /v1/jobs/{job_id}:retry` | `dead` → `queued` (attempt counter reset); the remedy for a dead job of an epoch or a run (section 6.1; PL-51) |
| `POST /v1/jobs/{job_id}:cancel` | `queued`, `running` or `dead` → `cancelled`; `conflict` for an ordered job and for a batch's job, such as an extraction, since a later stage waits for it and a serial stage must not skip a batch (section 4; PL-49) |
| `POST /v1/corpora/{corpus_id}/campaigns` | start a reprocessing campaign (section 8); body `{kind, to_profile}`; `conflict` unless the corpus is quiet and the campaign's kind can run on it |
| `GET /v1/corpora/{corpus_id}/campaigns/{campaign_id}` | campaign progress |
| `POST /v1/corpora/{corpus_id}/campaigns/{campaign_id}:cancel` | cancel a campaign before its switch (section 8); `conflict` after it |
| `POST /v1/corpora/{corpus_id}/analytics:run` | request an analytics run on the newest epoch regardless of policy, through the same coalescing; returns the key's job for that epoch; `conflict`, naming the job, when a job of the key is `dead`, and when `analytics` is unbound, the corpus has no epoch or a campaign is open (section 6.2; PL-51, PL-66) |
| `GET /v1/corpora/{corpus_id}/events?after_seq=&limit=` | read the event log |
| `GET /v1/corpora/{corpus_id}/events:stream` | server-sent events from a cursor, for progress displays (from Stage 10; PL-59) |

All `POST` endpoints accept `Idempotency-Key`. Errors follow [10 §7](10-contracts-and-data-models.md#7-error-model).
Machine-readable: [`coordinator.openapi.yaml`](../contracts/coordinator.openapi.yaml).

[Proposed, PL-98] **A deployment's default profiles.** `IG_COORDINATOR_DEFAULT_PROFILES` lists one `kind=name` pair
per kind a corpus binds, comma-separated. The coordinator refuses to start when it lacks a kind a corpus is processed
under (`chunking`, `embedding`, `extractor`, `resolution`, `structural`, `growth`, `analytics`, `passport`,
`layout`); `summary` may be absent, and a corpus then has passports and no summaries, and so may `agent` ([Proposed,
PL-165]), and a corpus then has no agent until an operator binds one, and `windows` ([Proposed, PL-202]), and a corpus
is then searched by its passages' vectors alone ([02 §3.3](../services/02-ingestion-ssd.md#33-windows-profile)). These
three may be bound, changed and unbound on a sealed corpus. A `PUT` without `profiles` that
creates a corpus binds, for each pair, the profile of that kind and name registered last; when one is not registered
yet (a service registers its sets at its start, the entity process only once its model has loaded) it answers
`conflict`, naming the kind, and binds nothing. On a corpus that exists the request leaves the bindings as they are,
so a repeated request is harmless. The Compose project's base file names the stub stack's set, the model override
the live one with the embedding profile of the embedder `IG_EMBEDDER` names (`qwen3` unless set; PL-109, PL-132)
and its growth profile for corpora of several languages, `<embedder>-multilingual`, with the `multilingual` analytics
profile (PL-121),
the extractor `IG_EXTRACTOR` names (`multilingual` unless set; PL-117) with the chunking profile of the same name, whose
chunks it reads whole (PL-118), and, only when `IG_CHAT_PROVIDER` names a chat provider, `summary=default` and
[Proposed, PL-188] `agent=` the profile `IG_AGENT_PROFILE` names
([11 §2.1](11-deployment-operations-ssd.md#21-reference-packaging)). A request with `profiles` behaves as before: the
profiles it names are all the corpus binds, so one that changes a kind sends the others too: of those left out, only the
kinds that the corpus's history has fixed are refused, and the rest are unbound without a word.

### 3.3 Read contracts

`pipeline_api.corpora_v1`, `profiles_v1`, `corpus_profiles_v1`, `jobs_v1`, `events_v1`, `batch_progress_v1`
([10 §8](10-contracts-and-data-models.md#8-read-contracts)).

---

## 4. Job lifecycle

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue_job
    queued --> running: claim_job
    running --> succeeded: complete_job
    running --> failed: fail_job or lease expired
    failed --> queued: retryable and attempts left (available_at = now + back-off)
    failed --> dead: not retryable or attempts exhausted
    dead --> queued: operator retry
    dead --> cancelled: operator, campaign or document cancel
    queued --> cancelled: operator, campaign or document cancel
    running --> cancelled: operator, campaign or document cancel (worker stops at next heartbeat)
    cancelled --> queued: document retry (a job without an ordering key or a campaign)
    succeeded --> [*]
    cancelled --> [*]
```

| Aspect | Rule |
|---|---|
| Lease | set by `claim_job`; the worker heartbeats at one third of the lease length; a worker whose heartbeat returns false stops and discards uncommitted work |
| Lease expiry | the scheduler loop calls `reclaim_expired_leases()`, which fails expired `running` jobs with `error.code = lease_lost` (retryable) |
| Shutdown | a worker told to stop claims no further job and calls `release_job` for the one it runs: the job is `queued` again at once with its attempt unspent, and its handler's later completion or failure is refused. A crash leaves the job to its lease ([11 §9](11-deployment-operations-ssd.md#9-operations)) |
| `failed` | the moment of the retry decision inside `fail_job`; the job leaves it in the same statement, to `queued` or `dead`, so no job is stored as `failed` |
| Back-off | exponential with jitter from a base delay to a cap; base, cap and `max_attempts` are configured per job type |
| Non-retryable errors | `retryable = false` goes straight to `dead` |
| Dead jobs | emit `pipeline.job.dead.v1`; stay until an operator retries or cancels them |
| Ordered jobs | a `dead` job blocks later jobs with the same `ordering_key`. This is deliberate: a serial stage must not skip a batch silently. |
| Cancellation of ordered jobs | the API rejects a plain cancel of an ordered job with `conflict`; a campaign's jobs are cancelled together, by cancelling the campaign before its switch (section 8) |
| Item-level failures | a job that processes many items records failed items in its service's failure table and still succeeds, reporting `items_failed`; if the ratio exceeds the profile's limit, the job fails |
| Long jobs | a job either commits its work in portions, heartbeating between them, and is resumable from its own committed state; or it computes outside any write transaction while a heartbeat runs beside it, then applies its whole result and completes in one transaction that first re-checks its marker under a row lock |

Lease lengths, back-off parameters and attempt limits are deployment configuration, chosen per job type from measured
job durations ([11 §8](11-deployment-operations-ssd.md#8-capacity-and-benchmarks)). [Proposed] Until measurements
exist, `dev` and `ci` use: lease 60 s, heartbeat every 20 s, 3 attempts, back-off from 5 s doubling to 5 min. These
are start-up values, not performance claims; heartbeats, not the lease length, keep long jobs alive.

---

## 5. Event log

| Property | Requirement |
|---|---|
| Atomic append | `publish_event` runs in the producer's transaction: no event exists without the state change it reports. A job that commits its work in portions appends its completion event when it completes, so its partial state can be visible before the event; consumers act on the event, never earlier. |
| Order | `event_seq` is assigned under a transaction-level advisory lock keyed by `corpus_id`, held until commit. Commit order therefore equals sequence order within a corpus, and a reader that has seen sequence *n* will never later discover a lower one. |
| Consumers | each consumer (the scheduler; the event stream endpoint) stores its position in `pipeline.consumer_cursors` (`consumer`, `corpus_id`, `event_seq`). No other service consumes events: `navigation` derives its HTTP cache validators from the basis it reads ([07 §6.1](../services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy)). |
| Notification | after commit a `NOTIFY` on a per-corpus channel wakes consumers; consumers also poll on a timer, so a lost notification only delays them |
| Delivery | at-least-once: a consumer advances its cursor after handling an event |
| Validation | `publish_event` checks the envelope in every environment; the worker library validates the claimed job and every event it emits against the contract files when it is given a validator, which tests and CI give it (images carry no contract files); CI validates every event produced in tests |
| Retention | open (C-3); not only an audit decision: the joins of section 6.1 read older events of a corpus |

The append lock serialises the tail of every event-producing transaction of a corpus. Events are coarse (one per
document, batch, epoch, run or job failure), so the lock is held briefly and rarely. If per-document events ever
contend, `ingestion.document.*` events move to a per-document aggregate or the lock key becomes finer; the consumer
contract does not change.

---

## 6. Scheduling

The scheduler loop, per corpus:

1. Read the corpus's unread events, in order, by one of the two reads below.
2. For each event, look up the **trigger table** ([01 §8](../01-target-architecture.md#8-orchestration-strategy)) and
   call `enqueue_job` for each rule, or raise the key's queued job for a coalesced rule (section 6.1). The idempotency
   key makes a repeated pass harmless.
3. Advance the read's position in the same transaction as the enqueues.
4. Reclaim expired leases.
5. Fire due timers (from Stage 5, whose merging `resolution` profiles bring the first timed job type,
   `entity.consolidate`; IM-21, PL-27).

Steps 1 to 3 of a corpus are one transaction, under a per-corpus advisory lock that another replica skips. Commit
order equals sequence order (section 5), so a position never passes an event whose jobs are not enqueued. There is
no separate reconcile: a scheduler stopped at any point resumes from its positions and reads the same events again,
and evaluating an event again gives the same jobs, whose idempotency keys repeat. A pass that fails rolls back; its
corpus is retried at the next poll, and the other corpora go on. This makes the trigger table declarative: the
ledger converges to it even if the scheduler crashed between reading an event and enqueuing its jobs.

**Two reads.** Each event is consumed by exactly one of two reads (PL-19):

| Corpus state | The pass reads | Position it advances |
|---|---|---|
| a campaign is open (`status = running`, section 8) | the rows with `campaign_id` = that campaign and `event_seq` above the campaign's `event_position` | the campaign's `event_position`; the corpus cursor does not move |
| no campaign is open | the rows above the corpus cursor, skipping every row that carries a campaign: that campaign's read has consumed it | the corpus cursor |

An event appended during a campaign that is not the campaign's own (a seal, a document's events) therefore stays above
the frozen cursor: it is neither lost nor evaluated early, and its jobs are created after the campaign, under the
binding then in force: the pass that closes the campaign goes on to read above the corpus cursor (PL-39). The cursor is the only source of a corpus's jobs outside document processing (there is no
reconcile pass, and no timer fires before Stage 5), so the campaign's hold on its corpus is complete, across a
scheduler restart too. A job source added later MUST honour it.

**Unbound stages.** A rule enqueues a job only if the corpus has a bound profile of the job type's profile kind ([10
§5.1](10-contracts-and-data-models.md#51-job-type-catalogue)). A stage without a bound profile creates no jobs: in Stage
2 there is no extraction, resolution or structural build. The per-batch kinds `extractor`, `resolution`, `structural`
and `growth` are bound before the first batch is sealed, and which of them a corpus binds is then fixed: `PUT
/v1/corpora/{corpus_id}` refuses with `conflict` to bind one that was unbound, because the earlier batches would lack
the stage, and to unbind one that was bound, because it could never be bound again. Such a corpus is rebuilt
(`rebuild_corpus`, section 8; IM-16, IM-22). From the same point no bound per-batch profile is changed in place either:
the earlier batches were processed under it, and the change is a campaign (`reextract`, `reresolve`, `restructure` or
`regrow`, section 8), which rebinds the corpus at its switch; the request refuses it with `conflict` (IM-34, PL-20). The
request waits for the corpus's scheduler lock, so it reads the binding after any rebinding in progress and cannot undo
it (PL-39). A bound `chunking` or `embedding` profile is never changed or unbound in place, before or after the first
batch: that change is a new corpus (section 8), and the request refuses it with `conflict` (IM-24). The kinds of the
coalesced job types are bindable from the stages that run those jobs: `analytics` from Stage 6 and `passport` from Stage
7 (IM-17, PL-51). From Stage 7 every kind is bindable (PL-73). [Proposed, PL-51, PL-66] Once a corpus has a job of
`analytics.detect_communities`, in any state, the request refuses with `conflict` to change its `analytics` profile, and
once it has a job of `description.refresh_concepts`, to change its `passport` profile, as it refuses the per-batch kinds
after a sealed batch: a job runs under the profile it was enqueued with, and the run or the passports it makes would fix
a profile the corpus no longer binds. A kind that the request's `profiles` omits counts as a change, since an omitted
kind is unbound; [Proposed, PL-98] a request without `profiles` changes no binding of an existing corpus (section 3.2).
Those kinds change by a campaign (section 8): `passport` by `repassport`, `analytics` by `reanalyse`, which is Stage 5's
and not built, so that a corpus takes the calibrated analytics profile only as a new corpus today. `summary` and
`layout` change freely: a summary of another profile than the bound one reads as stale, and the next layout is built
under the new one.

### 6.1 Trigger rules

| Rule kind | Meaning | Example |
|---|---|---|
| direct | one event, one job | `entity.batch.extracted.v1` → `entity.resolve` |
| fan-out | one event, several jobs | `ingestion.batch.sealed.v1` → `entity.extract`, `graph.grow_latent` |
| join | several events, one job; the rule fires when its last input is seen. The inputs match on a key (the same `batch_seq`) or on a bound (an epoch at or beyond another) | `graph.latent.grown.v1` and `graph.structural.built.v1` with the same `batch_seq` → `graph.publish_epoch`; `analytics.run.completed.v1` and a concept `description.passports.updated.v1` at or beyond the run's epoch → `description.refresh_communities` |
| coalesced | a newer trigger raises the key's queued job to its epoch instead of adding a job (the raise, below); a trigger at or below the key's highest sequence over all its jobs, in any state, changes nothing (PL-51) | `graph.epoch.published.v1` → `analytics.detect_communities` |
| conditional | the rule has a predicate over the corpus's configuration or state | `description.prewarm` only if a `summary` profile is bound and the corpus is settled (below); analytics only if the run policy is met |
| timer | a schedule per corpus, held in `pipeline.timers`; skipped while the job's ordering key has queued or running work; the job takes the key's highest sequence. [Proposed] Timers fire from Stage 5 (PL-27) | `entity.consolidate`, `graph.consolidate_concepts` |

[Proposed] A job that a rule derives from an event of a campaign carries the same campaign, up to the campaign's
closing event (section 8, rules 3 and 4; PL-22, PL-136).

[Proposed, PL-51] **The raise of a coalesced job** is one `UPDATE` in the scheduler's transaction (section 6). It
rewrites the key's queued job of highest sequence with the newer trigger's scope, input, sequence, profile,
idempotency key, causation, correlation and trace context, `WHERE job_id = … AND status = 'queued'`. If no row is
updated, the job was claimed meanwhile, and the trigger is enqueued instead. The idempotency key written is the one
`enqueue_job` gives the trigger, so the same trigger enqueued afterwards returns the raised job. A raise adds no job.
A key may still hold two queued jobs after a retryable failure (the failed job queued again beside a newer one);
claim rule 2 of section 3.1 orders them. A running job is never raised: both coalesced handlers work through the
newest epoch they can see, and a trigger above the running job's sequence enqueues the next job.

[Proposed, PL-51] A dead job of an epoch or a run is retried (`POST /v1/jobs/{job_id}:retry`), not cancelled. An
epoch's job then works through the newest epoch, so one retry covers everything published since. Cancelling stays
refused for an ordered job (section 3.2; PL-49): a cancelled job keeps its key and its sequence, and its epoch could
never be asked for again.

[Proposed, PL-107] **The pre-warm waits for a settled corpus.** With a run on every epoch (section 6.2), a
pre-warm after every run's community passports would pay for every intermediate map. `description.prewarm` is asked
for a run only when the corpus is settled: the epoch the run is based on has a `through_batch_seq` at or beyond the
corpus's newest sealed batch, and no job of `ingestion.process_document` or `ingestion.load_articles` of the corpus
is `queued` or `running`. The epoch's bound is read from its `graph.epoch.published.v1`, a campaign's closing epoch
included, though the rules' other lookups leave a campaign's events out; an epoch whose event is not found is not
settled. The newest sealed batch is read from the newest `ingestion.batch.sealed.v1` event and the jobs from
`pipeline.jobs`: all are in this schema, and the rules gain that one read of the jobs. Two events ask:
`description.passports.updated.v1` with `scope = communities`, for its run, and `ingestion.load.completed.v1`, for
the newest run whose community passports are in the log. A load's end and its last run's passports may come in either
order, and whichever comes second finds the corpus settled; the job's idempotency key, which names the run (10 §5),
keeps a second request for the same run to one job. Documents registered without a load (the page's files) are
pre-warmed by the passports of the run that follows their last seal; a selection whose uploads pause for longer than
its documents' processing, an epoch and a run is pre-warmed at the pause as well. A corpus whose last change asks for
neither, such as a submission whose last document failed after the last seal, is pre-warmed at its next run, and a
reader's request generates a summary meanwhile ([06 §7.4](../services/06-description-reconciliation-ssd.md#74-pre-warming-descriptionprewarm)).
The layout does not wait: it follows every run's community passports.

### 6.2 Analytics run policy

A new run is requested when any of the following holds: no succeeded run exists; the number of epochs since the basis
of the last run reaches `analytics.min_epochs_between_runs`; the share of concepts changed since that basis (from
`graph.epoch.published.v1.changed_concepts`) reaches `analytics.changed_fraction`; an operator asks. Both thresholds
are configuration, set from measured run time. [Proposed] Until run time is measured on Stage 5's scale corpus,
`analytics.min_epochs_between_runs = 1`: a run follows every epoch, coalesced (section 6.1). While that holds,
`analytics.changed_fraction` is not evaluated, since every epoch already asks for a run (PL-51).

[Proposed, PL-106] **A run on every epoch.** PL-100's wait for the newest sealed batch is lifted. With automatic
sealing ([02 §7.3](../services/02-ingestion-ssd.md#73-sealing)) a load's batches are sealed while its documents are
processed, and the wait would hold the map back until the load's last batch. Every epoch asks for a run, and the
coalescing of section 6.1 keeps one run running and one queued, raised to the newest epoch: the first run follows
the first epoch, and the map may skip epochs. A layer job that died stops the epochs, as before, and with them the
runs, until an operator retries it.

[Proposed, PL-51] **An operator's run.** `POST /v1/corpora/{corpus_id}/analytics:run` takes the scheduler's hold on
the corpus (the per-corpus lock of section 6), asks for a run on the newest epoch through the same coalescing, and
returns the key's job for that epoch: the job it enqueued or raised, or the one that was already there. It answers
`conflict`, naming the job, when any job of the key is `dead`, since a dead earlier job blocks the key (claim rule 2
of section 3.1); and `conflict` when `analytics` is unbound, the corpus has no epoch, or a campaign is open, since
no normal job is created beside a campaign (section 8, rule 2; PL-66). The newest epoch is the highest epoch
number in the log. The dead check locks the key's running and dead jobs, so a job that fails meanwhile is seen.
Its use is a corpus that binds `analytics` after its first epochs.

### 6.3 Concurrency limits

Per job type, `pipeline.job_type_config` holds a maximum number of `running` jobs per corpus and per deployment (for
example to match the number of GPUs). `claim_job` enforces the limits from Stage 5, with the first deployment that
runs more extractors than GPUs; until then the columns exist and are not read (IM-21, PL-27).

---

## 7. Reliability

### 7.1 Idempotency

Every job handler MUST satisfy: *running the job twice, in full or after any partial run, leaves the same state as
running it once.* Two techniques cover all stages.

| Technique | Used by | How |
|---|---|---|
| **Keyed upsert** | `ingestion.process_document`, `entity.extract`, passports, summaries, layouts | rows are inserted on their natural key with `ON CONFLICT DO NOTHING` or `DO UPDATE`; a repeated job finds the rows |
| **Applied marker** | `graph.grow_latent`, `graph.consolidate_concepts`, `graph.build_structural`, `entity.resolve`, `entity.consolidate` | the stage's whole effect and its marker commit in one transaction: the growth run's applied `batch_seq` ([04 §7.8](../services/04-graph-ssd.md#78-idempotency-and-recovery)), or a row holding the job's `idempotency_key` ([03 §7.5](../services/03-entity-ssd.md#75-idempotency-retry-recovery); for the structural build, `graph.structural_log`, PL-24); a repeated job sees the marker and only completes. The key carries the profile and the campaign, so a campaign's replay is never taken for a repeat. |

### 7.2 The failure the brief asks about

*A service modifies its own data and fails before notifying downstream.* There are two cases.

1. The worker completes the job in the same transaction as its data change: the failure cannot occur; either both
   commit or neither.
2. The worker committed its data in earlier transactions and then died: the job is still `running`; the lease expires;
   the job is repeated; by section 7.1 the repeat changes nothing and completes; `complete_job` appends the completion
   event, whose id is deterministic, so even a duplicated completion produces one event.

In both cases downstream is notified exactly once in effect. This is the transactional-outbox pattern with the shared
event log as the outbox. A separate outbox table per service and a relay process are not needed while all schemas
share one cluster; they become necessary, with unchanged event schemas, if a service moves to its own database
([ADR 0003](../adr/0003-orchestration-and-messaging.md)).

An inbox table is not needed: the only consumer that acts on events, the scheduler, is idempotent through job
idempotency keys.

### 7.3 Duplicate and out-of-order events

| Situation | Handling |
|---|---|
| The same event handled twice | `enqueue_job` returns the existing job |
| A trigger arrives for a batch whose predecessor has not finished | the job is enqueued and is not claimable until its predecessor succeeds |
| Join input arrives in either order | the rule fires when the second input is seen; the first is found by lookup in the event log |

### 7.4 Recovery and replay

| Need | Procedure |
|---|---|
| Resume after a crash of any process | nothing: leases expire, the scheduler resumes from its positions (section 6) |
| Re-run a dead job | operator retry |
| Re-derive missing jobs | none go missing: a pass enqueues an event's jobs with the position that consumed it (section 6) |
| Replay events to a new consumer | create a cursor at 0; the consumer reads the retained log |
| Restore the database | all schemas return to one point in time; jobs that were `running` at that point are reclaimed |

### 7.5 Checkpoints

| Stage | Checkpoint |
|---|---|
| ingestion of a document | the document version's `stage` |
| extraction | the mention rows already present for the batch's texts |
| resolution | the resolved-batch marker and `change_seq` |
| latent growth | the applied-batch marker |
| structural build | the `graph.structural_log` row under the job's idempotency key |
| analytics | none within a run (a run is all-or-nothing; the previous run stays current) |
| passports, pre-warming | the rows already present for the basis |

---

## 8. Reprocessing campaigns

A campaign is a set of jobs with a common `campaign_id`, created by an `operator`, that recomputes existing data under a
new profile of one kind (`to_profile`, replacing `from_profile`). After its first sealed batch a corpus changes a
per-batch profile only by a campaign (section 6); the campaign brings the old data up to the new profile and binds it.

| What changed | Campaign | Scope of recomputation | Model cost | Result |
|---|---|---|---|---|
| A document's content | none: registering the new content is the normal flow | the document's chunks | embedding and extraction of changed texts | [01 §9.3](../01-target-architecture.md#93-alternative-flow-incremental-update-of-a-changed-document) |
| `chunking` profile | `rebuild_corpus` | everything | embedding and extraction of every new text | a new `corpus_id`, built beside the old one: the campaign creates the corpus with the new profiles and enqueues `ingestion.copy_documents`, which registers the current version of every document of the old corpus from its stored source file; the operator switches the corpus alias (`PUT /v1/aliases/{alias}`) once the new corpus has an epoch and a run |
| `embedding` profile | `rebuild_corpus` | vectors, the latent layer, communities, descriptions | embedding of every chunk | as above; mentions are reused by `text_hash` if the chunking profile is unchanged |
| `extractor` profile | `reextract` (Stage 5) | mentions, entities, the structural and name layers | extraction of every distinct text | in place: `entity.extract` jobs per batch under the new profile, then `reresolve` |
| `resolution` profile | `reresolve` | entities, forms, link changes, the structural and name layers | none | in place: one `entity.resolve` job of scope `corpus` and cause `reresolve` replays every resolved batch in `batch_seq` order into temporary copies of `forms` and `links`, keeping entity identity by canonical key, and at its commit applies the net change to the live tables and the feed ([03 §7.4](../services/03-entity-ssd.md#74-consolidation-entityconsolidate)); `graph.build_structural` applies the changes; one closing epoch with `cause = reresolve` publishes them (also for `reextract`) |
| `structural` profile | `restructure` | entity statuses, `CO_MENTIONED` | none | in place, set-based: one `graph.build_structural` job with `cause = threshold_sweep` under the new profile, on the stage's normal ordering key with the key's highest sequence ([04 §7.3](../services/04-graph-ssd.md#73-structural-build)); one epoch with the same cause |
| `growth` profile | `regrow` | the latent layer, then communities and descriptions | none (stored vectors) | a shadow `growth_run`, created by the first replay job, which first removes a run that a cancelled `regrow` left `building`: one `graph.grow_latent` job per batch that the active run has applied, on the ordering key `graph.grow_latent\|<corpus_id>\|<campaign_id>`, replays the batches in order into rows of the new run, adding only the chunks still current at the active run's marker, without an event or a pending change; the job of the last batch (`switch = true`) switches the active run, writes `created` pending changes for the new run's concepts and emits `graph.latent.grown.v1` with `cause = rebuild`; one epoch with that cause ([04 §7.7](../services/04-graph-ssd.md#77-regrowing)) |
| `analytics` profile | `reanalyse` (Stage 5) | communities, lineage, layouts, staleness | none | a new run on the latest epoch |
| `passport` profile | `repassport` | passports | none | in place: one `description.refresh_concepts` job of scope `corpus` under the new profile, on the stage's normal ordering key with the key's highest sequence, which is the newest epoch, writes the passport of every active concept again; then, when the corpus has a run, one `description.refresh_communities` job for the newest run writes its communities' ([06 §7.2](../services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts), PL-136). No epoch, no layout; the summaries stay as they are |
| `summary` profile (prompt or model route) | none by default | summaries | LLM, lazily | summaries of another profile than the bound one are read as `stale` (no job runs); regeneration happens on demand and by pre-warming |

Rules (PL-19 to PL-22):

1. A campaign never deletes the data it replaces before the replacement is complete.
2. **A campaign runs on a quiet corpus and holds its scheduling.** Creation is one coordinator transaction under the
   corpus's scheduler lock and its event lock (`lock_events`). It first schedules the corpus's unread events
   (section 6), then refuses with `conflict` unless the corpus has no unfinished job (`queued`, `running` or `dead`)
   outside document processing and no open campaign; the campaign's kind is bound and its stage has applied a batch,
   or for a `repassport` has refreshed the concepts' passports (before that `PUT` changes the binding, and the
   campaign would have no job to switch on); and, except for a `repassport`, the corpus binds a `growth` profile,
   since such a campaign ends with an epoch, a job of that kind, whose row names a growth run, and for a `reresolve` a
   `structural` profile, whose closing build leads to that epoch. It inserts the campaign with `status = running` and
   its jobs, which carry `campaign_id` and `to_profile`. A partial unique index allows one open campaign per corpus. While it is open, the scheduler reads
   only the campaign's events and the corpus cursor is frozen (section 6): no normal job is created beside a
   campaign, and none is paused, superseded or re-profiled. `paused_job_types` (section 9) is therefore not used.
   A campaign delays every stage of its corpus, not only its own; a per-stage pause arrives if a long campaign must
   not delay the other branch.
3. **Jobs.** Campaign jobs use the same job types as normal work; `campaign_id` is part of their idempotency key.
   The jobs of each kind are those of the table above: a `regrow` has one replay job per applied batch on its own
   ordering key and switches on the last; a `reresolve` is one job of scope `corpus`, its own switch, whose ordering
   key carries the campaign (`entity.resolve|<corpus_id>|<campaign_id>`), since a batch scope would wait for a
   predecessor that the key never has (claim rule 3); a `restructure` and a `repassport` are one job on the normal
   key. A replay job
   emits no event and writes no pending change, also when it is run again: only a switch job does. What follows an
   event without a batch has scope `corpus`: the build after a `reresolve`, and an epoch of any cause but `batch`,
   which takes its key's highest sequence and a null `through_batch_seq` that its handler resolves from the markers
   (PL-21).
4. **Events.** Only a completed job stamps its campaign on its events. Every job that the scheduler derives from a
   campaign event carries the same `campaign_id`, except those derived from the campaign's epoch event, which are
   normal work. The first event of a campaign is its switch event (`graph.latent.grown.v1` with cause `rebuild`,
   `graph.structural.built.v1` with cause `threshold_sweep`, `entity.batch.resolved.v1` with cause `reresolve`,
   `description.passports.updated.v1` of scope `concepts`).
   When the campaign's read meets it, it binds `to_profile` to the corpus before it evaluates the event, so the
   rules find `to_profile` bound. The switch event leads through the trigger table to one epoch of its cause, a job
   of the campaign (for `reresolve` through the closing build); events of campaign jobs take no part in the batch
   join for epochs, and the campaign's completion event starts no epoch (PL-22). The epoch's event is the campaign's
   last, its closing event.
   A `repassport` publishes no epoch: the graph does not change. Its switch event leads through the trigger table to
   the refresh of the newest run's communities, a job of the campaign, and that job's event is the closing one; where
   there is no run, the switch event is the closing one too. The closing event of a `repassport` starts no job (PL-136):
   what follows community passports is a layout, which does not read them, and a pre-warm, which would call the model
   in a campaign that recomputes without it. The next run's community passports ask for both as usual.
5. **The point of no return is the switch job's commit** (PL-20). Before it, an operator may cancel the campaign:
   `pipeline.cancel_campaign` (section 3.1) waits for the scheduler lock, locks the campaign's jobs, then refuses if
   the campaign has an event, and otherwise cancels its unfinished jobs and sets the campaign `cancelled`, binding
   nothing. The scheduler lock orders a cancel against a creation's checks; the job locks order it against the
   switch job's commit. The lock and the check are separate statements, so that the check sees what the lock waited
   for. A
   switch job that is running at that moment cannot commit: it completes in the transaction of its writes, and
   `complete_job` refuses a job that is no longer `running`, which rolls the switch back. The event of a dead job
   (`pipeline.job.dead.v1`) belongs to no campaign, so a campaign whose replay died can still be cancelled. After the
   switch a campaign can only complete; its remaining jobs can be retried. A campaign's jobs are created while the
   corpus still binds `from_profile`: their worker checks the job's profile against the registry and its own
   stage's state (the run being built; a threshold sweep, which replaces the layer's profile, against the registry
   only, PL-40), never against the corpus's binding. Between the switch job's commit and the
   rebinding nothing else is scheduled and a cancel is refused, so no state mixes the two profiles, except in a
   `repassport`: it writes the served passports in place, a node at a time, the concepts by its first job and the
   communities by its second, so readers see passports of both profiles until it closes. Each passport names its own
   profile. The run that a
   cancelled `regrow` was building is removed by the first job of the next `regrow`; a cancelled `repassport` leaves
   the passports its job had written under `to_profile`, which the next concept refresh, under the profile still
   bound, writes again; no other kind leaves anything behind.
6. A campaign is `completed` when all its jobs are `succeeded` and its events are read: the read that meets its closing
   event sets `status = completed` and appends `pipeline.campaign.completed.v1` (with `jobs_dead = 0`) in the same
   transaction. A `dead` job keeps it open until the job is retried or, before the switch, the campaign is cancelled.
   When the campaign is `completed` or `cancelled`, the corpus cursor moves again, and a batch sealed during the
   campaign gets its jobs under the binding then in force: `to_profile` after completion, `from_profile` after a
   cancel.
7. `rebuild_corpus` needs storage for both corpora at once. This is the price of not migrating chunk identity in place.
   Documents registered or changed on the old corpus after `ingestion.copy_documents` has started may not be carried over; the
   operator stops registration on the old corpus for the campaign. [Open] Whether the campaign should enforce that.

Stages 3 and 4 build `reresolve`, `restructure` and `regrow`. Re-keying or merging entities in a `reresolve` (a
resolution profile that does not key as `exact` does), `reextract`, `rebuild_corpus` and `reanalyse` are Stage 5's and
not built ([12 §3](../12-implementation-roadmap.md#where-stage-5-stands-on-2026-12-24)): until `reanalyse` is, a bound
`analytics` profile does not change once it has been used (section 6; PL-51). `repassport` is built with the passport's
entity profile, which existing corpora reach by it (PL-135, PL-136).

`regrow` reproduces the prototype's only mode of operation, a deterministic replay (lac:
`v3_combined_graph/engine.py`, `replay`), as an explicit maintenance operation.

---

## 9. Data model

| Table | Key | Main columns |
|---|---|---|
| `pipeline.corpora` | `corpus_id` | `title`, `created_at`, `status` (`active`, `removed`) |
| `pipeline.corpus_aliases` | `alias` | `corpus_id`, `switched_at`, `switched_by`; exposed as the `aliases` column of `pipeline_api.corpora_v1` |
| `pipeline.profiles` | `profile_id` | `kind`, `name`, `config` (jsonb), `created_at`, `registered_by` |
| `pipeline.corpus_profiles` | (`corpus_id`, `kind`) | `profile_id`, `bound_at` |
| `pipeline.jobs` | `job_id`; unique `idempotency_key` | the fields of [10 §5](10-contracts-and-data-models.md#5-job-contract); `enqueue_seq` (identity column, the claim tie-break of section 3.1); indexes on (`status`, `available_at`), (`ordering_key`, `sequence`, `enqueue_seq`), (`corpus_id`, `job_type`) |
| `pipeline.job_type_config` | `job_type` | `max_attempts`, back-off base and cap, lease length, the two concurrency limits of section 6.3 (enforced from the first job type that needs them) |
| `pipeline.events` | (`corpus_id`, `event_seq`); unique `event_id` | the envelope of [10 §6.1](10-contracts-and-data-models.md#61-envelope); internal columns, not in `events_v1`: `job_id` and `campaign_id` of the producing job (null for an event no job emitted); an index on (`corpus_id`, `event_type`, `subject`); the joins of section 6.1 read, by its corpus and type, the newest event outside campaigns whose payload holds given fields (`batch_seq` and `cause`, or `scope`) |
| `pipeline.consumer_cursors` | (`consumer`, `corpus_id`) | `event_seq`, `updated_at` |
| `pipeline.campaigns` | `campaign_id`; a partial unique index on `corpus_id` where `status = running` | `corpus_id`, `kind`, `from_profile`, `to_profile`, `status` (`running`, `completed`, `cancelled`), `event_position` (the campaign's read, section 6; starts at 0), `created_by`, counters; `paused_job_types` stays unused: a campaign holds its corpus's scheduling instead of pausing job types (rule 2 of section 8) |
| `pipeline.timers` | (`corpus_id`, `job_type`) | `schedule`, `last_fired_at` |
| `pipeline.audit` | `audit_id` | operator, action, target, time, `correlation_id` |
| `pipeline.idempotency_keys` | `key` | `fingerprint` (SHA-256 of the request), `response`, `created_at`: the `Idempotency-Key` records of the operations API ([10 §9](10-contracts-and-data-models.md#9-http-api-conventions)) |

`pipeline_api.batch_progress_v1` joins `ingestion_api.batches_v1` with `pipeline.jobs` on scope and returns, per batch
and stage: `job_id`, `status`, `attempt`, `profile_id`, `started_at`, `finished_at`.

Data lifecycle: jobs in a terminal state and events below every cursor are subject to the retention setting, which must keep the events the joins of
section 6.1 still read, except
that retention keeps the highest-sequence `succeeded` job of each (`ordering_key`, scope kind), which claim rule 3 of section
3.1 needs; profiles and corpus rows are never deleted. A removed corpus keeps its row with `status = removed`
([11 §9](11-deployment-operations-ssd.md#9-operations)).

---

## 10. Deployment and configuration

| Aspect | Requirement |
|---|---|
| Runtime | one stateless process, the operations API on its main thread and the scheduler loop on a daemon thread, which ends with the process (a pass stopped part-way rolls back); two or more replicas are allowed: the scheduler loop takes a per-corpus advisory lock so that one replica schedules a corpus at a time |
| Configuration | the trigger table (shipped with the release); timer schedules are rows of `pipeline.timers`, seeded at deployment; per job type, rows of `pipeline.job_type_config` seeded at deployment: `max_attempts`, back-off base and cap, lease length, concurrency limits; `analytics.min_epochs_between_runs`, `analytics.changed_fraction`; event retention; the process reads `IG_DATABASE_URL` (role `coordinator`), `IG_COORDINATOR_HTTP_HOST`, `IG_COORDINATOR_HTTP_PORT` and `IG_COORDINATOR_POLL_SECONDS` (the scheduler's poll interval); [Proposed, PL-98] `IG_COORDINATOR_DEFAULT_PROFILES` (a new corpus's profiles, section 3.2) |
| Secrets | the database credential of role `coordinator` |
| Health | `GET /health` (process alive); `GET /ready` (database reachable, and its migration ledger at the last migration this release reads or beyond) |
| Metrics | queue depth and oldest queued age by job type; running jobs; job duration; attempts; dead jobs; scheduler lag (newest `event_seq` minus cursor); pipeline lag (newest sealed `batch_seq` minus newest epoch's `through_batch_seq`, both from event payloads). [Proposed] Gauges read from the database at each scrape. By job type: `pipeline_jobs_queued`, `pipeline_oldest_queued_seconds` (since the oldest queued job became available), `pipeline_jobs_running`, `pipeline_jobs_dead`, and `pipeline_jobs_succeeded` with the totals `pipeline_succeeded_job_seconds` and `pipeline_succeeded_job_attempts`. By corpus: `pipeline_scheduler_lag_events`, `pipeline_lag_batches`. Every replica reports the same values, so a dashboard takes `max` across replicas, never `sum`; the totals are read as gauges, not counters |

---

## 11. Testing and acceptance criteria

| Level | What is tested |
|---|---|
| Unit | claimability predicate; back-off schedule; trigger rule evaluation, including both kinds of join and coalesce; a coalesced trigger at or below the key's newest job enqueues nothing |
| Integration (real PostgreSQL) | two workers never claim the same job; two jobs on one ordering key never run at once, and equal sequences run in enqueue order; an expired lease is reclaimed; `complete_job` by a stale owner is refused; `event_seq` is gapless under concurrent publishers; a reader never sees a lower sequence appear later; a batch sealed during a campaign, before or after its switch, gets its jobs only after the campaign ends, and the campaign ends with exactly one epoch, a `repassport` with none; a cancel that commits while the switch job runs rolls that job back, and a cancel after the switch job's commit is refused |
| Contract | every job and event produced in tests validates against the schema files |
| Failure injection | stop a worker abruptly after its data commit and before completion: the stage's output is unchanged after the retry and exactly one completion event exists; stop the scheduler between reading an event and enqueuing: the next pass creates the job |
| End-to-end | a three-batch corpus runs to an epoch (from Stage 2) and, from Stage 6, to a succeeded run on its last epoch, with every job `succeeded`: epochs published together are covered by one coalesced run, so no run per epoch is asked for (PL-53). Stopping each process abruptly once during the run still ends in the same final state, compared on the graph's counts, one succeeded run on the last epoch, every active concept in one level-1 community, every job `succeeded` and, from Stage 7, a passport per active node; not on the number of runs or of communities, which depend on timing (PL-53) |

Acceptance criteria:

1. With the scheduler stopped, queued jobs are still processed; with it restarted, no trigger is lost.
2. For an ordered job type, the completion events of one corpus are in `sequence` order.
3. A dead ordered job stops later jobs of its key and nothing else; during a campaign a dead job of the campaign
   holds the corpus's scheduling (section 8, rules 2 and 6).
4. The progress contract shows, for any chunk, which stages its batch has completed.
5. A `reresolve` campaign on the reference corpus ends with the same structural counts as before it.

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| Q-1 | **Queue implementation.** The contract of section 3.1 can be implemented by hand on `FOR UPDATE SKIP LOCKED` or on an existing PostgreSQL-backed queue library. Decision: by hand. Neither library compared orders jobs by a key and a caller's sequence, documents completion inside the caller's transaction, or pauses a job type ([Stage 0 queue note](../../reports/stage0-queue-note.md)). | Decided in Stage 0 |
| Q-2 | **Event retention** (C-3). | Open |
| Q-3 | **Per-document events.** At very large submissions the per-corpus append lock is taken once per document. Measure in Stage 1; if it contends, aggregate. | Measured in Stage 1 ([report](../../reports/stage1-ingestion.md)): about 900 events a second on one corpus against about 4 documents a second from a worker; per-document events stay |
| Q-4 | **Skipping a poisoned batch in an ordered stage.** Not offered initially. If operations need it, it must be a stage-specific operation that leaves an explicit gap marker. | Deferred |
| R-1 | Risk: the coordinator becomes a place for domain logic. Mitigation: it may only read `ingestion_api.batches_v1` and its own schema; trigger predicates use event payloads. | — |
| R-2 | Risk: a campaign holds its corpus's scheduling for its duration (section 8, rule 2): documents are still processed and batches sealed, but no stage runs on them until the campaign ends. Mitigation: readers keep what they read until the switch (`regrow` builds in a shadow run, `reresolve` in temporary copies; a `repassport` writes the passports in place, rule 5); campaigns are scheduled by an operator; a per-stage pause arrives if a long campaign must not delay the other branch. | — |
