# Evals and demonstrations

What the system is shown on and measured by: the corpora, the lists of questions, what an answer is held against, and
one record of every run. The programs that load and measure are in `tools/`; this folder is their data.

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
a paid model), how long and how much the last one took, and its last result with the report that holds it. A card is
written by the package of the [plan](../docs/plans/evals-and-demonstrations.md) that brings the suite here.

| Suite | Asks | Data | Card |
|---|---|---|---|
| The agent's gate | does the agent state more of what was planted than plain retrieval, 76 questions in two languages | `suites/agent-cases` | E1.5 |
| Several passes | do two builds of the agent differ, over passes of the same questions | `suites/agent-cases` | E1.5 |
| Long research | wide questions of many parts, and conversations of 24 questions | `suites/agent-cases/long.json` | E1.8 |
| The first run | does the start page's path lead from titles to a map | `demos/wiki-150` | E1.4 |
| The lifelong corpus | does a map hold through growth, change of subject and a retirement | `demos/lifelong` | E1.7 |

These stay beside their programs, with data and rules of their own:

| Suite | Asks | Where |
|---|---|---|
| Topology | how a growth, entity or analytics profile shapes the graph | `tools/topology`; its reports are named in [AGENTS.md](../AGENTS.md) |
| Retrieval | does search find what the prototype found | `tools/retrieval`, [report](../docs/reports/m2-prototype-parity.md) |
| Parity | does the engine equal the prototype's | `tools/parity`, [report](../docs/reports/m1-latent-parity.md) |
| Tool calling | does a chat provider take part in exchanges of tool calls | `tools/gateway`, [report](../docs/reports/scope-and-tool-calling.md) |

## A run's record

A run writes into a folder of its own under `runs/`, and leaves there, beside its own files, `run.json`:

| Field | Holds |
|---|---|
| `suite` | the suite's name |
| `dataset` | the set's `name`, `version` and `sha256` |
| `commit` | the checkout's commit, or null outside one |
| `provider`, `model`, `hosts` | the chat provider and the hosts the stack was started with, and the model that answered; null where no chat model was asked |
| `profiles` | the corpus's bindings, by kind |
| `started`, `seconds`, `usd` | when it began (UTC), how long it took, what it cost |
| `metrics` | the suite's aggregates: the numbers that the table of its report holds |

Two runs are compared by these files alone. A report in `docs/reports/` holds counts and codes, never a text of a
corpus that is not in the repository.
