# 06. Roadmap

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | The increments that build the node descriptions, the tools and the agent; their gates, order and dependencies; what each changes in `docs/ssd` |
| **Depends on** | the decisions of [Overview §10](00-agent-overview.md#10-decision-register) |

Evidence tags as in the [Overview](00-agent-overview.md). An untagged statement is [Proposed].

---

## 1. Principles of the order

1. **Each increment but one is useful without the next.** The entity profile and the descriptions improve the map
   on their own. The read tools serve the page before any agent exists. The exception is A4: tool calling in the
   gateway has no caller but the agent, and is built only for A5.
2. **The cheapest evidence first.** The entity profile needs no model and shows at once whether entity types tell
   domains apart on a real corpus, which the sweep flow rests on.
3. **A gate per increment**, stated before it starts, as the specification's stages have
   ([12](../ssd/12-implementation-roadmap.md)).
4. **The increments form a milestone of their own, with one tie to Stage 5.** [Existing] A corpus that already has
   passports keeps its passport profile until a `repassport` campaign, which was planned with Stage 5
   ([09 §8](../ssd/infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)). So A1 gives the entity
   profile to a corpus loaded after it, and to an existing corpus by that campaign, which A1 builds (section 3). Nothing else here waits for Stage 5 (scale) or Stage 10 (hardening).

---

## 2. Increments at a glance

| # | Increment | Services | Needs a model | Depends on | Size |
|---|---|---|---|---|---|
| A1 | Entity profile in the passport | `description`, `navigation`, the page; `coordinator` with `repassport` | no | — | small; medium with `repassport` |
| A2 | Descriptions, version 3 | `description`, the page | the `summary` route | A1 (its names by type; not strictly) | medium |
| A3 | Scope and read tools | `navigation`, the page | no | A1 for `entity_counts` on the map | medium |
| A4 | Tool calling in the gateway | `llm-gateway` | the stub; then a provider | — | small; medium with a second chat adapter |
| A5 | Agent service | `agent` (new), the page | the `agent` route | A2, A3, A4 | large |
| A6 | Later | | | A5 | — |

```mermaid
flowchart LR
    A1["A1 entity profile"] --> A2["A2 descriptions v3"]
    A1 --> A3["A3 scope and read tools"]
    A4["A4 gateway tool calling"] --> A5["A5 agent service"]
    A2 --> A5
    A3 --> A5
    A5 --> A6["A6 later:<br/>workers, library, outside clients"]
```

A1 and A2 are built ([Descriptions](02-node-descriptions-ssd.md), its header). What is left starts from them: A3 and
A4 depend on nothing unbuilt and not on each other, so they run side by side, A4 once AG-7 is accepted; A5 starts
when both are done.

A3 and A4 change different services and different contract files: `navigation.openapi.yaml`, five operations and the
scoped search, and `llm-gateway.openapi.yaml`. Each lands its change of the contract file first, as a commit of its
own.

---

## 3. The increments

### A1. Entity profile in the passport

| | |
|---|---|
| **Specification** | [Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile) |
| **Builds** | the table `node_entities`; `passports.entity_profile` and its view column; the concept and community refresh steps; the passport profile's two parameters; on the map's nodes `entity_counts` with each type's leading names, and `documents`: the card a map shows without a model; the profile in a node's panel |
| **Corpus** | [Existing] A corpus that has a concept-refresh job keeps its passport profile: the coordinator refuses the change until a `repassport` campaign, which the specification placed in Stage 5. **`repassport` is built here** (owner, 2026-12-23). It calls no model: passports and the stored counts are recomputed from the links, where a new load of the same corpus embeds and extracts every text again to reach the same graph. As the code reads, it needs three things: the campaign's kind in the coordinator, closed by the passports' event and not by an epoch as the three built campaigns are; the concept refresh selecting every passport of another profile than the job's; the community refresh run again for the served run. The event that closes it derives no job: the graph, the run and the members are the same, so the layout stands, and a campaign that recomputes passports must not start a pre-warm, which calls the model. With it A1 and A2 are measured on the corpus of the lifelong demo as it stands, and a later change of a passport parameter needs no reload |
| **Gate** | criteria 1 and 2 of [Descriptions §10](02-node-descriptions-ssd.md#10-testing-and-acceptance), on a corpus loaded under the new profile and, with `repassport`, on an existing corpus after the campaign; the contract check against both contract files (section 5); the refresh jobs' time on that corpus reported beside its value before the change |
| **Tells us** | whether entity types separate the domains of a real corpus; the share of concepts at the cap; whether the entity's label is a usable type (OQ-1): the report gives the share of entities whose mention links carry more than one label. [Measured] On the corpus of the lifelong demo it is 2.0 % ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)). Also reported: the share of each type's mentions that hub entities carry, and whether the cards' leading names tell the domains apart |
| **Needs decided** | AG-5 |

### A2. Descriptions, version 3

| | |
|---|---|
| **Specification** | [Descriptions §5–§7](02-node-descriptions-ssd.md#5-the-description) |
| **Builds** | the context of a topic (documents) and of a community (parts read as a description or as a passport, what joins them, what lies outside them); the prompt, validation and `sources`; the profile's language, required, and its check; the default pre-warm of the domains; the option that writes the parts first, with the stream's `progress`; the two ways to choose the parts; `upgradable` and the pre-warm's rewrite of such nodes; a request's turn before the pre-warm's; the panel's marks and coverage; `lead` on the map |
| **Gate** | criteria 3 to 5 of [Descriptions §10](02-node-descriptions-ssd.md#10-testing-and-acceptance), and its Integration and Contract rows: one call for a cold node; one generation for two concurrent requests; a request claimed before the pre-warm's next node; under `generate`, 13 calls for a cold domain and not 26 for two requests; the `summary` route's bound not below the profile's `output.max_tokens`. The sample read by the owner, on the same nodes: version 2 against version 3; three parts against five (NQ-1); parts read as passports against parts written first (NQ-10), the last two on communities and domains. Tokens and time per level, and the pre-warm's time, reported |
| **Tells us** | whether three parts describe a domain (NQ-1) and whether the largest are the right three; whether a text written from passports reads as well as one written from descriptions (NQ-10); the cost and time of a call; how often the language check and the number check fire |
| **Needs decided** | AG-4 |
| **Order inside** | topics first, since they need nothing below them and can be sampled alone; then communities; then domains |

### A3. Scope and read tools

| | |
|---|---|
| **Specification** | [Toolset §4–§6](01-toolset-ssd.md#4-the-scope) |
| **Builds** | the scope's parser and its statement fragments, with `any`, designations, a clause read `within: document` and the `dated` and `kind` clauses; `POST /entities:search`, `POST /nodes:search`, `POST /chunks:facet` with the `own` order and an entity's `status`, `POST /chunks:read`, on from a chunk and around one; a document's date and kind in results, `order: date`, and the corpus's document facts on `GET /status/documents`; `scope` and `reach` in `POST /search`; ingestion's lexical function; the proxy's route for `entities`; the contract file first |
| **Gate** | criteria 1 to 5 and 7 to 11 of [Toolset §10](01-toolset-ssd.md#10-testing-and-acceptance), the unchanged retrieval gate among them; latency of each facet dimension against scope size on the reference corpus. Criterion 6, the flows carried out by hand, is A5's: the flows call `describe`, which is A2's, and `notes`, which is A5's |
| **Tells us** | whether facets by entity over a whole corpus fit the statement timeout; the time of a scoped lexical ranking for a common word (TQ-2); how many of the name layer's links are the entity (TQ-1); whether a question lands on the topics that hold its answer (TQ-6), once the planted corpus exists |
| **Needs decided** | AG-2, AG-3, AG-11, AG-14 |
| **Also gives the page** | a name search over entities; "what else is here" for any selection; a document's part inside a node; a selection's documents by date |

### A4. Tool calling in the gateway

| | |
|---|---|
| **Specification** | [Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools) |
| **Builds** | `tools`, `tool_choice`, `tool_calls`, `tool` messages and `replay` in the chat contract; the provider adapter's mapping; a chat route's `context_tokens`, listed with the routes; the stub's scripted tool calls; the contract file first. [Existing] The gateway's one chat adapter is of the `anthropic` type: when the agent's model is served by an OpenAI-compatible server, a chat adapter of that type with the same mapping is part of this increment |
| **Gate** | the gateway's contract tests with the stub; one recorded exchange of two tool rounds with the provider, replayed unchanged, accepted |
| **Tells us** | whether the provider accepts the replayed turn as the adapter stores it, with thinking on |
| **Needs decided** | AG-7; the backend type of the agent's model, which says whether the second adapter is built (AG-9, AG-12) |
| **When** | beside A1 to A3, as soon as AG-7 is accepted. It needs no scope, facet or description, and nothing but A5 calls it |

### A5. Agent service

| | |
|---|---|
| **Specification** | [Runtime](04-agent-runtime-ssd.md), [Memory](03-working-memory-ssd.md), [Toolset §5](01-toolset-ssd.md#5-the-tools) |
| **Builds** | the service as a deployable and a container of its own, its schema and role; the tool catalogue as a module apart from the loop (AG-16); the loop as a graph of the LangGraph library ([Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library)), budgets, the ledger and the citation check; a turn's trace, with text cut to sizes, where a collector is deployed ([Runtime §11.2](04-agent-runtime-ssd.md#112-a-turns-trace-and-mlflow)); a note included in an answer, its body stored with the answer; the profile's fit to the route's window, the bound on a step, the hand-off and the budget's end through the notes; the `notes` tool and the workspace; the API and its stream; the page's question panel with steps, answer, citations and workspace; the planted corpus and its questions |
| **Gate** | the acceptance criteria of [Runtime §10](04-agent-runtime-ssd.md#10-testing-and-acceptance) and [Memory §11](03-working-memory-ssd.md#11-testing-and-acceptance); criterion 6 of [Toolset §10](01-toolset-ssd.md#10-testing-and-acceptance); the gate of [Flows §7.4](05-reference-flows.md#74-the-gate), whose margins, floor and counts (FQ-1) are numbers in the increment's plan before the first run with a provider |
| **Tells us** | AG-9: steps, tokens and quality per model; whether one loop carries a sweep (AG-8); the tools and the system text in tokens, and the steps between hand-offs at each window size (RQ-6); steps and tokens per row of a list, and whether one budget serves short and long questions (RQ-7) |
| **Needs decided** | AG-1, AG-6, AG-8, AG-13, AG-15, AG-16; AG-9 is decided by its result |
| **Gates inside** | three, each passed before the next part is begun, so that a broken loop is found in its first week and not at the end. (1) The loop against the stub with two tools (`search`, `read`), which is the focused flow: the unit and failure rows of Runtime §10, its criterion 6: on each starting profile a scripted model that asks for the most never sends a request past the window; and its criterion 7: a turn opens no connection but to the database, navigation and the gateway. (2) `notes`, the ledger, the citation check and the other tools: the criteria of Memory §11 and criterion 6 of Toolset §10. (3) The page, the planted corpus with its questions and margins, then the runs with a provider: the gate of Flows §7.4 |

### A6. Later

Each is opened by evidence from A5, not by this plan:

| Item | Opened by |
|---|---|
| Workers per domain | a sweep that runs out of budget on a real corpus (AG-8) |
| A stored state of a running turn | a turn that must wait for its reader, or turns long enough that losing one matters (RQ-8 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions)) |
| A library of verified notes | analysts verifying notes and asking for them in the next session (AG-10) |
| Streaming the final text | a reader's wait for the answer after the steps end (RQ-3) |
| A server of the Model Context Protocol over the tool catalogue | an outside agent that is to work with the graph (AG-16); TQ-12 of the [Toolset](01-toolset-ssd.md#12-open-questions) is decided then |
| A support check of each citation | a support rate below what the owner accepts (RQ-5) |
| Entity merging | split entities found to break the profile flow (OQ-2); it belongs to the `entity` service and Stage 5 |
| The agent's trace on the map | section 7, B-1 |
| A session bounded by a selection on the map | section 7, B-2 |

---

## 4. Decisions before work

| Before | Decision | Whose |
|---|---|---|
| A1 | AG-5: the passport stores an entity profile | the owner: accepted, 2026-12-23 |
| A1 | `repassport` built in this increment: it is model-free and lets A1 and A2 be measured on the corpora that exist | the owner: accepted, 2026-12-23 |
| A2 | AG-4: descriptions of version 3, replacing version 2 as the default. Within it: one call per node against the pyramid (NQ-10), the corpus's language, and what is pre-warmed | the owner: accepted as the basis of the build, 2026-12-23. The repository ships an English profile and the gate's corpus is bound to a Ukrainian one. After A2's gate version 3 is the default of new corpora: the owner, 2026-12-24 |
| A3 | AG-2, AG-3, AG-11: the scope and the tools as navigation operations; no SQL tool | the owner |
| A4 | AG-7: tool calling in the gateway's contract | the owner |
| A4, A5 | AG-12: the window of the agent's model. A profile per window size is specified; 64,000 tokens is the smallest with room to spare and 32,000 the floor. The model's backend type decides whether A4 builds a second chat adapter | the owner |
| A5 | AG-1: question answering by an agent is in scope (closes O-6); AG-6; AG-8 | the owner |
| binding an `agent` profile to a corpus | AG-9, and the gate of [Flows §7.4](05-reference-flows.md#74-the-gate) | the owner, on the measurements |
| A3 | AG-14: a document's `date` and `kind`, read from its metadata by the scope and shown in results | the owner |
| A5 | AG-13: a list is answered by the same loop, from a table note that the answer includes | the owner |
| A5 | AG-15: the loop runs as a graph of the LangGraph library; the first version takes the graph, its state and its stream only | the owner: stated as the direction on 2026-12-24, if the design fits the library |
| A5 | AG-16: the graph tools kept as one catalogue apart from the loop, so that a server for outside agents can be added later without a copy | the owner: stated as the direction on 2026-12-24 |
| the third gate inside A5 | RQ-9 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions): the back end of traces, MLflow as the candidate, and whether a corpus's text may be held in its traces | the owner |
| loading a corpus that will be asked for lists and comparisons | its entity types, chosen from the kinds its questions list ([03 §3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile), PL-134); what its loader writes as a document's `date` and `kind`, and what it turns a source of rows into ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), A4 and A5) | the owner |

A1 to A3 are worth building whatever is decided on AG-1: they are the description function and the read operations of
the map.

---

## 5. What each increment changes in `docs/ssd`

A name enters [document 10](../ssd/infrastructure/10-contracts-and-data-models.md) and the contract files in the pull
request that builds it. This folder stays the record of the design; `docs/ssd` states what is built.

| Increment | Documents | Contract files |
|---|---|---|
| A1 | [06](../ssd/services/06-description-reconciliation-ssd.md) §3.1, §5, §7.2, §7.3; [07](../ssd/services/07-navigation-ssd.md) §6.1 (the map's nodes); [10](../ssd/infrastructure/10-contracts-and-data-models.md) §8 (`passports_v1`); with `repassport`, [09](../ssd/infrastructure/09-orchestration-messaging-ssd.md) §6 and §8 and 06 §7.2, §7.3 | `description.openapi.yaml` (its `Passport` schema, which navigation forwards), `navigation.openapi.yaml`. The coordinator's contract names the `repassport` kind already [Existing] |
| A2 | 06 §3.2, §5, §6.1, §7.4, §7.5, §12; 07 §6.1 and the page's panels; 10 §8 (`summaries_v1`; `documents_v1` and `supergraph_edges_v1` gain the consumer `description`); a report beside the earlier ones | `description.openapi.yaml`, `navigation.openapi.yaml`; the routes files are read, not changed: their `summary` route allows 4,096 output tokens |
| A3 | 07 §3, §6.1, §7 (the scope, five operations, scoped search), §10; [02](../ssd/services/02-ingestion-ssd.md) §5 and §6.4 and 10 §8 (the two metadata keys; one lexical function; `growth_runs_v1` gains the consumer `navigation`); [11](../ssd/infrastructure/11-deployment-operations-ssd.md) §6 (the proxy's route) | `navigation.openapi.yaml` |
| A4 | [08](../ssd/services/08-llm-gateway-ssd.md) §3, §6, §10 | `llm-gateway.openapi.yaml`; the routes files |
| A5 | a new service specification from [Runtime](04-agent-runtime-ssd.md) and [Memory](03-working-memory-ssd.md); 10 §1 (the service id), §3 (the profile kind), §8 (consumers of the profile contracts); 11 (the deployable, its role, the proxy's route; its §6 too, if RQ-9 allows a corpus's text in traces); [01](../ssd/01-target-architecture.md) (the service list; O-6 closed); the [traceability matrix](../ssd/traceability-matrix.md); a decision record for AG-1 in [`adr`](../ssd/adr/README.md); [12](../ssd/12-implementation-roadmap.md) | `agent.openapi.yaml` (new) |

Every schema change is a new migration; none edits an earlier one.

---

## 6. Risks to the plan

| Risk | Sign | Response |
|---|---|---|
| Entity types do not separate domains: every domain holds every type alike. | A1's profiles are flat across the top level. | The sweep flow starts from descriptions and search instead; the profile still serves the panel. Known after A1, before anything is built on it. |
| An existing corpus has no entity profile after A1. | The coordinator refuses the change of its passport profile. | `repassport`, built in A1. Until it has run, the corpus's map shows no `entity_counts` and a sweep by type starts from `facet` by label. |
| The cards of different domains lead with the same names. | A1's cards on a real corpus. | The names are ranked by how much of each lies in the node, measured to put a domain's own names first ([Descriptions §4.3](02-node-descriptions-ssd.md#43-the-profile)). If cards still look alike, a type's leading names leave out the entities spread over most domains. |
| A text written from the parts' passports reads worse than one written from their descriptions. | The sample's questions on what joins the parts and on what the sources leave out, under the two values of `context.missing_parts`. | `generate` for the pre-warmed levels: more calls in advance, none added at reading (NQ-10). |
| Descriptions built from descriptions lose the text. | The sample's support question fails at the domain level. | A domain's context already names the documents under its parts by title ([Descriptions §5.3](02-node-descriptions-ssd.md#53-a-communitys-context)); the response is to give it their extracts beside the community descriptions, which costs input tokens, not calls. |
| A facet over a whole corpus passes the statement timeout. | A3's latency measurements. | Counts per community and label stored with the passports ([Toolset §9](01-toolset-ssd.md#9-non-functional-requirements)). |
| The provider refuses the replayed turn. | A4's recorded exchange. | The adapter keeps the turn's blocks byte for byte; if a provider cannot be replayed through the contract, AG-7 is reopened before A5 starts. |
| The agent does not beat plain search. | The gate of [Flows §7.4](05-reference-flows.md#74-the-gate). | No `agent` profile is bound. A1 to A3 stand on their own; the cost of A4 and A5 is what was risked. |
| The capable model is too costly per question. | A5's cost per flow. | A smaller model on the route; shorter budgets; the focused flow routed to search and one call. |
| The agent's model has a small window, and its turns are spent on hand-offs. | A5's hand-offs per answer and steps between them. | A profile sized for the window ([Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window)); fewer tools in the profile, which shortens the prefix; a higher `budget.steps`. Below about 32,000 tokens no profile fits. |
| A model with such a window does not drive nine tools. | The first gate inside A5: wrong tools, arguments that fail their schema, notes not written. | Another model on the route: this is AG-9's measurement. The window rules make a turn fit; they do not make a model able. |
| A corpus's entity types do not cover what its questions list. | The corpus's facts on the card: a kind asked for has no type. | The types are chosen before the corpus is loaded ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), A5): another set is another extraction. A kind left without a type is listed by reading (L16 of [Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)). |
| Sources that are rows outweigh the prose. | Domains whose terms are a table's values; names marked with no sentence around them. | The loader's decision, outside this set: what such a source is turned into before it is chunked (A4). The agent's side is `kind`, which keeps such documents in a scope or out of it. |
| The documents carry no date. | The corpus's facts: few or no dated documents. | A question of time is answered from what the text says of its own time, and says so (L6). |
| Split names distort a list, and the counts made over it. | On the planted corpus, the rows an answer gives for one planted organization; on a real corpus, the merges a list needed. | OQ-2: a resolution profile that drops a name's legal form and keys a registry number ([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)); it belongs to the `entity` service. |
| The graph library changes under the loop, or one of the packages it brings has a fault. | An update of the pin breaks the unit tests of Runtime §10; an advisory against a package the service does not call. | The pin moves on purpose, and the first gate inside A5 runs those tests on the services' Python before anything is built on the graph. The nodes are functions of this service and the graph is a page: the loop of Runtime §7.2 can be run by hand again with no change to a node ([Runtime §11.1](04-agent-runtime-ssd.md#111-the-loops-runtime-library)). The pin and the advisories cover MLflow's tracing package in the same way, if RQ-9 takes it. |

---

## 7. Backlog: ideas to think through

Not planned, and nothing in A1 to A5 depends on either. Each is written down so that it can be weighed later: what
it is, what the design already holds for it, what it would add, and what is undecided. Both are YAGNI until analysts
who use the page and the agent ask for them. Together they are one loop: the analyst sees on the map where the agent
works, and tells it where to work.

### B-1. The agent's trace on the map

| | |
|---|---|
| **The idea** | While a turn runs, the map shows where the agent is working: the nodes a step asks about, the nodes its results fall in, down to the chunks it read. After the turn the trace stays as the answer's footprint: where its sources lie, where it looked and found nothing, where it did not go |
| **Already in the design** | The stream's `step` event carries each call's input as the call starts, so the nodes and entities a scope names reach the page live ([Runtime §6.1](04-agent-runtime-ssd.md#61-http-agent-api-behind-the-edge-proxy)). The ledger stores every reference a result returned, `seen` or `read` ([Runtime §5](04-agent-runtime-ssd.md#5-data-model-and-persistence)). `plan.md` holds a sweep's three lists. `facet` over a list of chunks, `by: community` or `by: concept`, places any set of chunks on the map ([Toolset §5.5](01-toolset-ssd.md#55-facet)): placing a step's chunks needs no new operation |
| **It would add** | A step's returned references on the stream and on a stored turn: identifiers and counts, no text. The page's layer: what is lit, and in a node's panel the chunks read in it |
| **To think through** | (1) Asked about, returned and read are three things: one mark or three. A scope of the whole corpus asks about every node and should light none. (2) A chunk activates up to three topics: all lit, or by weight. (3) The map shows one level at a time; a step's chunks are placed at the level shown, which is one `facet` call a step, made by the page or by the agent. (4) Time: parallel calls arrive together; what stays lit and for how long; the step against the turn so far. (5) What the analyst does with it. Watching needs only the trace. Stopping a turn and sending it elsewhere needs a way to steer a running turn, and today a turn can only be cancelled |
| **The least first form** | After an answer, the page places its cited chunks on the map with one `facet` call and colours the plan's three lists: no change to the agent. Next, the nodes named in a step's input are lit as the step starts: the stream already carries them |
| **Planned when** | Analysts ask where an answer came from beyond the lists it gives ([Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)), or B-2 is built |

### B-2. A session bounded by a selection on the map

| | |
|---|---|
| **The idea** | The analyst selects domains, communities or topics on the map and opens a session inside the selection. The agent sees, counts, reads and cites only what belongs to it |
| **Already in the design** | A selection is one clause of the scope, `{"in": [...]}`, and a scope is a conjunction: adding the clause to every call is the intersection ([Toolset §4](01-toolset-ssd.md#4-the-scope)). `find_entities` with a scope counts inside it and leaves out an entity with nothing there. A reference to a node that merged or split resolves. The ledger of such a session holds only chunks of the selection, so no citation can lie outside it |
| **It would add** | `bounds` on a session: a clause, fixed when the session opens. The loop adds it to every scope: enforced by the service, not asked of the model. The opening's card is the selection, not the top level. `map`, `describe`, `find_nodes` and `neighbors` take a node and no scope, and each is kept to nodes of the selection. The page opens a session from a selection |
| **To think through** | (1) Focus or permission. As focus it is the analyst's own choice, and saying that something leads out of the selection is useful. As permission, for a reader who may see some domains only, it must be enforced in navigation for every client, with roles finer than a corpus ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), C4): another change, and a larger one. The idea as stated is focus. (2) What leads out: a neighbour or a bridge outside the selection is named without its text, or hidden. Named serves the analyst: the answer may go on in those parts. (3) A node selected in part: one community of a domain is selected, and the domain's description speaks of all of it. (4) A chunk belongs to up to three topics and is inside when one of them is selected, so text about a neighbouring topic comes in with it. (5) A selection by entity, everything that mentions one name: the same mechanism with a `mentions` clause. (6) A change of the selection inside a session: notes written under wider bounds would be read under narrower ones. Fixed for a session is the simple rule, and a new selection is a new session. (7) The bounds take one of a scope's eight clauses and hold at most 200 references: many topics are given by their communities |
| **The least first form** | Nothing to build: the page writes the selected nodes' references into the question, and the model scopes its calls to them. Not enforced; enough to learn whether analysts work this way |
| **Planned when** | After A5, when analysts use the page and the agent together and ask for it. Small to medium: most of it is the grammar |
