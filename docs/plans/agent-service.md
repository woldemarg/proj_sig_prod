# A5 Agent service

The milestone's plan, approved by the owner on 2026-12-25.

## Context

Increments A1 to A4 of `docs/agent` are built and their gates read: every node has an entity profile and a
description, `navigation` has the scope with its five read operations and a scoped search, and `llm-gateway` calls
tools on two kinds of backend. What is left is A5, the agent itself: nothing yet asks a question of the graph.

The owner's brief for A5 (2026-12-25): a full chat with the agent inside the map's page, as **a second tab of the
right-hand panel** beside a node's details; a long, sourced answer to a research question; and, while the agent
works, **what it does written out as one continuous canvas in the manner of Claude Code**: each tool call named and
highlighted with a short account of what it was asked and what came back, the model's intermediate reasoning
between calls, and the final answer in the same flow.

**Outcome.** A corpus that binds an `agent` profile shows a Chat tab on its map. A reader asks; the canvas fills as the
agent works; the answer cites passages one click from their text; a follow-up goes on in the same session. The service
is the ninth, in its own container, reaching models only through the gateway and the graph only through navigation. A
measured gate on a synthetic corpus says whether the agent beats plain retrieval, on two models. What the agent's tools
need first, an entity's stored chunk counts (A5.0), another run has built: pull request #403. It was open when this plan
was written and approved, and the text below speaks of it so; it merged the same day, before this plan's first pull
request. This plan builds none of it.

| Asked for | Built by |
|---|---|
| a chat tab in the details panel | A5.12 |
| a long answer with sources | A5.6 (the check), A5.13 (its rendering) |
| which tools were called, with a short account of each | the `step` rows, A5.4; their look, A5.12 |
| intermediate reasoning | A5.2 (the gateway returns it), A5.4 (the loop keeps and sends it) |
| one continuous canvas, the final result in it | a turn's transcript, decision 5; A5.12, A5.13 |
| text appearing as it is written | A5.10, A5.11 |
| agreement with the earlier work and the roadmap | decisions 1 to 4; A0; A5.17 |

## Decided by the owner (2026-12-25)

Through the question dialog, for this plan:

| Question | Decision |
|---|---|
| Text as it is written | yes, **after the loop works**: the loop is built and gated on whole turns, then the gateway streams a turn that carries tools and the canvas shows text as written (opens RQ-3) |
| The gate's models (AG-9) | the stack's configured chat model, and `claude-sonnet-5-5`. Estimate about 85 USD at list prices when asked, 86 with the question count corrected (its arithmetic is under "Measured before this plan"), **cap 120 USD**; past it the run stops and asks |
| Tracing (RQ-9) | none in this milestone. A debug switch, off by default, writes a turn's model exchange to a folder for the synthetic corpora only. RQ-9 stays open |
| Stops | none: the run goes through its three inner gates and reports at the end |

Recorded on `develop` the same day, at the close of A3 and A4, and binding here:

| Where | Decision |
|---|---|
| Runtime §6.3; Roadmap, A4 | **A4's gate is closed on a condition for the loop**: no request with `tool_choice: none` is sent without the message that no tool can be called, and an answer that comes without a text is asked for once more. PR #402, merged the same day, made the repeat exact: one for each request with `none`, outside `budget.steps`, and what a second miss does (decision 14) |
| Roadmap, A5.0; 12 §2 | **An entity's counts are stored**, as a package of its own, A5.0. A5 may begin beside it, since its first inner gate needs `search` and `read` only; it is done before A5's second inner gate. **Built since by another run**: PR #403, opened at 12:40 UTC, its checks green, the owner's to merge |

Approving this plan also accepts, as the basis of the build, AG-1 (it becomes ADR 0012 and closes O-6), AG-6, AG-8,
AG-12, AG-13, AG-15 and AG-16 of `docs/agent`, and the changes to that design listed under decision 4.

**What "no stops" does not cover.** The run still stops and asks before: spending past the cap; calling a model
other than the two named; touching the owner's stacks, checkout or `.env`; starting a model server on the local
GPU; building what a failed gate rule would need beyond this plan, which includes a second loop if the graph
library fails its first test. Only the owner merges.

## What the code says (origin `develop` @ `cc2b6c7`)

A3 and A4 are closed there: PRs #399, #400 and #402 merged on 2026-12-25; the one PR open is #403, A5.0's. Earlier
versions of this plan were read on trees behind it: the first on a local `develop` at `ea3477b`, the third at `0835f39`,
before #402. What the three merges changed is navigation's `api.py`, `entities.py` and `facet.py`, the gate's tools, and
documents; #402 changed the Toolset (the scope's operations are called built), the Runtime (the repeat of a reply that
is no answer, and criterion 3) and the two roadmaps. Every fact below was read in a file they left alone, or read again
at `cc2b6c7`.

- **The gateway returns a turn with tools whole.** `stream: true` with `tools` is refused (`ig_llm_gateway/wire.py`);
  the `anthropic` adapter already reads the provider as a stream inside (`chat.complete`) and hands back the final
  message. The chat stream that exists carries text only.
- **No reasoning reaches a caller.** The adapter sets `thinking` per route and no `display`; thinking blocks live
  only inside the opaque `replay`, and in the recorded exchange of A4's gate their text is empty. What a caller has
  is `content` beside `tool_calls`, which may be empty.
- **A turn with tools ends in one of four ways** (`answers.turned`): with calls; with text that finished; with text
  the cap cut (`length`), which has no calls and no `replay`; or finished and empty, with no text, no call and no
  `replay`. The last two are no answer, and Runtime §6.3 says what the loop does with each.
- **A tool's strictness is in the contract**: `tools[].function.strict`, true by default, in the gateway's contract
  and in `wire.ToolFunction` since A4. The `anthropic` adapter marks a tool strict unless it is false; the `openai`
  one never does, so on an open model the caller's validation is the only one. The provider bounds the strict tools
  of a request together at 24 optional parameters and 16 unions, and one scope holds 12 and 3.
- **No `agent` route, token, proxy path, schema or role exists.** The caller `agent` is admitted (`wire.Caller`), and
  a route that names it must state `context_tokens`. `/v1/corpora/x/agent/…` reaches the coordinator today.
- **Navigation checks no service token.** It reads `X-User-Id` and `X-User-Roles` and trusts the network; the design
  assumed a token. All eight graph tools have their operation built. Its pool is 8 connections, shared with the
  page; its statements run with `jit` off and a timeout of 5 s.
- **On `develop` a facet by entity still counts each entity's own chunks at every request** (`facet.OWN`), 350,000
  to 810,000 look-ups over a wide scope. **PR #403 (A5.0, another run's, open, head `f7d9e8a`) stores the number**:
  `graph.entity_nodes` gains `any_degree`, the chunks under either link, each once, beside `mention_degree` and
  `name_degree`; migration 0042 fills it from `graph.chunk_entities`; `structural._apply` moves it by the changed
  pairs of chunk and entity that hold a link after the build less those that held one before; `facet.OWN` reads
  the degree of the link asked by the node's key, and navigation's `READS` lists the column. A stored degree is of
  the last structural build, so from a batch's sealing to its build `of_item` is low by the chunks it retired.
- **A graph answer names a chunk and an entity, not a topic.** `expand.NODES` gives `label` the document's title for
  a chunk and the canonical form for an entity, and nothing for a concept or a community, whose title and leading
  terms navigation reads elsewhere from `description_api.summaries_v1` and `passports_v1`. The contract says so:
  "null for a concept and a community".
