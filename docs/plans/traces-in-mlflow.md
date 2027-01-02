# O1: traces in MLflow

Milestone O1, approved on 2026-12-29 after three reviews, which held it against the code and the source of MLflow
3.19.0; the cap of its live walk is 3 USD. It adds no stage: it gives the agent and the node descriptions a view of
their own work. The tree it was written on is `develop` at `fb36bbf0`; what it says of the code and of MLflow was read
there, and the sizes are those of recorded turns.

## Context

Today a turn of the agent or a written description can be followed only by log lines, stored rows and a debug switch
that writes files. Nobody can open one turn and see what the model was given, what it answered and why it called the
next tool. The owner's brief (2026-12-29) asks for that view:

| Asked for | Built by |
|---|---|
| a container with MLflow that comes up with the stack | O1.2 |
| project 1: every model call that describes a node, whether a user or the agent asked | O1.2 |
| project 2: the agent, with what is in its context, what comes out and the chain of reasoning | O1.3 |
| a light, natural fit with LangGraph and the model calls | decisions 2 to 4 |
| no trace that loses its context, and traces that are cleaned up | decisions 3 and 4, and the tests of O1.2 and O1.3 |

**Outcome.** With a chat provider set, `scripts/stack.py up` also starts MLflow and prints its address. The page shows
two projects. A turn is one trace: the question, each step of the graph, each model call with its messages, reasoning,
answer and tokens, each tool call with its arguments and result. A description is one trace with its model calls, the
repair included. Without MLflow, or when it fails, both services work exactly as now.

## Decided by the owner (2026-12-29)

| Question | Decision |
|---|---|
| Text in traces | **of every corpus**, wherever tracing is on. This closes RQ-9 and reverses "sizes, not text" |
| Start | **with a chat provider**, as the agent does; one variable switches it off |
| Pre-warming | traced too, with a tag `origin` = `on_demand` or `prewarm` |
| Retention | **14 days, by age**; a deleted session's traces stay until that age, and the README says so |

Taken without asking, reversible in review: the projects are named `agent` and `node-descriptions`; the page is
published on `127.0.0.1:8090`; the switch and the retention are one variable, `IG_TRACE_DAYS` (14; `0` = no tracing
and no container).

## What the code and MLflow say (`develop` @ `fb36bbf0`, MLflow 3.19.0)

- **Every model call has one door in each service.** Agent: `ask` in `Turns.begin` (`turns.py`), used by all graph
  nodes. Descriptions: `ask` in `generate.asked`, the repair's call included. Every generation, on demand, of parts
  or pre-warmed, passes `Generator.generated`.
- **The graph is built in one loop**: `for node in (opened, model, …): built.add_node(node.__name__, node)`.
- **Tools run on a thread pool** (`pool.submit(ran, …)` in `loop.results`), and a pool's thread does not inherit the
  caller's trace context (Python 3.15 here: `thread_inherit_context` is 0).
- **The correlation id already reaches every generation as an argument**: on demand the request's (`api.py` passes it
  into `Generator.start`), for pre-warming the job's (`prewarm.handler`). A turn's `describe` carries the turn's.
- **A node's parts are written before its own generation begins** (`Generator.start`: `climbed`, then `generated`),
  each part on a pool's thread.
- **The one-call LangGraph hook does not fit this graph.** It was run here before (Loop §2): each node's span takes
  the whole state, the history with it, and neither model calls nor tool calls show, because both are plain functions.
- **`mlflow-tracing`** is pure Python, 2.1 MB, and has what is needed. Its OpenTelemetry API version is already the
  locked one. It keeps no store: it sends to a server. Read in its source:
  - a span "without context" still takes the thread's active span as its parent; only an empty context gives a root;
  - its defaults suit a remote server, not a neighbour: each write waits 120 s and is retried 7 times; finished spans
    wait in a buffer of their own, on by default, before the queue that can be bounded;
  - at exit it drains its whole queue, however long the server takes, and Python itself waits for a write under way;
  - it sums a trace's tokens from its model calls itself, the cached ones too;
  - a span's input and output become text at the moment they are given, so a later change of the object does not show;
  - each span is sent as it ends, the trace's summary with the root;
  - an exception that is no `Exception` (`SystemExit`, `GeneratorExit`) ends its span as if all had gone well.
- **The two services end differently.** The agent's container has `init: true`, so a stop signal ends it at once and no
  exit step runs. The description service turns the signal into a normal exit (`worker.serving`), so that its job goes
  back to the queue: there the drain would hold it.
- **A blank variable counts as missing** in every service (`settings.load`), and a missing one takes the field's
  default. An extra of `ig-common` is installed only where a service's own dependencies name it, as `[vectors]` is.
