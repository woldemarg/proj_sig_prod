# E1 Evals and demonstrations: the data, the lists and the switch in one place

The plan of the milestone "E1 Evals and demonstrations" (epic #463, issues #464 to #472), approved by the owner on
2026-12-28.

## Context

The agent milestones are merged, and what they were measured with is scattered. The repository holds the tools
(`tools/agent`, `tools/compose`) and the reports, but not the data and the lists they ran on: the synthetic corpora,
the wide questions, the 24-question conversations, the big set of saved texts. The stack's files wire one chat
provider, Anthropic; the open model of the last gate was reached by settings that the repository does not have. The
start page offers one demonstration.

The owner's brief (2026-12-28, a voice note) asks for order:

| Asked for | Built by |
|---|---|
| keep every intermediate report and measurement that has value, before anything else | E1.0 |
| an `evals/` folder in the repository, on `develop`: the 150 titles, the synthetic corpora, the big set in place but ignored by git | E1.1, E1.4, E1.5, E1.7 |
| the lists the evals ran on (the 76 questions, the wide ones, the conversations) put in one system | E1.5, E1.8 |
| `env.sample` that says what goes where, and a switch between Anthropic and OpenRouter that builds the whole live stack | E1.2 |
| with a provider and its key: descriptions on and the chat up by default | E1.2 |
| buttons on the start page for the demonstrations, each with a short scenario, whether or not a corpus exists | E1.4, E1.6, E1.7 |
| the evals thought through as a whole | `evals/README.md` and a run's record (decisions 2 and 10) |

**Outcome.** A clone with a provider chosen and its key set starts with `scripts/stack.py up`; the start page shows
three demonstrations; pressing one builds its corpus with descriptions and a chat. **A demonstration is a preset
over the loader every corpus uses**: a card, the corpus's settings and the name of a source. `evals/README.md`
gives each suite a card, and the runs that ask a model or grow a map leave one record of the same shape.

## Decided by the owner (2026-12-28)

| Question | Decision |
|---|---|
| The big corpus's button | the server loads the texts **in the scenario's order**, batches sealed by size, the last act's retirement at the end; not wave by wave |
| Naming in a public repository | `env.sample` names OpenRouter and gives the open model's id as the default; **the variable that pins the host stays empty** in the repository |
| The agent | **every demonstration's corpus has it**, whatever its card brings, on a deployment with a chat provider |
| Texts in the live checks | all three sets may go to the open model at OpenRouter, pinned to the approved host; **cap 5 USD**, past it the run stops and asks |

Taken without asking, and reversible in review:

- Both splits of the synthetic corpus are committed (3.5 MB each), as a frozen snapshot (decision 9).
- **A key alone no longer turns the chat on**: the switch does. A variables' file written before E1.2 needs one line
  (under E1.2).
- The button "Load the demonstration" becomes three cards.

## What the code says (`develop` @ `515caf3`)

- **A load is already a server job.** `POST /v1/corpora/{id}/submissions:load` takes titles, writes them as rows of
  `ingestion.submission_titles` (an ordinal and a title) and enqueues `ingestion.load_articles`; `loader.handler`
  fetches each row's article, registers it over the loopback, waits, seals, and ends with
  `ingestion.load.completed.v1`, which starts the one pre-warm. It resumes by the rows that hold no document.
- **The loader has one shape of document and two sources.** `loader.Document` is a tuple of external id, title,
  content and media type: no metadata, no retirement. `directory` and `articles` give such tuples to `load`, from
  the host, as a command; the job uses `fetch` alone. A fetched article's external id is the source's title.
- **`tools/agent/ready.py` registers documents in a loop of its own**, because the loader cannot send `metadata`.
- A document is unique by corpus and external id. The API's list filters by state and by submission, not by external
  id, so a client finds what a retirement names by paging the list, as `waves.titled` does by title.
- **The page's demonstration** is `web/demo/titles.txt` (150 titles) and `web/demo/entities.json`, read as static
  files; `creating(true)` in `web/app.mjs` fills the dialog, and the form's submit creates the corpus and calls
  `load`.
- **The gateway speaks to an OpenAI-compatible server** (`openai_chat.py`), but has no field for a router's host.
  The routes file is chosen by `./gateway.${IG_EMBEDDER:-qwen3}${IG_ANTHROPIC_API_KEY:+-chat}.json`; `anthropic`
  is the only backend that the `-chat` twins' chat routes name. `api.load` already stops on a path that is a folder,
  with the system's own words. The CI workflows name no routes file.
- **Defaults.** `IG_COORDINATOR_DEFAULT_PROFILES` gains `summary=default` with a key; no `agent` profile is a
  default, though the coordinator lets one be. `window-200k` hands off at 140,000 tokens, and `profile.unfit`
  refuses it on a route of a smaller window, so a turn there ends in `conflict`.
- **A summary has 60 seconds in all.** `description_request_deadline` is 60 s, "its retries and repair included",
  and the claim's lease 120 s, which the service holds above the deadline; neither is a Compose variable. The
  agent's own wait for a call is 300 s.
- **The synthetic corpora** come from `tools/agent/planted.py`: 800 documents with `date` and `kind` in one JSON
  list, and `truth.json` with 76 questions (10 each of sweep, profile, roster, focused; 20 comparison; 6 chain;
  6 follow-up; 4 overview; 38 English, 38 Ukrainian). `ready.py check` writes `where.json`, which depends on the
  deployment, into the data's own directory.
- **The wide questions, the conversations and their probes** are not in the repository.
- **The big set**: `manifest.json` (3,219 documents in 62 waves, `retire.ids`) and `texts/`, 49 MB, in the ignored
  `/corpora/`. `lifelong.py run` registers each document as its manifest `id` and `title`, from
  `texts/<act>/<id>.txt`, retires by title, and writes its records into the set's own folder.
- Compose resolves a default nested in an alternative (`${A:+…${B:-x}}`).
- The matrix ends at PL-187 and the migrations at 0047. No open pull request; four open issues, none of this work.

## Design decisions

1. **Mechanics.** GitHub milestone "E1 Evals and demonstrations", one epic, one issue (Ukrainian) and one PR
   (English) per package into `develop`, branches `e1/<id>-<slug>`, chained where they share files. E1.0 changes
   nothing in the repository and has no issue.
2. **The layout keeps three things apart**: what a deployment may load, what an answer is held against, and what a
   run left.

   ```text
   evals/
     README.md               a card for each suite; the shape of a run's record
     demos/                  the one folder a service sees, read-only
       wiki-150/             demo.json, titles.txt, entities.json
       agent-cases-dev/      demo.json, documents.jsonl, entities.json
       lifelong/             demo.json, scenario.json; set/ (documents.jsonl, manifest.json, texts/), ignored by git
     suites/                 never mounted into a service
       agent-cases/          SHA256SUMS, long.json
         dev/                truth.json, questions.md
         test/               truth.json, questions.md, documents.jsonl
     runs/                   a run's records, ignored by git
   ```

   One mount, `evals/demos`, and one variable, `IG_INGESTION_DEMONSTRATIONS`, which names the same folder in a
   container, in a local run and in a test. A new demonstration is a folder: no Compose line.

   **A suite's card** in `evals/README.md`: its data and questions, the command ready to copy, what it costs (none,
   the stack's own models, or a paid model), how long and how much it took last time, and its last result with the
   report that holds it. The suites that stay where they are (`tools/topology`, `tools/retrieval`,
   `tools/parity`) get a line each. Nothing there names a machine, a folder outside the repository or a stand.
3. **The loader has one record and three sources**, for a person's own corpus, for the tools and for a
   demonstration alike. A record is a document to register (external id, title, content, media type, `metadata`)
   or a retirement of one by its external id. A source is a function that gives records:

   | Source | Reads | Kind |
   |---|---|---|
   | `jsonl` | a file of JSON lines: a document with its `text` inline, or with a `path` to its file beside it; or `{"op": "retire", "external_id": …}` | local, the same on every run |
   | `directory` | a folder's `.txt` and `.md` files: the path as external id, the name as title (as now) | local, the same on every run |
   | `articles` | a file of titles, each asked of the article source (as now) | **live**: it needs the network, and gives the source's text of that day |

   A file's retirements are applied after its documents are sealed, as one batch; then the corpus is sealed until
   nothing is pending, whatever was deleted. The service knows nothing of a set's inner form: the synthetic
   corpus and the big set are both `jsonl`. Another format of document is a reader that gives the same record.
4. **A demonstration is a folder with `demo.json`**: `title`, `about` (the short scenario, in plain words, no
   topic word), `corpus_id` (the suggested id), `documents` (their number), `source` (`type`, one of the three,
   and its file or folder), and optionally `entity_types` (a file) and `profiles` (whole profile objects,
   registered before the corpus is created). Nothing else: no logic of its own in ingestion. **A card's profiles are
   laid over the deployment's defaults, never in their place**: bindings named when a corpus is created replace the
   defaults whole, the agent with them, so the corpus is created without any and then bound to its own bindings with
   the card's put over them, as `ready.py` does. A card cannot bind or leave out an `agent` or a `summary` profile:
   the listing refuses a `demo.json` with one, and what a corpus of the deployment has, each demonstration has.
5. **One job loads every source.** `submissions:load` takes `titles` or `demonstration`, never both. The
   documents a source declares become the submission's rows in order, each with its **external id** (a new column;
   a title of `articles` has none until it is fetched), so a row says which document it is, and a resume matches
   by it. The progress, the retry and the pre-warm are the ones there are. The job's and the table's names stay:
   renaming them is a change of contract for no gain, and the specification says what they now hold.
