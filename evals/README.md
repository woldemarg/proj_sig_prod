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
| The agent's gate | does the agent state more of what was planted than plain retrieval, in two languages: 76 questions in version 1, 86 in version 2 | `suites/agent-cases`, `suites/agent-cases-2` | [below](#the-agents-gate) |
| Several passes | do two builds of the agent differ, over passes of the same questions | `suites/agent-cases` | [below](#several-passes) |
| Long research | wide questions of many parts, conversations of 24 questions, and continuations of three | `suites/agent-cases/long.json` | [below](#long-research) |
| The first run | does the start page's path lead from titles to a map | four made-up titles and a source that stands in for the article source; the entity types of `demos/wiki-150` | [below](#the-first-run) |
| The lifelong corpus | does a map hold through growth, change of subject and a retirement | `demos/lifelong` | [below](#the-lifelong-corpus) |
| Places | do a few nodes of the map hold what a question asks for, and can the agent's tools name them | `demos/lifelong` with `suites/lifelong-places`; `suites/agent-cases`; `suites/agent-cases-2` | [below](#places) |
| Narrow subjects | does a way of search find what is told in other words, and lead to its places on the map | `suites/agent-cases-2`; `demos/lifelong` with `suites/lifelong-places` | [below](#narrow-subjects) |
| The agent over a real corpus | where do its answers look: do they cite the documents of the subject that is asked about | `demos/lifelong` with `suites/lifelong-places` | [below](#the-agent-over-a-real-corpus) |
| Research over a real corpus | do its answers to wide questions confirm the parts of the map that the questions are about | `demos/lifelong` with `suites/lifelong-research` | [below](#research-over-a-real-corpus) |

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

One pass of the questions of a synthetic corpus, asked of the agent and of plain retrieval, once and twice over.

- **Data.** `dev-cases` to tune on, `test-cases` to judge on, each 800 documents in English and Ukrainian that a program
  wrote: the documents of the first are the demonstration `agent-cases-dev`, the rest is in `suites/agent-cases/`. Each
  question is in `questions.md`, with how many items its answer has. The two are version 1, held to `SHA256SUMS`: a
  change of the generator that would change their bytes is a new version under a new name. The two corpora of the
  earlier gate are not here: `planted.py dev <directory>` and `planted.py test <directory>` write them again.
- **Version 2**, `dev-cases-2` (the demonstration `agent-cases-2-dev`) and `test-cases-2` in `suites/agent-cases-2/`, by
  the same commands. Take it for what version 1 cannot tell: a subject that no name tells lies in two or three topics
  of its map, as on a real one. Twelve of its 86 questions ask for such a subject, where version 1 has three, and four
  more ask what each trade does about one matter. Take version 1 to hold a build against the passes that are recorded
  there. Numbers of the two are not one scale.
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
  tables and no rule. Beside the tables of recall and of the tools, `read` prints how a turn went over the map, what
  its notes hold, the calls that were stored as an answer (none may be) and the answers that cite nothing. A record
  keeps the conversation's notes as the turn left them. The corpus has the deployment's chat provider, and `<model>`
  has its prices in `tools/agent/design.json`. The spend file is made when it is not there, goes on from run to run,
  and is held to the cap of that file.
- **Cost and time.** The corpus: 2 minutes from the card to a map and 3 to a settled corpus, with the embedder and the
  extractor on remote servers ([report](../docs/reports/evals-and-demonstrations.md#the-three-cards)); 14 minutes on
  another stack the same day, for a reason that was not looked for. Then, four questions at a time:

  | Model | a pass of the agent | both baselines |
  |---|---|---|
  | `google/gemma-4-26b-a4b-it` | 36 minutes, 1.18 USD | 11 minutes, 0.25 USD |
  | `claude-haiku-5-5` | 12 minutes, 0.94 USD | 5 minutes, 0.15 USD |

  Version 2, one pass: `google/gemma-4-26b-a4b-it` 40 minutes and 1.62 USD, both baselines 22 minutes and 0.29 USD;
  `claude-haiku-5-5` 13 minutes and 0.98 USD, both baselines 6 minutes and 0.18 USD.

- **Last result of version 2** (2026-12-29), one pass of each model
  ([report](../docs/reports/agent-map-and-cases.md#the-first-reading)): on `claude-haiku-5-5` all five rules
  hold, on `google/gemma-4-26b-a4b-it` four: the first is missed by its support, 0.899 where 0.935 is asked, 36 of the
  61 marks that hold nothing being in one answer. Recall of one fact, profiles, chains and sweeps by subject: 1.00,
  1.00, 0.82, 0.26 and 1.00, 0.92, 0.76, 0.22. Lists are read by the members that one sentence ties, 158 and 147 of 158.
- **Last result of version 1** (2026-12-29), three passes of each model on the build with version 3 of the system text
  ([report](../docs/reports/agent-map-and-cases.md#a-clean-base-a5h1-issue-498)): a gain in recall over the better
  baseline, where one search is not enough, of 0.398 on `claude-haiku-5-5` and of 0.343 on the open model, no loss on a
  focused question, every citation given. All five rules hold on both.

### Several passes

One pass is not a result: three of one build gained 0.117, 0.234 and 0.202. So two builds are compared by three passes
of each, asked in turn.

- **Data.** `test-cases`, and a person's verdict on each answer to a difference that has no newest value: does it
  call one of the values current (`verdicts.json` in the run's folder).
- **Commands.** The gate's, each build's from its own checkout, with an arm `agent-1`, `agent-2`, `agent-3` in a run's
  folder for each build, the baselines in the later one's; then
  `uv run python tools/agent/passes.py test-cases evals/runs/<later> [evals/runs/<earlier>]`, which completes the record
  of each and keeps the rules in the later one's. Of one build alone it reads the rules that compare no builds; those of
  the first gate need the baselines in its folder.
  It prints too what the passes of one build differ by, in recall and in USD. A difference between two builds that
  lies inside it says nothing.
- **Cost and time**, on the open model: 2 h 27 min and 8.5 USD for three passes of two builds and the baselines. Three
  passes of one build with the baselines: 2 h 18 min and 5.06 USD on it, 41 minutes and 2.96 USD on `claude-haiku-5-5`.
- **Last result of two builds** (2026-12-29, both models, version 3 of the system text after version 2): neither the
  recall of profiles, lists and chains nor that of sweeps and overviews falls by more than the passes of one build
  differ, on either model ([report](../docs/reports/agent-map-and-cases.md#the-rules)).
- **Last result of one build** (2026-12-29, both models): the first gate's five rules hold on both. Of the two on
  differences the open model holds both, and `claude-haiku-5-5` misses the first: the newest value stands in the opening
  paragraph in 6 of 8, where 7 are asked
  ([report](../docs/reports/agent-service.md#the-first-gates-rules-on-three-passes)).
- **What three passes of one build differ by** ([report](../docs/reports/agent-service.md#what-the-passes-differ-by)),
  in the recall of profiles, lists and chains together and in USD: 0.07 and 1.25 times on the open model's build of
  2026-12-27, 0.02 and 1.72 times on that of 2026-12-29; 0.02 and 1.18 times on `claude-haiku-5-5`. With version 3 of
  the system text: 0.04 and 1.31 times, and 0.08 and 1.17 times.

### Long research

Does one turn carry many questions, does a conversation keep what it told, and does it use what it read?

- **Data.** `suites/agent-cases/long.json` names questions of the two corpora of version 1 by their ids, and
  `suites/agent-cases-2/long.json` those of version 2; an answer is held against the same truth:

  | List | Corpus | Asks |
  |---|---|---|
  | `wide` | `dev-cases` | six wide questions, each of four to six questions at once: four of named things (`wide-1` to `wide-4`, 391 planted items), two by subject (`subject-1`, `subject-2`), which name none |
  | `wide-test` | `test-cases` | four of the same two kinds |
  | `talks` | `test-cases` | two conversations of 18 questions and then six about the conversation itself (`again-1` to `again-10`, `summary-1`, `summary-2`) |
  | `follows` | `dev-cases` | ten conversations of three: a list (`list-<n>`), a question of one fact (`aside-<n>`), then one about a name that a document of the list mentions beside the others (`beside-<n>`), so its answer stands where the first turn looked |
  | `follows-test` | `test-cases` | the same |
  | `wide-2` | `dev-cases-2` | eight: four of named things, four by subject, which between them ask 12 of the 16 sweeps of no name and the four overviews |
  | `wide-test-2` | `test-cases-2` | six: two of named things, the same four by subject |

  `long.json` of version 2 also names ten continuations that ask a plain fact of a document of a list; nothing asks them
  yet.

- **Commands**, with the gate's environment, after its `load` and `check` of the corpus that the list names. Each list
  has a run's folder of its own. The last result of the wide questions is under a window of 64,000 tokens
  (`IG_AGENT_CONTEXT_TOKENS=64000`, the corpus bound to `window-64k`), that of the conversations under `window-200k`:

  ```text
  uv run python tools/agent/long.py run <list> <corpus> <model> <spend.csv> evals/runs/<run> <arm> \
      [<family or question> …]
  uv run python tools/agent/long.py read <list> evals/runs/<run>
  ```

  A family is named as in the ids: `wide` after the arm asks the four of named things alone. To name `summary-1` is to
  ask the whole English conversation, and to name `beside-1` the three of the first one. The cap is that of
  `tools/agent/design.json`, for one package of work and all its runs: who opens the next package sets it there.

- **Cost and time**:

  | Model | `wide`, its four of named things | `wide-test` | `talks` | `follows-test` |
  |---|---|---|---|---|
  | `google/gemma-4-26b-a4b-it` | 13 minutes, 112 calls, 0.30 USD | 14 minutes, 94 calls, 0.22 USD | 61 minutes, 396 calls, 0.92 USD | 17 minutes, 268 calls, 0.45 USD |
  | `claude-haiku-5-5` | not asked | 4 minutes, 83 calls, 0.20 USD | 20 minutes, 337 calls, 0.65 USD | 6 minutes, 217 calls, 0.25 USD |

  The four by subject of `wide-test-2`: 11 minutes, 112 calls, 0.29 USD on the open model; 2 minutes, 85 calls, 0.12 USD
  on `claude-haiku-5-5`. Of the 236 sentences planted for them the answers state 41 and 85, 2026-12-29
  ([report](../docs/reports/agent-map-and-cases.md#the-first-reading)).

- **Last result** on the open model (2026-12-28). Of what was planted for the wide questions, a passage was read for
  0.64 and the answers state 0.54
  ([report](../docs/reports/agent-service.md#the-wide-questions-of-the-mended-build-rule-3-holds-2026-12-28); the 0.73
  read there is by a looser count, [since
  mended](../docs/reports/agent-service.md#the-numbers-published-before-read-again)). Asked about itself, the English
  conversation gives back all that it had told, the Ukrainian one half or more of it on three questions of five
  ([report](../docs/reports/agent-service.md#the-second-reading-in-english-it-is-remembered-whole-in-ukrainian-rule-1-misses-by-one-2026-12-28)).
  Both models on one build ([report](../docs/reports/agent-service.md#the-evals-read-on-two-models-2026-12-29)): of what
  was planted for `wide-test`, `claude-haiku-5-5` states 0.74 and the open model 0.39; of the conversations' questions,
  0.89 and 0.81; the last question of a continuation, ten of ten both.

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
  the scenario there or another; the number and the words of its card are the recorded set's. Each epoch of the map is
  measured against the texts' own genre, topic and language. The questions over it are those of [Places](#places).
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
  does not enter the run's record. From its card, without a record of each epoch: 11 minutes to the first map and 51 to
  a settled corpus, and with a provider about a cent for the descriptions, written once.
- **Last result.** Recorded, 2026-12-20: a map was served at every epoch, and one document of 3,219 failed
  ([report](../docs/reports/lifelong-demo.md)). From its card, 2026-12-28: 52 batches, 8 maps on the way, one document
  failed and 170 retired ([report](../docs/reports/evals-and-demonstrations.md#the-three-cards)).

### Places

Whether the map can place a question: the share of what bears on it that lies in the five communities which lead for it,
by each way that the agent's tools have of finding them, and by about the best that any way could. No model is asked.

- **Data.** Over the lifelong corpus 18 questions in English and Ukrainian, 12 of one topic of its texts and 6 of topics
  of two or three genres. A question is written from the documents that carry the codes, so its words are the corpus's:
  its text stands in `questions.json` of the ignored set, and `suites/lifelong-places/questions.json` keeps the codes
  and the text's hash. What bears on it is every current passage of the documents of its topics. Over a corpus of
  `agent-cases` the questions are the suite's, and what bears on one are the sentences planted for it. A corpus of
  version 2 is read twice, by those sentences and by every current passage of the papers that hold them.
- **Commands**, on a corpus that is served:

  ```text
  IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> IG_ADMIN_DATABASE_URL=<administrator> \
      uv run python tools/agent/places.py lifelong <corpus> evals/demos/lifelong/set
  IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> [IG_ADMIN_DATABASE_URL=<administrator>, for version 2] \
      uv run python tools/agent/places.py test-cases-2 <corpus> <the folder in which `ready.py check` left where.json>
  ```

  It ends with 0 where both rules hold, and on a corpus of version 2 where all that such a corpus is accepted by does.

- **Cost and time.** No model is asked. Under a minute over the lifelong corpus once it is loaded and settled, which
  takes 47 minutes.
- **Last result** (2026-12-29). Over the lifelong corpus the best five communities hold 0.93 of a question, 2.8 times
  their share of the corpus, so S0a holds. S0b fails: the two ways that the tools have reach 0.79 and 0.73, 3.5 and 3.9
  times, but are above the five largest communities on 10 questions, where 13 of 18 are asked. On `test-cases` both
  fail: a subject that no name tells has no place there
  ([report](../docs/reports/agent-map-and-cases.md#the-map-of-a-real-corpus-a5h2-issue-499)). On `dev-cases-2` and
  `test-cases-2` S0a holds and S0b fails
  ([report](../docs/reports/agent-map-and-cases.md#the-corpus-held-to-its-rules)).
- **Since `find_nodes` goes by the passages of a search** (2026-12-30). On `dev-cases-2` the five communities that it
  puts first hold 0.83 of a subject's planted sentences where they held 0.13, and 0.82 of the passages of its papers
  where they held 0.16; on `test-cases-2`, read once, 0.50 of the sentences where they held 0.21. Over the lifelong
  corpus they hold 0.78 of a question on all 18 where they held 0.79, and are above the five largest on 10, as
  before. S0b fails on all three still
  ([report](../docs/reports/scalable-navigation.md#n21-find_nodes-by-the-passages-of-a-search-issue-514)).
- **A note of a search's other communities, read and not built** (2026-12-30). On `dev-cases-2`, over the 16 sweeps
  that name nothing, the 20 passages of a search with a search of 20 inside each community named hold 0.04 to 0.08
  less of the planted sentences than as many passages of the plain ranking, and on the 16 questions of one fact the
  note comes on 11 to 16; over the lifelong corpus the passages so taken lie in the rubrics' documents 0.05 to 0.10
  less often
  ([report](../docs/reports/scalable-navigation.md#n23-the-other-communities-of-a-search-issue-536)).

### Narrow subjects

Of what bears on a question, the share that a way of ranking passages puts first, and how much of it lies in the
communities that its best passages lie in. No model is asked but the embedding one.

- **Data.** Every sentence planted in a corpus of version 2 for a question that names a thing or tells of a subject;
  over the lifelong corpus the questions of [Places](#places). `suites/agent-cases-2/dev/wordings.json` holds two more
  wordings of each question without a name, written by a reader who saw the questions alone; a way with `*` reads it
  from `<the folder>`, so it is copied there first.
- **Commands**, on a corpus that is served; the ways are written as the tool's own help says:

  ```text
  IG_ADMIN_DATABASE_URL=<administrator> IG_LLM_GATEWAY_URL=<gateway> IG_SERVICE_TOKEN=<navigation's> \
      uv run python tools/agent/narrow.py vectors <corpus> <cache> 1.1
  <the same> IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> \
      uv run python tools/agent/narrow.py search dev-cases-2 <corpus> <cache> <the folder of where.json> bridge \
      passage:0.1 max:0@1.1
  <the same> uv run python tools/agent/narrow.py nodes dev-cases-2 <corpus> <cache> <the folder> passage:0.1 passage:0.3
  <the same> uv run python tools/agent/narrow.py nodes dev-cases-2 <corpus> <cache> <the folder> max:0@1.1 max:0@1.1
  <the same> uv run python tools/agent/narrow.py served dev-cases-2 <corpus> <cache> <the folder>
  IG_API_URL=<the proxy> IG_API_TOKEN=<a reader's> \
      uv run python tools/agent/narrow.py timed dev-cases-2 <corpus>
  ```

  `vectors` cuts and embeds a unit again where the corpus, or the rule that cuts, is not what its file was made of. Of
  the two `nodes` lines the first reads the pool with windows off and the second with them on. `timed` asks the
  two routes that search, and the agent's `search` for twelve things, with 1, 4 and 8 calls at once; over the lifelong
  corpus it takes `<the folder>` too, and after it the rows to time, by their names in its table, where not all are
  wanted.
- **What the answers gain.** Two passes of the agent over one set, before a change of the tools and after it, and the
  same two over the lifelong corpus ([below](#the-agent-over-a-real-corpus)), are read together, no model asked:

  ```text
  uv run python tools/agent/paired.py test-cases-2 <before> <after> <lifelong before> <lifelong after>
  ```

- **Cost and time.** The bench asks no paid model. The windows of `dev-cases-2` are embedded in 20 seconds, those of
  the lifelong corpus in 7 minutes; a reading takes under a minute, and `timed` over the lifelong corpus about five.
  Two passes after a change cost 4.04 USD on both models: 2.76 for the 86 questions with plain retrieval and 1.28 for
  the 18.
- **Last result** (2026-12-30). By the vectors of single sentences the first 20 passages would hold 0.41 of the
  subjects' sentences where they hold 0.15, and the first 50 would hold 0.33 of those that share no word with the
  question where they hold 0.10; the questions that name a thing would lose nothing. The nodes that the best 50
  passages lie in hold 0.80 of the sentences, 0.85 with windows, where `find_nodes` holds 0.13; S0b they miss, with
  windows by one question. Over the lifelong corpus both are level with today's
  ([report](../docs/reports/narrow-subjects.md)). The windows are the bench's own: the store of them was not merged.
- **Last result of the answers** (2026-12-30), one pass of each model over a build with the windows stored, which
  was not merged, against the recorded one without: mean recall of the 16 sweeps that name nothing 0.39 to 0.57 on
  `claude-haiku-5-5` and 0.34 to 0.50 on `google/gemma-4-26b-a4b-it`, for no more calls and no more USD; profiles,
  lists and chains hold. Over the lifelong corpus no gain is shown
  ([report](../docs/reports/narrow-subjects.md#the-agents-reading-n15-issue-524)).
- **The agent with the new `find_nodes`** (2026-12-30), on the 16 sweeps of `dev-cases-2` that name nothing: it is
  called in no turn of either model in the window of 200,000 tokens, so version 2's 86 questions were not asked. In
  the window of 64,000 tokens the mean recall is 0.360 where the build before has 0.325 on
  `google/gemma-4-26b-a4b-it`; on `claude-haiku-5-5` 0.368 where it has 0.464 in one pass of each, p of a loss 0.045,
  and 0.416 where it has 0.444 over two, p 0.049 ([report](../docs/reports/scalable-navigation.md#in-the-small-window)).
- **Last timing** (2026-12-30), over the lifelong corpus on one host: the agent's `search` for twelve things takes
  3.1 s, and 3.4 s for 95 calls in 100, where it took 14.2 and 15.3; a `POST /search` 1.2 s and a
  `POST /nodes:search` 1.0 s, and 2.6 s and 3.0 s for 95 in 100 with eight at once
  ([report](../docs/reports/scalable-navigation.md#n22-a-search-for-several-things-issue-534)).

### The agent over a real corpus

Where the agent looks on a corpus in which no sentence was planted: which documents of the subject that is asked about
its answers cite. It says nothing of whether an answer is right.

- **Data.** The 18 questions of [Places](#places) over the lifelong corpus, their texts beside the ignored set.
- **Commands**, with the gate's environment, the corpus bound to the profile that is to be read:

  ```text
  IG_ADMIN_DATABASE_URL=<administrator> \
      uv run python tools/agent/labelled.py begin <corpus> evals/demos/lifelong/set evals/runs/<run> [<suite>]
  uv run python tools/agent/labelled.py run <corpus> <model> <spend.csv> evals/runs/<run> <arm>
  uv run python tools/agent/labelled.py read evals/runs/<run>
  ```

- **Cost and time**, under `window-64k`: `google/gemma-4-26b-a4b-it` 17 minutes, 0.61 USD;
  `claude-haiku-5-5` 9 minutes, 0.47 USD.
- **Last result** (2026-12-29), one pass of each model
  ([report](../docs/reports/agent-map-and-cases.md#over-the-lifelong-corpus)): an answer of `claude-haiku-5-5`
  cites 17.3 documents of the subject at the mean and one of `google/gemma-4-26b-a4b-it` 7.9, with 0.79 and 0.78 of
  their marks inside it.
- **After the change of `find_nodes`** (2026-12-30), one pass of each: 16.9 and 9.6 documents, 0.80 and 0.75 of the
  marks inside; neither is behind, and neither gain is shown. `find_nodes` is called in 11 and 10 of the 18 turns, as
  in 11 and 8 before ([report](../docs/reports/scalable-navigation.md#over-the-real-corpus)).
- **With a node's card**, a build that is not merged (2026-12-31), two passes of each build: an answer of
  `claude-haiku-5-5` cites 15.78 documents where the build before has 16.22 in the same passes, and one of
  `google/gemma-4-26b-a4b-it` 8.67 where 8.44, with 0.81 and 0.78 of their marks inside; neither is ahead and neither
  behind. `find_nodes` is called in 14 and 15 of Haiku's 18 turns where in 10 and 10, and in 9 and 11 of the other's
  where in 12 and 9 ([report](../docs/reports/graph-exploration.md#how-the-turns-went-to-the-map)).
- **After N4** (2027-01-02), one pass of `claude-haiku-5-5` and two of `google/gemma-4-26b-a4b-it` against the same
  two passes of the build before: 16.78 documents where 16.22, and 8.61 where 8.44, with 0.78 and 0.75 of their marks
  inside where 0.80 and 0.78; neither is ahead and neither behind
  ([report](../docs/reports/graph-navigation.md#the-set-that-can-stop-a-merge)).

### Research over a real corpus

Whether the agent explores the map by itself: wide questions, whose answers are held against the parts of the map that
was served when the run began ([plan](../docs/plans/graph-navigation.md), N4.1). It says nothing of whether an answer
is right.

- **Data.** Eight questions, half of them in Ukrainian, kept as those of [Places](#places) are: the codes, the kind and
  the text's hash in `suites/lifelong-research/questions.json`, the texts beside the ignored set. Four **overviews** ask
  what the large parts of the collection, or of one area of it, are and what the documents of each tell. Four
  **multi-branch** questions ask of three or four rubrics at once, whose documents lie in three communities at the
  least.
- **What is counted.** The parts that a question looks for are taken from the served map as the run begins, by
  `design.json`'s `research`: the domains that hold 5 in 100 of the corpus's passages, or the communities of an area
  that hold as many of its domain's, and the communities in which a fifth of a rubric's documents lie. An answer
  confirms a part where it cites a passage or a document that lies there; a part that it only names is counted apart,
  since the map that opens a turn names every domain. Beside them: the documents of the rubrics that it cites, and how
  the model went over the map, which are the nodes that it entered by a list, went down, up or sideways to from
  another, and the calls that got a new text by a node, or by a passage or a document that a node had named first.
- **Commands.** Those of [the agent over a real corpus](#the-agent-over-a-real-corpus), with `lifelong-research` for
  `<suite>`. The run's folder gains `map.json`, where each passage and document lies.
- **Without the entity layer.** Two questions of each kind, those with the smallest hashes (`overview-2`, `overview-3`,
  `branches-1` and `branches-3`), are also read over a copy of the corpus in which there are no entities, as where an
  extractor found none: the nodes of the map, their sizes, borders and descriptions are the same, and no card, search
  or facet has a name. No command here makes the copy: it is a dump of the database restored beside it, the corpus's
  rows of the entity layer deleted, its passports' entity profiles emptied and its extractor's profile unbound (the
  list of entity types is read from it), and navigation and description started on it.
- **Cost and time**, a pass under `window-64k`: `google/gemma-4-26b-a4b-it` 34 and 38 minutes, 0.31 USD;
  `claude-haiku-5-5` 17 and 13 minutes, 0.19 and 0.16 USD.
- **The tools before N4** (2027-01-01), two passes of each model:

  | | `google/gemma-4-26b-a4b-it` | `claude-haiku-5-5` |
  |---|---|---|
  | parts that the overviews confirm, of 23 | 7, 7 | 13, 13 |
  | communities that the multi-branch answers confirm, of 17 | 15, 16 | 15, 15 |
  | documents of the subject that a multi-branch answer cites | 13.2, 11.2 | 19.5, 16.2 |
  | of all the documents that it cites, those whose text came by the graph first | 13 %, 5 % | 30 %, 57 % |
  | turns of 8 in which the model went down from a node | 1, 0 | 1, 1 |

  So a question that names its subjects is answered from nearly all of them, in three passes of four by search more
  than by the graph. In the overviews the model names and describes the parts that the opening shows it and seldom reads
  what lies in them: the answers to one (`overview-2`) name all seven parts in each of the four passes and cite nothing
  from any.
- **Without the entity layer** (2027-01-01), one pass of each model on the four questions: 10 of their 19 parts are
  confirmed by `google/gemma-4-26b-a4b-it` and 17 by `claude-haiku-5-5`, where 10 and 7, and 11 and 11, with it. No
  turn failed for want of a name. One pass of four questions shows no more than that.
- **Last result** (2027-01-02), the tools after N4, two passes of each model
  ([report](../docs/reports/graph-navigation.md#the-research-questions)):

  | | `google/gemma-4-26b-a4b-it` | `claude-haiku-5-5` |
  |---|---|---|
  | parts that the overviews confirm, of 23 | 4, 0 | 11, 13 |
  | communities that the multi-branch answers confirm, of 17 | 17, 16 | 16, 15 |

  The first model answers a multi-branch question in 16.2 calls where it took 30.0. Its overviews describe the parts by
  the map's own descriptions, and one turn of eight opened a passage. Without the entity layer, one pass: 9 and 18 of
  the 19 parts.

### The steps of recorded turns

What the turns of earlier runs did, counted ([plan](../docs/plans/graph-exploration.md), N3.3). No model is asked
and nothing is written.

- **Data.** The folders of runs of the agent's gate and of the lifelong corpus, each with its `run.json`.
- **Command.**
  `uv run python tools/agent/steps.py evals/runs/<run> ... --checked evals/runs/<run> ... [--beside evals/runs/<run> ...] [--counted evals/runs/<run> ...] [--twice evals/runs/<run> evals/runs/<run>]`.
  It prints what each call of the model was; how the nodes that `find_nodes` listed were entered; the steps that gave
  their context nothing (`tools/agent/idle.py`); what ending a look after two, three or four of them running would
  save and lose; what two passes of one build differ by; and how the model worked with its tools, as
  [below](#two-builds-read-together). It ends with 0 where such a number holds on the first runs and on those after
  `--checked`, by `design.json`'s `steps`. The runs after `--beside` decide nothing, and
  those after `--counted` are left out of what ending a look would cost.
- **Cost and time.** Seconds, 0 USD.
- **Last result** (2026-12-31, the recorded passes of A5H, N1 and N2 on both models): no number holds. In
  `window-64k` 0 to 9 steps in 100 are empty and no turn has three running
  ([report](../docs/reports/graph-exploration.md#the-audit-of-recorded-turns)).

### Two builds read together

What a change of the tools did to the agent's turns, read from the passes of the build before it and of the one
after ([plan](../docs/plans/graph-exploration.md), N3.6). No model is asked and nothing is written.

- **Data.** The folders of runs of the agent's gate and of the lifelong corpus, all of one window. An arm of the
  agent in them is named by its build and its pass: `before-1`, `now-2`. A folder keeps the bindings of one run, so
  two builds whose profiles differ have a folder each. The screening also takes a file of JSON, the references of
  the nodes that had a description before a pass, and reads from a run's folder `names.json` where it is there: by
  arm, question and the number of a step's row, the names that a list of nodes showed, which a record does not keep.
  No tool of the repository writes either. The first is the description service's rows of the corpus as they stood
  before the pass. The second is each recorded call of `find_nodes` asked again of the navigation that gives a node's
  card, which is that of the branch of N3.5 and not this repository's, its names kept only where the record holds a
  passage of the list, which is where the list's form showed them.
- **Command.**
  `uv run python tools/agent/arms.py screened <described.json> evals/runs/<run> ... [--recorded evals/runs/<run> ...]`
  prints each pass's turns by the way that they went into the graph: a node without a description that was
  described, an entity that a node's card named, a passage of a card, a node that a description linked to; and beside
  them the way that turns took before the cards, a listed node, which counts for nothing. Under a pass come the
  recorded passes of its model over its questions. It ends with 0 where a model has a counted turn.
  `uv run python tools/agent/arms.py paired evals/runs/<run> ...` gives a question the mean of its passes in each
  build and prints what the passes took and three rules, by `design.json`'s `arms`, `gate`, `narrow` and `passes`:
  quality (the cited documents of the subject, or the recall of the sweeps that name nothing, ahead by the exact
  paired test, and the other model not behind), economy (the median of the model's calls of a turn over the corpus
  with labels down by 15 in 100, for no more tokens) and no harm (on the questions of one fact, recall no more than
  0.03 lower and the model's calls no more than 1.1 times what they were). It ends with 0 where no harm holds on every
  model and none is behind.
- **The tools, by both programs** (`tools/agent/telemetry.py`). By model and family of questions, of each tool: the
  share of the turns in which the model calls it and its calls a turn; the shares of calls refused and repeated; of the
  lists of nodes, the share that came with fewer than eight whole cards, or than all the nodes of a shorter list; and
  the share that came to something, which is of `search` and `read` an answer or a note that cites a passage whose text
  the call gave first, and of a tool over the graph a later call that gets a new passage by a reference that it gave.
  And of the documents that the answers cite, the share whose text the turn's opening, a plain search, the graph, an
  entity or the session's earlier turns gave first; a reading by a passage's or a document's name is told by what gave
  that name first, so a passage that a node named and a search found is the search's. They decide nothing, and no
  number of calls is asked of a model.
- **Cost and time.** Seconds, 0 USD. The reading of N4, with the research questions, cost 8.08 USD.
- **Last result** (2027-01-02), the build before N4 and the one with it, both models, in `window-64k` and, for the
  questions of one fact, in `window-200k` ([report](../docs/reports/graph-navigation.md#the-set-that-can-stop-a-merge)):
  neither model is ahead and neither is behind. Questions of one fact take 0.71 and 0.91 times the calls in the smaller
  window, 0.89 and 0.79 times in the larger. No harm fails as it is written on `google/gemma-4-26b-a4b-it`, by one lost
  fact of 32, 0.031 where 0.03 is allowed, which the owner accepted.
- **The result before it** (2026-12-31), the build before a node's card and the one with it, which is on a branch and
  not merged, two passes of each on both models
  in `window-64k` ([report](../docs/reports/graph-exploration.md#the-two-builds-read-together-p)): neither model is
  ahead and neither is behind. An answer over the lifelong corpus cites 8.67 documents of the subject where it cited
  8.44 on `google/gemma-4-26b-a4b-it`, and 15.78 where 16.22 on `claude-haiku-5-5`; the recall of the 16 sweeps is
  0.340 where it was 0.303, and 0.390 where 0.370. A turn over the lifelong corpus takes no fewer calls of the model.
  No harm holds on the first model and
  fails on the second, whose questions of one fact took 1.116 times the calls. The screening before it had counted one
  turn of Haiku's twelve and none of the other's.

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
