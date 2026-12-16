# Demo L3: multilingual entities (L3.7, the milestone gate)

Question ([plan](../plans/demo-l3.md), L3.7 and «Verification»; [12 §2](../ssd/12-implementation-roadmap.md)): on a
fresh stack with models and the default profiles, do the forty probe texts in three languages reach a map, and do the
numbers stand within the plan's margins of the probes' ([probes](demo-l3-probes.md))? Does the README's demonstration
still run with the new extractor, and the first run on the stub stack?

## Verdict

**The gate fails one margin, topic purity. The owner accepted the gate as it stands on 2026-12-16.**

- The forty texts reached a served map with no failed job and no truncated chunk. The first map came 1 min 30 s after
  the load started, and the corpus settled at 5 min 16 s.
- Extraction against the annotation is at or above the probe's on every language (strict F1: Ukrainian 0.570 against
  0.542, Russian 0.587 against 0.578, English 0.734 against 0.729). The entity counts after normalisation are within
  4 % of L3.2's, against a margin of 10 %.
- Case forms of one name are one entity: 435 Ukrainian and Russian entities hold 1,044 case forms, and a question in
  any of these forms names its entity. Through the API, a question in another case form does not bridge through the
  name it holds, in 44 of 44 questions. These show that the resolver and the search agree; that the joins are right
  rests on L3.2's judged sample, whose 60 joins the stack's keys make as the probe did.