6. **The provider switch is a file name.** `IG_CHAT_PROVIDER` is empty, `anthropic` or `openrouter`; the gateway
   mounts `gateway.<embedder>[-<provider>].json`. Each provider's routes file names its own backend, key variable,
   model and timeouts, so both keys may sit in the variables' file at once and the switch picks.
7. **The host is pinned by a variable the routes file names.** A backend gains `hosts_variable`; its value is cut
   at commas, each name trimmed and the empty ones dropped. With a name left, an `openai` chat request carries
   `provider: {order: […], allow_fallbacks: false}`; with none, a value of blanks included, nothing is sent. This
   replaces the relay.
8. **With a provider, a new corpus has descriptions and an agent**: the defaults gain
   `summary=default,agent=${IG_AGENT_PROFILE:-window-200k}`. A model of a smaller window names its profile there,
   beside `IG_AGENT_CONTEXT_TOKENS`. Existing corpora keep their bindings. **This amends decision 5 of
   [ADR 0012](../ssd/adr/0012-question-answering-agent.md)**, on the owner's word: "no default set holds one" becomes
   "a default set holds one where the operator has chosen a chat provider". Its second clause stands: the two ids that
   `env.sample` gives have each held the gate against plain retrieval
   ([report](../reports/agent-service.md)), one of them with the first version of the instruction; an id the operator
   puts in their place is theirs to measure, and `env.sample` says so.