- **MLflow deletes nothing by itself.** Its API deletes a project's traces older than a time, so many at a call. On
  SQLite its store sets a busy time-out of 20 s and no write-ahead log.
- **Size**: over 221 recorded turns, a trace with every request whole is 0.4 MB in the median and 3.5 MB at most (21
  model calls). A turn at its full budget of 40 steps may reach about 8 MB. A thousand turns are about 0.4 GB.
- The image is about 310 MB, has no PostgreSQL driver and names no user.

## Design decisions

1. **One process, one project.** The agent writes to `agent`, the description service to `node-descriptions`. No
   routing inside a process.
2. **Explicit spans, at the four doors above**, not the one-call hook. No node and no tool holds tracing code:

   | Trace | Spans |
   |---|---|
   | **`turn`** (agent): the question in, the answer with its citations out | `opened`, `model`, `tools`, … one per graph step, in order: what the step was given in short (counts, flags), what it decided, and the lines the loop itself added |
   | | under a step, **a model call**: messages, tools offered, limits; out: reasoning, text, tool calls, finish reason; model and tokens, the cached ones too |
   | | under a step, **a tool call**: name, arguments; out: the result as the model reads it, or its error. The loop's own first search and reading are there as well |
   | **`description`**: node, profile, origin in; the state written out | a model call for the first answer and one for the repair, whose prompt says what failed |

   Model calls keep the OpenAI message shape the gateway already uses, so MLflow draws them as a conversation. The
   provider's opaque `replay` field is left out **of a copy**: the request that goes to the gateway keeps it. Each
   request is stored whole: it is what the model was given, and the loop rewrites its context between steps.
3. **One small module, `ig_common/tracing.py`**, behind the extra `ig-common[tracing]` (as `vectors` is), so other
   services gain no dependency:

   | Name | Does |
   |---|---|
   | `start(url, project, days, cancelled)` | a daemon thread: sets MLflow up, tries again every 30 s (5 s since the live walk, PL-195) until it answers, then hourly deletes what is older than `days`, 100 traces at a call. Without a URL or with 0 days it does nothing, and MLflow is not even imported |
   | `root(name, given, session, **tags)` | the trace, as a context manager: **always a root**, whatever span is active on the thread |
   | `span(name, kind, given)` | a step inside it; **does nothing when no trace is open**, so a turn that began before the set-up leaves no fragments |
   | `tag(**tags)` | tags of the open trace, for what is known only later |
   | `chat(request)`, `Span.answered(answer)` | a model call: the gateway's request and its answer, with the tokens, for both services |
   | `Span.gave`, `.failed` | the output, an error |

   **MLflow's own settings**, set by the module before the import, so that they hold in a container, a local run and a
   test alike:

   | Setting | MLflow's default | Here |
   |---|---|---|
   | telemetry; its logging set-up | on | off |
   | a write's time-out | 120 s | 5 s |
   | its retries | 7 | none |
   | the buffer before the queue | on | off, so the queue is the only store |
   | the queue; sending threads | 1,000; 10 | 200; 2 |

   Sending is asynchronous; a full queue drops traces and says so in the log.

   **The package is installed where it is used.** `ig-agent` depends on `ig-common[tracing]` and `ig-description` on
   `ig-common[tracing,vectors]`; the extra pins `mlflow-tracing==3.19.0`. The Dockerfile needs no change. **A service
   that is told to trace and lacks the package stops at its start with that sentence**: it is a wrong build, not a
   server that is down, and the guard of decision 4 would otherwise hide it for ever.
4. **Tracing never changes a turn, a generation or a stop.** Every call into MLflow is guarded: a failure is one log
   line of its type, never of its text. `Stopped`, and whatever is no `Exception`, is passed through with the state
   `cancelled`; every other exception marks the span as failed. Each goes on unchanged. **A stop is not held by
   traces**: MLflow's exit step, which drains the whole queue, is replaced by ours, which gives it 1 s and drops the
   rest. A write under way can hold the description service for its 5 s and no longer, so it ends inside Docker's ten
   seconds with its own exit code. The agent ends at once, as now; what it had not sent by then is lost.
