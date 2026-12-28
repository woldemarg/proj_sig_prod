# Lifelong demonstration — plan

> Milestone E1 moved the set to `evals/demos/lifelong/set/`, its scenario beside it and a run's records to `evals/runs/`
> ([plan](evals-and-demonstrations.md), E1.7); `lifelong.py` takes the run's folder in place of its name.

## Context

The first-run demonstration (README §4) loads 150 article titles in one go: it shows a map appearing, not a graph
that keeps growing while the subject, the genre and the language of its documents change. Adaptive centring (S2,
[plan](adaptive-centring.md)) made the second case the default stack's, and this demonstration records it: every
text the earlier experiment rounds saved, loaded from local files in fifteen named acts, one batch an epoch, with a
frame of the map and a statistics file for every epoch, so the frames can later be joined into an animation.

Issues: #327 (the set, the scenario and the recorder), #328 (the recorded run and its
[report](../reports/lifelong-demo.md)).

Nothing in it calls a public source. The texts, their titles, the frames and the step files carry topic words, so
they stay in one git-ignored folder (`/corpora/`) and never enter the repository; the repository holds the tools,
the scenario by codes, and the report's aggregates.

## The set

`corpora/lifelong-<date>/`, ignored by git and by the image builds:

```
manifest.json            the scenario's hash, the cap, the acts, every document in load order (id, act, wave,
                         genre, topic, language, title, sha256, characters, chunks), the retirement's ids
texts/<act>/<id>.txt     each text as the ingestion worker reads it; <id> = <nnnn>-<genre>-<topic>-<language>
runs/<run>/              a run's step files, frames and tables
```

- **Built once** by `lifelong.py build` from the saved pools, each given as `--pool <code>=<folder>`: a genre's texts
  named `<number>-<topic>-<language>.txt`, at any depth. After that the folder is self-contained: a run reads only
  it. Two builds of the same pools give the same bytes.
- **Every saved text is in the set.** A text no act selects, or two acts select, stops the build before anything is
  written. A text whose normalised bytes repeat an earlier one is dropped.
- **Titles** come from the manifests under `--titles` (JSON lists of rows with `sha256` and `title`), found by the
  saved bytes' hash, else the file's stem. They are unique over the whole set, since a retirement finds its
  documents by title: a repeated title gets its language, one still repeated its genre and topic, then its id; the
  build fails if two are still equal.
- **`topic`** is `<genre>-<topic>`: the pools reuse topic codes.
- **`chunks`** is counted with the product's own splitter under the `multilingual` chunking profile
  (`ig_ingestion.splitter.split`, 960 / 128 characters), on the text as the worker normalises it.

The pools of 2026-12-20 give 3,219 documents (22 repeated files dropped), 48,846 chunks and 29.9 million
characters: genre `g0` holds 36 topics in three languages, ten documents a topic and language; `g1`, `g2` and `g3`
eight topics each, mostly in English.

## The scenario

[`scenario.json`](../../evals/demos/lifelong/scenario.json), by codes only. An act is a selector (a genre, its
topics, its languages), an order (`topics`: topic by topic; `mixed`: one document of each topic-and-language group in
turn) and one sentence on what it shows. The last act retires every second document of a genre, by topic and
language; it is the only retirement and must be last.

Each act is cut into **waves of at most `cap` (900) chunks**, the manifest's counts, under the stack's seal
(`IG_INGESTION_SEAL_MAX_CHUNKS`, 1,000 under `models.yaml`), so a wave's only seal is its own and a wave is one
batch and one epoch. A wave never crosses an act; a document larger than the cap is a wave alone.