9. **The synthetic files are a frozen snapshot, version 1.** `SHA256SUMS` lists them and a test holds them to it;
   nothing rewrites them. A second test holds the generator's output to the same hashes for as long as it serves
   that version. A change of the generator that would change those bytes writes a new set under a new name and
   takes the second test with it, so history gains no second copy of the same set.
10. **A run leaves `run.json`** in its folder under `evals/runs/`, of the shape that
    [`evals/README.md`](../../evals/README.md#a-runs-record) gives, written by one function for the three runners that
    have a run to compare: `agent_gate.py`, `long.py` and `lifelong.py run`. `passes.py` reads the gate's; the others
    are checks that pass or fail, and leave none.
11. **Three times are set together, from a measurement.** The `summary` route's read timeout, the description's
    deadline and the claim's lease must stand in that order, each above the one before. E1.2 measures about 30
    summaries on the open model first, then sets the three; the deadline and the lease become Compose variables
    with one default for both providers, since at the fast one the route's own timeout still bounds an attempt. A
    test holds the order across the routes files and `compose.yaml`. **Two more times depend on them.** The lease less
    the deadline is also how long a claim waits for a free place (`generator.spare`), so the lease stays at least 60 s
    above the deadline, as now, and the test holds that too. The agent's `describe` waits `describe_seconds`, 60 s in
    each shipped profile, and then says that the text is not ready: where the probe needs a deadline above 60 s, that
    wait is short of it, and the package says whether the profiles follow.

## Work packages

| # | Id | Task | Type | Size |
|---|---|---|---|---|
| 0 | E1.0 | The archive, outside the repository | housekeeping | M |
| 1 | E1.1 | Plan, `evals/` with its README, ignore lines, roadmap row | docs | S |
| 2 | E1.2 | The chat provider's switch: Anthropic or OpenRouter | code + probe | M |
| 3 | E1.3 | The loader: one record, three sources, retirement | code | M |
| 4 | E1.4 | Demonstrations in ingestion: the listing, a load by name | code | M |
| 5 | E1.5 | The synthetic corpora, their questions and a run's record | code + data | M |
| 6 | E1.6 | The start page: the demonstrations' cards | code | M |
| 7 | E1.7 | The big set in its place | code | S |
| 8 | E1.8 | The wide questions and the conversations in the repository | code | M |
| 9 | E1.9 | The live walk, the report, the documents closed | measurement + docs | M |

Order: E1.0, then E1.1. After it two lines run side by side: **E1.2**, and **E1.3 → E1.4 → … → E1.8**. They share
`README.md`, `AGENTS.md`, `tests/test_edge.py`, chapter 11 and the matrix, which the later branch rebases. E1.9 needs
both.

### E1.0 The archive

Done on 2026-12-28, first and alone. The records of the earlier runs (logs, tables, scored answers, recorded requests,
every draw of the synthetic corpora) were gathered in one place outside git and checked there: counts, bytes and a
search for keys. Nothing of it enters the repository, and nothing was deleted.

### E1.1 Plan and skeleton

`docs/plans/evals-and-demonstrations.md` (this plan);
`evals/README.md`, first version: the layout, the card's fields with each suite's row marked by the package that
fills it, and the fields of `run.json`; `.gitignore` gains `/evals/demos/lifelong/set/` and `/evals/runs/`, and
**keeps `/corpora/`** with a note that it is the set's earlier place, so a folder left there never shows as new
files; the milestone's row in `12-implementation-roadmap.md` §2; `AGENTS.md`'s pointer and a row for `evals`.
Check: `check.py contracts`.

### E1.2 The chat provider's switch

- **`env.sample`**, the chat block rewritten so that it reads top to bottom as "choose, then fill":

  | Variable | Default | Says |
  |---|---|---|
  | `IG_CHAT_PROVIDER` | empty | empty: no chat model, so no descriptions and no agent; `anthropic`; `openrouter` |
  | `IG_ANTHROPIC_API_KEY`, `_MODEL`, `_BASE_URL` | as now | read under `anthropic` |
  | `IG_OPENROUTER_API_KEY` | empty | read under `openrouter` |
  | `IG_OPENROUTER_MODEL` | the open model's id | the model of `summary` and, unless `IG_AGENT_MODEL` says otherwise, of `agent` |
  | `IG_OPENROUTER_BASE_URL` | the provider's address | |
  | `IG_OPENROUTER_HOSTS` | empty | the hosts that may serve the model, by their names at the provider, in order, commas between; empty, the provider picks. Hosts differ in speed, window and tool calling, so a measured deployment names one |
  | `IG_AGENT_MODEL`, `IG_AGENT_CONTEXT_TOKENS` | as now | empty: the chosen provider's model; the window a turn may fill |
  | `IG_AGENT_PROFILE` | `window-200k` | the `agent` profile a new corpus binds; a window under 200,000 tokens takes `window-64k` or `window-32k`, or its turns are refused |
  | `IG_DESCRIPTION_REQUEST_DEADLINE`, `IG_DESCRIPTION_GENERATING_LEASE` | from the probe | decision 11 |

- **The probe, before the numbers are written** (cents, on the synthetic corpus): about 30 summaries on the open
  model, seconds to each one's end, the median and the most. From it: the three times
  of decision 11. The `agent` route keeps 290 s, under the agent's 300 (measured earlier: 8,000 tokens took up to
  240 s).
