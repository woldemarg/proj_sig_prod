# M1 gate: latent parity on the production core (WP2.4)

> M-run removed `tools/compose/m1.py`, `tools/parity/scale.py` and `fixtures/reference/prototype.json` (PL-103); the history at M-demo's merge (`f95cd48`) keeps them.

Question ([12 §6](../ssd/12-implementation-roadmap.md); plan WP2.4): do documents that enter through the ingestion
boundary grow the prototype's latent layer in PostgreSQL, batch by batch, driven only by jobs and events, and does that
layer match the prototype after each of the reference corpus's eight batches?

## Verdict

**M1 passes its gate, on this workstation and in CI.** Acceptance criteria 1 and 4 of
[04 §10](../ssd/services/04-graph-ssd.md#10-testing-and-acceptance-criteria) hold, and criteria 1 to 3 of
[09 §11](../ssd/infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) hold on the real
graph handlers. The parity workflow's `service` and `stack` jobs passed on the runner with this report's pull request
(run 47574404985):

- **Layer (a), the service path against the engine** (plan decision 6). The reference corpus, imported from the
  text-free fixture, grows through the scheduler, the queue and the graph handlers. After every one of the eight
  batches the tables hold the centroids, memberships and relations that the same engine grows in memory in the same
  process, bit for bit, and the batch's epoch holds its counts.
- **Layer (b), the engine against the reference run.** In the graph image the engine equals the image's reference
  run after every batch (`fixtures/reference/pinned.json`), as it did at Stage 0. A fresh prototype run on the
  prototype's own environment, made for this gate, equals the documented numbers after every batch: 387, 6,400 and
  731 after the eighth. The first divergence between the two environments is the one the Stage 0 spike found (below).
- **The Compose project** grows the reference corpus to eight epochs of cause `batch`, each with the counts of the
  image's reference run after its batch: 387 concepts, 6,400 memberships and 730 relations after the eighth.
- **Resilience.** A three-batch corpus reaches its three epochs with every job `succeeded` while the sealer, the
  scheduler and a graph worker each stop once at a chosen point, simulated in-process: the test raises an
  exception there and reclaims the worker's lease by hand, and no process or container is killed (a
  stopped container releases its job, IM-34). A batch applied twice changes nothing. A dead
  growth stops the later growths of its corpus and nothing else.