- No shown passport term holds a stop word, in any of the three languages.
- The images build and the stack starts without fetching a model or a dictionary.
- The README's demonstration ran with the new extractor: 150 titles, none skipped, the first map after 1 min 24 s, the
  whole load and its pre-warm in 15 min 11 s. `tools/compose/first_run.py` passed on the stub stack at its second
  try; the first failed at the restart, on a race older than this milestone ([The stub stack](#the-stub-stack)).
- **Topic purity fails its margin.** The vectors' neighbours are as in the probe, but the map's communities are fewer
  and less pure. Level 1 has 18 communities with purity 0.738, against the probe's 64 with 0.846. Level 2 has 15
  with 0.575, against 60 with 0.846. The margin is 0.05. The grouping verdict is unchanged («mixed»), and the
  chance-corrected measure holds at level 1 (`AMI_t` 0.516 against 0.504) but not at level 2 (0.375 against 0.544).
  A control on the same code with the previous extractor keeps the probe's map (58 and 56 communities, purity
  0.819), so the cause is the entity layer: mainly the multilingual extractor's denser layer, with a smaller share
  from L3.4's lemma forms ([Grouping](#grouping)).
- 69 Claude Haiku requests: 41 for the gate corpus, 28 for the demonstration.

## Acceptance criteria

| Criterion (#239) | Result | Where |
|---|---|---|
| The forty texts reach a map with no failed document and no truncated chunk | holds | [The forty texts](#the-forty-texts-to-a-map) |
| Case forms of a name are one entity; the bridge search finds them by the form in a question | holds | [Case forms and the bridge](#case-forms-and-the-bridge) |
| Entity count after normalisation, precision and recall: within the plan's margins of the probes' | holds | [Extraction](#extraction-against-the-annotation), [Entities](#entities-before-and-after-normalisation) |
| The grouping measure no worse than #242's verdict under the same embedder | the verdict holds («mixed»); topic purity falls by more than the plan's 0.05 at both levels, and level 2 groups more by language than by topic | [Grouping](#grouping) |
| Passport terms in three languages hold no stop word | holds | [Passports](#passports-in-three-languages) |
| Building the images and starting the stack fetch neither models nor dictionaries | holds | [Offline](#offline) |
| No texts, topic words or machine paths in the report | holds: aggregates only; the texts, the annotation and the per-name outputs stay outside the repository | — |
| Gate and parity green; chat requests in the ledger outside the repository | the full gate at this PR's head, which fixes the review's findings, and at #259's; CI on this PR; 69 requests recorded | [Requests](#requests) |
| The milestone's review done; a stop for the owner | done; the owner accepted the gate as it stands | [The milestone review](#the-milestone-review), [Grouping](#grouping) |

#247 (the summary context in characters, L3.5b) did not wait for the gate: it merged as PR #253.

## How it was run

- One host with one 8 GB GPU, Docker with Compose on Windows 11 with WSL 2.
- The branch of L3.6 (#259), which carries every L3 change: L3.4's lemmas and L3.5a's stop words (merged), L3.3's
  extractor (#257) and L3.6's chunking (#259).
- A fresh Compose project with models (`compose.yaml` and `models.yaml`): every volume removed, every image rebuilt.
  The environment file names a project, ports and the chat provider's key of its own.
- A corpus created without profiles binds the defaults: `chunking:multilingual` (960 characters, overlap 128),
  `extractor:multilingual`, `embedding:gemini` and `growth:gemini`, the `demo` analytics profile, and `summary`.
- The forty probe texts (four topics of ten, each with four Ukrainian, three Russian and three English texts) were
  loaded from a folder by the loader's directory mode (`python -m ig_ingestion.loader … --directory`), which the
  automatic sealing turned into batches as they were ready.
- A topic, here as in L3.1b, is one of the four subjects of the probe's texts; the map's nodes are concepts and
  communities.
- The measures read the database after the corpus settled: the map served on the last epoch, and no job queued or
  running. The probes' rules are applied unchanged: strict and relaxed F1 by `forms.canon` against the 24 annotated
  chunks of L3.1a; entity keys counted per language as in L3.2; the grouping measures of L3.1b.

## The forty texts to a map

| | |
|---|---|
| Documents | 40, all `ready` |
| Chunks | 2,278 (Ukrainian 792, Russian 525, English 961); the longest 959 characters |
| Batches, epochs | 7 and 7 |
| Runs, layouts, pre-warms | 4 (on epochs 1, 2, 6 and 7), 3, 1 |
| Jobs that did not succeed | 0 |
| Chunks extracted; truncated | 2,278; 0 |
| Mentions | Ukrainian 5,444, Russian 3,472, English 6,975 |
| Concepts and communities | 574 concepts; 18 communities at level 1, 15 at level 2 |

| Step, from the load's start | Time |
|---|---:|
| `up --wait` on empty volumes, the 25 model files copied | 4 min 45 s (before the load) |
| First map served | 1 min 30 s |
| All forty documents ready | 2 min 2 s |
| Last epoch | 4 min 32 s |
| Last layout | 4 min 59 s |
| Pre-warm done, the corpus settled | 5 min 16 s |

Extraction took 84 s over the seven batches (4.8 to 18.2 s each) and growth 244 s (2.6 to 66.9 s each).

## Extraction against the annotation

The annotation's 24 chunks were cut at 1,024 characters in the probe; the stack cuts at 960. Each annotated chunk is
therefore matched by its place in its document: the mentions of every stack chunk whose span falls inside the
annotated chunk's range count for it. Where two overlapping stack chunks both cover a name, it counts once. The
probe's arm C is rescored with the same `forms.canon`, which L3.4 changed. A second window can only add to recall,
so the same scores were taken from one window alone, each mention counted only from the chunk whose own span, up to
the next chunk's start, holds its start: the numbers are the same.

| Language | Strict F1 (P / R), gate | Strict F1 (P / R), probe C | Relaxed F1, gate / probe | Margin −0.05 |
|---|---|---|---|---|
| Ukrainian | 0.570 (0.763 / 0.455) | 0.542 (0.750 / 0.424) | 0.570 / 0.542 | holds |
| Russian | 0.587 (0.761 / 0.478) | 0.578 (0.776 / 0.460) | 0.598 / 0.589 | holds |
| English | 0.734 (0.802 / 0.676) | 0.729 (0.835 / 0.647) | 0.777 / 0.773 | holds |

The annotator is the agent that runs the milestone, as in L3.1a. All 24 annotated ranges match the stack's document
text.

## Entities before and after normalisation

Distinct keys mentioned in each language's chunks. «Before» is the surfaces' `forms.canon`, as L3.2's N0; «after» is
the stack's entity keys (lemmas for Cyrillic words, dates and products excepted), as L3.2's N2.

| Language | Before, gate | Before, probe | After, gate | After, probe | Change of «after» | Margin 10 % |
|---|---:|---:|---:|---:|---:|---|
| Ukrainian | 3,822 | 3,672 | 3,456 | 3,325 | +3.9 % | holds |
| Russian | 2,325 | 2,270 | 2,091 | 2,034 | +2.8 % | holds |
| English | 3,908 | 3,826 | 3,908 | 3,826 | +2.1 % | holds |

The stack's counts are a little higher because its chunks are 960 characters, not the probe's 1,024: 7 % more chunks
and overlaps give the extractor more windows. Normalisation removes 9.6 % of the Ukrainian keys and 10.1 % of the
Russian, as in the probe (9.4 % and 10.4 %).

## Case forms and the bridge

- 435 Ukrainian and Russian entities were mentioned in two surfaces or more, 1,044 surfaces in all. Each is one entity.
- A question in any of these surfaces names its entity: for each of the 1,044 surfaces, the question's word grams,
  as the bridge search computes them (`forms.word_grams`), hold one of the entity's forms.
- These two counts check that the resolver and the search agree, not that a join is right: the surfaces are grouped
  by the resolver's own key and matched with the search's own grams. Whether a join is right is L3.2's judged
  sample. The stack's resolver keys its 60 drawn joins as the probe did, so its verdicts stand: none false in
  Ukrainian, 3 of 30 in Russian.
- Through the API, on a sample of 26 such entities with a bridging name, a window of a chunk that names the entity was
  asked as a question twice: without the name, and with the name in each of its case forms. Without the name, 15 of
  the 26 questions bridged through the entity. In the 44 questions with a case form of those 15, none did. The
  search took the name in the question as the name, whatever its case.

## Grouping

The gate and the control below hold the same 2,278 chunks of 960 characters under the same embedder (`gemini`), and
each chunk's vector equals its twin's. The probe's G-960, on the same chunks and embedder, is no longer on the stack;
its neighbour measures agree with both to the third decimal (`s_topic` 0.913, `X` 0.428). The maps differ.

| Corpus | Extractor | Level 1: communities, `T`, `L`, `AMI_t`, `AMI_l` | Level 2: communities, `T`, `L`, `AMI_t`, `AMI_l` | Verdict |
|---|---|---|---|---|
| G-960, the probe (L3.1b) | `parity` | 64, 0.846, 0.814, 0.504, 0.342 | 60, 0.846, 0.688, 0.544, 0.270 | mixed |
| Control, this code | `parity` | 58, 0.819, 0.750, 0.528, 0.327 | 56, 0.819, 0.670, 0.544, 0.265 | mixed |
| The gate | `multilingual` | 18, 0.738, 0.759, 0.516, 0.361 | 15, 0.575, 0.759, 0.375, 0.417 | mixed |

- **The margin fails.** Topic purity (`T`) falls by 0.108 at level 1 and by 0.271 at level 2. The plan's margin is
  0.05.
- **The cause is the entity layer.** The control is the same forty texts on the same stack and code, with only the
  extractor profile changed back to `parity`. It stays within 0.03 of the probe at both levels. The multilingual
  extractor finds entities in the Cyrillic texts that the previous model missed: 9,205 entities against 6,844. A
  run's edges between concepts add a term for the bridging anchors the concepts' chunks share (05 §3). The gate's run
  has 1,931 bridging anchors against 1,359, and 12,773 edges against 8,159. Of those edges, 12,205 have only the
  entity term, against 7,589. Anchors whose chunks span more than one topic number 282 against 133, and dates
  account for most of the growth: 164 against 35. The denser layer joins concepts into fewer, larger communities.
  A script outside the repository reads these counts from the database.
- **The extractor's share and L3.4's.** The control and the gate share L3.4's rules, so they cannot separate the two.
  Offline, on the probe's mentions of L3.1a (1,024-character chunks), the entities whose chunks span more than one
  topic number 353 with the previous model's mentions and 610 with the multilingual model's, under the rules before
  L3.4. Under L3.4's rules they number 383 and 676. The extractor is the larger cause; L3.4 adds about a tenth, most
  of it Cyrillic dates (109 to 143 with the multilingual model's mentions). A date's key keeps its case form, but
  its registered form is lemmatised, so it links the chunks of every case form.
- **What holds, and what does not.** The verdict by the registered rule, which reads level 1, is «mixed» in all
  three runs. `AMI_t`, which corrects for the number of communities, holds at level 1. At level 2 the gate's map
  groups more by language than by topic (`AMI_l` 0.417 against `AMI_t` 0.375); the control's level 2 does not (0.265
  against 0.544).
- **The owner's decision (2026-12-16): the gate is accepted as it stands.** The margin was set for the chunk size,
  and the registered verdict and level 1's `AMI_t` hold. The choices not taken stay open for later: a change to the
  entity layer's weight, such as dates in the name layer, or to the analytics profile's resolution for a denser
  layer, both calibration (05 §3.1); and a change of code, keeping the forms of `date` entities out of the lemmas, as
  their keys are.

## Passports in three languages

- Of the 4,855 terms the passports show, none holds a word of the bound passport profile's stop lists (English,
  Ukrainian, Russian). Of the 97,810 terms stored per node, 15 do. Each is a content word whose lemma is spelt like a
  stop word, which PL-116 counts on purpose.
- Concepts whose chunks are two thirds or more in one language:

  | Language | Concepts | Terms shown | With a stop word | Names shown | Two names of one key |
  |---|---:|---:|---:|---:|---:|
  | Ukrainian | 222 | 1,776 | 0 | 921 | 2 |
  | Russian | 134 | 1,072 | 0 | 550 | 0 |
  | English | 209 | 1,671 | 0 | 868 | 0 |

  The two Ukrainian cases are one pair of names labelled `product`, shown on two concepts. A product's key keeps its
  case forms by L3.2's rule.

## Summaries' language

An observation for the owner's question on the language of summaries (plan, «Left out»), not a change. The rule in
force writes a summary in the language of its excerpts, judged by script. Counted, by a script outside the
repository, over the 27 fresh summaries the corpus held after the gate (the pre-warm's and those the page asked
for): a concept's chunks are its memberships, a community's its concepts'; a summary's language is its script and,
in Cyrillic, the letters only one of the two languages uses.

- Concepts and communities in one language (two thirds of their chunks or more): 18 of 18 summaries are in that
  language (11 English, 4 Ukrainian, 3 Russian).
- Mixed nodes: 4 of 9 are in the majority language, 2 Ukrainian-majority concepts are in English, 2
  Ukrainian-majority communities are in Russian, and 1 mixes the two Cyrillic alphabets. The rule cannot tell
  Ukrainian from Russian (06 §5).

## Offline

- **The build.** No line of the build's log fetches a model. The hub's client library is installed from the lock.
  The lemmatiser's dictionaries for Ukrainian and Russian are packages in the lock, installed into the images.
- **The start.** `model-init` copied the 25 model files from the host's folder into the volume. The extractor runs
  with the hub's offline variables, and its log holds no request. Its two lines that name the hub are a deprecation
  warning and the tokenizer warning that L3.3 records.

## The demonstration

The README's section 4, run by the page's own calls on the same stack, with the default profiles:

| | |
|---|---|
| Titles | 150, none skipped; 10,227 chunks, none truncated |
| Batches, epochs, runs, layouts | 28, 28, 27, 23 |
| Pre-warm | 1, of 28 summaries |
| Jobs that did not succeed | 0 |
| Communities | 126 at level 1, 120 at level 2 |
| First map | 1 min 24 s after the corpus was created |
| Last layout; pre-warm done | 14 min 58 s; 15 min 11 s |

## The stub stack

`tools/compose/first_run.py` with `first_run.yaml`, in a Compose project of its own (another name and other ports,
no key), from this branch's images:

- The first try loaded the corpus and passed every check before the restart: 39 jobs, 3 runs (the last on epoch 4)
  and one pre-warm. It then failed at the restart. `docker compose restart` restarts every container at once,
  including the one-shot `credentials`, which ran while postgres was restarting, could not resolve its host name,
  and exited with code 2. The following `up --wait` reported that exit.
- The second try, on new volumes, passed: loaded in 16 s; 40 jobs, 4 runs (the last on epoch 4) and one pre-warm;
  the restart added no job, and the map stayed served.

Nothing in this milestone touches the stub stack, `credentials` or the walk. The race is older than L3, and it
appears only when `credentials` loses the race with postgres's restart.

## Memory

The card held 4,112 MiB of its 8,188 when the stack was idle, both model servers loaded. The peak was 5,976 MiB
during the gate corpus and 6,231 MiB during the demonstration.

## Requests

69 Claude Haiku requests, recorded in the ledger outside the repository:

- 41 for the gate corpus: one pre-warm of 22 summaries, and summaries asked through the proxy by a page open on the
  stack;
- 28 for the demonstration's pre-warm.

The control corpus ran without the chat provider.

## The milestone review

A read-only review of the milestone's code and documents found no must, two shoulds, two questions and eight nits.
Fixed in this PR:

- A summary profile registered before L3.5b has no `chars_per_token`, so every summary of a corpus still bound to it
  failed. Such a profile is now read at 3, its earlier estimate on Latin text (06 §3.2, PL-114).
- The grouping's cause: its counts are read by a recorded script, and L3.4's share is measured beside the
  extractor's ([Grouping](#grouping)).
- A corpus built before L3.4 that holds Cyrillic text is loaded again into a new corpus (README 3.4, 03 §3.2).
- The resolver's time per batch grows with the corpus; L6 measures it ([What is left](#what-is-left)).
- The scoring of extraction, the case forms, the vectors and the summaries' counts are stated as measured.
- The default summary profile's ratio is named as measured for one chat model (README 3.4, `env.sample`).
- The stub stack's restart race is listed below.

Not changed:

- The lemmatiser's packages are pinned in `ig-common`'s requirements beside the rule that another version is a new
  resolution profile, and the lock follows the pins, so no check at start-up is added.
- A profile registered with a value of the wrong type makes the binding's check fail with a 500, as #259's review
  found; profile registration checks no service's types, which this milestone leaves out.

## What is left

- Topic purity below its margin, accepted: the calibration of the entity layer and the dates' forms stay open
  ([Grouping](#grouping)).
- L6 builds the demonstration corpus. The language of summaries on a mixed corpus is the owner's question.
- For each batch the resolver projects names onto every earlier chunk again (Stage 5 holds its upgrade), so its time
  per batch grows with the corpus: 0.3 s for the demonstration's first batch and 8.0 s for its 28th, over 9,919
  earlier chunks; 3.3 s over 1,842 in the gate corpus, where lemmas cost more. L6 measures it on its corpus before the
  demonstration; if it holds the map back, each chunk's word grams are stored once.
- The stub stack's restart race ([The stub stack](#the-stub-stack)) is older than L3, and the parity workflow's
  first-run step can meet it too. The owner decides whether it gets an issue.
