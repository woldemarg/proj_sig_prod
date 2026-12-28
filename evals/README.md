# Evals and demonstrations

What the system is shown on and measured by: the corpora, the lists of questions, what an answer is held against, and
the record that a run leaves. The programs that load and measure are in `tools/`; this folder is their data. It is
filled by the packages E1.4 to E1.8 of the [plan](../docs/plans/evals-and-demonstrations.md): until then the data is
where those programs say.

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
written by the package that brings the suite here.

| Suite | Asks | Data | Card |
|---|---|---|---|
| The agent's gate | does the agent state more of what was planted than plain retrieval, 76 questions in two languages | `suites/agent-cases` | E1.5 |
| Several passes | do two builds of the agent differ, over passes of the same questions | `suites/agent-cases` | E1.5 |
| Long research | wide questions of many parts, and conversations of 24 questions | `suites/agent-cases/long.json` | E1.8 |
| The first run | does the start page's path lead from titles to a map | four made-up titles and a source that stands in for the article source; the entity types of `demos/wiki-150` | [below](#the-first-run) |
| The lifelong corpus | does a map hold through growth, change of subject and a retirement | `demos/lifelong` | E1.7 |

These stay beside their programs, with data and rules of their own, and get this line in place of a card:

| Suite | Asks | Where |
|---|---|---|
| Topology | how a growth, entity or analytics profile shapes the graph | `tools/topology`; [reports](../docs/reports) `*-experiments.md` and `adaptive-centring.md` |
| Retrieval | does search find what the prototype found | `tools/retrieval`, [report](../docs/reports/m2-prototype-parity.md) |
| Parity | does the engine equal the prototype's | `tools/parity`, [report](../docs/reports/m1-latent-parity.md) |
| Tool calling | does a chat provider take part in exchanges of tool calls | `tools/gateway`, [report](../docs/reports/scope-and-tool-calling.md) |
| The reference flows | do the agent's tools carry a question's steps over a served corpus, without a model | `tools/agent/flows.py`, [report](../docs/reports/agent-service.md) |
| The scope's operations | does every count, search and extract of a scope equal one made from the read contracts | `tools/compose/scope_gate.py`, [report](../docs/reports/scope-operations.md) |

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

## A run's record

The agent's gate, the long research and the lifelong corpus have runs to compare. Each writes into a folder of its own
under `runs/`, and leaves there, beside its own files, `run.json`. The other suites are checks that pass or fail, and
leave none.

| Field | Holds |
|---|---|
| `suite` | the suite's name |
| `dataset` | the set's `name`, `version` and `sha256` |
| `commit` | the checkout's commit, or null outside one |
| `provider`, `model`, `hosts` | the chat provider and the hosts the stack was started with, and the model that answered or wrote the descriptions; null where the stack has no chat model |
| `profiles` | the corpus's bindings, by kind |
| `started`, `seconds`, `usd` | when it began (UTC), how long it took, what it cost |
| `metrics` | the suite's aggregates: the numbers that the table of its report holds |

Two runs are compared by these files alone. A report in `docs/reports/` holds counts and codes, never a text of a
corpus that is not in the repository.