5. **Tags, for the list's filters:**

   | On | Tags |
   |---|---|
   | both | `corpus_id`, `profile`, `prompt_version`, `model` (as the gateway's answer names it), `state`, `correlation_id`, `epoch` and `run_id` of the graph's state that was read |
   | a turn | `turn_id`; its chat session is MLflow's session, so a conversation reads as one |
   | a description | `node_ref`, `kind`, `origin`, `repaired`, the `reason` and `message` of a failure |

   Tokens need no tag: MLflow shows a trace's sums itself. The descriptions a turn caused are found by its
   `correlation_id`; the parts written for a node carry that node's request's id.
6. **The container**, in a file of its own, `deploy/compose/tracing.yaml`: `ghcr.io/mlflow/mlflow:v3.19.0`, one worker,
   SQLite and artifacts on the volume `mlflow`, **the write-ahead log switched on in the file by the start line**, so that
   a reader of a long trace does not hold up a write, the health probe, `restart: unless-stopped`, the stack's hardening
   (read-only root, no capabilities, a `tmpfs` for `/tmp`), telemetry and background jobs off, allowed hosts named,
   published on the loopback alone. No service waits for it.
7. **The variables and their defaults.** One meaning everywhere, blank or missing alike:

   | Variable | `env.sample` | Compose | The service by itself | Bounds |
   |---|---|---|---|---|
   | `IG_TRACE_DAYS` | `14` | `${IG_TRACE_DAYS:-14}`, in `tracing.yaml` alone | `trace_days = 14` | a whole number, 0 to 3650; `0` is off |
   | `IG_MLFLOW_URL` | not named: nobody sets it | `http://mlflow:5000`, in `tracing.yaml` alone | `mlflow_url = None`, which is off | – |
   | `IG_MLFLOW_PORT` | `8090` | `${IG_MLFLOW_PORT:-8090}`, on the loopback | – | – |

   So a service started without `tracing.yaml`, by a test or by hand, traces nothing and needs no variable, and an
   existing `.env` that names none of them gets tracing with its next `up`.
   **`stack.py` takes the file** when a chat provider is set, the stack is not the stub one and `IG_TRACE_DAYS` is not
   zero; a value out of bounds stops the start and names the variable. It prints MLflow's address beside the page's. A
   later `up` without the file removes the container and keeps the volume.
8. **The documents follow the decision.** 11 §6 and Runtime §4 keep corpus text out of logs, metrics, events, jobs and
   errors as before, and allow it in the stack's own trace store, whose access and age they state. MLflow has no
   sign-in: who reaches the machine's loopback reads every trace.

## Work packages

| # | Id | Task | Type | Size |
|---|---|---|---|---|
| 0 | O1.1 | The plan, the roadmap's rows, RQ-9 closed | docs | S |
| 1 | O1.2 | MLflow in the stack, the module, and the descriptions' project | probe + code | M |
| 2 | O1.3 | The agent's project | code | M |
| 3 | O1.4 | The live walk, the report, the documents closed | measurement + docs | S |

One line, in this order. O1.2 carries the module together with its first user, so that it is proven end to end before
the agent is touched. **O1.3 starts from `develop` after A5H.1 (#498) has merged**: both touch `loop.py`, which stands
at 961 of its 1,000 lines there.

### O1.1 The plan

`docs/plans/traces-in-mlflow.md`, this plan; the milestone's row in both roadmaps; RQ-9 marked decided, with the date
and the four answers. Check: `check.py contracts`.

### O1.2 MLflow in the stack, and the descriptions

**First a probe, on the real server** (a scratch container and a scratch environment; no model, no money). It answers
what reading could not, and its findings go into the PR:

1. The package installs and imports on Python 3.15 beside the locked versions; what it adds in memory; whether a
   thread inherits context in the service's image.
2. The server starts hardened (read-only root, no capabilities) **on a volume that has just been created**, with the
   write-ahead log on, and again on the same volume; what memory it takes.
3. Hosts: the services' name and the published port are accepted, another name is refused.
4. The page draws our model span as a conversation, **with the reasoning visible**; if it does not show that field,
   the reasoning is also put first in the span's output. The list shows a trace's tokens, the cached ones too.
5. Whether a running turn already shows on the page. Noted, and nothing is built for it: the chat page follows a turn
   live, and MLflow is for the turn that has ended.
6. Neither the server, the page nor the package calls any outside address.
7. Deleting by age removes the spans too, and the file's space is used again.
8. **A stop with the queue full**, once with the server down and once with one that hangs: how long the process takes.
9. **A burst**: 4 senders, 300 traces of the recorded median size and 10 of 8 MB, while a deletion runs and the
   longest traces are opened. Every trace is stored, and the longest write is noted. The server may wait 20 s for its
   database and we wait 5: if a trace is lost all the same, one sending thread a service is tried next. The time-out
   is not raised past what a stop allows.

Then, tests first:

- **First, by themselves: the extra and the settings.** `tracing` in `ig_common`'s `pyproject.toml`; the dependency in
  `services/agent` and `services/description`; `uv.lock`; `mlflow_url` and `trace_days` in both services' `Settings`.
  Their tests: exactly these two packages name the extra; each service loads without the variables, with blank ones,
  and refuses `-1`, `3651` and a word; Compose's default is the field's own, as the deadline's test holds it today.
- `libs/ig_common/src/ig_common/tracing.py`, about 150 lines.
- `deploy/compose/tracing.yaml`; `scripts/stack.py` (`up`, the printed address, a hint with the variable's name when
  the image cannot be pulled); `env.sample`: `IG_TRACE_DAYS`, `IG_MLFLOW_PORT`.
- `ig_description`: `root` in `Generator.generated`, `span` in `generate.asked`, and in `generate` two lines that tag
  the trace (the prompt's version, the basis, the repair, a failure's reason); `tracing.start` in `__main__.py`.
- Tests, against a small HTTP server that records what is sent:
  - off: MLflow is not imported and every call passes its value through;
  - told to trace without the package: the start stops and says so;
  - the server answers only later: the start is not delayed, and tracing begins then;
  - the server refuses, hangs or dies: the generation's result is the same;
  - **a root opened inside another trace has no parent, and the outer trace goes on after it**;
  - **a process whose queue is full ends within 2 s when the server is dead and within 7 s when it hangs**;
  - a number beyond 64 bits, Ukrainian text, a value that is not JSON;
  - `cancelled`, a `SystemExit` with it, against failed, each raised again as it was; no fragment without an open trace;
  - the deletion asks for its own project, the right time, and 100 at a call until none is left;
  - the process connects to the server's address and to no other;
  - on demand, a repair, a failure, a domain whose parts are written first, and pre-warming: one trace per node, each
    without a parent, with the right `origin` and **the correlation id it was given**.
- `tests/test_edge.py` (the port on the loopback, restart with a probe, the sample file's names, the defaults),
  `tests/test_stack.py` (the file taken or not: by provider, `--stub`, `0`, blank, missing; a wrong value stops).
- Docs in the same PR: 06 (observability, configuration), 11 §2, §4 to §7, 01 §10, the matrix from PL-194, `README.md`
  (what it is, where, how to switch it off, that text is in it and for how long), `AGENTS.md`.

### O1.3 The agent

- `services/agent/src/ig_agent/traced.py`, about 70 lines: `node(fn)`, which wraps a graph step and accounts for its
  state in short, and `tool(…)`, a decorator for what executes a call.
- `loop.py`, **at most 5 lines more, counted in the PR**: the wrapper at `add_node`; the decorator on `ran`,
  `of_itself` and `written`; `pool.submit(copy_context().run, ran, …)`, **a copy for each call**, since one context
  cannot be entered by two threads. If A5H leaves fewer than 5 lines, room is made by moving code, not by the cap.
- `turns.py`: `root` around the turn in `_run` (all its ends: answered, stopped, failed with its code) and `span` in
  `ask`; `Kept` remembers the basis as it does the usage. `IG_AGENT_DEBUG` stays: the gate's tools read its files.
- `__main__.py`: `tracing.start(…, cancelled=(Stopped,))`; its settings came with O1.2.
- Tests, with a scripted model and MLflow's own span hook as the recorder: the whole tree of a turn, **four tools at
  once**, a hand-off, a repair, a step that returns a command; each model span holds exactly the request sent and the
  reply received, without `replay`, **and the gateway still gets it**; the loop's later change of a reply is not in it;
  two turns at once do not mix; a cancel while tools run leaves one trace, cancelled; a failed tool is marked and the
  turn is not; a turn that began before the set-up leaves nothing; **the transcript, the stored rows and the answer are
  the same with tracing on and off**.
- Overhead: the scripted turn on and off, 20 runs each. Held to at most 50 ms a turn, with the server up and down.
- Docs: Runtime §4 (Privacy, Observability), §9, criteria 7 and 8 (8 is rewritten: text is in the trace store and
  nowhere else), Loop §2 rewritten to what is built, 00, the agent's roadmap; 13 §4 and §9; the matrix.

### O1.4 The live walk

On a Compose project of my own, started by `stack.py up`. **Cap 3 USD** on the gateway's token counters; a step that
would pass it is not started. Models: the open model on its approved host, and one question on the Anthropic one.

1. Both projects are there after the first model call; the address printed by `stack.py` opens them.
2. A small synthetic corpus is loaded: its pre-warmed descriptions, each a trace; one asked for from the map; one that
   a turn's `describe` caused, found by the turn's correlation id.
3. Ten questions in one chat, one of them Ukrainian, one long, one cancelled.
4. MLflow is stopped during a turn: the turn answers. Started again: the next turn is traced, no service restarted.
   With MLflow down, each of the two services stops on a signal inside ten seconds, with the exit code it has today.
5. `IG_TRACE_DAYS=0` and `up`: no container, no trace, both services as before.
6. `tools/compose/traces.py` (about 60 lines) reads the walk's traces back over MLflow's API, checks each tree, its
   text and its tags, and prints the agent's tool calls by tool with the share refused or failed, and descriptions
   written against descriptions traced.

Report `docs/reports/traces-in-mlflow.md`, counts and codes only; screenshots of both projects on the synthetic corpus
in the PR; the roadmap's rows and the matrix closed.

## Critical files

New: `libs/ig_common/src/ig_common/tracing.py`, `services/agent/src/ig_agent/traced.py`,
`deploy/compose/tracing.yaml`, `tools/compose/traces.py`. Changed: `services/agent/src/ig_agent/{turns,loop,__main__}.py`,
`services/description/src/ig_description/{generator,generate,__main__}.py`, `scripts/stack.py`, `env.sample`, and the
`pyproject.toml` of `ig_common`, `agent` and `description` with `uv.lock`.

Reused as they are: the correlation id (`ig_common.http`, `ig_common.gateway`), `settings.Settings`, `logs`, the
hardening and probe anchors of `compose.yaml`, `Turns.begin`'s `ask`, `Generator.generated`.

## Verification

- **Per PR**: tests first, a hand mutant per rule (one context for all calls, a root that takes a parent, `cancelled`
  as an error, the guard removed, the state given whole, the deletion of another project, the exit's bound removed, the
  extra taken out of one service), an
  independent read-only review, `scripts/check.py` in full, CI and parity green.
- **Off is off**: without a provider, with `--stub` and with `0`, the resolved Compose files are byte for byte today's.
- **By eye**: for one turn, a person can say from the MLflow page alone what the model was given at each step, what it
  thought, which tool it called and why the turn ended. The screenshots show it.
- **End to end**: O1.4's walk and `traces.py`.

## Risks

| Risk | Answer |
|---|---|
| Corpus text now lies in a second store, without a sign-in | the owner's decision; loopback only, 14 days, one variable to switch it off, said in the README and in 11 §6 |
| A deleted session or corpus stays readable in MLflow until its age | the owner's decision; said in the README |
| MLflow is down, slow or full | nothing waits for it: asynchronous, one bounded queue, one attempt of 5 s; walked live in O1.4 |
| A stop hangs on traces that cannot be sent | 1 s for the queue, at most 5 s for a write under way (decision 4); the probe's item 8, a test, and the walk's step 4 |
| Tracing is asked for and never begins, with nobody told | a missing package stops the start; a server that does not answer is one warning, and one more line when it does |
| The image cannot be pulled, and `up` stops | the message names `IG_TRACE_DAYS=0` |
| The server does not run without root rights or with a read-only disk | the probe comes first; what it needs is granted by name and written down |
| Python 3.15 breaks the package | the probe comes first; the fallback is the OpenTelemetry SDK sent to MLflow's OTLP endpoint, the same four doors |
| A burst of pre-warmed traces or of an eval's turns meets SQLite's single writer | two sending threads a service, deletion 100 at a call; the write-ahead log; the probe's burst; O1.4 counts traces against descriptions written |
| The exit step, the exporter and the tags of an open trace reach into MLflow beyond its documented calls | one place each, the version pinned, and a test of each that fails when a new version moves them |
| A5H changes the same files | O1.3 waits for A5H.1 and adds at most 5 lines to `loop.py`; its stand does not take `tracing.yaml`, so its gate measures the same agent |

## Left out on purpose

- MLflow's one-call hook, evaluations, prompt registry, judges and its model gateway.
- Traces of navigation, retrieval, the gateway and the loading pipeline, and one trace across services: the
  correlation id links them. 11 §7's collector stays intended.
- **Another MLflow server by its address.** The services already read only an address, but it is more than a line of
  `stack.py`: such a server needs a sign-in passed to both services, project names of this deployment's own, and a
  rule for the hourly deletion, which would act on a store the stack does not own. Text would also leave the machine.
- **A tag that tells the page's request from the agent's.** The description service hears only navigation: it would
  take a new header through two services and two contracts. A turn's descriptions are found by its correlation id.
- MLflow behind the proxy with a sign-in; PostgreSQL as its store.
- A link from the chat page to a turn's trace; it is one line once somebody asks.
- Retiring the debug switch in favour of traces: after the gate's tools read MLflow.
