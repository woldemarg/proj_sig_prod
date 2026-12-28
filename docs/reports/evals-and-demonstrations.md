# E1 Evals and demonstrations: the live walk (issue #472)

What a clone gives once a chat provider is chosen: three demonstrations loaded from their cards, a chat over each on two
providers, ten questions of the agent's gate, and a corpus of a person's own by the same loader. What the walk had to
show, and what it only reports, was fixed in the
[plan](../plans/evals-and-demonstrations.md#e19-the-live-walk-and-the-close) before its first run. Counts and codes
only: no text, question or answer of a corpus that is not in the repository.

**Run.** 2026-12-28, one new Compose project started by `scripts/stack.py up` from an empty database, with the embedder
`qwen3` and the extractor on remote model servers. The provider was `openrouter` with the model that `env.sample` names,
`google/gemma-4-26b-a4b-it`, on one host named in `IG_OPENROUTER_HOSTS`; then the same project was started again with
`anthropic` and `claude-haiku-5-5`. The machine ran other work beside the walk, so the times are upper ones.

## Answer

| What the walk had to show | Shown |
|---|---|
| each demonstration reaches a served map from its card | yes, all three: the first map after 226, 121 and 639 seconds |
| each corpus's chat gives an answer with a source | yes, on both providers |
| the spend is within the cap | yes: 0.34 USD for the walk, 0.45 with the live checks of the switch (E1.2), of 5 USD |

A new corpus was bound to `agent:window-200k` and `summary:default` without being asked: the chat is there from the
first map, and the descriptions of the widest nodes by the end of the load.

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
| descriptions written in advance, failed | 5, 0 | 6, 0 | 25, 0 |

- **Both failed documents were refused by the remote embedding server**, or the firewall before it, with a 502. The rest
  of each load went on, and the documents' states name the cause.
- **`lifelong` waits longer for its first map, and half of the wait is a queue.** Its first epoch was ready to be
  published after 290 seconds. The graph service takes its jobs in the order of their arrival, and the growth of later
  batches stood before that one, so it began 337 seconds later. From there the first map took 12 seconds.
- **`lifelong` from its card is not the recorded run.** Batches are sealed by size, 52 where the scenario has 62 waves
  and an epoch for each, and epochs that wait together get one map. The recorded run ended with 1,193 concepts, 20
  domains and 63 groups after the same retirement ([report](lifelong-demo.md)); this one has 1,277, 29 and 65. The card
  loads in 22 minutes and settles in 51, where the recording took 2 h 58 min with a frame and statistics for each epoch.
- **`agent-cases-dev` is what the gate loads.** `ready.py check` over the corpus that the card made finds 1,192 of 1,192
  planted sentences, and the scorer is wrong on none of the 76 questions.

## Ten questions of the gate

Five questions in each language, of all families but the follow-ups, on `dev-cases`, by `agent_gate.py run` with an arm
of a name of its own, so no rule was read. All ten were answered; 0.20 USD, 51 seconds a turn. Beside them stands the
last full reading of the same model, three passes on `test-cases` ([report](agent-service.md#results-2026-12-27)):
another corpus and four to ten questions of a family, so one or two questions here show that a stock stack does what the
measured one did, and no more.

| Family | asked | recall, English / Ukrainian | the last reading, English / Ukrainian |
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
| `wiki-150`, `agent-cases-dev`, `lifelong` | `claude-haiku-5-5` | 1 in each | 91, 38, 49 | 49, 17, 18 | 0.047 |

## The tools that were used

Calls by the model, over the 16 turns of the open model and the three of `claude-haiku-5-5`:

| Tool | ten questions | chats, open model | chats, `claude-haiku-5-5` |
|---|---|---|---|
| `map` | 10 | 6 | 3 |
| `search` | 20 | 10 | 10 |
| `read` | 28 | 19 | 17 |
| `find_entities` | 14 | 0 | 1 |
| `facet` | 3 | 2 | 2 |
| `describe` | 0 | 8 | 0 |
| `find_nodes` | 0 | 1 | 0 |
| `neighbors` | 1 | 0 | 0 |
| `notes` | 0 | 0 | 3 |
| all; a turn | 76; 7.6 | 46; 7.7 | 36; 12.0 |
| refused | 1 | 3 | 0 |
| asked twice | 3 | 0 | 0 |

- `describe` was called in the chats alone: their questions are about the map and its parts, and the gate's are about
  single facts.
- Two refusals in the chats are one form, a clause `any` that holds a single item, and the third gives a topic where an
  entity is asked for. The refusal says what is expected, and each turn went on to its answer. `claude-haiku-5-5` made
  none.

## A corpus of one's own

60 texts in a folder, loaded by `python -m ig_ingestion.loader` with `--directory` and, written as JSON lines, with
`--jsonl`: 60 of 60 documents are the same in both corpora, their content hashes included.

## What it cost

| Step | USD |
|---|---|
| ten questions of the gate | 0.199 |
| chats, open model | 0.075 |
| chats, `claude-haiku-5-5` | 0.047 |
| descriptions, open model, 45 stored | 0.018 |
| **the walk** | **0.34** |

The ledger is the gateway's own counters, by route, at the list prices of the host and of the provider. The provider's
figure for the key, which the plan names as the check, counts more than this walk and could not serve as one.

## What the walk found

1. **The gate did not run on a stock stack.** `tools/agent/design.json` priced the open model under an alias of the
   measured deployment, while the stack reports the model by its id, so the runner stopped before the first question.
   The prices now stand under the id that `env.sample` gives, and a test holds each provider's model to have them.
2. **On a big load the first map waits behind growth**: 337 of its 639 seconds, above.
3. **The page shows a formula as it was written.** An answer about a subject with formulas holds LaTeX, and the chat
   shows its source. Nothing is lost, and it reads badly.

## Left open

- A published epoch could go before the growth of later batches in the graph service's queue. Every big corpus would
  have its first map sooner, whether it comes from a card or not. It is a change of how jobs are claimed, so a package
  of its own.
- `any` with one item could be read as the item itself, as a name of two words is now. It is a change of the agent's
  tools, so a package of its own too.
- Whether formulas are worth a renderer on the page is the owner's to say.
- The wide questions and the conversations (`long.json`) were not asked again: their build is the one of the [last
  reading](agent-service.md#the-wide-questions-of-the-mended-build-rule-3-holds-2026-12-28).