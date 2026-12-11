# M-run: clone to map (R5.3, the milestone gate)

Question ([plan](../plans/mrun-clone-to-map.md), Stage R5; [12 §2](../ssd/12-implementation-roadmap.md)): does a
person who clones the repository reach a served map with summaries by the README's commands alone (the model files,
the stack with the real models, the page, the demonstration's 150 titles processed by the stack's own models)? Does
the load survive a restart in its middle, does a restart after it start nothing, and does the offer come back once
the volumes are removed?

## Verdict

**M-run passes its gate.**

- A fresh clone in an empty directory reached a served map with summaries by the README's commands. The model files
  took 3 minutes, the first `up --wait --build` 21, and the demonstration 26 from its button to the served map,
  a restart of the whole stack in its middle included. No title was skipped.
- The load gave one run, one layout and one pre-warm: 31 summaries from 32 requests.
- The stack stopped in the middle of the load, at 52 of 150 documents, took the same load job up again with its try
  unspent; every document was registered and processed once. The restart after the load started nothing: 292 jobs
  before it and after, one of them a load. With the volumes removed, the page offers the demonstration again.
- No model request leaves the model services: the embeddings server is on an internal network only, both model
  processes run with the hub's offline variables, and their logs hold no request to the hub.
- The README's section 5 ran as written on a second corpus, and the stub stack of its section 3.6 started and offered
  the demonstration. What the run and the reviews found wrong in the README is fixed.
- The milestone review found no must-fix; its one should-fix, a restart that could spend a load's attempt, is fixed
  here, and the repository's gate (`check.py`) passed again on the fixes; the live run was not repeated.
