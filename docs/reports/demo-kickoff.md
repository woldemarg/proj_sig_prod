# Demo kick-off: live epochs (L1.3, the milestone gate)

Question ([plan](../plans/demo-kickoff.md), L1.3; [12 §2](../ssd/12-implementation-roadmap.md)): on the stack with
models, does a load reach a map after its first epoch, and does the map grow as the load's batches are sealed, with
one pre-warm a load? How long does a load take to its first epoch and to its first map?

## Verdict

**The demo kick-off passes its gate.**

- A load of 60 titles on the stack with models gave 12 batches and 12 epochs, and 9 runs, 7 of them while the load
  still ran. The first map was served 3 min 3 s after the load's job was created; the load ended at 5 min 56 s and
  the last map came at 6 min 28 s. The page showed the map at epoch 6 while the corpus's row in the list still said
  30 of 60 documents.
- Exactly one pre-warm, on the run of the last epoch, once the load had ended: 29 summaries from 31 requests to the
  chat provider. No job failed.
- The first epoch came at 2 min 51 s, held back by the growth engine's cold start: the first batch's every chunk goes
  through the engine's dictionary sweep, 124 s on 369 chunks, where later batches took under 5 s. After it, a sealed
  batch reached its epoch in 14 to 20 s and its map in 23 to 32 s.
- The first-run walk on the stub stack passed: each of its four articles sealed as its own batch, three runs, the
  last on the newest epoch, one pre-warm, and a restart of every container added no job.
