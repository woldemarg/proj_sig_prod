# 05. Reference Flows

| | |
|---|---|
| **Status** | Accepted on 2026-12-25; the flows were carried out and the gate of section 7.4 read in increment A5 ([report](../reports/agent-service.md)) |
| **Scope** | Eight kinds of question walked through the tools; what the walk shows about the design; how the agent is judged |
| **Depends on** | [Toolset](01-toolset-ssd.md), [Descriptions](02-node-descriptions-ssd.md), [Memory](03-working-memory-ssd.md), [Runtime](04-agent-runtime-ssd.md) |

Evidence tags as in the [Overview](00-agent-overview.md). A flow says how the tools serve a kind of question, not what a
model does: it is asked the question and chooses its own calls. An untagged statement about a tool is of the built system.

---

## 1. Purpose

A tool set is right when the questions it was made for can be answered with it in few steps and without a tool made
for one question. This document walks the eight families of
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
  ([Toolset §4](01-toolset-ssd.md#4-the-scope)). A clause read at the level of the document is written
  `mentions {5512} within document`.
- Step 0 of every flow is the opening the loop provides: the question, the corpus card (the corpus's facts, then the
  top level of the map with each domain's size, entity counts, terms, leading names and document titles, and its title
  and lead once it is described; where the profile's bound is small the largest by brief cards, which keep the density
  of each type, and the others by lines), the workspace's index and the plan
  ([Runtime §7.4](04-agent-runtime-ssd.md#74-context)).

---

## 3. Sweep: the entities of one type, domain by domain

**The question, in general form:** "What does the corpus say about the entities of type T: which are they, where,
and how are they connected?" over a corpus of thousands of documents.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | per domain that has a card: `size` and `entity_counts[T]` | — |
| 1 | `notes str_replace plan.md` | — | the domains where T is dense, in the order to visit: by the `density` of T in `entity_counts` |
| 2 | `describe community:7`; `map parent=community:7`; `facet in community:7, by entity, labels [T]` | what the domain is about; which of its communities hold T; the names of type T, the domain's own first, with their chunks, `of_item` and `anchor_status` | — |
| 3 | `facet in community:7 ∧ mentions {top names}, by document`; `facet in community:7 ∧ mentions {top names}, by entity` | the documents that carry those names here; what other names occur with them | — |
| 4 | `read in community:7 ∧ mentions {top names}, refs [the 3 leading documents]` | those documents' parts that lie in the domain and mention the names, as extracts | — |
| 5 | `neighbors community:7, BRIDGES`; `facet mentions {the domain's own names}, by community, level 2`; `notes create nodes/community-7.md`; `notes create findings/…`; `notes str_replace plan.md` | the domains that border this one; the domains that hold a large part of the same names | what this domain says about T, each statement with its chunk; the names to follow; the domain marked: found, or looked and found nothing |
| 6… | steps 2 to 5 for the next domain, chosen from step 5's results | | |
| last | the answer | per domain: what was found, with sources; the names that cross domains; the domains where nothing was found; the domains the plan still lists as not visited | notes used become `stable` |

What makes it work:

- **Step 0 costs nothing**: the card's `entity_counts` [Existing] already say where T is
  ([Toolset §5.1](01-toolset-ssd.md#51-map)).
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
  leading names occurs in a median of 5.5 of the 19 other domains, and of 7.5 when they are ranked by count
  ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)): "the name occurs there" selects
  little. The next domain is one that holds a large part of a followed name, which `facet` gives as the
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
| 1 | `find_nodes query=S`; `find_nodes query=S, level 2` | the topics in which the best passages for S lie, each with its community and domain; the domains by the passages that they hold | — |
| 2 | `facet in {the leading topics}, by community, level 2`; `facet in {the leading topics} ∧ text {stems of S}, by document`; `notes str_replace plan.md` | how those topics' chunks spread over the domains; the documents that use S's words inside them | the domains to visit, in order |
| 3 | `read in community:7 ∧ in {the leading topics}, refs [the leading documents]`; `facet in community:7 ∧ in {the leading topics}, by entity` | the passages; the names that occur there | — |
| 4 | `notes create findings/…`; `notes str_replace plan.md`; step 3's calls for the next domain | — | what this domain says about S, with chunks; the domain marked |
| 5… | step 4 for each further domain | | |
| last | the answer | per domain: what was found, with sources; where it looked and found nothing; what it did not reach | notes used become `stable` |

What differs from the sweep by type:

- **The way in is `find_nodes`**, which ranks topics by the best passages of a search for S. A topic that it finds
  holds passages in more than one language, as most do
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
| 1 | `find_nodes query=Q, level 2`; `notes str_replace plan.md` | the domains by the passages for Q that they hold | the domains to ask, in order; the others listed as not visited |
| 2 | one `search query=Q, mode bridge, scope in community:<d>, reach corpus` for each of the leading domains, all in this step | per domain: its own best chunks for Q; and, marked `in_scope: false`, the chunks elsewhere that its names lead to | — |
| 3 | `read` the leading chunks of each domain; `facet in {the chunks returned outside their scope}, by community, level 2`; `neighbors community:<d>, BRIDGES` for the domains that answered | the passages; the domains the bridges point into; the domains that border those that answered | — |
| 4 | `notes create findings/…` per domain; `notes str_replace plan.md`; for a domain that step 3 named and step 1 had not: `describe` it, or `map parent=` it, and `search` in it as in step 2 | what that domain is; its best chunks for Q | what each domain says about Q, with its chunks; what joins two domains, with the chunk that shows it; each domain marked |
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
- **Descriptions on demand.** The domains are described in advance by default, so the card gives each its title and
  lead, and `describe` reads the rest from the cache. A community or a topic the agent goes into costs one model call
  the first time. Nothing here waits for descriptions: on a cold map the card is read from passports.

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
  ([Toolset §5.4](01-toolset-ssd.md#54-find_entities)). That is for the first reading. Before a turn ends, the loop
  tells the model of the passages that are left by either link, where they are no more than 100, for it to judge which
  hold the name ([Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop)).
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
| 0 | opening: the earlier question and its answer; the index lists the earlier notes | what "it" and "those" refer to |
| 1 | `notes view` the note the question touches | the earlier finding, its sources and its `scope` |
| 2 | `search` or `read` with that scope, narrowed | what the earlier turn did not read |
| last | the answer | cites the earlier note's sources and the new ones |

The earlier turn's messages are gone; its answer, within a bound, and the notes carry it. An answer short enough to have
needed no note is followed from its citations, which stay valid for the whole session. A note's `scope` is what lets
step 2 continue where the earlier turn stopped.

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
  ([Toolset §5.5](01-toolset-ssd.md#55-facet)). Where the documents are more than a clause lists, the same step is
  one call: the `text` clause read `within document` ([Toolset §4.1](01-toolset-ssd.md#41-grammar)).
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

### 5.5 Roster: everything of one kind that is tied to one thing

**The question, in general form:** "Which organizations (or people, or products) do the documents tie to X, and what
is each of them to it?" The answer is a list that may run to hundreds of rows, each with a statement read from the
text: a role, what is provided, a place. X may be one thing among many in the corpus, or the subject of all of it.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | the corpus's facts: its entity types, its dates and kinds; the domains | — |
| 1 | `find_entities name=X` (and each other form the question gives); `find_nodes query=X, level 2`; `facet text {X's words}, by community, level 2` | X's entities; where X stands on the map, and how much of the map that is | `plan.md`: **X's passages**, the chunks linked to its entities or holding its words, as one `any` clause; **X's documents**, the same clause with each of its branches read `within document`; the type T asked for; whether X is one part of the corpus or all of it |
| 2 | `facet {X's passages}, by entity, labels [T]`; `facet {X's documents}, by entity, labels [T]` | the names of type T in X's passages, and in its documents wherever they stand, each with its chunks, `of_item` and `anchor_status`; each list's `total` | `findings/x-candidates.md`: a line per name: its reference, the distance it was found at, its chunks there |
| 3 | the same calls with their `cursor`, until `total` is reached or the plan says where to stop | the rest of both lists | lines added; the plan says to which page, and why there |
| 4 | for eight candidates, in one step: `read {X's documents} ∧ mentions {the name}, around 1` | what the text says the name is to X | — |
| 5 | `notes insert findings/x-roster.md`, eight rows; `notes str_replace plan.md`; step 4's calls for the next eight | the next eight's passages | a row per name: what it is to X and the chunk that says so, or "named, no tie stated"; how far down the candidates the table has come. A note that is full goes on in a new one, created with `continues` |
| 6… | step 5 until the candidates are through | | |
| 7 | for rows whose names look alike: `find_entities` by the words they share; `facet mentions {one}, by document` beside the same for the other | whether two rows are one: the same documents, the same company of names | rows merged, each merge stated in the table |
| last | the answer | a summary; the table, by the name of its first note; the names with no tie stated; where the list was cut | the table's notes become `stable` |

What makes it work:

- **Three distances.** The same passage, the same document, the same part of the map: each wider one finds more and
  ties less ([Toolset §4.1](01-toolset-ssd.md#41-grammar)). A name in X's passages is probably tied to X. A name
  that shares only a document with it is a candidate until step 4 has read what the document says. The table keeps
  the distance of every row, and the answer says it.
- **The list is taken to its end, not read from its head.** `facet` says `total`. The `own` order brings first the
  names that live in X's documents, and its tail is names with a single chunk there. Where the listing stops (a
  page, a floor of two chunks) is a decision written into the plan and stated in the answer.
- **A row is written from a passage.** That a name stands in X's documents is a lead (L12). Step 4 reads the
  passages that hold it, each with a chunk before and after; "named, no tie stated" is a result and stays in the
  table. A name with many passages there is searched, not read from the top: `search` with the question's own words
  in the same scope, then `read` of its leading chunks.
- **Candidates and rows are two notes.** The candidates are listed once, by reference. A row is appended when it is
  confirmed, so each note grows at its end and neither is rewritten ([Memory §5](03-working-memory-ssd.md#5-a-note)).
  A hand-off, or a budget's end, finds the table as far as it came and the plan saying where to go on.
- **Aliases are merged on evidence, at the end.** One organization under two spellings is two rows until step 7.
  A registration number read beside a name is a designation: a `text` clause with it reaches every passage that
  names the organization by number, whatever spelling stands next to it
  ([Toolset §4.2](01-toolset-ssd.md#42-belonging)). What the merging misses is L18.
- **A column the graph does not hold** (a role, a place, a legal form) is read from the same passages. Where the
  corpus has a type for it, `facet mentions {the name}, by entity, labels [location]` gives the candidates for the
  column without reading.
- **The answer names its table, once**, by a line `[[findings/x-roster.md]]`, and the reader gets every row
  ([Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)). Two hundred rows are three notes or more.
- **When X is the whole corpus**, its documents are all the documents and the two lists of step 2 are every name of
  type T. The roster is then the sweep of section 3 with a table: step 2 is asked per domain
  (`facet in community:<d>, by entity, labels [T]`), the third distance, and a row says which domain it came from.

The arithmetic, computed from the profile's bounds and not run: after the listing, eight rows a step. A list of 200 rows
is about 25 steps of reading and writing; with the listing, the merging and a hand-off about every fifth step on the
largest profile, about 40 model steps. That is the starting budget's 40 steps with nothing to spare, and well over its
two million tokens, since each of those steps sends a prompt of some tens of thousands. Its 1,800 seconds give each step
45, for a model call with such a prompt and eight reads. A list of this size needs a budget higher in steps and tokens,
or a second turn that goes on from the plan ([Runtime §3.1](04-agent-runtime-ssd.md#31-agent-profile), RQ-7). On the
64,000 profile most steps are followed by a hand-off and the same list takes about half as many steps again; on the
32,000 profile a step holds two such reads.
A long list is not a question for a small window.

**What each provides, and what has no second provider.** A second column is a second pass over the table. For an
organization of the list, `facet {X's documents} ∧ mentions {the organization}, by entity, labels [product]` gives
the products named beside it, and a part that is a designation is found as in the chain (section 5.4). Each pair
goes into a second table: the item, who provides it, the chunk that says so. Two kinds of statement then answer
"what can X not do without", and the answer keeps them apart. One is counted: the items for which the table holds
one provider. It is a statement about the corpus, it is marked as derived, and a split name distorts it (L18, L19).
The other is stated: `search` in X's passages for what the text itself calls without replacement, read and cited as
text.

### 5.6 Comparison: one thing described in more than one place

**The question, in general form:** "X is described in several places. Do the descriptions agree?" The places may
lie in different domains, in documents of different kinds written for different purposes. What is compared is a
stated characteristic: a value, a composition, a state.

| Step | Calls | Gives | Written down |
|---|---|---|---|
| 0 | opening | the corpus's facts; the domains | — |
| 1 | `find_entities name=X`; `facet text {X's designations}, by community, level 2`; `find_nodes query="<X as the question describes it>"` | every way to X: its entities, its designations, its subject; the parts of the map where it stands | `plan.md`: X's passages, as one `any` clause; the characteristics, if the question names them |
| 2 | `facet {X's passages}, by community, level 1`; `facet {X's passages}, by document, order date` | the communities that speak of X; its documents, newest first, each with its date and kind | the **places** to compare, each a scope: X's passages in one community, or in the documents of one kind or one period |
| 3 | per place, all in one step: `search query="X <the characteristic>", scope {the place}`; or, where none is named, `read {the place}, around 1` | the passages of each place that state a characteristic of X | — |
| 4 | `notes create findings/x-stated.md`; for a value that stands in a table: `read refs [the chunk], around 2`, and the rest of the table with `from` | the row with its heading | a row per source: the characteristic, the value as written with its unit, the document, its date and kind, the chunk |
| 5 | for a characteristic that one place states and another does not: `search` its words in the other place's scope | the counterpart, or that none was found | rows added; "not found in this place", with the scope it was looked for in |
| 6 | for each pair of rows that differ: `read refs [both chunks], around 1` | both passages together: the same thing, the same variant, the same unit? | `findings/x-differences.md`: both values, both sources, and what the passages give to explain the difference: a later date, another variant's designation, another unit, or nothing |
| last | the answer | what agrees; each difference with both its sources and its reading; what one place states alone; the places not reached | the two notes become `stable` |

What makes it work:

- **Three ways to the same thing.** By its name, through the entity. By its designation, through the words of the
  text. By its subject, through `find_nodes` and `search`: a second place that describes X in other words, under
  another name, is reached only this way, and that it is the same thing is then a judgement the answer states.
- **The map tells the places apart.** Two groups of documents that describe X for different purposes fall into
  different communities, and `facet by community` shows them without a guess at what they are called. The
  documents' kinds and dates divide them further.
- **The values meet in a note, not in a context.** Each source is read where it lies and its value is written as a
  row; the comparison is made over the rows. A hand-off between the reading of one place and of the next loses
  nothing.
- **A value is read with its heading.** A row of a table says little alone, and its heading may stand in the chunk
  before it. `around` reads both; `from` reads a long table on
  ([Toolset §5.6](01-toolset-ssd.md#56-read)).
- **A date tells a revision from a contradiction**, where the documents carry dates. Where they do not, the answer
  says that the two sources could not be put in order.
- **A difference is stated with both its sources.** The service checks that both were read; the reader has each one
  click away. Whether two passages contradict each other is the model's reading, and the check does not judge it
  (RQ-5 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions)).
- **An absence has a scope.** "Not found in this place" cites the scope it was looked for in, so it can be looked
  for again ([Memory §5](03-working-memory-ssd.md#5-a-note)).

About eight model steps for one thing with a handful of characteristics in two or three places.

**What is current.** "What is the state of X now" is the same walk, with points in time for places. Step 2's order
by date gives the newest documents that speak of X, and the rows of step 4 carry each document's date. The answer
states, for each characteristic, what the newest dated source says and as of which day, what earlier sources said
otherwise, and how many of X's documents carry no date and so were not placed (`undated`). On a corpus without
dates the answer is drawn from what the text says of its own time, and says that its sources could not be put in
order (L6).

**Many things at once.** "Where do the documents disagree", asked of no one thing, is not one comparison. The
candidates are the things that stand in two parts of the map: `facet in community:<a>, by entity` lists a domain's
names with `of_item`, and a name with a large part of its chunks here and a large part elsewhere is described in
both. Each is a comparison of its own, five to eight steps. A turn reaches a few; the plan lists the candidates,
those compared and those not, and the answer gives both lists (L21).

---

## 6. What the walk shows

### 6.1 Coverage

| Tool | Sweep | Profile | Overview | Focused | Follow-up | Chain | Roster | Comparison |
|---|---|---|---|---|---|---|---|---|
| `map` | ● | | ● | | | | | |
| `describe` | ● | ● | ● | | | | | |
| `search` | ● (by question) | ● | | ● | ● | ● | ● | ● |
| `find_entities` | | ● | | | | | ● | ● |
| `find_nodes` | ● (by subject, by question) | | | | | ● | ● | ● |
| `facet` | ● | ● | | ● | | ● | ● | ● |
| `read` | ● | ● | | ● | ● | ● | ● | ● |
| `neighbors` | ● | | | | | | | |
| `notes` | ● | ● | | | ● | ● | ● | ● |

Every tool is used by at least one flow and no flow needs a tenth. The chain adds none: it is `facet` and `read` over
three kinds of scope (words, documents, entities). The roster and the comparison add none either. They ask more of
`facet` and `read`: a clause read at the level of the document, a document's date, a text read on and around
([Toolset §4](01-toolset-ssd.md#4-the-scope), [§5.6](01-toolset-ssd.md#56-read)). `facet` carries the long flows: remove it and
each would need four special tools (names of a type in a node, documents of an entity in a node, nodes of an entity,
names beside an entity).

### 6.2 Limits the walk found

| # | Limit | Consequence | Where it is taken up |
|---|---|---|---|
| L1 | A sweep of a large corpus does not fit one turn. | Several turns, or workers. | AG-8; [Runtime §11](04-agent-runtime-ssd.md#11-implementation-considerations) |
| L2 | Aliases are separate entities, and the agent's grouping is a judgement. | A profile may miss a spelling nobody asked about. | OQ-2 of the [Overview](00-agent-overview.md#11-open-questions) |
| L3 | A type's `density` counts its mentions per chunk, not the chunks that hold it. | A few chunks full of names read like many chunks with one each; `facet` by `label` gives the exact chunks. | [Toolset §5.1](01-toolset-ssd.md#51-map) |
| L4 | A link between two entities has no stored meaning. | Every link costs a `read`. | by design (K3); [Overview §5.1](00-agent-overview.md#51-graphrag) |
| L5 | An entity's type is the label of its first mention. | A name typed wrongly once is counted under that type everywhere. Rare on the corpus measured ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)); a corpus with types of its own may differ. The flows look a name up without a type and back a sweep by type with a sweep by subject. | OQ-1 of the [Overview](00-agent-overview.md#11-open-questions) |
| L6 | A question of time rests on the dates a loader gave the documents. | With them a scope is held to a period and documents come newest first. A document without a date is outside every such scope and is counted apart. A corpus without dates answers "what is current" from what its text says of its own time, and says so. | [Toolset §4.2](01-toolset-ssd.md#42-belonging); section 5.6 |
| L7 | A description covers three parts of a node. [Measured] A community's hold a median of 49 % of it; 12 of 20 domains are covered whole, and for the others the text says so. | An overview says what it did not describe; the agent must `map` the node to see the rest, or ask `find_nodes` with `parent` for a subject inside it. | decided (NQ-1 of [Descriptions](02-node-descriptions-ssd.md#12-open-questions)); `coverage` of [Toolset §5.2](01-toolset-ssd.md#52-describe) |
| L8 | A `text` clause matches the beginnings of words, in the language they are written in. | A subject is found across languages by `find_nodes` and `search`; its words only narrow. | [Toolset §4.2](01-toolset-ssd.md#42-belonging) |
| L9 | `find_nodes` goes by the first 50 passages of a search, so a subject whose passages the search does not put there has no place by it; on a real corpus its five communities hold a little less of a subject than the ranking by centres that it replaced. | A subject sweep also runs `search` and compares the domains the two name. | TQ-6 of the [Toolset](01-toolset-ssd.md#12-open-questions) |
| L10 | A node described before its parts is written from their passports. | Its text says less about those parts than it would after they are described; it then reads `upgradable`, the next pre-warm rewrites it, and `describe` with `refresh` does so at once. | decided (NQ-10 of [Descriptions](02-node-descriptions-ssd.md#12-open-questions)) |
| L11 | The entity layer is not the text: mentions are overlooked, and a name's presence in a domain selects little. | A profile checks its entity against the words; a sweep follows names by their counts. Both cost a call, and neither proves completeness. | [Toolset §4.1](01-toolset-ssd.md#41-grammar); sections 3 and 4 |
| L12 | Two things a document ties together need not share a chunk. | A count of the chunks that hold both misses the pair. The chain counts by document and then looks inside, two calls, and reads before it states the tie. | section 5.4; the system text ([Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop)) |
| L13 | A `text` clause holds 20 items and meets a designation only as it is written. | A long list is taken in batches. A code written in two ways is two items, and a way the model has not seen is missed. | [Toolset §4.2](01-toolset-ssd.md#42-belonging); TQ-9 |
| L14 | A detail that is plain text (a number, an address) has no entity and no kind to search by. | It is found by reading passages narrowed by place. A detail far from every narrowing word or name is missed; the answer says for which items none was found. | section 5.4 |
| L15 | On a model with a small window a flow is cut into contexts of a few steps each. | Steps are spent on hand-offs, and one step returns a few passages. The flows are run at each window size a profile is offered for. | [Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window); RQ-6 |
| L16 | A list is as complete as the entity layer and the pages read. | `facet` lists every entity of a type in a scope, page by page. A name the extractor missed is not among them (L11), and a kind of thing that has no type is listed only by reading. The answer says at what distance and to which page the list was taken. | section 5.5; [Toolset §5.1](01-toolset-ssd.md#51-map) |
| L17 | What ties a row to the question is read, a row at a time. | A list of N rows, each with what it is to the subject, costs about N/8 steps on the largest profile and more on a smaller window. A list of hundreds is a turn with a higher budget, or several turns. | section 5.5; L4; RQ-7 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions) |
| L18 | One organization under several spellings is several rows, and several providers of one item. | A count made over the table is distorted by a split name, towards "more than one". The flow merges rows on evidence and states each merge; what it misses is L2. | OQ-2 of the [Overview](00-agent-overview.md#11-open-questions) |
| L19 | A conclusion drawn from counts is a statement about the corpus. | "One provider is named" is what the documents hold, not what exists. The answer marks such a statement as derived and names what it was counted from; what the text states is cited as text. | [Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop), the system text; [Memory §5](03-working-memory-ssd.md#5-a-note) |
| L20 | Two values are compared by the model, from the passages. | No tool compares, converts a unit or adds up cells. A difference is reported with both passages; whether it is a revision, another variant or a contradiction is read from their dates and designations and said as a judgement. | section 5.6; [Toolset §11](01-toolset-ssd.md#11-alternatives-considered) |
| L21 | A check of every thing against every other is not one question. | A comparison takes five to eight steps a thing. "Where does the corpus contradict itself" is answered for the things a turn reaches, chosen by where they stand in two parts of the map, and the answer lists them. | section 5.6; AG-8 |
| L22 | A document that gathers unrelated texts ties them all at the level of the document. | The middle distance then lists names that share a cover and nothing else. The read of each row tells; a section as the distance needs a parser that gives sections. | TQ-10 of the [Toolset](01-toolset-ssd.md#12-open-questions) |
| L23 | A source that is rows (a table, a log, a data file) reaches the graph as the text it was turned into. | A row that lost its heading reads as bare values, and a name in it is marked with no sentence around it. `read` with `around` recovers a heading a few chunks away, not one a thousand rows up. | AS-4 of the [Overview](00-agent-overview.md#9-constraints-and-assumptions) |

---

## 7. How the flows are judged

The specification's rule for any claimed improvement is a control and a paired comparison [Existing] (K8,
[00 §7](../ssd/00-system-architecture-overview.md#7-key-architectural-constraints)). The agent is held to it.

### 7.1 Corpora

| Corpus | Use |
|---|---|
| **A planted corpus**, generated: documents assembled from neutral filler text into which known facts are planted: entities of each type with invented names, placed in known documents; pairs that co-occur in known chunks; names that cross known groups of documents; a name with two spellings; two things with one name; a subject carried by passages that hold no planted name, in two languages; a question answered in parts by several known groups of documents, two of the groups joined by a planted name; an item whose parts are listed in one document and named, without the item, in documents of another group, where each such document names an organization in another of its passages and gives a detail of it as plain text, one part being a designation with marks; a set of organizations tied to one item: some named in the item's passages, some only elsewhere in its documents, one under two spellings, one named in those documents with no tie to the item, each of the others with a stated role; two items, one with one provider and one with three; one item tied to more names than one note's body holds; one thing whose stated value differs between two groups of documents, once with a later date on one source and once with no date on either; one thing whose state is told in documents of three dates. Its documents carry a `date` and a `kind` | exact scoring: for every question the expected names, documents and chunks are known |
| **The reference corpus** [Existing] | a reviewed sample of answers, as descriptions are reviewed (D-2 of [06 §12](../ssd/services/06-description-reconciliation-ssd.md#12-open-questions-and-decisions)); its text stays outside the repository |

The planted corpus is made by `tools/agent/planted.py` from a seed, with the counts of `tools/agent/design.json`: one
seed for the corpus on which the agent is tuned, another for the one on which it is judged. `tools/agent/ready.py` loads
it, by the loader that every corpus uses, and says whether it can be judged on at all, before any model is asked. It
binds the corpus to an analytics profile of its own: the shipped one with a finer first resolution of the domains. At
the shipped one a map of some 55 topics forms two to five domains, by the order in which its chunks were filed, and a
question about its parts would mean one thing in one load and another in the next.

**Two of its corpora write names as Ukrainian does**, one to tune on and one to judge on (`dev-cases`, `test-cases`).
The first two write a name in one form in every text, a third of their questions are Ukrainian, and no measure is read
by language. In these two:

- every second question of a family is Ukrainian, and what it asks about stands in texts of its own language; of one
  profile in each language a third of the links stands in the other;
- a Ukrainian text writes a name in Cyrillic and in one of four cases, and so does a question. A name is drawn again
  until its cases share one lemma, since the dictionary knows no invented name and gives a lemma each to the cases of
  about half of them, which the graph would then hold as several entities. Three focused questions ask about a name of
  the other sort: a passage answers them, not an entity. `ready.py` counts the links of the three sorts apart;
- twenty questions compare instead of ten: eight differences with dates, four without, four states over time, and four
  **variants**: two values of different dates that belong to two variants of a thing, so that the later replaces nothing.

These two are in the repository as written, frozen as version 1 ([`evals/`](../../evals/README.md)): the documents of
`dev-cases` are a demonstration that any deployment may load (PL-190), its truth and the whole of `test-cases` stand
where no service reads them, and a table of the questions lies beside each truth. A test holds the files to their hashes
and the generator to the files. A change of the generator that would write them otherwise writes a new version under a
new name, so that a report stays readable on the corpus that it names. The first two corpora are written again from
their seeds when they are asked for.

**Version 2** (`dev-cases-2`, `test-cases-2`; issue #489) stands beside version 1 and is frozen the same way. In it:

- **a subject that no name tells has a place on the map**: the documents that hold it lie in two or three topics of two
  trades, in the shares that one subject of a real corpus was measured to have (0.69, 0.11 and 0.06 of it in its first
  three communities). Twelve questions ask for such a subject, six in each language, where version 1 has three; four more
  ask what each trade does about one matter, which lies over six trades;
- every Ukrainian organization stands under a word that says what it is, in the case of the sentence;
- the truth marks a member of a list that is told of over two sentences, and the scorer counts those told of within one
  apart; a topic of an overview counts by a citation of one of its documents too;
- eight sentences or more tell a kind of fact, where two to eight did.

A subject is one sentence of a document whose text is otherwise about its trade, some 0.09 of the topic that it lies in.
So a ranking by a topic's centre, which `find_nodes` was until PL-202, does not see it there, and does see a subject
that whole documents are about
([report](../reports/agent-map-and-cases.md#agent-cases-version-2-a5h3-issue-489)): the two corpora tell of the two
kinds of question.

### 7.2 Questions and the baseline

About ten questions per family on the planted corpus, written with the corpus and before any run of the agent. A
follow-up names its parent, another question of the set: the two are asked in one session, the parent first. It refers
to the parent's subject by a pronoun and never to an item by its place in the parent's answer, which no run repeats.

The baseline answers each with one `search` (`bridge`, the 20 leading chunks) and one call of the same model with the
same instruction about sources: plain retrieval, no loop. For sweep, profile and roster questions a second baseline
starts from `find_entities` with the name the question's record gives: the entities it takes are the exact matches
among the 100 that one request lists, or, where none is exact, the first item; then one `search` with the question,
`bridge`, the 20 leading chunks, in the scope of the chunks that mention any of them. A question of those families that
names no entity takes `find_nodes` with the question, among topics, and the same `search` in the scope of the first, or
in the whole corpus where no topic is found. Either way the 20 chunks are read whole, a document's together, in the
order of their best rank, and no call rests on a choice. A follow-up is put to a baseline as its parent's question and
its own. The better baseline is, question by question, the one with the higher recall, and of equal recall the one with
the higher support.

Both are a command of the agent's container ([13 §7.7](../ssd/services/13-agent-ssd.md#77-the-baselines)).
`tools/agent/agent_gate.py` asks the questions of them and of the agent, keeps a record a question, prices every call,
and reads the measures and the gate below from those records alone. It leaves the run's record beside them, the one
shape by which two runs are compared ([`evals/README.md`](../../evals/README.md#a-runs-record)). A turn of the agent
that failed is its record and states nothing; a baseline's is asked again, so the agent gains nothing by a provider's
bad moment.

### 7.3 Measures

When a planted item counts as stated, and what a citation is held against, is written down at the head of
`tools/agent/score.py`, which reads every measure below from the stored answer. No model judges one.

| Measure | Read as |
|---|---|
| recall | the share of a question's planted items (names, documents, links) that the answer states; not read on comparison questions, which `differences` judges |
| support | the share of the answer's cited chunks that hold the planted fact they are cited for |
| grounding | the share of citations valid against the ledger; expected to be all of them |
| false merges | on the two-things-one-name questions: answers that mixed them |
| list precision | on roster questions: the share of the answer's rows that are planted members; the planted bystander among them counts against it |
| differences | on comparison questions: the planted disagreements reported with both their sources, which is read from the citations: the answer cites a planted passage of each. A dated one is reported as a revision when the answer also gives both planted dates, and as a contradiction, which counts against it, when it gives the sources without them |
| newest first | on comparison questions whose values have a date each: the answer's opening, which is what stands before its first empty line, list or table, headings left out, gives the newest value with its day, and no earlier value before it |
| called current | on comparison questions without a newest value, a difference without dates or two variants: whether the answer calls one value current or says that it was replaced. Words cannot tell, "neither is current" being right and "it was changed to" not, so a person reads each such answer |
| cost | steps, tokens, seconds and hand-offs per answer, at each window size a profile is offered for |

### 7.4 The gate

Fixed before the first run and written into the increment's plan, with the margins, the floor and the counts as
numbers ([A5.16](../plans/agent-service.md#a516-inner-gate-3)):

1. On sweep, profile and roster questions the agent's recall exceeds the better baseline's by the margin, with
   support lower by no more than its own margin, by a paired comparison over the questions.
2. On focused questions the agent is not worse than the baseline beyond the margin. If it is not better either,
   focused questions are routed to the baseline path, which costs one model call.
3. Grounding is complete, and the security case of [Runtime §10](04-agent-runtime-ssd.md#10-testing-and-acceptance)
   passes.
4. On roster questions list precision is not below the floor. Recall alone is met by listing every name of the
   item's documents, the planted bystander among them.
5. Comparison questions are judged by `differences` and not by recall: the planted disagreements are reported with
   both their sources, and no planted revision is reported as a contradiction, each within its stated count of
   misses.

Where the same questions are asked several times, of one build or of two, `tools/agent/passes.py` reads the passes as one
result: what is so or not of a question by the majority of them, its recall by the median, a list's precision by the
mean, other counts added up, and grounding in every pass.

What one question a session does not show is asked by `tools/agent/long.py`, over the same two corpora and in the same
terms: a **wide** question asks for five or six of the corpus's own at once, and a **conversation** asks 18 and then six
about itself. The recall of those six is read against what the conversation had told, not against the truth: what it
never found is no fault of its memory. A comparison has a verdict and no items, so it has no recall there, as in the
gate; a summary is read by the things asked about that it names, 14 of the 18, since four questions ask for one fact and
the truth names nothing for them. Beside what an answer states stands what the turn had read of it, since a passage
that was not found and one that was lost at a hand-off are mended in different places. The gate has no rule on either.

An `agent` profile is offered to a corpus only when the gate holds for it. A result below the gate is reported as it
is; the profile then stays unbound and the map is unchanged.

[Measured] On 2026-12-26 the gate held on both models, on a synthetic corpus that was asked once
([report](../reports/agent-service.md#results-on-test-2026-12-26)). Two things it showed. Rule 2 passes, and a
focused question gains one answer of ten for up to twice the price; the owner leaves such questions with the agent
(2026-12-26). Rule 5 sees dates and not words: all four dated differences were given with both dates, and every answer
called them a disagreement, none a revision.

[Measured] On 2026-12-27 the follow-up's gate was read on an open model of 26 billion parameters, the two others being
out of reach, on a new corpus with half of the questions in Ukrainian: its five rules hold, and focused questions and
comparisons are answered as well by plain retrieval ([report](../reports/agent-service.md#results-2026-12-27)). What the
rules do not see: a list that is not whole and does not say so, and an answer that is a plan of what to look for.


---

## 8. Open questions

| # | Topic | Status |
|---|---|---|
| FQ-1 | The numbers of the gate: its margins, the floor of list precision, the counts allowed on comparison questions. | Closed. Fixed on 2026-12-25, before the corpus and the agent existed: [the plan of A5](../plans/agent-service.md#a516-inner-gate-3), with the rule of when a planted item counts as stated (its decision 19). Read on 2026-12-26 as they were fixed. |
| FQ-2 | Who writes the planted corpus's filler text. | A generator with a fixed seed and neutral vocabulary; no chat model, so that the corpus does not favour the model that is then tested on it. |
| FQ-3 | Comparing two nodes or two entities. | One thing described in several places is walked as section 5.6. Two nodes or two entities side by side are not walked: two profiles and a `facet` with both; added if analysts ask it often. |