- The gate used 82 Claude Haiku requests of the milestone's 300.

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| R5.3: both scenarios of the start page, with screenshots | [The start page](#the-start-page): an empty database offers the demonstration; the list shows the load while it runs and the served map after it; after `down -v` the offer is back |
| R5.3: no model request leaves the model services (their network, their variables, their logs) | [Offline](#offline) |
| R5.3: one run, one layout and one pre-warm for the load | [The demonstration](#the-demonstration) |
| R5.3: the load resumed after a restart in its middle, and no load started by the one after it | [Two restarts](#two-restarts) |
| R5.2: every command of the README run as written; every path it names exists | [How it was run](#how-it-was-run), [Section 5 on a second corpus](#section-5-on-a-second-corpus), [The stub stack](#the-stub-stack); the paths were checked in R5.2 |

## How it was run

- A clone of the branch that carries the README under test, in an empty directory, on the gate's host: one 8 GB GPU
  (driver 610), 32 GB of RAM, Docker 29 with Compose 5.8 on Windows 11 with WSL 2.
- The README's commands only, in its order: 3.3 (both forms; the second found the files present and kept them), 3.4,
  3.5, section 4, the two restarts with 3.5's `down` and `up`, section 5 on a second corpus, 3.6, and last `down -v`
  and `up`.
- Where the run departs from the README:
  - The environment file names a project and ports of its own, as 3.4 offers: the host holds images of a project
    `insightgraph` that are not the gate's.
  - 3.6's command, as the gate first ran it, read no environment file, so the stub stack got its project and ports
    by variables on its command line. Cursor's review of #202 found the same; 3.6 now passes the file, and the
    fixed command ran again ([The stub stack](#the-stub-stack)).
  - The user agent, in the environment file and in the loader's `--user-agent`, is the gate's name without a
    contact; the README asks a user for a contact.
  - The key's line was copied into the environment file from one outside the clone.
  - A headless browser drove the page, signed in with the tokens the README names, and took the screenshots.

## Timings

| Step | Time |
|---|---:|
| `git clone` | 7 s |
| the model files with `uv` (3.3), 2 GB | 3 min 6 s |
| the model files with Docker only, the files present | 21 s |
| the first `up --wait --build` (3.5): every image, the model image among them, and `model-init` | 20 min 40 s |
| **the demonstration, from the button to the served map** | **25 min 54 s** |
| the load job: fetching, splitting and embedding the 150 articles, the restart's 2 min 50 s included | 17 min 2 s |
| then extraction and growth of the 27 batches, to the last epoch | 7 min 32 s |
| then the run, the passports, the layout and the pre-warm | 1 min 20 s |
| the restart in the middle: `down`, then `up --wait --build` | 19 s, 2 min 31 s |
| the restart after the load: `down`, then `up --wait --build` | 19 s, 2 min 3 s |
| the command-line loader, 40 titles (5.3) | 3 min 57 s |
| the stub stack's `up --wait --build` (3.6), the images built | 48 s |
| `down -v`, then `up --wait --build`, the images built and `model-init` filling a new volume | 13 s, 2 min 57 s |

Without the restart, the demonstration takes about 23 minutes on this host. Most of it is the embedding model on the
fetched articles, and then the extractor: the load seals its batches together at its end, so extraction waits for the
last document (decision 12; automatic sealing is Stage 5's, see [What is left](#what-is-left)).

## The start page

The page was walked as the README says, and screenshotted at each step: the sign-in, the empty list with the offer
(signed in as `dev-admin`), the list right after the button and again after the restart in the middle, the served
list, the map, a node's details with its summary, a search and a chunk. After `down -v` and `up` the list is empty and
the offer is back. The screenshots show the corpus's text and were handed over outside the repository.

## The demonstration

| | |
|---|---:|
| titles, documents, skipped titles | 150, 150, 0 |
| batches, sealed together at the load's end | 27 |
| chunks extracted | 9,518 |
| concepts, memberships at epoch 27 | 517, 25,338 |
| communities, level 1 and level 2 | 72, 67 |
| runs, layouts, pre-warms | 1, 1, 1 |
| the pre-warm | 31 summaries in 17.4 s, 32 requests |
| jobs, every one succeeded, none tried twice | 292 |

- **One run, one layout, one pre-warm.** The 27 epochs asked for one run, on the newest sealed batch (decision 13).
- **The map's top level** has 67 circles. The 11 with a title hold 25,223 of the 25,338 memberships (99.5 %). The
  other 56 hold six memberships or fewer each, below the pre-warm's `min_size` of 10 (R5.1), and show their terms
  until a reader asks for their summary.
- **Search and a walk through the API,** as a reader: from the largest top-level community down to its largest
  concept, its details with the summary, a representative chunk with its entities and concepts; `hybrid`, `lexical`
  and `bridge` search, 10 results each, in 0.58, 0.10 and 0.44 s.

## Two restarts

- **In the middle of the load.** With 52 of the 150 documents ready, the README's `down`. The load job went back to
  the queue with its try unspent (attempt 1 of 3), and after `up` the worker took it at once and fetched only the
  titles without a document. At the end the corpus holds 150 documents under 150 keys, from one submission, and no
  job of the corpus was tried twice.
- **After the load.** `down` and `up`: the corpus is in the list with its map served, and the corpus has 292 jobs
  before and after, one of them a load.
- **The volumes removed.** `down -v` and `up`: the list is empty and the page offers the demonstration again.

## Offline

- The embeddings server is attached only to the network `models`, which Compose makes internal: it has no route out.
  The extractor stays on the database's network, as the plan decided (decision 4); for it, the proof is its
  variables and its log.
- Both run with `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, the hub's cache on the read-only volume, and `HOME`
  and `HF_HOME` on a temporary file system.
- Their logs since their last start hold no request to the hub. The one line that names it is the library's warning
  that an argument of its local snapshot call is deprecated.
- The model image's build downloads wheels and no model, and `model-init` copies from `models/` only (R2.6).

## Memory and disk

| Phase | GPU memory in use, the whole card, peak | RAM of every container together, peak |
|---|---:|---:|
| both models loaded, idle | 3.7 GiB | 3.8 GiB |
| fetching and embedding | 4.4 GiB | 4.0 GiB |
| extraction and growth | 5.6 GiB | 4.9 GiB |
| the run, the pre-warm and the walk | 3.8 GiB | 4.3 GiB |
| the second corpus (section 5) | 4.5 GiB | 3.7 GiB |

- The card's figures include about 0.5 GiB the desktop held before the stack started. The peak leaves 2 GiB of the
  card free, inside decision 8's budget, with no remedy switched on.
- The largest containers: the embeddings server 2.5 GiB of RAM while its model loads and 2.0 GiB at work, the
  extractor 1.5 GiB, the graph service 1.4 GiB.
- Docker's disk grew by 21 GB: images 10.5 GB (the model image 9.6 GB of it), volumes 2.5 GB (the model files and the
  database), build cache 8.3 GB. `models/` holds 2 GB more on the host. The host already held the base images and
  some layers, so a clean host needs more; the README's 35 GB covers it.

## Section 5 on a second corpus

The commands of section 5, as written, on a corpus `articles`:

- **The list and `PUT` without profiles:** the corpus bound the deployment's defaults, Qwen3 and GLiNER, and `summary`
  with the key.
- **`submissions:load` with two titles:** a submission and its job. The same request while the job ran: `409`.
- **The command-line loader with the 40 reference titles:** in 4 minutes 40 documents ready, batches 2 to 9 sealed.
  The two titles already loaded were not registered again; its submission holds the other 38.
- **The upload of a text file** as a curator: registered and ready within seconds; the seal as an operator gave batch
  10.
- **`submissions`, `progress` and `status`:** as described; `progress` refuses a reader with `403`, as 5.1 says.
- **Search in the three modes and the map:** as on the demonstration.
- **`DELETE` of a document:** `202`, and `202` again; with the next seal the document is `deleted`.
- **`jobs/{id}:retry` on a job that succeeded:** `409`, "only a dead job is retried"; the query for dead jobs: none.
- **`analytics:run`** on an epoch that already had a run answered with that run's job, succeeded.
- **Runs:** one on the first epoch, one on epoch 10 (the loader's eight batches and the upload's), one on epoch 11
  (the deletion); pre-warms of 18, 28 and no summaries, 47 requests in all.

The run found the query for dead jobs naming the reference corpus where every other example names `articles`, which
#202 fixes (Cursor's review found it too); this PR says that `analytics:run` answers with the existing run when the
newest epoch already has one.

## The stub stack

`up --wait --build` of 3.6 under a project name of its own took 48 s with the images built; the page offered the
demonstration, and a corpus created without profiles bound the stub set (the `live` embeddings, the `parity` growth
profile, the stub extractor). It was removed with its volumes and images.

Run again as fixed after Cursor's review of #202, with `--env-file` and an environment file of its own project and
ports, as 3.6 offers for running both stacks: 42 s; its ingestion carries the file's user agent, the page offered
the demonstration, and a new corpus bound the same stub set. Removed again with its volumes and images.

## Requests

The owner started the request ledger again on 2026-12-11, before this gate, with 300 requests for the rest of the
milestone; R5.1's requests before that are in [its report](mrun-summaries.md). The gateway's counter was read before
each `down` and after each phase.

| Phase | Requests |
|---|---:|
| the demonstration's pre-warm | 32 |
| summaries asked for on the demonstration's map, in the page | 3 |
| the second corpus: two pre-warms | 47 |
| the second corpus: the deletion's run, nothing stale | 0 |
| **the gate** | **82 of 300** |

## The milestone review and the audit

Both ran read-only while the gate ran: an independent review of the milestone as a whole (`f95cd48` to the gate's
first head, through the profile's lenses) and an over-engineering audit of the tree. Cursor's reviews of #201 and
#202 came in at the same time.

- **The review found no must-fix.** Its should-fix: a call of the service's own API that met the listener closed,
  as at shutdown, where the server closes it before the worker gives the job back, spent the load's attempt, and
  three such restarts would leave the load dead. Fixed here: such a call gives the job back unspent and clears the
  load worker's readiness, so it claims again only once the API answers (02 §7.7). Two tests, a registration and a
  seal that meet the listener gone, each kill their mutant. The gate's restart in the middle did not meet that
  window. The repository's gate (`check.py`) passed on the fixes: 1,055 tests and the page's 49.
- **Its nits.** Three kept reports named files M-run removed without the note the others carry; the note is added.
  README §4 overstated the wait on `429`, which #202 fixes with Cursor's same finding. This section was empty.
- **The font files** are IBM's split files from its npm releases, unmodified, as #199 records, so the licence's
  reserved name does not touch them; the review could not see that from the tree.
- **The audit found the code lean**: the standard library where it can, no dependency to drop, nothing dead. Taken:
  the loader tests' shared helpers move to `ingestiontest`, and the one-caller `loader.loopback` and an unused
  default go. Not taken, each for its reason:
  - the command-line loader's `--titles` mode: the plan keeps it (decision 12), the README shows it and this gate
    ran it; dropping it is the owner's call;
  - the `qwen3` profile in the retrieval tool's file: decision 9 keeps the gate corpus's profiles with its tool, and
    a test holds the two copies equal;
  - the test that `model_store` imports no network client: it is R2.1's proof, and `network_mode: none` holds
    only under Compose;
  - the gateway's start-probe flag, the first-run tool's own `call` (it signs as three roles, `m2`'s as one),
    `demo.py`'s `corpus` parameter (no line saved), `IG_EMBEDDER_DEVICE` (the override names both model services'
    device), and the embedder test's own wait helper (its package has no shared test module).
- **Cursor** found one nit on #201, a comment that stated the offer's earlier rule, and six findings on #202, all of
  which held: the stub stack's command reads no environment file, the `429` cap, the two containers without the
  hardening, the job retry's `200`, the dead-job query's corpus, the image's 730 relations against the
  prototype's 731. Each is fixed on its PR.

## What is left

- **Automatic sealing (IM-28).** A load seals its batches at its end, so its map comes only once every document is
  processed: 26 minutes for the demonstration. Sealing as documents become ready needs a bound on a run's wait and a
  cap on runs per load, since every run ends in a paid pre-warm; it is Stage 5's, and its numbers are the owner's.
- **Chunks that are a heading alone** are among search results: several of the ten for a one-word question. The
  adaptive chunker of Stage 5 keeps them out; the summary's context already passes them over (R5.1).
- **Small top-level communities.** 56 of the 67 top-level circles hold six memberships or fewer and have no
  pre-warmed summary. Whether they belong on the top level is the analytics profile's calibration (Stage 5).
- **For the owner:** the three looks by eye the plan names (the page, the summaries, the whole first run).