| Part | Act | Arrives | Documents | Chunks | Waves | It shows |
|---|---:|---|---:|---:|---:|---|
| I. Islands | 1 | `g0` t01, en | 10 | 662 | 1 | one genre, one topic, one language: the first island |
| | 2 | `g0` t02, en | 10 | 216 | 1 | a wholly new topic: a second island beside the first |
| | 3 | `g0` t03–t06, en, mixed | 40 | 1,386 | 2 | documents of several topics at once |
| | 4 | `g0` t01, uk + ru | 20 | 592 | 1 | one topic again in two new languages: it should join its island |
| | 5 | `g0` t02–t06, uk + ru, mixed | 100 | 2,056 | 3 | the other topics in the new languages: the Cyrillic mean starts to learn |
| II. The genre widens | 6 | `g0` t07–t18, all languages | 359 | 7,830 | 9 | twelve new topics, one at a time: new islands, the old ones stay |
| III. One language, new genres | 7 | `g1` t01–t08, en, mixed | 223 | 4,533 | 6 | a new genre: the Latin mean moves |
| | 8 | `g2` t09–t16, en, mixed | 179 | 4,266 | 5 | a third genre |
| | 9 | `g3` t17–t23, en, mixed | 601 | 3,390 | 4 | many short documents of mixed topics |
| IV. Other languages on known ground | 10 | `g1` t01–t08, ru + uk, mixed | 124 | 4,580 | 6 | a known genre in new languages |
| | 11 | `g2` t09–t16, ru + uk, mixed | 178 | 4,370 | 6 | the same for the third genre |
| | 12 | `g3` t17–t23, ru + uk, mixed | 636 | 3,539 | 4 | mixed topics and languages together |
| V. Focus and return | 13 | `g3` t24, all languages | 201 | 964 | 2 | one topic alone after the mix: one island grows, not the map |
| | 14 | `g0` t19–t36, all languages, mixed | 538 | 10,462 | 12 | back to the first genre with topics never seen |
| VI. Forgetting | 15 | every second `g1` document retired | −170 | | 1 | subtraction: memberships fall, the means move back |

The counts are the 2026-12-20 build's; another build prints its own in its manifest.

## The recording

```
IG_API_TOKEN=<an administrator's> IG_ADMIN_DATABASE_URL=<…> COMPOSE_PROJECT_NAME=<…> [IG_BROWSER=<a browser>] \
  uv run python tools/compose/lifelong.py run <API URL> <corpus_id> <set folder> <run name> [--minutes 60]
```

`run` creates the corpus with the deployment's default profiles (`PUT`, idempotent) and drives `waves.load` with the
manifest's waves (`loader.Document`s whose external id and title are the manifest's) and the retirement by titles.
Each step waits for its documents to be processed and then for the run on its batch to be served; its waits together
take at most `--minutes`, and a step not served by then stops the run. `COMPOSE_PROJECT_NAME` names the stack whose
gateway counts the tokens. A run folder belongs to one manifest and corpus (`set.json`); a re-run resumes at the first
step without its file, and the loader registers nothing twice.

`waves.load` takes `each`, a callable that `settled` runs on the served epoch **before** it writes the step's file,
its result stored in the file. The recorder's `each` takes the frame first; a step whose frame or reads fail writes no
file and is taken again by the next run.

