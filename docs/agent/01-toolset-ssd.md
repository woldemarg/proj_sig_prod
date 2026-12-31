# 01. Toolset Specification

| | |
|---|---|
| **Status** | Built: the scope and the operations of `navigation` ([07](../ssd/services/07-navigation-ssd.md) §6.1 and §7.3 to §7.9, [gate](../reports/scope-operations.md)), and the nine tools as the model sees them ([13 §7](../ssd/services/13-agent-ssd.md#7-processing-logic-and-state-transitions), [gates](../reports/agent-service.md)). The server for outside agents (AG-16, section 6.1) is accepted and not built |
| **Owners** | `navigation` (the operations behind the graph tools); `agent` (the tool definitions the model sees, and `notes`) |
| **Amends** | [07 Navigation](../ssd/services/07-navigation-ssd.md): six new operations, and `POST /search` extended; what the map and a node's details needed is built (A1, A2); [02 Ingestion](../ssd/services/02-ingestion-ssd.md): one lexical function in its contract, and two keys of a document's metadata given a meaning |
| **Decisions** | AG-2, AG-3, AG-11, AG-14, AG-16 in [Overview §10](00-agent-overview.md#10-decision-register) |

Evidence tags as in [Overview](00-agent-overview.md). An untagged statement is of the built system, but for section 6.1,
which is [Proposed]. Where this document differs from [07](../ssd/services/07-navigation-ssd.md) on an operation or from
[13](../ssd/services/13-agent-ssd.md) on a tool, they hold. A default or a field of section 5 that 07 does not give is
the tool's.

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
| T5 | **Every identifier in an answer is a reference** that another call accepts as it is, and comes with the name a person would use, so the model does not look names up. A node's is its `node_ref`; a document's, `document:<id>`, is this set's own: [Existing] a document is not a node of navigation's API, which gives a `document_id`, and a search result names its chunk by `chunk_id`. |
| T6 | **Counts first.** An answer opens with the size of the scope; text comes only from `read`, `search` snippets and `describe`. |
| T7 | **A tool is an HTTP operation of `navigation`**, with a fixed statement built from fixed fragments and bound parameters. The page may call it too. |

---

## 3. Functional requirements

| # | Requirement |
|---|---|
| TL-1 | A scope combines membership in nodes, links to entities and words of the text, by conjunction of clauses, each a disjunction of one kind or of several, with negation. A clause on entities or on words can be read at the level of the document: it then holds for every chunk of a document that has one such chunk. |
| TL-2 | Every graph tool accepts a scope and reads current chunks only: sealed and not retired, as search reads them ([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). |
| TL-3 | A community in a scope is read in the served run; a concept in the active growth run; a merged or split node resolves to its successors and the answer says so (NAV-10). |
| TL-4 | The top of the map, or a node's parts, can be listed with sizes, titles, top terms and entity counts by label, and, without a model, with the leading names and document titles of each node. [Existing] since A1 and A2. |
| TL-5 | A node's description and passport can be read, and the description generated when absent or stale. [Existing] since A2. |
| TL-6 | Chunks can be searched by a question inside a scope, every part of the ranking computed inside it. |
| TL-7 | Entities can be found by name, exactly and by their words, with their label and degrees. |
| TL-8 | A scope's chunks can be counted by document, concept, community of either level, entity and entity label; each item with the scope's share of it and its share of the scope. |
| TL-9 | Text can be read by reference or by scope within a budget of characters: a chunk, or a document's part inside the scope as one extract. A document is read on from where an extract stopped, and a chunk together with its neighbours. |
| TL-10 | A node's neighbours can be listed by relationship, within the existing bounds. |
| TL-11 | Every answer names its `basis`. |
| TL-12 | Nodes can be found by a subject that has no name: the topics nearest a question, with their communities and domains. |
| TL-13 | A scope can be held to the documents of a period and of given kinds, where the corpus's documents carry a date and a kind; a result names a document with both, and documents can be listed newest first. |

---

## 4. The scope

### 4.1 Grammar

```text
scope  := {"all": [clause, ...]}      every clause holds; without a clause: every current chunk of the corpus
clause := {"in": [node_ref, ...]}     the chunk belongs to at least one of these nodes
        | {"mentions": [entity_ref, ...], "link": "mention" | "name" | "any", "within"?: "document"}
                                      the chunk is linked to at least one of these entities
        | {"text": [word, ...], "within"?: "document"}
                                      the chunk's text holds a word that begins with one of these,
                                      or a designation written as one of these
        | {"dated": {"from"?: date, "to"?: date}}
                                      the chunk's document carries a date in this range
        | {"kind": [word, ...]}       the chunk's document is of one of these kinds
        | {"any": [clause, ...]}      the chunk satisfies at least one of these clauses
        | {"not": clause}             the chunk does not satisfy the clause
```

`link` defaults to `mention`. With `within: document` a `mentions` or a `text` clause holds for every chunk of a
document that has one chunk satisfying it. A scope holds at most 8 clauses, a clause at most 200 references or 20 words
of 100 characters each. `any` holds two to four clauses of the first three kinds and counts as one; `not` wraps a clause
of the first three kinds or a `kind` clause. So a scope is a conjunction of disjunctions and nothing deeper. A
`mentions` or a `text` clause inside `any` may carry `within: document` as it may outside it: each branch is read at its
own level.

A clause of `all` that holds the keys of several forms is read as a clause for each of them: `{"text": [...],
"mentions": [...]}` says what `{"text": [...]}, {"mentions": [...]}` says, since every clause of `all` is to hold, and a
model that writes it so is not sent back for it. `link` goes with `mentions`, and `within` with the one of `mentions`
and `text` that the clause holds. A clause with `within` beside both of them, with one of these two keys and no form
that takes it, or with a key that is unknown, is refused as it was written. The clauses are counted after that, so a
scope still holds 8, and an error lies in the clause as it was sent. Under `any` and `not` a clause of several forms
stays an error: either of them or both is not said there. The schema that a tool sends names one form a clause, as
before.

`any` exists for one need above all: the entity layer and the words of the text are two ways to the same passages,
and neither is complete. An extractor misses mentions and types some unevenly; a form the registry never saw has no
link at all. "The chunks linked to this entity, or holding its words" is one set, counted, searched and read once,
and it can be written into a note as the scope a finding rests on.

`within: document` exists for a second need the flows showed (L12 of
[Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)): what a document ties together need not stand in one passage. A
document names an organization on its first page and lists items many pages later; it is signed by people its text
does not mention again. "The chunks of the documents that mention this entity" is one set, of any number of documents,
where an `in` clause lists 200 of them. It is the middle of three distances at which "what is tied to this" is asked:
the same passage, the same document, the same part of the map. Each wider one finds more and ties less.

### 4.2 Belonging

| Reference in `in` | A chunk belongs when | Read through [Existing] |
|---|---|---|
| `document:<uuid>` | it is a chunk of the document's current version; the id is the document's own, a UUID | `ingestion_api.chunks_v1` |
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

An item of a `text` clause may also be a **designation**: letters and digits with marks between them and no space, such
as `AB-14.02/C`, at least three letters and digits in all. [Existing] The lexical index splits such a string at its
marks, here into `ab`, `-14.02` and `/c`: no lexeme begins with the whole, and its pieces are too short or too common to
look for one by one. A designation of letters alone is held whole and in parts: `ab-cd` is `ab-cd`, `ab` and `cd`. A
designation is therefore matched as written: its lexemes at the distances the index gives them, and every lexeme that
ends the designation, the whole one too, matched by its beginning. So `AB-14` meets `AB-14.02/C`. The rest of its series
may be split in another way, and the rule follows it: `AB-14C` is one lexeme more, held whole, and is met by a lexeme
that begins with the whole item; `AB-14.02.03` loses its sign, and is met by its number without the sign and before a
point. [Measured] Of 805 forms made of 35 items and 23 continuations each item meets every one of its own, and it meets
neither a neighbouring designation (`AB-14.03/C` for `AB-14.02/C`) nor the same one written with spaces. Two limits
stay. A designation written in another way is another item of the clause, and the model lists the ways it has seen
(TQ-9). And where the index joins what stands before a designation to it, as in a path (`x/AB-14`), the item does not
begin the lexeme and is not met. A mark the index does not keep, such as an apostrophe, is not told from a space, nor is
a sign before a number with a point in it: `AB-14` meets `AB 14.5`. A number written in groups is split and matched the
same way.

**At the level of the document.** With `within: document` a chunk satisfies a `mentions` or a `text` clause when a
current chunk of its document does. Two such clauses hold for a chunk whose document satisfies each, in whatever
passages. A document that gathers unrelated texts ties them all, so what this level finds is a lead, and the passage
that states the tie is read before it is stated
([Flows §5.5](05-reference-flows.md#55-roster-everything-of-one-kind-that-is-tied-to-one-thing)).

**A document's date and kind.** [Existing] A document carries free metadata, given when it is registered
(`documents_v1.metadata`, [02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)); ingestion's API
returns it. Two of its keys have a meaning for a scope: `date`, the day the document gives for itself or, failing that,
its file's, as an ISO 8601 date; and `kind`, one short word of the loader's choosing for what sort of document it is. A
chunk satisfies a `dated` clause when its document's date lies within the bounds, both included, and a `kind` clause
when its document's kind is one of the words. A document without a date satisfies no `dated` clause, and an answer
counts such documents apart (section 4.4). The tools read nothing else of the metadata. What a loader writes there is
outside this set: a corpus loaded without the two keys answers as before them, and a question of time then rests on the
dates its text happens to state (L6 of [Flows §6.2](05-reference-flows.md#62-limits-the-walk-found)).

**A value of another form.** [Existing] The metadata is free JSON: ingestion checks its size and no key
([02 §6](../ssd/services/02-ingestion-ssd.md#6-interfaces-and-contracts)), and that stays so. The reading
decides. A `date` counts only when it is a string of the form `YYYY-MM-DD` with a month from `01` to `12` and a
day from `01` to `31`; any other value is no date, and its document is among the `undated`. A `kind` counts only
when it is a string of 1 to 32 characters; any other value is no kind. The form is checked by a pattern and a
date is then compared as text, with no cast, so no value a loader wrote can fail a statement, and one badly written
document cannot stop the turns of its corpus. A day its month does not have passes the pattern: it sorts inside its
month, at most three days from a real date, so it cannot lead a list by years or stretch the corpus's span.

**As the document stands, not as of the basis.** [Existing] A registration replaces a document's metadata at once,
while the chunks of its new version become current only when their batch is sealed
([02 §6](../ssd/services/02-ingestion-ssd.md#6-interfaces-and-contracts)). The two keys are read as the
document carries them at the time of the read. A count under a `dated` or a `kind` clause can therefore move while
the basis stands still, and a finding kept with such a scope is counted again as of the day it is run
([Memory §5](03-working-memory-ssd.md#5-a-note)). Holding the keys to a basis would put them on the document's
version, a change of ingestion that AG-14 does not take.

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
| the chunks of every document that mentions an entity | `{"all": [{"mentions": ["entity:55"], "within": "document"}]}` |
| an entity's chunks, in the documents that somewhere hold a designation | `{"all": [{"mentions": ["entity:71"]}, {"text": ["AB-14.02/C"], "within": "document"}]}` |
| an entity's chunks in the documents of one year | `{"all": [{"mentions": ["entity:55"]}, {"dated": {"from": "2025-01-01", "to": "2025-12-31"}}]}` |
| a domain without its documents of one kind | `{"all": [{"in": ["community:7"]}, {"not": {"kind": ["<kind>"]}}]}` |

Aliases are handled by the list: an entity and its other forms, each a separate entity under the `exact` resolution
profile, go into one `mentions` clause.

### 4.4 Resolution and errors

- A reference to a merged or split node is replaced by its successors
  ([07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy), reference
  resolution); the answer carries `resolved: [{from, to: [...]}]`.
- A reference to an unknown node, to a community outside the served run, to a retired node or to a document without a
  current chunk is `not_found`, naming the reference, and in its `details` each such. A malformed scope, or one beyond
  the bounds, is `invalid_request`.
- An answer to a request that carries a scope says `scope_size: {chunks, documents}`, the scope's current chunks and
  their documents, so the model sees at once that a scope is empty or far larger than it meant. With a `dated` clause
  the size also holds `undated`, the documents that satisfy the scope's other clauses and have no date, so the model
  sees how much a question of time leaves out. A request without a scope is answered without either and, but for a
  `parent` of `find_nodes`, without `resolved`: nothing is counted that nobody asked for.
- A request that takes a scope refuses a key it does not know, at every level of it: a misspelt clause is an error,
  and not a wider scope.

---

## 5. The tools

| Tool | Returns for a scope | Operation |
|---|---|---|
| [`map`](#51-map) | the top level, or a node's parts, with passports in brief | `GET /map` (extended, built); without `parent` also `GET /status/documents` (new, built) and `GET /status/entity-types` |
| [`describe`](#52-describe) | a node's description and passport | `POST /nodes/{node_ref}/summary`, `GET /nodes/{node_ref}` |
| [`search`](#53-search) | chunks ranked for a question | `POST /search:batch` (new, built), which answers each of several questions as `POST /search` (extended, built) answers it |
| [`find_entities`](#54-find_entities) | entities by name | `POST /entities:search` (new, built) |
| [`find_nodes`](#59-find_nodes) | topics and communities by subject | `POST /nodes:search` (new, built) |
| [`facet`](#55-facet) | counts of the scope over one dimension | `POST /chunks:facet` (new, built) |
| [`read`](#56-read) | text, within a budget | `POST /chunks:read` (new, built) |
| [`neighbors`](#57-neighbors) | a node's neighbours | `GET /nodes/{node_ref}/neighbors` |
| [`notes`](#58-notes) | the workspace | the agent's own store ([Memory](03-working-memory-ssd.md)) |

`map`, `describe`, `find_nodes` and `neighbors` take a node or none, not a scope: `map`, `describe` and `neighbors`
read what is stored for nodes, and `find_nodes` makes its own search, of the corpus or of the community that its
`parent` names.
The other graph tools take a scope. The tables below give the operation's answer; what the model is shown of it is [13
§7.1](../ssd/services/13-agent-ssd.md#71-the-tools).

### 5.1 `map`

Orientation. The top of the hierarchy, or the parts of one node.

| | |
|---|---|
| Input | `parent?` (a community's `node_ref`; without it, the top level) |
| Output | `corpus?`, `nodes[]` `{node_ref, level, size, title, lead, top_terms, entity_counts, entity_counts_partial, documents, summary_state}`, `edges[]` `{source, target, weight}`, `truncated`, `basis` |

[Existing] `GET /map` gives all of it but `corpus`, and [07
§6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy) defines the fields;
the tool sends no `bbox` and no `limit`: the bound of its result chooses among three forms, as for the card. How the
model reads them: `entity_counts` answers "where are the entities of this type concentrated" for a whole level in one
call; `entities` grows with a node, and `density`, the type's mentions per chunk of the node, is the figure to compare
nodes by; `edges` are `BRIDGES` between the returned nodes, heaviest first.

**A map without descriptions.** [Existing] A node has a `title` and a `lead` only once it is described: by default the
domains are, in advance, and nothing below them; under a profile of version 2, or a corpus that binds none, there is no
`lead`, and under a passport profile without entities no `entity_counts`. The card says what the node is without a model
too, by its `top_terms`, the three leading names of its three leading types, and the titles of the documents its
representative chunks come from, three at most. So the model chooses where to go from a cold map, and asks for a
description only of the nodes it goes into.

**The corpus's facts.** Without `parent` the answer opens with `corpus`: `{documents, chunks, dated: {documents, from,
to}, kinds: [{kind, documents}], other_kinds, entity_types: [label]}`. It says what a turn's questions can rest on
before any is asked: whether the documents carry dates and over which span, of which kinds they are, and which types the
extractor marks ([Existing] `GET /status/entity-types`; a corpus may have types of its own, [03
§3.1](../ssd/services/03-entity-ssd.md#31-extractor-profile)). A kind of thing that has no type among them has no
entities: it is found by its subject and its words, and listed by reading: `find_nodes`, then `read` in the leading
topics, on with `from`. `kinds` holds the twelve kinds with most documents and `other_kinds` the number of the rest, so
the line is bounded whatever a loader wrote. In a card the facts are one line, kept in each of its forms.

The document facts are read from `GET /status/documents`, an operation beside `GET /status/entity-types`.
[Existing] The page polls `GET /status` for progress ([07
§8](../ssd/services/07-navigation-ssd.md#8-integration-requirements)), and that read is one row of watermarks. The
document facts are a count over every document's metadata: the agent asks for it once at an opening, and the poll never
does. The documents counted are those that hold a current chunk, the ones an empty scope counts: [Existing]
`documents_v1` also keeps deleted documents and those whose first batch is not sealed. ponytail: counted on each call,
with no index and no stored count ([Measured] 0.06 s over 44,000 chunks); kept beside the watermarks when a corpus makes
the count slow.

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
parts hold: the sum of its sources' shares, which the tool adds up from the stored row. `passport` is the node's
passport, its entity profile included. [Existing] The rest is a stored row's, as
[06 §5](../ssd/services/06-description-reconciliation-ssd.md#5-data-model-and-persistence) defines it, and how a text is
written is [06 §7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared).

`text` is in the one language the corpus's `summary` profile names, whatever the language of the question; the answer's
language is the agent's own setting. A node whose source was read as a passport can be asked for again with `refresh`
once that part is described: `upgradable` says when.

A description that is absent or stale is generated by the request, in one model call by default. The wait is the tool's,
in the catalogue (section 6.1), and not navigation's:

1. The tool asks for JSON. The request answers at once and the generation goes on without a connection to hold
   ([06 §6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only)).
2. It reads the node again every two seconds until its state leaves `generating`, or until the profile's
   `limits.describe_seconds` ends ([Runtime §3.1](04-agent-runtime-ssd.md#31-agent-profile)).
3. At the end of the wait it returns the passport with `state: generating`. The model works on from the passport and
   may ask again later: the generation continues, and a second call meets the same claim and starts nothing.

The wait is sized for one call, and several nodes asked for in one step share it: up to four take one call's time at the
default slots. [Measured] A description of version 3 takes about 6 seconds, and a cold domain under a profile that
writes the parts first (`generate`) about 30 ([gates](../reports/node-descriptions.md)): a first `describe` returns its
text under the shipped profile, and may return before it when several domains are asked together under the other.
[Existing] In a corpus that binds no `summary` profile a node without a text is refused as `conflict` ([06
§6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only));
the tool turns that into the passport with `state: absent` and the reason (`why`), and the agent works from passports
and text. A text that is there is given whatever the request came to, and the reason only where the model asked for
another.

### 5.3 `search`

Chunks for a question, optionally inside a scope.

| | |
|---|---|
| Input | `query`, `mode` (`hybrid`, `bridge`, `lexical`; default `bridge`), `scope?`, `reach?` (`scope` or `corpus`, with a scope in `bridge` mode; default `scope`), `k` (100 at most [Existing]) |
| Output | `results[]` `{ref, score, rank, role, via?, in_scope?, snippet, document: {ref, title, date, kind}, topics: [{ref, community}]}`, `mode_used`, `scope_size`, `basis` |

[Existing] Without a scope it is `POST /search` as built
([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). With a scope, each part of the ranking is computed inside
it:

1. The dense ranking is the exact cosine of the question to the scope's vectors, as `dense_search_v1` computes it for
   the corpus.
2. The lexical ranking is the corpus's ranking kept to the scope: `lexical_search_v1` [Existing], asked for every hit
   and not for its leading ones, less those outside the scope, inside navigation's statement, the best kept. The
   corpus's leading candidates for a common word mostly lie outside a narrow scope; taken from that short list, as a
   candidate outside it takes 0 today (PL-45), the lexical part of a scoped search would be empty where it is most
   needed. The scores stay those of the unscoped search, with the corpus's statistics; a score's share, which the fusion
   adds, is of the scope's best. No list of chunks is sent to a function: the scope is a condition of the same
   statement, in the same database. ponytail: every hit of the corpus is scored and the scope kept after; a function
   that takes the scope's condition when a common word in a large corpus makes that slow.
3. In `bridge` mode the seeds are the scope's top two, not the corpus's. With `reach: scope` a bridge is kept when it is
   in the scope. With `reach: corpus` a bridge may lie anywhere, and each result says whether it is `in_scope`: a search
   that starts inside one domain then finds what its names lead to in another, which is what a bridge is for.

Every result names its `document`, with a scope or without one; `in_scope`, `scope_size` and `resolved` come with a
scope only. `mode = lexical` inside a scope is step 2 alone. [Existing] When the question cannot be embedded, when the
corpus's embedding profile is not the gateway route's, or when that profile centres its vectors, the answer is lexical
and says `mode_used: lexical` ([07 §8](../ssd/services/07-navigation-ssd.md#8-integration-requirements)); the model
reads `mode_used` and does not take such a result for a search by meaning. ponytail: the scoped dense ranking scans the
scope's vectors; an index when a scope of that size is too slow.

[Proposed, PL-206] **Where a passage lies.** Every result names the `topics` that hold its chunk: the active ones, the
heaviest first and three at the most, each with its community in the served run
([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). A found passage is then a way onto the map: the topic it
lies in is a scope to read or to count in, and a node that `describe` tells of. The agent's tool shows the heaviest as
`in` with each passage, and once a result the three that hold the most of its passages, where a profile turns that on
and the result's room holds it ([13 §7.1](../ssd/services/13-agent-ssd.md#71-the-tools)).

### 5.4 `find_entities`

The registry by name. The way in for a question that starts from a name.

| | |
|---|---|
| Input | `name`, `labels?`, `scope?`, `limit` |
| Output | `scope_size?`, `resolved?`, `items[]` `{ref, name, label, status, redirect, match, chunks, mention_degree, name_degree, anchor_status, name_status, specificity}`, `total`, `truncated`, `basis` |

The name is read as the registry reads a mention: without a leading article and the marks around it, then brought to
the shared word form (`canon` and `words` in `ig_common.forms`). So a name copied from a text meets its form, as its
case forms do ([03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles)), but for a form the dictionary reads
as another word. Three matches, in this order:

- `exact`: a form of the entity equals the name's words, with its leading article or without, or the entity's own name
  equals the name, as written or as the registry reads it, letter case aside;
- `words`: a form holds every word of the name as a whole word, in any order;
- `prefix`: every word of the name begins a word of a form, so a stem or a shortened name meets its longer forms.

The second half of `exact` is for the entities no form leads to. [Existing] The registry's contract shows the forms
that name projection uses: long enough, of six words at most, not a number. [Measured] On the lifelong demonstration's
corpus 1,165 of 89,963 mentioned entities (1.3 %) have none, most of them longer than six words. ponytail: that half
takes the name's letters, not its lemmas.

The agent's tool says beside the entities how they are read, by a `scope` with a `mentions` clause, since a model of
modest size otherwise asks `read` for passages by numbers of its own ([13 §7.2](../ssd/services/13-agent-ssd.md#72-the-loop)).

Within a match, entities come by `mention_degree` descending, then by id. `name` is the canonical form; `label` the
entity's type. With a `scope`, `chunks` counts the scope's chunks linked to the entity by a `mention`, and entities
with none are left out; without one it is the entity's `mention_degree`, which counts the same link.

The tool returns candidates, not a decision: several entities may carry one name (two people, or one name in two
languages), and the model either tells them apart by where they occur or takes them together in one `mentions` clause.
A form in another script, an abbreviation or a different spelling matches none of the three: the profile flow looks
for those by where they occur ([Flows §4](05-reference-flows.md#4-profile-one-named-entity)).

The two degrees say which link to read. An entity whose `name_degree` is far above its `mention_degree` has a form
that the text holds more often than the extractor marked it. For a form of two words or more those chunks are likely
the entity, and `link: any` reads them too; how likely is not measured (TQ-1). For a one-word form they are often the
common word: on the measured corpus most of the name layer's extra reach is of that kind
([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)).

Reads [Existing] `entity_api.forms_v1`, `entity_api.entities_v1`, `graph_api.entity_nodes_v1`, and with a scope
`graph_api.chunk_entities_v1`. ponytail: a `words` or `prefix` match scans a corpus's forms; a word index on the forms
when a registry is too large for that.

### 5.5 `facet`

The scope's chunks counted over one dimension. This is the tool that moves between kinds of node.

| | |
|---|---|
| Input | `scope?` (left out, the whole corpus), `by` (`document`, `concept`, `community`, `entity`, `label`, `chunk`), `level?` (1 or 2, with `community`; default 2), `labels?` (with `entity`), `link?` (with `entity` and `label`; default `mention`), `order?` (`chunks`, `of_item`, `own`, or `date` with `document`; default `own` with `entity`, else `chunks`; none with `chunk`), `limit`, `cursor?` |
| Output | `scope_size`, `resolved`, `items[]`, `total`, `truncated`, `next_cursor`, `basis` |

An item, by `by`:

| `by` | Item | Fields beyond `ref` |
|---|---|---|
| `document` | a document holding chunks of the scope | `title`, `date`, `kind`, `chunks`, `share`, `of_item` |
| `concept`, `community` | a node the scope's chunks belong to | `level`, `title`, `top_terms`, `size`, `chunks`, `share`, `of_item` |
| `entity` | an entity linked to chunks of the scope | `name`, `label`, `anchor_status`, `chunks`, `share`, `of_item`, `specificity` |
| `label` | an entity type | `label`, `entities`, `chunks` (no `ref`) |
| `chunk` | a chunk of the scope | `document: {ref, title, date, kind}`, `snippet`, `weight` |

Three numbers, the same for every dimension:

- `chunks`: the scope's chunks that belong to the item;
- `share`: `chunks` over the scope's chunks: how much of the scope lies in the item;
- `of_item`: `chunks` over the item's own current chunks in the corpus: how much of the item lies in the scope. The
  item's chunks are counted as `chunks` counts them, each once: a node's distinct chunks and not the sum of its
  concepts' members, an entity's chunks by the same `link`. So it never passes 1.

They generalise the two shares of `GET /nodes/{node_ref}/documents` [Existing], where the scope is one node: `share`
is the document's share of the node and `of_item` the node's share of the document, counted in chunks where that
operation sums membership weights. A high `of_item` with a low `share` is an item that lives almost wholly in this
scope; the reverse is an item that passes through it.

Notes:

- A chunk activates several concepts, up to the growth profile's `top_k_assign`, so the shares of concepts, and of
  communities, may sum to more than 1.
- `by = label` gives, per entity type, the distinct entities and the linked chunks: the entity profile of a passport
  ([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)) for a scope that is not a node.
- `by = chunk` lists the scope itself, heaviest first: by the sum of the chunk's membership weights in the concepts and
  communities the scope names, else by its best link score to the entities the scope names, else by id. A clause names
  its references alone or inside `any`; a `not` names nothing.
- Items come by `chunks` descending, then by reference; `order = of_item` ranks by `of_item` among items with at
  least two chunks in the scope, so that a single stray chunk does not lead the list.
- `order = own` ranks by `chunks` times `of_item`: the items that are both large in the scope and mostly inside it. It
  is the default for entities, because a count alone leads with the names that are frequent everywhere. [Measured] Of a
  domain's eight leading names by count, a median of 5.5 are hub entities and 4 have half their mentions in the domain;
  by `own`, 3 and 7 ([Descriptions §4.3](02-node-descriptions-ssd.md#43-the-profile)). `anchor_status` is the entity's
  place in the graph (`singleton`, `bridging`, `hub`), so a hub is seen for what it is wherever it stands in the list.
- `order = date`, with `document`, lists the newest documents first and those without a date last; the documents
  of one date, and those without one, come by reference, so a list read page by page neither repeats nor skips a
  document. It answers "what are the latest documents on this" without a guessed range, and with it a list's `date`
  column reads as a timeline.

### 5.6 `read`

Text, on purpose and within a budget.

| | |
|---|---|
| Input | `refs?` (chunks and documents), `scope?`, `from?` (a chunk), `around?` (0 to 3; default 0), `max_chars` |
| Output | `scope_size?`, `resolved?`, `extracts[]` `{document: {ref, title, date, kind}, chunks: [ref], starts, text, complete, next, topics: [{ref, community}]}`, `chars`, `truncated`, `left: {documents, chunks}`, `basis` |

- A **chunk** reference gives the chunk's text.
- A **document** reference gives its current chunks in document order as one extract. With a `scope`, only the
  document's chunks inside the scope: adjacent chunks are joined once, without the overlap repeated, by their offsets in
  their section's text (`char_start`, `char_end`;
  [02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)), and a gap between two runs is marked. This
  is "the part of the document that belongs to this topic".
- **Which chunk says what** is a part of the answer: `starts` holds the place in `text` where each chunk's part begins,
  and the agent's tool gives the model the text chunk by chunk, under their references. A statement is then cited by
  the chunk that makes it, also from a document read whole.
- A **scope** without references gives the scope's text as one extract per document, documents by their share of the
  scope.
- **On from a chunk.** With one document in `refs`, `from` names a chunk of it, and the extract begins there, in the
  document's order ([Existing] `chunks_v1.ordinal`). An extract that stops before the last chunk it was to hold carries
  `next`, the first one it did not reach, and the same call with `from` set to it reads on. A long document, or a table
  that runs over many chunks, is read to its end in as many calls as its length needs, each chunk once. An extract
  begins with the whole of its first chunk, so where that chunk overlaps the last one of the answer before, the
  characters they share are given again. With a `scope`, the extract holds the document's chunks inside it.
- **With its neighbours.** `around` gives every chunk of the references, or of the scope, with that many chunks
  before and after it in its document, joined as one extract. A row of a table is then read with its heading, and a
  sentence with the paragraph before it, where the scope's names or words chose the one chunk and not the other. The
  neighbours need not lie in the scope. A document's chunks and their neighbours are one list, made first and the same
  in every call; the budget, `from` and `next` move along it, so a neighbour too comes once.
- **Where it lies.** [Proposed, PL-206] An extract names the `topics` that hold the most of the chunks it gives, by
  the sum of their weights in each, three at the most and each with its community, as a result of `search` names a
  passage's (section 5.3).

The budget is shared: each extract may take an equal part of `max_chars`, and what one leaves unused passes to the next.
An extract holds whole chunks, and also where the part is shorter those up to the first one that was asked for, its
neighbours before it included, as long as what is left of `max_chars` holds them; the first document for which too
little is left ends the answer. So a small budget over many documents gives the first of them a passage each, with what
was asked for in it, and not all of them crumbs. Only the answer's first extract may stop short of that chunk, when the
whole of `max_chars` does not reach it: it holds as many chunks as fit, or its first one cut, when that alone is longer
than `max_chars`. `complete` says that the extract reached the end of its list with no chunk
cut; `left` counts the documents without an extract and the chunks not reached. `max_chars` has a maximum in
configuration. Within one document `from` goes on; a scope of many the agent reads on by the same call, which leaves out
what the context holds ([13 §7.1](../ssd/services/13-agent-ssd.md#71-the-tools)). The agent's tool asks for three neighbours of a chunk where the model says
nothing of them ([13 §7.1](../ssd/services/13-agent-ssd.md#71-the-tools)). The text is the corpus's, untrusted,
and is returned as data ([Runtime §4](04-agent-runtime-ssd.md#4-non-functional-requirements)).

### 5.7 `neighbors`

A node's links in the graph.

| | |
|---|---|
| Input | `node_ref`, `limit` |
| Output | `nodes[]`, `edges[]`, `truncated`, `basis` |

[Existing] as built ([07 §7.4](../ssd/services/07-navigation-ssd.md#74-bounded-expansion)). The node's kind says which
link is meant: `BRIDGES` from a community, to learn which ones border it; `RELATED_TO` from a concept; `CO_MENTIONED`
from an entity, which has no weight, so `facet` by `entity` over the entity's chunks is the weighted form of the same
question. Each node's title or name comes with the answer, as its `label` (T5). A walk over other links or of more than
one step (`GET /subgraph`) is not offered: `facet` in a scope and `read` lead from a node to its entities, documents and
text.

### 5.8 `notes`

The workspace of the session: `view`, `create`, `str_replace`, `insert`, `delete`, `rename`, `search` and `deprecate`
over the agent's notes. Specified in [Memory §6](03-working-memory-ssd.md#6-the-notes-tool).

### 5.9 `find_nodes`

The map by subject. The way in for a question that names no entity: a condition, a process, a kind of event.

| | |
|---|---|
| Input | `query`, `level?` (0, 1 or 2; default 0), `parent?` (a community: only the nodes under it), `limit` |
| Output | `resolved?` (with a `parent`), `items[]` `{ref, level, title, lead, top_terms, summary_state, entity_counts, entity_counts_partial, documents, size, score, community, domain, concepts, passages: [{ref, document}], parent: {ref, title, top_terms, summary_state}}`, `mode_used`, `total`, `truncated`, `basis` |

A node is ranked by the passages of a search that lie in it. The question is searched as `search` searches it in
`hybrid` mode ([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)), by the same vector, and its 50 best
passages are counted by the topics that hold them (`graph_api.chunk_concepts_v1`): a topic's `score` is the share of
those passages, 50 at the most, that lie in it. So the answer is where what answers the question lies. A subject that is a small part of a
topic is found so, which the topic's centre does not show: [Measured] the first five communities hold 0.83 of such a
subject's sentences on a made-up corpus, where by the cosine to the topics' centres, the first design, they held
0.13; on a real corpus they hold 0.61 of a subject's passages where the centres held 0.69 ([report](../reports/scalable-navigation.md#n21-find_nodes-by-the-passages-of-a-search-issue-514),
TQ-6). The depth of 50 is the best of four that were read: a deeper pool fills with passages that are near any
question of the field.

A topic comes with its `community` and its `domain`, so one call shows how a subject spreads over the map. With
`level` 1 or 2 the passages are counted by community: one that lies in two topics of a community counts once, and
`concepts` is the number of the community's topics that hold one. `parent` is the tool's way to ask "where inside
this domain": the passages are then the 50 best of a search inside that community, counted by the nodes under it. Of
the corpus's 50 a small community would hold none.

[Proposed, PL-206] **What a listed node comes with.** A list of nodes by three raw terms each says little of where
to read: [Measured] of the 870 nodes that the tool listed in the recorded turns over a real corpus, 804 had no
description ([report](../reports/graph-exploration.md)). So a node comes with the card that the map shows of it
without a model (section 5.1): the state of its description and, where it has one, its title and lead; its entities
by type with the leading names of each; its leading documents. It comes with `passages`, the two best of the
question's passages that lie in it, each by its document: what to read first. And with `parent`, the community next
above it by its title or terms and the state of its description, since a model that goes on from a list mostly goes
to that community (plan, the recorded turns). All of it is read for the nodes of the page alone
([07 §7.9](../ssd/services/07-navigation-ssd.md#79-topics-by-subject)). The agent's tool shows it where a profile
turns it on ([13 §7.1](../ssd/services/13-agent-ssd.md#71-the-tools)).

Only active topics are listed, and only the nodes that hold one of the passages: `total` is their number. A topic
left without a chunk is `dormant` [Existing]. A topic grown after the served run is
in no community yet (section 4.2 reads a concept in the active growth run, a community in the served one): it is listed
at level 0 with a null `community` and `domain`, and stands in no group and under no `parent`. A scope may name it.

It goes by meaning and by words, as `hybrid` search does. The vector's part reaches a subject told in another
language than the question's, where a `text` clause reaches one language's words; how much of the pool it brings
across languages is not measured, and the question's words decide much of the pool: the 50 by the vector alone share
13.5 passages with it at the median on a made-up corpus and 18 on a real one. The two combine: `find_nodes` for the
topics, then `facet` and `read` in a scope of those topics, narrowed by a `text` clause where a topic is broader than
the subject.

**Nodes by a word.** The count is not mixed with a match of the question's words against the nodes' passports and
titles: a passport holds a handful of terms, and a node has a title only once it is described, so most nodes that
use a word would not be met. The lexical way to nodes reads every chunk instead: `facet` with a `text` clause, `by:
concept` or `by: community`, counts where the words occur, exactly. A term of art, a code or a designation is found
that way, and a subject by `find_nodes`; a question that has both uses both.

A `level` must be below the `parent`'s; another is `invalid_request`, since nothing of it lies under the parent.

When the question cannot be embedded, the topics are ranked by the share of the question's words that their titles and
top terms hold, those that hold none left out, and the answer says `mode_used: lexical`, as search does.

Reads [Existing] what `search` reads, and `graph_api.concepts_v1`, `graph_api.chunk_concepts_v1`,
`analytics_api.community_members_v1`, `analytics_api.communities_v1`, `description_api.passports_v1`,
`description_api.summaries_v1`. ponytail: a call costs a search, 1.0 s on the measured corpus and 2.2 s with eight at
once; an index of the vectors when a corpus makes that slow (issue #542).

---

## 6. Navigation operations

All under `/v1/corpora/{corpus_id}`, role `reader`, conventions of
[10 §9](../ssd/infrastructure/10-contracts-and-data-models.md#9-http-api-conventions).

| Method and path | Status | Change |
|---|---|---|
| `POST /search` | extended, built | the request gains `scope` and `reach`, and refuses a key it does not know; a result gains `document`, whose `date` and `kind` are the metadata's, and keeps its `chunk_id`, by which the page opens it. With a scope a result also says `in_scope`, and the answer `scope_size` and `resolved` |
| `POST /search:batch` | new, built | up to 12 questions under one mode, `k`, scope and reach; `answers`, each what `POST /search` answers for its question alone ([07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)). The agent's `search` asks its things by it |
| `POST /entities:search` | new, built | section 5.4 |
| `POST /nodes:search` | new, built | section 5.9 |
| `POST /chunks:facet` | new, built | section 5.5 |
| `POST /chunks:read` | new, built | section 5.6 |
| `GET /status/documents` | new, built | the corpus's document facts: their number, how many carry a date and over which span, and their kinds (section 5.1). `GET /status` does not change |

`GET /map`, `GET /nodes/{node_ref}` and `POST /nodes/{node_ref}/summary` serve the tools as A1 and A2 left them
[Existing] ([07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy)).
[Existing] Results there name a chunk by `chunk_id` and a document by `document_id`; the operations of
the table that are new give references (T5), and a tool makes them from the ids of the others.

The `POST` operations that are new take their input as a JSON body, as `POST /search` does, since a scope does not
fit a query string; none of them changes anything, so none takes an `Idempotency-Key`. `GET /status/documents` takes the
corpus from its path, as the other status reads do. `entities` is a new path segment: the edge proxy's navigation route
has it ([11 §6](../ssd/infrastructure/11-deployment-operations-ssd.md#6-security)). `chunks:facet`, `chunks:read`,
`nodes:search`, `search:batch` and `status/documents` go with the segments `chunks`, `nodes`, `search` and `status`,
which the proxy already sends to navigation.

**How a scope becomes a statement** is [07 §7.5](../ssd/services/07-navigation-ssd.md#75-the-scope), and a facet's is
[07 §7.6](../ssd/services/07-navigation-ssd.md#76-the-facet). Each clause lists its chunks, in constant text with bound
parameters, and the clauses are put together as the sets they are: `INTERSECT` for `all`, a union for `any`, `EXCEPT`
for `not`. No text of a request reaches a statement. Every view read is one that `navigation_reader` read before ([07
§9](../ssd/services/07-navigation-ssd.md#9-deployment-and-configuration)). The contract changes:

| Contract | Change | For |
|---|---|---|
| `ingestion_api.lexical_match_v1(corpus_id, words)` | new function → `chunk_id`: the current chunks that hold a word beginning with one of the words, or a designation written as one of them (section 4.2) | a `text` clause |
| `ingestion_api.documents_v1` | no column changes; the keys `date` and `kind` of `metadata` are given a meaning ([02 §5](../ssd/services/02-ingestion-ssd.md#5-data-model-and-persistence)) | the `dated` and `kind` clauses; a document's date and kind in a result |
| `ingestion_api.chunks_v1` | unchanged; `ordinal` is read | `read` on from a chunk, and a chunk's neighbours |

The function stands beside `lexical_search_v1` [Existing], with its callers and its rights: the lexical columns stay
outside the read contracts, and only a function of ingestion reads them ([02
§6.4](../ssd/services/02-ingestion-ssd.md#64-read-contracts)). A `text` clause's items reach the function as an array of
plain strings; the service builds no query text from them, and the function splits a designation with the index's own
configuration. A scoped search needs no function of its own: it keeps of `lexical_search_v1`'s hits those of the scope
(section 5.3).

**Calls between services.** The agent calls navigation with the user's identity headers forwarded, `X-User-Id` and
`X-User-Roles`, so navigation authorises the user's role on the corpus
([10 §9](../ssd/infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)), and with the turn's correlation
id. [Existing] Navigation checks no service token: the network is its boundary, as it is for the proxy's requests.

### 6.1 The same tools for an outside agent

AG-16: the graph tools of section 5 can be served to an agent of another make by a server of the Model Context
Protocol (MCP), a second deployable of the service `agent`. It is not built in the first version
([Roadmap A6](06-roadmap.md#a6-later)). What is fixed now is that building it later copies nothing and changes
nothing in the agent.

[Reference, S8] The protocol's revision 2026-07-28: a server lists its tools, each a name, a description and a JSON
Schema of its input; a client's model calls one by name with JSON arguments; a result is text, and may carry the
same as structured JSON; a tool's failure is a result marked as an error, which the model reads and acts on. The
protocol has no session: what one call must hand to the next is a value in a result that comes back as an argument.

| The protocol asks | Here already | Fixed now, for A5 |
|---|---|---|
| what a tool does | an HTTP operation of `navigation` (T7, AG-3), which holds every statement and every rule of the graph | nothing more: a second caller needs a reader's identity to forward, as the agent does |
| a name, a description and an input schema per tool | the definitions the loop sends to the gateway, in the same three parts ([Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools)) | one **tool catalogue**: per tool its definition, its call of navigation and the form of its result. It is a module of the agent's code that imports nothing of the loop, the workspace, the ledger or the graph library ([Runtime §11](04-agent-runtime-ssd.md#11-implementation-considerations)) |
| a result a model reads | section 8: short flat JSON, counts first, text marked as text | the form is the catalogue's; the bound on its size, and the time `describe` waits for a description (section 5.2), are arguments: the profile's in the loop, settings of its own in a server |
| a failure as a result | section 8, point 4: the common error object, with what to do | nothing more |
| no session between calls | T2: a scope is sent with the call, a reference stays valid, every result names its basis | the corpus is an argument of every catalogue call: the loop fills it from the session, a server from the client's call |
| the server checks who may read | `navigation` authorises the reader whose identity the caller forwards ([Runtime §9](04-agent-runtime-ssd.md#9-deployment-and-configuration)) | the same pattern for a second caller |
| how the tools go together | the system text ([Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop)) | its paragraphs on the graph and the tools are kept apart from the loop's own rules (notes, sources, the answer), so a server can hand them to a client with the tools |

Not served, being a session's and not the graph's: `notes` and the workspace, the ledger and the citation check,
the budgets and the hand-off. An outside agent keeps its own memory and answers for its own sources. What it gets is
what the agent gets: counts first, references that stay valid, a basis on every result.

The server is the same image started by another entry point ([Existing] a service's deployables are threads of one
process on a single node, chosen by the entry point's flag, and splitting them later changes no code: [11
§2.1](../ssd/infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)), behind a route of its own at the
edge proxy. It holds no state and no model: the model is the outside agent's.

What is left for the time it is built is TQ-12 (section 12).

Not taken: the agent reaching its own tools through that server from the first version. Every step would cross one
more service, and the bound that a step's results share and the ledger would sit on the far side of a protocol.
[Reference, S8] The adapter that turns such a server's tools into tools of the graph library asks for the earlier
major line of the protocol's Python package. The catalogue called in the process and the catalogue served by a
server are one code path with two callers.

---

## 7. Composition

[Flows](05-reference-flows.md) walks whole questions through the tools, call by call. Steps that no flow shows as such:

| The step an analyst would take | Calls |
|---|---|
| Where inside a domain is one type concentrated? | `map` with `parent`: `entity_counts` per community |
| Which nodes use a given word or designation? | `facet` with a `text` clause, `by: community`, then `by: concept` |
| What did the corpus say of a subject in one period? | the subject's scope with a `dated` clause: `facet`, `search`, `read` |
| What are these search results about, as a whole? | `facet` over the returned chunks, `by: community` → `describe` |
| Which names of a type are only passing through a node? | `facet` in it, `by: entity`, `labels`, `order: chunks`: a high count with a low `of_item` |

---

## 8. What a tool result looks like to the model

1. **Short and flat.** A result is JSON, and after it, where one may be named, what to do next, of at most the profile's
   `result_chars` ([Runtime
   §3.1](04-agent-runtime-ssd.md#31-agent-profile)); the catalogue cuts a listing at an item and says how many of how
   many fit; a page of `facet` is asked for again as long as what fits, so that its cursor goes on from the last item
   shown. `read` is the one exception: its text is bounded by its own `max_chars`, and its result by the profile's
   `read_chars`. The results of one step together stay within the profile's `step_chars`, so a call made beside many
   others returns less ([Runtime §7.6](04-agent-runtime-ssd.md#76-tool-execution)).
2. **Counts open it**: `scope_size`, `total`, `truncated`; and of a listing that is cut how many of its items fit, of a
   level of the map what its form leaves out.
3. **References are ready to use**: an item names itself in `ref`, with its name or title beside it. No vector, hash or
   internal sequence is returned. A document comes with its `date` and `kind` where its metadata holds them (section
   4.2), null where it does not: the model sees how recent a source is, and of what sort, without asking.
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
| Cost | A facet by `entity` reads the links of the scope's chunks, and each entity's own chunks as a stored number ([Roadmap, A5.0](06-roadmap.md#a50-stored-degrees-of-an-entity)); by `concept` or `community` it reads the corpus's memberships whole. ponytail: counts per node are stored with the passport ([Descriptions §4](02-node-descriptions-ssd.md#4-the-passports-entity-profile)); a scope that is not a node is counted on each request. [Measured] Latency of each `by` against the scope's size: [the gate's report](../reports/scope-operations.md#times). A clause `within: document` reads the links, or the lexical matches, of whole documents: for an entity that most documents mention it is the corpus, which `scope_size` shows at once. |
| Security | Fixed statements, bound parameters, no query language from a client ([07 §4](../ssd/services/07-navigation-ssd.md#4-non-functional-requirements)). The operations run under `navigation_reader`, which writes nothing. Text leaves through `read`, `search` and `describe` only. |
| Consistency | A request reads one snapshot, as every navigation read does (PL-44); its basis and its counts agree. |
| Observability | One JSON log line per request of a scope's operation: the operation, its status and seconds, the scope's shape (the kinds of its clauses and the counts of their references, never a name), its size, whether the answer was cut short. Counters by operation are left to Stage 10, which adds them to every service's API at once: none has them today [Existing]. |
| Caching | The new `POST` operations carry no `ETag`, and `GET /status/documents` carries none: a registration changes its answer without a batch. `map` and node details keep theirs. |

---

## 10. Testing and acceptance

| Level | Expectation |
|---|---|
| Unit | the scope's parser on the grammar and its bounds, a `text` clause's words and designations and an `any` clause among them; a clause read `within: document`, alone and as a branch of `any`, and the `dated` and `kind` clauses beside a document that carries neither, one whose `date` is of another form, names a month 13 or is not a string, and one whose `kind` is an object or longer than its bound; the date order over several documents of one date, read in pages; `share` and `of_item` on hand-computed cases; the joining of adjacent chunks in an extract, overlap included; an extract read on with `from` and widened with `around`; the grouping of topics into communities in `find_nodes` |
| Integration | each fragment's statement against a fixture corpus, with its plan checked for index use; a scope with a merged concept and with a split community resolves; a community outside the served run is `not_found`; `GET /status/documents` timed on a corpus of the reference corpus's number of documents |
| Contract | the operations against the navigation contract file, committed before they are built, as PL-108 did for the node's documents |
| Failure | a scope beyond the bounds; an unknown reference; a statement beyond the timeout |

Acceptance criteria:

The criteria are read on the gate's corpus: a copy of the lifelong demonstration's, 44,066 current chunks in three
languages, with synthetic dates and kinds written on the copy.

1. For 200 random scopes of one to four clauses, `facet` by every dimension equals a count made from the contract views
   without the service, in `chunks`, `share` and `of_item`.
2. For a scope of one node, `facet` by `document` lists the documents of `GET /nodes/{node_ref}/documents`, in an
   order that differs only where chunk counts and weight sums differ.
3. `find_entities` returns, for every form the registry's contract shows, its entity as an `exact` match, and every
   mentioned entity for its own name; a name's case forms in the
   three languages of [03 §3.2](../ssd/services/03-entity-ssd.md#32-resolution-profiles) meet the same entity.
4. `read` never returns more than `max_chars`, and no extract repeats an overlap of its chunks.
5. Without a scope, `search` answers exactly as before the change: in every field that existed the answers equal those
   of the release before it, on the same database. [Measured] 600 searches, equal. The retrieval gate of [07
   §10](../ssd/services/07-navigation-ssd.md#10-testing-and-acceptance-criteria) was not run again, its saved questions
   being gone ([report](../reports/scope-operations.md)).
6. Each flow of [Flows](05-reference-flows.md) can be carried out by hand with the operations alone. Checked once
   every operation the flows call exists: descriptions and the workspace come in other increments
   ([Roadmap §3](06-roadmap.md#3-the-increments)).
7. Inside a scope, `search` in `lexical` mode returns the scope's chunks in the order of their scores in the corpus:
   the unscoped ranking, taken deep enough, kept to the scope.
8. A `text` clause selects exactly the current chunks one of whose lexemes begins with one of its words, or that
   hold a designation as section 4.2 matches it, counted from the table without the service.
9. A clause read `within: document` selects exactly the current chunks of the documents that hold a current chunk
   satisfying the same clause without it, counted from the contract views without the service.
10. `read` of one document, repeated with `from` set to each answer's `next` until none is given, returns every
    current chunk of the document once, in its order. With `around: n` an extract holds each chosen chunk and the
    `n` chunks before and after it, where the document has them.
11. A `dated` clause selects exactly the chunks of the documents whose date lies within its bounds, and `undated`
    counts the scope's other documents. On a corpus whose documents carry no date, every scope with a `dated` clause
    is empty and says how many documents it left out. A document whose `date` is of another form is counted in
    `undated`, and no scope and no opening fails on it.

---

## 11. Alternatives considered

| Alternative | Why not |
|---|---|
| **A read-only SQL tool** over the `*_api` views | The model would have to hold three rules that every statement here encodes once: current chunks, the served run, the active growth run. A join that forgets one answers without an error. It would also be the first query language a client supplies ([07 §4](../ssd/services/07-navigation-ssd.md#4-non-functional-requirements)), with corpus text, which may carry instructions, in the same context as the statement being written. Reopened only by a list of real questions that the tools cannot answer (AG-11). |
| **Stored result sets**, passed between tools by a handle | They carry thousands of ids without spending context, which a scope also does by naming nodes. They need a table, a lifetime, a rule for a set whose basis has moved, and a write path in a service that today writes nothing. A search's result, the one set that is a list, has at most a few hundred chunks and fits a clause. |
| **One tool per endpoint** | About fifteen tools whose outputs do not feed each other; "documents of an entity inside a domain" would need a tool of its own, as would every further combination. |
| **The model writes code that calls the tools** | [Reference] A provider feature that runs in the provider's sandbox; it ties the agent to one provider and sends intermediate data there. The scope removes most of its use: the large intermediate sets never leave the database. |
| **The agent reads the read contracts itself** | A second read path beside navigation's, with a second copy of search and of reference resolution, and tools the page could not use (AG-3). |
| **Relations and attributes extracted by a chat model at indexing** (who provides what, who holds which role), stored as rows and queried | [Reference] GraphRAG's way ([Overview §5.1](00-agent-overview.md#51-graphrag)). It would answer a list question from rows, without reading. It costs a model call per chunk at loading (K3, K4), and a relation the extraction did not foresee is still read from the text. Here a list is drawn from the entity layer and each row's tie is read when it is asked for ([Flows §5.5](05-reference-flows.md#55-roster-everything-of-one-kind-that-is-tied-to-one-thing)). Reopened if the reference flows show the reading per row to be what makes a list too slow or too costly (AG-13). |
| **A tool that computes over a table's values** (a sum, a comparison of two columns) | The graph holds a table as the text it was turned into. Counting which names share its rows is `facet`; nothing here adds up its cells. A question that needs that belongs to a tool that reads the table as data, outside this set. |

---

## 12. Open questions

| # | Topic | Status |
|---|---|---|
| TQ-1 | The default `link`. | `mention`, as the passport counts. Measured ([Descriptions §11.1](02-node-descriptions-ssd.md#111-measured-on-a-real-corpus)): the name layer holds four times the pairs of the mention layer, and 63 % of the pairs it alone reaches come from one-word forms of hub entities; 5,285 of 44,066 chunks have a `name` link and no `mention` link. So `any` is not a little more recall: it is a far wider set of unknown precision. Needed: a labelled sample of the links only the name layer reaches, forms of two words or more apart from one-word forms. Until then `mention` is the default and the model chooses `any` for a name of several words (section 5.4). |
| TQ-2 | The time of a lexical ranking inside a scope. | The ranking itself is in the design (section 5.3, step 2). [Measured] Over 44,066 chunks, for the same eight words: 0.25 s at the median inside a small scope against 0.19 s without one, 0.44 s against 0.33 s over more than 10,000 chunks; for the commonest word 0.20 s against 0.17 s, and 0.38 s against 0.17 s ([report](../reports/scope-operations.md#times)). |
| TQ-3 | Counts by a document's kind or by period. | Not offered; added when the flows show the model guessing at ranges. The filter itself is AG-14 (section 4.2). [Existing] No corpus yet carries the two keys, so the clauses were read at the gate on synthetic values (section 10). |
| TQ-4 | A path between two nodes. | Not offered, as N-4 of [07 §12](../ssd/services/07-navigation-ssd.md#12-open-questions-and-decisions); two `facet` calls show what two nodes share. |
| TQ-5 | The bounds: clauses, references and words per clause, `max_chars`, `limit`. | Starting values; set with the first measurements. |
| TQ-6 | `find_nodes`: does a question's vector land on the topics that hold its answer? | **Closed** (PL-202, issue #514): it does not for a subject that is a small part of a topic, and `find_nodes` no longer compares a question with the topics' centres. What was [Measured] of that comparison, under a run that centres, a question embedded as a passage: the five topics that lead hold 0.23 and 0.19 of what was planted for a question in 0.09 and 0.11 of the corpus, but of a subject that has no name next to none at the median; five communities, 0.63 and 0.67 in 0.51 and 0.71 of it, little or no better than their size ([report](../reports/agent-service.md#what-the-plan-is-for-a-study-on-two-models-2026-12-29), `tools/agent/places.py`). The planted corpora lay a subject over the trades at random. On a real corpus, whose 18 questions in two languages are counted by every passage of a subject's documents, the five topics that lead hold 0.43 in 0.03 of the corpus at the mean, and five communities 0.74 in 0.22 of it; yet they are above the five largest communities on 10 of the 18 alone, too few for the rule that was set (S0b, [report](../reports/agent-map-and-cases.md#the-map-of-a-real-corpus-a5h2-issue-499)). Where a subject is a sentence in documents that are about something else, version 2 of the planted corpora, its topic is ranked no better than by chance: on `dev-cases-2` the one that holds most of it stands 47.5th of 59 at the median, where chance would put it 30th, since the subject is 0.09 of its passages and the centre is of the rest ([report](../reports/agent-map-and-cases.md#why-find_nodes-cannot)). Embedded as a query the question did no better: the five communities held 0.15 for 0.13 of such a subject's sentences, and 0.69 for 0.69 on the real corpus. So the fallback that this row named is what is served: the leading passages of the validated search grouped by node. By the first 50 of the `hybrid` ranking the five communities hold 0.83 of the sentences on `dev-cases-2`, 0.50 on `test-cases-2`, which was kept apart and read once, and, on the real corpus, 0.61 of a subject's passages on the 13 questions below the ceiling and 0.78 on all 18. S0b is still missed on all three, so the places of a question are not shown to a model (`context.places` stays off) ([report](../reports/scalable-navigation.md#n21-find_nodes-by-the-passages-of-a-search-issue-514)). |
| TQ-7 | Inflected forms in a `text` clause. | The beginning of a word meets most endings and no change inside a stem. Lexemes are not stemmed [Existing]; a stemmed column is ingestion's and is asked for only if the planted questions show misses that a stem would have met. |
| TQ-9 | A designation written in several ways. | Matched as written (section 4.2): the same code with spaces, or with other marks, is another item. No normalisation is offered: which marks are noise depends on the corpus. Reopened if the planted chain questions ([Flows §5.4](05-reference-flows.md#54-chain-from-one-thing-to-what-other-documents-tie-to-its-parts)) miss parts for this reason. |
| TQ-8 | `find_nodes` mixed with a match of words, or inside a scope of chunks. | Not offered. Words against passports and titles would miss most nodes (section 5.9); `facet` with a `text` clause counts them exactly. The tool searches the corpus, or one community by its `parent`; "which topics do these chunks belong to" is `facet`, `by: concept`. Reopened if the planted questions show a subject that neither way finds. |
| TQ-10 | A clause read at the level of a section. | Not offered. [Existing] A section has a heading path (`sections_v1`), and under the `recursive_char` chunking a document is one section, so today a section is the document. With a parser that gives sections ([02 §3](../ssd/services/02-ingestion-ssd.md#3-functional-requirements), ING-4) it is the closer distance for a long document that gathers unrelated texts, and an extract can name the heading it stands under. Added with the first corpus chunked by sections. |
| TQ-12 | The tools served to outside agents (AG-16). | Foreseen, not built (section 6.1). Open until it is: which corpora are served out, since their text then reaches a model that the gateway does not govern ([ADR 0008](../ssd/adr/0008-llm-gateway.md) covers this system's own calls), so a corpus is served only when it is given that, as a profile is bound; how an outside client proves who it is; whether `describe` may start a model call on an outsider's request; a bound on calls per client. |
| TQ-11 | A snippet cut around the match. | Decided on 2026-12-26 and built (PL-179, [07 §7.3](../ssd/services/07-navigation-ssd.md#73-search)): a snippet is the 200 characters of a chunk that hold most of the words of the query, the items of the scope's `text` and the names of its `mentions`, and the first 200 where none stands in it. It was reopened by A5's gate, for a reason other than the one foreseen: the flows did not spend their steps on it, they passed such chunks by. Of the 182 planted items that the lists of the synthetic corpus missed on the configured model, 67 had been in a listing whose 200 characters did not show them; about as many, 65, were lost beside the passage that names a roster's subject. On `claude-sonnet-5-5` they were 28 and 79 ([report](../reports/agent-service.md#results-on-test-2026-12-26)). |
