# 00. Agent Overview

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | What a reader of the graph has today, the outside approaches considered, the agent in one page, principles, the decision register |
| **Next** | [01 Toolset](01-toolset-ssd.md) |

Evidence tags: **[Existing]** built in this repository, **[Proposed]** introduced by this set, **[Open]** undecided,
**[Reference]** a fact about an outside approach. An untagged statement is [Proposed].

---

## 1. Purpose and scope

The map lets a person explore a corpus: open a domain, zoom to a community and a topic, read the documents behind it,
follow an entity to another branch. Some questions take many such steps: everything the corpus says about the entities
of one type, or one entity and what it is linked to across the corpus. The agent takes those steps itself, with the same
operations, and answers with its sources.

**In scope of this set:** the agent's tools, the node descriptions it shares with the map, its working memory, its
loop and its service; the changes each needs in the built services.

**Out of scope:** changes to how the graph is built (ingestion, extraction, growth, communities); any retrieval method
beyond those the specification has confirmed; a performance target.

Words used here as the page uses them ([07 §9](../ssd/services/07-navigation-ssd.md#9-deployment-and-configuration),
"A node's place and sources"): a **topic** is a concept, a **community** is a level-1 community, a **domain** is a
level-2 community. A **node** is any of the three.

---

## 2. Source material

| # | Source | Used for |
|---|---|---|
| S1 | This repository's specification, [`docs/ssd`](../ssd/README.md), and the services' code | everything tagged [Existing] |
| S2 | GraphRAG: the project's repository and documentation (indexing dataflow, outputs, global, local and DRIFT search), read on 2026-12-22; its README says the project is "largely in maintenance mode" | section 5.1, 5.2 |
| S3 | Two Microsoft Research posts: "GraphRAG: Unlocking LLM discovery on narrative private data" (2024-02-13) and "Introducing DRIFT Search" (2024-10-31) | section 5.1, 5.2 |
| S4 | The Open Knowledge Format: a Google Cloud post (2026-06-12, version 0.1) and the specification's version 0.2 in the `knowledge-catalog` repository, whose copy is a frozen snapshot | section 5.3; [Memory](03-working-memory-ssd.md) |
| S5 | Claude's developer documentation: the memory tool, context editing, compaction, tool use, prompt caching | section 5.4; [Memory](03-working-memory-ssd.md), [Runtime](04-agent-runtime-ssd.md) |
| S6 | LangGraph: the library's documentation and repository, its packages as the package index lists them, and the source of version 1.3.6 as installed, read on 2026-12-24; that version run on the services' Python against a scripted model, with no network and no database. For the alternatives to it: their packages as the package index lists them on that day, and Pydantic AI's version 2.84 as installed, read and not run | section 5.5; [Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library) |
| S7 | MLflow: its packages as the package index lists them and the source of version 3.19.0 as installed, read on 2026-12-24; its tracing run on a graph of S6's library against a local store, with a scripted model and no server | [Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow) |
| S8 | The Model Context Protocol: its specification, revision 2026-07-28 (the pages on tools and on versioning), and its Python package and the graph library's adapter for it as the package index lists them, read on 2026-12-24 | [Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent) |

Limits of the evidence: S2 to S5 and S8 were read, not run. S6 was read, and run for the checks that
[Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library) lists, with no provider and no database behind it; S7
likewise, for [Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow). GraphRAG's paper was not read;
where the documentation is silent this set says so. No measurement of an agent on this graph exists yet: every number
about the agent is a starting value.

---

## 3. The graph as a reader finds it

### 3.1 What is stored

```mermaid
flowchart TB
    D["document"] --> C["chunk<br/>(text, vector)"]
    C -->|"ACTIVATES, weight<br/>1 to 3 per chunk"| K["concept (topic)<br/>level 0"]
    K -->|"PART_OF, per run"| L1["community<br/>level 1"]
    L1 -->|"PART_OF, per run"| L2["community (domain)<br/>level 2"]
    C -->|"MENTIONS (extracted span)<br/>NAMES (projected form)"| E["entity<br/>(canonical form, label)"]
    E ---|"CO_MENTIONED"| E
    K ---|"RELATED_TO, and BRIDGES per run"| K
    L1 ---|"BRIDGES per run"| L1
    L2 ---|"BRIDGES per run"| L2
```

[Existing] ([10 §2.1](../ssd/infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references),
[10 §8](../ssd/infrastructure/10-contracts-and-data-models.md#8-read-contracts)):

- **The chunk is the hub.** A document is its chunks; a concept is the chunks that activate it; a community is its
  concepts, in one analytics run; an entity is the chunks linked to it. Every question of the kind "where does this
  occur" or "what else is there" is a count over a set of chunks.
- **Entities are typed.** An entity carries one `label` (the extractor's types: the bound `extractor` profile lists
  them, [03 §3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile)) and one canonical form. The label is the one
  its first mention gave it. Under the `exact` resolution profile an alias, and a name in another language, is another
  entity ([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)).
- **Two kinds of link** join a chunk and an entity: `mention`, a span the extractor found, with a score; `name`, a
  known form found in the chunk's words. An entity's degree gives it a status: `singleton`, `bridging` or `hub`.
- **Every node has a passport**, computed without a model: top terms, top entities, representative chunks. A node may
  have a **summary**, a title and a short text written by a chat model, generated in advance for the top level and on
  request below it ([06](../ssd/services/06-description-reconciliation-ssd.md)). Since increments A1 and A2 of this
  set the passport also holds an entity profile by type, and on a new corpus the summary is a description of
  version 3 ([Descriptions](02-node-descriptions-ssd.md)).
- **States are named.** A read carries its `basis`, the epoch and the run it was computed from; the map serves one
  run, and a node that merged, split or retired resolves to its successors.

### 3.2 What a reader can do today

[Existing] The navigation API
([07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy)):

| Operation | Gives |
|---|---|
| `GET /map` | one level, or a node's children, with sizes, titles, top terms and edges; since A1 and A2 also a node's entity counts by type, the titles of its leading documents and its description's lead |
| `GET /nodes/{node_ref}` | a node's passport (with its entity profile since A1), summary (with its sources since A2), counts, parent, status, position |
| `GET /nodes/{node_ref}/children` | a community's parts; a concept's chunks by weight; an entity's chunks |
| `GET /nodes/{node_ref}/documents` | a node's documents by their share of the node, and the node's share of each document |
| `GET /nodes/{node_ref}/neighbors`, `GET /subgraph` | bounded walks over the relationships, one or two hops |
| `GET /chunks/{chunk_id}` | a chunk's text, its document and section, its concepts and entities |
| `POST /search` | chunks for a question: `hybrid`, `bridge` or `lexical` |
| `POST /nodes/{node_ref}/summary` | a node's summary, generated when absent or stale |
| `GET /status`, `/status/epochs`, `/status/entity-types` | freshness, epochs, the extractor's labels |

### 3.3 What is missing for the questions of section 8

GA-1 and GA-6 are closed in the code since increments A1 and A2 ([Descriptions](02-node-descriptions-ssd.md), its
header); their rows stay as the record of what was missing. The others are open.

| # | Gap | Evidence | Closed by |
|---|---|---|---|
| GA-1 | No statistics by entity type: a passport lists five entities without their labels, and nothing counts entities per node. | [06 §5](../ssd/services/06-description-reconciliation-ssd.md#5-data-model-and-persistence), `top_entities` | [Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile); built, A1 |
| GA-2 | An entity cannot be found by its name: the registry is read only inside the bridge search. | [07 §7.3](../ssd/services/07-navigation-ssd.md#73-search), step 3 | [Toolset §5.4](01-toolset-ssd.md#54-find_entities) |
| GA-3 | A set of chunks cannot be counted over a dimension (its documents, its communities, the entities it holds), except a node's documents. | [07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy) | [Toolset §5.5](01-toolset-ssd.md#55-facet) |
| GA-4 | Search covers the whole corpus only; it cannot be held to a node or to the chunks of an entity. | [07 §7.3](../ssd/services/07-navigation-ssd.md#73-search) | [Toolset §5.3](01-toolset-ssd.md#53-search) |
| GA-5 | Texts are read one chunk at a time; a document's part inside a node cannot be read as one extract. | `GET /chunks/{chunk_id}` | [Toolset §5.6](01-toolset-ssd.md#56-read) |
| GA-6 | A summary is three or four sentences from at most six passages near the centroid. It does not say what is grouped and why, and a community's text is not built from its parts' texts. | [06 §7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared) | [Descriptions §5](02-node-descriptions-ssd.md#5-the-description); built, A2 |
| GA-7 | The gateway's chat has no tool calling: a turn that asks for a tool is answered as a cut-off answer. | [08 §6](../ssd/services/08-llm-gateway-ssd.md#6-interfaces-and-contracts) | [Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools) |
| GA-8 | Nothing answers a question over several steps, and nothing keeps what was found between steps. | O-6, [01 §16](../ssd/01-target-architecture.md#16-open-questions) | [Memory](03-working-memory-ssd.md), [Runtime](04-agent-runtime-ssd.md) |
| GA-9 | A node cannot be found by its subject: the map lists a level, and search returns chunks. A subject that no entity type names has no way in but a search's leading chunks. | [07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy) | [Toolset §5.9](01-toolset-ssd.md#59-find_nodes) |
| GA-10 | Nothing filters or orders by a document's date or kind, and no answer shows them. | `documents_v1.metadata` is stored and read by no operation ([02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)) | [Toolset §4.2](01-toolset-ssd.md#42-belonging) |
| GA-11 | A long document cannot be read past its first extract, nor a chunk together with its neighbours. | `GET /chunks/{chunk_id}` | [Toolset §5.6](01-toolset-ssd.md#56-read) |
| GA-12 | Two things that share a document and no passage cannot be asked for together. | every read is by a node or by a chunk ([07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy)) | [Toolset §4.1](01-toolset-ssd.md#41-grammar) |

---

## 4. What the graph gives an agent

1. **A way down.** Three levels above the text, each node with a passport and, once asked, a description. A corpus of
   thousands of documents is first read as a few dozen domains, never as chunks.
2. **A way up.** From any chunk the path to its topic, community and domain is two joins. A finding made in the text
   can be placed on the map, and "this occurs in two separate parts of the corpus" is a count.
3. **A way across.** An entity links chunks that share nothing else. Co-mention and the name layer connect branches
   that the latent layer keeps apart ([00 §1](../ssd/00-system-architecture-overview.md#1-purpose-and-scope)).
4. **Exact names.** The registry holds the forms as written and their types, so the agent filters by an identifier
   and does not guess at spellings.
5. **Cheap counts.** Entity links, memberships and document bounds are rows. How entities of a type spread over the
   domains costs a query and no model call.
6. **Stable references.** A `node_ref` names a chunk, an entity, a concept, a community or a document for the life of
   the corpus, so a note written at one step still points at something at the next.

---

## 5. Outside approaches: what is taken and what is not

### 5.1 GraphRAG

[Reference, S2] GraphRAG indexes a corpus with a chat model: it extracts entities and relationships with descriptions
from every text unit, detects communities by hierarchical Leiden over the entity graph, and writes a **community
report** (title, summary, rated findings) for every community. Its documentation estimates graph extraction at
"roughly 75% of indexing cost". It answers through four query methods: **global** (a map-reduce over the reports of
one level), **local** (entities matched to the question, then a context packed from their text units, reports,
relationships and claims), **DRIFT** (section 5.2) and **basic** (vector search over text units).

| GraphRAG | InsightGraph [Existing] | Consequence here |
|---|---|---|
| text units | chunks | the same |
| entities with descriptions, from a chat model | entities from a span extractor, with a label and no description ([00 §7](../ssd/00-system-architecture-overview.md#7-key-architectural-constraints), K3) | an entity is described by what the corpus says near it, read on request |
| relationships with descriptions | `CO_MENTIONED` and the name layer, without text | a link between two entities is shown by the chunks that hold both |
| communities over the entity graph | communities over the concept supergraph, two levels, with lineage; concepts below them | the hierarchy covers every chunk, not only chunks with entities |
| a community report per community, at indexing | a passport per node, without a model; a short summary on request or pre-warmed (K4) | reports are written when asked for and cached, top level first |
| global search: map-reduce over reports | none | the tools `map` and `describe`; no map-reduce in the first version |
| local search: entity-centred context | the bridge query | the tools `find_entities`, `facet` and `read` |
| answers cite record ids | every read names its basis | answers cite `node_ref`s that a tool returned |

**Taken:** the description of a community as the unit of orientation; a report written from the reports of the
parts below it; the two directions of
a question, from the top and from an entity; citations by record id.

**Not taken:** extraction by a chat model at indexing (K3, K4, and its cost); claims; a report for every community in
advance. [Reference, S2] The fetched documentation does not say how a higher-level report is built when its content
exceeds the context window; [Descriptions §5](02-node-descriptions-ssd.md#5-the-description) gives this set's own rule.

### 5.2 DRIFT

[Reference, S3] DRIFT starts as global search does and continues as local search does. Its **primer** compares the
question, expanded into a hypothetical answer, with the community reports and takes the top K, which give a first
answer and follow-up questions. Each **follow-up** runs a local search and may raise further questions, for a fixed
number of rounds (two in the post). The **output** is the hierarchy of questions and answers. On 5,000 news articles
and 50 local questions it was preferred to local search on comprehensiveness 78 % of the time and on diversity 81 %,
by a model's pairwise judgement; the post gives no cost.

**Taken:** the order of work. The agent orients on descriptions, then follows what it found with entity-centred steps,
and keeps the questions it raised. It is the loop of [Runtime §7](04-agent-runtime-ssd.md#7-processing-logic), with the
model choosing the follow-ups and the workspace holding them.

**Not taken:** a fixed number of rounds and a fixed primer; they become a budget
([Runtime §7.3](04-agent-runtime-ssd.md#73-budgets)).

### 5.3 The Open Knowledge Format

[Reference, S4] OKF is a format, not a service or a library: a **bundle** is a directory of Markdown files, one per
concept, each with YAML front matter. Only `type` is required. A concept's id is its path. `index.md` (progressive
disclosure, one level at a time) and `log.md` (dated entries) are reserved names. Provenance is a `sources` list, and
a claim is tied to a source by a Markdown footnote; `generated` and `verified` say who wrote and who confirmed a
concept; `status` and `stale_after` give its lifecycle. The specification "does not store a credibility score". Extra
keys are allowed and must be preserved. Its reference tooling is a proof of concept for one data warehouse; no
validator or parser is published. Version 0.1 is called "a starting point, not a finished standard".

**Taken:** the layout and the front matter, as the shape of the agent's notes
([Memory §5](03-working-memory-ssd.md#5-a-note)): a file per finding, sources with footnotes, who generated and who
verified, an index and a log. A bundle exported from a session is readable by anything that reads Markdown.

**Not taken:** any dependency: the format is written by one small module. The types OKF shows are for data assets;
the notes define their own few.

### 5.4 Claude's memory and context management

[Reference, S5] The memory tool is a client-side tool: the model issues `view`, `create`, `str_replace`, `insert`,
`delete` and `rename` on files of a memory directory, and the application stores them. Claude Code keeps an index file
that is in context from the start of every session and one fact per file, with a one-line description each. Two
features keep a long run within its window: **context editing** clears old tool results, and **compaction**
summarises earlier turns. Current models check that a replayed history was not edited, so a harness is expected to be
append-only. Tool calls of one turn may be issued in parallel and their results go back in one message. A stable
prefix (tools, then the system prompt) is cached by the provider.

**Taken:** the index that is always in context and the files read on demand; the six commands; the rule that the
context is working memory and the files are what lasts; an append-only history; parallel read-only tool calls; a
stable prefix.

**Not taken:** a provider's own memory or compaction features as a dependency: the gateway keeps the agent
provider-neutral ([08](../ssd/services/08-llm-gateway-ssd.md)), so the loop reduces its context by its own rule
([Runtime §7.4](04-agent-runtime-ssd.md#74-context)).

### 5.5 LangGraph

[Reference, S6] LangGraph is a library that runs an agent's loop as a graph: functions over one typed state, with
edges chosen by the state. Around that it offers a stream of events from a running graph, a fan-out of one node's work
to many with the results gathered, a pause that waits for a person, and a saver that stores the state after every step
so that a run can be resumed. A ready agent loop with middleware, a larger ready agent and a hosted platform with a
tracing service are built on it, as separate packages and services. [Reference, S7] MLflow's tracing follows a graph
of it by one call, a span per node ([Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow)).

**Taken:** the graph, its state and its stream, as the runtime of the loop (AG-15), and with them a turn's trace;
later, when the need is shown, the fan-out for workers per domain, and the pause and the saver for a turn that waits
or must survive a restart ([Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library)).

**Not taken:** the ready agent loops, whose rules for a long context (summarising, clearing old results) are the
ones this set replaces with a hand-off through the notes; the library's message classes and provider integrations,
since the gateway is the only path to a model; its long-term store, since notes are rows of the `agent` schema; its
tracing service and its hosted platform, since corpus text leaves the deployment only for the gateway's provider.

---

## 6. The agent in one page

```mermaid
flowchart LR
    AN(["Analyst<br/>(the page)"]) -->|"question, stream"| AG["agent-api"]
    AN -->|"map, panels, search"| NAV["navigation-api"]
    AG -->|"tools, as the reader"| NAV
    AG -->|"chat with tools"| GW["llm-gateway"]
    AG --> AS[("agent<br/>sessions, steps, notes")]
    NAV --> RC[("read contracts")]
    NAV -->|"describe"| DE["description-api"]
    DE -->|"chat"| GW
    DE --> DS[("description<br/>passports, summaries")]
```

Three parts:

1. **Tools** ([Toolset](01-toolset-ssd.md)). Nine of them. Eight read the graph and are operations of `navigation`;
   one writes the agent's notes. Most graph tools take a **scope**, a small filter that names a set of chunks (in
   these nodes, mentioning these entities, using these words, in documents of this period), and answer with counts
   first and identifiers the next call can use.
2. **Descriptions** ([Descriptions](02-node-descriptions-ssd.md)). A node's passport gains its entity profile. A
   description is written in one model call: a concept's from its leading documents, a community's from its three
   largest concepts, a domain's from its three largest communities, each part read as its description when it has
   one and as its passport when it has none. It is written when asked for, cached as summaries are, and it is the
   tool `describe`. Writing every missing part first, level by level, is a profile option.
3. **Working memory** ([Memory](03-working-memory-ssd.md)). A workspace of notes per session: an index that is always in
   context, a note per finding with its sources, a log of steps. Findings leave the context once they are in a note.

The loop ([Runtime §7](04-agent-runtime-ssd.md#7-processing-logic)): the model reads the question, the corpus's top
level and the workspace's index; it calls tools, in parallel where it can; it writes notes; it stops within a budget and
answers from its notes, citing chunks and documents that a tool returned. It runs as a graph of the LangGraph library
inside the service (AG-15).

The agent is a service of its own: one deployable in its own container. The page reaches it through the edge proxy,
and it reaches three things, the database, `navigation-api` and `llm-gateway`; no model is called but through the
gateway ([Runtime §9](04-agent-runtime-ssd.md#9-deployment-and-configuration)). Its graph tools are kept as one
catalogue apart from the loop, so that a server of the Model Context Protocol can later offer them to an agent of
another make (AG-16, [Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent)).

---

## 7. Principles

| # | Principle | Because |
|---|---|---|
| P1 | **The agent does what an analyst does on the map.** Every tool is an operation the page can offer. | one read path to test and secure; a person can repeat any step of an answer |
| P2 | **One scope, a few verbs.** A scope is a filter on chunks; tools differ in what they return for it. | tools compose without a tool per question; the chunk is the hub (section 3.1) |
| P3 | **A set is described, not listed.** A scope names nodes and entities, not thousands of chunk ids. | the context stays small; a note can record the scope and a later step can run it again |
| P4 | **Counts before text.** A tool answers with sizes and a ranked head; text is read on purpose, within a budget. | thousands of documents never fit; the passport and the counts decide where to read |
| P5 | **No model at indexing, no description before it is wanted.** | K3 and K4 of the specification; cost follows use |
| P6 | **What is found is written down with its sources.** An answer cites what a tool returned. | a long run outlives its context; an answer can be checked |
| P7 | **Read-only by construction.** The agent's database role writes its own schema only; its tools read as the reader. | corpus text is untrusted input to the model; an injected instruction must find nothing to do |
| P8 | **Provider-neutral.** The model is a gateway route; the history is append-only. | [ADR 0008](../ssd/adr/0008-llm-gateway.md); a route may change its model |
| P9 | **Controls before claims.** The agent is measured against plain search with one model call on the same questions. | K8 of the specification |

---

## 8. What the agent is for

Eight families of question. [Flows](05-reference-flows.md) walks one of each through the tools.

| Family | The question | Starts from |
|---|---|---|
| Overview | what is in this corpus, or in this domain | the top of the map |
| Sweep | everything about the entities of one type, or about a subject that has no name, domain by domain | the entity profile of the passports; the topics nearest the subject |
| Profile | one named entity: where it occurs, with what, in which parts of the corpus | the registry |
| Focused question | a fact that sits in a few chunks | search |
| Chain | from one thing to what other documents tie to its parts, through text that holds no entity for them | search, and the words of the text |
| Roster | everything of one kind that the documents tie to one thing, each with what it is to it: a list that may run to hundreds of rows | the entity layer, page by page; the text for each row |
| Comparison | one thing described in several places or at several times: do the descriptions agree, and which is current | the thing's names, designations and subject; the documents' dates |
| Follow-up | a further question in the same session | the workspace |

---

## 9. Constraints and assumptions

| # | Constraint or assumption | Origin |
|---|---|---|
| C1 | `search` keeps the confirmed retrieval methods, and no model but the question embedder runs inside it; the agent adds no ranking of its own. The agent is a chat model at question time, above retrieval: K2 says none runs there, which is what AG-1 asks the owner to change. | K2, [00 §7](../ssd/00-system-architecture-overview.md#7-key-architectural-constraints) |
| C2 | No chat model runs over every chunk; descriptions are written on request or by the pre-warm. | K3, K4 |
| C3 | Chunk text leaves the system only through navigation's API, and reaches a hosted chat provider only for a corpus that binds a profile for it. | [07 §4](../ssd/services/07-navigation-ssd.md#4-non-functional-requirements), [06 §4](../ssd/services/06-description-reconciliation-ssd.md#4-non-functional-requirements) |
| C4 | Access is by corpus and role; a session belongs to the user who opened it. | C-1, [10 §12](../ssd/infrastructure/10-contracts-and-data-models.md#12-open-questions) |
| C5 | A community is read in the served run, as the map reads it. | [07 §7.1](../ssd/services/07-navigation-ssd.md#71-which-run-is-on-the-map) |
| C6 | One PostgreSQL cluster holds the agent's data, in a schema of its own. | [ADR 0002](../ssd/adr/0002-postgresql-single-system-of-record.md) |
| A1 | A question is answered in minutes, and a long list or a sweep in tens of minutes under a profile whose budget allows it (the starting one ends a turn at ten minutes), not in a request's deadline; the page shows the steps as they happen. | this set |
| A2 | Entities stay as the resolution profile leaves them: the agent groups aliases itself and says so. | [03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles) |
| A3 | The model of the agent's route may have a window of a few tens of thousands of tokens. A turn fits it by its profile, not by the model reading little. | AG-12; [Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window) |
| A4 | The graph holds what the text holds. A source's form (a table, a slide, a data file) reaches the tools as the text it was turned into, and a document's date and kind only as metadata its loader wrote. A corpus is taken to be mostly prose: a source that is rows is loaded so that a row keeps its headings, or as a description of itself; loaded as bare rows it forms topics of rows, and names with no sentence around them. How a source becomes text is outside this set. | [02 §3](../ssd/services/02-ingestion-ssd.md#3-functional-requirements), ING-4 and I-1 |
| A5 | A corpus's entity types are chosen before it is loaded, from the kinds of thing its questions will list: a list is drawn from the entity layer, and a kind without a type is listed by reading only. [Existing] A new corpus may take up to 25 types of its own. | [03 §3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile), PL-134 |

---

## 10. Decision register

| # | Decision | Status | Alternatives considered | Where |
|---|---|---|---|---|
| AG-1 | Question answering is in scope, as an agent in a ninth service, `agent`: a deployable of its own in its own container, which reaches a model only through `llm-gateway`. | Proposed; the owner's (O-6) | no agent, the map only; answer synthesis inside `navigation`, which would give the read path a chat model and state | [Runtime](04-agent-runtime-ssd.md) |
| AG-2 | The tools are nine typed operations over one scope. The model writes no query language. | Proposed | a read-only SQL tool (AG-11); one tool per endpoint, about fifteen, which do not compose; stored result sets passed by handle, which need a store, a lifetime and a staleness rule | [Toolset](01-toolset-ssd.md) |
| AG-3 | The graph tools are operations of `navigation`; the agent calls them over HTTP with a service token and the reader's identity. | Proposed | the agent reads the `*_api` contracts itself, which makes a second read path and a second copy of search | [Toolset §6](01-toolset-ssd.md#6-navigation-operations) |
| AG-4 | A description is written in one model call from the node's three largest parts: a concept's from its leading documents; a node's above from its parts' descriptions where they exist and from their passports where they do not. It is written when asked for and cached, the domains in advance, in the one language the profile names. It is version 3 of the `summary` profile, in `description`. | Accepted (owner, 2026-12-23) | a report for every node at indexing (GraphRAG); a map-reduce over all of a node's chunks, whose cost grows with the node; the pyramid as the default, every missing part written first: thirteen calls for a cold domain, kept as a profile option (NQ-10); a separate description service | [Descriptions §5](02-node-descriptions-ssd.md#5-the-description) |
| AG-5 | The passport stores an entity profile: entities and linked chunks per label, and the top names of each. | Accepted (owner, 2026-12-23) | counted on each request, which costs a join per node on every map read | [Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile) |
| AG-6 | Notes follow the Open Knowledge Format's layout and front matter, are stored as rows of the `agent` schema and exported as a bundle of files. | Proposed | files on a volume, which a second replica cannot share; free-form text in one column, which cannot be searched by kind or carry sources; a vector index of notes, not needed for tens of notes | [Memory](03-working-memory-ssd.md) |
| AG-7 | The gateway's chat contract gains tool calling, with the assistant's turn returned for replay unchanged. | Proposed | a text protocol parsed by the agent, which fails on any stray line; the agent calling a provider directly, which breaks [ADR 0008](../ssd/adr/0008-llm-gateway.md) | [Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools) |
| AG-8 | One loop per question. Workers per domain are added only if the sweep flow needs them. | Proposed | a lead with workers from the start, which multiplies cost and state before a need is shown | [Runtime §11](04-agent-runtime-ssd.md#11-implementation-considerations) |
| AG-9 | The chat model of the `agent` route. | Open | to decide: runs of the reference flows on two or three models, with steps, tokens and the checks of [Flows §7](05-reference-flows.md#7-how-the-flows-are-judged) | [Runtime §12](04-agent-runtime-ssd.md#12-open-questions) |
| AG-10 | Notes that outlive their session, as a library of the corpus. | Open | to decide: who may promote a note, and how a note is marked when its nodes change | [Memory §9](03-working-memory-ssd.md#9-notes-beyond-a-session) |
| AG-11 | No SQL tool. | Proposed | a read-only role with a timeout and a row limit: flexible, but the model must then hold the run, the growth run and the current-chunk rule itself, and a wrong join answers silently | [Toolset §11](01-toolset-ssd.md#11-alternatives-considered) |
| AG-12 | A turn fits the window of its model by construction: one bound on the results of a step, a bounded opening, a hand-off through the notes, and the answer at a budget's end written from the notes. A profile is sized for a window and checked against the route's before a turn starts. | Proposed | a large-window model only, which lets the window choose the model; the provider's own clearing or summarising of old results, which ties the loop to one provider; cutting old results out of the history, which breaks the replayed turn (AR-9) | [Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window), [§7.4](04-agent-runtime-ssd.md#74-context) |
| AG-13 | A list, and a report built on lists, is answered by the same loop: the list is drawn from the entity layer page by page, each row's tie is read from the text, the rows are kept in a table note, and the answer includes the note. | Proposed | relations and attributes extracted by a chat model at indexing and queried as rows, which is a model call per chunk (K3, K4) and still reads what it did not foresee; a map-reduce over every chunk of a scope, whose cost grows with the scope and not with the answer; a report pipeline beside the agent, a second loop to build and to judge; a larger reply, which copies every row through the model | [Flows §5.5](05-reference-flows.md#55-roster-everything-of-one-kind-that-is-tied-to-one-thing), [Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding) |
| AG-14 | A question of time, or of what kind a document is, rests on two keys of the document's metadata, `date` and `kind`, which the loader supplies. The scope filters by them, a result shows them, and documents can be listed newest first. A value of another form counts as none, and both are read as the document carries them at the time of the read, not held to a basis. | Proposed | dates as entities, which date a passage and not a document, and which the default extractor no longer marks ([03 §3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile), PL-127); a date read from each document's text by a chat model at loading (K3); no notion of time, which leaves "what is current" to the wording of a search | [Toolset §4.2](01-toolset-ssd.md#42-belonging), [Flows §5.6](05-reference-flows.md#56-comparison-one-thing-described-in-more-than-one-place) |
| AG-15 | The loop runs as a graph of the LangGraph library inside `agent-api`. The first version takes the graph, its state and its stream; the fan-out, the pause and the saver are taken when workers, a waiting turn or a stored turn are built. The nodes, the gateway's client, tool execution and every store stay this service's code. A turn's trace is the graph's: taken by MLflow's tracing of the library, with text cut to sizes ([Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow)). | Proposed; the owner's direction of 2026-12-24, if the design fits the library, which the Runtime checks | the loop written by hand, this set's earlier choice: near equal for the first version, with a turn's trace marked by hand, while workers, a pause and a stored turn would each be written here; the library's ready agent loop or `deepagents`, whose own rules for a long context and own workspace would stand in place of this set's; Pydantic AI, a lighter library, whose ready loop would hold this set's rules as fittings and not as nodes; a durable-execution engine under a hand-written loop, which answers only a turn that survives a restart; a provider's own agent kit or hosted loop, against [ADR 0008](../ssd/adr/0008-llm-gateway.md) | [Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library) |
| AG-16 | The graph tools can be offered to outside agents by a server of the Model Context Protocol, a second deployable of the service `agent`, later. Until then the design keeps what makes that server a thin layer: the tools are operations of `navigation`, and their definitions, their calls and the forms of their results are one catalogue that knows nothing of the loop. `notes`, the ledger and the citation check stay the agent's and are not served. | Proposed; the owner's direction of 2026-12-24. Not built in the first version | the agent reaching its own tools through that server from the first version, which puts one more service in every step and the step's bound and the ledger behind a protocol; the server as a route of `agent-api`, which gives one process two audiences and two ways of proving identity; `navigation` speaking the protocol itself, which gives the read path a second interface to keep; nothing, since the operations are plain HTTP, which leaves an outside agent to write the definitions and the result forms again | [Toolset §6.1](01-toolset-ssd.md#61-the-same-tools-for-an-outside-agent) |

An accepted decision that changes the architecture, as AG-1 does, becomes a decision record in
[`docs/ssd/adr`](../ssd/adr/README.md) when its increment starts. The others, AG-4 and AG-5 among them, become a
decision row (`PL-nn`) of the [traceability matrix](../ssd/traceability-matrix.md) in the pull request that builds them.

---

## 11. Open questions

| # | Question | Blocks | Needed to resolve |
|---|---|---|---|
| OQ-1 | Does the entity's label serve as its type everywhere, or are per-link labels needed (one form read as two types)? | nothing; [Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile) uses the entity's | [Measured] On one corpus 2.0 % of the entities with a mention have mentions of more than one label, 8.2 % of those mentioned in two chunks or more, and 2.8 % of the mentions carry another label than their entity's ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)). The entity's label stands as the type. A distribution of labels per entity is not stored: it would be a change of the `entity` service, and the per-link labels are read by `graph` alone today. Meanwhile the flows look a name up without a type and back a sweep by type with a sweep by subject ([Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)). Reopened by a corpus, such as one with types of its own, where the count, repeated in increment A1, is several times that |
| OQ-2 | Do aliases need merging before the profile and roster flows are useful? | the quality of the profile flow; the roster flow's lists and every count made over them, where a split name reads as two providers (L18 of [Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)) | the `normalised` or `blocked` resolution profile of Stage 5, or a measured share of split entities: on the planted corpus, the rows an answer gives for one planted organization |
| OQ-3 | Is a description from three parts enough? Measured on one corpus: three parts hold about half of a community, and the nine topics under a domain under half of it ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)). | the default of `context.parts` | a reviewed sample on the largest corpus at hand, at 3 and at 5 parts ([Descriptions §12](02-node-descriptions-ssd.md#12-open-questions)) |
| OQ-4 | Are the agent's tools offered to outside clients, for example over the Model Context Protocol? | nothing. Answered in direction by AG-16: foreseen as a server of its own, later; A5 keeps the tool catalogue apart from the loop for it | what is left is TQ-12 of the [Toolset](01-toolset-ssd.md#12-open-questions): which corpora are served out, and how an outside client proves who it is; N-3 of [07 §12](../ssd/services/07-navigation-ssd.md#12-open-questions-and-decisions) asks the same of search |
