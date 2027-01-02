# 12. Implementation Roadmap and Dependency Plan

| | |
|---|---|
| **Status** | Proposed |
| **Depends on** | every specification in this set; the decision records in [`adr/`](adr/README.md) |

This roadmap orders the work so that each stage ends with something that can be validated against the prototype or
against a stated gate. It contains no durations and no staffing: neither can be derived from the source material.

---

## 1. Principles of the sequence

1. **Parity before change.** Stages 0 to 4 rebuild the prototype's behaviour on the production core and prove, with
   the prototype's own numbers, that nothing was lost. Only then does behaviour change (scale modes, communities,
   descriptions).
2. **One new risk per stage.** A stage that ports an algorithm does not also change it.
3. **Every stage has a gate that can fail.**
4. **The prototype stays untouched** as the reference implementation and the source of fixtures until Stage 4 is
   passed.
5. **Contracts first.** The shared contracts are fixed in Stage 0; a later stage adds to them by the compatibility
   rules, it does not redefine them.

---

## 2. Stages at a glance

```mermaid
flowchart LR
    S0["0 Foundations<br/>and decisions"] --> S1["1 Ingestion boundary<br/>+ gateway (embeddings)"]
    S1 --> S2["2 Latent layer<br/>(parity)"]
    S1 --> S3["3 Entity, structural<br/>and name layers (parity)"]
    S2 --> S4["4 Read path v0<br/>and retrieval gate"]
    S3 --> S4
    S4 --> S5["5 Scale mechanics"]
    S2 --> S6["6 Communities"]
    S3 --> S6
    S6 --> S7["7 Passports and<br/>reconciliation"]
    S7 --> S8["8 Summaries<br/>(gateway chat)"]
    S4 --> S9["9 Mind Map"]
    S7 --> S9
    S8 -.-> S9
    S5 --> S10["10 Hardening and<br/>end-to-end validation"]
    S9 --> S10
```

