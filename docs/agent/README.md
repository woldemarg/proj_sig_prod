# InsightGraph Agent: Architecture and Specification Documents

This folder specifies an agent that answers questions over a corpus by navigating its graph the way an analyst does on
the map: it looks at how documents are grouped, how entities are spread over the levels, narrows the context, reads,
writes down what it found, and moves on. It also keeps the design of the node descriptions, which the agent and the map
share.

**Status on 2026-12-30.** Increments A1 to A5, the follow-up to A5 and A5G are built: the node descriptions
([plan](../plans/node-descriptions.md),
[gates](../reports/node-descriptions.md)), the read operations of a scope and the gateway's tool calling
([plan](../plans/scope-and-tool-calling.md); the gates of [A3](../reports/scope-operations.md) and
[A4](../reports/scope-and-tool-calling.md)), and the agent as a service with its chat on the map's page
([plan](../plans/agent-service.md), [gates](../reports/agent-service.md)). The gate held on both models that were asked;
the route takes the configured one (AG-9). The [follow-up to A5](../plans/agent-followup.md), the newest value first,
previews cut around the match and tools that a model of modest size can use, held its gate on such a model.
[A5G](../plans/agent-plan-and-answers.md) keeps a tool call written as text from being stored as an answer, and found no
use for a plan that the loop writes; the configured model was asked in it, `claude-sonnet-5-5` is still to be asked.
[A5H](../plans/agent-map-and-cases.md) took out the plan that no model kept and gave the agent's questions a second
version, both read on the two models ([report](../reports/agent-map-and-cases.md)); the map of a real corpus holds
places, and the tools do not find a subject that is a small part of one, so none is shown to a model yet.
[O1](../plans/traces-in-mlflow.md), the traces of a turn and of a written description in MLflow, is built and walked
live ([report](../reports/traces-in-mlflow.md)). [N1](../plans/narrow-subjects.md) read a search by single sentences:
with it both models find more of such a subject on the made-up corpora, and on the real one no gain is shown, so its
store is not merged ([report](../reports/narrow-subjects.md)). [N2](../plans/scalable-navigation.md), epic #535,
builds what N1 found that needs no new vector: `find_nodes` now goes by the passages of a search, and finds such a
subject on the map of a made-up corpus, on a real one a little less well than before
([report](../reports/scalable-navigation.md)); a `search` for twelve things takes 3 s where it took 14; a note of
the other communities of a search was read and is not built; both models were read with the first two, and no gain in
their answers is shown. [N3](../plans/graph-exploration.md), epic #546, is done: the passage from the map to
reading inside it. Its audit of recorded turns found almost no step that gives its context nothing in `window-64k`,
so no rule ends a look early; a card of each node that `find_nodes` lists and the topic of a found passage were
built on a branch and read on both models, where neither is ahead or behind and a rule of no harm fails on one, so
they are not merged ([report](../reports/graph-exploration.md)). [N4](../plans/graph-navigation.md), epic #556, is
done: whole cards for the nodes that lead a list, for neighbours and on the map, a count of what a turn left unopened,
and fewer calls that close a turn. Read together on both models, neither is behind in quality; a question about one fact
takes fewer calls on both, and one over several branches on the open model; that model's overviews confirm fewer parts of
the map by a source, and both go to the map less often ([report](../reports/graph-navigation.md)). What is left is in the [Roadmap, A6](06-roadmap.md#a6-later). The set sits beside [`docs/ssd/`](../ssd/README.md), which specifies the
graph the agent reads and everything that is built, the agent in [13](../ssd/services/13-agent-ssd.md), and follows
its conventions.

| Date | Revision |
|---|---|
| 2026-12-22 | the first iteration |
| 2026-12-23 | after five reviews and the measurements of [Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus) |
| 2026-12-24 | report questions: lists and comparisons walked as flows ([Flows §5.5](05-reference-flows.md#55-roster-everything-of-one-kind-that-is-tied-to-one-thing), [§5.6](05-reference-flows.md#56-comparison-one-thing-described-in-more-than-one-place)); the loop's library (AG-15, [Loop §1](07-loop-library.md#1-the-loops-runtime-library)); the tools for outside agents (AG-16, [Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent)). Nothing of it was run on a corpus |
| 2026-12-24 | reconciled with `docs/ssd` after A1 and A2: what is built is specified there, and this set keeps the reasons and what is still to be built |
| 2026-12-25 | the decisions of A3 and A4 accepted, and the design corrected where their plan, read against the code, found it wrong or silent: a designation's lexemes, the divisor of `of_item`, entities without a form, offsets within a section, topics newer than the served run ([Toolset §4](01-toolset-ssd.md#4-the-scope), [§5](01-toolset-ssd.md#5-the-tools)); no fallback with tools, the cached history, the second adapter ([Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools)) |
| 2026-12-25 | A3 and A4 built: what is built is specified in `docs/ssd`, their gates' measurements stand beside the questions they answer ([Roadmap §3](06-roadmap.md#3-the-increments)) |
| 2026-12-25 | the agent accepted ([ADR 0012](../ssd/adr/0012-question-answering-agent.md)): the set brought to [the plan of A5](../plans/agent-service.md) and to the gateway and navigation as built. The model's own lines are shown and stored, the answer is streamed once the loop works, and a follow-up sees the earlier turns. The loop's library and the trace have a document of their own, [Loop](07-loop-library.md) |
| 2026-12-26 | A5 built: what is built is specified in [13](../ssd/services/13-agent-ssd.md), and the measurements of its three gates stand beside the questions they answer: AG-9, RQ-6, RQ-7, FQ-1, TQ-11 ([Roadmap §3](06-roadmap.md#3-the-increments)) |
| 2026-12-26 | the owner's decisions on A5's measurements: the route's model is `claude-haiku-5-5` (AG-9), and focused questions stay with the agent; the follow-up to A5 begun ([plan](../plans/agent-followup.md)) |
| 2026-12-27 | the follow-up to A5 built: its gate stands beside that of A5 ([Flows §7.4](05-reference-flows.md#74-the-gate), [Roadmap §3](06-roadmap.md#3-the-increments)) |
| 2026-12-29 | A5G built: the study of the plan and of the map in a turn's opening stands beside the questions that it answers, and the measurements of the configured model beside AG-9 ([Roadmap §3](06-roadmap.md#3-the-increments)) |
| 2026-12-29 | O1 built: a turn's trace is described as it is taken ([Loop §2](07-loop-library.md)), and RQ-9 is decided ([Roadmap §3](06-roadmap.md#3-the-increments)) |

---

## What this set is for

1. To record what a reader of the graph can do today, with references to the specification and the code.
2. To define the agent as a whole: its tools, its working memory, its loop, and where each lives among the services.
3. To keep the reasons, the measurements and the open questions of the node descriptions, one function that serves the
   map's panels and the agent; their specification is in `docs/ssd`.
4. To name the decisions the owner is asked for, with their alternatives.
5. To order the work into increments that can each be checked.

It answers open question O-6 of the specification, "is retrieval for question answering in scope?"
([01 §16](../ssd/01-target-architecture.md#16-open-questions)), with a proposal, which the owner accepted
on 2026-12-25: [ADR 0012](../ssd/adr/0012-question-answering-agent.md).

---

## How to read a statement in these documents

| Tag | Meaning |
|---|---|
| **[Existing]** | true of this repository today; a specification section or a module is cited |
| **[Proposed]** | a design choice of this set that is not built; the document's status says whether the owner has accepted it |
| **[Open]** | undecided; the text says what is needed to decide |
| **[Reference]** | a fact about an outside approach (GraphRAG, the Open Knowledge Format, Claude's memory tool), with its source |
| **[Measured]** | a figure counted on a named corpus; one corpus and one run unless the text says more |

An untagged statement is of the built system. The exceptions wait, and their untagged statements are [Proposed]: the
library of notes ([Memory §9](03-working-memory-ssd.md#9-notes-beyond-a-session)), the server for outside agents
([Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent)), and increment A6 and the backlog of the
[Roadmap](06-roadmap.md).
Where this set and `docs/ssd` differ, `docs/ssd` holds. [Existing] marks what was there before the agent. Numbers follow
the same rule: a measured value names its report, a starting value says it is one, and this set adds no performance
target.

---

## Documents

```text
docs/agent/
├── README.md                     this file
├── 00-agent-overview.md          the graph as a reader finds it, the outside approaches, the agent in one page,
│                                 principles, the decision register
├── 01-toolset-ssd.md             the scope and the nine tools; the navigation operations behind them
├── 02-node-descriptions-ssd.md   the node descriptions, built: the design's reasons, measurements and open questions
├── 03-working-memory-ssd.md      the workspace of notes an agent keeps while it works
├── 04-agent-runtime-ssd.md       the agent service: the loop, its API, the gateway's tool calling, budgets, grounding
├── 05-reference-flows.md         the questions walked through tool by tool; the set's acceptance scenarios
├── 06-roadmap.md                 increments, gates, dependencies, what each changes in docs/ssd; a backlog of ideas
└── 07-loop-library.md            the library the loop runs on, and a turn's trace
```

### How the documents relate

- **[Overview](00-agent-overview.md)** is the ground and the design in one page. The others elaborate one part each and
  must not contradict it.
- **[Toolset](01-toolset-ssd.md)** defines the tools. A tool is an operation of the navigation service, so the page can
  offer an analyst the same operation.
- **[Descriptions](02-node-descriptions-ssd.md)** gives the reasons for what the description service
  ([06](../ssd/services/06-description-reconciliation-ssd.md)) does: the text a node's panel shows, and what the tool
  `describe` returns.
- **[Memory](03-working-memory-ssd.md)** and **[Runtime](04-agent-runtime-ssd.md)** give the design of the service
  `agent`, built as [13](../ssd/services/13-agent-ssd.md) says; **[Loop](07-loop-library.md)** says what the Runtime's
  loop takes from its library and what it does not.
- **[Flows](05-reference-flows.md)** tests the tool design on paper and later on a corpus;
  **[Roadmap](06-roadmap.md)** orders the work.

### How the set relates to `docs/ssd`

`docs/ssd` stays the specification of the built system. Names of jobs, events, read contracts and identifiers are
defined only in [document 10](../ssd/infrastructure/10-contracts-and-data-models.md). The names of this set that are
built (a service id, operations, columns, a profile kind) stand there, in their service's specification and in the
contract files; one of a part that waits enters them in the pull request that builds it, and may be renamed until then.
[Roadmap §5](06-roadmap.md#5-what-each-increment-changes-in-docsssd) lists those changes per increment.

---

## Recommended reading order

| If you want to… | Read |
|---|---|
| see what was approved, and why | this page → [Overview](00-agent-overview.md) §3, §5–§7 and §10 → [Roadmap](06-roadmap.md) §2 |
| see what the agent can do with the graph | [Flows](05-reference-flows.md), then [Toolset](01-toolset-ssd.md) §4–§5 |
| change the node descriptions | [06 of the specification](../ssd/services/06-description-reconciliation-ssd.md) for what they are, [Descriptions](02-node-descriptions-ssd.md) for why |
| build the tools | [Toolset](01-toolset-ssd.md), with [07 of the specification](../ssd/services/07-navigation-ssd.md) |
| build the agent service | [Runtime](04-agent-runtime-ssd.md) → [Memory](03-working-memory-ssd.md) → [Toolset](01-toolset-ssd.md) §5 |

---

## Decisions

The register, with recommendations and alternatives, is [Overview §10](00-agent-overview.md#10-decision-register).

| Accepted and built | Accepted, built when asked for | Open until decided or needed |
|---|---|---|
| AG-1 the agent in scope (O-6); AG-2, AG-3 the agent's tools and where their operations live; AG-4 how a node is described; AG-5 entity statistics in the passport; AG-6 the agent's working memory; AG-7 tool calling in the gateway; AG-8 one loop; AG-9 the route's chat model; AG-11 no SQL tool; AG-12 small windows; AG-13 long lists; AG-14 a document's date and kind; AG-15 the loop's library | AG-16 the tools for outside agents: the catalogue is apart from the loop for it | AG-10 notes that outlive a session |

---

## Conventions

- Documents in this folder are in English and name other projects by their name, never by a location on a machine.
- Wording is data-agnostic: an example names a node by its reference or by an invented word, never by a topic.
- A requirement has an id (`TL-`, `ND-`, `WM-`, `AR-`), a decision `AG-`, an idea of the backlog `B-`, so that a
  plan and a test can name it.
- A link named by a number, such as "06 §7.5", leads to the specification in `docs/ssd`. A document of this set is
  linked by its name: Overview, Toolset, Descriptions, Memory, Runtime, Flows, Roadmap, Loop.
- Relative links and heading anchors resolve; the check of [`docs/ssd`](../ssd/README.md#keeping-the-set-consistent)
  covers its own folder only, so a change here is checked by following its links.