- The milestone review found no must or should finding. Its four nits are applied, with one ponytail cut in the
  sealing code; the live run was not repeated.

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| L1.3: several epochs and at least two runs before the load ends; the map on the page before the load ends | [The load, batch by batch](#the-load-batch-by-batch), [The page](#the-page) |
| L1.3: exactly one `description.prewarm` a load | [The load, batch by batch](#the-load-batch-by-batch) |
| L1.3: the time to the first epoch and to the first map | [Timings](#timings) |
| L1.3: the first-run walk passes on the stub stack | [The stub stack](#the-stub-stack) |
| The plan's verification: KO-A and KO-B merged, the contract check green; every PR through the gate and an independent review; the parity workflow green | [The milestone's pull requests](#the-milestones-pull-requests) |

## How it was run

- The tree of `develop` after L1.1, on the gate's host of M-run: one 8 GB GPU, 32 GB of RAM, Docker with Compose on
  Windows 11 with WSL 2.
- The stack with models, `compose.yaml` and `models.yaml`, with an environment file outside the repository that
  names a project and ports of its own and the chat provider's key, so that the gateway runs on
  `gateway.models-chat.json` (since PL-109, `gateway.qwen3-chat.json`). `up --wait --build` took 14 minutes with
  Docker's build cache warm.
- The administrator created corpus `kickoff` without profiles, so that it bound the deployment's defaults: the
  `qwen3` embedding and growth profiles and the summary profile. An operator loaded the first 60 titles of
  `web/demo/titles.txt` (`submissions:load`). `seal.max_chunks` kept its default, 400.
- The numbers are from `pipeline.jobs` and `pipeline.events`, measured from the load job's `created_at`; the requests
  from the gateway's counters. A headless browser took the screenshots of the page.

## Timings

From the creation of the load's job:

| Moment | Time |
|---|---:|
| the first batch sealed | 38 s |
| the first epoch (the epochs of batches 1 to 4) | 2 min 51 s |
| the first run completed, on epoch 4 | 2 min 52 s |
| **the first map: its layout built** | **3 min 3 s** |
| the load's job finished, 60 of 60 documents ready | 5 min 56 s |
| the last map, on epoch 12 | 6 min 28 s |
| the pre-warm finished | 6 min 42 s |

## The load, batch by batch

Times from the load job's creation, to the second; the map column is when the layout of the run on that epoch was built.

| Batch | Documents | Chunks | Sealed | Epoch | Growth | Extraction | Map |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5 | 369 | 0:38 | 2:51 | 124.4 s | 12.4 s | — |
| 2 | 6 | 359 | 1:07 | 2:52 | 3.5 s | 12.4 s | — |
| 3 | 5 | 324 | 1:42 | 2:52 | 0.7 s | 14.4 s | — |
| 4 | 4 | 377 | 2:13 | 2:52 | 3.1 s | 18.4 s | 3:03 |
| 5 | 4 | 348 | 2:46 | 3:01 | 1.0 s | 8.9 s | 3:09 |
| 6 | 4 | 360 | 3:08 | 3:25 | 2.3 s | 11.7 s | 3:35 |
| 7 | 6 | 301 | 3:40 | 3:56 | 2.2 s | 9.9 s | 4:05 |
| 8 | 5 | 291 | 4:03 | 4:17 | 1.4 s | 8.7 s | 4:27 |
| 9 | 7 | 371 | 4:32 | 4:50 | 4.9 s | 13.0 s | 5:01 |
| 10 | 6 | 396 | 5:10 | 5:29 | 2.0 s | 13.2 s | 5:43 |
| 11 | 6 | 366 | 5:50 | 6:08 | 2.1 s | 12.7 s | 6:20 |
| 12 | 2 | 171 | 5:56 | 6:15 | 2.0 s | 8.5 s | 6:28 |

- **Sealing (PL-105).** Every batch was sealed in the transaction that finished one of the load's documents: each
  seal event's cause is an `ingestion.process_document` job. Batches 1 to 11 were sealed when the ready chunks
  reached 400, each with the whole documents that fit; batch 12, the rest, when the load's last document was ready,
  as the load's job finished. The loader's own seal at its end found nothing left.
- **Runs (PL-106).** The first batch's growth took 124 s, and growth applies a corpus's batches in order, so batches
  2 to 4 waited behind it and epochs 1 to 4 came out within two seconds. The first run took epoch 4, and the coalescing
  kept epochs 1 to 3 from runs of their own. From then on every epoch got its run: 9 runs on epochs 4 to 12, 7 of
  them before the load's job finished. The communities of the two levels grew from 47 and 41 to 80 and 74, the
  map's nodes from 339 to 529; the last epoch holds 375 topics.
- **The pre-warm (PL-107).** One `description.prewarm`, on the run of epoch 12: 29 nodes. The runs of epochs 4 to 10
  asked for none, the load's documents still being processed; the run of epoch 11 did not cover batch 12, sealed by
  then.
- **No job failed**: 60 `ingestion.process_document`, 12 of each batch job, 9 runs with their passports and layouts,
  one load and one pre-warm, all succeeded.
- **After the cold start**, a batch took 14 to 20 s from its seal to its epoch, extraction most of it, and 8 to
  14 s more to its map.

## The page

The page was screenshotted four times: the list while the load ran, with the documents by state; the map during the
load, at epoch 6 with lag 0, while the list said the load was running at 30 of 60 documents; the list once the
corpus had settled; and the map at epoch 12. The screenshots show the corpus's text and were handed over outside the
repository.

## The stub stack

`tools/compose/first_run.py` ran on `compose.yaml` and `first_run.yaml` under a project and ports of its own,
passed as variables, with `IG_API_URL` naming the proxy's port. `up --wait --build` took 26 s, and the walk:

- loaded its four titles in 16 s, through the page's path: the empty list, the corpus created without profiles,
  the load, the status followed until the corpus had settled;
- 39 jobs; four batches, one an article, as the override's cap of one chunk makes them; three runs, the last on
  epoch 4; one pre-warm; the map served;
- then restarted every container: the corpus was listed, its map still served, and no job was added.

## Requests

The pre-warm wrote 29 summaries from 31 requests to the chat provider, Claude Haiku; every summary of the corpus is
the pre-warm's. The 153 embedding requests went to the stack's own embeddings server.

## The milestone's pull requests

| Step | Issue | Pull request | State |
|---|---|---|---|
| KO-A, the decisions in the specification (PL-105 to PL-107) | #208 | #213 | merged |
| KO-B, the navigation contract (PL-108) | #209 | #222 | merged |
| L1.2, a run on every epoch; the pre-warm on a settled corpus | #211 | #224 | merged |
| L1.1, automatic sealing in the worker | #210 | #228 | merged |
| L1.3, this gate | #212 | this one | open |

Each passed the repository's gate (`check.py`: lint, types, tests, contracts) and an independent review before it was
opened. CI and the parity workflow were green on each head and on `develop` after each merge.

## The milestone review

An independent, read-only review of the whole milestone found no must or should finding. It ran `pr-review` with
the repository's profile on the milestone's commits, `ponytail-review` on its code and `ponytail-audit` on the modules
the code touched. Its four nits are applied here:

- **R-01.** A document job's finish publishes the seal's event, and so takes the append lock, before `complete_job`
  locks the job's row: the reverse of `fail_job`. A lease that expires during the finish can deadlock with its
  reclaim, and the job ends either way as it would have without the deadlock. `sealing.settle` says so.
- **R-02.** This report's two tables were rounded differently; both now round to the second.
- **R-03.** The plan deferred an index that the end of a load does not need. Its bullet now says why.
- **R-04.** 02 §9 listed the sealing timer's variable without saying that the timer does not run. It says so now,
  and the PL-105 row names 02 §9.

The rest of the review:

- **R-05, a question for the owner.** `AGENTS.md` names this milestone's plan as the current one. Whether the pointer
  moves to the next plan is the owner's call.
- **Ponytail, applied.** `settle`'s two seal loops are one, and three mutants of it are killed.
- **Ponytail, not taken.** `rules.fire_timer` and the run rule's `min_epochs` predate this milestone; the first is for
  the coordinator's timers (Stage 5), and 09 §6.2 keeps the second for a measured threshold. Both are the owner's
  call.
- **The risks it checked held.** It checked the lock order of every transaction that seals and the end of a load. It
  found one pre-warm a load in either order of the two events that ask for it. The specification and the README
  matched the code. 84 targeted tests passed.

## What is left

- **The growth engine's cold start.** A corpus's first batch takes about two minutes on 369 chunks, and that holds
  back the first epoch. The engine's arithmetic does not change. The demonstration's main part adds documents to a
  corpus that is already built, so it never meets the cold start; the second part builds a small corpus from zero,
  and its script allows for it (L6).
- **Time on a larger corpus.** A run's time on 20 to 40 thousand chunks is not measured yet: L0's timing probe, then
  L6.
- **A selection of files** ends where the worker cannot see it, so the page seals its rest (decision 4, L2).
- **Small top-level communities** are faint rings without a label since L4.4 (#229); the analytics profile's
  calibration is still to come.
- **For the owner:** a look by eye at the map while a load runs.