No analytics run is part of this gate (PL-16).

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 04 §10.1 latent parity: the counts of a fresh prototype run on the same environment after every batch | layer (a): `tests/test_latent_parity.py` (counts and digests of the three arrays after every batch; the parity workflow's `service` job); layer (b): `tools/parity/parity.py replay` (the workflow's `replay` job, in the image); the stack: `tools/compose/m1.py` (the workflow's `stack` job) |
| 04 §10.4 every epoch satisfies invariant 3 of 01 §15 (an epoch through batch *N* exists only once every bound layer has applied every batch up to *N*) | `tests/test_publish_epoch.py` (WP2.3): a publication through a batch not grown fails with `conflict` and publishes nothing, and a batch grown before the epoch of the batch before it stays out of that epoch; the eight epochs above, each with its own batch's counts |
| 04 §10 end-to-end: eight batches produce eight epochs with `cause = batch` | `tests/test_latent_parity.py`; `tools/compose/m1.py` |
| 09 §11 end-to-end row: a three-batch corpus to its epochs, every job `succeeded`, each process stopped abruptly once | `tests/test_latent_pipeline.py`, first test, each stop simulated in-process: the sealer before its commit; the scheduler in the middle of a pass, before its commit; a graph worker inside its write transaction (its lease reclaimed, the other worker runs the job); batch 3's growth delivered again changes no row and no event; the tables end as the engine's in-memory run |
| 09 §11.1 with the scheduler stopped queued jobs still run; restarted, no trigger is lost | the same test: batches 2 and 3 sealed while the scheduler is stopped; after its stop mid-pass and the worker's, their growths run with the scheduler stopped, and its restart queues both epochs |
| 09 §11.2 the completion events of an ordered job type are in sequence order | the same test: the growths of batches 2 and 3 are queued together while two workers poll, so the claim orders them (a growth claimed before its predecessor fails with `conflict`); `graph.latent.grown.v1` and `graph.epoch.published.v1` in batch order |
| 09 §11.3 a dead ordered job stops later jobs of its key and nothing else | `tests/test_latent_pipeline.py`, second test: batch 2's growth dies (`not_found`), batch 3's stays queued and no worker can claim it, and the publication of batch 1, another key, runs. Across corpora: `tests/test_stub_pipeline.py` (Stage 0) |
| The graph process: profile registration, `/health`, `/ready`, `/metrics` (04 §9, IM-33) | `tests/test_graph_process.py`; the stack's health check |

## Layer (a): the service path against the engine

`tests/test_latent_parity.py` binds the parity profiles to a corpus, imports the fixture with the journal import
(`ig_ingestion.journal`, eight sealed batches), and then, for every batch, runs one scheduler pass, one
`graph.grow_latent` job, one more pass and one `graph.publish_epoch` job. After each growth it reads the active run
back from the tables (`ig_graph.store`, memberships and relations by `run_ordinal`, chunks mapped to fixture rows by
`batch_seq` and `position`) and compares the digest of `tools/parity` with the in-memory replay of the same engine:
counts and SHA-256 of centroids, memberships and relations, as stored, and the concepts' member counts.

| Run | Environment | Result | Time |
|---|---|---|---|
| this workstation | Windows, the locked wheels, OpenBLAS defaults (16 threads) | equal after all 8 batches; eight epochs with the replay's counts | 4 min 48 s, both paths |
| CI (`parity.yml`, `service`) | GitHub-hosted Linux runner, the locked wheels | equal after all 8 batches (run 47574404985); runs on every push and pull request, beside the gate, and nightly | 3 min 20 s, the job |

Layer (a) holds whatever the numeric settings, because both paths run the same engine in one process. Plan decision 6
places it "in the same container"; CI runs it on the runner with the same lock, which compares the same two paths. It
is the check that the persistence is exact: the vector type round-trips float32, the store reloads concepts in engine
order, and the memberships (chunk, concept, activation) and relations are written as the engine computed them. The
membership weights of 04 §7.2 step 9 are not part of the engine's snapshot. The handler computes them with the
prototype's `concept_weights`, copied with the snapshot and its test (`ig_graph.snapshot`), and
`tests/test_grow_latent.py` checks that the weights it refreshes batch by batch equal that function on the whole
snapshot.

## Layer (b) and the first divergence from the prototype

| After batch 8 | Concepts | Memberships | Relations |
|---|---|---|---|
| The prototype's environment (`prototype.json`; the documented baseline) | 387 | 6,400 | 731 |
| A fresh prototype run there, for this gate (`parity.py reference`) | 387 | 6,400 | 731 |
| The graph image (`pinned.json`; one thread, Haswell kernels) | 387 | 6,400 | 730 |

The fresh run equals `prototype.json` after every batch, in counts and in the three digests (batch 1 took 98.6 s). It
was not committed: it is the reference it reproduces. The rest is unchanged since the
[Stage 0 parity spike](stage0-parity-spike.md).

The first divergence is at batch 1, in the dictionary learner's fit at K = 20, on equal input: the prototype's
environment links scipy to its own BLAS, the lock installs PyPI wheels with scipy's OpenBLAS. The copy of the engine
equals the prototype's engine in the prototype's environment after every batch. As criterion 1 reads ("a fresh
prototype run on the same environment"), the stack is compared with the image's reference run; no tolerance is set.

## The Compose project

`docker compose -f deploy/compose/compose.yaml up --wait --build`, then `uv run python tools/compose/m1.py`. The tool
registers the parity profiles through the operations API (the graph service has registered its growth profile at
start-up, so the same content returns its id), binds corpus `reference` to them, imports the fixture with the
ingestion image and waits until the operations API's event list shows eight `graph.epoch.published.v1` events.

On this workstation (Docker on WSL2), the stack started fresh:

| Epoch | Through batch | Concepts | Memberships | Relations | Against `pinned.json` | Growth job, s |
|---:|---:|---:|---:|---:|---|---:|
| 1 | 1 | 102 | 975 | 176 | equal | 93.7 |
| 2 | 2 | 172 | 1,514 | 319 | equal | 8.5 |
| 3 | 3 | 237 | 2,176 | 460 | equal | 7.6 |
| 4 | 4 | 307 | 3,266 | 590 | equal | 7.6 |
| 5 | 5 | 347 | 4,352 | 649 | equal | 3.1 |
| 6 | 6 | 358 | 4,998 | 674 | equal | 0.3 |
| 7 | 7 | 375 | 5,717 | 713 | equal | 0.3 |
| 8 | 8 | 387 | 6,400 | 730 | equal | 0.4 |

A second run on the same stack imported nothing (the import's batches were all sealed) and found the same eight
epochs. The tool also checks that epoch *n* has cause `batch` and covers batch *n*. The parity workflow's `stack` job
runs the same tool on a hosted runner: the same eight epochs, equal to `pinned.json`, with batch 1 in 54.3 s and a
peak of 272 MiB (run 47574404985).

## Measurements

| Quantity | Value | Against |
|---|---|---|
| `graph.grow_latent`, batch 1 (cold start, 382 rows), job start to completion | 93.7 s | 85.3 s in memory (Stage 0); the lease is 240 s |
| batches 2 to 8 | 8.5 s down to 0.3 s, falling with the number of new rows and concepts touched | 7 s to under 0.1 s in memory |
| all eight batches | 121.5 s | 109.1 s in memory |
| the graph process's peak resident memory (`VmHWM`), through batch 8, 387 concepts | 273 MiB | — |

The service adds about 10% to the engine's time: loading the run's state for every batch (PL-15), reading the batch
and writing what it changed. Plan decision 4 sets the lease at twice the first batch, rounded up to the minute:
migration 0017 raises it to 240 s from the 180 s that the batch in memory gave (a margin of 1.9 against the job). The
heartbeat extends a lease at a third of it (09 §4). Durations are per batch, beside the concept count each batch reached. Memory is one point, the process's
peak through the eighth batch; the plan asks for it against the concept count, which needs a sample per batch inside
the process, and at this size would show little: the centroids of 387 concepts take 0.6 MiB. These numbers are the
reference-corpus baseline that Stage 5's measured curves start from (12 Stage 5, on the scale corpus).

## Scale (11 §8)

11 §8 asks Stage 2 to measure `graph.grow_latent` against the number of concepts in `exact` mode, to decide when the
`ann` and `sampled` modes become necessary. Two costs grow. `tools/parity/scale.py` measures both in the graph image
(one BLAS thread), on this workstation, with nothing else running.

**The cold start.** A run's first batch finds no concept: the dictionary sweep fits K from 20 upwards until its elbow,
and the fits are nearly the whole batch. With the reference corpus's first one, two and three batches taken as one
first batch:

| First-batch rows | Fits (K) | Seconds per fit | Total |
|---:|---|---:|---:|
| 382 | 9 (K = 20 to 180) | 7.9–10.4 | 86.3 s |
| 668 | 10 (K = 20 to 200) | 14.8–17.7 | 166.0 s |
| 1,034 | 6 (K = 20 to 120; the elbow stops earlier) | 18.0–22.3 | 119.3 s |

A fit's time grows with the rows, and the number of fits with the orphans' structure. A first batch of several
thousand chunks would take tens of minutes; that is extrapolated, not measured. The lease does not limit it, because
the heartbeat extends the lease.

**Every batch.** The adaptive threshold and the relations each compare every pair of concepts. On random unit
centroids of the reference dimension:

| Concepts | Threshold + relations, per batch |
|---:|---:|
| 1,000 | 0.02 + 0.05 s |
| 4,000 | 0.34 + 0.63 s |
| 16,000 | 6.76 + 10.27 s |

One n × n matrix in float32 takes 64 MB at 4,000 concepts and about 1 GB at 16,000. Concepts only accumulate until
consolidation arrives (Stage 10). The reference corpus ends at 387.

**Decision point.** [Proposed] Stage 5's modes become necessary before a corpus's active run passes 4,000 concepts,
where the all-pairs steps cost about a second a batch and their matrices 64 MB each; at 16,000 they cost 17 s and
about 1 GB each. A first batch above about 1,000 chunks, more than two minutes of cold start, also needs a bounded
sweep. The engine's arithmetic stays as it is (parity): these modes are settings of the growth profile (04 §3.1),
which this worker refuses until Stage 5; the relations' rewrite is marked `ponytail:` in `ig_graph/latent.py` with the
same ceiling.

## What this does not show

- Machines other than this workstation and the hosted runner (Stage 0 spike, "What this does not show").
- The documented 731 relations from the stack. The stack runs the image; 731 belongs to the prototype's environment,
  where the copy reproduces it (Stage 0).
- The structural layer, consolidation, regrowing and any analytics run: Stages 3 to 7.
- Load: one corpus, one graph worker, the reference corpus's size. The worker loads the run's state for every batch
  (PL-15); the cache arrives when load time matters (Stage 5).
- Whether one relation more or less matters downstream.

## Open for the owner

- The stack ends at 730 relations, the image's reference, not the documented 731. The plan's verification row reads it
  that way since Stage 0 (spike report, last section); the work package's issue still names 731.
- No worker checks the migration ledger before it claims a job: the graph, ingestion and coordinator processes gate
  only `/ready` on it. Compose runs the migrations before every service; a check in `ig_common.worker` would cover all
  three where a platform does not.
- Memory against concept count is one point (above).
