# InsightGraph Agent: Architecture and Specification Documents

This folder specifies an agent that answers questions over a corpus by navigating its graph the way an analyst does on
the map: it looks at how documents are grouped, how entities are spread over the levels, narrows the context, reads,
writes down what it found, and moves on. It also specifies the node descriptions that the agent and the map share,
which are the first part to be built.

**Status: Proposed, first iteration (2026-12-22); AG-4 and AG-5 accepted on 2026-12-23. The node descriptions,
increments A1 and A2, are built by their [plan](../plans/node-descriptions.md) and measured in
[its gates](../reports/node-descriptions.md); nothing of the agent itself is.** The set sits beside
[`docs/ssd/`](../ssd/README.md), which specifies the graph the agent reads, and follows its conventions.

Revised 2026-12-23 after five reviews and measurements on a real corpus
([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)).

Revised 2026-12-24 against a set of report questions. A list of everything of one kind tied to one thing, and one
thing described in several places, are walked as flows of their own
([Flows §5.5](05-reference-flows.md#55-roster-everything-of-one-kind-that-is-tied-to-one-thing),
[§5.6](05-reference-flows.md#56-comparison-one-thing-described-in-more-than-one-place)); what they ask of the tools is
in [Toolset §4](01-toolset-ssd.md#4-the-scope) and [§5.6](01-toolset-ssd.md#56-read). Nothing of it was run.

Revised 2026-12-24 for the loop's runtime: the loop is to run as a graph of the LangGraph library (AG-15).
[Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library) maps each part of the design onto it, and lists what
stays this service's code, what of the library is left out, and what was run to check the fit: the library against a
scripted model, nothing of the agent. [Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow) says how a
turn is traced in MLflow: by the graph, with text cut to sizes and MLflow's own telemetry off.

Revised 2026-12-24 after the review of that day's revision, and on the owner's directions for the service's place.
The review's points are settled in the documents: a stored answer keeps its own copy of a note it includes, body
and sources; a long table runs over several notes and is named once; a `date` or a `kind` of another form counts as
none, and both are read as the document stands; the corpus's document facts have an operation of their own; the
gate reads list precision and differences. The agent is a service of its own, in its own container, and reaches a
model only through the gateway ([Runtime §9](04-agent-runtime-ssd.md#9-deployment-and-configuration)). Its graph tools are
kept as one catalogue apart from the loop, so that a server of the Model Context Protocol can later offer them to
outside agents (AG-16, [Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent)). The set also
says which of its amendments increments A1 and A2 have built, so that A3 starts from the map as it is served.

---

## What this set is for

1. To record what a reader of the graph can do today, with references to the specification and the code.
2. To define the agent as a whole: its tools, its working memory, its loop, and where each lives among the services.
3. To specify the node descriptions (a passport with entity statistics, and a description written from a node's
   largest parts, on request, and cached) so that one function serves the map's panels and the agent.
4. To name the decisions the owner is asked for, with their alternatives.
5. To order the work into increments that can each be checked.

It answers open question O-6 of the specification, "is retrieval for question answering in scope?"
([01 §16](../ssd/01-target-architecture.md#16-open-questions)), with a proposal. The owner decides it.

---

## How to read a statement in these documents

| Tag | Meaning |
|---|---|
| **[Existing]** | true of this repository today; a specification section or a module is cited |
| **[Proposed]** | a design choice of this set, awaiting the owner |
| **[Open]** | undecided; the text says what is needed to decide |
| **[Reference]** | a fact about an outside approach (GraphRAG, the Open Knowledge Format, Claude's memory tool), with its source |
| **[Measured]** | a figure counted on a named corpus; one corpus and one run unless the text says more |

Every document here but one has **Status: Proposed**: an untagged statement in it is [Proposed]. The exception is
[Descriptions](02-node-descriptions-ssd.md), the approved basis of increments A1 and A2: its untagged statements are
accepted for building. Increments A1 and A2 have since been built from it, as its header says; one statement of it
is known to be built where it is tagged [Existing] or [Measured]. Facts about the built system and about outside
approaches are always tagged. Numbers follow the same rule: a measured value names its report, a starting value says
it is one, and this set adds no performance target.

---

## Documents

```text
docs/agent/
├── README.md                     this file
├── 00-agent-overview.md          the graph as a reader finds it, the outside approaches, the agent in one page,
│                                 principles, the decision register
├── 01-toolset-ssd.md             the scope and the nine tools; the navigation operations behind them
├── 02-node-descriptions-ssd.md   the passport's entity profile; a description written from documents or from parts
├── 03-working-memory-ssd.md      the workspace of notes an agent keeps while it works
├── 04-agent-runtime-ssd.md       the agent service: the loop, its API, the gateway's tool calling, budgets, grounding
├── 05-reference-flows.md         eight questions walked through tool by tool; the set's acceptance scenarios
└── 06-roadmap.md                 increments, gates, dependencies, what each changes in docs/ssd; a backlog of ideas
```

### How the documents relate

- **[Overview](00-agent-overview.md)** is the ground and the design in one page. The others elaborate one part each and
  must not contradict it.
- **[Toolset](01-toolset-ssd.md)** defines the tools. A tool is an operation of the navigation service, so the page can
  offer an analyst the same operation.
- **[Descriptions](02-node-descriptions-ssd.md)** amends the description service
  ([06](../ssd/services/06-description-reconciliation-ssd.md)). It is the tool `describe` and the text a node's panel
  shows. It needs nothing else from this set and is built first.
- **[Memory](03-working-memory-ssd.md)** and **[Runtime](04-agent-runtime-ssd.md)** specify the new service, `agent`.
- **[Flows](05-reference-flows.md)** tests the tool design on paper and later on a corpus;
  **[Roadmap](06-roadmap.md)** orders the work.

### How the set relates to `docs/ssd`

`docs/ssd` stays the specification of the built system. Names of jobs, events, read contracts and identifiers are
defined only in [document 10](../ssd/infrastructure/10-contracts-and-data-models.md). This set proposes new names (a
service id, operations, columns, a profile kind); each enters document 10, its service's specification and the
contract files in the pull request that builds it, and until then is a proposal that may be renamed.
[Roadmap §5](06-roadmap.md#5-what-each-increment-changes-in-docsssd) lists those changes per increment.

---

## Recommended reading order

| If you want to… | Read |
|---|---|
| decide whether to approve the direction | this page → [Overview](00-agent-overview.md) §3, §5–§7 and §10 → [Roadmap](06-roadmap.md) §2 |
| see what the agent can do with the graph | [Flows](05-reference-flows.md), then [Toolset](01-toolset-ssd.md) §4–§5 |
| build the node descriptions | [Descriptions](02-node-descriptions-ssd.md), with [06 of the specification](../ssd/services/06-description-reconciliation-ssd.md) open beside it |
| build the tools | [Toolset](01-toolset-ssd.md), with [07 of the specification](../ssd/services/07-navigation-ssd.md) |
| build the agent service | [Runtime](04-agent-runtime-ssd.md) → [Memory](03-working-memory-ssd.md) → [Toolset](01-toolset-ssd.md) §5 |

---

## Decisions the owner is asked for

The register with alternatives is [Overview §10](00-agent-overview.md#10-decision-register). In short:

| # | Decision | Recommendation |
|---|---|---|
| AG-1 | Is question answering by an agent in scope (O-6)? | yes, as a ninth service, after the descriptions |
| AG-2 | What the agent's tools are | nine typed tools over one scope, a filter on chunks; no query language from the model |
| AG-3 | Where the tools live | operations of `navigation`, shared with the page; the agent calls them over HTTP as the reader |
| AG-4 | How a node is described | one model call per node, from a concept's documents or a community's three largest parts (their descriptions, else their passports); written when asked for and cached, the domains in advance; one language per corpus, set in the profile; version 3 of the `summary` profile. The pyramid, parts written first, is an option. **Accepted** |
| AG-5 | Entity statistics in the passport | counts by entity type and the top names of each, stored with the passport; existing corpora gain it by a `repassport` campaign. **Accepted** |
| AG-6 | The agent's working memory | notes shaped as an Open Knowledge Format bundle, kept as rows, exported as files |
| AG-7 | Tool calling | added to the gateway's chat contract, provider-neutral |
| AG-8 | One loop or several agents | one loop first; workers per domain later, if the flows need them |
| AG-9 | The chat model of the agent's route | open: it sets the cost; measured on the reference flows |
| AG-10 | Notes that outlive a session | open: a corpus library needs a staleness rule first |
| AG-11 | A guarded SQL tool | not offered; reopened only by questions the tools cannot answer |
| AG-12 | A model with a small window | a turn fits its model's window by construction, with a profile per window size checked against the route's; 64,000 tokens is the smallest size with room to spare, 32,000 the floor |
| AG-13 | A list of hundreds of rows, and a report built on lists | the same loop: the list from the entity layer, each row read from the text and kept in a table note that the answer includes; no relations extracted at indexing |
| AG-14 | Time, and a document's kind | two keys of a document's metadata, `date` and `kind`, supplied by the loader; the scope filters by them and results show them; read as the document carries them now, a value of another form counting as none |
| AG-15 | What runs the loop | a graph of the LangGraph library inside the service: the graph, its state and its stream first; its fan-out, pause and saver when workers, a waiting turn or a stored turn are built. The ready agent loops built on it, its tracing and its hosted platform are not used. A turn's trace is taken by MLflow's tracing of the graph, with text cut to sizes |
| AG-16 | The tools for outside agents | later, a server of the Model Context Protocol as a second deployable of the service; until then the graph tools are kept as one catalogue apart from the loop, so that the server adds a transport and no copy |

---

## What is built first

The node descriptions ([Descriptions](02-node-descriptions-ssd.md)): the passport's entity profile, which needs no
model, then the description, one model call per node. Both show on the map's panels at once, and both are tools of
the agent unchanged. [Roadmap §2](06-roadmap.md#2-increments-at-a-glance) gives the order after them.

---

## Conventions

- Documents in this folder are in English and name other projects by their name, never by a location on a machine.
- Wording is data-agnostic: an example names a node by its reference or by an invented word, never by a topic.
- A statement about the built system keeps its reference; a statement without one is a proposal.
- A requirement has an id (`TL-`, `ND-`, `WM-`, `AR-`), a decision `AG-`, an idea of the backlog `B-`, so that a
  plan and a test can name it.
- A link named by a number, such as "06 §7.5", leads to the specification in `docs/ssd`. A document of this set is
  linked by its name: Overview, Toolset, Descriptions, Memory, Runtime, Flows, Roadmap.
- Relative links and heading anchors resolve; the check of [`docs/ssd`](../ssd/README.md#keeping-the-set-consistent)
  covers its own folder only, so a change here is checked by following its links.