| Milestone | Stages | What exists at the end | Maps to |
|---|---|---|---|
| **M1 Latent parity** | 0–2 | documents enter through the ingestion boundary; the latent layer grows incrementally in PostgreSQL and matches the prototype | proposal Phase 1 (part) |
| **M2 Prototype parity** | 3–4 | the whole dual graph, built incrementally; the bridge query as a service; the graph database mirror is no longer needed | proposal Phase 1 gate |
| **M3 Scale** | 5 | the same system on a corpus that is orders of magnitude larger | proposal Phase 2 |
| **M4 A labelled hierarchy** | 6–7 | communities with stable identity; every node described without an LLM | proposal Phase 3 and Tier 0 of Phase 4 |
| **M5 The map** | 8–9 | summaries on demand; the interactive map | proposal Phase 4 |
| **M6 Production readiness** | 10 | the deployment criteria of [11 §10](infrastructure/11-deployment-operations-ssd.md#10-testing-and-acceptance-criteria) | — |
| **M-demo Upload to map** (after M2; owner, 2026-12-07) | 6, 7, 9 and 8, in that order, on top of M1 and M2; Stage 5 skipped; communities from the uncalibrated demo profile of [05 §3.1](services/05-analytics-ssd.md#31-analytics-profile), whose default the owner picked from the Stage 6 gate's grid (level-2 resolution 0.5, PL-77); summaries from a hosted chat model (L-2 and L-5 decided for chat, PL-62) | the whole path, upload to map, on the reference corpus from its recorded vectors and mentions; one live upload of the same articles, or of 100 to 200 articles through the loader of [02 §6.5](services/02-ingestion-ssd.md#65-corpus-loader-tool), embedded and extracted on the host, in two parts, reported and gating nothing | no scale gate is claimed; the proposal's Phase 3 and Phase 4 gates are measured and reported, and claimed with Stage 5 (PL-65) |
| **M-run Clone to map** (after M-demo; owner, 2026-12-10) | no roadmap stage: the repository and the Compose configuration cleaned of what finished stages needed; the embedding model and the extractor inside the Compose project from model files fetched beforehand (PL-96); a load started from the page (PL-99); the page in the design the owner chose (PL-101); the summary prompt's version 2 (PL-102) | a person clones the repository, runs the README's commands and reaches a map: the page lists the corpora, and with none offers a demonstration load of the project's list of article titles, processed whole by live models | — |
| **Demo kick-off** (after M-run; owner, 2026-12-15) | no roadmap stage: the first milestone on the road to a live end-to-end demonstration; automatic sealing (PL-105), a run on every epoch (PL-106), the pre-warm on a settled corpus (PL-107), and the navigation contract the next milestones build against (PL-108) | a load on the stack with models reaches a map after its first epoch, and the map grows as its batches are sealed | — |
| **Demo L4 + L2** (beside the kick-off; owner, 2026-12-15) | no roadmap stage: from a domain to a highlighted fragment of a source document on the page (L4: a node's documents by share, a chunk's place in its document, the node's panel, faint small communities on the top level); the corpus seen and filled from the page (L2) | the map leads to the documents behind it, and a corpus is created, filled and watched growing from the page | — |
| **Demo L3 Multilingual entities** (after the kick-off; owner, 2026-12-15) | no roadmap stage: the extractor's model and window for three languages (L3.1a), how a mixed corpus groups and the chunk's size (L3.1b) and normalisation (L3.2) measured first; then one multilingual extractor profile, the case forms of a name as one entity, Russian stop words, and a chunking profile bound only within the extractor's window | forty texts in three languages reach a map on the stack with models with no truncated chunk, and the case forms of a name are one entity | — |
| **S1 Scale mechanisms** (after the scale rehearsal; owner, 2026-12-18) | no roadmap stage: four mechanisms of the scale rehearsal (issue #282) taken into the product, each a profile parameter: the multilingual extractor without `date`, a community grain that follows the map's width, an entity term that scales, and script means a growth run learns as it grows, built only if its harness test passes | new corpora take them by default and existing ones behave as today; a live gate on the 36-topic corpus fixes the entity weight | proposal Phase 2 (part) |
| **S2 Lifelong adaptive centring** (after S1; owner, 2026-12-19) | no roadmap stage: script means that follow a corpus's current chunks for its whole life (statistics with retired rows subtracted, a prior that fades, a deadband, centroids re-projected from an anchor), behind two optional growth-profile keys, built only if its harness verdict is `build`, or on the owner's word after `review` | a corpus under the keys centres on its own running means and an existing one behaves as today; a live gate in waves with a retirement equals the harness | proposal Phase 2 (part) |
| **A1–A2 Node descriptions** (after S2; owner, 2026-12-23) | no roadmap stage: increments A1 and A2 of the [agent's roadmap](../agent/06-roadmap.md): a passport's entity profile, without a model, with the `repassport` campaign that brings it to existing corpora; then descriptions of version 3, one model call per node from its largest parts, with their sources, in one language per corpus | every node of the lifelong demonstration's corpus has an entity profile equal to a count from the read contracts, after a campaign that calls no model; a cold node is described in one call and then served from the store; the owner reads the sample and sets the default profile | — |
| **A3–A4 Scope and tool calling** (after A1–A2; owner, 2026-12-25) | no roadmap stage: increments A3 and A4 of the [agent's roadmap](../agent/06-roadmap.md), side by side: one way to say which chunks a read works on, with the five read operations and the scoped search that take it; tool calling in the gateway's chat, on the `anthropic` backend and on OpenAI-compatible servers | on a copy of the lifelong demonstration's corpus every count, search and extract of a scope equals one made from the read contracts; the provider accepts every replayed turn of the recorded tool exchanges and reads their history from its cache | — |
| **A5 Agent service** (after A3–A4; owner, 2026-12-25) | no roadmap stage: increment A5 of the [agent's roadmap](../agent/06-roadmap.md): a ninth service, `agent`, that answers a question over a corpus by calling navigation's operations through a chat model, with sessions, notes and a check of every citation; a chat on the map's page that shows each step and the answer in one canvas; the gateway's chat with tools, streamed | on a synthetic corpus the agent recalls more than plain retrieval by the margin its plan fixes before the first run, on the questions that take many steps, and cites nothing whose text it was not given | proposal Phase 4 (part) |
| **A5 follow-up** (after A5; owner, 2026-12-26) | no roadmap stage: the two weaknesses that A5's gate showed ([plan](../plans/agent-followup.md)): a preview of a passage cut around what it was found by, and an answer that opens with the newest of several dated values; both proven in Ukrainian, on names that change by case | five rules read on a new synthetic corpus, three passes of each build, with thresholds of their own for Ukrainian | — |
| **E1 Evals and demonstrations** (after the A5 follow-up; owner, 2026-12-28) | no roadmap stage: the data and the lists of the evals in one folder ([plan](../plans/evals-and-demonstrations.md)); a switch of the chat provider, with which a new corpus has descriptions and the agent; three demonstrations on the start page, presets over one loader | each demonstration reaches a served map from its card, and each corpus's chat gives an answer with a source | — |
| **A5G Plan and stored answers** (after E1; owner, 2026-12-28) | no roadmap stage: increment A5G of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/agent-plan-and-answers.md)): a tool call written as text is not stored as an answer; a study whether the plan of a session helps, after a turn and inside it, by which neither form of it was built; the agent's evals checked after their move and read on two models | in the turns of both models no written call is stored; the study's rules read on each; three passes of each model over one build, for later changes to be held against | — |
| **A5H Agent cases v2 and the map in the loop** (after A5G; owner, 2026-12-29) | no roadmap stage: increment A5H of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/agent-map-and-cases.md)): the empty plan out of what the model reads, and three faults of the loop mended; a second version of the agent's questions, in which a subject without a name lies on the map as it does on a real corpus; the places of a question shown to the model, only if they are measured to help | the clean base loses nothing against A5G's passes on either model; version 2 is frozen beside version 1 and read on both; the places are read by the rules that the plan fixed before the first run, or stopped where it says | — |
| **O1 Traces in MLflow** (beside A5H; owner, 2026-12-29) | no roadmap stage: increment O1 of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/traces-in-mlflow.md)): an MLflow server that comes up with a chat provider, with two projects: the agent, a turn as one trace with what the model was given, what it answered and each tool call; and the node descriptions, each written description with its model calls | from MLflow's page alone a reader can say what the model was given at each step of a turn, what it thought, which tool it called and why the turn ended; as many descriptions are traced as are written; with MLflow stopped, off or absent both services answer and stop as before | — |
| **N1 Narrow subjects** (after A5H; owner, 2026-12-29) | no roadmap stage: increment N1 of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/narrow-subjects.md)): a passage found by the nearest of its sentence windows and not only by the vector of the whole (#515), and the topics and communities of a subject found by the passages nearest to it and not by their centres (#514), both from one pool of candidates; windows only for a corpus that binds them. Read on 2026-12-30 and, by the owner's decision, **not merged**: the bench and the reading of two passes of the agent are built ([report](../reports/narrow-subjects.md)) | without a model, on version 2 of the agent's questions and on the lifelong corpus, by rules that the plan fixed before the first number; a corpus without windows answers a search as before; then one pass of both models against those of A5H.3 | — |
| **N2 Scalable navigation** (after N1; owner, 2026-12-30) | no roadmap stage: increment N2 of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/scalable-navigation.md)), epic #535: what N1 found that needs no new vector in the database. The topics and communities of a subject by the first 50 passages of a search for it (#514); a search for several things in one request (#534); a note of the other communities of what a search found (#536), read and not built; one paid reading (#537). Done, 2026-12-31: the first two built, the third not, and on both models no gain in the answers is shown ([report](../reports/scalable-navigation.md)) | each package without a model, by rules fixed before its first number, through the running service; then one pass of both models against those of A5H.3 | — |
| **N3 Graph exploration on the fly** (after N2; owner, 2026-12-31) | no roadmap stage: increment N3 of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/graph-exploration.md)), epic #546: the passage from the map to reading inside it, with no new vector, table or background recount. An embeddings request that the provider refuses, halved (#538), and a scope's clause of several forms (#539); an audit of recorded turns (#547), by which no rule that ends a look early is built (#548); a node's card in `find_nodes` and the topic of a passage (#549); `describe` on the fly and one paid reading (#550). Done, 2026-12-31: the first three are built; the card and the topic were built on a branch behind a profile's key and read on both models, where neither is ahead or behind and a rule of no harm fails on one, so they are not merged ([report](../reports/graph-exploration.md)) | each package without a model, by rules fixed before its first number; then two passes of both models in `window-64k`, a build before against one after, under a cap of 12 USD | — |
| **N4 Autonomous graph navigation** (after N3; owner, 2027-01-01) | no roadmap stage: increment N4 of the [agent's roadmap](../agent/06-roadmap.md) ([plan](../plans/graph-navigation.md)), epic #556: moves over the map that say enough without an entity's name, with no new tool, vector index or profile key. Research questions over the lifelong corpus and a count of how a model works with its tools, read before any change (#557); the card of a listed node, whole for the nodes that lead and a line for the rest (#558); the same of a node's neighbours, and a map that shows cards before borders (#559); what parts of the map a turn's searches touched and left unread (#560); fewer calls that close a turn (#561); one paid reading (#562) | each package without a model, by checks that the plan fixed; then a build before against one after on both models, where the rules of quality and no harm of N3 stop a merge, in the 64,000-token window and on the questions of one fact in the 200,000-token one too, under a cap of 10 USD | — |

Stage 3 can start after Stage 1, in parallel with Stage 2; only its `regrow` campaign needs Stage 2. Stage 6 follows Stages 2 and 3. The gateway's chat
capability can be built any time after Stage 1. M-demo is a path through M1, M2, M4 and M5 that leaves out the scale
mechanics: nothing in Stages 6 to 9 depends on Stage 5. The parity profiles are enough for the reference corpus, and
the live corpus binds its own embedding and growth profiles (PL-64).
The map does not wait for Stage 8: node details show passports, and summaries appear once Stage 8 is deployed.

M1 and M2 are done. The owner chose M-demo as the next milestone on 2026-12-07, before M3: the end-to-end path first,
the scale mechanics after it (PL-50). It runs Stage 9 before Stage 8, so that the map is usable with passports alone
and the part that calls a paid model comes last. Its plan:
[`docs/plans/mdemo-upload-to-map.md`](../plans/mdemo-upload-to-map.md). Its gate passed on 2026-12-10:
[`docs/reports/mdemo-upload-to-map.md`](../reports/mdemo-upload-to-map.md).

M-run follows M-demo, before M3 (owner, 2026-12-10; PL-95): it adds no stage, and makes the system one that another
person can clone and run with real models. Its plan:
[`docs/plans/mrun-clone-to-map.md`](../plans/mrun-clone-to-map.md). Its gate passed on 2026-12-11:
[`docs/reports/mrun-clone-to-map.md`](../reports/mrun-clone-to-map.md).

The demo kick-off follows M-run (owner, 2026-12-15): the first milestone on the road to a live end-to-end
demonstration on a mixed corpus, it adds no stage. Its plan:
[`docs/plans/demo-kickoff.md`](../plans/demo-kickoff.md). Its gate passed on 2026-12-15:
[`docs/reports/demo-kickoff.md`](../reports/demo-kickoff.md).

Demo L4 + L2 runs beside the kick-off, on its navigation contract (owner, 2026-12-15): it adds no stage and is done.
L4 is done on 2026-12-15: on the stack with models a domain leads to a highlighted fragment of a source document in
four clicks, and a hub's panel lists at most ten documents with how many are left. L2 is done on 2026-12-16: on the
stack with models a corpus was created from the page, showed its extractor's entity types, took six files and then
four more of another theme, and its epoch strip showed two epochs, each with its batch and its run, the map following
to "map at epoch 2 of 2" while its one domain grew from 36 chunks to 60. Its plan:
[`docs/plans/demo-l4-l2.md`](../plans/demo-l4-l2.md).

Demo L3 follows the kick-off (owner, 2026-12-15): it adds no stage. Its first probe measured the
multilingual extractor, which the owner adopted below the registered margin; the second found the mixed corpus grouped partly by
language under the default embedder, with topics holding at 960 characters a chunk; under the third the owner adopted
lemmas for Ukrainian and Russian keys ([report](../reports/demo-l3-probes.md)). Its gate ran on 2026-12-16
([report](../reports/demo-l3.md)). The forty texts reached a map on the stack with models with no truncated chunk.
Extraction and the entity counts stand within the plan's margins, and the case forms of a name are one entity. Topic
purity of the map's communities fell by more than its margin, because the entity layer joins topics: mainly the
multilingual extractor's denser layer, with a share from L3.4's lemma forms. The owner accepted the gate as it stands
on 2026-12-16. Its plan: [`docs/plans/demo-l3.md`](../plans/demo-l3.md).

S1 Scale mechanisms follows the scale rehearsal (owner, 2026-12-18): it adds no stage. The rehearsal's rules kept
today's value at every stage ([report](../reports/scale-rehearsal-experiments.md)); the owner decided to take its four
mechanisms into the product all the same (PL-127 to PL-130). The online rule for the script means was tested in the
harness before any product code and did not pass its rules, so the growth keeps the profile's means
([report](../reports/scale-mechanisms-centring.md)); a live gate fixes the entity weight. Its plan:
[`docs/plans/scale-mechanisms.md`](../plans/scale-mechanisms.md).

S2 Lifelong adaptive centring follows S1 (owner, 2026-12-19): it adds no stage. A corpus that keeps growing, in any
order and with its subjects and genres changing, is centred on means that follow its current chunks, retired ones
subtracted (PL-131). A harness verdict on a stream of three genres with a retirement decides whether it is built,
and a live gate confirms it. Its plan: [`docs/plans/adaptive-centring.md`](../plans/adaptive-centring.md). The
harness returned `review` on 2026-12-20: the finalist gains on both main streams and holds the core, and misses the
alignment of a centroid with its members' mean in four cells ([report](../reports/adaptive-centring-harness.md)); on
2026-12-20 the owner decided to build the product with the finalist's pair, `N0` 1,500 and `eps` 0.015. S2.2 built
it behind the two keys (migration 0038). The live gate held on 2026-12-20, so `qwen3-multilingual` carries the pair
([report](../reports/adaptive-centring.md)).

A1–A2 Node descriptions follows (owner, 2026-12-23): it adds no stage. It builds the first two increments of the
[agent's design](../agent/README.md), which are useful without the agent: what types of names a node holds and which are
its own, and a description that says what the node is about and what holds it together. It stops for the owner at a gate
after each. Its plan: [`docs/plans/node-descriptions.md`](../plans/node-descriptions.md). A1.1 stores how many of a
concept's chunks mention each entity and counts its entities by type (migration 0039); A1.2 sums the counts into the
communities' profiles; A1.3 builds the `repassport` campaign, which brings an existing corpus's passports to a new
profile without a call of a model; A1.4 shows them, on the map as a card of each node and in its panel as a table by
type. The A1 gate held on 2026-12-23 ([report](../reports/node-descriptions.md)). A2.1 writes a topic's description from
its documents under version 3 of the summary prompt, a profile of its own until A2.8 (migration 0040); A2.2 writes a
community's and a domain's from their parts, what joins them and what they leave out; A2.3 turns a description `stale`
when a source leaves its node, and lets the pre-warm write a domain again from what its parts have gained; A2.4 gives a
description's first paragraph with each node of `GET /map` and links its marks to their sources in the panel; A2.5
lets a profile ask for the parts' descriptions to be written first, and a stream tell how many are done. The A2 gate
held on 2026-12-24 after two corrections of what the model is asked (PL-143), in the same report. A2.7 lets a domain
read the first paragraph of its parts' descriptions beside their passports (PL-144), and A2.8 makes version 3 the
default of new corpora, as the owner decided on 2026-12-24 (PL-145). A2.9 no longer asks the model for a part that the
sources of a node leave out where they leave out none (PL-146).

A5 Agent service follows A3–A4 (owner, 2026-12-25): it adds no stage. It answers O-6 with an agent
([ADR 0012](adr/0012-question-answering-agent.md)). Its plan:
[`docs/plans/agent-service.md`](../plans/agent-service.md). A5.1, A5.3 and A5.4 built the ninth service, its catalogue of
tools and its loop, and A5.2 the gateway's return of what a model says it thinks; A5.5, the first gate, ran a turn on
the stub. A5.6 checks what an answer cites, A5.7 keeps the notes of a session, A5.8 gives the other six tools of the
graph and a topic its name in a graph answer; A5.9, the second gate, carried the flows out on a copy of the lifelong demonstration's corpus.
A5.10 and A5.11 stream a turn as it is written, A5.12 and A5.13 are the chat on the map's page. A5.14 makes the synthetic
corpora with their questions and the scorer, A5.15 the two baselines, and A5.16 is the third gate: paid runs against
plain retrieval on two models. Migrations 0043 to 0047.

The A5 follow-up (owner, 2026-12-26) adds no stage either. Its plan:
[`docs/plans/agent-followup.md`](../plans/agent-followup.md). A5F.1 cuts a preview around what a passage was found by,
A5F.2 makes corpora whose Ukrainian names change by case, A5F.3 is version 2 of the instruction, with tools and a loop
that a model of modest size can use, and A5F.4 its gate. No migration.

E1 Evals and demonstrations (owner, 2026-12-28) adds no stage either. Its plan:
[`docs/plans/evals-and-demonstrations.md`](../plans/evals-and-demonstrations.md). E1.2 is the switch of the chat
provider, E1.3 the loader's one record and three sources, E1.4 to E1.7 the demonstrations with their cards and data, E1.8
the long research as a suite, and E1.9 the live walk. Migration 0048.

A5G Plan and stored answers (owner, 2026-12-28) adds no stage either. Its plan:
[`docs/plans/agent-plan-and-answers.md`](../plans/agent-plan-and-answers.md). A5G.1 is the rule by which a call written
as text is no answer, A5G.3 the agent's evals checked and read on two models, A5G.5 the study of the plan, A5G.2 the
page that lists no empty plan, and A5G.4 the gate. No migration.

A5H Agent cases v2 and the map in the loop (owner, 2026-12-29) adds no stage either. Its plan:
[`docs/plans/agent-map-and-cases.md`](../plans/agent-map-and-cases.md). A5H.1 is the clean base and its gate, A5H.2 the
map of a real corpus read without a model, and A5H.3 version 2 of the agent's questions (#489), frozen beside version 1
and read once on both models. A5H.4, the places of a question on the map, off against on, is not asked, by the owner's
decision after what A5H.3 read without a model ([report](../reports/agent-map-and-cases.md)). No migration.

O1 Traces in MLflow (owner, 2026-12-29) adds no stage either; built and walked on 2026-12-29
([report](../reports/traces-in-mlflow.md)). Its plan: [`docs/plans/traces-in-mlflow.md`](../plans/traces-in-mlflow.md).
O1.2 is the server in the stack, the module both services trace with and the project of the descriptions, O1.3 the
agent's project, and O1.4 the live walk. No migration.

N1 Narrow subjects (owner, 2026-12-29) adds no stage either. Its plan:
[`docs/plans/narrow-subjects.md`](../plans/narrow-subjects.md). N1.1 is the bench and the choice of a way, without a
model, N1.2 the store of the windows and its cost, N1.3 the search over it (#515), N1.4 the map's locator (#514) and N1.5
the agents' reading, made on 2026-12-30: on the made-up corpora both models find more of a subject that no name tells,
and their profiles, lists and chains hold; on the real one no gain is shown
([report](../reports/narrow-subjects.md)). By the owner's decision of that day N1.2 and N1.3 are not merged, so there
is no migration, and N1.4 goes on in epic #535, by the communities that hold the most of the best 50 passages of
today's `hybrid` search.

N2 Scalable navigation (owner, 2026-12-30) adds no stage either. Its plan:
[`docs/plans/scalable-navigation.md`](../plans/scalable-navigation.md), epic #535. N2.1 is `find_nodes` by the first
50 passages of a search (#514), read without a model on 2026-12-30
([report](../reports/scalable-navigation.md)); N2.2 a search for several things in one request (#534), read the same
day: migration 0049 has the scan of the vectors take each distance once and adds a pass for several vectors, and an
index of the vectors is asked for in issue #542; N2.3 a note of the other communities of what a search found (#536),
read the same day and not built, since it leads to less than a longer list of the same ranking does; N2.4 the paid
reading of both models (#537), which shows no gain in the answers; one rule of no harm failed on one model, and the
owner took the milestone as built on 2026-12-31.

N3 Graph exploration on the fly (owner, 2026-12-31) adds no stage either. Its plan:
[`docs/plans/graph-exploration.md`](../plans/graph-exploration.md), epic #546. N3.1 halves an embeddings request
that the provider refuses, down to the chunk that it refuses by itself (#538), and N3.2 reads a clause of a scope
that holds several forms as a clause for each (#539). N3.3 read the recorded turns without a model on 2026-12-31
([report](../reports/graph-exploration.md), "The audit of recorded turns"): in `window-64k` a step that gives its
context nothing is rare in them, so the rule that would end a look after some such steps (N3.4, #548) is not built.
N3.5 gives a node that `find_nodes` lists its card, and a passage of `search` and `read` the topic that it lies in
(#549), behind the profile key `context.cards`, on the branch of its pull request (#554). By its rules, read without
a model, a list keeps its cards within its bound, a call takes what it took, and the topics of a search hold as much
of a subject as those of a list; a full search has no room for them, so they come in the room that a result leaves.
N3.6 read `describe` on the fly and both models (#550): a node without a description is described within 20
seconds; the words of a description do not lead a search to a narrow subject, so the tool says nothing new; and over
two passes of each build neither model is ahead or behind, and a turn over the real corpus takes no fewer calls. The
rule of no harm fails on one model, whose questions of one fact took 1.116 times the calls where 1.1 is allowed, so
by the plan's table the card and the topic do not go for merging by the reading; the decision was the owner's, who
keeps them on their branch (2026-12-31). The repository has the reader of the passes, `tools/agent/arms.py`, and the
report.

N4 Autonomous graph navigation (owner, 2027-01-01) adds no stage either. Its plan:
[`docs/plans/graph-navigation.md`](../plans/graph-navigation.md), epic #556. It takes the card of N3.5 from its branch
under the same rule that stopped it, without the topic of a passage and without a profile key. N4.1 (#557) changes no
request to a model: it adds eight research questions over the lifelong corpus, whose answers are held against the
parts of the served map, a count of how a model works with each of its tools, and in the stored turn what a draft
cites, so that a later rule about drafts can be read from recorded turns. A signal of words from titles, descriptions
and terms in the ranking of `find_nodes` was measured for the plan in four forms and helps in none: it is deferred
until the topics have descriptions, which 4 of 1,222 have on the lifelong corpus, or a hierarchy outgrows the map.
N4.2 (#558) gives a listed node its card, two passages and the community above it, whole for the nodes that lead a list
and a line for each other (PL-206). N4.3 (#559) gives a node's neighbours the same cards, and the map's nodes theirs
before the borders between them (PL-207). N4.4 (#560) counts where on the map the passages of a turn lie, and tells a
draft that goes back which parts it passed over (PL-208). N4.5 (#561) takes a draft that holds for the
answer, where it cites half of what the turn read, and asks for no reasoning where an answer is written over a draft
(PL-209). N4.6 (#562) read the four together on both models on 2027-01-02
([report](../reports/graph-navigation.md)). Every rule that can stop a merge holds but one, which fails as it is written
on the open model: one lost fact of 32, 0.031 where 0.03 is allowed. The owner accepted it, so the four go for merging. A
question about one fact takes fewer calls of the model on both, and one over several branches of the map half the calls
and tokens on the open model. Its overviews confirm fewer parts by a source, and both models turn to the map less often.

**Status on 2027-01-02.**

| Stage | Milestone | Status |
|---|---|---|
| 0 Foundations and decisions | M1 | done ([parity spike](../reports/stage0-parity-spike.md), [extension spike](../reports/stage0-extension-spike.md), [queue note](../reports/stage0-queue-note.md)) |
| 1 Ingestion boundary and the embeddings gateway | M1 | done ([report](../reports/stage1-ingestion.md)) |
| 2 Latent layer (parity) | M1 | done: eight epochs equal to the graph image's reference run, 387 concepts, 6,400 memberships, 730 relations; the prototype's own environment has 731 relations ([report](../reports/m1-latent-parity.md)) |
| 3 Entities, the structural layer and the name layer (parity) | M2 | done: both layers equal to the prototype's after every batch, 815 name bridges ([report](../reports/m2-prototype-parity.md)) |
| 4 Read path v0 and the retrieval gate | M2 | done: `bridge` recall@5 0.6016 against the prototype's 0.6028 on 1,600 questions ([report](../reports/m2-prototype-parity.md)) |
| 5 Scale mechanics | M3 | open: the milestones after M2 built one of its items whole and three in part, and none that bounds a batch's cost; no gate is read on a scale corpus ([where it stands](#where-stage-5-stands-on-2026-12-24)) |
| 6 Communities | M-demo | done ([report](../reports/stage6-communities.md)) |
| 7 Passports and reconciliation | M-demo | done ([report](../reports/stage7-passports.md)) |
| 8 Summaries | M-demo | done ([report](../reports/stage8-summaries.md)) |
| 9 The Mind Map | M-demo | done ([report](../reports/stage9-mind-map.md)) |
| 10 Hardening and end-to-end validation | M6 | planned |

Nine of the eleven stages are done and Stage 5 is open. It has no work packages yet, so the items of its table stand for
them, one of sixteen built whole: 82 % of the roadmap, counted in stages, not in effort. M-demo's gate passed on
2026-12-10 ([report](../reports/mdemo-upload-to-map.md)). M-run adds no stage; its gate passed on 2026-12-11: a
fresh clone reached a served map with summaries by the README's commands alone
([report](../reports/mrun-clone-to-map.md)). The demo kick-off adds no stage either; its gate passed on 2026-12-15:
on the stack with models, a load of 60 titles had its first map after 3 minutes, while the load still ran, and the
map grew with its batches ([report](../reports/demo-kickoff.md)). Demo L3 adds no stage; the owner accepted its gate
on 2026-12-16 with topic purity below its margin: on the stack with models, forty texts in three languages reached a
map, and the case forms of a name are one entity ([report](../reports/demo-l3.md)). Demo L4 + L2 adds no stage; its
gates passed on 2026-12-15 (L4) and 2026-12-16 (L2): the map leads to the documents behind it, and a corpus is
created, filled and watched growing from the page. S1 Scale mechanisms adds no stage; its live gate ran on 2026-12-19:
the 36-topic corpus, loaded through the stack in four waves, was served at every wave with the extractor without
`date` and the grain, and no entity weight held, so the weight stays 0 ([report](../reports/scale-mechanisms.md)).
S2 Lifelong adaptive centring adds no stage; its live gate passed on 2026-12-20: the harness's stream of three
genres, loaded through the stack in three waves with a retirement, was served at every step as the harness grows
it, so new corpora on Qwen3 centre on their current rows ([report](../reports/adaptive-centring.md)). The lifelong
demonstration adds no stage; its run was recorded on 2026-12-20: every saved text, 3,219 documents of four genres in
three languages (one refused by the remote embedding server), loaded through the default stack in fifteen acts, one
batch an epoch, with a retirement as the last, was served at each of its 63 epochs, a frame of the map and a
statistics file each ([report](../reports/lifelong-demo.md)). A1–A2 Node descriptions adds no stage; its gates held on
2026-12-23 (A1) and 2026-12-24 (A2): on a copy of that corpus every node's passport counts its names by type, and a node
is described from numbered sources in one call ([report](../reports/node-descriptions.md)). A3–A4 Scope and tool
calling adds no stage ([plan](../plans/scope-and-tool-calling.md)); its gates were read on 2026-12-25.
Eight of A3's nine rules hold: on a copy of the same corpus
every count, extract and lexical ranking read over 263 random scopes equals one made without the service. The ninth, the
timeout, does not hold reliably: a facet by entity under `name` or both links is now and then cancelled
([report](../reports/scope-operations.md)). The owner decided on 2026-12-25 to store each entity's counts, as a package
of its own before the agent's tools need them; built, it ends the refusals on that corpus (PL-164). A4's
provider accepts every replayed turn and reads the history from its cache, but 2 of 32 exchanges, asked for an answer
without being told that no tool can be called, ended without one. A rule added for that held, and the owner closed the
gate the same day: the agent's loop says it with every such request ([report](../reports/scope-and-tool-calling.md)).
A5 Agent service adds no stage ([plan](../plans/agent-service.md)); its three gates were read on 2026-12-25 and 26.
All three hold. On the questions of sweeps, profiles and rosters over a synthetic corpus, each asked once, the agent
states more of what was planted than plain retrieval with one call of the same model, by 0.233 on the configured chat
model and 0.257 on `claude-sonnet-5-5`, and it cites nothing whose text it was not given
([report](../reports/agent-service.md)). The A5 follow-up adds no stage; its gate was read on 2026-12-27 on an open model
of 26 billion parameters, the two of A5 being out of reach, and its five rules hold. The newest of two dated values opens
7 answers of 8, none before, and on sweeps, profiles and rosters the agent states 0.205 more than plain retrieval, which
answers focused questions and comparisons as well ([report](../reports/agent-service.md)). The gate's questions are
still to be asked of one of the two. E1 Evals and demonstrations adds no stage; its live walk was made on 2026-12-28 and
shows what it had to: each of the three demonstrations reaches a served map from its card, and the chat of each corpus
answers with sources, on both chat providers ([report](../reports/evals-and-demonstrations.md)). A5G Plan and stored
answers adds no stage; its gate was read on 2026-12-29 on `claude-haiku-5-5` and on the open model: in 704 turns no call
written as text is stored as an answer, and over three passes of each model the five rules of A5's gate hold. Neither
form of a plan held its study, so none is built ([report](../reports/agent-service.md)). O1 Traces in MLflow adds no
stage; its live walk was made on 2026-12-29: each turn and each description that was written with MLflow there and ready
is one whole trace, and with it stopped or switched off both services answer and stop as before
([report](../reports/traces-in-mlflow.md)).

Campaign kinds are delivered with the stage that first needs them: `regrow`, `reresolve` and `restructure` with Stage 3
(Stage 2's parity is checked against an in-memory replay of the engine and needs no campaign); `repassport` with the
passport's entity profile (A1–A2, PL-136). `rebuild_corpus`, `reextract` and `reanalyse` are Stage 5's and not
built. What they were to wait for has arrived without them: the live sets hold new chunking, embedding and extractor
profiles (PL-97, PL-117, PL-118) and an analytics profile whose values come from experiments (PL-121). A corpus
created before them reaches them as a new corpus, loaded again; a bound `analytics` profile is not changed (PL-51).

---

## 3. Stages

### Stage 0. Foundations and decisions

| | |
|---|---|
| **Objectives** | Approve the structural decisions; fix the shared contracts; confirm the database extensions; build the coordinator core, on which every later stage runs. |
| **Components** | `coordinator`; the `pipeline` schema; repository layout, one package per service; CI |
| **Prerequisites** | the owner's decisions on ADRs [0001](adr/0001-service-decomposition.md), [0002](adr/0002-postgresql-single-system-of-record.md), [0003](adr/0003-orchestration-and-messaging.md), [0011](adr/0011-identifiers-profiles-and-reprocessing.md); a development PostgreSQL with a vector extension |
| **Required contracts** | [10](infrastructure/10-contracts-and-data-models.md) in full; `contracts/*.schema.json` |
| **Implementation dependencies** | none |
| **Expected outputs** | job queue, event log, profile registry, trigger table, operations API; per-service roles and schemas; contract tests in CI; `ingestion.batches` and `ingestion_api.batches_v1`, which the progress view reads; an extension spike report (exact and approximate vector search at the reference dimension; built-in full-text search on the reference corpus; behaviour under concurrent writes); the growth parity profile as the graph service's default profile set (the chunking and embedding parity profiles come in Stage 1, with the code that applies them: IM-15). The BM25 candidates are compared, and their licences judged, only if the Stage 4 gate asks for an extension (O-3) |
| **Integration requirements** | a stub worker runs a three-stage toy pipeline through real jobs and events |
| **Validation** | acceptance criteria 1 to 3 of [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) on the stub pipeline (criterion 4 is checked in Stage 1, criterion 5 in Stage 3); the grants test of [11 §10](infrastructure/11-deployment-operations-ssd.md#10-testing-and-acceptance-criteria); the extension spike confirms what ADR 0002 assumes, or ADR 0002 is reopened before Stage 1 |
| **Main risks** | the vector extension or the built-in full-text search fails the spike; contracts fixed too early. Mitigation: the versioning rules allow additive change. |

### Stage 1. Ingestion boundary and the embeddings gateway

| | |
|---|---|
| **Objectives** | Documents become chunks with vectors in PostgreSQL, in sealed batches. The prototype's journal can be imported unchanged. |
| **Components** | `ingestion` (API, worker); `llm-gateway` (embeddings endpoint only); blob store |
| **Prerequisites** | Stage 0; ADR [0008](adr/0008-llm-gateway.md); the prototype's reference journal as a fixture |
| **Required contracts** | `ingestion_api.*`; `ingestion.*` events and job; the gateway's embeddings operation |
| **Implementation dependencies** | coordinator core |
| **Expected outputs** | registration; parsing of plain text and Markdown (parsers for further formats come in Stage 5); the parity chunker; embedding through the gateway; sealing with `position`; the journal import tool; a loader that registers a directory of text files or a list of article titles (the prototype's `fetch`) under one submission; the two search functions as stubs or exact versions |
| **Integration requirements** | sealed batches visible through `batch_chunks_v1` to a test consumer |
| **Validation** | [02 §10](services/02-ingestion-ssd.md#10-testing-and-acceptance-criteria): the import yields 3,115 chunks in 8 batches with the documented cumulative counts; re-registration and crash tests leave one set of chunks; criterion 4 of [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria). The loader is an output of the stage, not part of its gate |
| **Main risks** | parser choice for real document formats (open in [02 §12](services/02-ingestion-ssd.md#12-open-questions-and-decisions)); embedding throughput through HTTP. The embedding model for new corpora (O-2) must be decided before any non-fixture corpus is ingested; whether corpus text may go to a hosted embedding endpoint (L-5) before any non-fixture corpus is embedded. |

### Stage 2. Latent layer on the production core (parity)

| | |
|---|---|
| **Objectives** | The growth engine runs incrementally against tables and reproduces the prototype. |
| **Components** | `graph` (latent role, epoch publication) |
| **Prerequisites** | Stage 1; ADRs [0005](adr/0005-dual-graph-ownership-and-incremental-construction.md), [0007](adr/0007-data-synchronisation.md) |
| **Required contracts** | `graph.grow_latent`, `graph.publish_epoch`; the latent part of `graph_api.*`; `graph.latent.grown.v1`, `graph.epoch.published.v1` |
| **Implementation dependencies** | sealed batches with vectors |
| **Expected outputs** | the engine ported function by function; concepts, memberships, weights and `RELATED_TO` in tables; the growth log; epochs from the latent layer alone until a `structural` profile is bound ([04 §7.5](services/04-graph-ssd.md#75-epoch-publication)) |
| **Integration requirements** | upload or import → sealed batch → grown batch, driven only by events and jobs |
| **Validation** | latent parity ([04 §10](services/04-graph-ssd.md#10-testing-and-acceptance-criteria), criterion 1) against a fresh prototype run on the same environment, after every batch; documented baseline on the prototype's environment 387 concepts, 6,400 memberships, 731 relations; the end-to-end row of [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) up to the epoch |
| **Main risks** | numeric differences between the in-memory and the table-backed state (float precision of stored centroids); a library version change that alters minted concepts. Mitigation: store centroids at the engine's precision; pin the numeric stack (versions in the lock, the BLAS thread count and kernel in the image) and compare against a prototype run in the same image, because the prototype's own environment uses other builds of the same versions ([Stage 0 parity spike](../reports/stage0-parity-spike.md)). |

**M1 ends here.** It is the recommended first milestone ([section 6](#6-recommended-first-milestone)).

### Stage 3. Entities, the structural layer and the name layer (parity)

| | |
|---|---|
| **Objectives** | Mentions, the registry and the change feed exist; the structural and name layers are built incrementally and match the prototype. |
| **Components** | `entity` (extractor, resolver); `graph` (structural role) |
| **Prerequisites** | Stage 1 (not Stage 2: the branches are independent; only `regrow` needs the latent layer of Stage 2); ADR [0004](adr/0004-entity-service-boundary.md); the prototype's mention cache as a fixture, saved with checksums before any work; a GPU for the real model's runs (the CPU device suffices for small corpora). [Proposed] No test needs a model: `dev` and `ci` use the extractor's built-in `stub` model ([11 §3](infrastructure/11-deployment-operations-ssd.md#3-environments)) |
| **Required contracts** | `entity.*` jobs and events; `entity_api.*`; `graph.build_structural`; the structural part of `graph_api.*` |
| **Implementation dependencies** | `ingestion_api.lexical_search_v1` if the `lexical` retro-projection mode is used; otherwise `scan`. [Proposed] Stages 3 and 4 use `scan` with the n-gram intersection; the automaton and the `lexical` mode arrive with Stage 5 (PL-29) |
| **Expected outputs** | the mention store with the import of the prototype's cache; the `exact` resolution profile; two-sided name projection; link changes; incidence, degrees, statuses, co-mention; real epochs; the `regrow`, `reresolve` and `restructure` campaigns. [Proposed] The import maps the cache's keys through the journal's texts before the corpus's first seal, stores null offsets and refuses a cache of another extractor configuration; CI imports a text-free mention fixture instead (PL-26). `merge` changes, `entity.consolidate`, timer firing and the queue's running limits arrive with Stage 5 (PL-27); a fresh extraction is reported, not gated |
| **Integration requirements** | both graph branches complete for a batch and the epoch joins them |
| **Validation** | [03 §10](services/03-entity-ssd.md#10-testing-and-acceptance-criteria) and [04 §10](services/04-graph-ssd.md#10-testing-and-acceptance-criteria), criteria 2 and 3: 2,396 entities, 522 bridging anchors, 1,681 attachments, 1,198 co-mention edges, 815 bridging name forms; incremental projection equals whole-corpus projection; criterion 5 of [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) (a `reresolve` keeps the structural counts); criterion 5 of [04 §10](services/04-graph-ssd.md#10-testing-and-acceptance-criteria) (a `regrow` keeps the latent counts) |
| **Main risks** | the incremental name projection is the least direct port in the system; the equivalence test is its guard. Extractor output can differ from the cached mentions across library versions: parity uses the imported cache, and a separate test reports the difference of a fresh extraction. |

### Stage 4. Read path v0 and the retrieval gate

| | |
|---|---|
| **Objectives** | The graph is readable through an API; the confirmed retrieval result is reproduced by the service. |
| **Components** | `navigation` (API without map and layout); the lexical index and document deletion in `ingestion`; the gateway for query embeddings; the reverse proxy ([11 §2.1](infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)) |
| **Prerequisites** | Stages 2 and 3; ADR [0010](adr/0010-graph-navigation-and-visualisation.md); the evaluation corpus and question set of the confirmed result, with its embedding model, saved with checksums before any work. [Proposed] The evaluation corpus binds no `growth` profile, so it has no latent layer and no epoch ([07 §7.1](services/07-navigation-ssd.md#71-which-run-is-on-the-map)); its latent layer is Stage 5's scale work. The lexical spike, the evaluation corpus's import, document deletion and the edge need nothing from the Stage 3 gate and may run beside it |
| **Required contracts** | the node, neighbours, subgraph, chunk, search and status endpoints of [07 §6](services/07-navigation-ssd.md#6-interfaces-and-contracts), committed as `navigation.openapi.yaml` before any code; `basis.epoch` an integer or null (PL-33) |
| **Implementation dependencies** | `dense_search_v1`, `lexical_search_v1` in their real form. [Proposed] Dense search stays the exact scan; the per-corpus vector index needs run-time DDL and arrives with Stage 5 (PL-30) |
| **Expected outputs** | bounded expansion in SQL; hybrid and bridge search; reference resolution; the evaluation harness pointed at the service. [Proposed] Also: the lexical index of [02 §5](services/02-ingestion-ssd.md#5-data-model-and-persistence); `DELETE` of a document; the edge proxy with one development token per role ([11 §6](infrastructure/11-deployment-operations-ssd.md#6-security)); a report of the lexical spike and the milestone report |
| **Integration requirements** | the retrieval suite of the prototype runs against the service instead of in-process arrays |
| **Validation** | [07 §10](services/07-navigation-ssd.md#10-testing-and-acceptance-criteria): bridge expansion parity on 200 seed sets; the proposal's Phase 1 gate, quoted: "zero recall@5 regression on MuSiQue (31,869 passages) and Wikipedia". [Proposed] The owner named both measures on 2026-12-06 (PL-32). The Wikipedia measure is expansion parity on the reference corpus: for 200 random seed sets the service's bridge step returns exactly the prototype's chunks, and with the same base scores the same top 5 (IM-40). On MuSiQue, "zero regression" is judged on the prototype's 1,600 test questions, through the proxy, as no significant regression: the 95 % paired-bootstrap interval of (service − in-process) recall@5 is not wholly below zero, and `bridge` stays above `hybrid`. Everything is tuned on the 1,600 development questions; the test split is run once per frozen configuration, and every test run is reported. |
| **Main risks** | the candidate-list approximation of the base ranking loses part of the gain; the built-in full-text rank is not the evaluation kit's BM25. Mitigation: [Proposed] a lexical spike measures both on the development split before any endpoint is built; if the gate fails while expansion parity holds, the remedies come in a fixed order: find in process which part costs recall, raise the candidate count on the development split, then the owner chooses between a BM25 score computed in SQL and a BM25 extension (O-3). The spike found that the built-in rank fails the owner's rule at every configuration, and the owner chose a BM25 score computed in SQL on 2026-12-07 (PL-42). |

**M2 ends here.** From this point the prototype's graph database mirror has no remaining role, and the prototype
itself is needed only as a regression reference. The gate's run and its result:
[`docs/reports/m2-prototype-parity.md`](../reports/m2-prototype-parity.md).

### Stage 5. Scale mechanics

| | |
|---|---|
| **Objectives** | Remove every cost that grows with the corpus per batch; adopt the proposal's Phase 2 mechanisms one at a time, each validated against the parity profile. |
| **Components** | `ingestion` (document parsers, adaptive chunker, the per-corpus vector index and partitions, created at run time: PL-30), `entity` (extractor optimisations, language routing, `normalised` and `blocked` resolution, automaton projection), `graph` (`ann` and `sampled` modes, corpus-relative caps). [Proposed] Also what M2 defers (PL-27 to PL-29): `merge` changes, `entity.consolidate`, timer firing, `redirects` and `cooccurrence`; the running limits of `claim_job`; the extractor's GPU image ([Proposed, PL-96] which M-run brings forward); the `lexical` retro-projection mode; `reextract`, `rebuild_corpus` and per-batch `reresolve` jobs with kept staging. [Proposed, PL-110] The calibration of a growth profile for an embedding model ([04 §3.3](services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model); harness `tools/topology`) |
| **Prerequisites** | M2; **a scale corpus** (P-1 in [11 §11](infrastructure/11-deployment-operations-ssd.md#11-open-questions-and-prerequisites)); GPU capacity for a full extraction |
| **Required contracts** | none new; new profiles of existing kinds |
| **Implementation dependencies** | benchmarks of Stages 1–4 on the reference corpus as the baseline |
| **Expected outputs** | measured curves for every benchmark of [11 §8](infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks); calibrated cap parameters; a decision per mechanism: adopt, adjust or drop; [Proposed, PL-110] for each embedding model in use, a calibrated growth profile, or the count-fitted factor kept and named as the fallback |
| **Integration requirements** | each new profile is introduced by the campaign that the change requires, rehearsed on the reference corpus |
| **Validation** | the proposal's Phase 2 gates, quoted: extractor throughput of 150–300 chunks per second on one GPU; more than 95% of evidence completeness kept as the corpus grows past a million chunks; delta projection under 2 seconds for a 5,000-chunk batch. Plus: batch duration does not grow linearly with corpus size (Phase 1 gate); the retrieval gate of Stage 4 still holds on the evaluation set with the scale profiles. [Proposed, PL-110] A growth profile is adopted by the gate and the hold-out of [04 §3.3](services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model). |
| **Main risks** | approximate search changes concept membership in ways counts do not show; corpus-relative caps have ranges, not values; alias merging can harm precision. Each is adopted only on evidence from the retrieval suite. The proposal's sizing of one database node is an estimate until this stage measures it. |

#### Where Stage 5 stands on 2026-12-24

The milestones after M2 took from this stage what a live corpus in several languages needed first: where the models
run, the profiles of a new corpus and their calibration. None of them built a mechanism that keeps a batch's cost
from growing with the corpus, and no gate of the stage has been read at scale. The largest corpus loaded is the
lifelong demonstration's, 48,846 chunks, against the million that the gates name.

| # | Item | State | Where it shows | What remains, and whether it still matters |
|---|---|---|---|---|
| 1 | The extractor's GPU image | built | M-run: one model image for the extractor and the embeddings server (PL-96). Since then each open model also runs on a server of its own behind one address, the recommended placement (PL-122, PL-132) | nothing |
| 2 | Calibration of a growth profile for an embedding model (PL-110) | built in part | the pipeline of [04 §3.3](services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model) and its harness, `tools/topology`; the two profiles it chose, `qwen3-multilingual` and `gemini-multilingual`, centred by script (PL-121); script means that follow a corpus's current rows (PL-131) | the hold-out on a scale sample and the absolute health bounds (G-9): with the scale corpus |
| 3 | The first calibrated `analytics` profile ([Stage 6](#stage-6-communities)) | built in part | `multilingual`, the model stack's default: its values chosen by experiment (PL-121), a bound on the top level's largest share (PL-124), a grain that follows the map's width (PL-128), the entity term's kernel (PL-129) at weight 0 (PL-123, PL-125) | the wanted level sizes, the owner's (A-2); level 1 against document labels as a check of the product (PL-53), today a measure of the harness |
| 4 | `normalised` and `blocked` resolution, and what follows them: `merge` changes, `entity.consolidate`, `redirects`, `cooccurrence` (PL-27) | built in part | inside `exact`: a Cyrillic word is keyed by its lemma, so the case forms of a name are one entity (PL-113). The structural build refuses a `merge` change | suffixes, identifier keys and merging; an alias and a name written in two languages are still two entities. It matters once split entities are shown to cost a reader or the agent (OQ-2 of [its overview](../agent/00-agent-overview.md)) |
| 5 | Adaptive chunker | not built | a second fixed-size profile instead, `multilingual`, 960 characters, held within the extractor's window when a corpus binds it (PL-118) | open; it comes with the parsers, when documents with structure arrive |
| 6 | Language routing of the extractor | not built | one multilingual model reads every language (PL-117): every extractor profile's `routing` is empty and nothing writes a chunk's language | not needed while one model serves; it returns with a model for one language |
| 7 | Automaton projection and the `lexical` retro-projection (PL-29) | not built | the resolver projects a batch's new forms onto every earlier chunk (`scan`) | **first**: the step that sets a batch's pace up to its run, and the gate the stage misses where it was read (below) |
| 8 | `ann` and `sampled` growth modes, the centroid cache | not built | the growth worker refuses a profile that is not `exact`; all five growth profiles are | a growth job is the second step that grows, and the shorter branch so far (below); the [M1 report](../reports/m1-latent-parity.md) puts the need at 4,000 concepts, and the largest run holds 1,200 |
| 9 | The per-corpus vector index and partitions, created at run time (PL-30) | not built | dense search is the exact scan; each partitioned table has its default partition only | needed for search before the map: at 31,869 chunks a warm scan takes 0.46 s and a cold one more than the API's 5 s limit ([M2 report](../reports/m2-prototype-parity.md)); the partitions come with it, and before the first corpus is removed |
| 10 | Document parsers (I-1) | not built | ingestion takes plain text and Markdown | the formats are a product choice, the owner's |
| 11 | Extractor optimisations: precision, runtime | not built | the library's defaults | only against the throughput gate, once the GPU it is read on is named (P-4) |
| 12 | Corpus-relative caps (G-3) | not built | the structural build refuses a mode that is not `absolute` | the weakest case: where it was measured, the proposed scaling was less precise than the cap of 50 (PL-126), and the map's entity term now weighs a general entity down by its kernel instead of dropping it (PL-129) |
| 13 | `reextract`, `rebuild_corpus`; per-batch `reresolve` jobs with kept staging | not built | the coordinator starts four kinds: `regrow`, `reresolve`, `restructure`, `repassport` | matters now: the profiles they would bring exist, and a corpus reaches them only as a new corpus |
| 14 | `reanalyse` | not built | as above | matters now, and is the smallest of the campaigns: the only way a corpus created under `demo` takes `multilingual` |
| 15 | Timers and the running limits of `claim_job` (PL-27) | not built | the timer's rule is written and tested, and the scheduler does not call it; the limits are two columns that no claim reads | timers follow consolidation, their first job type; the limits matter when several corpora share one model server |
| 16 | The measurements: the curves of [11 §8](infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks), the gates below on a scale corpus, the retrieval gate under the scale profiles | not done | the gate corpus, 31,869 passages, has no latent layer; no report holds a curve | needs the scale corpus (P-1) |

**The gates, as far as they were read.** None is claimed: each figure is the nearest one on record.

| Gate | Nearest measurement |
|---|---|
| extractor throughput of 150–300 chunks a second on one GPU | 58 texts a second on the host and 76 in the model image, the parity model on one 8 GB card ([report](../reports/stage3-fresh-extraction.md)); a median of 94 chunks a second a batch through the remote extractor's server, the multilingual model, on the lifelong run ([report](../reports/lifelong-demo.md), "The pace by step") |
| more than 95 % of evidence completeness past a million chunks | not measured; on sets of 8 and of 36 topics the entities over the cap of 50 hold 8–14 % of the links ([04 §12](services/04-graph-ssd.md#12-open-questions-and-decisions), G-3) |
| delta projection under 2 seconds for a 5,000-chunk batch | missed where read: at 31,869 chunks a batch of about 4,000 resolves in under 14 s and builds in under 7 s ([report](../reports/stage4-gate-corpus.md)); on the lifelong run a batch of about 880 chunks resolves in 71 s over 40,000 current chunks |
| batch duration does not grow linearly with the corpus | it does: from a batch's seal to the end of its run a median of 25 s under 10,000 current chunks and 93 s over 40,000, and to the layout 41 s and 223 s |
| hierarchy update under 10 s per 100,000 attractors (Stage 6) | 0.14 s at 387 concepts ([report](../reports/stage6-communities.md)); a whole analytics job, its input's export included, 5.8 s at 1,200 concepts on the lifelong run |
| pre-warming under 40 minutes (Stage 8) | 33 summaries in 17.6 s ([report](../reports/stage8-summaries.md)); under version 3, 15 domains in 23 s ([report](../reports/node-descriptions.md)) |
| expansion p95 under 10 ms (Stage 9) | two hops in about 48 ms on the reference corpus, accepted by the owner for this version; on the gate corpus of 31,869 passages, which has no latent layer, one hop 22–26 ms and two hops 64–73 ms through the proxy ([report](../reports/m2-prototype-parity.md)) |

**What grows, by step.** The lifelong run's job journal, read by step ([report](../reports/lifelong-demo.md), "The pace
by step"), names two costs. Up to the analytics run, entity resolution sets the pace: 4 s a batch under 10,000 current
chunks and 71 s over 40,000, while extraction holds at 9 s and a growth job goes from 9 s to 39 s. After the run, the
concept passports' refresh does: 11 s to 125 s, and the community passports and the layout wait for it. No item of this
stage names that refresh. It is one run on one stack, a batch of about 880 chunks at every size.

[Proposed] **The order this gives to what remains**, for the plan of M3:

1. Bound the resolver's projection (item 7): the automaton or the `lexical` mode.
2. Bound the concept passports' refresh, after reading what in it grows: its share of concepts refreshed a batch, or
   the cost of one. It joins the table above when the owner accepts this order; until then the stage counts sixteen
   items.
3. `reanalyse` (item 14), then `reextract` and `rebuild_corpus` (item 13): existing corpora cannot take the profiles
   that already ship.
4. The vector index with its partitions (item 9).
5. The growth modes (item 8), after reading what in a growth job takes the time, and before a run nears 4,000
   concepts.
6. On a product need only: parsers and the adaptive chunker (items 10 and 5), the merging profiles (item 4), the
   extractor's optimisations (item 11). The caps (item 12) and the routing (item 6) wait for evidence that asks for
   them.
7. With what brings the need: the running limits (item 15) with the first deployment where several corpora share a model
   server, the timers (item 15) with consolidation, which item 4 brings.

What is left of the two calibrations (items 2 and 3) and the measurements (item 16) wait for the scale corpus.

**Needs the owner or the operator:** a scale corpus (P-1), without which no gate stated per million chunks can be
claimed; the GPU on which the throughput gate is read, now that the recommended placement runs the models on servers
of their own (P-4); the acceptance of search and the map reading two vector spaces (G-8) and the absolute health
bounds (G-9); the wanted level sizes (A-2).

### Stage 6. Communities

| | |
|---|---|
| **Objectives** | A hierarchy above concepts with identifiers that survive updates. |
| **Components** | `analytics`; the run policy in `coordinator` |
| **Prerequisites** | Stages 2 and 3 (Stage 5 is not required to start); ADR [0006](adr/0006-community-detection-on-analytical-projection.md); the library check; for M-demo the uncalibrated demo profile (PL-54); for the calibrated profile, a calibration study for weights and resolutions on Stage 5's corpus |
| **Required contracts** | `analytics.detect_communities`; `analytics.run.completed.v1`; `analytics_api.*` |
| **Implementation dependencies** | epochs; `concept_redirects_v1`, created in this stage and empty until consolidation is enabled; `entity_comention_v1` for the health report (PL-52) |
| **Expected outputs** | supergraph construction; detection with warm start; two levels; lineage; health reports; in M-demo the demo profile as the first default: the grid row the owner picked, level-2 resolution 0.5 ([05 §3.1](services/05-analytics-ssd.md#31-analytics-profile); PL-54, PL-77); the first calibrated `analytics` profile, registered with the values the calibration study chose, with Stage 5 ([05 §3.1](services/05-analytics-ssd.md#31-analytics-profile)) |
| **Integration requirements** | epoch → run by policy → run event; a failed run leaves the previous one current |
| **Validation** | [05 §10](services/05-analytics-ssd.md#10-testing-and-acceptance-criteria); the end-to-end row of [09 §11](infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) including the run. Epochs published together are covered by one coalesced run, so the gate asks for a succeeded run on the last epoch; the continuation share after one added batch is measured with one job at a time; the comparison of level 1 with document labels waits for Stage 5's evaluation harness (PL-53). The proposal's Phase 3 gates, measured and reported in M-demo and claimed with Stage 5 (PL-65), quoted: "hierarchy update <10 s per 100K attractors" (measurable only on the scale corpus); "high ID stability between adjacent batches (Jaccard continuation >0.85)", [Proposed] measured between consecutive runs, since communities are recomputed per run |
| **Main risks** | no validated values for the two weights or the resolutions; level sizes are a product decision; the chosen library may lack warm start with a resolution parameter. |

### Stage 7. Passports and reconciliation

| | |
|---|---|
| **Objectives** | Every concept and community is described without an LLM, and descriptions follow the graph and the communities as they change. |
| **Components** | `description` (worker; passports and reconciliation only) |
| **Prerequisites** | Stage 6; ADR [0009](adr/0009-model-relationship-and-reconciliation-scope.md), accepted 2026-12-07: reading C, the description service (PL-50) |
| **Required contracts** | `description.refresh_concepts`, `description.refresh_communities`; `description.passports.updated.v1`; `description_api.passports_v1`; `description_api.summaries_v1`, with its reconciliation half (PL-58) |
| **Implementation dependencies** | `epoch_changes_v1`, `lineage_v1` |
| **Expected outputs** | term statistics, entities and representative chunks per node; the reconciliation tables of [06 §7](services/06-description-reconciliation-ssd.md#7-processing-logic-and-state-transitions) implemented and tested; `summaries` and `summaries_v1` exist and the default summary profile is registered, but no summary is generated before Stage 8 (PL-58) |
| **Integration requirements** | epoch → concept passports; run → community passports |
| **Validation** | [06 §10](services/06-description-reconciliation-ssd.md#10-testing-and-acceptance-criteria), criteria 1 (read as PL-58 states), 2 and 5, with the resilience run compared on the counts PL-53 names; the proposal's Phase 4 gate for this part: every node has a readable passport right after its batch |
| **Main risks** | per-language tokenisation; "readable" is a judgement, reviewed on a sample. |

**M4 ends here**: a labelled hierarchy with no LLM in the system.

### Stage 8. Summaries

| | |
|---|---|
| **Objectives** | LLM summaries: pre-generated for the top of the hierarchy, on demand elsewhere. |
| **Components** | `llm-gateway` (chat, streaming); `description` (API, generation, pre-warming); a chat model server or a hosted provider: in M-demo, Claude Haiku through the Anthropic API behind the gateway (PL-62) |
| **Prerequisites** | Stage 7; a deployed chat model or a provider's key; decisions L-2 and L-5 of [08 §12](services/08-llm-gateway-ssd.md#12-open-questions-and-decisions), decided for chat on 2026-12-07 (PL-62); a prompt with a reviewed sample (D-2) |
| **Required contracts** | the gateway's chat operation; `POST .../summary`; `description.prewarm`; `description.summaries.generated.v1`; `description_api.summaries_v1` |
| **Implementation dependencies** | the gateway's chat capability can be built any time after Stage 1 |
| **Expected outputs** | the generation step; the summary state machine; staleness by membership shift |
| **Integration requirements** | run → passports → pre-warm; request → stream → cache |
| **Validation** | [06 §10](services/06-description-reconciliation-ssd.md#10-testing-and-acceptance-criteria), criteria 3 and 4, and [08 §10](services/08-llm-gateway-ssd.md#10-testing-and-acceptance-criteria); the proposal's Phase 4 gates, measured and reported in M-demo and claimed with Stage 5 (PL-65), quoted: pre-warming under 40 minutes; time to first token under 0.5 seconds and a complete summary in 3–5 seconds under concurrent load |
| **Main risks** | GPU capacity shared between extraction, embeddings and chat; text quality; the staleness threshold decides cost. |

### Stage 9. The Mind Map

| | |
|---|---|
| **Objectives** | The interactive map with semantic zoom. |
| **Components** | `navigation` (map endpoint, layout worker); the web application |
| **Prerequisites** | Stages 4 and 7; Stage 8 is optional (the map is usable with passports alone; summaries improve it); the identity provider (O-5, due at Stage 4 for any shared environment) |
| **Required contracts** | `GET /map`; `navigation.build_layout`; `navigation.layout.built.v1` |
| **Implementation dependencies** | runs, and lineage for the successors of a retired community (PL-60) |
| **Expected outputs** | layouts per run; the web application (static files drawn on Canvas 2D, PL-61); the pilot measurement of relational expansion |
| **Integration requirements** | run → community passports → layout → the map switches run and layout together |
| **Validation** | [07 §10](services/07-navigation-ssd.md#10-testing-and-acceptance-criteria), criteria 3 to 5 and the end-to-end path; the proposal's Phase 3 gate for expansion, quoted: p95 under 10 ms (in M-demo reported at the SQL level on the reference corpus and claimed with Stage 5, PL-65); a review of layout readability on real data |
| **Main risks** | layout quality and stability have no automatic test; renderer limits at the lowest level. The pilot missed the expansion gate (two hops, p95 about 48 ms at the SQL level against 10 ms); the owner accepted that time for this version (2026-12-09, [Stage 9 report](../reports/stage9-mind-map.md)), so ADR [0010](adr/0010-graph-navigation-and-visualisation.md) stands and the number stays a Stage 5 claim (PL-65). |

### Stage 10. Hardening and end-to-end validation

| | |
|---|---|
| **Objectives** | The system is operable: secured, observed, recoverable, rehearsed. |
| **Components** | all; the production platform |
| **Prerequisites** | M3 and M5; the operator's platform, identity provider, secret store and recovery objectives (P-2, P-3 in [11 §11](infrastructure/11-deployment-operations-ssd.md#11-open-questions-and-prerequisites)) |
| **Required contracts** | none new |
| **Expected outputs** | deployment files for the chosen platform; dashboards and alerts; run books; a rehearsed restore; each campaign kind rehearsed; consolidation of concepts enabled or explicitly deferred |
| **Integration requirements** | the full path, upload to map, on the production platform |
| **Validation** | [11 §10](infrastructure/11-deployment-operations-ssd.md#10-testing-and-acceptance-criteria) in full |
| **Main risks** | document-level access control (C-1) is not in this version; adding it later is a cross-cutting change to every read contract. |

---

## 4. Relation to the brief's provisional order and to the proposal's phases

| Brief (provisional) | Here | Why it moved |
|---|---|---|
| 1 Foundations and contracts | Stage 0 | — |
| 2 Ingestion and chunking boundary | Stage 1 | — |
| 3 Entity extraction and resolution | Stage 3 | the latent layer comes first: it has fewer new parts and proves incremental application |
| 4 Graph construction and incremental updates | Stages 2 and 3 | split by layer; each layer is validated on its own |
| 5 Workflow coordination | Stage 0 | every stage after it runs on jobs and events, so it cannot come fifth |
| 6 Community detection | Stage 6 | — |
| 7 Model relationship reconciliation | Stage 7 | — |
| 8 LLM gateway | Stage 1 (embeddings), Stage 8 (chat) | ingestion needs embeddings from the start; chat is needed only for summaries |
| 9 Navigation and visualisation | Stage 4 (API, search), Stage 9 (map) | the read API is the only way to run the retrieval gate; the map needs the hierarchy |
| 10 Deployment, observability, validation | Stage 10, with observability conventions applied from Stage 0 | — |

| Proposal phase | Here | Difference |
|---|---|---|
| 1 Persistent core, removal of the quadratic step | Stages 0–4 | the approximate index for concept relations is moved to Stage 5, so that Stage 2 can be an exact port |
| 2 Extractor scaling, name layer, adaptive chunker | Stage 5 | — |
| 3 Communities, in-database graph engine | Stage 6; expansion pilot in Stage 9 | the graph engine is not adopted unless the pilot requires it |
| 4 Map and on-demand summaries, query router | Stages 7–9 | answer synthesis is the agent's, increment A5 ([ADR 0012](adr/0012-question-answering-agent.md)); no query router is scheduled |

---

## 5. Decisions and inputs needed, by stage

| Needed before | Item | From |
|---|---|---|
| Stage 0 | ADRs 0001, 0002, 0003, 0011, accepted 2026-12-04 (the extension spike remains a Stage 0 exit check of 0002) | owner |
| Stage 1 | ADR 0008 (accepted 2026-12-04); before any non-fixture corpus: the embedding model and centring rule (O-2) and whether corpus text may go to a hosted embedding endpoint (L-5) | owner, operator |
| Stage 2 | ADRs 0005, 0007 (accepted 2026-12-04) | owner |
| Stage 3 | ADR 0004 (accepted 2026-12-04); the models that may run (decided 2026-12-06: the extractor's model and the evaluation's embedding model, locally; M2 calls no LLM) | owner |
| Stage 4 | ADR 0010 (accepted 2026-12-04); the gate's measures, decided 2026-12-06: the Wikipedia measure is expansion parity on the reference corpus (IM-40), and "zero regression" on MuSiQue is no significant regression ([Stage 4](#stage-4-read-path-v0-and-the-retrieval-gate)); a BM25 score in SQL or a BM25 extension (O-3), decided 2026-12-07 after the lexical spike: a BM25 score in SQL (PL-42); identity provider for any shared environment (O-5; M2 has none, and its proxy carries fixed development identities); document-level access (C-1), decided 2026-12-06: corpus-level access only in this version (PL-37) | owner, operator |
| Stage 5 | a scale corpus (P-1); GPU inventory (P-4); the wanted level sizes (A-2); [Proposed, PL-110] the absolute health bounds (G-9) and the acceptance of search and the map reading two vector spaces (G-8), whose transform is built ([04 §3.3](services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)) | owner, operator |
| Stage 6 | ADR 0006 (accepted 2026-12-04; the library check remains); in M-demo the demo profile's default, picked from the Stage 6 gate's grid (PL-54): decided 2026-12-08, level-2 resolution 0.5 (PL-77); wanted level sizes for the calibrated profile (Stage 5) | owner |
| Stage 7 | ADR 0009 (the meaning of "Model Relationship and Reconciliation"), accepted 2026-12-07: reading C, the description service (PL-50) | owner |
| Stage 8 | chat model and L-5 for chat, decided 2026-12-07: Claude Haiku through the Anthropic API, so summary contexts go to a hosted provider, and a corpus whose text may not leave binds no `summary` profile (PL-62); the provider's key; a second provider, decided 2026-12-28: a router with a model of open weights, chosen by a switch, with which a new corpus has an agent too (PL-188) | owner, operator |
| Stage 10 | platform (O-4); recovery objectives (P-2) | operator |
| increment A5 | whether question answering is in scope (O-6), decided 2026-12-25: yes, as an agent ([ADR 0012](adr/0012-question-answering-agent.md)); before a corpus binds an `agent` profile, the route's chat model (AG-9 of [`docs/agent`](../agent/README.md)), decided 2026-12-26 on the gate's measurements: `claude-haiku-5-5` | owner |

---

## 6. Recommended first milestone

**M1: latent parity on the production core (Stages 0 to 2).**

Why this one:

- It exercises the whole skeleton (contracts, coordinator, jobs, events, profiles, an ordered stage, epochs) with a
  single algorithm that already exists and has exact reference numbers.
- It retires the largest architectural uncertainty first: that the order-dependent growth engine can run
  incrementally against a database and still reproduce a replay.
- It needs no GPU and no LLM, and no product decision beyond the ADRs below: the parity run uses the imported
  vectors, so O-2 and L-5 are needed only before a non-fixture corpus.
- Its gate is unambiguous: the concept, membership and relation counts of the prototype after each of eight batches.

Prerequisites:

1. ADRs 0001, 0002, 0003, 0005, 0007, 0008 and 0011, accepted by the owner on 2026-12-04.
2. The prototype's reference artefacts (the journal of the 40-document corpus and its run report) available as
   fixtures, and a working prototype environment to produce a fresh reference run.
3. A development PostgreSQL with a vector extension.
4. An embedding endpoint behind the gateway for the upload path's end-to-end test (the parity run itself uses the
   imported vectors).

Not needed for M1: the BM25 decision, a scale corpus, the answer on ADR 0009, any model server for chat.

The implementation plan of M1, with its work packages and gates:
[`docs/plans/m1-latent-parity.md`](../plans/m1-latent-parity.md).

**M2: prototype parity (Stages 3 and 4)** follows M1. Its implementation plan, with its work packages, its gates and
the owner's decisions of 2026-12-06 (the models that may run, the measures of the retrieval gate, IM-40 among them,
and C-1; section 5): [`docs/plans/m2-prototype-parity.md`](../plans/m2-prototype-parity.md). Its gate, passed:
[`docs/reports/m2-prototype-parity.md`](../reports/m2-prototype-parity.md).

**M-demo: upload to map (Stages 6, 7, 9 and 8)** follows M2, before M3 (owner, 2026-12-07): the end-to-end path
first, the scale mechanics after it. Its implementation plan, with its work packages, its gates and the owner's
choices (the chat model, ADR 0009, the corpora, the renderer, the demo profile):
[`docs/plans/mdemo-upload-to-map.md`](../plans/mdemo-upload-to-map.md). Its gate, passed:
[`docs/reports/mdemo-upload-to-map.md`](../reports/mdemo-upload-to-map.md).

**M-run: clone to map** follows M-demo, before M3 (owner, 2026-12-10; PL-95). It adds no stage and takes one item
from Stage 5, the extractor's GPU image (PL-96): the models run inside the Compose project from files fetched beforehand, a person starts a load from the page, the page
takes the design the owner chose, and the summaries' prompt answers M-demo's gate (PL-102). Its implementation plan,
with its work packages, its gates and the owner's choices (the demo list, summaries only with a key, the documents
that stay, the request budget, the design): [`docs/plans/mrun-clone-to-map.md`](../plans/mrun-clone-to-map.md). Its
gate, passed: [`docs/reports/mrun-clone-to-map.md`](../reports/mrun-clone-to-map.md).

---

## 7. Risks across stages

| Risk | Where it bites | Handling |
|---|---|---|
| Parity cannot be reached exactly because of numeric differences | Stage 2 | compare against a fresh prototype run on the same environment; if counts still differ, compare assignments batch by batch to find the first divergence before accepting any tolerance |
| No scale corpus | Stage 5 and every proposal gate stated per million chunks | named as a prerequisite (P-1); without it M3 cannot be claimed |
| A batch's time grows with the corpus | Stage 5: measured, a batch of about 880 chunks reached the map in 41 s under 10,000 chunks and in 223 s over 40,000 | the two steps that grow most are named first in [Stage 5's order](#where-stage-5-stands-on-2026-12-24) |
| The proposal's estimates do not hold on real hardware | Stage 5 | each has a reconsideration trigger in ADR 0002 |
| Parameters without validated values (caps, weights, resolutions, staleness) | Stages 5, 6, 8 | each is a profile parameter, calibrated in its stage; none is hard-coded |
| The meaning of "Model Relationship and Reconciliation" differs from the reading taken | Stage 7 | ADR 0009; the cost of a different answer is bounded |
| Scope growth into question answering | after Stage 9 | in scope since 2026-12-25 as a service of its own ([ADR 0012](adr/0012-question-answering-agent.md)): what of it the other services gained was built for the map as well, and no stage waits for it |
| Access control per document | all read contracts | decided early: corpus-level access only in this version (C-1, 2026-12-06) |
