# 06. Roadmap

| | |
|---|---|
| **Status** | A1 and A2 built, 2026-12-24; A3 and A4 built, 2026-12-25, with one rule of A4's gate failed as written; A5 built, its gate held on both models, 2026-12-26; the follow-up to A5 built, its gate held on an open model of modest size, 2026-12-27; A5G built, read on the configured model and on that one, 2026-12-29; A5H built and read on both, 2026-12-29; O1 built, its live walk held, 2026-12-29; N1 read on both models, 2026-12-30, its sentence windows not merged; N2 done, 2026-12-31, with no gain in the answers shown; N3 done, 2026-12-31, with no gain in the answers shown and its card of a listed node not merged; N4 done, 2027-01-02, with fewer calls of the model for a question of one fact, no model behind in quality and the overviews of one weaker; A6 Proposed |
| **Scope** | The increments that build the node descriptions, the tools and the agent; their gates, order and dependencies; what each changes in `docs/ssd` |
| **Depends on** | the decisions of [Overview §10](00-agent-overview.md#10-decision-register) |

Evidence tags as in the [Overview](00-agent-overview.md). An untagged statement is of the
built system, but for increment A6 and the backlog (section 7), which are [Proposed].

---

## 1. Principles of the order

1. **Each increment but one is useful without the next.** The entity profile and the descriptions improve the map on
   their own. The read tools are operations any reader may call before any agent exists. The exception is A4: tool
   calling in the gateway has no caller but the agent, and is built only for A5.
2. **The cheapest evidence first.** The entity profile needs no model and shows at once whether entity types tell
   domains apart on a real corpus, which the sweep flow rests on.
3. **A gate per increment**, stated before it starts, as the specification's stages have
   ([12](../ssd/12-implementation-roadmap.md)).
4. **The increments wait for no stage.** [Existing] Their one tie to Stage 5 was the `repassport` campaign, which
   A1 built. What is left of Stage 5 (scale) and Stage 10 (hardening) is needed by none of them; where the stages
   stand is in [12 §2](../ssd/12-implementation-roadmap.md#2-stages-at-a-glance).

---

## 2. Increments at a glance

| # | Increment | Services | Needs a model | Depends on | State or size |
|---|---|---|---|---|---|
| A1 | Entity profile in the passport | `description`, `navigation`, the page; `coordinator` with `repassport` | no | — | **built**; gate held 2026-12-23 |
| A2 | Descriptions, version 3 | `description`, the page | the `summary` route | A1 | **built**; gate held 2026-12-24 |
| A3 | Scope and read tools | `navigation`, `ingestion`'s lexical function | no | — (A1's `entity_counts` are on the map) | **built**; gate of 2026-12-25: eight rules of nine, the ninth, the timeout, mended by A5.0 |
| A4 | Tool calling in the gateway | `llm-gateway` | the stub; then a provider | — | **built**; gate closed 2026-12-25 by the owner, one rule of seven having failed as written |
| A5.0 | Stored degrees of an entity | `graph`, `navigation` | no | A3 | **built** 2026-12-25 |
| A5 | Agent service | `agent`, the page | the `agent` route | A2, A3, A4, A5.0 | **built**; gate of 2026-12-26: it holds on both models |
| A5 follow-up | Newest value first, previews around the match | `navigation`, `agent` | the `agent` route | A5 | **built**; gate of 2026-12-27: it holds on an open model of 26 billion parameters. Of the two models of A5 `claude-haiku-5-5` was asked in A5G, `claude-sonnet-5-5` is not yet |
| A5G | The agent's plan, the map, and what is stored as an answer | `agent`, the page, the evals | the `agent` route | A5 follow-up | **built**; read on both models 2026-12-29: no written call is stored; neither form of a plan is built |
| A5H | A clean base, version 2 of the agent's questions, and the map in the loop | `agent`, the evals | the `agent` route | A5G | **built**, 2026-12-29; the map in the loop not asked |
| O1 | Traces in MLflow | `agent`, `description`, the stack | no; its live walk the `agent` and `summary` routes | A2, A5 | **built**, 2026-12-29; its live walk held |
| N1 | Narrow subjects: search by sentence windows and the map's locator | the evals | no; its last reading the `agent` route | A5H | **read**, 2026-12-30: the bench built; the windows read on both models and not merged; the locator goes on in epic #535 |
| N2 | Scalable navigation: the map's locator by the passages of a search, a search for several things, the other communities of a search | `navigation`, `agent`, the evals | no; its last reading the `agent` route | N1 | **done**, 2026-12-31: N2.1 and N2.2 built, N2.3 builds nothing; on both models no gain in the answers is shown |
| N3 | Graph exploration on the fly: a node's card in `find_nodes`, the topic of a passage, `describe` on a node that has no description, and fewer steps that give nothing | `ingestion`, `navigation`, `agent`, the evals | no; its last reading the `agent` and `summary` routes | N2 | **done**, 2026-12-31: a refused embeddings request is halved, a scope's clause of several forms is read, and the audit of recorded turns takes no rule that ends a look early; a listed node's card and a passage's topic, built on a branch behind a profile's key, were read on both models, where no gain in the answers is shown and a rule of no harm fails on one, and are not merged |
| N4 | Autonomous graph navigation: cards for the nodes that lead a list, for neighbours and on the map, what a turn's searches left unopened, and fewer calls that close a turn | `navigation`, `agent`, the evals | no; its last reading the `agent` and `summary` routes | N3 | **done**, 2027-01-02 |
| A6 | Later | | | A5 | — |

```mermaid
flowchart LR
    A1["A1 entity profile"] --> A2["A2 descriptions v3"]
    A1 --> A3["A3 scope and read tools"]
    A4["A4 gateway tool calling"] --> A5["A5 agent service"]
    A2 --> A5
    A3 --> A5
    A3 --> A50["A5.0 stored degrees"] --> A5
    A5 --> A6["A6 later:<br/>workers, library, outside clients"]
```

What waits are the decisions of section 4.

---

## 3. The increments

### A1. Entity profile in the passport

| | |
|---|---|
| **State** | Built ([plan](../plans/node-descriptions.md), PL-135 to PL-137) |
| **Specified in** | [06](../ssd/services/06-description-reconciliation-ssd.md) §3.1, §5, §7.2 and §7.3; the map's card, [07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy); the `repassport` campaign, [09 §8](../ssd/infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns). The reasons for the design stay in [Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile) |
| **Gate** | Held on 2026-12-23, all eleven rules ([report](../reports/node-descriptions.md#gate-a1-entity-profiles-under-a-repassport)). On a copy of the lifelong demonstration's corpus a `repassport` brought 1,276 nodes to the new profile in 237 s, with no call of a model; every profile equals a count made from the contract views |
| **Told us** | [Measured] Entity types do vary between domains: each type's mentions a chunk run from near nothing in one domain to two or more times the median in another. The entity's label is a usable type: 2.0 % of the entities are mentioned under more than one (OQ-1). A domain's eight leading names share a median of seven with the exact list, a community's six, and 19 of the 63 communities share four or fewer |
| **Left open** | Whether the cards tell the domains apart for a reader: the report asks the owner, and no answer is recorded (NQ-12). The cap of 5,000 entities a concept has cut nothing yet, but the largest concept holds 4,993, so a larger corpus will show figures that are lower bounds |

### A2. Descriptions, version 3

| | |
|---|---|
| **State** | Built (the same plan, PL-138 to PL-146), and the default of new corpora since 2026-12-24 (the owner, PL-145) |
| **Specified in** | [06](../ssd/services/06-description-reconciliation-ssd.md) §3.2, §5, §6.1, §7.4 and §7.5; `lead` on the map and the panel, [07](../ssd/services/07-navigation-ssd.md) §6.1 and §9. The reasons stay in [Descriptions §5–§7](02-node-descriptions-ssd.md#5-the-description) |
| **Gate** | Held on 2026-12-24, all seven rules ([report](../reports/node-descriptions.md#gate-a2-descriptions-of-version-3)): one call for a cold node, about 6 s; none for a second reader; under `generate` 13 calls for a cold domain, about 30 s |
| **Told us** | [Measured] On 29 nodes version 3 answers a reader's five questions better than version 2 on every one, added together, and is less strictly borne out by its sources. Five parts read no better than three, and `diverse` little better than `largest` (NQ-1). Parts written first cost seven times the calls and did not help domains at the gate; since a domain reads their first paragraphs alone they do, and the default is still one call (NQ-10). Two faults found at the gate were corrected after it: a domain reads its parts' first paragraphs (PL-144), and a node whose sources are the whole of it is not asked for what they leave out (PL-146) |
| **Left open** | Most texts still hold a small statement that their source does not bear out, and no check finds it (NQ-4). The support check of an agent's citations (RQ-5) meets the same question |

### A3. Scope and read tools

| | |
|---|---|
| **State** | Built ([plan](../plans/scope-and-tool-calling.md), PL-148 to PL-155). The operations only: the page does not use them yet (the owner, 2026-12-24) |
| **Specified in** | [07](../ssd/services/07-navigation-ssd.md) §6.1 and §7.3 to §7.9; the words of a `text` clause and the two metadata keys, [02](../ssd/services/02-ingestion-ssd.md) §5 and §6.4. The reasons stay in [Toolset §4–§6](01-toolset-ssd.md#4-the-scope) |
| **Gate** | Read on 2026-12-25: eight of nine rules hold, and the timeout does not hold reliably for a facet by entity ([report](../reports/scope-operations.md)). On a copy of the lifelong demonstration's corpus every count, text and lexical ranking read over 263 random scopes equals one made without the service. 48 forms of 91,750 were not met at first; that was corrected and read again. 2 facets by entity of 2,954 were cancelled at the last reading |
| **Told us** | [Measured] A facet by entity over the whole corpus fits the statement timeout: 0.7 s, and 1.7 s under both links. Inside a scope that has a clause, under `name` or both links, it passes the timeout now and then: 4 requests of 440, in each of two passes; by `mention` none of 146. A scoped lexical ranking takes a third longer than an unscoped one, for the commonest word over a wide scope twice as long: 0.38 s (TQ-2). A chunk's own text leads `find_nodes` to a topic of the chunk 169 times of 200 |
| **Left open** | The timeout of the facet by entity, which [A5.0](#a50-stored-degrees-of-an-entity) has mended since. The retrieval gate was not run again, its saved questions being gone; 600 unscoped searches equal to the release before stand in its place. No corpus carries `date` and `kind` yet: the clauses were read on made-up values. TQ-1 waits for a labelled sample, TQ-6 for the planted corpus |
| **What the page could take from it** | a name search over entities; "what else is here" for any selection; a document's part inside a node; a selection's documents by date |

### A4. Tool calling in the gateway

| | |
|---|---|
| **State** | Built (the same plan, PL-160 to PL-163), on the `anthropic` backend and on OpenAI-compatible servers. No route `agent` was shipped with it: its model was AG-9's |
| **Specified in** | [08](../ssd/services/08-llm-gateway-ssd.md) §3.1, §6, §7 and §10. The reasons stay in [Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools) |
| **Gate** | Of 2026-12-25, on the stack's configured model, 201 requests ([report](../reports/scope-and-tool-calling.md)). Every replayed turn was accepted, unchanged, thinking on, and every later request read its history from the cache. **One rule failed as written**: 30 exchanges of 32 ended in a text. The two others asked with `tool_choice: none` in the middle of a loop without telling the model. A rule added for it, written before its requests, held: told, it answered 20 times of 20. The owner closed the gate on 2026-12-25, on the condition that A5 says it with every such request and asks once more for an empty answer ([Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools)) |
| **Told us** | [Measured] A round of a growing history costs what it adds: 96 % of all prompt tokens came from the cache. The model writes the scope's grammar, 48 arguments of 48, and picks the chunks asked for in 45. The provider takes a scope in one strict tool and refuses it in two of four, so A5's catalogue is to send those tools with `strict: false` |
| **Left open** | One small model and histories of 16,500 tokens; a turn of the agent may hold ten times as many. No OpenAI-compatible server was met but the stub |

### A5.0. Stored degrees of an entity

| | |
|---|---|
| **State** | Built (PL-164), decided by the owner on 2026-12-25 as a package of its own before A5's tools rely on it |
| **Why** | A facet by entity counted each entity's own chunks at every request, and under `name` or both links it passed the timeout now and then ([A3](#a3-scope-and-read-tools)). The agent asks up to eight such calls in one step, and its flows ask with both links |
| **Specified in** | [04 §5, §7.3](../ssd/services/04-graph-ssd.md#5-data-model-and-persistence), the entity's chunks by either link beside the two degrees it had, kept batch by batch; [07 §7.6](../ssd/services/07-navigation-ssd.md#76-the-facet), `of_item`'s divisor read by the primary key |
| **Told us** | [Measured] On the corpus of A3's gate none of the 440 requests by entity is refused in two passes, where 4 were in each of two, and the slowest takes 1.75 s. Of the 48 heaviest, eight at once, none is refused, where 10 were; under both links over every chunk, eight at once, the slowest takes 2.98 s ([report](../reports/scope-operations.md#after-the-gate-an-entitys-chunks-are-stored)). One reading of a request took up to three times longer than another though each did the same work: its time is the processor's, on a host shared with other programs |
| **Left open** | A facet by entity type under both links over a scope of every chunk takes up to 4.3 s of the five, eight at once: it divides by nothing, so this package does not touch it. No aggregates per community: the measurements do not ask for them |

### A5. Agent service

| | |
|---|---|
| **State** | Built ([its plan](../plans/agent-service.md), PL-165 to PL-178), accepted by the owner on 2026-12-25 |
| **Specified in** | [13](../ssd/services/13-agent-ssd.md), with [08 §6](../ssd/services/08-llm-gateway-ssd.md#6-interfaces-and-contracts) for the streamed turn; the reasons in [Runtime](04-agent-runtime-ssd.md), [Memory](03-working-memory-ssd.md), [Toolset §5](01-toolset-ssd.md#5-the-tools) |
| **Built** | the service as a deployable and a container of its own, its schema and role; the tool catalogue as a module apart from the loop (AG-16); the loop as a graph of the LangGraph library ([Loop §1](07-loop-library.md#1-the-loops-runtime-library)), budgets, the ledger and the citation check; a note included in an answer, its body stored with the answer; the profile's fit to the route's window, the bound on a step, the hand-off and the budget's end through the notes; the `notes` tool and the workspace; the API and its stream, whole turns first and then text as it is written; the page's chat, a tab beside a node's details: one canvas of the model's lines, the tools it called and the answer, with its citations and the workspace; the planted corpora and their questions. No trace: the owner left RQ-9 open for this increment |
| **Gate** | the acceptance criteria of [Runtime §10](04-agent-runtime-ssd.md#10-testing-and-acceptance) and [Memory §11](03-working-memory-ssd.md#11-testing-and-acceptance); criterion 6 of [Toolset §10](01-toolset-ssd.md#10-testing-and-acceptance); the gate of [Flows §7.4](05-reference-flows.md#74-the-gate), whose margins, floor and counts (FQ-1) were numbers in the increment's plan before the first run with a provider. All three were read on 2026-12-25 and 26, and hold ([report](../reports/agent-service.md)) |
| **Told us** | [Measured] On the thirty questions of sweeps, profiles and rosters over a synthetic corpus, each asked once, the agent states 0.233 more of what was planted than the better of two baselines on `claude-haiku-5-5` and 0.257 more on `claude-sonnet-5-5`. It cites nothing whose text it was not given, though that may be the 200 characters of a listing, and costs 0.009 and 0.065 US dollars an answer. It is won on sweeps and profiles. On lists of one kind the first model is a little ahead and the second a little behind, and on focused questions one answer of ten is gained. Most of what is missed was never shown to the model, or shown by a snippet that leaves out the words that matter (TQ-11) ([report](../reports/agent-service.md#results-on-test-2026-12-26)). A model writes its sources in more forms than the design foresaw, so the check takes them for what they are (PL-178) |
| **Decided** | AG-1, AG-6, AG-8, AG-12, AG-13, AG-15 and AG-16 on 2026-12-25; AG-9 on 2026-12-26: `claude-haiku-5-5`, and focused questions stay with the agent |
| **Gates inside** | three, each passed before the next part is begun, so that a broken loop is found in its first week and not at the end. (1) The loop against the stub with two tools (`search`, `read`), which is the focused flow: the unit and failure rows of Runtime §10, its criterion 6: on each starting profile a scripted model that asks for the most never sends a request past the window; and its criterion 7: a turn opens no connection but to the database, navigation and the gateway. (2) `notes`, the ledger, the citation check and the other tools: the criteria of Memory §11 and criterion 6 of Toolset §10. (3) The page, the planted corpus with its questions and margins, then the runs with a provider: the gate of Flows §7.4 |

### A5 follow-up. Newest value first, previews around the match

| | |
|---|---|
| **Specified in** | [13](../ssd/services/13-agent-ssd.md), with [07 §7.3](../ssd/services/07-navigation-ssd.md#73-search) for the previews ([plan](../plans/agent-followup.md)) |
| **Built** | a preview cut around what a passage was found by, Ukrainian words by lemma or a shared beginning; version 2 of the instruction; tools and a loop that a model of modest size can use, as the owner asked on 2026-12-26: calls taken by their meaning, advice at a result's end, a turn that opens with the twenty nearest passages, an answer written in a context of its own; corpora whose Ukrainian names change by case |
| **Why** | Two weaknesses that A5's gate showed. Of two values with different dates the agent reports a disagreement and never opens with the newest. A passage whose match stands after its first 200 characters is passed by: 67 of the 182 items missed on the configured model (TQ-11) |
| **Gate** | five rules, whole numbers, read on a new corpus whose names change by case, with thresholds of their own for Ukrainian. Read on 2026-12-27 on an open model of 26 billion parameters with the largest profile, three passes of each build; all five hold, one of them, which asks for a person's reading, as the agent that ran the gate read it ([report](../reports/agent-service.md#results-2026-12-27)) |
| **Told us** | [Measured] The newest value opens 7 of 8 answers, where none did. On that model A5's build stated 0.236 less than the better baseline, and this one states 0.205 more, so what A5's gate said holds for its own two models. The gain is in sweeps, profiles and chains, and small in rosters; focused questions and comparisons are answered as well by plain retrieval. A scope that was read to its end looked to the model like an empty one, and the loop counted a draft's sources wrongly: both are mended after the gate and outside its rules. Open, and listed under A6: a list that is not whole does not say so; `claude-sonnet-5-5` is not asked; long research is not read. Three answers of 228 were a plan and no answer, each after such a reading; Ukrainian stays behind, in looking and in writing. What `describe` adds on a corpus with written descriptions was not read |

### A5G. The agent's plan, the map, and what is stored as an answer

| | |
|---|---|
| **State** | **Built**, 2026-12-28 to 2026-12-29 ([plan](../plans/agent-plan-and-answers.md)), issues #462 and #477. The study is read, and neither the record nor the places is built |
| **Why** | [Measured] Of 3,645 stored answers of the recorded runs six are a tool call written as text, all on the open model. Neither model keeps `plan.md`: it was written in 1 % of the long turns of one and in 14 % of the other's. `describe` is 1 % of the calls at most, and nothing that the loop says leads to the map |
| **Builds** | a rule by which a call written as text is no answer; the evals checked, extended and read on both models; a page that shows no empty plan. A record of a long turn in the plan (`context.record`) and a plan over the places of a question on the map (`context.places`) were to be built only if a study on both models held |
| **Gate** | read on `claude-haiku-5-5` and on an open model of 26 billion parameters; a rule holds when it holds on each, and no bound lies inside what passes of one build differ by. Of its seven rules the first had something to read, and holds: in 704 turns no written call is stored ([report](../reports/agent-service.md#the-gate-of-stored-answers-three-passes-on-two-models-2026-12-29)) |
| **Told us** | [Measured] on both models ([report](../reports/agent-service.md#what-the-plan-is-for-a-study-on-two-models-2026-12-29)): shown the places of a question, neither changes its first step; a record of what a turn had read is used where it tells the very fact asked next, which it seldom does, and both answer all such questions without it. Of the lists of fifteen each model leaves out members tied over two sentences, and the open one Ukrainian names that no word calls an organization: items are lost within a turn, not between turns |

### A5H. A clean base, version 2 of the agent's questions, and the map in the loop

| | |
|---|---|
| **State** | **Built**, 2026-12-29 ([plan](../plans/agent-map-and-cases.md)), epic #496. A5H.1, the clean base, is built and its gate read ([report](../reports/agent-map-and-cases.md#a-clean-base-a5h1-issue-498)). A5H.2, the map of a real corpus, is read ([report](../reports/agent-map-and-cases.md#the-map-of-a-real-corpus-a5h2-issue-499)): the map has places. A5H.3, version 2 of the questions, is frozen and read once on both models: Haiku holds the first gate's five rules, and the open model misses the first by its support, 0.899 where 0.935 is asked ([report](../reports/agent-map-and-cases.md#agent-cases-version-2-a5h3-issue-489)). A5H.4, the places of a question shown to a model, is not asked, by the owner's decision: no way that the tools have finds a subject that is a small part of its topic |
| **Why** | [Measured] in A5G: the plan that stands empty in every opening was kept in 3 long turns of 189; the open model writes `AND` and brackets that `search` does not read, and takes the line that sends a draft on for a refusal; and on version 1 of the agent's questions the map could not be judged, since a subject of no name has no place on it |
| **Builds** | version 3 of the system text, without the plan; a search that reads `AND`, brackets and a phrase in quotes; two lines of the loop said otherwise; a second version of the suite, in which a subject lies on the map as it does on a real corpus (#489). The places of a question (`context.places`) only if they are shown to help |
| **Gate** | the clean base against the three passes of each model that A5G left; the map of a real corpus read without a model; the places shown against not shown, on version 2 and on that corpus: not asked, by the owner's decision |
| **Told us** | What a turn reads it mostly states, and what it does not read is mostly said in other words: of the sentences that tell of a subject the two models state 75 and 61 of the 89 that share a word with the question, and 6 and 9 of the 223 that share none. Profiles are whole or nearly so, chains 0.82 and 0.76. The map holds a subject at nearly three times chance, on a real corpus and on version 2, and neither way that the agent has of ranking places holds the rule for a subject that is a small part of its topic. Asked for a list over a real corpus, one model says that it is not whole and the other never does. One pass of the 86 costs 1.0 and 1.6 USD |

### O1. Traces in MLflow

| | |
|---|---|
| **State** | Built 2026-12-29 ([plan](../plans/traces-in-mlflow.md), [report](../reports/traces-in-mlflow.md)), epic #505 |
| **Why** | A turn or a written description can be followed only by log lines, stored rows and a debug switch that writes files for named corpora. The loop rebuilds its context between steps, and nobody can open one turn and see what the model was given |
| **Builds** | an MLflow server that comes up with a chat provider, and two projects in it: a turn as one trace, with the steps of the graph, the model calls and the tool calls; a written description as one trace, with its model calls. It decides RQ-9 |
| **Gate** | a live walk: from MLflow's page alone one turn is told step by step; as many descriptions are traced as are written; with MLflow stopped in the middle of a turn the turn answers |

### N1. Narrow subjects

| | |
|---|---|
| **State** | Read on both models, 2026-12-30 ([plan](../plans/narrow-subjects.md), [report](../reports/narrow-subjects.md)), epic #520. By the owner's decision of that day the store of sentence windows and the search over it are **not merged**: their branches are kept as the record of the report. No arm of the locator held its rules; `find_nodes` by the communities that hold the most of the best 50 passages of today's `hybrid` search goes on in epic #535 (#514) |
| **Why** | [Measured] in A5H: the agent states nearly all that its tools return, and the tools return too little of a subject that has no name. `search` compares a question with one vector of a whole passage, `find_nodes` with a topic's centre: a narrow meaning is averaged away in both |
| **Builds** | a bench that reads a way of search and a locator without a model, with the cutter of sentence windows and the gateway's client that halves a refused request, which it alone calls, and a reading of two passes of the agent held together question by question. On branches only, not merged: a passage's sentence windows and their vectors, for a corpus that binds them, and one pool of candidates, from one vector of the question, that `search` ranks (#515). Neither the system text nor a tool's description changed |
| **Gate** | without a model, on version 2 of the agent's questions and on the lifelong corpus, by rules fixed before the first number; then one pass of both models against the passes of A5H.3. [Measured] with windows the 16 sweeps that name nothing gained 0.17 and 0.16 of recall on the two models, and profiles, lists and chains held; over the lifelong corpus no gain is shown |

### N2. Scalable navigation

| | |
|---|---|
| **State** | Done, 2026-12-31; read on 2026-12-30 ([plan](../plans/scalable-navigation.md), [report](../reports/scalable-navigation.md)), epic #535. N2.1 is built and read without a model: `find_nodes` goes by the first 50 passages of a search (#514). So is N2.2: the things of a `search` go to navigation in four requests at once, each answered with one pass over the vectors (#534). N2.3 was read the same day and builds nothing: a note of the communities that hold what a search found below the passages shown leads to less than a longer list of the same ranking, and comes on 11 to 16 of 16 questions of one fact (#536). N2.4 read both models (#537): no gain in the answers is shown, and in the small window Haiku is behind the earlier build, 0.096 in one pass and 0.028 over two. The owner took N2.1 as built, reading that loss as the difference between passes ([decisions](../reports/scalable-navigation.md#the-owners-decisions)) |
| **Why** | N1's store of sentence windows was not merged: it is a standing price for a graph that grows without end, and its gain was shown on a made-up corpus. Two of N1's findings need no further vector: the nodes that hold the best passages of today's search lead to a narrow subject where the topics' centres do not, and the agent's `search` asks its things one after another, 15 seconds for 12 |
| **Builds** | `find_nodes` by the first 50 passages of the `hybrid` ranking, a passage once a node, in place of the cosine to the topics' centres, with no new store; then a search for several things in one request, and one paid reading. A note in a search's result of the communities that hold what it found beyond the passages shown was read and is not built. The system text does not change; a tool's description changes only where the tool does |
| **Gate** | each package without a model, by rules fixed before its first number, through the running service; then one pass of both models against the recorded passes of A5H.3, under a cap of 6 USD. [Measured] in N2.1: the first five communities hold 0.83 of a narrow subject's sentences on a made-up corpus where they held 0.13, on the one kept apart, read once, 0.50 where they held 0.21, and on the real corpus 0.61 where they held 0.69; a call takes 1.1 s where it took 0.1, and 3.15 s for 95 in 100 with eight at once, which misses the 1.0 s that was set. [Measured] in N2.2: a `search` for twelve things takes 3.1 s where it took 14.2, and 3.4 s for 95 calls in 100 against the 5.0 s that was set; three wordings of a question find 0.29 of a narrow subject's sentences where one finds 0.28 in as many passages, so the tool's description says nothing new; the exact scan of the vectors passes 1.0 s with eight at once between 30 and 44 thousand passages, and an index is asked for in issue #542. [Measured] in N2.3: the 20 passages of a search, with a search of 20 inside each community that such a note names, hold 0.04 to 0.08 less of a narrow subject's sentences than as many passages of the plain ranking, where 0.05 more was set, and the note comes on 11 to 16 of 16 questions of one fact, where 4 was set. [Measured] in N2.4, for 3.60 USD: `find_nodes` is called in 0 of 32 turns on the made-up corpus, where 4 of 16 were set for the 86 questions to be asked, and in 21 of 36 on the real one, where the answers cite 9.6 and 16.9 documents of the subject, 7.9 and 17.3 before; in the window of 64,000 tokens the recall of the 16 sweeps is 0.360 where it was 0.325 on the open model, and on Haiku 0.368 where it was 0.464 in one pass of each build, p of a loss 0.045, and 0.416 where it was 0.444 over two, p 0.049, so the rule of no harm fails there; the faster search saves a hundredth of a turn at the most |

### N3. Graph exploration on the fly

| | |
|---|---|
| **State** | Done, 2026-12-31 ([plan](../plans/graph-exploration.md), [report](../reports/graph-exploration.md)), epic #546. N3.1 and N3.2 are built: an embeddings request that the provider refuses is halved down to the chunk that it refuses by itself (#538), and a clause of a scope that holds several forms is read as a clause for each (#539). N3.3 read the recorded turns without a model (#547): in `window-64k` 0 to 9 steps in 100 give their context nothing, and ending a look after two of them running would save 1.4 % of the open model's calls where its rule asks for 10 %, so N3.4 builds nothing (#548). N3.5 was built behind the profile key `context.cards`, which `window-64k` alone sets, on the branch of its pull request (#549, #554): a node that `find_nodes` lists comes with its card, and a passage of `search` and `read` with the topic that it lies in. Its three rules were read without a model; the size part of the third fails as the plan drew the topic, a full search having no room, so the topic comes in the room that a result leaves, which holds it. N3.6 read the rest (#550): a node without a description is described on the fly within 20 seconds, 72 of 72; the names and terms of a description lead a search to less of a narrow subject than the plain ranking does, so `describe` gained no hint; and in the paid reading neither model is ahead and neither behind, a turn over the real corpus takes no fewer calls of the model, and the rule of no harm fails on Haiku, so by the plan's table the card and the topic do not go for merging by the reading, and the decision was the owner's, who keeps them on their branch (2026-12-31). The repository has the reader of the passes (`tools/agent/arms.py`) and the report |
| **Why** | [Measured] in N2: on a real corpus the models go to the map by themselves, in 21 of 36 turns, and the tools take 2 % to 8 % of a turn, so its time and cost are in the model's own steps. [Measured] in N3.3: of the 870 nodes that `find_nodes` listed in the recorded turns over that corpus, 804 had no description and were called by three raw terms, and 836 were not touched again |
| **Builds** | an embeddings request that is halved when the provider refuses it, a scope's clause of several forms read as a clause for each, an audit of recorded turns without a model (`steps.py`, `idle.py`), and a reading of a screening and of two builds by their passes (`arms.py`). On a branch only, not merged: a node's card in `find_nodes` from what the map already has, and the topic of a found passage in the room that a result leaves, both behind the profile key `context.cards`, set in `window-64k` alone (#549). No new vector, table or background recount; the system text did not change |
| **Gate** | each package without a model, by rules fixed before its first number; then a screening and two passes of both models in `window-64k`, a build before against one after, under a cap of 12 USD: more of a subject found on one model with the other not behind, or fewer calls of the model with no loss. [Measured] in N3.6, for 8.64 USD, two passes of each build: over the real corpus an answer cites 8.67 documents of the subject where it cited 8.44 on the open model, and 15.78 where 16.22 on Haiku; the recall of the 16 sweeps is 0.340 where it was 0.303, and 0.390 where 0.370, the open model's the nearest to a gain, at p 0.055; over the real corpus the median of the model's calls of a turn is 19.2 where it was 16.2, and 11.2 where 11.0; the questions of one fact keep their recall, for 0.76 and 1.116 times the calls, where 1.1 is allowed. In the screening one turn of Haiku's twelve and none of the open model's took a way into the graph that a list could not give before; over all 18 questions the open model read a card's passages in 4 and 6 of its turns |

### N4. Autonomous graph navigation

| | |
|---|---|
| **State** | Done, 2027-01-02 ([plan](../plans/graph-navigation.md), [report](../reports/graph-navigation.md)), epic #556. N4.1 (#557) is built: the research questions, the count of how a model works with its tools, and a draft's mark that says what the draft cites; no request to a model changes. N4.2 (#558): whole cards for the nodes that lead a list of `find_nodes`, a line for each other, and no more than three topics of a community among the first eight, where there are others. N4.3 (#559): a node's neighbours with the same cards, and the map's nodes by cards before its borders. N4.4 (#560): where on the map the passages of a turn lie, told to a draft that goes back and to the writer of an answer to a wide question, and kept with the answer. N4.5 (#561): a draft that holds and cites half of what was read is the answer, a second writing asks for no reasoning, and the forms of a call written as text that O1's traces told of are known. N4.6 (#562) read the four together: every rule that can stop a merge holds on both models but one, no harm on the open model, which fails by one lost fact of 32 that the owner accepted, so they go for merging |
| **Why** | [Measured] in N3 and for the plan, over the real corpus: in the window of 64,000 tokens the map that opens a turn shows each of its 25 domains as a bare line, since the borders between them take three quarters of its room; a list of 15 nodes or more loses the cards' details of all of them; a neighbour is a label and a weight; nothing tells the model which communities its own searches found and it did not open; and two thirds of the second writings of an answer are cut and asked for again |
| **Builds** | research questions whose answers are held against the parts of the served map, and the telemetry of the tools (N4.1); `find_nodes` with whole cards for the nodes that lead and a line for the rest (N4.2, #558); `neighbors` with cards and a map with cards before borders (N4.3, #559); the state of a turn's coverage of the map (N4.4, #560); an answer that is not written a second time where its draft holds (N4.5, #561). No new tool, vector, table or profile key; the system text does not change |
| **Gate** | each package without a model, by checks fixed in the plan; then one reading of a build before against one after (N4.6, #562) under a cap of 10 USD, where N3's rules of quality and no harm stop a merge on either model, the last in the window of 200,000 tokens too; the research questions and the telemetry are signals, and stop none. [Measured] in N4.6, for 8.08 USD: over the real corpus an answer cites 8.61 documents of the subject where it cited 8.44 on the open model, and 16.78 where 16.22 on Haiku; the recall of the 16 sweeps is 0.32 where it was 0.30, and 0.36 where 0.37, neither a gain nor a loss; a question of one fact takes 5.6 calls of the model where 7.9 and 4.9 where 5.3 in `window-64k`, 3.6 and 3.2 where 4.1 in `window-200k`, 8.4 where 9.4 on the open model in `window-32k`, and keeps its recall but for one fact of 32 on the open model in `window-64k`; over questions of several branches that model confirms 33 of 34 communities where 31, for 16.2 calls where 30.0, and over overviews 4 parts of 46 where 14. `find_nodes` leads on to a text in 16 of 20 of the open model's calls where in 8 of 27, and in 6 of 11 where in 8 of 25 of Haiku's, and is called in fewer turns: 24 of 52 where 32, and 13 of 34 where 27 of 52. Without the entity layer both reach the sources of two questions of several branches as before |
| **Left out** | a signal of words in the ranking of `find_nodes`: [Measured] in four forms, the share of a subject in the first nodes falls or stays, and 1,218 of 1,222 topics have no description to match. It is deferred until topics are described or a hierarchy outgrows the map. And a draft sent back for what it left unopened alone |

### A6. Later

Each is opened by evidence from A5 and its follow-up, not by this plan:

| Item | Opened by |
|---|---|
| Whether the text without the plan makes `claude-haiku-5-5` note down and look too little | [Measured] in A5H.1: under version 3 of the text it writes 43 notes of findings where it wrote 93, makes 13.3 calls in a long turn where it made 15.0, and has a domain described in none of 12 turns about a whole corpus where it was 8; its recall leans down by 0.03, which three passes cannot tell from chance. The builds were not asked in turn ([report](../reports/agent-map-and-cases.md#what-haiku-does-less-of)) |
| **A place for a subject on the map**: `find_nodes`, or a way beside it, that finds the topics and communities of a subject which is a small part of them, and then the places of a question shown to a model (`context.places`, A5G's prototype) | The first half read in N1 without a model: none of 12 ways held the rules of A5H. The best of them, the five communities that hold the most of the best 50 passages of today's `hybrid` search, holds 0.80 of a subject's sentences on a made-up corpus where `find_nodes` holds 0.13, and is not ahead on the real one ([report](../reports/narrow-subjects.md#the-locator)). The owner took it for `find_nodes` for its own sake, and N2.1 built it: served, the five communities hold 0.83 of such a subject's sentences ([report](../reports/scalable-navigation.md#n21-find_nodes-by-the-passages-of-a-search-issue-514)). S0b is still missed. What led to it, [Measured] in A5H: on a real corpus and on version 2 of the questions the best five communities hold a subject 2.8 and 2.9 times as densely as chance, and `find_nodes` does not find them where the subject is 0.09 of its topic (TQ-6). The places of a question are shown to a model only once a way holds the rules of A5H |
| **A search that finds the same said in other words** | Read in N1 and **not merged**: by the vectors of single sentences the search that opens a turn brought 38 of 223 such sentences where it brings 2, and the answers of the two models cited 46 and 45 where they cite 6 and 9, on the made-up corpora; on the real one no gain is shown, and the windows cost 2.7 KB each, their embedding after every load and half a second a search ([report](../reports/narrow-subjects.md#the-decision)). What goes on without a new vector is several wordings of a question in one search, epic #535 (issue #534). What led to it, [Measured] in A5H: of the sentences that tell of a subject in version 2 of the questions the two models state 75 and 61 of the 89 that share a word with the question, and 6 and 9 of the 223 that share none; what the tools returned they state nearly whole ([report](../reports/agent-map-and-cases.md#the-first-reading)). A passage's vector is of its eleven sentences and not of the one (issue #515) |
| `claude-sonnet-5-5` asked by the follow-up's rules, and `claude-haiku-5-5` too with the parts of the loop switched one by one: both with the turn's opening, the second writing and the look at what is left on and off (`context.nearest_chars`, `context.rewrite`, `context.look_on`), and with the hand-off as the loop makes it now: at the lowest effort such a model takes, and with what the context read sent as new text, up to 140,000 tokens under the 200k profile that no cache holds. Of the look, which sent the second one back in 89 of 228 turns, two things are to be read: at what price; and whether the request for the parts brings them, since its 1,000 tokens are shared with the reasoning that such a model cannot leave out | open since the follow-up: the first one's results are of the build before it (AG-9 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions)), and the second was read in A5G with all of the parts on; before the profiles of version 2 are recommended for the first |
| Long research: a turn of several hand-offs answers from what it found before them; it does not end while a scope that it began to read has passages left; and a session of twenty questions can go back to its first | [Measured] on a model of modest size the first two hold in part, and the third does in English. Since the loop writes down what a context read, the answers state 0.40 of what a turn read before its last hand-off under the 64k profile, where they stated none, and 0.60 under the 32k one; what one passage says of another is lost ([report](../reports/agent-service.md#long-research-the-loop-writes-down-what-a-context-read-issue-453)). Since an answer is held against what the turn looked for and has not read, the mean recall of the wide questions is 0.40 where it was 0.23, and passages stay unread at the end of 15 turns of 16: 40 steps end there first ([report](../reports/agent-service.md#long-research-a-turn-looks-on-while-something-is-left-issue-455)). Asked for all that it is told of in one step, a single question takes 0.86 of the calls and two thirds of the price at a mean recall 0.02 lower, and the four wide ones 115 calls a pass where they took 132; that more is found so is not shown ([report](../reports/agent-service.md#long-research-what-is-told-of-is-read-together-issue-458)). A turn with all the room it wants answers with 43 % of the planted items read ([report](../reports/agent-service.md#long-research-a-context-restarted-from-its-notes-and-conversations-of-24-questions-issue-452)). Since a turn is shown the earlier answers whole, as many as fit, a question about them brings back half or more of what they stated in 8 cases of 10, all 5 in English, where it did in 4; under a small window, where one or two fit, it was not read ([report](../reports/agent-service.md#long-research-a-conversation-keeps-its-answers-issue-456)) |
| A list that says that it is not whole | open since the follow-up: 81 of 89 answers to sweeps, profiles and rosters leave planted items out, and none says so. Over the lifelong corpus, in A5H, 16 of 18 answers of `claude-haiku-5-5` say it and none of the open model's ([report](../reports/agent-map-and-cases.md#over-the-lifelong-corpus)) |
| An overview that opens documents, and an answer that cites nothing in a turn that read nothing | [Measured] in N4.6: seven of eight overviews of the open model read no document and confirm 4 parts of 46 by a source, where the build before confirmed 14 ([report](../reports/graph-navigation.md#the-research-questions)). Whether an overview has to cite the sources under a description is the owner's to decide; an answer that cites nothing in a turn that read nothing is issue #569 |
| The block that tells a writer what its turn covered | [Measured] in N4.6: none of twenty answers read by eye names a community, with the block or before it. Taken out or kept with a use for it ([report](../reports/graph-navigation.md#what-is-left)) |
| A turn with tools streamed on an `openai` backend | open since the follow-up: a slow model's reply may outlast the route's read timeout, which cost 2 turns of 76 in its last pass, and a **Stop** waits for its end ([08 §6](../ssd/services/08-llm-gateway-ssd.md#6-interfaces-and-contracts)) |
| Workers per domain | a sweep that runs out of budget on a real corpus (AG-8) |
| A stored state of a running turn | a turn that must wait for its reader, or turns long enough that losing one matters (RQ-8 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions)) |
| A library of verified notes | analysts verifying notes and asking for them in the next session (AG-10) |
| A server of the Model Context Protocol over the tool catalogue | an outside agent that is to work with the graph (AG-16); TQ-12 of the [Toolset](01-toolset-ssd.md#12-open-questions) is decided then |
| A support check of each citation | a support rate below what the owner accepts (RQ-5) |
| Entity merging | split entities found to break the profile flow (OQ-2); it belongs to the `entity` service and Stage 5 |
| The agent's trace on the map | section 7, B-1 |
| A session bounded by a selection on the map | section 7, B-2 |

---

## 4. Decisions before work

Every decision but AG-10 is accepted and built; of AG-16 the catalogue apart from the loop is, and its server
waits for an outside agent. What waits:

| Before | Decision | Whose |
|---|---|---|
| loading a corpus that will be asked for lists and comparisons | its entity types, chosen from the kinds its questions list ([03 §3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile), PL-134); what its loader writes as a document's `date` and `kind`, and what it turns a source of rows into ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), AS-4 and AS-5) | the owner |

---

## 5. What each increment changes in `docs/ssd`

A name enters [document 10](../ssd/infrastructure/10-contracts-and-data-models.md) and the contract files in the pull
request that builds it. This folder stays the record of the design; `docs/ssd` states what is built. A1 to A5 have
made their changes; section 3 names the sections.

Every schema change is a new migration; none edits an earlier one.

---

## 6. Risks to the plan

The risks that a gate answered are left out: entity types do vary between domains, an existing corpus gains its profile
by a `repassport` (A1), and the provider accepts the replayed turn (A4).

| Risk | Sign | Response |
|---|---|---|
| The cards of different domains lead with the same names. | A reader of the map cannot tell two domains by their cards. The names are ranked by how much of each lies in the node, and at A1's gate a domain's eight held seven of its own at the median. | A type's leading names leave out the entities spread over most domains. |
| A text written from the parts' passports reads worse than one written from their descriptions. | [Measured] It does: at A2's gate communities read better from descriptions on seven nodes and worse on two, and domains, once they read their parts' first paragraphs, better on 12 of 15 and worse on none ([report](../reports/node-descriptions.md#after-the-gate-a-domain-reads-its-parts-first-paragraphs-issue-362)). | The text is marked `upgradable` when its parts gain descriptions, and is written again by the pre-warm or on request. Writing the parts in advance was tried twice and not taken: seven times the calls (NQ-10), and no better domains. |
| A description says what its sources do not. | [Measured] At A2's gate most texts held one small unsupported statement, and in the last reading 1 text of 21 a wrong main one. | The agent takes a description as orientation and cites the chunks under it ([Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)); a check of support is NQ-4. |
| A facet by entity over a wide scope passes the statement timeout. | [Measured] It did: at A3's gate, over 44,000 chunks, 4 of 440 requests by entity were cancelled in each of two passes. With the stored degrees of A5.0 none was, and the slowest of 2.98 s of the five was one of eight sent at once, over every chunk and under both links ([report](../reports/scope-operations.md#after-the-gate-an-entitys-chunks-are-stored)). By entity type, which the package does not change, it is 4.3 s, eight at once. Both grow with the links of the scope's chunks. | A larger corpus is measured again. By entity type the link `mention` alone, or a narrower scope, until that facet is made faster. |
| The agent does not beat plain search. | [Measured] It does, on a synthetic corpus: on the thirty questions of sweeps, profiles and rosters 0.233 and 0.257 more of the planted items on the two models ([report](../reports/agent-service.md#results-on-test-2026-12-26)). On a real corpus it was not measured. | No `agent` profile is bound to a corpus whose readers do not find it better. |
| The capable model is too costly per question. | [Measured] A sweep on `claude-sonnet-5-5` costs 0.14 US dollars and a focused question 0.02; on the configured model 0.03 and 0.002. | A smaller model on the route; shorter budgets; the focused flow routed to search and one call. |
| The agent's model has a small window, and its turns are spent on hand-offs. | [Measured] Two and three hand-offs in twelve turns with the route capped at 32,000 and 64,000 tokens; the smaller loses a third of the recall by its fewer tools and shorter steps (RQ-6). | A profile sized for the window ([Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window)); fewer tools in the profile, which shortens the prefix; a higher `budget.steps`. Below about 32,000 tokens no profile fits. |
| A model with such a window does not drive nine tools. | Wrong tools, arguments that fail their schema, notes not written: not seen on the two models of A5's gates, whose own windows are large. | Another model on the route. The window rules make a turn fit; they do not make a model able. |
| A corpus's entity types do not cover what its questions list. | The corpus's facts on the card: a kind asked for has no type. | The types are chosen before the corpus is loaded ([Overview §9](00-agent-overview.md#9-constraints-and-assumptions), AS-5): another set is another extraction. A kind left without a type is listed by reading (L16 of [Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)). |
| Sources that are rows outweigh the prose. | Domains whose terms are a table's values; names marked with no sentence around them. | The loader's decision, outside this set: what such a source is turned into before it is chunked (AS-4). The agent's side is `kind`, which keeps such documents in a scope or out of it. |
| The documents carry no date. | The corpus's facts: few or no dated documents. | A question of time is answered from what the text says of its own time, and says so (L6). |
| Split names distort a list, and the counts made over it. | On the planted corpus, the rows an answer gives for one planted organization; on a real corpus, the merges a list needed. | OQ-2: a resolution profile that drops a name's legal form and keys a registry number ([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)); it belongs to the `entity` service. |
| The graph library changes under the loop, or one of the packages it brings has a fault. | An update of the pin breaks the unit tests of Runtime §10; an advisory against a package the service does not call. | The pin moves on purpose, and the first gate inside A5 runs those tests on the services' Python before anything is built on the graph. The nodes are functions of this service and the graph is a page: the loop of Runtime §7.2 can be run by hand again with no change to a node ([Loop §1](07-loop-library.md#1-the-loops-runtime-library)). The pin and the advisories cover MLflow's tracing package in the same way. |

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
| **Already in the design** | The stream's `step` event carries each call's input as the call starts, so the nodes and entities a scope names reach the page live ([Runtime §6.1](04-agent-runtime-ssd.md#61-http-agent-api-behind-the-edge-proxy)), and its row then holds the references the result returned. The ledger stores each of them, `seen` or `read` ([Runtime §5](04-agent-runtime-ssd.md#5-data-model-and-persistence)). `plan.md` holds a sweep's three lists. `facet` over a list of chunks, `by: community` or `by: concept`, places any set of chunks on the map ([Toolset §5.5](01-toolset-ssd.md#55-facet)): placing a step's chunks needs no new operation |
| **It would add** | The page's layer: what is lit, and in a node's panel the chunks read in it |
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
