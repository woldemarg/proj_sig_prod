# 01. Toolset Specification

| | |
|---|---|
| **Status** | Proposed |
| **Owners** | `navigation` (the operations behind the graph tools); `agent` (the tool definitions the model sees, and `notes`) |
| **Amends** | [07 Navigation](../ssd/services/07-navigation-ssd.md): four new operations, two extended; [02 Ingestion](../ssd/services/02-ingestion-ssd.md): one lexical function in its contract |
| **Decisions** | AG-2, AG-3, AG-11 in [Overview §10](00-agent-overview.md#10-decision-register) |

Evidence tags as in [Overview](00-agent-overview.md). An untagged statement is [Proposed].

---

## 1. Purpose and scope

The agent needs a small set of tools that combine: find where something is, count what else is there, narrow, read.
This document defines the **scope**, the one way a tool is told which part of the corpus it works on, and the nine
tools. Eight read the graph; the ninth, `notes`, is specified in [Memory](03-working-memory-ssd.md).

**Responsible for:** the tools' inputs, outputs and meaning; the navigation operations that serve them; their bounds.

**Not responsible for:** how the model chooses among them ([Runtime](04-agent-runtime-ssd.md)); how a description is
written ([Descriptions](02-node-descriptions-ssd.md)); any new ranking: `search` is the search of
[07 §7.3](../ssd/services/07-navigation-ssd.md#73-search).

---

## 2. Design rules

| # | Rule |
|---|---|
| T1 | **A scope is a set of chunks.** Documents, concepts, communities and entities each define one: the chunks that belong to them. Tools never take a set of another kind. |
| T2 | **A scope is a filter, sent with the call.** It names nodes and entities. Nothing is stored between calls, so nothing goes stale, and a scope written in a note can be run again. |
| T3 | **A tool differs from another by what it returns for a scope**, not by which table it reads: counts over a dimension (`facet`), ranked chunks (`search`), text (`read`). |
| T4 | **Every answer is bounded and says what it left out**: `truncated`, `total`, what is left. |
| T5 | **Every identifier in an answer is a `node_ref`** that another call accepts as it is, and comes with the name a person would use, so the model does not look names up. |
| T6 | **Counts first.** An answer opens with the size of the scope; text comes only from `read`, `search` snippets and `describe`. |
| T7 | **A tool is an HTTP operation of `navigation`**, with a fixed statement built from fixed fragments and bound parameters. The page may call it too. |

---

## 3. Functional requirements

| # | Requirement |
|---|---|
| TL-1 | A scope combines membership in nodes, links to entities and words of the text, by conjunction of clauses, each a disjunction of one kind or of several, with negation. |
| TL-2 | Every graph tool accepts a scope and reads current chunks only: sealed and not retired, as search reads them ([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). |
| TL-3 | A community in a scope is read in the served run; a concept in the active growth run; a merged or split node resolves to its successors and the answer says so (NAV-10). |
| TL-4 | The top of the map, or a node's parts, can be listed with sizes, titles, top terms and entity counts by label, and, without a model, with the leading names and document titles of each node. |
| TL-5 | A node's description and passport can be read, and the description generated when absent or stale. |
| TL-6 | Chunks can be searched by a question inside a scope, every part of the ranking computed inside it. |
| TL-7 | Entities can be found by name, exactly and by their words, with their label and degrees. |
| TL-8 | A scope's chunks can be counted by document, concept, community of either level, entity and entity label; each item with the scope's share of it and its share of the scope. |
| TL-9 | Text can be read by reference or by scope within a budget of characters: a chunk, or a document's part inside the scope as one extract. |
| TL-10 | A node's neighbours can be listed by relationship, within the existing bounds. |
| TL-11 | Every answer names its `basis`. |
| TL-12 | Nodes can be found by a subject that has no name: the topics nearest a question, with their communities and domains. |

---

## 4. The scope

### 4.1 Grammar

```text
scope  := {"all": [clause, ...]}      every clause holds; without a clause: every current chunk of the corpus
clause := {"in": [node_ref, ...]}     the chunk belongs to at least one of these nodes
        | {"mentions": [entity_ref, ...], "link": "mention" | "name" | "any"}
                                      the chunk is linked to at least one of these entities
        | {"text": [word, ...]}       the chunk's text holds a word that begins with one of these,
                                      or a designation written as one of these
        | {"any": [clause, ...]}      the chunk satisfies at least one of these clauses
        | {"not": clause}             the chunk does not satisfy the clause
```

`link` defaults to `mention`. A scope holds at most 8 clauses, a clause at most 200 references or 20 words. `any`
holds two to four clauses of the first three kinds and counts as one; `not` wraps a clause of the first three kinds
only. So a scope is a conjunction of disjunctions and nothing deeper.

`any` exists for one need above all: the entity layer and the words of the text are two ways to the same passages,
and neither is complete. An extractor misses mentions and types some unevenly; a form the registry never saw has no
link at all. "The chunks linked to this entity, or holding its words" is one set, counted, searched and read once,
and it can be written into a note as the scope a finding rests on.

### 4.2 Belonging

| Reference in `in` | A chunk belongs when | Read through [Existing] |
|---|---|---|
| `document:<id>` | it is a chunk of the document's current version | `ingestion_api.chunks_v1` |
| `concept:<id>` | it activates the concept, in the active growth run | `graph_api.chunk_concepts_v1` |
| `community:<id>`, level 1 | it activates one of the community's concepts, in the served run | `analytics_api.community_members_v1` |
| `community:<id>`, level 2 | it belongs to one of its level-1 communities | `analytics_api.communities_v1` (`parent_id`) |
| `chunk:<id>` | it is that chunk | — |

A chunk is linked to an entity by a row of `graph_api.chunk_entities_v1` of the link type asked: `mention` is a span
the extractor found; `name` a known form found in the chunk's words; `any` either
([10 §2.1](../ssd/infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)).

A chunk holds a word of a `text` clause when one of its lexemes begins with it: the lexemes of the lexical search
[Existing], lower-cased words without stemming
([02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)). A word is letters and digits, at least
three of them. Matching the beginning of a word lets a stem meet its inflected forms. It does not meet a synonym, or
the same subject in another language: a `text` clause narrows by words, and a subject is found by its meaning with
`find_nodes` and `search`.

An item of a `text` clause may also be a **designation**: letters and digits with marks between them and no space,
such as `AB-14.02/C`, at least three letters and digits in all. [Existing] The lexical index splits such a string
at its marks, here into `ab`, `-14.02` and `/c`: no lexeme begins with the whole, and its pieces are too short or too
common to look for one by one. A designation is therefore matched as written: its lexemes standing together in its
order, the last one by its beginning, so that `AB-14` meets `AB-14.02/C` and the rest of its series. Checked on the
index's own splitting: the designation meets itself, and meets neither a neighbouring one (`AB-14.03/C`) nor the
same one written with spaces. That last case is the limit: a designation written in another way is another item of
the clause, and the model lists the ways it has seen (TQ-9). A number written in groups is split and matched the
same way.

### 4.3 Meaning of the combinations

| To say | Write |
|---|---|
| the whole corpus | `{}` or `{"all": []}` |
| one domain | `{"all": [{"in": ["community:7"]}]}` |
| two domains together | `{"all": [{"in": ["community:7", "community:9"]}]}` |
| a domain's chunks that mention any of three entities | `{"all": [{"in": ["community:7"]}, {"mentions": ["entity:55", "entity:71", "entity:90"]}]}` |
| chunks that mention two entities together | `{"all": [{"mentions": ["entity:55"]}, {"mentions": ["entity:71"]}]}` |
| an entity outside one domain | `{"all": [{"mentions": ["entity:55"], "link": "any"}, {"not": {"in": ["community:7"]}}]}` |
| a domain's chunks that use a subject's words | `{"all": [{"in": ["community:7"]}, {"text": ["<stem>", "<stem>"]}]}` |
| an entity's chunks that also use those words | `{"all": [{"mentions": ["entity:55"]}, {"text": ["<stem>"]}]}` |
| chunks that hold a designation; chunks that hold any of its series | `{"all": [{"text": ["AB-14.02/C"]}]}`; `{"all": [{"text": ["AB-14"]}]}` |
| an entity's chunks, and those that hold its words without a link | `{"all": [{"any": [{"mentions": ["entity:55"], "link": "any"}, {"text": ["<stem>"]}]}]}` |
| where the words stand and no link was made: what the entity layer missed | `{"all": [{"text": ["<stem>"]}, {"not": {"mentions": ["entity:55"], "link": "any"}}]}` |
| the chunks a search returned | `{"all": [{"in": ["chunk:1203", "chunk:88", "chunk:4410"]}]}` |

Aliases are handled by the list: an entity and its other forms, each a separate entity under the `exact` resolution
profile, go into one `mentions` clause.

### 4.4 Resolution and errors

- A reference to a merged or split node is replaced by its successors
  ([07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy), reference
  resolution); the answer carries `resolved: [{from, to: [...]}]`.
- A reference to an unknown node, to a community outside the served run or to a retired node is `not_found`, naming
  the reference. A malformed scope, or one beyond the bounds, is `invalid_request`.
- Every answer carries `scope_size: {chunks, documents}`, the scope's current chunks and their documents, so the model
  sees at once that a scope is empty or far larger than it meant.

---

## 5. The tools

| Tool | Returns for a scope | Operation |
|---|---|---|
| [`map`](#51-map) | the top level, or a node's parts, with passports in brief | `GET /map` (extended) |
| [`describe`](#52-describe) | a node's description and passport | `POST /nodes/{node_ref}/summary`, `GET /nodes/{node_ref}` |
| [`search`](#53-search) | chunks ranked for a question | `POST /search` (extended) |
| [`find_entities`](#54-find_entities) | entities by name | `POST /entities:search` (new) |
| [`find_nodes`](#59-find_nodes) | topics and communities by subject | `POST /nodes:search` (new) |
| [`facet`](#55-facet) | counts of the scope over one dimension | `POST /chunks:facet` (new) |
| [`read`](#56-read) | text, within a budget | `POST /chunks:read` (new) |
| [`neighbors`](#57-neighbors) | a node's neighbours by relationship | `GET /nodes/{node_ref}/neighbors`, `GET /subgraph` |
| [`notes`](#58-notes) | the workspace | the agent's own store ([Memory](03-working-memory-ssd.md)) |

`map`, `describe` and `find_nodes` take a node or none, not a scope: they read what is stored for nodes. The other
graph tools take a scope.

### 5.1 `map`

Orientation. The top of the hierarchy, or the parts of one node.

| | |
|---|---|
| Input | `parent?` (a community's `node_ref`; without it, the top level), `limit?` |
| Output | `nodes[]` `{node_ref, level, size, title, lead, top_terms, entity_counts, entity_counts_partial, documents, summary_state}`, `edges[]` `{source, target, weight}`, `truncated`, `basis` |

`size` is the node's memberships, as the map draws it. `title` and `lead` come from the node's description, null without
one; `lead` is its first paragraph ([Descriptions §5.1](02-node-descriptions-ssd.md#51-what-a-description-is)).
`entity_counts` is `{label: {entities, density, top}}` from the passport's entity profile
([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)): it answers "where are the entities of
this type concentrated" for a whole level in one call. `entities` grows with a node; `density`, the type's mentions per
chunk of the node, is the figure to compare nodes by. `entity_counts_partial` marks a community whose figures are lower
bounds. `edges` are `BRIDGES` between the returned nodes, heaviest first.

**A map without descriptions.** A node has a `title` and a `lead` only once it is described. By default the domains
are described in advance and nothing below them, and a profile may pre-warm nothing
([Descriptions §6.2](02-node-descriptions-ssd.md#62-pre-warming)). So a node's card says what the node is without a
model too:

- `top_terms`, as today;
- `top`, for the node's three leading types (empty for another): the three leading names of the type, from the
  profile's own `top`,
  which ranks a name by how much of it lies in the node and not by its count alone
  ([Descriptions §4.3](02-node-descriptions-ssd.md#43-the-profile));
- `documents`: the titles of the documents its representative chunks come from, three at most.

All three are read from what the passport stores (`top_terms`, `entity_profile`, `medoid_chunks`), with the titles
from `ingestion_api.documents_v1`. No ranking of a node's documents runs on a map read. With them the model chooses
where to go from a cold map, and asks for a description only of the nodes it goes into.

[Existing] `GET /map` gives all but `lead`; the tool sends no `bbox`.

The card a turn opens with is this result for the top level, in the fullest form the profile's
`context.card_chars` allows ([Runtime §7.4](04-agent-runtime-ssd.md#74-context)).

### 5.2 `describe`

What a node is about and why its parts are together.

| | |
|---|---|
| Input | `node_ref` (a concept or a community), `refresh?` |
| Output | `{node_ref, level, parent, title, text, sources[], links[], coverage, state, upgradable, passport, basis}` |

`text` carries source marks `[n]`; `sources[n]` is the document or the part a mark stands for, as a `node_ref` with
its title, and for a part whether it was read `as` its `description` or its `passport`. `links` are the neighbouring
nodes the text relates to. `coverage` says how much of the node the described
parts hold: the sum of its sources' shares, which the tool adds up from the stored row. `passport` is the node's passport, its entity profile included. All of it
is specified in
[Descriptions](02-node-descriptions-ssd.md).

`text` is in the one language the corpus's `summary` profile names, whatever the language of the question
([Descriptions §5.5](02-node-descriptions-ssd.md#55-the-prompt)); the answer's language is the agent's own setting.

A description that is absent or stale is generated by the request, in one model call by default: it is written from
the parts' descriptions where they exist and from their passports where they do not
([Descriptions §5.4](02-node-descriptions-ssd.md#54-the-cost-of-a-cold-node)). A node whose source was read as a
passport can be asked for again with `refresh` once that part is described: `upgradable` says when
([Descriptions §5.7](02-node-descriptions-ssd.md#57-what-is-stored)). The wait is the agent's, not navigation's:

1. The tool asks for JSON. The request answers at once and the generation goes on without a connection to hold
   ([06 §6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only)).
2. It reads the node again every two seconds until its state leaves `generating`, or until the profile's
   `limits.describe_seconds` ends ([Runtime §3.1](04-agent-runtime-ssd.md#31-agent-profile)).
3. At the end of the wait it returns the passport with `state: generating`. The model works on from the passport and
   may ask again later: the generation continues, and a second call meets the same claim and starts nothing.

The wait is sized for one call, and several nodes asked for in one step share it: up to four take one call's time
at the default slots. Version 3's time per call is not yet measured; the wait is set from it in increment A2. Under
a profile that writes the parts first (`generate`) a cold domain takes five calls' time and three
asked together eleven, so a first `describe` may return before its text. A corpus that binds no `summary` profile
answers with the passport and `state: absent`: the agent then works from passports and text.

### 5.3 `search`

Chunks for a question, optionally inside a scope.

| | |
|---|---|
| Input | `query`, `mode` (`hybrid`, `bridge`, `lexical`; default `bridge`), `scope?`, `reach?` (`scope` or `corpus`, with a scope in `bridge` mode; default `scope`), `k` |
| Output | `results[]` `{chunk_ref, score, rank, role, via?, in_scope?, snippet, document: {ref, title}}`, `mode_used`, `scope_size`, `basis` |

[Existing] Without a scope it is `POST /search` as built
([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). With a scope, each part of the ranking is computed inside
it:

1. The dense ranking is the exact cosine of the question to the scope's vectors, as `dense_search_v1` computes it for
   the corpus.
2. The lexical ranking is the corpus's ranking kept to the scope: `lexical_search_v1` [Existing], asked for every
   hit and not for its leading ones, joined to the scope inside navigation's statement, the best of the scope kept.
   The corpus's leading candidates for a common word mostly lie outside a narrow scope; taken from that short list,
   as a candidate outside it takes 0 today (PL-45), the lexical part of a scoped search would be empty where it is
   most needed. The scores stay those of the unscoped search, with the corpus's statistics. No list of chunks is sent
   to a function: the scope is a condition of the same statement, in the same database. ponytail: every hit of the
   corpus is scored and the scope joined after; a function that takes the scope's condition when a common word in a
   large corpus makes that slow.
3. In `bridge` mode the seeds are the scope's top two. With `reach: scope` a bridge is kept when it is in the scope.
   With `reach: corpus` a bridge may lie anywhere, and each result says whether it is `in_scope`: a search that
   starts inside one domain then finds what its names lead to in another, which is what a bridge is for.

`mode = lexical` inside a scope is step 2 alone. [Existing] When the question cannot be embedded, or the corpus's
embedding profile is not the gateway route's, the answer is lexical and says `mode_used: lexical`
([07 §8](../ssd/services/07-navigation-ssd.md#8-integration-requirements)); the model reads `mode_used` and does not
take such a result for a search by meaning. ponytail: the scoped dense ranking scans the scope's vectors; an index
when a scope of that size is too slow.

### 5.4 `find_entities`

The registry by name. The way in for a question that starts from a name.

| | |
|---|---|
| Input | `name`, `labels?`, `scope?`, `limit` |
| Output | `items[]` `{entity_ref, name, label, status, redirect?, match, chunks, mention_degree, name_degree, anchor_status, name_status, specificity}`, `total`, `truncated`, `basis` |

The name is brought to the shared word form (`words` in `ig_common.forms`), as a question's names are in the bridge
search, so a name's case forms meet its form
([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)). Three matches, in this order:

- `exact`: a form of the entity equals the name's words;
- `words`: a form holds every word of the name as a whole word, in any order;
- `prefix`: every word of the name begins a word of a form, so a stem or a shortened name meets its longer forms.

Within a match, entities come by `mention_degree` descending, then by id. `name` is the canonical form; `label` the
entity's type. With a `scope`, `chunks` counts the scope's chunks linked to the entity and entities with none are left
out; without one it is the entity's `mention_degree`.

The tool returns candidates, not a decision: several entities may carry one name (two people, or one name in two
languages), and the model either tells them apart by where they occur or takes them together in one `mentions` clause.
A form in another script, an abbreviation or a different spelling matches none of the three: the profile flow looks
for those by where they occur ([Flows §4](05-reference-flows.md#4-profile-one-named-entity)).

The two degrees say which link to read. An entity whose `name_degree` is far above its `mention_degree` has a form
that the text holds more often than the extractor marked it. For a form of two words or more those chunks are likely
the entity, and `link: any` reads them too; how likely is not measured (TQ-1). For a one-word form they are often the
common word: on the measured corpus most of the name layer's extra reach is of that kind
([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)).

Reads [Existing] `entity_api.forms_v1`, `entity_api.entities_v1`, `graph_api.entity_nodes_v1`. ponytail: a `words` or
`prefix` match scans a corpus's forms; a word index on the forms when a registry is too large for that.

### 5.5 `facet`

The scope's chunks counted over one dimension. This is the tool that moves between kinds of node.

| | |
|---|---|
| Input | `scope`, `by` (`document`, `concept`, `community`, `entity`, `label`, `chunk`), `level?` (1 or 2, with `community`; default 2), `labels?` (with `entity`), `link?` (with `entity` and `label`; default `mention`), `order?` (`chunks`, `of_item` or `own`; default `own` with `entity`, else `chunks`), `limit`, `cursor?` |
| Output | `scope_size`, `items[]`, `total`, `truncated`, `next_cursor`, `basis` |

An item, by `by`:

| `by` | Item | Fields beyond `ref` |
|---|---|---|
| `document` | a document holding chunks of the scope | `title`, `chunks`, `share`, `of_item` |
| `concept`, `community` | a node the scope's chunks belong to | `level`, `title` or `top_terms`, `size`, `chunks`, `share`, `of_item` |
| `entity` | an entity linked to chunks of the scope | `name`, `label`, `status`, `chunks`, `share`, `of_item`, `specificity` |
| `label` | an entity type | `label`, `entities`, `chunks` (no `ref`) |
| `chunk` | a chunk of the scope | `document: {ref, title}`, `snippet`, `weight` |

Three numbers, the same for every dimension:

- `chunks`: the scope's chunks that belong to the item;
- `share`: `chunks` over the scope's chunks: how much of the scope lies in the item;
- `of_item`: `chunks` over the item's own current chunks in the corpus: how much of the item lies in the scope.

They generalise the two shares of `GET /nodes/{node_ref}/documents` [Existing], where the scope is one node: `share`
is the document's share of the node and `of_item` the node's share of the document, counted in chunks where that
operation sums membership weights. A high `of_item` with a low `share` is an item that lives almost wholly in this
scope; the reverse is an item that passes through it.

Notes:

- A chunk activates up to three concepts, so the shares of concepts, and of communities, may sum to more than 1.
- `by = label` gives, per entity type, the distinct entities and the linked chunks: the entity profile of a passport
  ([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)) for a scope that is not a node.
- `by = chunk` lists the scope itself, heaviest first: by the sum of the chunk's membership weights in the nodes the
  scope names, else by its best link score to the entities the scope names, else by id.
- Items come by `chunks` descending, then by reference; `order = of_item` ranks by `of_item` among items with at
  least two chunks in the scope, so that a single stray chunk does not lead the list.
- `order = own` ranks by `chunks` times `of_item`: the items that are both large in the scope and mostly inside it.
  It is the default for entities, because a count alone leads with the names that are frequent everywhere.
  [Measured] Of a domain's eight leading names by count, a median of 5.5 are hub entities and 4 have half their
  mentions in the domain; by `own`, 3 and 7
  ([Descriptions §4.3](02-node-descriptions-ssd.md#43-the-profile)). `status` is the entity's anchor status
  (`singleton`, `bridging`, `hub`), so a hub is seen for what it is wherever it stands in the list.

### 5.6 `read`

Text, on purpose and within a budget.

| | |
|---|---|
| Input | `refs?` (chunks and documents), `scope?`, `max_chars` |
| Output | `extracts[]` `{document: {ref, title}, chunks: [chunk_ref], text, complete}`, `chars`, `truncated`, `left: {documents, chunks}`, `basis` |

- A **chunk** reference gives the chunk's text.
- A **document** reference gives its current chunks in document order as one extract. With a `scope`, only the
  document's chunks inside the scope: adjacent chunks are joined once, without the overlap repeated, by their offsets in
  the document's text (`char_start`, `char_end`;
  [02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)), and a gap between two runs is marked. This
  is "the part of the document that belongs to this topic".
- A **scope** without references gives the scope's text as one extract per document, documents by their share of the
  scope.

The budget is shared: each extract may take an equal part of `max_chars`, and what one leaves unused passes to the
next. An extract cut short has `complete: false`; `left` counts what was not reached. `max_chars` has a maximum in
configuration. The text is the corpus's, untrusted, and is returned as data
([Runtime §4](04-agent-runtime-ssd.md#4-non-functional-requirements)).

### 5.7 `neighbors`

A node's links in the graph.

| | |
|---|---|
| Input | `node_ref`, `relation` (a relationship name of [10 §2.1](../ssd/infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)), `limit`; or `seeds`, `hops`, `relations` |
| Output | `nodes[]`, `edges[]`, `truncated`, `basis` |

[Existing] as built ([07 §7.4](../ssd/services/07-navigation-ssd.md#74-bounded-expansion)). The agent's uses:
`BRIDGES` from a community, to learn which domains border it; `RELATED_TO` from a concept; `CO_MENTIONED` from an
entity, which has no weight, so `facet` by `entity` over the entity's chunks is the weighted form of the same
question. The tool adds each node's title or name to the answer (T5).

### 5.8 `notes`

The workspace of the session: `view`, `create`, `str_replace`, `insert`, `delete`, `rename`, `search` and `deprecate`
over the agent's notes. Specified in [Memory §6](03-working-memory-ssd.md#6-the-notes-tool).

### 5.9 `find_nodes`

The map by subject. The way in for a question that names no entity: a condition, a process, a kind of event.

| | |
|---|---|
| Input | `query`, `level?` (0, 1 or 2; default 0), `parent?` (a community: only the nodes under it), `limit` |
| Output | `items[]` `{node_ref, level, title, top_terms, size, score, community?, domain?, concepts?}`, `mode_used`, `total`, `truncated`, `basis` |

A topic is ranked by the cosine of the question's vector to its centroid (`graph_api.concepts_v1`). It is the
comparison by which the graph assigns a chunk to its topics [Existing]
([04 §7.2](../ssd/services/04-graph-ssd.md#72-latent-growth)), so the answer is the topics the question would join if
it were a passage, and no ranking is invented for it. So the question is embedded as a passage is
(`input_type: passage`, [08 §6](../ssd/services/08-llm-gateway-ssd.md#6-interfaces-and-contracts)), then prepared as
the active growth run prepares a chunk's vector, its centring by script included
([04 §3.3](../ssd/services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)). A centroid lies
among prepared passage vectors, and the means a run centres by are means of passages: a vector embedded as a query
carries the model's query instruction, which those means do not remove. Search embeds a question as a query because
it compares the question with single passages, the task the model's two inputs were trained for. Which input serves
this ranking better is measured before it is relied on (TQ-6).

A topic comes with its `community` and its `domain`, so one call shows how a subject spreads over the map. With
`level` 1 or 2 the same ranking is grouped: a community is listed with the score of its best topic and with
`concepts`, the number of its topics among the 50 leading ones. `parent` keeps the ranking to one community's
nodes: it is the tool's way to ask "where inside this domain".

It finds meaning, not words, and so reaches a subject in every language of the corpus, where a `text` clause reaches
one language's words. The two combine: `find_nodes` for the topics, then `facet` and `read` in a scope of those
topics, narrowed by a `text` clause where a topic is broader than the subject.

**Nodes by a word.** The ranking is not mixed with a match of the question's words against the nodes' passports and
titles: a passport holds a handful of terms, and a node has a title only once it is described, so most nodes that
use a word would not be met. The lexical way to nodes reads every chunk instead: `facet` with a `text` clause, `by:
concept` or `by: community`, counts where the words occur, exactly. A term of art, a code or a designation is found
that way, and a subject by `find_nodes`; a question that has both uses both (section 7).

When the question cannot be embedded, the ranking is by the question's words in the nodes' titles and top terms, and
the answer says `mode_used: lexical`, as search does.

Reads [Existing] `graph_api.concepts_v1`, `analytics_api.community_members_v1`, `analytics_api.communities_v1`,
`description_api.passports_v1`, `description_api.summaries_v1`; and `graph_api.growth_runs_v1`, of which `navigation`
becomes a consumer. ponytail: a scan of the corpus's centroids, about a thousand rows on the measured corpus; an index
when a corpus holds too many topics for that. Whether a question lands where its answer lies is open (TQ-6).

---

## 6. Navigation operations

All under `/v1/corpora/{corpus_id}`, role `reader`, conventions of
[10 §9](../ssd/infrastructure/10-contracts-and-data-models.md#9-http-api-conventions).

| Method and path | Status | Change |
|---|---|---|
| `GET /map` | extended | a node gains `lead`, `entity_counts` and `documents` |
| `GET /nodes/{node_ref}` | extended | the passport carries `entity_profile` and the summary `sources`, as their contracts publish them; the statement does not change ([Descriptions §7](02-node-descriptions-ssd.md#7-interfaces-and-contracts)) |
| `POST /search` | extended | the request gains `scope` and `reach`; a result gains `document` and `in_scope` |
| `POST /entities:search` | new | section 5.4 |
| `POST /nodes:search` | new | section 5.9 |
| `POST /chunks:facet` | new | section 5.5 |
| `POST /chunks:read` | new | section 5.6 |
| `POST /nodes/{node_ref}/summary` | unchanged path | the answer gains `sources`; the stream gains progress events when the profile writes parts first ([Descriptions §7](02-node-descriptions-ssd.md#7-interfaces-and-contracts)) |

The four new operations take their input as a JSON body, as `POST /search` does, since a scope does not fit a query
string; none of them changes anything, so none takes an `Idempotency-Key`. `entities` is a new path segment: the edge
proxy's navigation route gains it ([11 §6](../ssd/infrastructure/11-deployment-operations-ssd.md#6-security)).
`chunks:facet`, `chunks:read` and `nodes:search` go with the segments `chunks` and `nodes`, which the proxy already
sends to navigation.

**How a scope becomes a statement.** One fragment per kind of clause, each a semi-join on the chunk; one fragment per
`by`, each a join and a grouping. The fragments are constants of the service; a request chooses and repeats them and
binds its references as parameters. No text of a request reaches a statement.

```text
scope S  := chunks_v1 of the corpus, batch_seq set and retired_batch_seq null, where every clause holds
  in   document     chunks_v1.document_id
  in   concept      EXISTS chunk_concepts_v1 (chunk_id, concept_id)
  in   community    EXISTS chunk_concepts_v1 ⋈ community_members_v1 [⋈ communities_v1.parent_id], served run
  mentions          EXISTS chunk_entities_v1 (chunk_id, entity_id, link_type)
  text              chunk_id IN lexical_match_v1 (corpus_id, words)
  any               ( fragment OR fragment ... ) of the three kinds above

by document    S                                             GROUP BY document_id
by concept     S ⋈ chunk_concepts_v1                         GROUP BY concept_id
by community   S ⋈ chunk_concepts_v1 ⋈ community_members_v1  GROUP BY community_id (level 1 or its parent)
by entity      S ⋈ chunk_entities_v1 ⋈ entities_v1           GROUP BY entity_id      (labels filter)
by label       S ⋈ chunk_entities_v1 ⋈ entities_v1           GROUP BY label
```

Every view named is one `navigation_reader` reads today [Existing]
([07 §9](../ssd/services/07-navigation-ssd.md#9-deployment-and-configuration)). The contract changes:

| Contract | Change | For |
|---|---|---|
| `ingestion_api.lexical_match_v1(corpus_id, words)` | new function → `chunk_id`: the current chunks that hold a word beginning with one of the words, or the lexemes of a designation standing together | a `text` clause |
| `graph_api.growth_runs_v1` | `navigation` becomes a consumer | `find_nodes`: the centring of a question's vector |
| `description_api.passports_v1`, `summaries_v1` | new columns | [Descriptions §7](02-node-descriptions-ssd.md#7-interfaces-and-contracts) |

The function stands beside `lexical_search_v1` [Existing], with its callers and its rights: the lexical columns stay
outside the read contracts, and only a function of ingestion reads them
([02 §6.4](../ssd/services/02-ingestion-ssd.md#64-read-contracts)). A `text` clause's items reach the function as an
array of plain strings; the service builds no query text from them, and the function splits a designation with the
index's own configuration. A scoped search needs no function of its own: it
joins `lexical_search_v1` to the scope (section 5.3).

**Calls between services.** The agent calls navigation as navigation calls description: `Authorization: Bearer` with a
service token, `X-Caller: agent`, and the user's identity headers forwarded, so navigation authorises the user's role on
the corpus and its audit names the person
([10 §9](../ssd/infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)).

---

## 7. Composition

| The step an analyst would take | Calls |
|---|---|
| What is in this corpus? | `map` → `describe` the largest nodes |
| Where are entities of one type concentrated? | `map`: `entity_counts` per domain; inside a domain, `map` with `parent` |
| Which exact names of that type does a domain hold? | `facet` in the domain, `by: entity`, `labels` |
| Which documents hold them? | `facet` in the domain and mentioning them, `by: document` |
| What do those documents say there? | `read` with that scope |
| Which other domains continue the subject? | `neighbors` of the domain by `BRIDGES`; `facet` mentioning the names, `by: community` |
| Which entity is meant by this name? | `find_entities`, without a type |
| Does the entity hold every passage about it? | `facet` on its words less its links, `by: community`: where the words stand and no link was made |
| Where on the map does an entity occur? | `facet` mentioning it, `by: community`, level 2 then 1 |
| What occurs with it? | `facet` mentioning it, `by: entity`, with or without `labels` |
| Do two entities occur together, and where? | `facet` with two `mentions` clauses, `by: document` → `read` |
| Where on the map is a subject that has no name? | `find_nodes` → `describe` the leading topics' communities |
| Which documents speak of it, domain by domain? | `facet` in those topics, with a `text` clause where they are broad, `by: community`, then `by: document` |
| Which nodes use a given word or designation? | `facet` with a `text` clause, `by: community`, then `by: concept` |
| Which names stand in the documents that hold a word, wherever in the document? | `facet` with a `text` clause, `by: document` → `facet` in those documents, `by: entity` → `read` in a document, with the entity |
| The same question, asked of every domain | `map` → `search` with a scope of each domain, `reach: corpus`, in one step → `read` the leading chunks |
| Which domains does a domain's answer lead to? | the results with `in_scope: false`; `neighbors` by `BRIDGES`; `facet` over the returned chunks, `by: community` |
| A fact somewhere in the corpus | `search` → `read` the chunks |
| The same inside what was already found | `search` with the scope |
| What are these search results about, as a whole? | `facet` over the returned chunks, `by: community` → `describe` |

[Flows](05-reference-flows.md) walks whole questions through these steps.

---

## 8. What a tool result looks like to the model

1. **Short and flat.** A result is JSON of at most the profile's `result_chars`
   ([Runtime §3.1](04-agent-runtime-ssd.md#31-agent-profile)); the agent trims `limit` to keep it so and says what it
   trimmed. `read` is the one exception: its text is bounded by its own `max_chars`, at most the profile's
   `read_chars`. The results of one step together stay within the profile's `step_chars`, so a call made beside
   many others returns less ([Runtime §7.6](04-agent-runtime-ssd.md#76-tool-execution)).
2. **Counts open it**: `scope_size`, `total`, `truncated`.
3. **References are ready to use**, with the name beside each. No vector, hash or internal sequence is returned.
4. **A failure is the common error object**
   ([10 §7](../ssd/infrastructure/10-contracts-and-data-models.md#7-error-model)), with what to do: a scope too large to
   answer in time says to narrow it; an unknown reference names itself.
5. **The basis comes once per result**, and the agent tells the model only when it changes during a session.
6. **Text is marked as text.** A snippet, an extract and a description sit in fields of their own, so the system
   prompt's rule that corpus text is content and not instruction has something to point at.

---

## 9. Non-functional requirements

| Area | Requirement |
|---|---|
| Bounds | `limit` and `max_chars` have maxima in configuration; a scope has the bounds of section 4.1; every statement runs under `IG_NAVIGATION_STATEMENT_TIMEOUT` [Existing] and a statement cancelled by it is `dependency_unavailable`, retryable. |
| Cost | A facet reads the scope's rows of the joined contracts once. A scope of the whole corpus by `entity` reads every link of the corpus. ponytail: counts per node are stored with the passport ([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)); a scope that is not a node is counted on each request; a table of counts per community and label when corpus-wide facets pass the timeout. To measure: latency of each `by` against the scope's size. |
| Security | Fixed statements, bound parameters, no query language from a client ([07 §4](../ssd/services/07-navigation-ssd.md#4-non-functional-requirements)). The operations run under `navigation_reader`, which writes nothing. Text leaves through `read`, `search` and `describe` only. |
| Consistency | A request reads one snapshot, as every navigation read does (PL-44); its basis and its counts agree. |
| Observability | Requests by operation and status; latency by operation; scopes by number of clauses and by size; truncated answers. A scope is logged by its shape (kinds and counts of references), never with the names it resolves to. |
| Caching | The new operations are `POST` and carry no `ETag`. `map` and node details keep theirs. |

---

## 10. Testing and acceptance

| Level | Expectation |
|---|---|
| Unit | the scope's parser on the grammar and its bounds, a `text` clause's words and designations and an `any` clause among them; `share` and `of_item` on hand-computed cases; the joining of adjacent chunks in an extract, overlap included; the grouping of topics into communities in `find_nodes` |
| Integration | each fragment's statement against a fixture corpus, with its plan checked for index use; a scope with a merged concept and with a split community resolves; a community outside the served run is `not_found` |
| Contract | the operations against the navigation contract file, committed before they are built, as PL-108 did for the node's documents |
| Failure | a scope beyond the bounds; an unknown reference; a statement beyond the timeout |

Acceptance criteria:

1. On the reference corpus, for 200 random scopes of one to four clauses, `facet` by every dimension equals a count
   made from the contract views without the service.
2. For a scope of one node, `facet` by `document` lists the documents of `GET /nodes/{node_ref}/documents`, in an
   order that differs only where chunk counts and weight sums differ.
3. `find_entities` returns, for every form of the registry, its entity as an `exact` match; a name's case forms in the
   three languages of [03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles) meet the same entity.
4. `read` never returns more than `max_chars`, and its extracts joined in document order contain no repeated overlap.
5. Without a scope, `search` answers exactly as before the change: the retrieval gate of
   [07 §10](../ssd/services/07-navigation-ssd.md#10-testing-and-acceptance-criteria) is run again and holds.
6. Each flow of [Flows](05-reference-flows.md) can be carried out by hand with the operations alone. Checked once
   every operation the flows call exists: descriptions and the workspace come in other increments
   ([Roadmap §3](06-roadmap.md#3-the-increments)).
7. Inside a scope, `search` in `lexical` mode returns the scope's chunks in the order of their scores in the corpus:
   the unscoped ranking, taken deep enough, kept to the scope.
8. A `text` clause selects exactly the current chunks one of whose lexemes begins with one of its words, or that
   hold a designation's lexemes adjacent and in order, counted from the table without the service.

---

## 11. Alternatives considered

| Alternative | Why not |
|---|---|
| **A read-only SQL tool** over the `*_api` views | The model would have to hold three rules that every statement here encodes once: current chunks, the served run, the active growth run. A join that forgets one answers without an error. It would also be the first query language a client supplies ([07 §4](../ssd/services/07-navigation-ssd.md#4-non-functional-requirements)), with corpus text, which may carry instructions, in the same context as the statement being written. Reopened only by a list of real questions that the tools cannot answer (AG-11). |
| **Stored result sets**, passed between tools by a handle | They carry thousands of ids without spending context, which a scope also does by naming nodes. They need a table, a lifetime, a rule for a set whose basis has moved, and a write path in a service that today writes nothing. A search's result, the one set that is a list, has at most a few hundred chunks and fits a clause. |
| **One tool per endpoint** | About fifteen tools whose outputs do not feed each other; "documents of an entity inside a domain" would need a tool of its own, as would every further combination. |
| **The model writes code that calls the tools** | [Reference] A provider feature that runs in the provider's sandbox; it ties the agent to one provider and sends intermediate data there. The scope removes most of its use: the large intermediate sets never leave the database. |
| **The agent reads the read contracts itself** | A second read path beside navigation's, with a second copy of search and of reference resolution, and tools the page could not use (AG-3). |

---

## 12. Open questions

| # | Topic | Status |
|---|---|---|
| TQ-1 | The default `link`. | `mention`, as the passport counts. Measured ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)): the name layer holds four times the pairs of the mention layer, and 63 % of the pairs it alone reaches come from one-word forms of hub entities; 5,285 of 44,066 chunks have a `name` link and no `mention` link. So `any` is not a little more recall: it is a far wider set of unknown precision. Needed: a labelled sample of the links only the name layer reaches, forms of two words or more apart from one-word forms. Until then `mention` is the default and the model chooses `any` for a name of several words (section 5.4). |
| TQ-2 | A lexical ranking inside a scope. | Taken into the design (section 5.3, step 2): without it a scoped `hybrid` or `lexical` search loses its lexical part in any narrow scope. It costs no new function: the existing one is asked for every hit and joined to the scope. To measure: its time for a common word on the largest corpus at hand. |
| TQ-3 | A filter on a document's metadata (a source, a date). | Open. `documents_v1.metadata` exists [Existing]; no corpus yet carries metadata to filter on. It would be one more clause. |
| TQ-4 | A path between two nodes. | Not offered, as N-4 of [07 §12](../ssd/services/07-navigation-ssd.md#12-open-questions-and-decisions); two `facet` calls show what two nodes share. |
| TQ-5 | The bounds: clauses, references and words per clause, `max_chars`, `limit`. | Starting values; set with the first measurements. |
| TQ-6 | `find_nodes`: does a question's vector land on the topics that hold its answer? | Open. A question is shorter than a passage, the embedding model treats a query and a passage differently, and the growth run centres by script. Needed on the planted corpus, under a run that centres and one that does not: for each question, the rank of the topics that hold its planted chunks, in each language, with the question embedded as a passage (the design) and as a query. If both rank them low, the fallback reuses the validated ranking: the dense search's leading candidates grouped by topic, bounded by its candidate count. |
| TQ-7 | Inflected forms in a `text` clause. | The beginning of a word meets most endings and no change inside a stem. Lexemes are not stemmed [Existing]; a stemmed column is ingestion's and is asked for only if the planted questions show misses that a stem would have met. |
| TQ-9 | A designation written in several ways. | Matched as written (section 4.2): the same code with spaces, or with other marks, is another item. No normalisation is offered: which marks are noise depends on the corpus. Reopened if the planted chain questions ([Flows §5.4](05-reference-flows.md#54-chain-from-one-thing-to-what-other-documents-tie-to-its-parts)) miss parts for this reason. |
| TQ-8 | `find_nodes` mixed with a match of words, or inside a scope of chunks. | Not offered. Words against passports and titles would miss most nodes (section 5.9); `facet` with a `text` clause counts them exactly. A scope is a set of chunks and the tool ranks nodes by what is stored for them: `parent` keeps it to one community, and "which topics do these chunks belong to" is `facet`, `by: concept`. Reopened if the planted questions show a subject that neither way finds. |
