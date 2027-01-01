# 07. The Loop's Library and a Turn's Trace

| | |
|---|---|
| **Status** | AG-15 accepted on 2026-12-25 and built in increment A5 ([13 §7.2](../ssd/services/13-agent-ssd.md#72-the-loop)); the trace of section 2 is built in increment O1 (RQ-9 decided on 2026-12-29, [plan](../plans/traces-in-mlflow.md)) |
| **Owner** | `agent` |
| **Decisions** | AG-15 in [Overview §10](00-agent-overview.md#10-decision-register); RQ-8 and RQ-9 in [Runtime §12](04-agent-runtime-ssd.md#12-open-questions) |

Evidence tags as in the [Overview](00-agent-overview.md). An untagged statement is of the built
system. This was §11.1 and §11.2 of the [Runtime](04-agent-runtime-ssd.md), whose sections it names.

---

## 1. The loop's runtime library

AG-15. The loop of Runtime §7.2 runs as a graph of the LangGraph library inside `agent-api`. Runtime §7 stays the
specification of what the loop does. This section says what carries each part of it, what stays this service's own
code, and what of the library is left out.

[Reference, S6] LangGraph is a Python library under the MIT licence. It runs functions, the nodes, over one typed
state: a node returns a change of the state, and an edge, fixed or chosen by a function of the state, names the node
that runs next. Around that it has four things: a stream of events out of a running graph; a fan-out of one node's
work to many, with their results gathered; a pause that waits for a person; and a saver that stores the state after
every step, so that a run can be resumed. Three things are built on it and are separate from it: a ready agent loop
with middleware (the `langchain` package), a larger ready agent with files and sub-agents (`deepagents`), and a
hosted platform with a tracing service.

The loop as a graph, one node per state of the loop in Runtime §7.2:

```mermaid
flowchart LR
    ST(["question<br/>(the profile fits)"]) --> OP["opened<br/>prefix, opening, step 0"]
    OP --> MD["model<br/>one call to the gateway"]
    MD -->|"tool calls"| TL["tools<br/>the calls, the step's bound,<br/>the ledger, notices"]
    TL --> MD
    MD -->|"no answer"| AG["again<br/>once: a higher cap,<br/>or a line of the loop's own"]
    AG --> MD
    TL -->|"the context is full,<br/>or a budget ends"| FD["findings<br/>what it read, written down"]
    AG -->|"the same,<br/>or twice in a row"| FD
    FD -->|"hand-off"| OP
    FD -->|"a budget's end,<br/>or two calls left"| AN["answer<br/>from the notes, no tools"]
    MD -->|"text that finished,<br/>no tool calls"| CO["complete<br/>what is left of the question,<br/>and of what was looked for"]
    CO -->|"something is"| MD
    CO -->|"the context is full"| FD
    CO -->|"nothing is"| RW["rewrite<br/>from the passages and the draft, no tools"]
    CO -->|"the same, and it<br/>read no passage, or<br/>its draft holds"| CK
    RW --> CK["check<br/>the sources, against the ledger"]
    AN --> CK
    CK -->|"a mark fails, once"| RP["repair<br/>the answer again, no tools"]
    RP --> CK
    CK --> FN(["store, end"])
```

What carries each part in the first version:

| Part of the design | Carried by | Whose code |
|---|---|---|
| a step: one model call, its reply kept unchanged with `replay` (Runtime §7.2 and §6.3) | a node that calls the gateway through the service's client. The history is a key of the graph's state and holds the gateway's own messages, as they were sent and received | this service. No message class, chat-model class or provider integration of the library stands between the loop and the gateway: it is the only path to a model ([ADR 0008](../ssd/adr/0008-llm-gateway.md)), and criterion 4 is checked on bytes the service wrote itself. [Reference, S6] The library's stock client for an OpenAI-shaped endpoint keeps a message's standard fields only, by its own documentation, so `replay` would not pass through it. ponytail: no chat-model class of the library; one is written when a part that needs it is taken: the final text's stream did not, since a node emits the pieces the gateway's client gives it (RQ-3); with it a model call is also traced as one with no mark ([section 2](#2-a-turns-trace-and-mlflow)) |
| the history grows and is never edited (AR-9) | the history key is given a rule that appends. No request with tools is sent of an edited history: an answer put together of two (Runtime §7.2) takes the place of the last message for its repair alone, which nothing but the answer follows | the library's state; the rule is one line |
| the hand-off, and the context of a budget's end (Runtime §7.4) | a node writes the history key anew, whole: the prefix and an opening built from the workspace | the library's write that replaces a key's value whatever its rule (`Overwrite`); a returned list alone would be appended. No rule of this service's own is written for it |
| tool execution: validation, reads in parallel, the bound a step's results share, the ledger (Runtime §7.6, AR-5, AR-6) | one node | this service. The library's ready tool node is not used: it gives a wrapper one call at a time, and the bound is on a step's calls together. The node calls the tool catalogue ([Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent)), which knows nothing of the library |
| budgets (Runtime §7.3) | counters in the state, read by the edges. The library's own limit on a graph's steps is set above what `budget.steps` allows: a backstop, never the bound | this service; the library's limit |
| the stream of a turn (AR-3, Runtime §6.1) | the nodes emit the rows of a turn's transcript, the pieces of a reply as they come, and its `answer` as the library's custom events; the API forwards them as its own | the library |
| cancelling (AR-10) | a turn is a thread of the process, since the shared clients and every service are synchronous, and the graph runs with the library's synchronous stream. The state is read before each call (Runtime §7.7), so a cancel that reaches another replica is seen too; in the turn's own process a flag is read between the pieces of a reply | this service |
| the lease, `steps`, the notes, the answer (Runtime §5) | written by the nodes to the `agent` schema, in the transactions Runtime §7.7 names | this service. The library stores nothing |
| the answer's check and its one repair (Runtime §7.5) | two nodes, and an edge between them taken at most once | this service |
| a profile's fit to the window (Runtime §3.2) | checked before the graph is started | this service |
| a call's deadline and its retries (Runtime §7.6) | the caller-side pattern already in use (the Reuse row of Runtime §11) | this service. ponytail: the library's retry rule for a node is not used; one place owns a call's deadline |

Later, each opened as [Roadmap §3](06-roadmap.md#3-the-increments) says, not by this choice:

| Later part | Carried by | Needs first |
|---|---|---|
| workers per domain (AG-8) | the library's fan-out: the lead sends one run of the same graph per domain, each with a history of its own. A worker writes its notes into the workspace and returns a line; the lines are gathered into the lead's state | the evidence AG-8 asks for; the worker's id on `steps` and `notes` |
| a turn that asks its reader something and waits | the library's pause: a node stops, the turn waits in a state of its own, and the reader's word resumes it | the saver, since a pause is resumed from stored state (RQ-8). A word from the reader that the turn need not wait for takes no pause: it is appended to the history before the next call |
| a turn that survives a restart | the library's saver on PostgreSQL; or no saver: a turn whose lease ended is asked again and starts from the notes it wrote, as Runtime §4 already has it | RQ-8 |

Left out, and why:

| Of the library, and of what is built on it | Why |
|---|---|
| the ready agent loop and its middleware (summarising, clearing old results, limits on calls, a to-do list) | The loop's own rules are this design: a hand-off through notes that the loop writes, one bound on a step, a budget's end that answers from the notes. Summarising and clearing edit a history that AR-9 keeps as it was sent. [Reference, S6] Run once: the ready loop puts no text of its own before the model, so building beside it costs nothing in window, and a middleware can still be taken singly later |
| `deepagents` | It brings a workspace of files, sub-agents and tools for both. The workspace here is rows with sources and a format (AG-6), and the profile's nine tools already weigh on a small window (AG-12). [Reference, S6] Run once with one tool given: it offered the model eight more of its own, about 10,600 characters of definitions |
| the library's long-term store | Notes are rows of the `agent` schema, with their own keys and search ([Memory §7](03-working-memory-ssd.md#7-data-model-and-persistence)) |
| the saver, in the first version | It stores the state after every step, the history with it: corpus text in a second place, against Runtime §5 |
| the tracing service, the hosted platform and its client | [Reference, S6] The platform's server is a separate package under another licence (Elastic 2.0); run on one's own machines it needs a licence key and reports usage outward. Nothing of it is needed to run a graph inside a service. Corpus text leaves the deployment only for the gateway's provider ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), C3). The tracing client is installed with the library and sends nothing until it is switched on, by a `LANGSMITH_TRACING` variable, its `LANGCHAIN_` form, or in code. No environment here sets one, and criterion 7 of Runtime §10 checks that nothing leaves |

**What was run.** [Reference, S6] Version 1.3.6 on the services' Python, 3.15, with a scripted model, no network and
no database: a probe, not kept in the repository. Each line is one check that held:

- a reduced form of the graph above (the model, the tools, a hand-off, a budget on steps) runs to its answer with
  no saver, and events emitted inside a node reach the caller as they happen;
- a reply's `replay` value comes back to the next call unchanged, as the gateway's own message and inside the
  library's message class alike;
- each request begins with the bytes of the one before it, up to a hand-off; the request after a hand-off holds the
  new opening only;
- two calls of one step share one bound; counters end a turn at its budget; the library's own limit stops a graph
  that passes it;
- a running graph is cancelled as a task, inside a node;
- a fan-out to three runs gathers three results;
- a pause is resumed with a saver and refused without one;
- with a saver the saved state holds the messages' text. A key marked as not saved is absent from it, and absent
  again after a resume: a history kept out of the saver cannot be resumed;
- the saved state of one run is deleted by one call;
- the graph's own time was about 1.5 ms a step;
- no connection out of the process was tried.

Not run: the saver for PostgreSQL against a database; the graph under the API's concurrency; anything with a
provider or a real corpus. Since then increment A5 has run the graph on the services' Python, under the API's
concurrency and with a provider ([gates](../reports/agent-service.md)); the saver is not used.

**What it costs.** [Reference, S6] As resolved on 2026-12-24 the library adds 27 packages to the 21 a service of
this repository has today, all under permissive licences (MIT, Apache 2.0, BSD; one adds MPL 2.0). Among them are
`langchain-core`, the tracing client and the hosted platform's client; the service calls none of the three.
Version 1.0 is of October 2025; three minor versions have followed, the last in December 2026. Its stated policy
keeps a stable interface within a major version and removes one only in the next; within it, a stream's output has
gained a newer form beside the default one. The pin moves on purpose, with the unit tests of Runtime §10 as its check.
The count is the graph library's alone: MLflow's tracing package adds 13 of its own.

**What it gives, and when.** In the first version the graph is not less code than the loop written by hand: the nodes
are the same functions. It gives the layout (a node per state, each tested alone, and a picture of the graph drawn from
the code), the stream, and one place where every node is wrapped, so that a turn is traced with no tracing code in the
nodes ([section 2](#2-a-turns-trace-and-mlflow)).
Its weight is in the later parts: the fan-out with gathered results, the pause and the stored state are what would
otherwise be written here. And the choice is cheap to leave: the nodes are plain functions of this service and the graph
is a page, so the loop of Runtime §7.2 can be run by hand again without a change to a node.

Alternatives considered for the runtime:

| Alternative | Why not |
|---|---|
| The loop written by hand, this set's earlier choice | Near equal for the first version, with no dependency: each step of a turn's trace would be marked by hand ([section 2](#2-a-turns-trace-and-mlflow)). Workers, a pause and a stored turn would each be built here, and they are the roadmap's parts that a runtime changes the cost of |
| Pydantic AI | [Reference, S6] The nearest alternative, read from its package and its interface and not run. Version 2.84, MIT. A ready agent loop that is neutral to the provider: it takes a model client of one's own, has limits of its own on requests, tool calls and tokens, and reaches a stored run through another engine (Temporal, DBOS and others). It is lighter: 8 packages over a service's 21. Not taken: its loop is ready-made, so the hand-off in two steps, the bound on a step and a budget's end would be fitted into another's loop, where a graph makes each a node of this service; a stored run means one more engine, with a store or a service of its own; and its second major version came nine months after its first. MLflow's package holds a tracing integration for it too. What the later parts need of it, workers that are gathered and a turn that waits, was not examined. The second choice if the graph library proves a burden |
| A durable-execution engine under a loop written by hand (Temporal, DBOS) | It answers one later part, a turn that survives a restart, and nothing of the first version. The system already keeps durable work as jobs in PostgreSQL ([ADR 0003](../ssd/adr/0003-orchestration-and-messaging.md)), and a turn asked again starts from its notes with no engine. Read from their package pages only |
| A provider's own agent kit, or its hosted loop | Built around one provider's interface, where here the gateway is the only path to a model ([ADR 0008](../ssd/adr/0008-llm-gateway.md)) and the model may be one with a small window on another server (AG-12). On the package index the two kits looked at are at version 0.x, one of them marked alpha. The row "A hosted agent loop" of Runtime §11 gives the rest |
| Another ecosystem's graph or workflow runtime (Google's ADK, Microsoft's Agent Framework, LlamaIndex Workflows) | Not compared in depth: each was read from its package page only, and none is in use in this repository |

---

## 2. A turn's trace, and MLflow

With a chat provider the stack starts MLflow
([11 §7](../ssd/infrastructure/11-deployment-operations-ssd.md#7-observability)), and each turn is one trace in its
project `agent`. The turns of a session are read there as one conversation.

| Span | What it holds |
|---|---|
| `turn`, the root | the question; the answer with its citations |
| a step of the graph: `opened`, `model`, `tools`, … in their order, under the root | what the step starts from in short: the messages and results its context holds, the tokens estimated for the next request, the calls made, and the flags of the state that are set. What it decides: the reply it goes on with, where a command sends the turn, why a context is left, and the lines that the loop says in messages of its own. A line that it puts at the end of a tool's result is read in the next request |
| `chat`, under the step that asks | the request as the gateway gets it, whole: the messages, the tools offered and the bounds; the reasoning, the text and the calls that came back, why the reply ended, the model and its tokens, the cached ones too; `retried`, the codes by which the request failed before, where it was sent again. The opaque `replay` of a turn (Runtime §6.3) is left out of what is shown, not of what is sent |
| a tool by its name, under the step that calls it | its arguments; the result as the model reads it, and the code and message of a failure. The calls that the loop makes itself, the map, the first search and reading, and the notes it writes, are there as the model's are, and so is a call that is not run for want of room or time (`not_run`) |

Its tags, by which the list is filtered: `corpus_id`, `turn_id`, `profile`, `prompt_version`, `model`, `state`
(`answered`, `cancelled` or `failed`), the `reason` of a failure (its code, [10
§7](../ssd/infrastructure/10-contracts-and-data-models.md#7-error-model)), the `epoch` and the `run_id` that were read
last, and the `correlation_id` of the turn's request. The code is the one that the failing call gave: where the turn's
row says `internal_error`, because the fault is the service's own, the trace says which. `cancelled` is a turn that was
stopped from outside: by its reader, by the deletion of its session, or by its lease, which a process that slept outlives
and whose row then says `failed`, `interrupted`. A description that the turn's
`describe` had written has that correlation id too, in the project `node-descriptions`.

- **No node and no tool holds tracing code.** A node is wrapped where the graph is built and a tool where its call is
  run (`traced`), and the model's one door, the turn's `ask`, is wrapped once. A thread that runs a tool takes the trace
  along in a context of its own, one for each call. The spans, and all that reaches into MLflow, are one module of the
  shared code, `ig_common.tracing`.
- **Text, of every corpus** (RQ-9). What a turn was given is kept nowhere else: the loop builds its context anew between
  steps. The trace store is the one place beside the data where that text may lie (11 §6), and a trace is deleted by
  its age alone.
- **A step's state is never shown whole.** It is the history, and the requests under the steps hold that.
- **A turn does not depend on it** (criterion 8). MLflow's threads send, and what fails is one log line without its
  text. A turn that began before MLflow first answered leaves no trace, nor a part of one. [Measured] On a scripted turn
  of 10 model calls, 41 spans and 0.4 MB, whose model answers in 50 ms, the calls into tracing take 50 to 60 ms. With
  MLflow down the turn is no longer than untraced; with it up a quarter of a second longer, since the turn's own writes
  to the database slow down while MLflow stores the trace on the same machine. The plan's bound of 50 ms a turn is thus
  not kept with the server up. In the agent's gates a turn with a real model took ten to forty seconds at the median.
- **Nothing else leaves**: neither MLflow nor its package calls an address outside the stack.

[Reference, S7] How it was chosen. MLflow 3.19 was run with its tracing of the graph library switched on for a reduced
form of the graph of section 1, with a scripted model, a local store and no server:

| Asked | Found |
|---|---|
| Is the graph traced with no change to it? | Yes, by one call at the start: a trace per run, a span for the graph and a span per node |
| What does a span record? | Its input and its output. For a node that is the graph's state, the history with it, at every step |
| Does a model call show as a model span, with its token counts? | Not when the gateway's client is a plain function, as it is here: the node's span is all there is |
| A tool call? | Only by a mark on the function that executes it |
| Does a turn's trace join navigation's and the gateway's? | MLflow gives the `traceparent` header for an outgoing call. A trace joined across services was not run |

So the one call is not taken: it shows the state many times over and neither of the two things asked for. With a mark on
the model's door and one on the tools', a third where the nodes are added costs a line and shows each step in short. The
runtimes of section 1 compare alike on this: any of them would take the same marks.
