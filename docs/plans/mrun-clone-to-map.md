# M-run "Clone to map" — implementation plan (cleanup, local models, first run)

The plan as approved and run. Since PL-109 (#206), the routes files it names `gateway.models.json` and
`gateway.models-chat.json` are `gateway.qwen3.json` and `gateway.qwen3-chat.json`, beside Vertex AI's
`gateway.gemini.json` and `gateway.gemini-chat.json`, which `IG_EMBEDDER` chooses between.

## Context

M1, M2 and M-demo are done: a person can upload documents and open a map of them, with communities, passports,
summaries and search (M-demo's gate passed on 2026-12-10, PR #164 merged). But only the author can run it with real
models. The embedding model and the extractor run as host processes in a borrowed interpreter, a script stops and
starts containers around them, the web page asks for a corpus name the user must already know, and the README is
two thirds development history. The repository also still carries tools and files that only finished stages needed.

The owner asked (2026-12-10) for one intermediate milestone before M3 (scale) that makes the system something
another person can clone and run:

- the repository and the Docker configuration cleaned of superseded material, nothing working broken;
- a first run that is clone, the README's commands, containers, the web page;
- the page opens on the corpora in PostgreSQL; with none, it offers a demonstration load of the project's list of
  article titles, processed whole by live models, and shows its state; a container restart never repeats it;
- the Qwen3 embedding model and the GLiNER extractor run inside the Compose project from files fetched beforehand
  into a local directory; nothing is downloaded while an image is built, the project is deployed or a container
  starts;
- the page redrawn in the design of the owner's visual reference, without that reference's icons and without any
  mention of its brand;
- the README rewritten as a guide to deploying and using the system;
- argued answers to the three questions M-demo's gate left open: do the summaries read well, is the language rule
  (D-2) right, should thinking stay disabled.

Owner's choices for this plan (2026-12-10):

- **The demo list.** The repository holds no list of 200 titles; the largest is 150, the reference corpus's 40 and
  the 110 of the larger live upload. The demo loads those 150 as one list. No title is added.
- **Summaries in the first run.** Only when the chat provider's key is in the environment file: the demo corpus
  then binds the `summary` profile (one pre-warm per load). Without a key the stack runs and the map shows
  passports.
- **Documents of finished stages.** What the specification cites stays as its evidence; reports and the raw note
  that nothing links to are removed. A recount for this plan finds five reports no specification links to, not
  six, and four of them are named by a report, a tool or a profile that stays; R1.2 removes only what nothing
  that stays names.
- **Paid requests.** Up to 300 Claude Haiku requests for this milestone, counted in the existing ledger (188 of
  4,000 used): the prompt's A/B (150), a non-English sample for D-2 (30), the gate with summaries (100), spare 20.
- **The page's design.** Copied from the visual reference, except its icons and its brand: said after the first
  draft of this plan, which had only borrowed the palette. Stage R4 is sized for the copy.

Format. This plan keeps the shape of the three before it: exploration, baseline, numbered decisions, Step 0 and
Step A, one table of work packages per stage (`Delivers`, `Specification`, `Proof`), order, reuse, what is left
out, working rules, verification, risks. A work package's goal, scope, dependencies, acceptance criteria and tests
are its row, the order paragraph and the reuse table; its issue carries the same under the tracker's headings.
The stages are not roadmap stages, so they are numbered R1 to R5; there are 18 work packages.

## What the exploration established

| Fact | Consequence |
|---|---|
| The base Compose file runs no model: the embeddings route goes to the stub and the entity process holds the `stub` extractor. Real runs use `demo.yaml`, which points the gateway at an embeddings server on the host (`tools/retrieval/embedder.py`, CUDA only, in a borrowed interpreter) and at the chat provider; extraction is a host run (`tools/live/live.py`) while the stack's entity process is stopped, scripted by `tools/compose/demo.py --live` | Stage R2 puts both models into the stack behind one override file; the host-run path and its files go in the work package that proves the replacement (R2.6) |
| The only `Dockerfile` installs a package without extras; the entity image holds no `gliner`, no `torch` and no model. Containers run as a user without a home on a read-only root file system; nothing sets a cache location; a new volume is that user's only where the image already has its directory | a model image with build arguments, a cache location on a temporary file system, the volume's directory made in the image (decisions 4, 5) |
| `ig_entity.extract.load` loads offline (`HF_HUB_OFFLINE`, `local_files_only`, a pinned revision) from a hub-cache layout, and reads the label encoder at the cache's `main` reference; the embeddings server loads a plain folder. A hub cache holds links on one operating system and copies on another. `sentence-transformers` is not in the lock; `torch` and `transformers` are, through the entity service's `model` extra | the user fetches plain folders, and `model-init` lays them out as each loader expects, the reference included (decisions 3, 4); the embeddings server keeps the library whose vectors the `qwen3` growth profile was fitted on (decision 6) |
| The Qwen3 model's revision is named only in the specification's O-2 (01 §16), not in a profile or a tool | the manifest and the fetch command pin that revision |
| The gateway probes an embeddings route once, at its start; a route whose probe failed keeps the gateway not ready until the process is restarted. A routes file that names an unset variable refuses the start. Ingestion's readiness waits for the gateway, but its worker claims jobs from its first second, and a document job has three tries a few seconds apart: less than a model takes to load | at `up` the embeddings server is healthy before the gateway starts; after a host restart containers come back in no order, so the gateway probes a failed route again and ingestion's workers claim nothing until the service is ready (decision 7); the chat route is in a second routes file, mounted only when the key is set (decision 10) |
| A community's summary context already names its largest children, but inside the list of neighbouring nodes and under three terms each, and its passages are only the chunks nearest its own centroid. The pre-warm ranks a community by its memberships and a concept by its member count | version 2 lists the parts apart from the neighbours and draws a community's passages from them; the pre-warm's floor uses the size it already ranks by (decision 19) |
| The entity process loads its model before its listener answers; the shared health probe allows 60 seconds | the model services get their own probe timing in the override |
| The locked `torch`, `transformers` and `gliner` have never run the extractor: every host run used the borrowed interpreter's versions. The fresh-extraction report holds "for the versions above" and says another build needs its own run, of about a minute. The same report saw the allocator reserve more than the card holds, because this host's driver lends system memory instead of failing | R2.4 repeats that comparison in the image; the memory remedies come in that report's order (decision 8) |
| A common Compose pattern seeds a named volume from a local `models` directory with a one-shot service that checks sizes and checksums, mounts it read-only and adds the GPU in a separate file; large weights read through a bind mount of the host's files can load slowly | the same pattern here, without its download branch (decision 4) |
| Services register their own profile sets at start, except ingestion, whose profiles tools post. The Qwen3 embedding profile and the fitted `qwen3` growth profile live under `tools/`. Several tests and tools read a service's `profiles.json` as one profile per kind, or by count. `PUT /v1/corpora/{id}` needs explicit profile ids, and tools bind corpora | the live profiles become service defaults in a second file per service; a deployment names its default profile per kind (decisions 9, 10) |
| `GET /v1/corpora` is the only listing, role operator, and its record already holds a corpus's newest sealed batch, epoch and run; the page takes the corpus as free text and never checks it. A reader has the map's state and a submission's documents by state, but nothing lists a corpus's submissions. Roles nest (each includes the ones before it) and creating a corpus is the administrator's. The proxy sends `documents`, `submissions` and `batches` to ingestion | the listing opens to readers; a load is a verb on submissions, found again through their listing, with no change to the proxy; the offer needs the administrator's token (decisions 11, 12, 14) |
| Nothing inside the stack can start a load: the loader is a command-line tool that fetches titles, registers them, waits and seals; it opens a new submission at every run and passes over a title that fails without a word. The ingestion process runs one worker thread. `ingestion` may enqueue only its document job (`pipeline.enqueue_document_job`); the job types are rows of `pipeline.job_type_config`, not a constraint | the load becomes a job on a second worker thread, enqueued through a function a new migration adds; its submission is the request's (decision 12) |
| Automatic sealing is specified (02 §7.3) and not built (IM-28); the loader seals at its end, 400 chunks a batch, so 150 articles are about thirty batches sealed together | the load job seals as the loader does; IM-28 stays open |
| In the larger live upload the article source answered 429 until the loader's three tries were spent for 30 of the 150 titles; the Stage 9 report left "a fetch that waits as long as the source asks" to a later stage. The loader's user agent is a generic default unless the operator names a contact | the wait is built in R3.3, and the deployment's user agent is a variable the README asks the user to set (decision 12) |
| Every epoch asks for an analytics run (`MIN_EPOCHS_BETWEEN_RUNS = 1`), coalesced only while the job is queued; a run brings a layout and, with `summary` bound, a paid pre-warm. `demo.py` gets one run per load by stopping the analytics container. The epoch event carries `through_batch_seq` and its cause, the sealed event `batch_seq`. One parity test seals eight batches first and expects a run after each epoch | the run policy waits for the newest sealed batch, so a load is one run with every container up; that test asks for its runs as an operator does (decision 13) |
| The page is static ES modules under a content security policy without inline style, inline script or fonts, which the edge tool pins; its colours are literals in `style.css` and in the drawing of `map.mjs` | the redesign is a new style sheet and markup, a palette handed to the drawing, and one addition to the policy for font files (decisions 15 to 17) |
| The owner's visual reference is a dark product shell. Layout: a 32-pixel top bar, panes on a near-black background with gaps and radii of 4 pixels, pane headers of 64 pixels, a right panel of 340 pixels. Components: buttons in three variants, inputs, a segmented control, tables with a tinted header row, list rows, key-value blocks, tags, status as coloured text, notes, an empty state, a thin progress bar, a line of steps. Colour and type: warm off-white text in three steps, hairline borders, one gold accent, purple for running and green, yellow and red for states; a 13-pixel base with steps of 11, 16 and 20; small upper-case monospace labels. Its icons are an inline sprite; its rail and its app bar hold only icons and a mark; of its three embedded typefaces two are its makers' own and the monospace is an open-licence one | the page takes the layout, the components, the palette and the scale; it takes no icon, no mark and no name, so no rail; the two own typefaces are replaced by the open-licence family of the monospace (decision 15) |
| No tracked file names the brands the owner ruled out; the page's only name is the product's own | nothing to remove; the rule is kept by the diff scan |
| The gate types and tests `tools/`; `tests/test_edge.py` holds `env.sample` to the Compose files' variables; the contract check follows every link inside `docs/ssd`; the parity workflow runs `edge`, `e2e`, `m1`, `m2` and `demo` on the stack | each removal names the references it takes with it; a removed override file takes its variables |
| The retrieval gate's live check (`harness.py vectors`) reads the log of the host's embeddings server, and `gate.yaml` reaches that server through `gateway.live.json` | the check asks the stack's server instead, and the gate's override reads the new routes file (R2.2, R2.6) |
| Of `tools/` and the fixture, nothing executable reads `tools/analytics/library_check.py`, `tools/compose/measure.py`, `tools/parity/scale.py`, `tools/parity/health.py` and `fixtures/reference/prototype.json`; `tools/compose/m1.py` checks what `m2.py` checks again. Five reports and `docs/raw/complex_graph.md` are linked from no specification; of the five, the M-demo and M2 reports rest on three, and the live growth profile on a fourth | Stage R1 removes the tools, the fixture, the raw note and the one report nothing that stays names; Step A cites the live profile's report from 04 §3 |
| `.cursor/` duplicates `.claude/` byte for byte and was added by the owner for the editor's review automation | it stays: the owner's |
| The README is 481 lines: the status block and the roadmap section are a third of its characters, the run instructions are spread over three sections, and some statuses are stale | R5.2 rewrites it in five sections; the roadmap's status lives in `docs/ssd/12-implementation-roadmap.md` |
| The automated review of PR #164 left one finding after the merge: the lead of `docs/ssd/README.md` still says nothing after M2 is built | Step A fixes it |
| Host of the gate: one 8 GB GPU, of which the host's embeddings server holds about 3 GiB today; 28 GB of free disk beside 40 GB of images and 9 GB of build cache. Qwen3 in float32 held under 3 GiB; the extractor's tensors peaked at 2.4 GiB. The two models were never on the GPU together | Step 0 frees both; one model image, since two would not fit; a stated memory budget, measured in R2.6 before anything depends on it (decisions 5, 8) |

## The three questions of the M-demo gate

These are answered from the samples of WP8.8 and WP8.9 (46 fresh summaries each, of every level, kept outside the
repository because they hold corpus text) and from the code and the specification. No corpus text is quoted here.

**Do the summaries read well?** The prose does; the frame and the top level do not.

- Fluent, grammatical and coherent: three or four sentences (44 of 46), 370 to 829 characters, median 635; every
  title within eight words; one repair in 46.
- **The frame is about the passages, not the subject.** 39 of 46 summaries (43 of 46 in the earlier sample) open
  with "The passages …", and most close with a sentence on what the passages share; 35 of 46 name passages, the
  node or its terms again inside the text. The prompt asks for exactly that ("say what the passages are about and
  what they have in common"). A reader of a map wants the subject.
- **The largest nodes are summarised from too little.** The three largest top-level communities hold 2,999, 1,833
  and 1,486 memberships and are written from at most six passages near the centroid. One of them is described as
  fragments of formulae, and its text says that the node's terms do not appear in its passages: the model reports
  on its input instead of the subject.
- **The terms and the passages disagree, and the model says so.** Five summaries state outright that the node's
  terms and names do not appear in the passages given. The terms come from all of a node's chunks, the passages
  from the few nearest its centroid; for a large or mixed node the two describe different things.
- **Fragments reach the prompt.** A representative chunk can be a heading alone, or markup, and then the title is
  that fragment. That such fragments are chunks at all is the chunker's matter, which Stage 5 changes.
- **Small things.** Title case in 22 of 46 titles and sentence case in the rest; two spellings of English.
- **Cost without use.** Eight of the thirteen top-level communities hold six memberships or fewer, and each got a
  pre-warmed summary.

Changes, in R5.1, each checked on the same nodes before and after: the prompt names the subject and forbids the
words for its own input (version 2); a community's largest children are listed as its parts, apart from its
neighbours, and its passages are drawn from them; a representative chunk with too little prose is passed over;
the title's case is stated; the pre-warm skips a node below a size the profile names.

**Is the language rule right (D-2)?** Yes, and it is unproven. The rule in the code and in 06 is "the language of
the passages" (the profile's `language` is `passages`; PL-63). It is the right rule: a summary in another language
than its sources misleads the reader who then opens them, and a reader's own language belongs to the interface,
not to the stored text. But both samples are English, so the rule held trivially; nothing checks the language of
an answer; and the passport's stop-word lists cover English and Ukrainian only. R5.1 runs a small sample of
another language and of a mixed node (30 requests). For a node whose passages are in more than one language the
rule is read as the language of most of the passages placed in the prompt, and PL-102 says so. If the model answers in the passages' language there, D-2 is
closed as it stands. If it does not, the validator gains a comparison of scripts and the repair states the miss,
and the result goes to the owner.

**Should thinking stay disabled?** Yes. The comparison is controlled already: the same five nodes under both
settings in WP8.9, ten requests over two runs in WP8.8. Adaptive thinking thought on three of five nodes (six of
ten earlier) and then wrote 526 to 794 output tokens against 185 to 265, a mean of 489 against 224; the first text
came after 2.86 seconds against 1.04, so the owner's "about three times slower" holds (2.75 times; 2.3 times in
the earlier run that thought). The texts have the same shape and the same faults, the frame and the thin top level
among them: those come from the prompt and the context, which thinking does not change. So it adds latency and
cost without a gain a reader would notice. The route keeps `disabled`, the `summary_adaptive` route and the
measuring mode's second setting leave the repository with the host-run path (R2.6), and 08 §9 records WP8.9's
numbers (Step A).

## Technical baseline (additions to M-demo's)

| Topic | Choice | Why |
|---|---|---|
| Model files | a directory `models/` at the repository's root, ignored by git and by Docker builds, with three plain folders: the Qwen3 embedding model, the extractor's model and its label encoder, each at the revision the manifest pins | one layout on every host; nothing in the repository downloads |
| How a container gets them | a one-shot `model-init` service lays `models/` out in the named volume `models` as each loader expects, checks every file against the committed manifest `deploy/compose/models.json` (source, place in the volume, size, SHA-256) and writes the references the manifest names; the model services mount the volume read-only | the pattern above; weights read through a bind mount can load slowly |
| Offline | `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_CACHE` on the volume, `HOME` and `HF_HOME` on the container's temporary file system; the embeddings server only on the internal `models` network, which has no route out; the entity process stays on the network of its database, so for it the variables and its log are the proof | a download is never asked for, and from the embeddings server could not succeed |
| Model image | one image for both model processes: the gateway's and the entity service's packages with their model extras (`local`, `model`), from the same `Dockerfile` by build arguments, under one image name with the same build section on both services | two images would hold the same wheels twice and do not fit the gate host's disk; two different builds under one name would overwrite each other |
| Embeddings server | `ig_llm_gateway.embedder`, the host tool moved into the gateway's package beside the stub, behind the extra `local` (`sentence-transformers`); a Compose service `embeddings` | the stub's precedent: a model server of the gateway's package; the library that made the fitted vectors |
| Extractor | the entity process from the model image; `IG_ENTITY_MODEL=parity`, `IG_ENTITY_DEVICE=cuda` | 03 §9: the extractor's GPU image, brought forward from Stage 5 (PL-28) |
| Override files | `models.yaml` is the one override of real runs: `model-init`, `embeddings`, the entity image and device, the GPU for both, the routes file, the default profiles. `gate.yaml` stays the retrieval gate's: alone it replays recorded vectors, and its live check is run with it laid over `models.yaml`, which brings the embeddings server. `demo.yaml` goes | one way to run with models |
| Routes files | `gateway.json` (stub, base), `gateway.models.json` (the stub's parity route and the stack's Qwen3 route), `gateway.models-chat.json` (the same and the provider's `summary` route), `gateway.gate.json` | the chat route exists only where its key does |
| GPU | required by `models.yaml` (`gpus: all` on the two model services); one 8 GB card holds both models (decision 8) | a load of 150 articles on a processor takes hours |
| Demo list | `web/demo/titles.txt`, 150 titles, one a line: the reference list, then the list of the larger live upload | the files the project already has, where the page can read them |
| Page design | the reference's tokens, scale, components and layout as `web/style.css` and markup; IBM Plex Sans and IBM Plex Mono as files of the page; no icon | owner's instruction; decision 15 |
| First-run tool | `tools/compose/first_run.py`: the walk of the start page through the API, on the stub stack in CI and on the model stack at the gate | the pattern of `edge.py` and `demo.py` |
| Model runs | Qwen3 and GLiNER inside the stack on the host's GPU; Claude Haiku through the gateway's `summary` route within 300 requests | owner's approvals of 2026-12-06, 2026-12-07 and 2026-12-10 |

```text
models/                        new, ignored: the model files, fetched beforehand
Dockerfile                     + build arguments for the model image, a wheel cache, the volume's directory
deploy/compose/                + models.yaml, models.json, gateway.models.json, gateway.models-chat.json;
                               − demo.yaml, gateway.live.json, gateway.live-chat.json, gateway.chat.json;
                               Caddyfile: font-src in the page's policy
libs/ig_common/                + model_store.py (the layout and the check of model-init)
services/llm_gateway/          + embedder.py (the embeddings server), the extra `local`; a failed route probed again
services/entity/               the model image; the allocator's cache released after a job
services/ingestion/            + live.json, registered at start beside profiles.json; + the load job, its endpoint and
                               the submissions' listing; the loader waits as the source asks
services/graph/                + live.json (the `qwen3` growth profile)
services/coordinator/          + default profiles; the listing for readers; the run policy
services/description/          the summary profile's version 2; the context's additions
web/                           the reference's design (style.css, index.html, fonts/); + the start view,
                               demo/titles.txt; a palette for the drawing of map.mjs
tools/                         − live/, analytics/, retrieval/embedder.py, parity/{scale,health}.py,
                               compose/{m1,measure,corpus}.py; demo.py loses --live, and --model its second
                               thinking setting; + compose/first_run.py; harness.py vectors asks the server
fixtures/reference/            − prototype.json
docs/                          − the report nothing names, raw/complex_graph.md; + plans/mrun-clone-to-map.md,
                               reports/mrun-summaries.md, reports/mrun-clone-to-map.md
README.md, AGENTS.md           rewritten; trimmed
```

## Design decisions fixed before coding

**Scope and order**

1. **One milestone, five stages.** R1 removes what nothing needs. R2 puts the models into the stack. R3 makes a
   load startable from inside it. R4 is the page. R5 is the summaries, the README and the gate. A path that this
   milestone replaces is removed by the work package that proves its replacement, never before: the host-run tools
   leave in R2.6, after the same corpus has gone through the stack's own models.
2. **The base stack does not change for CI.** `compose.yaml` stays the stub stack: no model, no GPU, no key, no
   download. Every existing gate, the parity workflow and the tests keep their meaning. Real models are the
   override `models.yaml`, and the README's first run names both files.

**Models**

3. **Model files are fetched by the user, once, before deployment.** The README gives three commands of the hub's
   own client, each with its pinned revision and a plain folder under `models/` as its target, and the same
   through a throw-away container for a host without Python. The repository holds no code that downloads a model.
   Copying the directory from another machine is equally valid: the manifest decides.
4. **`model-init` lays out and verifies, and nothing else may fail later.** It runs in the `ig-common` image
   (`python -m ig_common.model_store`), before every model service. It copies each file to the place its loader
   reads: the embedding model as a plain folder; the extractor's model and its label encoder as a hub cache, each
   under its snapshot folder, with the `main` reference the extractor reads the label encoder by. It copies only
   when the volume does not already verify, and a copy is complete only when a marker holding the manifest's hash
   is written last, so a copy that was interrupted is done again. A missing or different file ends it with the
   file's name and the README's section, and no model service starts. The manifest is written once from the files
   of the pinned revisions and committed; a new revision is a new manifest and, for the extractor, a new profile.
5. **One model image.** Both model processes run from one image that installs the two packages with their model
   extras; every other image stays as it is, without `torch`. It has one name in `models.yaml`, and both services
   carry the same build section under it: the entity service's build, inherited from the base file, has its
   arguments overridden to the model image's, and `embeddings` repeats it. An override cannot drop an inherited
   build section by naming an image, and a different build under the same name would overwrite the image; two
   equal ones make the second a hit of the build cache, and one image is stored. Each service keeps its own
   command, as every service's command already comes from Compose. The image is built from the lock, so the
   build downloads wheels and never a model.
6. **The embeddings server is the host tool, moved, not rewritten.** Same library, same call, float32, the same
   maximum length, so its vectors are the ones the `qwen3` growth profile was fitted on (PL-64). It loses the log
   of served texts and gains a device setting, a wait for its model before `/health` answers, and the release of
   the allocator's cache after a request when no other waits, so the extractor does not meet a card held by
   another process's idle cache. The retrieval
   gate's `vectors` check, which read that log, asks the server for the recorded questions' vectors instead, and
   R2.2 must pass it by the gate's own rule (a mean cosine of at least 0.999 against the recorded vectors), with
   the smallest cosine reported. The container's library versions are newer than the host run's, so equality to
   the last bit is not expected; a failed check stops the stage, since a changed geometry needs a new sweep. If
   `sentence-transformers` cannot join the lock without moving `torch`, `transformers` or `gliner`, the server
   calls `transformers` itself with the model's documented pooling, and the same check decides.
7. **The stack comes back from a restart in any order.** Two changes make it so. Until a route's probe passes,
   the gateway repeats it at a bounded pace, and `/ready` follows (08 §7 rule 1, amended); a route that passed is
   not probed again. And ingestion's workers claim no job while the service is not ready, that is, until its
   listener is up and the gateway serves the bound profiles' routes: today a worker claims at once, and a document
   job would spend its three tries while the embedding model is still loading. The same holds after a start that
   went well, and here the two sides must agree, or a worker would claim, fail and give back in a loop while the
   gateway still called itself ready. So the gateway is the one judge of a route: when a request on a route
   cannot reach its backend (no connection, which the gateway now answers as `dependency_unavailable` on an
   embedding route, so that a caller can tell it from a failure an input may cause), the gateway marks the
   route unprobed again and probes it at the same bounded pace until it passes; a healthy route is still never
   probed on a timer. Ingestion's readiness is the gateway's `/ready` together with the route check, asked at
   the worker's poll pace while it is not ready. A document job that finds the route away goes back to the queue
   with its try unspent, as a job released at shutdown does, and clears that readiness, so the workers wait as
   they do after a start. A failure of another kind, a time-out, a backend's failure answer and a refused input
   among them, spends a try as today, so one document cannot hold the worker in a loop (self-review of Step A). At `up`
   the order stays explicit:
   `model-init` completed, then `embeddings` healthy, then the gateway, then ingestion; the entity process after
   `model-init`. Every service registers its profile sets before its listener answers, as the entity process
   does, and every health probe reads `/ready`, so `up --wait` returns only when a corpus can be created. Both
   model services get a start period long enough for a cold volume.
8. **A memory budget, measured before it is relied on.** With 7.2 GiB free on the 8 GB card: the embeddings model
   at most 3.0 GiB, the extractor at most 3.5 GiB reserved, the rest left to the desktop. Each process checks free
   memory before it loads and refuses with the numbers. A load uses the models in turn (documents are embedded
   before a batch is sealed, extraction follows the seal); a search embeds one question meanwhile. R2.6 measures
   both resident and a 400-chunk batch extracted while questions are embedded, and reports reserved memory, not
   only errors: on a driver that lends system memory an overrun shows as slowness. Both processes release the
   allocator's cache from the start, the extractor after each job and the embeddings server after a request when
   none waits. If the budget still does not hold, the remedies come in a fixed order: the allocator's expandable
   segments; the extraction batch from 16 to 8; and only then a memory cap together with halving a batch that
   does not fit, because a cap alone turns a lack of memory into a dead job. Half precision for the embeddings changes the vectors, is a new embedding profile, and is the
   owner's decision. No value is tuned silently.

**First run**

9. **The live profiles are service defaults, in a file of their own.** Ingestion and graph each get `live.json`
   beside `profiles.json`, registered at start; ingestion starts registering its sets, as every other service
   does. Ingestion's file holds two embedding profiles: `live`, the stub's route without centring, which a tool
   composed until now, and `qwen3`, the stack's model. Graph's holds the `qwen3` growth profile. A profile's id
   is its kind, its name and a hash of its content, and none of the three changes, so the ids are the ones the
   M-demo live corpus bound; a test pins them. Every `profiles.json` stays as it is, since tests and tools read
   it as one profile per kind. The gate corpus's own profiles stay with the gate's tool.
10. **A deployment names its default profiles, and a new corpus without profiles takes them.**
    `IG_COORDINATOR_DEFAULT_PROFILES` lists one `kind=name` pair per kind a corpus binds; the check at start
    asks for every kind a corpus is processed under and lets `summary` be absent. `PUT /v1/corpora/{id}`
    without `profiles` binds, for a corpus it creates, the profile of each kind and name registered last, and is
    `conflict`, naming the kind and binding nothing, when one is not registered yet (the entity process registers
    only after its model has loaded). On a corpus that exists it leaves the bindings as they are, so a repeated
    request is harmless. The base file names the stub set (embedding `live`, extractor `stub`, the stub's
    `summary`); `models.yaml` names the live set (embedding and growth `qwen3`, extractor `parity`) and adds
    `summary=default` only when the provider's key is set, by Compose's own substitution, which also picks the
    routes file with the chat route. The substitution is the form that reads an empty value as unset
    (`${IG_ANTHROPIC_API_KEY:+…}`, as a suffix of the file's name and of the list), because a copied sample file
    leaves the key's line empty; the three states, no line, an empty line and a key, are each tested. One action,
    the key in the environment file, switches summaries on. A request with `profiles` behaves as today. `tools/compose/corpus.py`, which did this binding on the host,
    leaves with R3.4: creating a corpus is one request, and loading a directory is the loader's own command in
    the ingestion image.
11. **Readers list corpora.** `GET /v1/corpora` and `GET /v1/corpora/{id}` take role reader: this version's access
    is by corpus for every reader (C-1), so the list tells a reader nothing the status endpoint would not.
12. **A load is a job.** `POST /v1/corpora/{corpus_id}/submissions:load` (operator) takes a list of article titles
    and a label. In one transaction, under the corpus's advisory lock so that two requests at once cannot both
    pass, it opens a submission that declares as many documents as there are titles, stores the titles with it
    (one row per title, which later holds its document or why it has none), and enqueues
    `ingestion.load_articles` through a function a new migration adds beside `enqueue_document_job`; the job's
    input names the submission only, and its scope's id is the `submission_id`, since a job's input holds no bulk
    data and a request is none of the triggers a corpus job's id came from (10 §5, amended); the
    submission keeps the job's id in a new column, and the answer has both. By the job contract the type is
    ingestion's, of scope `corpus`, under the corpus's bound `chunking` profile, unordered, with no completion
    event: the documents' own jobs and the seals report. It counts as unfinished work of the corpus, so a
    campaign is refused while it is queued, running or dead, by the rule that exists.
    `GET /v1/corpora/{corpus_id}/submissions` (reader) lists a corpus's submissions, newest first, each with its
    documents by state against the number declared and, for a load, its job's state and result: all the page
    shows, found again after a reload. A load is finished when its job is, not when the count reaches the number
    declared: a title that has no article, or is a disambiguation page, registers nothing, and the result counts
    such titles as skipped. The proxy already sends both paths to ingestion. A second worker thread of
    the ingestion process runs the job, so documents are processed while titles are still being fetched. The
    handler is the loader itself, called on the service's own API over the loopback with an operator's identity
    headers, which the proxy would otherwise set: fetch each title whose row has no document, register it under
    the request's submission and record the document on the title's row (the source may return it under another
    title), wait until no document job of the submission is queued or running (a cancelled job, which leaves its
    version `registered`, would otherwise hold the load for ever), seal until nothing is pending. Every wait, the source's 429 included, is slept in short slices
    that check the lease, so a job that lost it stops within one slice however long the source asked to wait. Run
    again after a failure or a restart, it fetches only the titles whose row has no document: nothing is
    registered twice (ING-1), the source is not asked again for what is stored, and an article edited meanwhile
    does not become a second version; a job stopped after its last registration only waits and seals. A job that
    ends with no title holding a document fails instead of succeeding empty, so a machine without a route to the source ends in a dead job the page shows, which an operator
    retries with the existing `jobs/{id}:retry`. A second request while a load of the corpus is queued or running
    is `conflict`, naming the job. The loader now waits as long as the source asks when it answers 429 instead of
    spending a try, up to a bound, and sends the user agent the deployment names
    (`IG_INGESTION_SOURCE_USER_AGENT`, which the README asks the user to set to a contact, as the source's policy
    asks; an empty line in the environment file falls back to the default, by the same form of substitution as
    the key's). The source's address is a setting too (`IG_INGESTION_SOURCE_URL`), so CI's walk loads from a stand-in.
    The command-line loader stays, on the same functions.
13. **A run waits for the newest sealed batch.** `_run_if_due` asks for no run on an epoch of cause `batch` whose
    `through_batch_seq` is below the newest sealed batch of the corpus, read from the corpus's newest
    `ingestion.batch.sealed.v1` event as the rules read everything else; an open batch has no such event and
    cannot hold a run back. A load whose batches are sealed together
    is then one run, one layout and one pre-warm, with every container up. An epoch of another cause, a
    campaign's included, is judged as before, and an operator's `analytics:run` runs at once. A layer job that
    died stops the epochs, as today, and then no run comes until an operator retries it or asks for a run; the
    page shows batches sealed against epochs published. ponytail: under uploads that never pause, a run would
    wait for ever; nothing seals without an operator or a load in this version (IM-28), a cap below a load's
    batch count would bring the extra paid pre-warms back, and the bound on the wait arrives with automatic
    sealing in Stage 5.
14. **The demo is data, and only a person starts it.** The page reads `demo/titles.txt` and sends its titles to
    the load endpoint of corpus `demo`, which it first creates with the default profiles. Creating a corpus stays
    the administrator's, and the administrator's role includes the operator's, so the offer asks for the
    administrator's token. The offer is shown when no corpus exists, and on a `demo` corpus that has no load yet,
    so a start that failed half-way can be pressed again; a load whose job died shows a retry button in its row,
    which calls the existing `jobs/{id}:retry`. Nothing in the stack starts a load by itself, so a
    restart cannot repeat it: after a restart the corpus is in the list, and an interrupted load is its queued
    job, which the worker takes up again.

**The page**

15. **The design is the reference's; its identity is not.** Taken: the colour tokens, the radii, the shadows and
    the focus ring; the type scale and the label style; the components the page has a use for; the layout of
    top bar, panes and right panel. Not taken: any icon (and so the rail and the app bar, which hold nothing
    else), any mark, any name of the reference or its makers, and its two own typefaces. IBM Plex Sans stands in
    for those two and IBM Plex Mono is the reference's own monospace; both are under an open licence and become
    files of the page with their licence text, in Latin and Cyrillic subsets, with the system's stacks behind
    them. The content security policy gains `font-src 'self'` and nothing else. The reference is not named in the
    repository, and nothing of it is committed but values and structure. The page's name stays the product's
    own.
16. **Only what the page has is drawn.** The top bar carries the product's name, the open corpus as the way back
    to the list, the status line and sign-out. The map is the main pane, its details the right panel; search is
    an input with its mode as a segmented control. A button is text where the reference has an icon. No screen,
    tab, dialog or feature of the reference is built because the reference shows it.
17. **The map's drawing takes a palette.** `draw` gets its colours from the page's custom properties, read once,
    in place of its literals: surfaces and hairlines for circles, the accent for the selection, the signal
    colours for states and search hits, the label style for names. The canvas is drawn again once the page's
    fonts have loaded, or its first labels would stay in a fallback face. R4.2 reads the reference's graph screen
    first and records in its PR what it took from it.
18. **The start view.** Sign-in asks for the token only. The start view lists the corpora in the reference's
    table (the title, the newest sealed batch and epoch, the map's state as coloured text) and opens one on a
    click; `#<corpus>` still opens a corpus directly, and one that does not exist, as after the volumes were
    removed, leads back to the list. With no corpus it shows the offer as the reference's empty
    state: what the demo loads, how long it took at the gate, that it needs the administrator's token, and one
    primary button. While a load runs, the corpus's row shows the load's state, a progress bar (the native
    `progress` element, styled in the sheet, so no inline style is needed) of documents by state against the
    number declared, which the job's end completes with its count of skipped titles, batches
    sealed against epochs published, and the map's state: the
    listing's record, the newest submission and the status, polled as the status is today. The page holds a
    token, not a role, so it does not guess: a token of a lesser role gets the service's refusal, and the page
    shows its reason beside the button.

**Summaries**

19. **Prompt version 2 replaces version 1 in the default profile.** The profile's content changes, so its id
    does; a new deployment registers only the new one, and a corpus rebound to it reads its old summaries as
    stale (06 §7.1), which is the wanted effect. The prompt says what the node is about, in the language of its
    passages, never names its own input, and fixes the title's case. A community's `context.children` largest
    children, of the run its passport was computed on, are listed as its parts with their top terms, apart from
    the neighbouring nodes they are mixed into today. Its passages are drawn from the parts' representative
    chunks in turn, one part after another, each chunk once, up to `context.chunks`, and topped up from its own
    when the parts give fewer: a community with one or two parts still gets its full number. A representative
    chunk below `context.min_words` is passed over, and when every one is below it the longest is kept, so a
    request never goes out without a passage.
    `prewarm.min_size` keeps the pre-warm from nodes too small to need it, by the size the pre-warm already ranks
    by: a community's memberships, a concept's member count. The values are starting values; the A/B reports
    them, and it runs before the change is merged.
20. **The A/B is the same nodes, before and after.** Before is the WP8.9 sample of 46 nodes on the reference
    corpus, which costs nothing again. After is the same nodes under version 2, the communities once with the
    new prompt alone and once with the parts and their passages too, so the report can tell the prompt's effect
    from the context's, plus the three largest communities twice. Its driver is the summaries mode of
    `tools/compose/demo.py`, which stays, with its check of the request ledger, on the new chat routes file. The
    report counts what the answer above counted (the opening frame, words for the input, title case, fragments,
    repairs, length, tokens, time) and holds no corpus text; the texts go to the owner outside the repository.
21. **Thinking is decided.** `disabled`, for the reasons above. One chat route remains.

**Documents**

22. **The README is a guide in five sections,** in Ukrainian as AGENTS asks: what the project is; architecture and
    workflow, with how a passport and a summary are made, how search works and how processing, the graph and search
    depend on each other; deployment and first run; the demo; working with corpora (the list, a load by the
    loader, the API). The deployment section says what leaves the machine: article titles to their source, and,
    only with the key set, passages to the chat provider, at a cost. Status lists, history and stage detail leave
    it for the roadmap and the reports. AGENTS' layout table is cut to what a module is, without the story of
    its gates.

## Step 0. Close M-demo out and check the inputs (first action after approval)

- M-demo's tracking: issue #128 closed with its comment and without its label, the epic's row, a reply in the
  review thread of PR #164 naming Step A's PR. The epic and the milestone stay the owner's to close.
- The scratch stacks of the M-demo gate: the live stack's request count read into the ledger, then both removed
  with their volumes and images, the host's embeddings server stopped, and the images and build cache of earlier
  work packages pruned. The test database's stack stays. Free disk and free GPU memory recorded: at least 7.2 GiB
  of the card must be free.
- The model files: the three revisions present locally as plain folders, their sizes and checksums taken for the
  manifest. Before the manifest is fixed, the extractor is loaded offline, on the processor, from a fresh
  directory that holds only those folders laid out as `model-init` will write them: a fourth repository the
  loader would ask for shows here. (The extractor's configuration embeds both encoders' configurations and the
  host's cache holds no repository of the text encoder, so none is expected.) The recorded vectors of the
  retrieval set found and checked against their checksums.
- Dry-resolve `sentence-transformers` against the lock for Linux and name what it would move; confirm the
  `Dockerfile`'s `uv sync` takes two packages with their extras, and that a container of this host sees the GPU
  (one `nvidia-smi` in a throw-away container). Nothing is installed yet.
- Add the ruled-out brand names to the local scan's deny list, outside the repository.

## Step A. Record the decisions and open the milestone (one docs PR, before any code)

| # | Correction | Files |
|---|---|---|
| PL-95 | M-run is the next milestone, after M-demo and before M3 (owner, 2026-12-10): cleanup, local models in the stack, the first run; the specification index's lead names M1, M2 and M-demo as implemented | 12 §2, §6; the specification README; the project README's status line; AGENTS |
| PL-96 | Local models in the Compose project: the model directory, `model-init` and the manifest, the volume and its layouts, the offline variables, the start order; one model image; the embeddings server as a deployable of the gateway's package; a failed route probed again and a route marked unprobed when its backend goes away under a request (rule 1 amended), ingestion's readiness following the gateway's with its workers claiming only while it holds, and a document job that meets the route away going back unspent; the extractor's GPU image arrives here and not with Stage 5 (PL-28 amended); `IG_ENTITY_MODEL_CACHE` gives way to the hub cache's own variable; the memory budget and its remedies | 11 §2.1, §3, §4, §5; 02 §7.2, §9; 03 §9; 08 §3, §7, §9 |
| PL-97 | Ingestion registers its profile sets at start; the live profiles (`live` and `qwen3` embeddings, `qwen3` growth) are service defaults in `live.json`, the growth profile's fit cited from its report; O-2 decided for a new corpus of this deployment (Qwen3, no centring) | 02 §3.1, §3.2, §12; 04 §3; 09 §3.1 |
| PL-98 | A deployment's default profiles and `PUT /v1/corpora/{id}` without `profiles`; the listing and a corpus's record for role reader | 09 §3.2, §6; 11 §6; coordinator OpenAPI |
| PL-99 | `ingestion.load_articles` in the job catalogue: owner `ingestion`, scope `corpus`, profile kind `chunking`, unordered, triggered by `submissions:load`, no completion event; its input and result (skipped titles among them); the enqueue function and the corpus's lock; `submissions.job_id`; `submissions:load` and the submissions' listing; the second worker thread; the source's 429, address and user agent; the load seals as the loader does, and IM-28 stays open | 02 §5, §6.5, §7, §9; 10 §5.1; `jobs.schema.json`; ingestion OpenAPI |
| PL-100 | The run policy: no run on a batch epoch behind the newest sealed batch, read from the newest sealed event; what stays as before; its ceiling | 09 §6.2; 05 §7.1 |
| PL-101 | The page: the design and what is not taken from its source, the font files and `font-src`, the start view, sign-in by token, the demo list as a file of the page | 07 §9; 11 §6 |
| PL-102 | Summaries: the profile's version 2: the prompt; `context.children` (a community's parts, read at its passport's run, and the passages drawn from them in turn, each chunk once, topped up from its own); `context.min_words` and the longest chunk kept when all are below it; `prewarm.min_size` in the unit the pre-warm ranks by (memberships, member count); D-2 read for a mixed node as the language of most of its passages, and answered as R5.1 finds; thinking decided, one chat route; WP8.9's numbers | 06 §3.2, §7.4, §7.5, §12; 08 §9, §12 |
| PL-103 | What left the repository and where its evidence is: the host-run live path, the one-off tools, the report and the raw note nothing named (in the history at M-demo's merge) | 11 §3; matrix |

Then: save this plan as `docs/plans/mrun-clone-to-map.md` and point AGENTS at it; run the contract check; create
the GitHub milestone "M-run Clone to map", an epic and one issue per work package below (labels as M-demo's; no
new label). Branches are `mrun/wp<n>-<slug>`, for example `mrun/wpr2.1-model-store`.

## Stage R1. Cleanup

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| R1.1 Tools and fixtures nothing needs | removed: `tools/analytics/` (and its line of the type checker's overrides), `tools/compose/measure.py`, `tools/compose/m1.py` with its step of the parity workflow, `tools/parity/scale.py`, `tools/parity/health.py` with its test, `fixtures/reference/prototype.json`; every mention in code comments, AGENTS and the workflow follows; `models/` enters `.gitignore` and `.dockerignore` | 11 §3; PL-103 | the gate and the parity workflow pass; `m2.py` holds every latent count `m1.py` held, a missing one moved to it first; a search of the tree finds no path that was removed |
| R1.2 Documents nothing names | removed: `docs/raw/complex_graph.md`, and each report that no file that stays names, be it a specification, a kept report, a tool, a test or a workflow: by today's tree `docs/reports/stage3-structural-parity.md`, once the parity workflow's mention of it is gone. `stage4-gate-corpus.md`, `stage6-communities.md`, `stage7-passports.md` and `stage9-live-profile.md` stay, and so does `stage3-fresh-extraction.md`, which R2.4 extends. The finished plan that names the removed report gets one line saying where it can be read (the history at M-demo's merge); stale statuses in the specification's front page | PL-103 | the contract check passes (every link inside `docs/ssd` resolves); a search finds no mention of a removed file outside that plan |

## Stage R2. Local models in the stack

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| R2.1 The model store | `ig_common.model_store` (lay out, verify, the marker last); the volume's directory in the image; `deploy/compose/models.json` with the three pinned revisions; the fetch commands, in the README's deployment section as a first draft | 11 §4; PL-96 | on generated trees: a tree equal to the manifest verifies; a missing, a short and a changed file are each named; the hub layout has its snapshot folder and its `main` reference; a second run copies nothing; a copy cut before its marker is done again; the module imports no network client; run once in its image without a network, it fills a new volume the service user reads |
| R2.2 The embeddings server | `ig_llm_gateway.embedder` and the extra `local`; the model image (the `Dockerfile`'s build arguments, a wheel cache); the device setting, the free-memory check, `/health` after the load, the allocator's cache released when no request waits; `gateway.models.json`; `harness.py vectors` asking the server; the lock updated | 08 §3, §9; PL-96 | against a fake model: the answer's shape, the order of a batch, one request at a time, a refusal below the memory floor; on the host's GPU, in the image, on a read-only root with the volume mounted and no route out: the `vectors` check passes by the gate's rule, its mean and smallest cosine reported; the other images' package lists are the same before and after |
| R2.3 A restart in any order | a failed embeddings route probed again until it passes, and `/ready` follows; a route whose backend goes away under a request is marked unprobed again; ingestion's readiness follows the gateway's, and its workers claim only while it holds; a document job that meets the route away goes back unspent and clears the readiness (decision 7) | 08 §7; 02 §7.2, §9; PL-96 | a backend that answers late turns `/ready` true without a restart; one that never answers keeps it false and is asked at a bounded pace; a healthy route is not asked again; a backend that goes away under a request turns `/ready` false until it is back; while it is away ingestion claims nothing and asks at its poll pace, not in a loop; a document job queued while the gateway is not ready stays queued with its tries unspent, and is processed once it is; a job in flight when the embeddings server goes away after a good start goes back queued with its tries unspent, nothing is claimed until the route answers, and its document is then processed; a failure of another kind still spends a try; the stub stack starts as before |
| R2.4 The extractor in the stack | the entity package in the model image with its `model` extra; the cache variables; the probe's start period; the allocator's cache released after each job | 03 §9; PL-96 | the process is ready with the model from a volume that holds only the manifest's files, and asks the hub for nothing (the variables set, the log free of a request); in the image on the GPU, the fresh-extraction comparison against the recorded mentions (`tools/parity/fresh.py`) passes by its report's measure, and the report gets the new versions' row; memory reserved over the eight batches reported; the extractor profile's id is unchanged |
| R2.5 The live profile sets | `live.json` in ingestion and in graph, registered at start beside `profiles.json`; ingestion registers its sets at start, before its listener answers (decisions 7, 9); the pin that the `qwen3` growth profile is the parity profile at its fitted factor moves with it | 02 §3; 04 §3; PL-97 | the registered ids equal the ones the tools registered; a second start registers nothing new; every test and tool that reads a `profiles.json` passes untouched; the gate corpus's tool still finds its profiles; ingestion is ready on the stub stack, whose routes file does not serve the Qwen3 route, as long as no corpus binds it |
| R2.6 `models.yaml` and the memory gate | the override (decisions 4 to 8, 10) with both routes files; `gate.yaml`'s live check on the stack's server; both models resident and measured; the reference titles loaded by the command-line loader through the stack's own models to a served map. Then the replaced path leaves: `demo.yaml`, `gateway.live.json`, `gateway.live-chat.json`, `gateway.chat.json`, `tools/live/` (its titles move to `web/demo/titles.txt`, behind the reference's forty), `tools/retrieval/embedder.py`, `demo.py`'s `--live` with its tests and the second thinking setting of its `--model`, which moves onto the new chat routes file as R5.1's driver, their variables in `env.sample` | 11 §2.1, §5; PL-96, PL-103 | the project's configuration renders rightly in three states: no key line, an empty one, a placeholder key; after `up --build` one model image is stored and both model services run from it, each under its own command; the retrieval gate's live check passes with `gate.yaml` laid over `models.yaml`; `up --wait` from an empty volume with the model directory present, after which a corpus can be created at once; with a file missing, `model-init` names it and no model service starts; every container restarted at once, the stack is ready again by itself; the embeddings server restarted during the load, no document is lost; memory reserved after both loads and the peak of a 400-chunk batch with questions embedded meanwhile, against decision 8's budget; the map of the reference titles served with every container up; `tests/test_edge.py` holds `env.sample` to the remaining files; the gate passes without the removed tools |

## Stage R3. The first run

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| R3.1 The run policy | `_run_if_due` with the newest sealed batch (decision 13); the parity test that seals eight batches first asks for its runs as an operator does, and asserts of each run what it asserted | 09 §6.2; 05 §7.1; PL-100 | on the rules' fake lookups: behind the newest sealed batch, no run; at it, a run; an epoch of another cause, as before; an open batch holds nothing back; through real jobs: eight batches sealed together give one run, on the eighth epoch; a batch sealed alone still gets its run; an operator's request runs at once behind the newest batch; the parity workflow's tests and the stack tools pass, and the PR names each one that expected a run per epoch |
| R3.2 Default profiles and the readers' list | the setting and its validation at start; `PUT` without `profiles`; role reader on the listing and the record; the generated OpenAPI | 09 §3.2, §6; 11 §6; PL-98 | the setting is refused at start when it lacks a kind a corpus is processed under, and accepted without `summary`; a corpus created without profiles binds the named set, the newest registered of each kind and name; a kind that is not registered is `conflict`, named, and binds nothing; an existing corpus keeps its bindings; a request with `profiles` answers as before, the refusals after a sealed batch included; a reader lists and reads, and still may not create; the edge tool's role table follows |
| R3.3 A load as a job | the migration (the job type's row, the enqueue function, its grant, the submissions' `job_id`, the submissions' titles; ingestion's schema version); `submissions:load` and the submissions' listing; the handler on a second worker thread; the loader takes a submission and its titles, waits on 429, and fails when no title holds a document; the source's address and user agent as settings | 02 §6.5, §7, §9; 10 §5; PL-99 | against a fake source: titles registered under the request's submission, a failing title counted as skipped in the result, the corpus sealed to nothing pending, the result's counts; no title fetched: the job fails; a crash after half the titles, then the retry, ends in the same documents once and one submission, and the source was asked only for the titles still missing; a crash after the last registration and before the seal, then the retry, seals and succeeds; a title the source returns under another title is not fetched again by the retry; a document whose job is cancelled does not hold the load; a wait longer than the lease is survived, and a lost lease stops it within a slice; the loopback requests carry the operator's identity; a second request while one runs is `conflict`, and two at once start one load; the job validates against the job contract; a campaign is refused while a load is unfinished; a document is processed while titles are still fetched; a 429 with a wait is waited, not counted as a try; a lost lease stops the handler within one pause; a reader reads the listing and may not start a load; the edge tool finds both paths at ingestion; the command-line loader's tests pass on the shared functions |
| R3.4 The first-run walk | `tools/compose/first_run.py`: an empty list, the corpus created with the defaults, a load of a few titles from a stand-in source in the walk's own override file, its progress read as the page reads it, a served map; the stack restarted: the corpus listed, no new load job. The parity workflow's stack job runs it; `tools/compose/corpus.py` leaves | 11 §10; PL-98 to PL-100 | **Stage R3 gate**: the walk passes on the stub stack in CI and locally; one run and one pre-warm for the load; after the restart the job count is unchanged |

## Stage R4. The page

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| R4.1 The design and the shell | `style.css` on the reference's tokens, scale and components, as far as the page uses them (decision 15); the font files with their licence, and `font-src 'self'` in the proxy's policy; the top bar, the panes and the right panel around the existing map, search and panels (decision 16); text in place of every icon | 07 §9; 11 §6; PL-101 | node tests: every custom property the sheet and the modules read is defined; every text colour meets a contrast of 4.5 on each surface it is used on, disabled text aside, a reference value nudged where it does not; the markup and the modules hold no `svg` or `img` element and no inline style; the edge tool's policy check follows, and a font file answers without a token; by hand on the stub stack: sign-in, the map, the panels and a summary's stream beside the reference's screens, the screenshots to the owner |
| R4.2 The map's drawing | `draw` takes a palette from the custom properties (decision 17): circles, labels, the selection and search hits in the reference's graph style; a redraw once the fonts have loaded | 07 §9; PL-101 | node tests: the palette has every key the drawing reads; the existing map tests pass with it; by hand: the first labels are in the page's face without a pan; by hand, with screenshots: both levels, a selection, search hits; the PR records what was taken from the reference's graph screen |
| R4.3 The start view | sign-in by token; the corpora's table with states; the offer and its button; the load's progress, its failure and the retry; an unknown corpus in the address leads to the list (decisions 14, 18) | 07 §9; PL-101 | node tests of the view's pure functions (a corpus's row from its record, its newest submission and its status; when the offer and when the retry show; what a refusal shows; progress arithmetic, a finished load with skipped titles reading as complete; the titles file's parsing); a test that `demo/titles.txt` opens with the reference titles in order; the edge tool: the titles file answers without a token, and no other new path does; by hand on the stub stack, with screenshots: an empty database, a load in progress, a corpus opened from the list, a token that may not start the load, a load whose job died |

## Stage R5. Summaries, the README and the gate

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| R5.1 The summary profile's version 2 | the prompt, `context.children`, `context.min_words`, `prewarm.min_size` in the default profile (decision 19); the A/B on the same nodes; the sample of another language and of a mixed node; `docs/reports/mrun-summaries.md` | 06 §3.2, §7.4, §7.5, §12; PL-102 | against the stub: the profile equals the specification's; a community's parts are listed apart from its neighbours, read at its passport's run; its passages come from the parts in turn, no chunk twice, and a community with one part still gets its full number, within the input bound; a chunk below the floor is passed over, and the longest is kept when all are; a node below the size is not pre-warmed, a community counted by its memberships; version 1 rows read as stale under version 2; on the provider, within 180 requests and stopped by the ledger: the report's counts before and after, the prompt's effect apart from the context's, and the language of each answer of the second sample; the texts handed to the owner outside the repository |
| R5.2 The README and AGENTS | the README in five sections (decision 22); AGENTS' layout table cut to the current tree; the roadmap's M-run row and status | PL-95 | every command of the README run as written during R5.3; every path it names exists; the contract check passes |
| R5.3 The milestone gate | a fresh clone in an empty directory, the README's commands only: the model directory, `up` with `models.yaml` and the key, the page; the offer, the button, the 150 titles processed by the stack's models to a served map with summaries; search and a walk to a chunk; the stack restarted in the middle of the load and after it; the volumes removed and the offer back. Times, skipped titles, memory peak, requests against the budget; a milestone-wide review and an over-engineering audit | 11 §10; PL-95 to PL-103 | **M-run gate**: both scenarios of the start page with screenshots; no model request leaves the model services (their network, their variables, their logs); one run, one layout and one pre-warm for the load; the load resumed after the restart in its middle, and no load started by the one after it; `docs/reports/mrun-clone-to-map.md`. Stop for the owner |

Order. Step 0, then Step A, merged before any code. R1.1 and R1.2 at once, beside each other. R2.1 first in its
stage, then R2.2, then R2.4: the two share the model image. R2.3 and R2.5 at any time after Step A. R2.6 after
R2.2 to R2.5. R3.1 and R3.2 at any time after Step A, beside Stage R2; R3.3 after R2.5 (it registers under the
profiles the service now owns); R3.4 after R3.1, R3.2 and R3.3. R4.1 at any time after Step A; R4.2 after R4.1;
R4.3 after R4.1, R3.2, R3.3 and R2.6, which makes the demo list. R5.1 after R2.6 (it runs on the model stack) and
R3.1 (one pre-warm); R5.2 after R4.3 and R2.6; R5.3 closes the milestone. A migration's number follows the merge
order.

If a gate fails, the code is fixed against the criterion; a criterion that cannot hold as written goes to the
owner as a PL row before the gate is run again. No profile value is tuned to pass a gate.

## Existing code each work package builds on

| Work package | Reuse |
|---|---|
| R1.1, R1.2 | `scripts/check.py`, `docs/ssd/tools/check-contract-names.mjs` (the link check), `tests/test_edge.py` |
| R2.1 | the `ig-common` image and its `migrate` service as the pattern of a one-shot; `ig_common.settings` |
| R2.2 | `tools/retrieval/embedder.py` (moved whole), `ig_llm_gateway.stub` (a model server of the package), `tools/retrieval/harness.py` (`vectors`, `recorded`, its threshold), `tests/loopback.py` |
| R2.3 | `ig_llm_gateway.api` (the start-up probe and `ready`), the gateway's tests of rule 1 |
| R2.4 | `ig_entity.extract.load` (offline already), `ig_entity.__main__` (`held`), `tools/parity/fresh.py` and `docs/reports/stage3-fresh-extraction.md` (the comparison and its measure) |
| R2.5 | `ig_common.profiles.register`, `tools/live/profiles.json` (the content, moved), `services/graph/tests/test_profiles.py`, `tests/test_live_tools.py` (the growth profile's pin) |
| R2.6 | `demo.yaml` and `gate.yaml` (the pattern of an override), `ig_ingestion.loader`, `tests/test_edge.py` |
| R3.1 | `ig_coordinator.rules` (`run_due`, `operator_run`, `Lookups.latest`), `tests/test_rules.py`, `tests/pipelinetest.py`, `tests/test_dual_pipeline.py`, `tests/test_analytics_levels.py` |
| R3.2 | `ig_coordinator.api` (`put_corpus`, `_corpora`), `ig_common.http.role`, `tests/test_operations_api.py`, `tests/test_openapi.py`, `tools/compose/edge.py` |
| R3.3 | `ig_ingestion.loader` (`articles`, `load`), `ig_ingestion.api` (`create_submission`, the progress query, `seal_batch`), `ig_common.worker.Worker` (two workers as the entity process runs them), `pipeline.enqueue_document_job` (the pattern), `pipeline_api.jobs_v1`, `tests/test_corpus_loader.py` |
| R3.4 | `tools/compose/edge.py`, `m2.py` (`call`, `epochs`), `.github/workflows/parity.yml` (the stack job), the proxy's image as the stand-in source |
| R4.1 to R4.3 | `web/app.mjs` (the sign-in, the status poll), `api.mjs`, `map.mjs` (`draw` and its constants), `panels.mjs`, `tests/web/*.test.mjs`, `deploy/compose/Caddyfile` (the files route, the policy), `tools/compose/edge.py` (the policy's check) |
| R5.1 | `ig_description.generate` (`context`, `composed`, `valid`), `prewarm` (the selection), `profiles.json`, `tests/test_description_generate.py`, `test_description_prewarm.py`, the request ledger |
| R5.3 | `tools/compose/first_run.py`, the report's pattern of `docs/reports/mdemo-upload-to-map.md` |

## Left out of M-run on purpose

| Item | Arrives with | Why it is safe |
|---|---|---|
| A run without a GPU | a user who needs it: a second small override | the stub stack runs anywhere; the README states the requirement |
| Automatic sealing (IM-28), and with it the bound on a run's wait | Stage 5 | a load and an operator seal; decision 13 names the ceiling |
| The reference's other screens, tabs, dialogs and its rail | a feature of the page that needs one | the page draws what it has (decision 16) |
| An icon set of the project's own | when a control cannot be said in a word | buttons are text |
| Uploading files from the page | when the page gets write features | the API and the command-line loader stay, and the README shows both |
| Another kind of source, or a list chosen in the page | when a second source exists | the endpoint takes titles; only the source's address is a setting |
| A local chat model | the first self-hosted chat server (as M-demo left it) | without a key the map has passports |
| A reader's language for summaries; stop-word lists beyond two languages | the first corpus that needs them | D-2 keeps the passages' language |
| A chunker that keeps headings and formulae out of chunks of their own | Stage 5 (the adaptive chunker) | the summary's context passes such chunks over (decision 19) |
| Half precision or another embedding model | the owner's decision after R2.6's numbers | a new embedding profile and a new sweep, never a silent change |
| Live progress by a stream (`events:stream`) | Stage 10 | the page polls |
| Calibrated profiles, the scale mechanics | Stage 5 | unchanged from M-demo |
| A browser test in CI | when the page has logic a node test cannot reach | pure functions are tested in node; every scenario is walked by hand with screenshots |
| Removing the finished plans and the cited reports | the owner's later choice | they are the specification's evidence |

## Working rules for every PR

- Branches `mrun/wp<n>-<slug>`, each PR against `develop`; dependent branches are built on each other and rebased
  after each merge. A merged migration is never edited.
- Tests first; a hand-made mutant per new rule, each killed by a failing test. The gate before a push, and a scan
  of the branch diff and the PR text for machine paths, private names, the ruled-out brand names and wording that
  is not data-agnostic.
- Per PR an independent read-only review; every comment on an open PR answered in its thread. At the milestone
  gate a full review and an over-engineering audit, fixes, the gate again, then a stop for the owner.
- Documents, code, commits, PR titles and bodies in English; issue text and the README in Ukrainian.
- A removal names in its PR what read the removed thing and what reads it now, or that nothing did.
- Of the visual reference only values and structure are committed: no file of it, no icon path, no name, no
  screenshot of it.
- Models: Qwen3 and GLiNER inside the stack on the host's GPU, after the free-memory checks; Claude Haiku only
  through the gateway's `summary` route, within 300 requests, each phase stopped at its share by the ledger. No
  other model runs. No key and no value of an environment file is printed.
- A service that gains a third-party import gets it in its own `pyproject.toml`, the lock is updated, and its image
  is built and started once before the PR. No module grows past 1,000 lines.
- Compose tests use their own project name and ports and are removed with their volumes; the owner's containers
  and checkout are never touched.

## Verification

| Gate | How it is proven |
|---|---|
| Every PR | `uv run --no-sync python scripts/check.py` against a Compose PostgreSQL; the contract check; CI's gate and parity workflows |
| Stage R1 | the gate and the parity workflow after the removals; a search of the tree for every removed path |
| Stage R2 | the store's tests on generated trees; the retrieval gate's `vectors` check on the stack's server; the fresh-extraction comparison in the image; then `docker compose -f deploy/compose/compose.yaml -f deploy/compose/models.yaml up --wait --build` from an empty volume, the restart, the memory numbers, and the reference titles to a served map |
| Stage R3 | the rules, the operations API and the load job case by case; then `tools/compose/first_run.py` on the stub stack, in CI too, with the restart |
| Stage R4 | the node tests; the edge tool; every scenario of the page by hand, its screenshots beside the reference's screens |
| Stage R5 / M-run | the profile's tests on the stub; the A/B and the language sample within their requests; then a fresh clone, the README's commands and nothing else, the 150 titles to a map with summaries, the two restarts, the empty database again |

## Risks

| Risk | Handling |
|---|---|
| The two models do not fit the card together | measured in R2.6 before R3 and R5 depend on it; the remedies in decision 8's order; the last one is the owner's |
| The driver lends system memory, so an overrun is slow instead of failing | R2.6 reads reserved memory and the batch's time, not only errors |
| The container's library versions give other vectors than the host run's | R2.2 runs the gate's own check before anything is built on them; a failure stops the stage |
| The extractor under the locked versions finds other mentions than recorded | R2.4 repeats the recorded comparison in the image first; a difference beyond the report's measure goes to the owner before R2.6 |
| `sentence-transformers` does not join the lock cleanly | found in Step 0; the server then calls `transformers` itself, and the same check decides (decision 6) |
| The model image fills the disk, or its first build is slow | Step 0 prunes; one image for both processes; the `Dockerfile` caches the lock's wheels across builds |
| The locked `torch` build does not match a user's driver | the README states the driver the lock needs; the free-memory check fails with a message, not a trace |
| Links or line endings of a model directory on another host | plain folders only; `model-init` copies by content and the manifest decides |
| The article source limits or refuses 150 requests | the pause and the wait on 429; skipped titles are counted in the job's result and shown; the gate reports them |
| A load is interrupted, or a machine has no route to the source | the job is retried by the queue and registers nothing twice; a job that ends with no title holding a document fails, and the page shows the dead job with its retry |
| The embeddings server alone restarts in the middle of a load, while ingestion stays up | a document job that meets the route away goes back unspent and the workers wait for the route (decision 7; R2.3's case); R2.6 restarts the embeddings server during its load and reports that no document was lost |
| The run policy holds a run back when it should not | R3.1's cases on real jobs; an operator's `analytics:run` runs at once; the page shows batches against epochs |
| The default profiles name a profile that is not registered yet | `PUT` answers `conflict`, names the kind and binds nothing; the page shows it and the button stays |
| Version 2 of the prompt reads worse | the A/B on the same nodes runs before the merge; version 1's text is in the history |
| The copied design carries its source's identity | decision 15's list of what is not taken; no asset of the reference in the tree; the deny list of the diff scan; the owner's look at R4's screenshots |
| A font's licence | both families are under the open font licence, whose text is committed beside the files |
| A removed file was someone's input | each removal names its readers; everything stays in the history at M-demo's merge |
| The key or corpus text reaches the repository | as in M-demo: the key only in the gateway's environment, samples outside the repository, the diff scan; a rendered configuration only with a placeholder key |

## Design review of 2026-12-10

An independent read-only review of the first draft against the code. What it changed, and what was not taken.

| Finding | Disposition |
|---|---|
| The label encoder is read at the cache's `main` reference, a hub cache differs by operating system, and a new volume is not the service user's | taken: plain folders, `model-init` builds the layout and the reference, the image makes the directory (decisions 3, 4) |
| A gateway whose probe met a loading model stays not ready for good | taken: decision 7 and R2.3 |
| The locked model stack never ran the extractor; a memory cap alone ends in a dead job | taken: R2.4 repeats the recorded comparison; the remedies' order in decision 8 |
| Profiles added to a `profiles.json` break tests and tools that read one profile per kind | taken: `live.json` (decision 9); the summary profile is replaced in place (decision 19) |
| The run policy breaks the parity test that seals eight batches first; an epoch of another cause carries a lower marker | taken: the guard reads only cause `batch`; the test asks as an operator (decision 13, R3.1) |
| A cap on the epochs a run may wait | not taken: nothing seals without a person or a load in this version, and a cap below a load's batch count brings the paid pre-warms back; it arrives with automatic sealing |
| A load at a new path would not reach ingestion; the loader opens a submission per run and succeeds empty | taken: `submissions:load`, the request's submission, a run with nothing registered fails (decision 12) |
| Two model images do not fit the host's disk | taken: one image (decision 5) |
| A threshold of 0.9999 for the vectors | not taken: the retrieval gate's own rule and number are used, with the minimum reported (decision 6) |
| The README must say what leaves the machine and what it costs | taken: decision 22 |

## Owner's review of 2026-12-10

The owner's review of the second draft, each finding checked against the code before it was folded in.

| Finding | Checked | Disposition |
|---|---|---|
| MR-01 An empty key line reads as set; the model image is built twice | the sample file has the key's line; no service shares an image name today | taken: the substitution that reads empty as unset, three states tested; one image name, one build (decisions 5, 10; R2.6) |
| MR-02 After a restart workers claim before the models are loaded; `up --wait` may return before profiles are registered | ingestion's worker claims from its first second, and a document job has three tries a few seconds apart; every probe already reads `/ready`, and the entity process registers before its listener | taken: workers claim only when the service is ready; registration before the listener stated for ingestion too (decision 7; R2.3, R2.5) |
| MR-03 A fourth repository for the extractor's text encoder; the embeddings server's idle cache | the extractor's configuration embeds both encoders' configurations, and the host's cache, which the offline runs used, holds no such repository | the premise does not hold, the check is kept: Step 0 loads from a fresh directory before the manifest is fixed, and R2.4 from a volume of only the manifest's files; the cache is released from the start (decisions 6, 8) |
| MR-04 The job's contract fields, two requests at once, skipped titles, a dead load without a way back | the catalogue's columns; registration takes a lock per corpus; the loader waits on registered documents only and prints a skipped title to its error stream; campaigns count every unfinished job but a document's | taken: PL-99's row, the lock and `job_id`, skipped titles in the result and in the progress, the retry button (decisions 12, 14, 18; R3.3, R4.3) |
| MR-05 An open batch must not hold a run back | the plan reads the sealed event, not the batches' view, and the draft did not say so | taken as wording and as a test case (decision 13; R3.1) |
| MR-06 No passage when every chunk is below the floor; the unit of the pre-warm's floor; the A/B's driver after the removal | the pre-warm ranks a community by memberships and a concept by member count; a community's children are already in the context, among the neighbours; `--model` was listed for removal | taken: the longest chunk kept, the unit named, the parts apart and read at the passport's run, `--model` kept as the driver (decisions 19, 20; R2.6, R5.1) |
| MR-07 Contrast of the muted text, fonts and the canvas, a stale corpus in the address | the reference's third text step passes on the panes and is at the limit on the tinted header | taken: the test names the pairs used and exempts disabled text; a redraw when fonts load; an unknown corpus leads to the list (R4.1 to R4.3) |
| Second pass: a document job still dies when the embeddings server goes away after a good start, since both readiness checks latch | the worker's readiness returns true for good once it has passed, and a job has three tries a few seconds apart | taken: the job goes back unspent and the readiness is cleared; the "only if R2.6 sees it" wording is gone (decision 7; R2.3, R2.6) |
| LB-01 A cleared readiness against a gateway that still calls itself ready makes a claim-and-give-back loop; navigation latches search off | the worker loop claims again at once after a job it ran, and the route check reads the gateway's static routes | taken: the gateway marks a route unprobed when its backend goes away, and ingestion's readiness follows the gateway's (decision 7; R2.3). Not taken for navigation: it checks the route at every search and falls back to lexical for that search only |
| LB-02 The base file's build section of the entity service survives the override; commands; the gate's live check alone has no embeddings server | every service has a build section in the base file and its command from Compose | taken, by the same build section on both services under one name instead of a reset, which would leave one service waiting for an image another builds; the gate's live check is laid over `models.yaml` (decision 5; R2.6). The entity process stays on its database's network: its proof of no download is its variables and its log |
| LB-03 One passage per part starves a community with one or two parts; a mixed node's language | the context takes six chunks, and a chunk can be a representative of more than one node | taken: passages in turn across the parts, each chunk once, topped up from the community's own; D-2 read as the language of most of the passages (decision 19) |
| LB-04 A resumed load fetches again what is registered; a long wait against the lease; the loopback's identity; an empty user agent line | the loader registers under the title the source returns; the worker renews its lease by a heartbeat of its own | taken: a retry fetches only titles without a document, waits are sliced, the identity headers and the default are stated (decision 12; R3.3) |
| LB-05 The reports R1.2 removes are not named; `summary` in the validator; the progress bar under the page's policy | five reports are linked from no specification, and four of them are named by files that stay | taken: R1.2 names what goes and what stays; `summary` may be absent; the native `progress` element (R1.2, R3.2, R4.3) |

## Open for the owner (not blocking)

- **The demo list's size.** 150 titles, as chosen. A list of 200 would need 50 new titles, which are the owner's to
  name.
- **The page's typefaces.** The reference's two own typefaces are not copied: they point to its makers and their
  licence is not the repository's. The plan uses the open-licence family of the reference's monospace. Say so if
  the system's fonts are preferred (no font file, no change to the policy), or if the owner holds a licence that
  allows the originals in a public repository.
- **How far the copy goes.** The page's own parts in the reference's design; no rail, since it holds only icons;
  no screen of the reference the page has no use for.
- **A machine without a GPU.** Not served by this milestone; say so if it should be.
- **The memory budget.** If R2.6 finds the card too small for both models at float32 after the remedies, the choice
  between a longer load and half precision with a new sweep is the owner's.
- **Three looks by eye:** the page beside the reference (R4), the summaries before and after (R5.1), the whole
  first run (R5.3).
- **`.cursor/`** stays as the owner's; say so if it should go.
- **The finished plans and cited reports** stay; removing them later is one docs PR that rewrites the
  specification's links.
- Carried from M-demo: the epic and the milestone to close; Stage 5's claims.