**The step file is the epoch's statistics file** (`runs/<run>/wave-<n>.json`, `retirement.json`). Beside what
`settled` reads (the epoch, the status, the health report, the map's top level), `statistics` holds, flat:

| Keys | What | Read from |
|---|---|---|
| `act`, `epoch`, `batch`, `seal_to_run_seconds` | the step; seconds from the batch's seal to its run's end | the epoch item |
| `arrived.*`, `corpus.*` | documents, chunks and characters of the wave (negative for a retirement) and of the current corpus, by genre and language | the manifest less the retired |
| `tokens` | the gateway's `ig_gateway_tokens_total` for the caller `ingestion`, as the counter stands | `demo.metrics` |
| `counts.*` | the epoch's counts: concepts, memberships, anchors, `RELATED_TO` and co-mention pairs | `graph_api.epochs_v1` |
| `shape.single`, `shape.top10` | the share of active concepts with one membership; the ten largest concepts' share of memberships | `graph_api.concepts_v1` |
| `run.*` | `changed`, the lineage counts, communities and shares by level, modularity, resolutions, the run's seconds | `analytics_api.runs_v1.metrics` |
| `<layer>.<marker>` | every health marker, the centring's (`centring_shift_count`, `centring_prior_weight`, `centring_pending_drift`) among them | the health report |
| `labels.*` | AMI and purity of level 1 and level 2 against topic, genre and language; `chunks`, `left_out`, `documents`; `language_split` | below |
| `frame` | the frame's file name, or none | `frame.mjs` |

**The labels, exactly.** One entry a current chunk (`ingestion_api.chunks_v1`, sealed and not retired). Its labels
are its document's: `chunks_v1.document_id` → `documents_v1.external_id`, the manifest's id. Its concept is its
strongest membership in `graph_api.chunk_concepts_v1`, the lower id on a tie, as `topology.strongest` takes it; its
level-1 group is that concept's community in the served run, its level-2 group that community's parent. A chunk
without a membership, or whose concept the run holds in no community, is counted in `left_out`; `documents` counts
the current chunks' documents, so a document the stack failed is not among them. A labelling with one value in the
current corpus gives no number. `language_split` is measured inside each topic the corpus holds in more than one
language at that step: level 1's AMI against language over the topic's chunks, then the topics' mean weighted by their
chunks. It is 0 when a topic's languages share its groups and 1 when each of its groups holds one language, whatever
the topics' language mixes; one AMI over all those chunks would read above 0 with no split, since groups that follow
topics still tell their mixes apart.

**The tokens, exactly.** The gateway counts the tokens the embedding model reports for the chunk texts, so the
characters two neighbouring chunks share are counted in both, and the counter starts at zero with the gateway. The
run folder's `set.json` keeps the counter as the run began, and `table` counts from it.

**The frame.** `node tools/compose/frame.mjs <page URL> <corpus_id> <epoch> <out.png>` opens the map's page in the
browser `IG_BROWSER` names (Chromium family), headless with its own profile folder at 1600 × 1000, the token set in
the session before the page's script runs. It saves the page once two looks a second apart are both ready and their
captures equal: the status line reads `map at epoch <N> of <N>`, the fonts are loaded and no request has been in
flight for two seconds. Not ready in two minutes, it fails, and the step is retaken. The profile folder is removed
after the browser closes; one that a file is still held in (a scanner, say) is named on the error stream and left, and
the frame stands. Without `IG_BROWSER` the run
records statistics only. The page has no animation, but the navigation service packs the top level again for every
run, largest first, so an island can change place between frames: `moved` measures it.

## The tables

`uv run python tools/compose/lifelong.py table <set folder> <run name>` writes, beside the step files:

**`acts.md`**, the table to show: one row an act, read at its last epoch, and the definitions under it.

| # | Column | From |
|---|---|---|
| 1 | Act: what arrived | the scenario |
| 2 | Corpus: documents · tokens read, millions | `labels.documents`; the gateway's counter |
| 3 | Graph: concepts · `RELATED_TO` pairs | `latent.concepts`, `latent.related_edges`: the served run's active concepts and the pairs between them |
| 4 | Map: domains (level 2) · groups (level 1) | `supergraph.communities_l2`, `supergraph.communities_l1` |
| 5 | Largest domain, % | `supergraph.share_max_l2` |
| 6 | Single-membership concepts, % | `shape.single` |
| 7 | Topic purity of the groups, % | `labels.l1.topic.purity` |
| 8 | Language split, % · centring moves | 100 × `labels.language_split`; `latent.centring_shift_count` |

- **Tokens read** is cumulative: the tokens the model reported since the run began, a fall of the counter counted as
  a restart from zero. A retirement lowers the documents, not them.
- **Topic purity** rises as groups get smaller, so it is read with column 4; the chance-corrected AMI is in
  `epochs.csv`.
- **Corpus: documents** are the current chunks' documents in the database: a failed or retired one is not counted.
- **Graph** counts the served run's active concepts and the pairs between them: a concept a retirement left without
  a chunk is not among them, though the epoch's `counts` still hold it.
- **Language split** is 0 when a topic's languages share its groups and 100 when each of its groups holds one
  language; a dash means no topic is held in two languages yet.

**`epochs.csv`**: everything, one row a step, for charts and captions: `step`, `tokens_read`, `moved` and every
statistic above. `moved` is the median distance the communities of the map's top level present in two consecutive
steps travelled, as a share of the map's diameter (a community keeps its id between runs).

## Running it

1. Build the set once (`build`, above).
2. Bring up a Compose project with `models.yaml` and the default embedder and extractor, both on their remote servers;
   no chat key is needed (the captions are top terms).
3. Rehearse part I (acts 1–5) with `--minutes 10`: the same resumable run. If act 1's run is not served, acts 1 and
   2 merge into one act and the set is rebuilt; if the tokens' counter does not rise, column 2 reports characters; a
   second frame of the newest epoch from a fresh page must equal its file.
4. Run the rest with the default deadline, then `table`.

The run's controls, read from the step files before a number is quoted: every step's epoch holds exactly one new
batch and has its file and frame; the last epoch's current chunks equal the manifest's less the failed and the
retired; `counts` agree with the health report at every wave's step, and after a retirement exceed it by the
concepts the retirement left without a chunk and their pairs (the epoch counts every concept the growth run holds,
the health report the active ones, which is why column 3 reads the report); the chunks the labels leave out are
reported.

## Left out on purpose

- Loading local files from the page's button; a pause between acts (a run stops and resumes at any step).
- A layout that keeps an island's place between runs (a navigation change; `moved` measures the need).
- Joining the frames into an animation: they are same-size PNGs named by epoch.
- Summaries from the chat provider, the Gemini stack, a comparison under static means.