- **Routes files**: `gateway.<embedder>-chat.json` renamed `-anthropic`; new `gateway.<embedder>-openrouter.json`
  with an `openai` backend and `hosts_variable`. **The old names are searched for through the whole repository**:
  the documents that describe the present (`AGENTS.md`, `docs/ssd`, `docs/agent`, `README.md`), the tools and the
  tests follow; the plans and reports of earlier milestones stay as written.
- **`models.yaml`**: the mount of decision 6; both providers' variables passed to the gateway; the defaults of
  decision 8; the two description variables.
- **Gateway**: `Backend.hosts_variable`, in `NAMES` so it is never expanded or printed; `openai_chat.translated`
  adds the field by decision 7. **A routes path that is not a file** stops the start with a sentence that says so
  and names what chooses the file: the embedder and the chat provider, with the provider's three values. This
  serves a start by `docker compose` alone, where no script has checked the switch.
- **`scripts/stack.py up`** refuses a provider it does not know and a provider whose key is empty, naming the
  variable, before anything starts; it prints the provider and the model, never a key. Two things are **hints and
  stop nothing**: a key set under an empty switch (both keys may sit there on purpose), and a profile named for a
  larger window than `IG_AGENT_CONTEXT_TOKENS` (the agent's own rule decides, and says which).
- Tests first: the body with names, with blanks, without; an embeddings request untouched; the start on a folder;
  `tests/test_edge.py` (the interpolations; every variable of the Compose files in `env.sample`; the order of
  decision 11); `tests/test_compose_demo.py` (six routes files, each with its key variable).
- Docs: 08 §3.1, 06 (the deadline and the lease as variables), 09 §3.2, 11 (files, variables, what leaves the
  deployment), 13 and ADR 0012 (decision 8), the roadmap's decisions table (a second chat provider), the matrix from
  PL-188, `README.md` §3.2, §3.4, §5.7, `AGENTS.md`.
- **For a variables' file that exists already** (said in the PR): with a key of the provider there is, one line,
  `IG_CHAT_PROVIDER=anthropic`. To change to the other: `IG_CHAT_PROVIDER=openrouter`, its key as
  `IG_OPENROUTER_API_KEY`, and the host in `IG_OPENROUTER_HOSTS`.

### E1.3 The loader: one record, three sources

No API changes here: the loader as a command and as a library, which everything after it stands on.

- `ig_ingestion/loader.py`: the record of decision 3 in place of the four-part tuple; the source `jsonl`, read a
  line at a time (a text inline, or a `path` resolved inside the file's own folder; a line that is neither, or
  whose `op` is unknown, stops the load with its line number); `directory` and `articles` give the same record;
  `_register` sends `metadata`; `load` applies a file's retirements after its seal and seals again without
  condition.
- The command gains `--jsonl FILE` beside `--directory` and `--titles`.
- `tools/compose/waves.py` and `lifelong.py` take the record. `tools/agent/ready.py load` loses its own loop and
  calls `loader.load` on the `jsonl` source, so a document reaches a corpus by one piece of code.
- Tests first: each record form; a path that climbs out of the file's folder; a retirement of a document the
  corpus holds, of one already gone (done, not an error) and of one it never held (refused), each told from the paged
  list; a stop between the deletions and the seal, then a second run: one batch of retirements, no more; `directory`
  and `articles` as before.
- Docs: 02 §6.5 (the record, the three sources, which is live and which is the same on every run), the matrix.
- Skipped: titles or metadata read from a file's own heading; readers of other document formats. Each is a
  function that gives the record, added when its format arrives.

### E1.4 Demonstrations in ingestion

- Contract first (`ingestion.openapi.yaml`): `GET /v1/demonstrations`, for a reader: name, title, about,
  documents, the source's type, `available` with a reason when it is not, the entity types and profiles inline;
  `submissions:load` with `titles` or `demonstration`. Roles are as they are: a reader lists; registering a
  profile and creating a corpus are an administrator's, a load an operator's.
- Migration `0048_ingestion_load_external_id.sql`: `external_id` on a submission's rows.
- `ingestion`: the folder from `IG_INGESTION_DEMONSTRATIONS`; `api` (the listing; the load's rows from the
  source's declared documents); `loader.handler`, one loop for every source: a row's record from its source, the
  article source for `articles`, matched by external id on a resume; a file's retirements as in E1.3.
- **The trust boundary.** A name matches `[a-z][a-z0-9-]*`. Every file a `demo.json` names, and every `path` of a
  record, is resolved and must lie inside its demonstration's folder (`resolve()` then `is_relative_to()`), so a
  link that points out is refused as a path that climbs out is. An unknown name is `not_found`.
- **One broken folder does not empty the list**: a `demo.json` that cannot be read or lacks a field makes that one
  demonstration not available, with the reason, and the others are listed.
- `compose.yaml`: `../../evals/demos` mounted read-only on `ingestion`, in the stub stack too; `Caddyfile`: the
  route to ingestion; `tools/compose/edge.py`, `tests/test_edge.py`.
- `evals/demos/wiki-150/`: `demo.json` with the `articles` source, **its card saying that it is the live one**:
  it needs the network, and its articles are the source's of that day; and copies of the page's two files, held
  equal to them by a test until E1.6 removes the page's.
- Tests: the listing over a temporary folder (present, files absent, malformed beside a sound one); a load by name
  (rows with their external ids, the job's input); both or neither source; a path and a link that leave the
  folder; the handler on a `jsonl` source with metadata, its resume after some rows are done, and a source whose
  file lost a declared document (the row is skipped with the reason). `first_run.py` also reads the listing.
- Docs: 02 §7.7 (a row, its external id, what the job's name now covers), 10 §5 (the job's input), 11, the matrix,
  `evals/README.md` (the card of the first run).

### E1.5 The synthetic corpora, their questions and a run's record

- `planted.py` writes `documents.jsonl`, `truth.json` and `questions.md`, a table of the 76 questions (id, family,
  language, the question, how many items it expects). `design.json` names where each committed corpus lies: the
  dev split's documents in `evals/demos/agent-cases-dev/`, its truth in `evals/suites/agent-cases/dev/`, the test
  split whole in `evals/suites/agent-cases/test/`. The tools take the design's name, or a directory for a corpus
  written elsewhere. `SHA256SUMS` and the two tests of decision 9.
- `evals/demos/agent-cases-dev/`: `demo.json` (source `jsonl`), `entities.json` of the design's types, the
  analytics profile with the design's resolution. A test holds both to the design and the shipped profile, which
  `ready.py load` goes on reading.
- **The data becomes read-only for the tools**: `ready.py check` writes `where.json` into the run's folder, and
  `agent_gate.py` and `passes.py` read it from there.
- `tools/compose/run.py`: the one function of decision 10; `agent_gate.py` calls it when it reads a run.
- Docs: `evals/README.md`, the suite's cards (the gate of 76 questions against plain retrieval; several passes) and how
  the earlier corpora are written again from their seeds; `docs/agent/05` where it names the corpus's files;
  `AGENTS.md`'s row of `tools/agent`.

### E1.6 The start page

- A block "Demonstrations" above the corpora's table, always shown: a card for each demonstration of the listing
  with its title, scenario, number of documents and "Load"; the live one is marked; one that is not available says
  why and has no button.
- The dialog there is, filled from the card (id with the next free suffix, title, entity types). On submit: each
  profile registered, the corpus created on the defaults, the card's profiles put over its bindings, `load` by name. A
  test holds that a corpus of a card with a profile of its own keeps `summary` and `agent`; where a corpus
  has got none, since the deployment has no chat provider, the page says so and names what sets one. The old button and
  `web/demo/` go; "Show an example" reads the first demonstration's entity types.
- Files: `web/start.mjs`, `web/api.mjs`, `web/app.mjs`, `index.html`, `style.css`; `tools/compose/first_run.py`'s
  path. Tests: `tests/web/start.test.mjs`, `api.test.mjs`, `corpus.test.mjs`; every string set as text.
- Docs: 07 §9, `README.md` §4, `AGENTS.md`'s row of `web`. Screenshots of the start page in the PR.

### E1.7 The big set

Nothing of it is new code in the service: the set becomes a `jsonl` source.

- `tools/compose/lifelong.json` moves to `evals/demos/lifelong/scenario.json`; `lifelong.py build` writes
  `documents.jsonl` beside `manifest.json` (each document with its `path`, in the manifest's order, then the last
  act's retirements), and one command writes it for a set already built. `lifelong.py run` reads its documents
  from that file and groups them by the manifest's waves, so the button's corpus and the recorded run's hold the
  same ids and titles; a test holds the file to the manifest.
- **A run's records leave the set**: `lifelong.py run` writes into `evals/runs/`, with `run.json`, and `table` reads
  from there, so the mounted folder holds data alone.
- `demo.json` with the `jsonl` source; its scenario told by the six parts, in codes.
- The set itself reaches a checkout by one copy (49 MB), outside git. The suite's card says the texts are not
  distributed, and how a set is built from one's own.
- Docs: `evals/README.md`, the root `README.md` (the second demonstration's section names both old paths), `AGENTS.md`.

### E1.8 The wide questions and the conversations

- `evals/suites/agent-cases/long.json`: the wide questions (which ids are joined, the lead sentence in each
  language), the two conversations of 24 questions, the six probes of each with what each has to recall.
- `tools/agent/long.py`: the two runs and their scoring by `score.py`'s rule, within `agent_gate.py`'s ledger, with
  `run.json`: a port of about 200 lines, with tests on recorded turns.
- A test that every id of `long.json` is a question of the split it names.
- Skipped: arms of several windows in one run. A smaller window is the stack's (`IG_AGENT_CONTEXT_TOKENS`) and the
  corpus's profile (E1.2), so it is a run of its own.
- Docs: `evals/README.md`, `docs/agent/05`, `AGENTS.md`.

### E1.9 The live walk and the close

On a Compose project of its own, started from the last branch with `stack.py up` and `IG_CHAT_PROVIDER=openrouter`.

**One ledger for the whole walk.** Before a step and after it the gateway's token counters are read by route, so
the descriptions a load writes are counted with the chat's turns, and the provider's own figure for the key is
read beside them as the check. A step that the ledger's projection puts past 5 USD is not started.

1. Each demonstration loaded by its card.
2. Three questions in each corpus's chat; on the synthetic one they are of its list, one Ukrainian, and scored.
3. On the synthetic corpus `ready.py check` holds, then ten questions of the gate.
4. A folder of a person's own, loaded by the command with `--directory` and again as a `jsonl` file: the same
   documents in the corpus both ways.
5. The `anthropic` path: the Compose files resolved and the gateway started on its routes file; one live request
   only if the account answers.

**What the walk has to show before the milestone closes**: each demonstration reaches a served map from its card;
each of the three corpora binds an `agent` profile, and its chat gives an answer with a source; the spend is within the
cap. **What it reports beside the last numbers of the same model, deciding nothing**: time to the first map and to the
load's end, documents failed; descriptions written, cut and failed; the agent's tool calls by tool and the share
refused or failed; the ten questions' recall and support.

Report `docs/reports/evals-and-demonstrations.md`, counts and codes only. Every card of `evals/README.md` filled;
`README.md`, `AGENTS.md`, the roadmap's row and percent, the matrix.

## Left out on purpose

- A class or protocol for a source: three functions that give records, and a table that names them.
- New names for the job `ingestion.load_articles` and the table of a submission's rows.
- Retirements in the middle of a file, applied in the order of its lines: a file's retirements follow its
  documents. `waves.py` keeps its own retirement by title for the recorded run.
- Readers of other document formats, and titles or metadata taken from a file's heading.
- An exact replay of the big set wave by wave from the button: the host command records that.
- A page for running evals or reading their results; a tool that compares two `run.json`.
- A third provider, or one variable set for any OpenAI-compatible server: the two files are the pattern to copy.
- A summary profile measured for the open model: the default one is used and E1.9 reports what it does.
- The agent on by default in the stub stack; rewriting earlier reports to the new paths.

## Working rules for every PR

- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only one.
- A contract file changes first, as a commit of its own; the specification changes in the PR of the code; a
  deviation is a row of the matrix. A schema change is a new migration; none is edited once it has merged.
- Tests first; a hand mutant per new rule; an independent read-only review of the diff before the PR
  (`pr-review`, `ponytail-review`, the quality checklist); its findings applied or declined in the PR's body.
- No module past 1,000 lines. Wording names no example topic; no machine path or folder outside the repository in a
  file or a PR; the diff and the PR text are searched before a PR.
- Issues in Ukrainian, PRs and commits in English, no attribution trailer. Only the owner merges.

## Verification

- **Per PR**: the full gate and the package's named tests; CI and the parity workflow green.
- **The switch**: `docker compose config` under each value of `IG_CHAT_PROVIDER` mounts the file it should;
  `stack.py up` with a provider and no key stops with the variable's name; a start by `docker compose` alone with
  a wrong value stops at the gateway with the sentence of E1.2; with the switch empty the stack is as today.
- **The boundary**: inside the `ingestion` container `evals/demos` is there and neither a `truth.json`, the test
  split nor `runs/` is; the service started locally with the variable on `evals/demos` lists the same three.
- **One loader**: the command with `--jsonl`, the command with `--directory` and a load by name give a corpus the
  same documents for the same texts.
- **A load by name**: the stub stack lists three demonstrations, the big one not available; the synthetic one
  loads to a served map there, without a model.
- **The page**: `node --test tests/web/*.test.mjs`; by hand and by `frame.mjs`: the cards with and without
  corpora, a load's progress, the chat tab on the new corpus.
- **End to end**: E1.9's walk.
- **Regression**: with `IG_CHAT_PROVIDER` empty no request reaches a chat route; a load by titles behaves as
  before; `lifelong.py build` and `run`, and `waves.py`, work on the record and the new paths.

## Risks

| Risk | Answer |
|---|---|
| After the merge a stack that had a key has no chat until the switch is set | said in the PR and the README, with the one line to add; `stack.py` prints the hint when a key is set under an empty switch |
| A wrong value of the switch makes Docker mount a folder in place of a file, and on some hosts create it beside the routes files | `stack.py` refuses the value first; without the script the gateway stops with a sentence that names the switch |
| A model of a smaller window is given `window-200k`, and every turn is refused | `IG_AGENT_PROFILE`, said beside the window in `env.sample`; `stack.py`'s hint; the refusal itself names the rule |
| A slow summary outlives its deadline and is paid for again | the probe of E1.2 and the order of decision 11, held by a test; E1.9 counts descriptions failed |
| The host's pin is sent to a server that does not know the field, or as an empty list | sent only with a name left after trimming; read under `openrouter` alone |
| A record's path or a demonstration's file leaves its folder | names by pattern, paths resolved inside the folder, tests with a climbing path and a link |
| The loader's record breaks a tool that built the old tuple | `waves.py`, `lifelong.py` and `ready.py` change in the same PR, E1.3, with their tests; the regression row above |
| A source's file changes between a load's request and its resume | rows are matched by external id; a document the file no longer has is skipped with the reason, as a title without an article is |
| 3,219 documents queued at once strain the model servers or the queue | the job registers in order and the worker's pace is the stack's; E1.9 reports the load's time and failures; the earlier run lost one document to a server's firewall |
| The retirement is deleted and never sealed, or sealed twice | the seal after it is unconditional and seals only what is pending; the test of a stop between the two |
| A later change of the generator rewrites megabytes in history | decision 9: a frozen snapshot, a new set under a new name |
| Batches by size blur the scenario's acts | accepted by the owner's choice; the card says the map grows in fewer, larger steps than the recorded run |
| The descriptions of a big load are spent outside the count | one ledger from the gateway's counters by route, with the provider's own figure as the check |
