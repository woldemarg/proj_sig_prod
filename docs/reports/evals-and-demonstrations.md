# E1 Evals and demonstrations: the live walk (issue #472)

What a clone gives once a chat provider is chosen: three demonstrations loaded from their cards, a chat over each on two
providers, ten questions of the agent's gate, and a corpus of a person's own by the same loader. What the walk had to
show, and what it only reports, was fixed in the
[plan](../plans/evals-and-demonstrations.md#e19-the-live-walk-and-the-close) before its first run. Counts and codes
only: no text, question or answer of a corpus that is not in the repository.

**Run.** 2026-12-28, one new Compose project started by `scripts/stack.py up` from an empty database, with the embedder
`qwen3` and the extractor on remote model servers. The provider was `openrouter` with the model that `env.sample` names,
`google/gemma-4-26b-a4b-it`, on one host named in `IG_OPENROUTER_HOSTS`; then the same project was started again with
`anthropic` and `claude-haiku-5-5`. The machine ran other work beside the walk, and the ten questions and the folder of
one's own were asked and loaded while `lifelong` was still being built, so the times are upper ones.

## Answer

| What the walk had to show | Shown |
|---|---|
| each demonstration reaches a served map from its card | yes, all three: the first map after 226, 121 and 639 seconds |
| each of the three corpora binds an `agent` profile | yes: `wiki-150`, `agent-cases-dev` and `lifelong` each bind `window-200k`, by default |
| each corpus's chat gives an answer with a source | yes, on both providers |
| the spend is within the cap | yes: 0.34 USD for the walk, about 0.40 with the live checks of the switch (E1.2), of 5 USD |

None of the three cards names an `agent` or a `summary` profile: with a chat provider chosen, the stack binds both to
every new corpus. The descriptions of a corpus's domains are written after the load, once the last map is served; the
chats were tried after that.

## The three cards

| | `wiki-150` | `agent-cases-dev` | `lifelong` |
|---|---|---|---|
| documents | 150 | 800 | 3,219 |
| first map, seconds after **Load** | 226 | 121 | 639 |
| everything loaded | 827 | 166 | 1,346 |
| settled: no job left, descriptions included | 888 | 196 | 3,036 |
| batches | 11 | 4 | 52 |
| documents failed | 1 | 0 | 1 |
| documents retired | – | – | 170 |
| maps served on the way, the last one included | 9 | 3 | 8 |
| concepts | 527 | 64 | 1,277 |
| domains, groups on the map | 5, 26 | 6, 12 | 29, 65 |
| `agent` profile, `summary` profile | `window-200k`, `default` | `window-200k`, `default` | `window-200k`, `default` |
| descriptions written in advance, failed | 5, 0 | 6, 0 | 25, 0 |

- **For each failed document the gateway answered 502, not to be tried again**: by the
  [earlier run's reading](lifelong-demo.md#the-runs-controls), the remote server's refusal of that text. The rest of each
  load went on. The document's state gives the gateway's code and not the server's.
- **The first map of `lifelong` waits for one long job and then in a queue.** The growth of the first batch took 253
  seconds; on `wiki-150` it is 153 of the 226. Then the first epoch could be published, and that job of a tenth of a
  second waited 337 seconds: one worker of the graph service took growths and publications in the order of their
  arrival, and the growths of later batches stood before it. Since issue #483 publications have a worker of their own
  ([below](#the-publication-by-a-worker-of-its-own-2026-12-29)).
- **`lifelong` from its card is not the recorded run.** Batches are sealed by size, 52 where the recorded run had 63, and
  epochs that wait together get one map. The recorded run ended with 1,193 concepts, 20 domains and 63 groups after the
  same retirement ([report](lifelong-demo.md)); this one has 1,277, 29 and 65. The card loads in 22 minutes and settles in
  51, where the recording took 2 h 58 min, 23 minutes of them a stop, with a frame and statistics for each epoch.
- **No description failed.** 3 of the 45 written in the walk took a second request; the default summary profile is used
  as it is.
- **`agent-cases-dev` is what the gate loads.** `ready.py check` over the corpus that the card made finds 1,192 of 1,192
  planted sentences, and the scorer is wrong on none of the 76 questions.

## Ten questions of the gate

Five questions in each language, of all families but the follow-ups, on `dev-cases`, by `agent_gate.py run` with an arm
of a name of its own, so no rule was read. All ten were answered, for 0.20 USD; a turn took 51 seconds at the median, and
397 at the longest. Beside them stands the last reading of three passes of the same model
([report](agent-service.md#results-2026-12-27)), on another corpus, of an earlier build, with four to ten questions of a
family. One or two questions here show that a stock stack answers as the measured one did, and no more. The last whole
pass on this corpus, on 2026-12-28, has a mean recall of 0.775
([report](agent-service.md#the-first-reading-three-rules-hold-and-rule-1-misses-by-6-calls-2026-12-28)).

| Family | asked | recall, English / Ukrainian | three passes on `test-cases`, English / Ukrainian |
|---|---|---|---|
| sweep | 2 | 0.88 / 0.86 | 0.57 / 0.43 |
| profile | 1 | 1.00 / – | 0.82 / 0.63 |
| roster | 1 | – / 0.47 | 0.71 / 0.40 |
| focused | 2 | 1.00 / 1.00 | 1.00 / 1.00 |
| chain | 1 | 0.90 / – | 0.80 / 0.60 |
| overview | 1 | – / 1.00 | 0.94 / 0.62 |

A comparison has no recall; both of these were answered. Every citation that can be judged holds: support is 1.00. An
overview states no planted fact, so its citations are not judged, and the tables of `read` print 0.00 there, from 0 of
0.

## The chat

Every question was answered with sources. On `agent-cases-dev` the open model's questions are the ten above, 1 to 42
citations each.

| Corpus | Model | questions | seconds each | citations each | USD |
|---|---|---|---|---|---|
| `wiki-150` | `google/gemma-4-26b-a4b-it` | 3 | 79, 142, 34 | 22, 16, 5 | 0.048 |
| `lifelong` | `google/gemma-4-26b-a4b-it` | 3 | 194, 12, 43 | 13, 1, 8 | 0.027 |
| `wiki-150`, `agent-cases-dev`, `lifelong` | `claude-haiku-5-5` | 1 in each | 91, 38, 49 | 49, 17, 18 | 0.046 |

## The tools that were used

Calls that the model made itself, over the 16 turns of the open model and the three of `claude-haiku-5-5`. The loop opens
each turn with three more: `map`, a search and a reading.

| Tool | ten questions | chats, open model | chats, `claude-haiku-5-5` |
|---|---|---|---|
| `search` | 10 | 4 | 7 |
| `read` | 18 | 13 | 14 |
| `find_entities` | 14 | 0 | 1 |
| `facet` | 3 | 2 | 2 |
| `describe` | 0 | 8 | 0 |
| `find_nodes` | 0 | 1 | 0 |
| `neighbors` | 1 | 0 | 0 |
| `notes` | 0 | 0 | 3 |
| all; a turn | 46; 4.6 | 28; 4.7 | 27; 9.0 |
| refused | 1 | 3 | 0 |
| asked twice | 3 | 0 | 0 |

- `describe` was called in the chats alone: their questions are about the map and its parts, and the gate's are about
  single facts.
- Two refusals in the chats are one form, a clause `any` that holds a single item, and the third gives a topic where an
  entity is asked for. That of the ten questions is a `facet` by label that names a list of labels. The refusal says what
  is expected, and each turn went on to its answer.

## A corpus of one's own

60 texts in a folder, loaded by `python -m ig_ingestion.loader` with `--directory` and, written as JSON lines, with
`--jsonl`: 60 of 60 documents are the same in both corpora, their content hashes included.

## What it cost

| Step | USD |
|---|---|
| ten questions of the gate | 0.199 |
| chats, open model | 0.075 |
| chats, `claude-haiku-5-5` | 0.046 |
| 45 descriptions, open model: 36 in advance, 3 asked for by a chat, 6 of the two corpora of one's own | 0.020 |
| **the walk** | **0.34** |

The costs are counted from the usage that is stored with each turn and each description, at the list prices of the host
and of the provider. The gateway's counters by route agree with it to the token wherever they were read. The provider's
figure for the key, which the plan names as the check, counts more than this walk and could not serve as one.

## What the walk found

1. **The gate did not run on a stock stack.** `tools/agent/design.json` priced the open model under an alias of the
   measured deployment, while the stack reports the model by its id, so the runner stopped before the first question.
   The prices now stand under the id that `env.sample` gives, and a test holds each provider's model to have them.
2. **The page shows a formula as it was written.** An answer about a subject with formulas holds LaTeX, and the chat shows
   its source.
3. **The first map of a big load waits in a queue**, as [above](#the-three-cards).

## The publication by a worker of its own (2026-12-29)

Issue #483 gave `graph.publish_epoch` its own worker. `lifelong` was loaded from its card twice into one stack, not the
walk's: first with the graph service as it was, then with the changed one, under the same profiles. Seconds:

| | the walk | before | after |
|---|---:|---:|---:|
| longest wait of a publication in the queue | 337 | 62 | 4 |
| median wait of a publication | – | 0.8 | 0.5 |
| longest wait of a growth in the queue | – | 29 | 106 |
| publications that ended while a growth ran, of 52 | – | 0 | 28 |
| first map | 639 | 90 | 83 |
| everything loaded | 1,346 | 1,193 | 863 |
| settled | 3,036 | 1,517 | 1,142 |
| analytics runs | 43 | 49 | 51 |

- **A ready epoch waits for seconds**, also where growths queue longer than before.
- **The first map gains little here**: on this stack the first epoch had waited 11 seconds, not 337. The gain of minutes
  that the walk's times promise was not measured.
- **The shorter load is not the change's.** The second load found the mentions of the same texts stored: its extraction
  took 4 seconds of work, the first one's 1,170. So the two totals do not show what the change costs or saves; the
  analytics runs, 51 for 49, show no flood of them.

## Left open

- `any` with one item could be read as the item itself, as a name of two words is now. It is a change of the agent's
  tools, so a package of its own too.
- Whether formulas are worth a renderer on the page is the owner's to say.
- The wide questions and the conversations (`long.json`) were not asked again. The build has changed since
  [their last reading](agent-service.md#the-wide-questions-of-the-mended-build-rule-3-holds-2026-12-28) in how a name of
  several words is read and in what is shown of earlier answers.
