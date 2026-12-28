# Evals and demonstrations

What the system is shown on and measured by: the corpora, the lists of questions, what an answer is held against, and
the record that a run leaves. The programs that load and measure are in `tools/`; this folder is their data
([plan](../docs/plans/evals-and-demonstrations.md)).

## Layout

```text
evals/
  demos/      what a deployment may load, a folder for each demonstration; the one part that a service reads
  suites/     what an answer is held against: the planted truth, the questions, the held-out corpus; no service reads it
  runs/       what a run left; git ignores it
```

**A demonstration** (`demos/<name>/`) is a preset over the loader that every corpus uses: `demo.json` with a title, a
short scenario, the number of documents, the corpus's settings and the source of its documents. It has no code of its
own, so a new demonstration is a new folder.

**A suite** (`suites/<name>/`) is a list of questions with their truth. It stays outside `demos/`, so that no service
of a running stack can read an answer.

The texts of the big corpus are not distributed: its folder holds the scenario, and `set/` beside it, which git ignores,
holds the texts where someone has built them.

## Suites

Each suite has a card here: its data and questions, the command, what a run costs (nothing, the stack's own models, or
a paid model), how long and how much the last one took, and its last result with the report that holds it.

| Suite | Asks | Data | Card |
|---|---|---|---|
| The agent's gate | does the agent state more of what was planted than plain retrieval, 76 questions in two languages | `suites/agent-cases` | [below](#the-agents-gate) |
| Several passes | do two builds of the agent differ, over passes of the same questions | `suites/agent-cases` | [below](#several-passes) |
| Long research | wide questions of many parts, and conversations of 24 questions | `suites/agent-cases/long.json` | [below](#long-research) |
| The first run | does the start page's path lead from titles to a map | four made-up titles and a source that stands in for the article source; the entity types of `demos/wiki-150` | [below](#the-first-run) |
| The lifelong corpus | does a map hold through growth, change of subject and a retirement | `demos/lifelong` | [below](#the-lifelong-corpus) |

These stay beside their programs, with data and rules of their own, and get this line in place of a card:

| Suite | Asks | Where |
|---|---|---|
| Topology | how a growth, entity or analytics profile shapes the graph | `tools/topology`; [reports](../docs/reports) `*-experiments.md` and `adaptive-centring.md` |
| Retrieval | does search find what the prototype found | `tools/retrieval`, [report](../docs/reports/m2-prototype-parity.md) |
| Parity | does the engine equal the prototype's | `tools/parity`, [report](../docs/reports/m1-latent-parity.md) |
| Tool calling | does a chat provider take part in exchanges of tool calls | `tools/gateway`, [report](../docs/reports/scope-and-tool-calling.md) |
| The reference flows | do the agent's tools carry a question's steps over a served corpus, without a model | `tools/agent/flows.py`, [report](../docs/reports/agent-service.md) |
| The scope's operations | does every count, search and extract of a scope equal one made from the read contracts | `tools/compose/scope_gate.py`, [report](../docs/reports/scope-operations.md) |

### The agent's gate

One pass of the 76 questions of a synthetic corpus, asked of the agent and of plain retrieval, once and twice over.

- **Data.** `dev-cases` to tune on, `test-cases` to judge on, each 800 documents in English and Ukrainian that a program
  wrote: the documents of the first are the demonstration `agent-cases-dev`, the rest is in `suites/agent-cases/`. Each
  question is in `questions.md`, with how many items its answer has. The two are version 1, held to `SHA256SUMS`: a
  change of the generator that would change their bytes is a new version under a new name. The two corpora of the
  earlier gate are not here: `planted.py dev <directory>` and `planted.py test <directory>` write them again.
- **Commands.** The corpus loaded, as a demonstration or by the first of these; then where its facts stand; then an arm
  at a time, into a new folder, `evals/runs/<run>`; the folder keeps one set, one model and one set of the corpus's
  profiles:

  ```text
  IG_API_URL=<the proxy> IG_API_TOKEN=<an administrator's> uv run python tools/agent/ready.py load <corpus> dev-cases
  IG_ADMIN_DATABASE_URL=<administrator> uv run python tools/agent/ready.py check <corpus> dev-cases evals/runs/<run>
  IG_CHAT_PROVIDER=<the stack's, or empty> IG_<PROVIDER>_HOSTS=<the stack's, if it names them> \
      IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> \
      IG_AGENT_DEBUG=<the folder the agent writes its exchanges into> \
      IG_AGENT_BASELINE="docker compose <the project's files> exec -T agent python -m ig_agent.baseline" \
      uv run python tools/agent/agent_gate.py run dev-cases <corpus> <model> <spend.csv> evals/runs/<run> <arm>
  uv run python tools/agent/agent_gate.py read dev-cases evals/runs/<run>
  ```

  An arm is `first` or `second`, the baselines, or `agent`, on which the rules are read; one of another name has its
  tables and no rule. The corpus has the deployment's chat provider, and `<model>` has its prices in
  `tools/agent/design.json`. The spend file is made when it is not there, goes on from run to run, and is held to the
  cap of that file.
- **Cost and time**, on the open model of 26 billion parameters: 2 minutes from the card to a map and 3 to a settled
  corpus, with the embedder and the extractor on remote servers
  ([report](../docs/reports/evals-and-demonstrations.md#the-three-cards)); 14 minutes on another stack the same day, for a
  reason that was not looked for; a pass of the agent 38 minutes and 1.55 USD (2026-12-28; of the build of the result below, 22 to 28 minutes and 1.09 USD); both
  baselines 18 minutes and 0.24 USD.
- **Last result** (2026-12-27, that model, the three passes of the card below): a gain of 0.205 in recall over the
  better baseline where one search is not enough, no loss on a focused question, every citation given
  ([report](../docs/reports/agent-service.md#results-2026-12-27)).

### Several passes

One pass is not a result: three of one build gained 0.117, 0.234 and 0.202. So two builds are compared by three passes
of each, asked in turn.

- **Data.** `test-cases`, and a person's verdict on each answer to a difference that has no newest value: does it
  call one of the values current (`verdicts.json` in the run's folder).
- **Commands.** The gate's, each build's from its own checkout, with an arm `agent-1`, `agent-2`, `agent-3` in a run's
  folder for each build, the baselines in the later one's; then
  `uv run python tools/agent/passes.py test-cases evals/runs/<later> [evals/runs/<earlier>]`, which completes the record
  of each and keeps the rules in the later one's.
- **Cost and time**, on the same model: 2 h 27 min and 8.5 USD for three passes of two builds and the baselines.
- **Last result** (2026-12-27): all five rules hold; the later build's recall on wide questions is 0.507 above the
  earlier one's ([report](../docs/reports/agent-service.md#results-2026-12-27)).

### Long research

Does one turn carry many questions, and does a conversation keep what it told?

- **Data.** `suites/agent-cases/long.json` names questions of the two corpora above by their ids: **wide**, four on
  `dev-cases`, each of five or six questions at once, 391 planted items in all; **talks**, two conversations on
  `test-cases`, 18 questions and then six about the conversation itself (`again-1` to `again-10`, `summary-1`,
  `summary-2`). An answer is held against the same truth.
- **Commands**, with the gate's environment, after its `load` and `check` of the corpus that the list names. Each list
  has a run's folder of its own. The last result of the wide questions is under a window of 64,000 tokens
  (`IG_AGENT_CONTEXT_TOKENS=64000`, the corpus bound to `window-64k`), that of the conversations under `window-200k`:

  ```text
  uv run python tools/agent/long.py run <wide|talks> <corpus> <model> <spend.csv> evals/runs/<run> <arm> \
      [<family or question> …]
  uv run python tools/agent/long.py read <wide|talks> evals/runs/<run>
  ```

  To name `summary-1` is to ask the whole English conversation. The cap is that of `tools/agent/design.json`, for one
  package of work and all its runs: who opens the next package sets it there.

- **Cost and time**, on the same model: the wide questions 13 minutes, 112 calls and 0.30 USD; both
  conversations 55 minutes, 377 calls and 0.80 USD.
- **Last result** (2026-12-28). Of what was planted for the wide questions, a passage was read for 0.73 and the answers
  state 0.54 ([report](../docs/reports/agent-service.md#the-wide-questions-of-the-mended-build-rule-3-holds-2026-12-28)).
  Asked about itself, the English conversation gives back all that it had told, the Ukrainian one half or more of it on
  three questions of five
  ([report](../docs/reports/agent-service.md#the-second-reading-in-english-it-is-remembered-whole-in-ukrainian-rule-1-misses-by-one-2026-12-28)).

### The first run

Does the start page's path lead from a list of titles to a served map, and is the map still there after the host's
restart?

- **Data.** Four made-up titles, answered by a source that stands in for the article source, under the entity types of
  `demos/wiki-150`.
- **Commands**, on the stub stack and an empty database, whose earlier volumes the first of them deletes:

  ```text
  docker compose -f deploy/compose/compose.yaml down -v
  docker compose -f deploy/compose/compose.yaml -f deploy/compose/first_run.yaml up --wait --build
  uv run --no-project --with httpx python tools/compose/first_run.py
  ```

- **Cost and time.** No model: 16 seconds to a settled corpus, 40 seconds with the restart.
- **Last result** (2026-12-28): four batches, a run at most for each, one pre-warm, a served map; after the restart the
  same map, and no job added. The parity workflow repeats it on every change.

### The lifelong corpus

- **Data.** 3,219 saved texts of four genres in three languages, 48,846 chunks, in `demos/lifelong/set/`. They are not
  distributed: a set is built from one's own saved texts, whose names follow the pattern that `lifelong.py` gives, by
  the scenario there or another; the number and the words of its card are the recorded set's. No questions: each epoch
  of the map is measured against the texts' own genre, topic and language.
- **Commands**, on a stack with the models:

  ```text
  uv run python tools/compose/lifelong.py build evals/demos/lifelong/set --pool <code>=<folder> … --titles <manifest> …
  IG_API_TOKEN=<an administrator's> IG_ADMIN_DATABASE_URL=<administrator> COMPOSE_PROJECT_NAME=<the stack's> \
      IG_CHAT_PROVIDER=<the stack's, or empty> \
      uv run python tools/compose/lifelong.py run <the proxy> <corpus> evals/demos/lifelong/set evals/runs/<run>
  uv run python tools/compose/lifelong.py table evals/demos/lifelong/set evals/runs/<run>
  ```

- **Cost and time.** On a stack without a chat provider, as the recorded run's was, no paid model: 2 h 58 min for 63
  epochs, 23 minutes of them a stop. With a provider the domains of every epoch are described too, which is paid for and
  does not enter the run's record. From its card, without a record of each epoch: 11 minutes to the first map and 51 to a
  settled corpus, and with a provider about a cent for the descriptions, written once.
- **Last result.** Recorded, 2026-12-20: a map was served at every epoch, and one document of 3,219 failed
  ([report](../docs/reports/lifelong-demo.md)). From its card, 2026-12-28: 52 batches, 8 maps on the way, one document
  failed and 170 retired ([report](../docs/reports/evals-and-demonstrations.md#the-three-cards)).

## A run's record

The agent's gate, the long research and the lifelong corpus have runs to compare. Each writes into a folder of its own
under `runs/`, and leaves there, beside its own files, `run.json`. The other suites are checks that pass or fail, and
leave none.

| Field | Holds |
|---|---|
| `suite` | the suite's name |
| `dataset` | the set's `name`, `version` and `sha256` |
| `commit` | the checkout's commit, with `-dirty` when its files differ from it, or null outside one |
| `provider`, `model`, `hosts` | the chat provider and the hosts the stack was started with, and the model that answered or wrote the descriptions; null where the stack has no chat model, the model also where the run asked none |
| `profiles` | the corpus's bindings, by kind |
| `started`, `seconds`, `usd` | when it began (UTC), how long it took, what it cost |
| `metrics` | the suite's aggregates: the numbers that the table of its report holds |

Two runs are compared by these files alone. A report in `docs/reports/` holds counts and codes, never a text of a
corpus that is not in the repository.