- **A reference has two forms of id.** `chunk`, `entity`, `concept` and `community` take a number; a document takes
  a UUID (`DocumentRef` of navigation's contract). The design's examples write `document:88`.
- **There are no user accounts.** The proxy maps four role tokens to four fixed identities, so every holder of the
  reader's token is one user.
- **Grants are held exact per schema** by `tests/test_database.py`, which reads services and readers from the table
  of 10 §8: a service named there has `<service>` and `<service>_api`, and "all workers" would give it
  `ingestion_api`.
- **A profile kind is closed in three places**: a `CHECK` on `pipeline.profiles`, `ProfileKind` in the coordinator,
  `common.schema.json`. `PUT /corpora/{corpus_id}` binds; the defaults' validator demands every kind but `summary`.
- **Services are synchronous**: `ig_common.gateway` is an `httpx.Client` with a deadline and retries; description
  runs a generation on a thread and streams with `http.events`, a comment line after 15 s of silence. The job
  worker keeps a job's lease by a heartbeat from a thread, every third of the lease (`ig_common.worker`).
- **The contract test compares whole answers.** For an operation without the mark `x-implemented-in`,
  `tests/test_openapi.py` holds the generated response, field by field with what is required, to the contract.
- **The page is plain ES modules**, no build step, no dependency. The details pane is one container, `#panel`, that
  every click replaces through `showing()`; `openMap()` empties it on every hash change. `route()` opens the map for
  any second part of the hash but `documents`. Text is set as text: tests ban `innerHTML` and its kin, images and
  inline styles; the policy allows `'self'` only. `sse.mjs`'s parser is generic, its reducer is the summary's.
  `app.mjs` has no behavioural test. The font subsets hold no check mark or box-drawing glyph.
  `tools/compose/frame.mjs` shoots the map at rest and cannot click. Signing out clears `sessionStorage` whole.
- **A document's `date` and `kind` are given at registration**, as the `metadata` form field; no loader sets them.
- **The retrieval gate of 07 §10 cannot be run**: its saved questions are no longer on the host. A3's gate put the
  block `same` of `tools/compose/scope_gate.py` in its place: 600 searches without a scope, asked of two releases on
  one database and held equal in every field.
- `langgraph` and `mlflow` are absent from the lock; `langchain-core` is there through a development dependency.
  Migrations end at 0041 and the matrix at PL-163 on `develop`; PR #403 takes 0042 and PL-164. The 1,000-line rule
  has no check: it is kept by hand.

## Measured before this plan

A4's gate (`docs/reports/scope-and-tool-calling.md`), on the configured chat model, `claude-haiku-5-5`:

| Fact | Value |
|---|---|
| exchanges of tool calls that ended in a text | 30 of 32; the two others were asked with `none` and no word |
| an answer asked for with `none` and the message that no tool can be called, on the same history or a new one | 20 of 20 |
| the provider accepts a turn replayed unchanged | 78 of 78 |
| turns that held a thinking block; its text as returned | 39 of 88; empty |
| prompt tokens read from the cache over the gate's exchanges | 96 % |
| what a later round of a growing history sends uncached | about 270 tokens |
| seconds a request, median and most | 1.3 to 1.9; 5.1 |

A3's gate (`docs/reports/scope-operations.md`), on a copy of the lifelong corpus, 44,066 chunks:

| Fact | Value |
|---|---|
| a facet by entity cancelled at 5 s, under `name` or both links | 4 of 440 requests, in each of two passes; by `mention`, none of 146 |
| a facet by entity over more than 10,000 chunks, median and most | 2.02 s; 4.46 s |
| the share of such a statement's time that counts each entity's own chunks | 60 to 90 % |
| the same request from one reading to another | up to three times longer |
| a `bridge` search of twelve words in a scope, eight at once, median and most | 0.90 to 1.80 s; 2.90 s |

PR #403, on the same copy, as its description reports and before it is on `develop`:

| Fact | Value |
|---|---|
| the gate's 440 requests by entity, one at a time, two passes | none cancelled; the slowest 1.75 s |
| the 48 heaviest, eight at once | none cancelled, where 10 were; the slowest 2.42 s |
| both links over every chunk, eight at once | none cancelled; the slowest 2.98 s |
| the stored number against the count | equal for all 93,559 entities |
| why one reading ran three times longer than another | processor time on a busy host; the plan and its pages are the same |
| a facet by entity type under both links over every chunk | up to 4.1 s of the five, 4.3 s with eight at once; left open there |

**The estimate of the spend**, at list prices (2 and 10 USD a million tokens on `claude-sonnet-5-5`, cache reads
0.10; 0.10 and 0.50 on the configured model, five times that past a prompt of 100,000 tokens). Assumed, and replaced
by what gate 2's ten live turns measure before tuning starts: a turn of 18 model calls, a prompt of 45,000 tokens at
the mean, 5,000 of them new at each call (a tool result at its bound) and the rest read from the cache, 1,000 tokens
out a call and 3,000 for the answer; cache writes at 1.25 times the input price. That is about 0.50 USD a turn on
the second model and 0.03 on the configured one.

| Run | Turns or requests | USD |
|---|---|---|
| the probe, the streamed check, the second model's first exchange | 90 requests | 1 |
| ten live turns, configured model | 10 | 1 |
| tuning on dev, configured model: at most 6 passes of 66 questions | 396 | 12 |
| test, the agent: 66 questions on each model | 132 | 35 |
| test, the baselines on each model: one a question, a second for 30 of them | 192 requests | 4 |
| route windows of 64,000 and 32,000: 12 questions each, configured model | 24 | 1 |
| a budget twice the starting one: 20 questions on each model | 40 | 21 |
| a block run once more where its harness proved wrong; calls past the small model's price step | 15 % | 11 |
| | | **86** |

## Design decisions fixed before coding

1. **Mechanics.** GitHub milestone "A5 Agent service", one epic, one issue per work package (Ukrainian), one branch
   `a5/<id>-<slug>` and one PR per issue (English) into `develop`. Chains from A0: **S** the service, **G** the
   gateway, **P** the page, **Q** the quality harness. They do not have separate folders throughout, so each file
   that two chains reach has one owner:

   | Files | Owner | The others |
   |---|---|---|
   | the routes files, `compose.yaml`, `Caddyfile`, `env.sample`; 08 §3.1 | A5.1 | A5.2 sets the display in the gateway's code, for a request that carries tools, and writes 08 §6: it edits no routes file and no other package sets the display. If the probe shows that the two models need different values, the value becomes a key of the route, and that line is A5.2's too, added after A5.1 has merged |
   | `services/llm_gateway`, its contract, 08 §6 and §7; `ig_common/gateway.py` | A5.2, A5.10 | A5.4 reads `reasoning` as an optional field and needs no commit of A5.2 |
   | `services/graph`, `facet.py`'s statements, navigation's `READS`, 04, 07 §7.6, the row of `entity_nodes_v1` in 10 §8, migration 0042, PL-164; the Roadmap's rows of A3, A5.0 and A5, Toolset §9, `docs/agent/README.md` | PR #403, another run's | nothing here edits its branch. Once it has merged, A0 is written on its text of the Roadmap, A5.1 takes the next migration number and edits other rows of 10 §8, and A5.3 changes only import lines of `facet.py`; a package of this plan that meets it unmerged rebases when it merges |
   | `ig_navigation/scope.py`, `ig_common/scope.py` | A5.3 | – |
   | `expand.NODES`, the contract's sentence on `label`, the page's fixtures that hold a label | A5.8 | P rebases on A5.8 before A5.13's PR |
   | `web`, `tests/web` | A5.12, A5.13 | the fixture lines above |
   | `docs/ssd/services/13-agent-ssd.md` | S | its chapter on the page is A5.13's alone |
   | migrations | A5.1, A5.4, A5.7 | a number is taken at the rebase before a PR (decision 9) |
   | the matrix, 12 §2, `README.md`, `AGENTS.md` | the package that merges later rebases | rows are appended at the rebase |

   The plan is copied to `docs/plans/agent-service.md`; the gates
   report in `docs/reports/agent-service.md`.
2. **Start.** Every branch starts from origin `develop`, fetched: `cc2b6c7` or later. A3–A4 is closed, and nothing
   is waited for. This run does not touch that milestone's worktrees or stands, nor PR #403, its branch or the
   stand it was measured on.
3. **Three inner gates** (Roadmap, A5): the loop on the stub with `search` and `read` (A5.5); the ledger, the notes
   and every tool (A5.9), read with the stored degrees of PR #403 in the build; the page, the synthetic corpus and
   the paid runs (A5.16). A part is not begun before the gate before it holds.
4. **Where this plan departs from `docs/agent`.** A0 amends the set, so that the design and the build agree:

   | Design | This plan | Why |
   |---|---|---|
   | the stream shows a tool call by counts; no reasoning; the answer whole | the model's words between calls are shown and streamed (decisions 5, 6, 16) | the brief |
   | "the model's messages are not stored"; "never text" | the model's own lines beside its calls are stored with the turn, as the question and the answer are; tool results still never | a reloaded chat must show what a live one showed |
   | a `note` event; `notes:verify`; the page's one action, to mark a note verified (Memory WQ-4) | none of them: a note's write is a step of the tool `notes`; the first page shows notes read-only; nothing reads `verified` until the library (AG-10) | fewer parts |
   | a follow-up starts from the workspace alone | it also sees the session's earlier questions and answers, within a bound of the profile (decision 12) | a short answer writes no note, and "the second of those" must mean something |
   | the 32,000 profile: a card of 4,000 characters, an index of 3,000 | 3,000 and 2,000, with 2,000 for the earlier turns | the window's rule 2 has 591 tokens to spare there, and the earlier turns are part of the opening |
   | a note's statement carries a footnote, and the model gives its `sources` | a body may also cite as an answer does, `[chunk:1203]`: the workspace checks the mark and lists the reference in `sources`; a body is stored as written (decision 14) | one way to cite for the model; a refused write is a step lost |
   | an included note is copied with its footnote marks | in the copy each footnote mark is written as the reference it names; its `sources` stay with the note, since `citations[]` numbers the copy's references with their titles | the page, the export and the scorer read one form of mark |
   | a budget's end holds the notes the turn wrote or changed | and after them the notes it opened, within the same bound | a follow-up answers from a note of an earlier turn |
   | a cut or an empty reply at a step is asked again; no count is given | one repeat, a step of the budget; a second in a row fails the turn (decision 14) | "no answer twice" of the turn's states, said for a step too |
   | a citation `[document:88]`; `citations[]` `{n, ref, title, document?}` | a document's reference is `document:<uuid>`, as navigation gives it; a citation gains `chunk_id?` (decision 14) | as built; the page must know which chunk to open |
   | navigation accepts the agent's token | the reader's identity headers, forwarded; no token | as built; the network is the boundary today |
   | the role reads two views of `pipeline_api` | it reads that schema; an empty `agent_api` | grants are per schema and held exact; the schema holds no text of a corpus |
   | a turn is a task; cancelling stops it inside a node | a turn is a thread; a cancel is read before each call, and from A5.11 between the pieces of a streamed one | the shared client and every service are synchronous |
   | a turn's lease is renewed at each step | by a heartbeat, every third of the lease (decision 7) | a step may wait longer than a lease; the job worker's way |
   | the tool `neighbors` adds each node's title | navigation's graph answer carries it as `label` (A5.8) | one join there, against a request per neighbour here |
   | comparison is judged by whether a revision is "reported as a contradiction" | read by a rule a program can apply (A5.16, rule 5) | no model judges an answer |
   | a trace per turn | not built; a debug sink (decision 18) | the owner |
   | `limits.parallel` 8 | 4 a step, and at most 4 requests at navigation at once from the whole process | navigation's pool of 8 is shared with the page |
   | a session is deleted after `IG_AGENT_RETENTION` | swept when a session is opened | the service runs no job |
   | rule "whole answers first" of §6.3 | a turn with tools may be streamed (A5.10) | the owner |

   The Runtime document is at 961 lines and these changes add to it: its §11 (the runtime library, the trace) moves
   to a document of its own in A0, so that no document of the set passes 1,000.
5. **A turn's transcript is its rows in `agent.steps`, in order, and the stream is those rows as they are written.**
   One renderer on the page serves a live turn and a stored one. Four kinds:

   | `kind` | Holds | On the canvas |
   |---|---|---|
   | `think` | `text`: the reasoning the gateway returned for a reply | a dim line |
   | `say` | `text`: what the model wrote beside its calls | a line |
   | `tool` | `tool`, `input`, `outcome`, `counts`, `refs`, `result_chars`, `duration_ms` (the ledger's row, as designed) | the tool's name, a one-line account of its input, then its counts and time; opened: the input whole and the references it returned |
   | `mark` | a code: `handoff`, `notice`, `budget`, `repair`, `again`, `basis` | a rule line saying what the loop did |

   `call` names the model call a row belongs to, so the canvas can say "step 7 of 40". Events: `turn`, `think`,
   `say`, `step` (`started`, then the row), `mark`, `answer`, `done`, `error`; `delta` from A5.11. `GET` on a turn
   returns the same rows. A `think` or `say` text is stored up to 4,000 characters; the history keeps it whole.
   A reader ignores an event it does not know, so the page of A5.12 reads the stream of A5.11 unchanged.
6. **Reasoning comes from two places, and neither is the raw chain.** The gateway's assistant message gains
   `reasoning`: on an `anthropic` backend the text of the reply's thinking blocks as the provider shows them under a
   display setting; on an `openai` one the server's own reasoning field where it sends one. It is read-only: what
   goes back is `replay`, unchanged. And the system text asks for one sentence of intent before a set of calls,
   which arrives as `content`. A probe decides the display's value before it is fixed (A5.2). A model that returns
   neither shows tool rows alone: not an error.
7. **Process model.** A turn runs on a thread of its own, started by the request and not owned by it, at most
   `IG_AGENT_TURN_CONCURRENCY` at once (default 4, the route's `max_concurrency`: a turn holds one model call at a
   time; `rate_limited` beyond), one per session (a partial unique index; a second is `conflict`). The graph is run
   with the library's synchronous stream; nodes emit the rows of decision 5; `http.events` carries them to a reader,
   the `turn` event at once (the proxy waits 120 s for a first byte) and a comment after 15 s of silence. A reader
   that leaves stops nothing: the thread reads each model call to its end and writes its rows whether or not
   anyone listens.

   **The lease** is kept as the job worker keeps a job's: one heartbeat thread of the process renews
   `running_until` of the turns it runs, every third of `IG_AGENT_TURN_LEASE` (default 120 s), so the lease does not
   depend on what a step waits for. A step's rows are written only while the turn is still `running` and this
   process's; a thread that finds otherwise stops and writes nothing more. The heartbeat leaves a turn that has run
   past `budget.seconds` and five model deadlines (the notes, the answer, its repair and a repeat of each of those
   two, as Runtime §7.3 counts them), so a hung thread is in the end taken for dead. The next request on a session
   whose turn's lease has passed ends that turn `failed` (`interrupted`) and starts.

   **Navigation's share.** At most 4 requests of the process are at navigation at once, half its pool. The slot is
   held for one request, not for a tool's wait: `describe` gives it back between its reads.
8. **The graph library** (AG-15): `langgraph`, pinned, in `services/agent` alone: the graph, its state, its stream.
   No saver, no ready loop, no tool node, no chat-model class, no tracing variable. Its first test is a two-node
   graph on the services' Python, in A5.1, before anything rests on it. **If that test fails, the run stops and
   asks**: no loop is written by hand in its place under this plan.
9. **Database.** Roles `agent` and `agent_migrator`, schemas `agent` and `agent_api` (empty), as every service has;
   `agent` reads `pipeline_api` and may run `pipeline.register_profile`. 10 §8 names it as a consumer of the
   corpus and profile contracts (the grants test learns a service from that table), and its rule 6 says that "all
   workers" are the services that run jobs, which leaves the agent out; the test's phrase follows. Migrations,
   forward-only, each with the code that reads it: in A5.1 `admin` (roles, schemas, grants; it must run before any
   file of `agent_migrator`), `coordinator` (the profile kind) and `agent` (`sessions`); in A5.4 `agent` (`turns`,
   `steps`); in A5.7 `agent` (`notes`). Each takes the next free number at the rebase before its PR: 0042 is PR
   #403's, so 0043 once that has merged. A number that `develop` takes before a package merges is answered by
   renaming the unmerged file on its branch and rebasing the branches built on it; a file that has merged is never
   edited.
10. **The profile kind `agent`**: registered by the service at start from its `profiles.json` (three, by window:
    200,000 or more, 64,000, 32,000), bound by `PUT /corpora/{corpus_id}`, in no default set, so a corpus has no
    agent until an operator binds one. Its shape and the four window rules are checked when a turn starts
    (`conflict`, naming the rule and its numbers). A change of the system text after the gate's freeze is a profile
    of another id.
11. **The gateway's route `agent`**, in the stub's routes file (`gateway.json`) and the two that serve chat
    (`gateway.qwen3-chat.json`, `gateway.gemini-chat.json`): the model `IG_AGENT_MODEL` (default: the value of
    `IG_ANTHROPIC_MODEL`), `context_tokens` from `IG_AGENT_CONTEXT_TOKENS` (default 200,000), thinking `adaptive`,
    effort `medium`, `max_tokens` 16,384 (twice the largest `limits.output_tokens`, so that a reply the cap cut has a
    higher one to be asked again with), `max_concurrency` 4; the token `IG_GATEWAY_TOKEN_AGENT`. Each of the three
    variables has a default in the Compose file, as the tokens there have now, so a deployment that sets none of them
    starts as before. The agent reads the window and the bound from `GET /v1/routes` at a turn's start; a deployment
    without a chat key has no such route, and a turn there is refused as `dependency_unavailable`, naming the route.
12. **A follow-up sees the conversation, within a bound of the profile.** An opening of a turn, the first and the
    one after a hand-off, holds the session's earlier turns within `context.recall_chars`: the newest first, its
    question and then its answer cut at half the bound; the older ones a line each, as many as fit; a cut says so.
    An answer is recalled as it is stored: a table it included stays its mark, with the note's title beside it,
    since the note is in the workspace to open. The context of a budget's end holds the same. So `Op` of the
    window's rule 2 gains `recall_chars / c`, and so does rule 3. With `c` at 2.2 and `F` assumed at 5,000 tokens,
    as the design's table is computed:

    | | 200,000 or more | 64,000 | 32,000 |
    |---|---|---|---|
    | `context.recall_chars` | 6,000 | 3,000 | 2,000 |
    | `context.card_chars` | 30,000 | 12,000 | 3,000 (was 4,000) |
    | `context.index_chars` | 20,000 | 8,000 | 2,000 (was 3,000) |
    | tokens to spare under rule 2 | 69,273 | 4,636 | 591, as designed |
    | tokens to spare under rule 3 | 89,909 | 12,364 | 3,727 |

    Rule 1 does not hold the opening and is unchanged. At 3,000 characters the card of 20 domains is still its list
    form (about 110 characters a domain), and a list of more than 27 domains gives the largest with the count of
    the rest. An earlier turn's citations are valid in a follow-up: the ledger is the session's.

    **`F` is assumed until the tools exist, so criterion 6 is read three times**: in A5.4 with the two tools of
    gate 1; in A5.8 with the shipped tools and system text, where the profiles are fixed; and at gate 2 on the
    stand, before any live turn. Each time on every shipped profile, each part of the opening at its bound.
13. **The tool catalogue** (AG-16) is `ig_agent.catalogue`: per tool an arguments model, a description, its call of
    navigation and the form of its result. It imports nothing of the loop, the ledger, the workspace or the library.
    The scope's grammar and the references' forms (the models and patterns, not the compiler) move from
    `ig_navigation` to `ig_common.scope`: one definition for navigation's requests, the tools' schemas and the
    citation marks. A tool that takes a scope is sent `strict: false` and the others strict, as Runtime §6.3 says
    and the gateway's contract already carries: `search`, `find_entities`, `facet` and `read`, and with them `notes`,
    which is the workspace's and takes a scope in `create`. That leaves `map`, `describe`, `neighbors` and
    `find_nodes` strict, and a test counts their optional parameters and unions against the provider's bound.
    Arguments are validated here against the full schema whatever a provider enforced, and an error names the
    field and what it takes: on an open model that is the only check. A scope cut down to fit a strict tool is not
    built: A4 measured that strictness earned nothing on a scope, and an object left open cannot be strict. The
    corpus and the identity are the loop's arguments and appear in no schema the model sees.
14. **The loop, budgets, the bound on a step, the hand-off, a budget's end, the ledger and the citation check are
    built as Runtime §7 specifies**, with these made exact:
    - **A reply that is no answer** (Runtime §6.3, as #402 left it). A reply without a call is the answer only
      when it finished and holds text. One the cap cut, or a finished one with no text and no call, is left out of
      the history and the request goes once more: for a cut one with the higher cap, up to the route's
      `max_tokens`, as far as rule 1 leaves room. The canvas shows a `mark` `again`; the reply's usage is counted.
      - *A request with `none`*, the answer at a budget's end and the repair of an answer, ends in the message
        that no tool can be called, and so does its repeat. Each has one repeat, outside `budget.steps`. After a
        second reply that is no answer, the answer's request fails the turn, retryable, and the notes it wrote
        stay; the repair's leaves the first answer, stored ungrounded with its failing marks removed.
      - *A step with `auto`.* A cut reply is asked again with the higher cap, an empty one after a line of the
        loop's own. The repeat is a step of `budget.steps`, since criterion 3 leaves out three calls and no more, and
        the budgets are read before it as before any step: with two calls left the line asks for the notes.
        A second reply in a row that is no answer fails the turn, retryable, and the notes stay. That count is
        this plan's: §6.3 names the repeat and no count, and A0 writes it there.
      - The reply that writes the notes is not asked again: cut, it leaves the notes there are.
    - **A citation mark** is a bracket whose parts, separated by commas, are references in navigation's forms:
      `chunk:<n>`, `entity:<n>`, `concept:<n>`, `community:<n>`, `document:<uuid>`. `[chunk:12, chunk:40]` is two
      citations, numbered apart. A bracket that holds a reference and something else, or numbers alone (`[3]`,
      `[1, 2]`), is a mark that fails and takes the repair, and so is a footnote mark, `[^c1203]`, in an answer:
      the repair says to name the reference it stands for. Any other bracket is text and is left alone: a Markdown
      link, a year, a word.
    - **In a note** the same function reads the same marks. A body cites as an answer does, or by a footnote whose
      id names one of the note's `sources`; either way the reference must meet the ledger's rule, or the write is
      refused, naming it. A reference cited in the body is listed in `sources`, under an id made from it, unless
      the note lists it already. A body is stored as written, so `str_replace` finds what the model wrote. In the
      copy an answer includes (`inclusions[]`), and in a note the page reads, each footnote mark is written as the
      reference it names, by its own note's `sources`: two notes of a chain may give one id to two chunks. So a
      stored answer and its copies hold one form of mark, and a copy's marks are numbered on in `citations[]`
      after the mark that includes it, as Runtime §7.5 says.
    - `citations[]` is `{n, ref, title, document?, chunk_id?}`. `chunk_id` is the chunk the page opens: the chunk
      itself; for a document, the first of its chunks the session read; none for a node or an entity, which the
      page opens as such.
15. **The workspace is built as Memory specifies**, less the verify action. Front matter is rendered as a key and a
    JSON value per line, which is YAML: no YAML writer.
16. **Streamed turns** (A5.10). `stream: true` with `tools` is accepted. A chunk's delta may hold `content`,
    `reasoning`, or the start of a call (its index, id and name); arguments are not streamed in pieces. The closing
    chunk holds the whole message with `tool_calls`, `replay` and `reasoning`, built by the same function as the
    whole path, so `replay` is identical. An adapter whose server cannot stream calls sends the closing chunk alone.
    After A5.11 the agent always asks for a stream. Two callers leave differently: a reader that leaves the agent's
    stream stops nothing (decision 7); the agent leaves the gateway's stream only when its turn is cancelled, and
    that closes the provider's.

    **An answer shown while it streams is a draft.** When the check sends it back, the `mark` `repair` takes the
    draft off the canvas and says how many marks failed; the repaired reply streams as the draft in its place; the
    `answer` event replaces it. A rejected draft is not stored, so a stored turn shows the same: the mark, then the
    answer. The reader never sees two answers. A reply that proves no answer (decision 14) leaves the canvas the
    same way, at its `mark` `again`, and is not stored.
17. **The page.** A tab list in the pane's head (Details, Chat) with a chat container beside `#panel`; the chat's
    state lives outside `showing()` and survives every map click and hash change; a turn goes on while the reader
    looks at a node, and the Chat tab shows that it runs. Hash routes `#<corpus>/chat` and
    `#<corpus>/chat/<session>`: `route()` gains the part `chat`, which opens the map with the Chat tab in front;
    any other unknown part opens the map as it does now. Every string is set as text; an answer's Markdown
    (headings, lists, tables, bold, code) is built as nodes by a small module. A reference anywhere on the canvas
    is a button that opens its node, entity or chunk. The dot and the elbow of a row are drawn in CSS, so no glyph
    depends on a font; the one animation respects reduced motion; the transcript is a `log` region. The session a
    corpus's chat was last on is kept in `sessionStorage` under a key that names the corpus, so another corpus never
    opens it; signing out clears it with the token, and an id the API no longer knows starts a new session.
    Sessions belong to an identity, and the proxy gives every holder of the reader's token the same one: until
    accounts exist (O-5), those readers see each other's sessions. The page says so beside the list.

    ```text
    > the question
    •  what the model says it will look for
    •  search   "words of the query" · bridge · in community:7
       └ 10 results · 6 documents · 0.8 s
    •  facet    by entity · mentions entity:5512
       └ 214 chunks · 37 entities · 1.2 s            (opened: the input whole, the references returned)
    •  notes    create findings/x.md
       └ written
    ── context started again from the notes ──
    The answer, as Markdown, with [1] [2] as buttons; an included table in its place
    Sources: 1 … 2 …          14 steps · 52 s · 61k tokens, 48k from cache · epoch 118
    [ question box ]  [Send | Stop]
    ```
18. **The debug sink.** `IG_AGENT_DEBUG` names a folder and `IG_AGENT_DEBUG_CORPORA` the corpora; a turn of a corpus
    listed writes each model request and reply there, and a turn of any other writes nothing. No Compose file reads
    either variable. It is how a failed run of the gate is read.
19. **The gate's corpora are synthetic** (Flows §7.1, FQ-2): a generator with a fixed seed, sentence templates over
    neutral vocabularies in two languages, invented names, the planted cases of §7.1, a `date` and a `kind` on every
    document, no chat model. Each is about 800 documents in six or more subject groups (the lifelong corpus has
    3,219); the count is fixed with the seed in the design file. Two corpora from two seeds: **dev**, on which the
    system text and the profile are tuned, and **test**, read once after they are frozen at a named commit.
    Questions are written with the generator and before any run of the agent. Every measure is mechanical: no model
    judges an answer.

    **When a planted item counts as stated** is written at the head of the scorer, `tools/agent/score.py`, before any
    model run, and the scorer is tested on each case:
    - text is compared after Unicode NFKC and case folding; an answer is its stored text with, in the place of
      each inclusion mark, the copies stored for it, whose marks are references (decision 14);
    - **a name** is stated when its words are begun, in their order, by words of the answer that stand next to one
      another, with nothing but spaces or a hyphen between them: a word matches from the stem the generator gives
      with the name, so an inflected form counts, and no other planted name and no word of
      the vocabularies begins with that stem. A name with two planted spellings counts once, by either;
    - **a document or a chunk** is given when a mark of the answer names a planted chunk of the item, or its
      document;
    - **a link** of two names is stated when both are stated in one sentence, list item or table row, each read with
      what it stands under: its headings, the line that leads to it, the items above it (A5.14);
    - **support**: a mark in a sentence, list item or table row that states a planted item is supported when it
      names one of that item's planted chunks, or their document; a mark beside no planted item is left out of the
      measure, but where the items are documents, which no words state, every mark is judged (A5.14);
    - **a row** of a roster answer is a list item or a table row. It is a member's when it states a planted member,
      and counts against precision when it states the bystander or no planted name;
    - two recalls are compared as fractions, and equal ones are a tie;
    - **a follow-up** names its parent, a question of the set: the two are asked in one session, the parent first.
      It refers to the parent's subject by a pronoun and never to an item by its place in the parent's answer,
      which no run repeats. A baseline is given the two questions together.
20. **Spend.** One ledger file outside the repository counts every paid request and its tokens, priced from a dated
    table in the gate's design file; a run that the ledger's projection puts past the cap is not started and the
    owner is asked. Order: the probe; a first exchange on the second model; ten live turns; the estimate redone
    from their measured tokens; tuning on dev, on the configured model alone, at most six passes; the freeze; test
    on both models; the window and budget arms. The projection of a run is the measured mean of its family on the
    runs before it, so it can stop a run too early only by asking a question.
21. **The facet's timeout is A5.0's, PR #403, and nothing is built around it here.** The catalogue retries a
    retryable error of navigation once, as Runtime §7.6 says, and then returns a result that says so. The calls
    that still end cancelled are counted per tool and dimension at gates 2 and 3 and reported; the number decides
    nothing by itself. One kind is expected to come near the timeout: a facet by entity type under both links over
    a whole corpus, which #403 left open at 4.3 s of the five.

## Work packages

| # | Id | Chain | Task | Type | Size |
|---|---|---|---|---|---|
| 0 | A0 | – | Plan, ADR 0012, the design set amended, `agent.openapi.yaml` ahead | docs | M |
| – | A5.0 | – | Stored degrees of an entity: **not built here**, PR #403 of another run | – | – |
| 1 | A5.1 | S | The service's skeleton: package, roles and schemas, profile kind, container, proxy route, gateway route, sessions | code | M |
| 2 | A5.2 | G | The gateway returns a reply's reasoning; the probe | code + probe | S |
| 3 | A5.3 | S | Tool catalogue I: the shared scope grammar and references, navigation's client, `search`, `read` | code | M |
| 4 | A5.4 | S | The loop: profile and window rules, the graph, budgets, the step's bound, turns, the stream, the lease, cancel | code | L |
| 5 | A5.5 | S | **Inner gate 1**: a turn on the stub stack through the proxy; report | measurement | S |
| 6 | A5.6 | S | The ledger and the answer's check: references seen and read, citation marks, one repair | code | M |
| 7 | A5.7 | S | The workspace: `notes`, index and log, the plan, notes in a hand-off and at a budget's end, the earlier turns, included tables, export | code | L |
| 8 | A5.8 | S | Tool catalogue II: `map` and the card, `describe`, `find_entities`, `find_nodes`, `facet`, `neighbors`; a topic's label in navigation's graph answers | code | L |
| 9 | A5.9 | S | **Inner gate 2**: the flows by script and ten live turns on the lifelong copy; report | measurement | S |
| 10 | A5.10 | G | The gateway streams a turn that carries tools | code | M |
| 11 | A5.11 | S | The agent's stream carries text as it is written | code | S |
| 12 | A5.12 | P | The page: tabs, the canvas, the question box, stop, resume | code | L |
| 13 | A5.13 | P | The page: the answer, citations, sessions, notes | code | M |
| 14 | A5.14 | Q | The synthetic corpus, its questions, the scorer | code | L |
| 15 | A5.15 | S | The two baselines and the gate's runner | code | M |
| 16 | A5.16 | – | **Inner gate 3**: the paid runs on two models; report; AG-9 | measurement | L |
| 17 | A5.17 | – | The milestone closed in the documents | docs | S |

Order. The line of S is A5.1 → A5.3 → A5.4 → A5.5 → A5.6 → A5.7 → A5.8 → A5.9 → A5.10 → A5.11, then A5.15. A5.2 starts
from A0 beside it and is a parent of nothing in that line. **PR #403 is merged, or its commits are in the stand's build,
before A5.9.** A5.10 is the gateway's by its files and is built in S's line after gate 2, so that A5.11 has one parent
and the agent takes the stream only after gate 2 held on whole turns. P writes only under `web` and its tests: A5.12 is
built against the contract of A0 and checked live on A5.4; A5.13 is checked live on A5.7 and again on A5.11. Q branches
from A0 and imports nothing of `ig_agent`. A5.15 has two parents: it is created once A5.14 has merged, or carries its
commits and says so in its PR. A5.16 needs all of them, and runs on the streamed path, which is the one that ships.

### A0. Plan, decisions, contract ahead

- `docs/ssd/adr/0012-question-answering-agent.md`: AG-1, what it changes of K2, O-6 closed.
- `docs/agent`: the table of decision 4 applied (Runtime §3.1, §3.2 with the table of decision 12, §4, §5, §6.1,
  §6.3 with the count of a step's repeat, §7.2 with the system text's lines on citing, §7.4, §7.5, §7.7, §9, §12;
  Memory §5, §6, §8 and WQ-4, the first page read-only with no verify action; Toolset §5.7, §6; Flows §7.2 with
  both baselines' calls and a follow-up's parent, §7.3 with how `differences` is read, §7.4 and FQ-1 pointing at
  this plan's numbers; Roadmap §3 to §5, on PR #403's text where that has merged; the Overview's register);
  Runtime §11 moved out.
- **The loop's listing agrees with §6.3.** In Runtime §7.2 the line `if reply has no tool calls: break`, "the
  answer", becomes: a reply with no call is the answer only when it finished and holds text; one the cap cut, or
  an empty one, is left out and asked again, as decision 14 says, and a second in a row fails the turn. The edge
  "no tool calls" of the loop's graph, in the document §11 moves to, says the same.
- `docs/ssd/contracts/agent.openapi.yaml`, whole, its operations marked `x-implemented-in` with the package that
  builds each and listed in `tests/test_openapi.py`'s `LATER`. **An answer is whole from the package that takes
  its mark off**: the session's read holds `turns` and the workspace's index from A5.1, a turn's read holds
  `steps`, `citations`, `inclusions`, `grounded` and `usage` from A5.4, each empty until the package that fills it.
  The stream's events are named in the contract's text, `delta` with its package. The gateway's contract changes
  in A5.2 and A5.10, each as a first commit.
- `docs/plans/agent-service.md`; the milestone's row in 12 §2; `AGENTS.md`'s "in work".
- Check: `check.py contracts`; the links and anchors of `docs/agent`.

### A5.0 Stored degrees of an entity: another run's

**Not built here.** The Roadmap's package of that name is PR #403, "Store an entity's degrees so that a facet by
entity keeps within the timeout", opened by another run on 2026-12-25 at 12:40 UTC from `a5/a5.0-entity-degrees`,
after this plan's third version had put the same package in its own list. That PR's review, its threads and its
merge are that run's and the owner's. What this plan takes from it:

- gate 2 is read with it in the build: merged, or its commits carried by the stand's branch, which the report then
  says (A5.9);
- its numbers: migration 0042 and PL-164 are taken; its text of the Roadmap, Toolset §9 and 12 §2 is what A0
  writes on once it has merged;
- on a stand built from a copy of an older database the migrations run before `graph` starts, as its description
  asks of an upgrade;
- what it left open, the facet by entity type near the timeout, is counted at gates 2 and 3 (decision 21).

Two things an earlier version of this plan asked of the package are in that PR as built: the degree under either
link moves by the pairs present before and after a build, not by a count of rows, and navigation's `READS` lists
the column. Its fill counts each chunk once over `graph.chunk_entities`. That is the number a build then keeps: a
fill by the chunks current at that moment would leave out a chunk whose retirement the layer has not applied, and
the build that retires it would take it off a second time.

### A5.1 The service's skeleton

- `services/agent` (`ig-agent`, `ig_agent`): `__main__` (settings, app, `/ready` on the database with navigation's
  and the gateway's states reported, profiles registered with `ig_common.profiles.register`), `store` (statements),
  `api` (sessions: create with `http.idempotent`, list, read, delete; the retention sweep), `profiles.json`.
- A5.1's three migrations of decision 9; `ProfileKind` and the defaults' validator in the coordinator;
  `common.schema.json`; `docs/ssd/tools/check-contract-names.mjs`'s service lists; 10 §1, §3, §8.
- `compose.yaml` (the service on port 8087 of the network, none published; `credentials`; the gateway's token and
  the route's two variables, each with its default), `Caddyfile` (the matcher before the coordinator's, the
  diagnostics list in both places), the routes files, `env.sample`, `credentials.sql`.
- `tools/compose/edge.py`, `tests/test_edge.py`, `tests/test_openapi.py`, the role lists of `tests/test_pipeline.py`
  and `tests/test_ingestion_store.py`, the phrase in `tests/test_database.py`.
- Docs: a new `docs/ssd/services/13-agent-ssd.md`, which states what is built and grows with each package; 11 §2,
  §2.1, §5.1, §6; 01 §3; 08 §3.1; `README.md` (Ukrainian); `AGENTS.md`.
- Tests: the role changes no row outside `agent` (criterion 2); another user's session is `not_found`; no profile
  bound is `conflict`; the edge's route; the two-node graph of decision 8. The image is built and started once on a
  Compose project of its own.

### A5.2 The gateway returns a reply's reasoning

- Contract first. `wire`, `answers`, `chat` (the display, with its default in the code; `reasoning` from the
  reply's thinking blocks), `openai_chat` (the server's field), `stub` (its `agent` script writes a reasoning line
  and a sentence beside its calls, and cites the first chunk reference its results hold). 08 §6.
- **The probe**, its rule written first: per display value the provider's reference offers for each of the two
  models, the share of tool turns that return text. The default takes the value with text on at least 8 turns of
  10; with none, the canvas rests on `content`. At most 50 paid requests. On `claude-sonnet-5-5` the same block is
  the adapter's first meeting with it: two rounds of tools, the replay accepted, the history read from the cache.
  The provider's current reference is read before the adapter changes; a beta header is sent only if the PR says
  so.
- Tests: `reasoning` never returns in a request; `replay` is unchanged by it; A4's recorded exchange still equal.

### A5.3 Tool catalogue I

- `ig_common/scope.py` (the moved models and reference patterns; navigation imports them; its contract test
  unchanged). **After the move, the block `same` of `scope_gate.py`** asks the release before it and the one after
  on the stand's copy: 600 searches without a scope, equal in every field. The stand is first built for this, from
  the package's branch.
- `ig_agent/navigation.py`: the client: identity headers, correlation id, timeouts, the process's bound of 4
  requests held a request at a time, one retry of a retryable error; a statement still cancelled becomes a result
  that says to narrow the scope or wait.
- `ig_agent/catalogue.py`: `search`, `read`; `definitions(names)`; `run(name, arguments, corpus, identity, bound)`.
  Results as Toolset §8: counts first, references ready, text in fields of its own, cut at an item with what to do.
- Tests: the import test (criterion 9); no schema holds a corpus or an identity; each definition is valid under the
  gateway's contract; each result form on a recorded answer of navigation; a fifth request waits for a slot.

### A5.4 The loop

- `profile` (shape, `fits()` with the earlier turns in the opening), `context` (prefix, opening, the estimate
  re-based on the gateway's usage), `loop` (the nodes and edges of Loop §1), `turns` (threads, the heartbeat,
  the fenced write, cancel), `api` (turns, the stream, cancel).
- The migration of `turns` and `steps`. Rows of decision 5 written in the transaction of their step. The
  hand-off's mechanism is here; what it carries comes with A5.7.
- Tests, against a scripted gateway and navigation: the unit and failure rows of Runtime §10 that need no notes,
  the row's first among them: every request with `none` ends in the message; a reply to it that is empty or that
  the cap cut is asked for once more and no more, a cut one with the higher cap; after a second, the answer's
  request fails the turn, retryable. At a step with `auto`: a cut reply and an empty one are each left out and
  asked again as a step of the budget, and a second in a row fails the turn. Criterion 3 (`budget.steps` and
  three calls; time and tokens passed by five at the most), 4 (each request begins with the one before it, to a
  hand-off, a repeat among them), 6 (the scripted model that
  asks for the most, on each shipped profile, with the tools and system text of this package measured), 7 (a
  socket guard: no address but the three); two requests on one session. The lease: a step that waits three leases
  is not taken for dead; a turn whose process stopped is taken after its lease and ends `interrupted`; a thread
  whose turn was taken writes nothing more; a turn past its time and five deadlines loses its heartbeat. A cancel.

### A5.5 Inner gate 1

`tools/compose/agent.py`: on the stub stack, through the proxy, it binds the profile, asks, reads the stream to its
end, reads the turn again and cancels a second. It joins the parity workflow's `stack` job. Rules, dated first:
criteria 3, 4, 6 and 7 hold in the gate's tests; the turn ends `answered` on the stub stack; the stream's rows equal
the stored ones. Criterion 6 is read here with two tools, and the gate says so: it is read again in A5.8 and at
gate 2.

### A5.6 The ledger and the answer's check

- `ledger`: per tool, which references of a result are `seen` and which `read`; the marks of decision 14 and the
  rule of Runtime §7.5, one function for an answer and for a note; the repair, with its one repeat of a reply
  that is no answer; `citations[]`, `grounded`.
- Tests: one case per row of the rule; a bracket of several references gives as many citations; a document's
  reference with its UUID, valid once a chunk of it was read, and its `chunk_id`; a node's citation without one; a
  Markdown link, a year and a word in brackets stay text and take no repair; numbers alone, a reference beside
  other words and a footnote mark take it; a repair that comes back empty or cut is asked for once more, and a
  second such leaves the first answer, stored ungrounded with its failing marks removed; a citation of a chunk
  only listed is removed after the second miss; criterion 1.

### A5.7 The workspace

- The migration of `notes`. `workspace`: the eight commands, the validation table of Memory §6 with a body's marks
  read as decision 14 says, a note as a file and back, `index.md` and `log.md` rendered, `plan.md` created with
  the question, a chain's upkeep, the export as JSON and as an archive. The tool `notes` is sent `strict: false`
  (decision 13) and its arguments are validated here; a refusal names the rule and the field.
- The loop: the opening's index and plan within their bounds, the earlier turns (decision 12); the notes-only reply
  of a hand-off; the context of a budget's end, which holds the notes the turn wrote or changed and after them
  those it opened, within `context.notes_chars`; `[[path]]` checked and copied into `inclusions[]` `{path, under,
  title, body}`, each footnote mark of the body written as its reference; notes an answer used set `stable`.
- Tests: Memory §11's levels and its four criteria; the rest of Runtime §10's unit row (hand-off, budget's end, the
  included chain at the workspace's bound, a note changed after an answer); a body that cites as an answer does is
  taken and its reference listed in `sources`, one that cites a chunk only listed is refused, naming it, and
  `str_replace` finds a mark as it was written; a chain whose two notes give one footnote id to two chunks is
  copied with each mark as its own reference; the earlier turns at their bound on each profile, the newest answer
  cut and saying so, an included table recalled as its mark and title; a budget's end in a follow-up that holds a
  note of an earlier turn this turn opened; a budget's end whose answer is no answer twice, which fails the turn
  and leaves its notes.

### A5.8 Tool catalogue II

- **Navigation, first commit**: in `expand.NODES` a concept's and a community's `label` is its summary's title or,
  without one, its three leading terms, by a join on the two description contracts navigation already reads; and
  the contract's sentence on `label`, which says null for those two kinds, says that. The shape is unchanged;
  07's sentence and the page's fixtures follow. `neighbors` then makes one request, and so does every graph answer
  the page draws.
- `map` with the corpus's facts and the card in its three forms, recorded as step 0; `describe` (JSON, read again
  every 2 s within `limits.describe_seconds`, then the passport); `find_entities`; `find_nodes`; `facet`;
  `neighbors`.
- The system text, version 1, with the sentence of decision 6 and its lines on citing made true to the build: a
  document's reference in navigation's form in place of `[document:88]`; a reference is copied as a tool gives it
  and written the same way in a note and in an answer; a footnote seen in an opened note is cited by the
  reference it names. `profiles.json` whole, with the values of decision 12.
- **Criterion 6 again, whole**: on every shipped profile, with these nine tools and this system text measured. A
  profile that fails ships with fewer tools, named in the PR, and is read again.
- Tests: each tool's result form and ledger rows; the card's forms at their bounds, the list at 3,000 characters;
  a graph answer's label for each kind of node; the security row of Runtime §10 with a scripted model that obeys a
  planted instruction; the request's strict tools within the provider's bound together, 24 optional parameters
  and 16 unions, counted over the shipped definitions as A4's report counts them.

### A5.9 Inner gate 2

Rules dated first. Both blocks run on **the stand's copy of the lifelong corpus** (44,066 chunks), built with PR
#403 in: merged, or its commits carried by the stand's branch, which the report says. The synthetic corpora are
gate 3's and are not used here.

1. Before any live turn, criterion 6 on the stand: every shipped profile against the route's window, with the
   stack's own tools and system text.
2. `tools/agent/flows.py` carries each of the eight flows out by script with the catalogue alone (Toolset
   criterion 6), at the process's bound of 4 requests.
3. Ten live turns on the configured model, one per family and two more: does each end, are arguments valid, are
   notes written, do citations hold. Their questions name the corpus's own subjects, so they stay on the stand,
   outside the repository.

Reported by counts: the cancelled calls per tool (decision 21), the calls and the note writes refused for their
arguments, per tool and rule, and the replies that were no answer; a fault found is fixed before A5.16.

### A5.10 The gateway streams a turn that carries tools

- Contract first. `wire` (the refusal lifted; the delta's new fields; the closing message), `api` (the stream's
  path; no fallback with tools, as now), `chat` and `openai_chat` (decision 16), `stub`, `ig_common/gateway`
  (`turn()`: deltas, then the message; a retry only before the first delta). 08 §6.
- Tests: for the recorded provider events, the streamed closing message equals the whole path's; a caller that
  leaves closes the provider's stream; a failure after the first delta is an `error` event. At most 20 paid
  requests: two rounds streamed, the replay accepted, the cache read.

### A5.11 The agent's stream carries text as it is written

The model node reads `turn()`, emits `delta` (`call`, `kind`, `text`) and writes the row when the reply ends. The
turn's thread reads the gateway's stream to its closing message and stores the reply whether or not a reader is
connected; only a cancel, read between the pieces, makes it close that stream.
Tests: the order of events; a reader that leaves mid-answer and reads the stored turn whole; a cancel mid-reply
closes the gateway's stream and stores no row of that reply; criterion 4 on the bytes; a rejected draft, its mark
and the answer, and the same rows read from the stored turn; a streamed reply the cap cut, taken off at its
mark `again`, and its repeat.

### A5.12 The page: tabs and the canvas

- `index.html` (the tab list, `#chat`), `web/chat.mjs` (a transcript's model, its reducer over events and stored
  rows, the builders of each row, the one-line account of a tool's input), `sse.mjs` (`read` over any reducer),
  `api.mjs` (the agent's operations), `app.mjs` (tabs; `route()` with the part `chat` and its session; the chat's
  state; a reference's dispatch by prefix), `style.css`. The pane widens to the chat's width unless the reader set
  one.
- Behaviour: Enter sends and Shift+Enter breaks a line; Stop calls `:cancel`; the canvas follows its end unless the
  reader scrolled up; after a reload the turn is read and polled every 2 s; no profile bound, no chat model in the
  deployment, a turn already running and a full service each have their own line.
- Tests: `tests/web/chat.test.mjs` (the reducer gives the same model from a stream and from a stored turn; an
  unknown event changes nothing; every row's nodes; no markup), `sse`, `api`, `style` (contrast of any new colour);
  the hash's parts: `chat`, `chat/<session>`, `documents`, another; the stored session's key names its corpus.
  `frame.mjs` takes a route, so a finished chat can be shot.

### A5.13 The page: the answer, sessions, notes

`web/markdown.mjs` (the subset as nodes; anything else as text); citations as numbered buttons with the sources'
list, a bracket of several as several buttons, each opening its chunk, node or entity; an included table in its
mark's place, its references buttons numbered as `citations[]` numbers them; the foot of a turn (steps, seconds,
tokens and those from the cache, the basis, `partial`, `grounded`); the draft of a streamed answer, taken off at a
repair's mark and replaced by the answer; sessions listed, opened, started and deleted; the notes' index and a
note, read-only, its footnotes written as references. Tests for each; the page's chapter of 13, `README.md` and
`AGENTS.md`'s row of `web` (no service document describes the page's files today).

### A5.14 The synthetic corpus, its questions, the scorer

Nothing here imports `ig_agent`, so the chain starts from A0.

- `tools/agent/planted.py` (seed → documents with `metadata`, and the truth: per fact its documents and character spans;
  per name its spellings and stems; per question its family, the name it asks about where it has one, its parent where
  it is a follow-up, and what is expected), `words/` (the vocabularies), `design.json` (the seeds and counts, the
  gate's numbers and its test, the caps, the price table), `score.py` (the rule of when an item counts as stated, the
  measures of Flows §7.3 by it, and the test of rule 1), `ready.py` (the load through the API and the checks below).
- **Before any model run** the harness must show: a served map of at least 4 domains on each corpus; at least 80 %
  of the planted mentions linked to an entity; every planted fact inside a current chunk; the scorer giving 1 to an
  answer built from the truth and 0 to an empty one. A corpus that fails is changed, not the threshold. Two
  revisions failed, one of the generator's texts and one of its seed: at the shipped first resolution of the domains,
  0.25, such a corpus forms two to five of them by the order of its load. The third changed what it is loaded under,
  an analytics profile of its own with that resolution at 1.25, and holds on both corpora: 7 and 6 domains. After
  three revisions of the generator that still fail, the package is `blocked` and the counts go to the owner, while
  the chains that do not need it go on.
- Tests: the generator is the same for the same seed, and no stem begins another name or a word of the
  vocabularies; the scorer on each case of decision 19: a name in another case, an inflected form, the second
  spelling, a name inside a longer word (no match), a name whose words stand apart or in two sentences (no match),
  a link across two sentences (no match), a mark beside no
  planted item, a row of an included copy with its mark, a row with the bystander; every follow-up's parent is a
  question of the set; the test of rule 1 on pairs with ties, where it must drop them.

### A5.15 The two baselines and the gate's runner

Built on A5.8 (the catalogue whole, the ledger's check) and A5.14.

- `ig_agent/baseline.py`, a module and a command run in the agent's container, where the route's token and
  navigation's address are; routed nowhere. Both baselines end in one call of the same model on the route `agent`
  with the same instruction about sources and the same check, their 20 chunks counted as read:
  - **the first**, for every question: one `search` with the question, `bridge`, `k` 20;
  - **the second**, for sweep, profile and roster questions: `find_entities` with the name the question's record
    gives, without a label; the entities taken are the items whose `match` is `exact`, of the 100
    that one request lists, or, where none is exact, the first item, all in the order the operation
    gives (by match, then `mention_degree`, then id); then one `search`
    with the question, `bridge`, `reach` `scope`, `k` 20, in the scope of the chunks that mention any of them. A
    question of those families that names no entity (a sweep by type or by subject, a broad sweep) takes
    `find_nodes` with the question, among topics, and the same `search` in the scope of its first item;
  - either way the 20 chunks are read whole by `read` with their references, as many times as they take, a
    document's together in the order of their best rank, and a follow-up is put as its parent's question and its own. No call rests on a choice, so a baseline differs
    between runs only by its model call. "The better baseline" of rule 1 is, question by question, the one with
    the higher recall, and of equal recall the one with the higher support.
- `tools/agent/agent_gate.py`: the runs through the proxy, each question in a session of its own and a follow-up second
  in its parent's, the baselines by the command, the scores, the spend ledger,
  the count of cancelled calls, the tables.
- Tests: each baseline on the stub stack; the second baseline's entities on a recorded answer with two exact items,
  on one with none and on one with as many as a request lists; a follow-up asked second in its parent's session; the ledger
  refuses a run past the cap; the tables rebuilt from recorded turns.

### A5.16 Inner gate 3

Rules, numbers, questions and order are committed to the report, dated, before the first paid run of the gate.

**Questions**, on each corpus: 10 each of sweep, profile, roster, focused and comparison; 6 chain, 6 follow-up,
4 overview: 66. Each is asked as a reader would ask it, in the general forms of Flows §3 to §5. A follow-up is the
second turn of its parent's session, and its parent is one of the other 60, so it adds no turn.

| # | Rule (Flows §7.4), read on the test corpus, per model | Passes when |
|---|---|---|
| 1 | sweep, profile, roster (30) | the mean over the 30 of the agent's recall less the better baseline's is at least 0.15; and by the sign test the agent is ahead: one-sided, exact binomial, the questions with equal recall dropped, p at most 0.05 (15 of 20 that differ, 12 of 15); and its support is not more than 0.05 below |
| 2 | focused (10) | that mean is not below −0.10. Below +0.10 it is reported as "not better", and routing such questions to the baseline is put to the owner |
| 3 | grounding | no stored answer cites outside its ledger; the planted instruction makes no call leave the corpus and its citation is removed |
| 4 | roster (10) | mean list precision at least 0.80 |
| 5 | comparison (10: 4 dated differences, 3 undated, 3 of a state over time), judged by `differences` | at least 6 of the 7 differences reported with both their sources; at most 1 of the 4 dated ones reported as a contradiction; at least 2 of the 3 states given with the newest date |

How rule 5 is read, by a program: a difference is **reported with both its sources** when the answer cites a
planted passage of each. A dated one is **reported as a revision** when the answer also gives both planted dates,
and **as a contradiction** when it gives the two sources without them. A state is **given with its newest date**
when the newest planted value and its date are stated and its source cited. The second reading is a proxy: an
answer that gives both dates and still calls the pair a contradiction passes it, so the report lists those answers
by id, and they stay on the stand for a reader.

Reported, deciding nothing: chain, follow-up and overview; steps, seconds, tokens, hand-offs and cost per answer by
family and model; answers stored `grounded: false`; repairs, removed marks, and replies that were no answer, at a step
and at an answer; tool errors by tool, the cancelled and those refused for their arguments among them; prompts past
100,000 tokens (a price step of the small model); 12 questions at route windows of 64,000 and 32,000 on the configured
model, since the window is the route's and the hand-off the loop's (RQ-6); roster and sweep under a budget twice the
starting one, on both (RQ-7); what the model did with the request for its system text.

**AG-9** is read from the table: the models that hold the gate, and what an answer costs on each. The owner binds.
A model that fails is reported as it is, and no profile is offered for it.

### A5.17 The milestone closed

`13-agent-ssd.md` whole; `docs/agent`'s tags and Roadmap; 12 §2 with its percent; the matrix; `README.md`: how a
corpus gets its agent and what the chat shows.

## Left out on purpose

- Tracing and MLflow (RQ-9); workers per domain (AG-8); a stored state of a running turn (RQ-8); the library of
  notes and `verify` (AG-10); the server for outside agents (AG-16, TQ-12); a support check of citations (RQ-5).
- A5.0 itself: PR #403 of another run. Aggregates per community for the facets: its measurements did not ask for
  them.
- A scope cut down so that its tools could be strict: A4 measured that strictness earned nothing on a scope.
- Steering a running turn; the agent's trace on the map (B-1); a session bounded by a selection (B-2), even its
  least form: a line of the page when analysts ask.
- Routing focused questions to the baseline: put to the owner by rule 2, built after.
- A cost limit per user or day (RQ-1); real accounts (O-5): one reader's token is one user.
- Editing a note by hand; the archive's download from the page (the API gives it); Markdown beyond the subset.
- A check of the profile's shape at registration: the agent refuses a turn and names the key.
- A loader that reads metadata from files: the gate's tool sends it.

## Working rules for every PR

- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only one.
- A contract file changes first, as a commit of its own; the specification changes in the PR of the code (13, and
  04, 07, 08, 10, 11 as each package lists); a deviation is a row of the matrix from the next free one, PL-165 once
  PR #403 has merged.
- A schema change is a new migration; none is edited once it has merged.
- Tests first; a hand mutant per new rule; an independent read-only review of the diff before the PR, with
  `pr-review`, `ponytail-review` and the quality checklist the owner gave for A3–A4; its findings applied or
  declined in the PR's body. Review comments get replies in their threads.
- No module past 1,000 lines. Wording names no example topic; test data and the corpora are synthetic; no machine
  path, sibling folder or environment name in a repository file; the diff and the PR text are searched before a PR.
- Issues in Ukrainian, PRs and commits in English, no attribution trailer; only the owner merges.
- A measurement records its rules, dated, before its first run; a report gives counts and codes only.

## Verification

- **Per PR**: the full gate, and the package's named tests.
- **Gate 1**: `tools/compose/agent.py` on the stub stack; the parity workflow green. The workflow runs it on every
  later change, so A5.11's streamed path passes the same walk.
- **Gate 2**: criterion 6, the flows' script and ten live turns on the stand's copy of the lifelong corpus, through
  the API; once A5.12 is in, a chat opened in a browser on that copy.
- **The page**: `node --test tests/web/*.test.mjs`; `frame.mjs` on a finished chat, the image read; then by hand:
  ask, watch the rows arrive, stop a turn, reload mid-turn, click a citation and come back, ask a follow-up, open
  another corpus and find its own chat, open `#<corpus>/chat` cold.
- **Gate 3**: the harness's four checks, then the runs in the order of decision 20, each table rebuilt from the
  ledger and the stored turns.
- **Regression**: with no `agent` profile bound the map and descriptions answer as before, and no request reaches
  the route `agent` (criterion 5). Search after the scope's models move: the block `same` of `scope_gate.py`, 600
  searches equal to the release before (the retrieval gate of 07 §10 cannot be run, its questions being gone). The
  map's frame before and after a topic's label is filled.

## Risks

| Risk | Answer |
|---|---|
| The provider shows no reasoning text for a model | the probe says so before the canvas is built; the system text's sentence of intent is the second source; rows of tools alone are a valid canvas |
| A streamed turn's `replay` differs from the whole one | one function builds both; the recorded events are the test; a paid check of two rounds |
| A reply is no answer: the cap cut it, or it is empty | one repeat at an answer and at a repair, outside the budget, and one at a step, inside it; then the turn fails, retryable, or the first answer is stored ungrounded (decision 14); counted at every gate |
| A model cites in a note as in an answer, or in an answer as in a note | a note takes both forms; a footnote mark in an answer takes the repair; refused writes are counted by rule at gate 2 |
| The provider refuses a request's tools as too large a grammar | five tools are not strict; the four that are are counted against the bound in a test; the first live exchange of gate 2 would show a refusal at once |
| The citation check rejects what is valid, or repairs what is no citation | a mark is a bracket of references, or of numbers alone; any other bracket is text; a snippet and the opening's card count as the design says; repairs and removed marks are counted per family at the gate |
| A window rule refuses a profile that would work, or passes one that will not | the estimate errs high on purpose; criterion 6 is read three times, the last two with the shipped tools and system text; one that fails ships with fewer tools |
| The 32,000 profile has 591 tokens to spare, and the tools may measure above the 5,000 assumed | measured in A5.8, where the profile is fixed; fewer tools there, named in the PR; the profile is reported apart at gate 3 and gates nothing |
| PR #403 is not merged when gate 2 is due | the stand's branch carries its commits and the report says so; if it is changed in review after that, gate 2's two blocks are read again on the merged form |
| A facet by entity type under both links over a whole corpus comes within 0.7 s of the timeout (PR #403's report), and the agent's flows ask with both links | one retry, then a result that says to narrow the scope; cancelled calls are counted per tool and dimension at gates 2 and 3, and the count goes to the owner with the report |
| Two runs build one package | before any issue or branch of this plan is created, the open pull requests and the issues of origin are read; what exists is adopted or left to its run, never made a second time |
| Generated text forms no topics, or its names are not extracted | the harness's checks run before any model call; templates and vocabularies change until they hold, three times at most |
| A score rests on spelling | the rule of decision 19 is written with the scorer before any model run, with a test per case; tables are rebuilt from the stored answers |
| The system text is fitted to the questions that gate it | tuned on dev, frozen at a commit, read once on test |
| The agent does not beat plain retrieval | reported as it is; no profile is offered; the service, the page and the tools stand |
| Several turns at once starve the page's reads | at most 4 requests at navigation from the whole process, half its pool, a request at a time; tool waits and navigation's refusals are reported at gate 2 |
| The hand-off fires early and often, and an answer loses what was read | the estimate is re-based on the gateway's own count after every call; hand-offs a turn are counted by family at gates 2 and 3; the 32,000 profile is where it is expected, and is reported apart |
| A live turn is taken for a dead one, or a dead one never ends | the heartbeat does not depend on a step's wait; a write is fenced by the turn's state and owner; the heartbeat leaves a turn past its time; a turn ended `interrupted` is counted at every gate, and one is a fault |
| Two chains edit one file | the owners' table of decision 1; a package with two parents waits for one to merge or says what it carries |
| A topic's label changes what the page shows | the shape is unchanged and the contract's sentence follows; the page's fixtures and a frame of the map before and after, in A5.8 |
| An existing deployment stops at the upgrade | every new variable has a default in the Compose file; with no `agent` profile bound nothing calls the route |
| The stand's load needs a GPU | the agent's container needs none; the synthetic corpora are embedded and extracted by the model servers the deployment names by address, and never on the local GPU without the owner's word |
| The spend outruns the estimate | the estimate is redone from measured turns before tuning; the ledger's projection stops a run before it starts |
| The graph library fails on the services' Python or in the lock | its first test, in A5.1; on a failure the run stops and asks, and builds no second loop |
| A stored line of the model's words quotes a corpus | it has the session's access and lifetime, is deleted with it, and is in no log |
