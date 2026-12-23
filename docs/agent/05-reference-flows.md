# 05. Reference Flows

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | Five kinds of question walked through the tools; what the walk shows about the design; how the agent is judged |
| **Depends on** | [Toolset](01-toolset-ssd.md), [Descriptions](02-node-descriptions-ssd.md), [Memory](03-working-memory-ssd.md), [Runtime](04-agent-runtime-ssd.md) |

Evidence tags as in the [Overview](00-agent-overview.md). An untagged statement is [Proposed].

---

## 1. Purpose

A tool set is right when the questions it was made for can be answered with it in few steps and without a tool made
for one question. This document walks the six families of
[Overview §8](00-agent-overview.md#8-what-the-agent-is-for) through the nine tools, call by call. The walks are the
design's test on paper, the scenarios of its acceptance, and the examples the system prompt's wording was checked
against.

No flow is a script. The model chooses its calls; a flow shows that a short path exists and what each step returns.

---

## 2. How to read a flow

- A reference such as `community:7` or `entity:5512` is invented. No flow names a subject.
- A step is one reply of the model; calls listed in one step are issued together and run in parallel
  ([Runtime §7.6](04-agent-runtime-ssd.md#76-tool-execution)).
- A scope is written short: `in community:7 ∧ mentions {5512, 871}` stands for
  `{"all": [{"in": ["community:7"]}, {"mentions": ["entity:5512", "entity:871"]}]}`
  ([Toolset §4](01-toolset-ssd.md#4-the-scope)).
- Step 0 of every flow is the opening the loop provides: the question, the corpus card (the top level of the map with
  each domain's size, entity counts, terms, leading names and document titles, and its title and lead once it is
  described; in a briefer form where the profile's bound is small), the workspace's index and the plan
  ([Runtime §7.4](04-agent-runtime-ssd.md#74-context)).

---

## 3. Sweep: the entities of one type, domain by domain

**The question, in general form:** "What does the corpus say about the entities of type T: which are they, where,
and how are they connected?" over a corpus of thousands of documents.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | per domain: `size` and `entity_counts[T]` | — |
| 1 | `notes str_replace plan.md` | — | the domains where T is dense, in the order to visit: by the `density` of T in `entity_counts` |
| 2 | `describe community:7`; `map parent=community:7`; `facet in community:7, by entity, labels [T]` | what the domain is about; which of its communities hold T; the names of type T, the domain's own first, with their chunks, `of_item` and status | — |
| 3 | `facet in community:7 ∧ mentions {top names}, by document`; `facet in community:7 ∧ mentions {top names}, by entity` | the documents that carry those names here; what other names occur with them | — |
| 4 | `read in community:7 ∧ mentions {top names}, refs [the 3 leading documents]` | those documents' parts that lie in the domain and mention the names, as extracts | — |
| 5 | `neighbors community:7, BRIDGES`; `facet mentions {the domain's own names}, by community, level 2`; `notes create nodes/community-7.md`; `notes create findings/…`; `notes str_replace plan.md` | the domains that border this one; the domains that hold a large part of the same names | what this domain says about T, each statement with its chunk; the names to follow; the domain marked: found, or looked and found nothing |
| 6… | steps 2 to 5 for the next domain, chosen from step 5's results | | |
| last | the answer | per domain: what was found, with sources; the names that cross domains; the domains where nothing was found; the domains the plan still lists as not visited | notes used become `stable` |

What makes it work:

- **Step 0 costs nothing**: the passports' entity profiles
  ([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)) already say where T is.
- **Step 2's `of_item`** separates the names that live in this domain from those that pass through it: a name with
  most of its chunks here belongs to the domain's story; a name with a small part here is a link to elsewhere, which
  step 6 follows.
- **Step 4 reads one scope's text**, not whole documents: `read` cuts each document to its chunks inside the domain
  that mention the names.
- **Step 5 chooses the next domain by evidence** (shared names, bridges), which is "moving along the chain", not by
  the list's order alone. It asks for that evidence in the reply that writes the domain's notes: the loop runs a
  reply's graph calls together and its note writes after them
  ([Runtime §7.6](04-agent-runtime-ssd.md#76-tool-execution)), so writing down costs no step of its own.
- **A name is followed by how much of it lies elsewhere, not by its presence.** [Measured] One of a domain's eight
  leading names occurs in a median of 13 to 15 of the 19 other domains, under any order and with hub entities left
  out ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)): "the name occurs there"
  selects nothing. The next domain is one that holds a large part of a followed name, which `facet` gives as the
  name's count there. A name spread over the whole map is followed only together with a second name or with words.
- **The type is the extractor's.** An entity carries the type of its first mention, and some mentions carry another
  (limit L5). Where the types are a corpus's own and less sure, the sweep of section 3.1 runs beside this one with
  the type's name as its subject, and the domains the two name are compared.

The arithmetic: four model steps per domain (2 to 5), and two for the plan and the answer. A budget of 40 steps covers
nine domains in one turn. A corpus of forty domains where T matters in most of them is answered over several turns of
one session, each starting from the plan, or by workers per domain if that proves too slow (AG-8). The flow says which
domains it did not reach; it never implies it read them.

### 3.1 The same sweep for a subject that has no name

**The question, in general form:** "What does the corpus say about S?", where S is a condition, a process or a kind
of event that no entity type names.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | the domains | — |
| 1 | `find_nodes query=S`; `find_nodes query=S, level 2` | the topics nearest S, each with its community and domain; the domains by their best topic | — |
| 2 | `facet in {the leading topics}, by community, level 2`; `facet in {the leading topics} ∧ text {stems of S}, by document`; `notes str_replace plan.md` | how those topics' chunks spread over the domains; the documents that use S's words inside them | the domains to visit, in order |
| 3 | `read in community:7 ∧ in {the leading topics}, refs [the leading documents]`; `facet in community:7 ∧ in {the leading topics}, by entity` | the passages; the names that occur there | — |
| 4 | `notes create findings/…`; `notes str_replace plan.md`; step 3's calls for the next domain | — | what this domain says about S, with chunks; the domain marked |
| 5… | step 4 for each further domain | | |
| last | the answer | per domain: what was found, with sources; where it looked and found nothing; what it did not reach | notes used become `stable` |

What differs from the sweep by type:

- **The way in is `find_nodes`**, which ranks topics by meaning. It reaches S in every language of the corpus, and
  most topics hold passages in more than one
  ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)), so the step across languages is
  the graph's, not the model's.
- **The `text` clause narrows, it does not find.** It keeps the chunks that use S's own words where a topic is
  broader than S, and reaches one language's words only. A document count with it and without it says which.
- **One model step per domain after the first**, since a domain's notes and the next domain's reading share a reply.

### 3.2 The same sweep for a broad question

**The question, in general form:** "How does the corpus treat Q: what does each part of it say, and where do the
parts connect?", where Q is a question that no single passage answers and that touches many domains.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | the domains, each with what its card says | — |
| 1 | `find_nodes query=Q, level 2`; `notes str_replace plan.md` | the domains by their best topic for Q | the domains to ask, in order; the others listed as not visited |
| 2 | one `search query=Q, mode bridge, scope in community:<d>, reach corpus` for each of the leading domains, all in this step | per domain: its own best chunks for Q; and, marked `in_scope: false`, the chunks elsewhere that its names lead to | — |
| 3 | `read` the leading chunks of each domain; `facet in {the chunks returned outside their scope}, by community, level 2`; `neighbors community:<d>, BRIDGES` for the domains that answered | the passages; the domains the bridges point into; the domains that border those that answered | — |
| 4 | `notes create findings/…` per domain; `notes str_replace plan.md`; for a domain that step 3 named and step 1 had not: `describe` it, or `map parent=` it, and `search` in it as in step 2 | what that domain is, written on request; its best chunks for Q | what each domain says about Q, with its chunks; what joins two domains, with the chunk that shows it; each domain marked |
| 5… | steps 3 and 4 until no new domain is named | | |
| last | the answer | per domain: what it says, with sources; what connects the domains; where it looked and found nothing; what it did not reach | notes used become `stable` |

What differs from the two sweeps above:

- **Down the map, then across it.** Steps 0 and 1 go down: the card and `find_nodes` choose the domains, and
  `map parent=` or `describe` goes one level deeper only where a domain is entered. Steps 2 to 4 go across, on three
  kinds of evidence that an answer continues elsewhere: a bridge result outside its scope, a `BRIDGES` neighbour,
  and a name two domains share.
- **One step asks every domain.** The scoped searches do not depend on each other and run together
  ([Runtime §7.6](04-agent-runtime-ssd.md#76-tool-execution)). Each domain answers with its own ranking: a domain
  whose best chunk for Q would stand far down the corpus's list still returns it. One unscoped search for a broad
  question returns the one or two domains that speak of it most, and the rest of the answer is never seen.
- **`reach: corpus` makes each search a probe outwards as well**: the seeds are the domain's, the bridges may land
  anywhere, and `in_scope: false` marks where they did ([Toolset §5.3](01-toolset-ssd.md#53-search)).
- **Descriptions on demand.** `describe` is called for the domains the agent goes into, one model call each, and
  what it writes is cached for the next question
  ([Descriptions §5.4](02-node-descriptions-ssd.md#54-the-cost-of-a-cold-node)). A cold map costs the sweep nothing in
  advance: step 0's card is read from passports.

Eight domains are asked in one step, so a first pass over eight domains is about six model steps.

---

## 4. Profile: one named entity

**The question, in general form:** "What is known about N: where does it occur, with what is it connected, and in
which documents?"

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | — | — |
| 1 | `find_entities name=N`, without a type (and each other spelling the question gives) | the candidates: entities whose forms match, with label, status and degree | — |
| 2 | for each candidate: `facet mentions {candidate}, by community, level 2`; `facet mentions {candidate}, by entity, labels [its type], order of_item`; and once: `facet text {N's words} ∧ not mentions {the candidates, link any}, by community, level 2` | where each occurs on the map; the names of the same type that occur almost only beside it; where N's words stand and no link was made | — |
| 3 | `notes create entities/<slug>.md` | — | which candidates are taken together and why (same domains, same company of names); which are another thing with the same name; whether the words add passages, and so the scope the rest works on |
| 4 | `facet mentions {taken}, by entity`; `facet mentions {taken}, by label`; `facet mentions {taken}, by community, level 1`; `facet mentions {taken}, by document` | what occurs with N, by name and by type; the communities and the documents that carry it | — |
| 5 | `describe` the two or three nodes that hold most of N's chunks | what those parts of the corpus are about | — |
| 6 | for the strongest co-occurring names: `facet mentions {taken} ∧ mentions {other}, by document`, then `read` that scope | the passages where both occur: what the text says the link is | `findings/…` per link, with chunks |
| 7 | `search query="N <the aspect asked>", scope mentions {taken}` (if the question asks for an aspect) | the passages about that aspect among N's chunks | a finding |
| last | the answer | the forms taken together; the parts of the corpus N occurs in, described; the connected names by type, each with what the text says and where; the documents | the entity note becomes `stable` |

What makes it work:

- **Steps 1 to 3 are the alias decision, made in the open.** Under the `exact` resolution profile a spelling is an
  entity [Existing] ([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)). The agent groups by
  evidence and writes the grouping down; the answer states it.
- **Step 2 also looks for the spellings nobody asked about.** `find_entities` matches words, so a form in another
  script, an abbreviation or a different spelling is out of its reach. A name of the same type whose chunks lie
  almost wholly among the candidate's (a high `of_item`) is more often another form of it than a companion; the model
  checks each with `find_entities` and by where it occurs before taking it in. It is a lead, not a rule, and what it
  misses is limit L2.
- **The link is chosen per name.** For a name of several words the model may read `link: any`, which adds the chunks
  where the form stands and the extractor marked nothing; for a one-word name it keeps `mention`
  ([Toolset §5.4](01-toolset-ssd.md#54-find_entities)).
- **Step 2 checks the entity against the text.** An extractor overlooks mentions, and a form it never marked has no
  entity at all. The third call counts the chunks that hold N's words and are linked to none of the candidates. If
  they are few beside the links, the entity holds the passages. If they are not, `{taken}` in the later steps
  becomes "linked to the candidates, or holding the words", one scope with an `any` clause
  ([Toolset §4.1](01-toolset-ssd.md#41-grammar)), and the answer says that part of it rests on words and not on
  the entity. The candidates are looked up without a type for the same reason: a type given wrongly at an entity's
  first mention would hide it.
- **"Occurs in two separate parts of the corpus" is step 2's result read directly**: two domains with a share each,
  and step 5 says what each is.
- **Step 4's `of_item`** separates a name that occurs almost only with N from one that occurs everywhere.
- **Step 6 reads before it claims.** Co-mention says two names share a chunk, never what joins them
  ([Overview §5.1](00-agent-overview.md#51-graphrag)); the link's nature comes from the text and carries its chunk.

About seven model steps.

---

## 5. Overview, focused question, follow-up

### 5.1 Overview

**"What is in this corpus?"** or **"What is this domain about?"**

| Step | Calls | Gives |
|---|---|---|
| 0 | opening | every domain's title, lead, size and entity counts |
| 1 | `describe` the largest domains, or `map parent=` and `describe` for one domain's communities | their descriptions, with what joins their parts and how much of each the described parts cover |
| last | the answer | the domains by size, each in a few sentences citing its node; for one domain, its communities |

One or two steps. The domains are described in advance by default, so the top level costs no generation; a
community below is described when it is asked for, in one model call, and is cached for the next question. This is
the question GraphRAG's global search answers by a map-reduce over reports [Reference]. Here the reports' place is
taken by descriptions written once from a node's parts, so the agent reads the top level instead of reducing the
whole.

### 5.2 Focused question

**A fact that sits in a few chunks.**

| Step | Calls | Gives |
|---|---|---|
| 1 | `search query=…, mode bridge` | ranked chunks with snippets and documents |
| 2 | `read` the leading chunks; `facet in {those chunks}, by community` | the passages in full; where on the map they sit |
| last | the answer | the fact with its chunks; or that the corpus does not hold it |

Two steps. It is plain retrieval with a placement, and the baseline of section 7 is this flow without the loop. If the
agent does no better than the baseline here, a focused question should be answered by search and one model call.

### 5.3 Follow-up

**A further question in the same session.**

| Step | Calls | Gives |
|---|---|---|
| 0 | opening: the index lists the earlier notes | — |
| 1 | `notes view` the note the question touches | the earlier finding, its sources and its `scope` |
| 2 | `search` or `read` with that scope, narrowed | what the earlier turn did not read |
| last | the answer | cites the earlier note's sources and the new ones |

The earlier turn's messages are gone; the notes carry it. A note's `scope` is what lets step 2 continue where the
earlier turn stopped.

### 5.4 Chain: from one thing to what other documents tie to its parts

**The question, in general form:** "Item X has parts. Which organizations do the documents tie to those parts, and
what detail does the text give for each of them?" The parts are words and designations in the text, not entities,
and the detail (a number, an address, a date) is plain text too. Only the organizations are entities. X is described
in one group of documents and the organizations stand in another.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | — | — |
| 1 | `find_nodes query="X"`; `search query="X and its parts"` | the topics where X is described; the leading passages | — |
| 2 | `read` those passages, or `read in {the topic} ∧ text {X}` | the list of parts: names and designations | `plan.md`; `findings/x-parts.md`: the parts, with their chunks |
| 3 | `facet text {the parts, up to 20}, by community, level 2`; the same `by document`; the same `by entity, labels [organization]` | where the parts are named outside X's own domain; the documents; the organizations that share a passage with a part | — |
| 4 | `facet in {those documents}, by entity, labels [organization]`; `read in {those documents} ∧ text {the parts}` | the organizations of those documents, wherever in them they stand; the passages that name the parts | `findings/x-table.md`: a row per part, with its document and chunk |
| 5 | per document that matters: `read in {the document} ∧ mentions {the organization}` | what the text says the organization is to the part | the rows gain the organization and the chunk that says so; a part with none is marked |
| 6 | `search query="<the detail>", scope in {those documents}`; `facet mentions {the organizations, link any}, by document`, then `read` the smaller sets | the passages that hold the detail, in the same documents or wherever else the organization stands | the rows gain the detail and its chunk |
| last | the answer | the table; the parts that no document outside names; the organizations with no detail found | the table note becomes `stable` |

What makes it work:

- **The chunk and the document are the hinge, not the entity.** Nothing in the graph says that a part belongs to X,
  or that an organization answers for a part (L4). The chain is walked through sets of chunks: the passages that
  hold the parts' words, the documents those passages are in, the organizations those documents name.
- **Step 4 is the bridge through the document.** A long document names an organization once, at its start, and
  lists parts pages later: no chunk holds both, and step 3's count by entity misses the pair. Counting by document
  first, then asking what those documents name, finds it. The `own` order leads with the organizations that live in
  these documents and not with one that every document of the corpus names
  ([Toolset §5.5](01-toolset-ssd.md#55-facet)).
- **Sharing a document is a lead.** Step 5 reads before a row is written: which of a document's organizations is
  tied to which part is in the text and nowhere else.
- **One note grows by a row** ([Memory §5](03-working-memory-ssd.md#5-a-note)). The answer is a table, and it is
  built in the note as each row is confirmed, so a hand-off or a budget's end loses nothing of it.
- **A designation is matched as it is written** ([Toolset §4.2](01-toolset-ssd.md#42-belonging)). A part named by a
  code with marks goes into the `text` clause as it stands; the same code written in another way is another item.
- **The detail is read, not searched for as a kind.** No tool finds "every number of this form". Step 6 narrows by
  place (the same documents, the organization's passages) and reads. Where an organization's passages are few they
  are read whole: a word that would narrow them, such as a column's heading, often stands in another chunk than
  the row.

About eight model steps for up to 20 parts. A longer list is taken 20 at a time, steps 3 to 6 repeated, with the
table note carrying the result from one batch to the next.

---

## 6. What the walk shows

### 6.1 Coverage

| Tool | Sweep | Profile | Overview | Focused | Follow-up | Chain |
|---|---|---|---|---|---|---|
| `map` | ● | | ● | | | |
| `describe` | ● | ● | ● | | | |
| `search` | ● (by question) | ● | | ● | ● | ● |
| `find_entities` | | ● | | | | |
| `find_nodes` | ● (by subject, by question) | | | | | ● |
| `facet` | ● | ● | | ● | | ● |
| `read` | ● | ● | | ● | ● | ● |
| `neighbors` | ● | | | | | |
| `notes` | ● | ● | | | ● | ● |

Every tool is used by at least one flow and no flow needs a tenth. The chain adds none: it is `facet` and `read`
over three kinds of scope (words, documents, entities). `facet` carries the two long flows: remove it and
each would need four special tools (names of a type in a node, documents of an entity in a node, nodes of an entity,
names beside an entity).

### 6.2 Limits the walk found

| # | Limit | Consequence | Where it is taken up |
|---|---|---|---|
| L1 | A sweep of a large corpus does not fit one turn. | Several turns, or workers. | AG-8; [Runtime §11](04-agent-runtime-ssd.md#11-implementation-considerations) |
| L2 | Aliases are separate entities, and the agent's grouping is a judgement. | A profile may miss a spelling nobody asked about. | OQ-2 of the [Overview](00-agent-overview.md#11-open-questions) |
| L3 | A type's `density` counts its mentions per chunk, not the chunks that hold it. | A few chunks full of names read like many chunks with one each; `facet` by `label` gives the exact chunks. | [Toolset §5.1](01-toolset-ssd.md#51-map) |
| L4 | A link between two entities has no stored meaning. | Every link costs a `read`. | by design (K3); [Overview §5.1](00-agent-overview.md#51-graphrag) |
| L5 | An entity's type is the label of its first mention. | A name typed wrongly once is counted under that type everywhere. [Measured] On one corpus 2.0 % of the entities have mentions of more than one type, and 2.8 % of the mentions carry another type than their entity's ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)); a corpus with types of its own may differ. The flows look a name up without a type and back a sweep by type with a sweep by subject. | OQ-1 of the [Overview](00-agent-overview.md#11-open-questions) |
| L6 | No tool filters by time or by a document's metadata. | "What changed after a date" goes through `search` wording only. | TQ-3 of the [Toolset](01-toolset-ssd.md#12-open-questions) |
| L7 | A description covers three parts of a node: about half of a community's memberships on the measured corpus, and under half of a domain's. | An overview says what it did not describe; the agent must `map` the node to see the rest, or ask `find_nodes` with `parent` for a subject inside it. | NQ-1 of [Descriptions](02-node-descriptions-ssd.md#12-open-questions) |
| L8 | A `text` clause matches the beginnings of words, in the language they are written in. | A subject is found across languages by `find_nodes` and `search`; its words only narrow. | [Toolset §4.2](01-toolset-ssd.md#42-belonging) |
| L9 | `find_nodes` ranks by a question's vector, which is not yet shown to land where the answer lies. | Until measured, a subject sweep also runs `search` and compares the domains the two name. | TQ-6 of the [Toolset](01-toolset-ssd.md#12-open-questions) |
| L10 | A node described before its parts is written from their passports. | Its text says less about those parts than it would after they are described; it then reads `upgradable`, the next pre-warm rewrites it, and `describe` with `refresh` does so at once. | NQ-10 of [Descriptions](02-node-descriptions-ssd.md#12-open-questions) |
| L11 | The entity layer is not the text: mentions are overlooked, and a name's presence in a domain selects little. | A profile checks its entity against the words; a sweep follows names by their counts. Both cost a call, and neither proves completeness. | [Toolset §4.1](01-toolset-ssd.md#41-grammar); sections 3 and 4 |
| L12 | Two things a document ties together need not share a chunk. | A count of the chunks that hold both misses the pair. The chain counts by document and then looks inside, two calls, and reads before it states the tie. | section 5.4; the system text ([Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop)) |
| L13 | A `text` clause holds 20 items and meets a designation only as it is written. | A long list is taken in batches. A code written in two ways is two items, and a way the model has not seen is missed. | [Toolset §4.2](01-toolset-ssd.md#42-belonging); TQ-9 |
| L14 | A detail that is plain text (a number, an address) has no entity and no kind to search by. | It is found by reading passages narrowed by place. A detail far from every narrowing word or name is missed; the answer says for which items none was found. | section 5.4 |
| L15 | On a model with a small window a flow is cut into contexts of a few steps each. | Steps are spent on hand-offs, and one step returns a few passages. The flows are run at each window size a profile is offered for. | [Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window); RQ-6 |

---

## 7. How the flows are judged

The specification's rule for any claimed improvement is a control and a paired comparison [Existing] (K8,
[00 §7](../ssd/00-system-architecture-overview.md#7-key-architectural-constraints)). The agent is held to it.

### 7.1 Corpora

| Corpus | Use |
|---|---|
| **A planted corpus**, generated: documents assembled from neutral filler text into which known facts are planted: entities of each type with invented names, placed in known documents; pairs that co-occur in known chunks; names that cross known groups of documents; a name with two spellings; two things with one name; a subject carried by passages that hold no planted name, in two languages; a question answered in parts by several known groups of documents, two of the groups joined by a planted name; an item whose parts are listed in one document and named, without the item, in documents of another group, where each such document names an organization in another of its passages and gives a detail of it as plain text, one part being a designation with marks | exact scoring: for every question the expected names, documents and chunks are known |
| **The reference corpus** [Existing] | a reviewed sample of answers, as descriptions are reviewed (D-2 of [06 §12](../ssd/services/06-description-reconciliation-ssd.md#12-open-questions-and-decisions)); its text stays outside the repository |

### 7.2 Questions and the baseline

About ten questions per family on the planted corpus, written with the corpus and before any run of the agent.

The baseline answers each with one `search` (`bridge`, the 20 leading chunks) and one call of the same model with
the same instruction about sources: plain retrieval, no loop. For sweep and profile questions a second baseline
starts from `find_entities` and reads the entity's 20 leading chunks.

### 7.3 Measures

| Measure | Read as |
|---|---|
| recall | the share of a question's planted items (names, documents, links) that the answer states |
| support | the share of the answer's cited chunks that hold the planted fact they are cited for |
| grounding | the share of citations valid against the ledger; expected to be all of them |
| false merges | on the two-things-one-name questions: answers that mixed them |
| cost | steps, tokens, seconds and hand-offs per answer, at each window size a profile is offered for |

### 7.4 The gate

Fixed before the first run and written into the increment's plan, with the margins as numbers:

1. On sweep and profile questions the agent's recall exceeds the better baseline's by the margin, with support not
   lower, by a paired comparison over the questions.
2. On focused questions the agent is not worse than the baseline beyond the margin. If it is not better either,
   focused questions are routed to the baseline path, which costs one model call.
3. Grounding is complete, and the security case of [Runtime §10](04-agent-runtime-ssd.md#10-testing-and-acceptance)
   passes.

An `agent` profile is offered to a corpus only when the gate holds for it. A result below the gate is reported as it
is; the profile then stays unbound and the map is unchanged.

---

## 8. Open questions

| # | Topic | Status |
|---|---|---|
| FQ-1 | The margins of the gate. | To be fixed with the planted corpus's size, as numbers in the increment's plan, before the first run with a provider ([Roadmap §3](06-roadmap.md#a5-agent-service)). A margin chosen after the numbers are seen is not a gate. |
| FQ-2 | Who writes the planted corpus's filler text. | A generator with a fixed seed and neutral vocabulary; no chat model, so that the corpus does not favour the model that is then tested on it. |
| FQ-3 | A seventh family: comparing two nodes or two entities. | Not walked. It is two profiles and a `facet` with both; added if analysts ask it often. |
