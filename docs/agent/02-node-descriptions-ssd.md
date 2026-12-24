# 02. Node Descriptions: the Design and its Reasons

| | |
|---|---|
| **Status** | Built (AG-4, AG-5; accepted by the owner, 2026-12-23): [plan](../plans/node-descriptions.md), [gates](../reports/node-descriptions.md). Version 3 is the default of new corpora (owner, 2026-12-24) |
| **Owner** | `description` |
| **Specified in** | [06 Node Description Service](../ssd/services/06-description-reconciliation-ssd.md), which states what is built. This document keeps why it is so, what was measured, how the texts are judged and what is open |
| **Decisions** | AG-4, AG-5 in [Overview §10](00-agent-overview.md#10-decision-register); PL-135 to PL-146 of the [traceability matrix](../ssd/traceability-matrix.md) |

Evidence tags as in the [README](README.md#how-to-read-a-statement-in-these-documents). An untagged statement here is
of the built system. Where it and `docs/ssd` differ, `docs/ssd` holds.

---

## 1. Purpose and scope

An analyst who opens a domain, a community or a topic wants to know two things: what is in it, and why these texts
are together. The agent wants the same, as the cheapest way to decide where to read. One function serves both:

1. **The entity profile** of a node's passport, without a model: how many entities of each type the node holds, how
   often its chunks mention them, and the leading names of each type.
2. **The description**: a text that a chat model writes in one call from the node's three largest parts, and the
   service caches. A topic is described from the documents that contribute most to it, a community from its largest
   topics, a domain from its largest communities. A part is read from its description where it has one and from its
   passport where it has none, so a description costs one call whenever it is asked for, and the cache fills from the
   nodes that readers and the agent open. A description cites its sources, says what joins the parts, and is written in
   the one language the profile names.

A description is stored where a summary is: the table, the contract, the endpoint and the event keep the name
`summary`. "Description" names the text of version 3.

---

## 2. Context and architectural position

```mermaid
flowchart TB
    subgraph PASS["Passport (no model)"]
        CE["chunk–entity links<br/>entity labels"] --> NE["node_entities<br/>per concept"]
        NE --> EP["entity_profile<br/>concept, community, domain"]
    end
    subgraph DESC["Description (chat model, cached)"]
        DOC["a topic's leading documents:<br/>their part inside the topic"] --> D0["topic description"]
        D0 -->|"3 largest topics:<br/>description, else passport"| D1["community description"]
        D1 -->|"3 largest communities:<br/>a description's lead and the passport, else the passport"| D2["domain description"]
    end
    EP --> D0
    EP --> D1
    EP --> D2
    D2 --> NAV["navigation: map, node panel, describe"]
    EP --> NAV
```

The work is done by the jobs and the generation step that passports and summaries had ([06
§7.2–§7.5](../ssd/services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts)):
the design added no deployable, no job type and no event.

---

## 3. Functional requirements

The requirements are DE-13 to DE-16 of [06
§3](../ssd/services/06-description-reconciliation-ssd.md#3-functional-requirements), beside DE-5 to DE-12, which a
description meets as a summary does. The plan names them by this design's own numbers: DE-13 is ND-1 and ND-2, DE-14 is
ND-3 and ND-4, DE-15 is ND-6 and ND-9, DE-16 is ND-13, and DE-5 is ND-14. Two more are about what the text says, and
only a reader can judge them (section 10):

| # | Requirement |
|---|---|
| ND-7 | A description says what the sources have in common and, when they have little, says that. |
| ND-8 | The material given to the model states how much of the node the sources cover, so that the text can say what they leave out. |

The other four are rules of the service: calls side by side within its slots (ND-5) and the progress a reader is told
(ND-11), 06 [§7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared) and
[§6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only);
no text sent where no `summary` profile is bound (ND-10), its criterion 2; version 2 served as before (ND-12), section
6.4.

### 3.1 Passport profile: new parameters

`entities.kept_per_node` (5,000) and `entities.per_label` (5): [06
§3.1](../ssd/services/06-description-reconciliation-ssd.md#31-passport-profile). Section 4.2 gives the reason for the
first. A corpus bound to an earlier passport profile gains the entity profile by a `repassport` campaign ([09
§8](../ssd/infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)).

### 3.2 Summary profile: version 3

The parameters, their values and the whole shipped profile are in [06
§3.2](../ssd/services/06-description-reconciliation-ssd.md#32-summary-profile). The values were starting values; the
owner kept them after the [A2 gate](../reports/node-descriptions.md#gate-a2-descriptions-of-version-3) (PL-145). Two
follow from others:

- `output.max_tokens`, 2,000, follows from the text's bounds: 3,500 characters at 2.2 characters a token are about
  1,600 tokens, and the two closing lines about 50 more. A cap below that cuts a valid text at its end, where the title
  and the links are, and the answer then fails its shape. The route's own bound must not be lower, since the gateway
  refuses a request that asks for more than its route allows; the `summary` route of the repository allows 4,096.
- A change of `language` is a change of profile: every text then reads `stale`, stays on the map in the earlier
  language, and is written in the new one when it is next asked for or pre-warmed.

---

## 4. The passport's entity profile

### 4.1 What is counted

The entities that a node's chunks mention, of every status: a name that occurs once is still a name of its type, and a
hub is counted too. `top_entities` differs, and keeps bridging anchors only.

Only `mention` links are counted. The name layer (`name` links: a known form found in a chunk's words) reaches far
more, and much of what it adds is not a name. [Measured] On the corpus of section 11.1 it holds four times the pairs
of the mention layer, and 63 % of the pairs it alone reaches come from about 1,200 hub entities whose form is one
word. Summed into the profile, those would count a common word as a name of its type. How many of the name layer's
other links are the entity is not measured (TQ-1 of the [Toolset](01-toolset-ssd.md#12-open-questions)). Until it is,
the profile counts spans, and `facet` is to count either layer on request.

### 4.2 Stored counts

`node_entities` holds how many of a concept's chunks mention each entity, the `entities.kept_per_node` highest counts of
each ([06 §5](../ssd/services/06-description-reconciliation-ssd.md#5-data-model-and-persistence)). The cut is by count
because the stored rows feed sums; which names lead a list is decided when the list is made (section 4.3). The cap cuts
nothing on the measured corpus, whose largest concept holds 4,993 entities; at 200 it would cut a third of the concepts,
and a domain would show two thirds of its entities (section 11.1). The margin is thin, though: a larger corpus will pass
it (NQ-13).

### 4.3 The profile

Its shape and its figures are in [06
§5](../ssd/services/06-description-reconciliation-ssd.md#5-data-model-and-persistence). `entities` and `chunks` of a
type grow with the node; `density`, the type's mentions over the node's memberships, is the figure to compare nodes of
different size by. Names lead by `chunks` times `of_item`, the part of the entity that lies in the node.

**Why not by count, and why not by specificity.** The names that tell a node from its neighbours are the ones that
live in it. A count puts first the names that are frequent everywhere. The rank of DE-3, `chunks` times
`specificity`, does less: `specificity` falls with the logarithm of an entity's spread and a hub's count
outweighs it. [Measured] On the corpus of section 11.1, of a domain's eight leading names:

| Ranked by | Hub entities among the eight | With half or more of their mentions in the domain | Their median count |
|---|---|---|---|
| `chunks` | 5.5 | 4 | 54.5 |
| `chunks` × `specificity` | 5 | 6 | 54.5 |
| `chunks` × `of_item`, as built: summed from concepts | 4 | 7 | 47 |
| the same from distinct chunks, as `facet` is to count | 3 | 7 | 43.75 |

(Medians over the 20 domains; "half of their mentions" is counted in distinct chunks in every row.) The built rank
shares 7 of its 8 names with the exact one at the median domain, 4 at the least, and 6 at level 1. Its lead over
`specificity` is one name of eight. Hubs are not left out by their status either: 154 of the 218 hub entities have half
or more of their mentions in one domain, and are what that domain is about. The same rank orders every list of a
node's names: the card of the map and the lines a description is given (section 5.3), and is to order `facet` by
entity ([Toolset §5.5](01-toolset-ssd.md#55-facet)). Whether the cards then tell the domains apart to a reader is open
(NQ-12).

### 4.4 Communities

A community's profile is summed from the stored rows of its member concepts, never from the chunks ([06
§7.3](../ssd/services/06-description-reconciliation-ssd.md#73-passports-and-summaries-of-communities-descriptionrefresh_communities),
step 1). Two approximations follow, both stated in the profile and the panel:

- `capped` is true when a member concept holds more entities than it stores, or is left out of the sums. The figures
  are then lower bounds.
- A chunk that activates two concepts of the community is counted in both, as the community's `size` counts memberships.
  So `of_item` is an overestimate above a concept, and reaches 1 early. [Measured] A domain's eight leading names share
  a median of seven with the list by distinct chunks, a community's six, and 19 of the 63 communities share four or
  fewer ([report](../reports/node-descriptions.md#gate-a1-entity-profiles-under-a-repassport)).

The exact figure for any node is to be `facet` with `by: label` ([Toolset §5.5](01-toolset-ssd.md#55-facet)), which
counts distinct chunks from the links on request.

ponytail: per-concept counts capped at `entities.kept_per_node`, summed upwards; an exact count per run from the
links (one grouped statement per level) when the lower bound misleads on a real corpus. [Measured] No concept of the
corpus of section 11.1 reaches 5,000.

### 4.5 What it answers

| Question | Read |
|---|---|
| Which domains are about people, which about organisations? | `entity_counts` of the map's nodes, by `density` ([Toolset §5.1](01-toolset-ssd.md#51-map)) |
| Who are the leading names of a type in this community? | the label's `top` |
| Is this topic held together by names or by vocabulary? | the profile beside `top_terms` |
| Does a type concentrate in one part of a domain? | the profiles of its children |

---

## 5. The description

### 5.1 What a description is

A text of a few paragraphs, in one language (section 5.5):

1. **The lead**: two or three sentences that say what the node is about. It stands alone: `GET /map` gives it with
   every node of a level, for the agent's `map` tool, and a domain reads it of its parts.
2. **The body**, three paragraphs in a fixed order, so that an analyst and the agent find the same thing in the same
   place:
   - **what joins**: what the sources have in common, or that they have little;
   - **the parts**: what each source contributes, and where the sources differ;
   - **the rest**: what the terms, the names and the listed parts show about the part of the node the sources do not
     cover, a part that does not fit the others included; where the sources are the whole node, how well it holds
     together instead.

   A paragraph carries the marks `[n]` of what its statements come from, always a source.
   A listed part or a neighbour is named in the links, not marked.
3. **The title**, and the **links** to the node's other parts and neighbours.

Stored with it: its **sources**, each with its share of the node. The text is plain; a mark is the only notation.

It is not a list of findings with ratings, as a GraphRAG community report is [Reference]
([Overview §5.1](00-agent-overview.md#51-graphrag)): the reader is an analyst deciding where to look, and a rating would
be the model's guess. Nor does it carry headings or lists: the order of its paragraphs is its structure, and the text
stays plain for the map, for the panel and for the parent that reads it as a source.

### 5.2 A topic's context

A topic is described from documents: which, and what the request says of them, is in
[06 §7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared). The reasons:

- **A floor beside the share.** The sources are the documents of the highest share of the topic among those of which a
  fifth or more of the chunks lies in it: the documents that are, in good part, about this topic. When fewer pass, the
  list is filled by share alone.
- **The floor counts chunks, not weight.** A chunk's weight is divided among up to `top_k_assign` topics, three in every
  shipped growth profile, and a document spreads over many, so few documents put a fifth of their weight into one topic.
  [Measured] On the corpus of section 11.1 a document's chunks reach a median of 11 topics; three documents pass a floor
  of 0.2 in 51 % of the topics counted in chunks and in 19 % counted in weight, and none passes in 26 % and in 60 %.
- **The figures are material for the text.** A topic whose three sources hold 70 % of it and are each mostly about it is
  a tight one; a topic spread thinly over two hundred documents, none of which passes the floor, is a recurring theme
  or a loose grouping, and the description should read differently. The model is given the numbers to say which.

### 5.3 A community's context

A community, of either level, is described from its three largest parts. What the request holds is in
[06 §7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared). The reasons:

- **What joins the parts is computed, not guessed**: the terms and the names that two of them share, and the ties
  between them in the graph. The ties do not depend on shared words, and a corpus of several languages needs that:
  parts about one subject in two languages share few terms. [Measured] On the corpus of section 11.1, 86 % of the
  topics mix two scripts, and the three described parts differ in their leading script in 27 of 63 communities and in
  8 of 20 domains.
- **A name carries two figures**, its count in the community and the part of all its mentions that this is, so that the
  model can tell a name that lives here from one that passes through every node.
- **A domain reads the first paragraph of a part's description, and the part's passport.** [Measured] Given the whole
  text, three of eight domains had a wrong main statement, two of them because the text took the sources of one part for
  its own (PL-144).
- **A description's own marks give way to the titles of its sources**, since a sentence may rest on its mark and the
  marks here are the community's.
- **The documents under the parts are named by title.** A community's text is one step from a document and a domain's is
  two: the titles keep in front of the model what the parts were written from.
- **A node described in part says so**: the coverage is in the material and in the stored row, the other parts are
  listed by title, and the terms and names of the undescribed part are given. A node whose sources are the whole of it
  is told that instead (PL-146).

[Measured] How large the described part is, on the corpus of section 11.1:

- the three largest topics hold a median of 49 % of a level-1 community's memberships, 22 % at the least; with the six
  listed parts, a median of 86 %;
- 12 of 20 domains have three communities or fewer and are described whole at that level;
- when a domain's three communities are themselves described from their topics, the nine topics under its text hold
  a median of 45 % of the domain's memberships, and 36 % to 40 % in the three largest domains.

Counted in topics and not in memberships, three parts are a sixth of a median community, which understates what the
sources hold: the largest topics are several times the median one. Three was kept (NQ-1).

### 5.4 The cost of a cold node

Calls when nothing below the node is described, by `context.missing_parts`:

| Node | `passport` (the default) | `generate` |
|---|---|---|
| a topic | 1 | 1 |
| a community | 1 | 1 + 3 |
| a domain | 1 | 1 + 3 + 9 = 13 |

**One call by default.** A node asked for is written at once from what exists, and nothing below it is written on its
account. So the order of reading decides the material: a domain opened after its communities is written from their
texts; opened first, from their passports. The stored sources say which, and `refresh` rewrites a node once its parts
are described. The cost does not grow with the node's size, in either mode.

**The pyramid as an option.** Under `generate` the missing parts are written first, each cached under its own node:
a cold domain pays for three communities and nine topics, and the next reader of any of them pays nothing. The default
is `passport` because the cost is then paid only for nodes somebody opened, and because a reader and the agent wait for
one call and not for thirteen (NQ-10).

**Time.** `K` nodes asked for together take `ceil(K / slots)` calls' time, one for up to four at the default four
slots. Under `generate` the levels run in order: `K` cold domains take `ceil(9K / slots) + ceil(3K / slots) +
ceil(K / slots)`, five for one domain and eleven for three. That suits a pre-warm, and a reader who watches the stream;
the agent's wait for `describe` ([Toolset §5.2](01-toolset-ssd.md#52-describe)) is sized for the default.

[Measured] At the [A2 gate](../reports/node-descriptions.md#gate-a2-descriptions-of-version-3) a text took under the
shipped values, at the median of each level, 4,200 to 4,700 input and 820 to 850 output tokens and 6 s; a domain from
cold took 6 s under `passport` and about 30 s under `generate`; the pre-warm of 15 domains took 23 s. Version 2 took
1,200 to 1,700 and 220 to 250 tokens and 2 s on the same nodes.

### 5.5 The prompt

One system text for every level; the material differs. The texts are data of the profile and stand whole in [06
§3.2](../ssd/services/06-description-reconciliation-ssd.md#32-summary-profile), held equal to `profiles.json` by a test.

**One language per corpus, set in the profile.** The language of a description is a setting. It does not follow the
language of the node's passages, and it does not follow the language of the question that asked for the text. Under
version 2 a summary follows its sources (`passages`), which is right for a corpus of one language and wrong for a
corpus of several: a topic holds passages of more than one (section 5.3), so the language of a text would
turn on a narrow majority, neighbouring nodes of one map would be titled in different languages, and a community
would be written from parts in two. It cannot follow the question either: a description is stored once per node and
read by every reader and by the agent (NQ-8). So version 3 requires the profile to name the language, and every text
of the corpus is in it. Changing it is a change of profile (section 3.2). The language of the agent's answer is a
separate setting, the agent's ([Runtime §3.1](04-agent-runtime-ssd.md#31-agent-profile)).

**The rule of the marks is said twice**, in the system text and again after the sources, thousands of tokens later.
[Measured] Without the repetition the model left the paragraph on what the sources share without a mark in most
answers (PL-143).

**A node covered whole is asked something else.** [Measured] Asked about a part that is not there, the model makes one
up: of seven domains covered whole six texts did, and of 21 written with the sentence that is sent now one does in part,
by the same readers ([report](../reports/node-descriptions.md#result-of-the-second-round-2026-12-24)). The sentence ends
by asking for the marks because a version without that left one of the seven without a text (PL-146).

### 5.6 Validation

The rules are in [06 §7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared): the shape,
the lengths, the marks and the language, with one repair.

**Two languages of one script.** [Existing] The script check tells scripts apart and not languages, which the
generator's own note records as its limit. [Measured] The corpus of section 11.1 holds two languages in one script,
so a text asked for in one could be written in the other and pass. `own` and `foreign` close that gap without a
language detector: `own` lists letters the profile's language uses and the other does not, `foreign` the reverse,
and a valid text holds more of the first. A count and not a ban, because a description may quote a title or a name
in the other language. A language whose script it shares with no other language of the corpus needs neither key.
ponytail: two letter sets per profile; a language detector when a corpus holds languages that no letters tell apart.

**A number that the material does not hold** is counted and refuses nothing. [Measured] At the A2 gate 42 numbers were
counted in the texts of four arms. The 20 that were read were all in the request, written there with a point and in the
text with a comma; with the two read alike 2 are left, one of them worked out rightly and one with nothing behind it.
So it stays a count. Most unsupported statements carry no number (NQ-4).

### 5.7 What is stored

The text, its title and links, and its `sources`: [06
§5](../ssd/services/06-description-reconciliation-ssd.md#5-data-model-and-persistence). Three choices in it:

- A source keeps the `title` the request gave it, so every reader of the row has it without a join.
- The coverage is the sum of the sources' `share`. It is not stored: the reader adds it up.
- `upgradable`, that a part read as its passport has since gained a description, is computed and is no state: the text
  is still true of the node. It says that one more call would now write it from more.

---

## 6. Processing logic

### 6.1 Generation of one node

The steps, the claim and the store are those of every summary ([06
§7.5](../ssd/services/06-description-reconciliation-ssd.md#75-generation-step-shared)). Under `generate` the node is
claimed before its parts, so a second reader of a cold domain waits for the first one's writing and starts none; a slot
is held for a call only, so a parent and its parts never wait for each other; and a part the model declines does not
fail the parent, which reads its passport:

```mermaid
sequenceDiagram
    participant N as navigation
    participant D as description-api
    participant G as llm-gateway
    N->>D: POST summary (a cold domain, under generate)
    D-->>N: meta (passport, basis), progress 0 of 13
    par nine topics, as slots allow
        D->>G: chat (topic, its documents' extracts)
        G-->>D: description
    end
    D-->>N: progress 9 of 13
    par three communities
        D->>G: chat (community, three topic descriptions)
        G-->>D: description
    end
    D-->>N: progress 12 of 13
    D->>G: chat, streamed (domain, the communities' leads and passports)
    G-->>D: text
    D-->>N: delta … summary, done
```

### 6.2 Pre-warming

What it selects, and in what order, is in [06
§7.4](../ssd/services/06-description-reconciliation-ssd.md#74-pre-warming-descriptionprewarm). The default is **the
domains**, so that the map opens with a title and a lead on each of its top nodes, at one call a domain. The profile
buys more or less than that, and nothing else does:

| `prewarm` | `missing_parts` | What a run writes in advance |
|---|---|---|
| `{"levels": [], "top_n": 0}` | either | nothing: the map shows passports, with names and document titles, and a node is described when first asked for |
| `{"levels": [2], "top_n": 0}`, the default | `passport` | the domains, one call each |
| `{"levels": [2], "top_n": 20}` | `passport` | the domains and the 20 largest nodes below them, one call each |
| `{"levels": [2], "top_n": 20}` | `generate` | the same nodes with every part under them: at most 13 texts a domain |

[Measured] On the corpus of section 11.1 these select 0, 17, 37 and 37 nodes, and the last writes 195 texts when nothing
is described.

A pre-warm is derived when a run's passports find the corpus settled: every sealed batch in an epoch, no document in
work. A corpus that receives documents without a pause has none, and its domains are described when first opened. A
rebind and a `repassport` campaign start none either.

**The pyramid fills from use.** A domain is pre-warmed before anything below it is described, so its first text rests on
passports. The next pre-warm rewrites those of its nodes that are `upgradable`, each in one call. A domain whose
communities readers and the agent have opened is, a run later, written from their texts; a domain nobody went into keeps
its first text and costs nothing more.

**A request goes before the pre-warm's next node**, so a reader or the agent waits for the calls in flight and never for
the pre-warm's queue. The passport jobs of the same worker do wait for it, and the default, one level's calls, does not
justify a worker of its own (NQ-11).

### 6.3 Staleness and reconciliation

The rules are in [06 §7.1–§7.3](../ssd/services/06-description-reconciliation-ssd.md#71-summary-states). Two of them are
choices of this design:

- **A part that is described again, or for the first time, leaves its parent as it is.** Its text was true of the part
  when written, and the membership test is what says that the parent has moved.
- **A source that is no longer part of the node makes the text `stale`.** The test is of membership and not of the
  source's own summary: a part read as its passport has no summary that could close, and one that moved stays active.

### 6.4 Compatibility

A corpus bound to version 2 is served as before, and no summary was rewritten by a migration.

---

## 7. Interfaces and contracts

Built, and specified where the contracts are:

| Contract | Where |
|---|---|
| `passports_v1` with `entity_profile`; `summaries_v1` with `sources` and `upgradable`; the consumers of the read contracts | [10 §8](../ssd/infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| `POST /v1/corpora/{corpus_id}/nodes/{node_ref}/summary`, its stream and `progress` | [06 §6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only), `description.openapi.yaml` |
| the map's nodes with `lead`, `entity_counts`, `entity_counts_partial` and `documents`; a node's details | [07 §6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy), `navigation.openapi.yaml` |

---

## 8. Integration

| With | Interaction |
|---|---|
| the page | the panel's marks, coverage, rewrite action and table of names: [07 §9](../ssd/services/07-navigation-ssd.md#9-deployment-and-configuration), "Web application" |
| the agent | [Proposed] `describe` returns the same row ([Toolset §5.2](01-toolset-ssd.md#52-describe)); `map` returns the leads and the entity counts of a level. The agent cites a description by its node and follows its sources with `read` |

---

## 9. Non-functional requirements

| Area | Requirement |
|---|---|
| Cost | Bounded per node (section 5.4) and paid once per node and basis. To measure in use: the share of requests served from cache. |
| Scalability | `node_entities` is bounded twice: by `entities.kept_per_node` rows per concept, 500 million at a hundred thousand topics, and, far below that, by `top_k_assign` times the corpus's mention links, since a chunk activates at most that many concepts, three in every shipped growth profile. [Measured] 336,204 rows for the 1,172 concepts that mention an entity, beside 247,595 rows of `node_terms`. The concept passports' refresh is, after the analytics run, the step that grows most with a corpus ([report](../reports/lifelong-demo.md#the-pace-by-step)); that run came before the entity profile, whose own part in it is to be measured in [Stage 5](../ssd/12-implementation-roadmap.md#where-stage-5-stands-on-2026-12-24). |
| Security | A description carries more corpus text to the provider than a summary did; a corpus whose text may not leave binds no `summary` profile ([06 §4](../ssd/services/06-description-reconciliation-ssd.md#4-non-functional-requirements)). |

---

## 10. Testing and acceptance

The tests are the services' own ([06
§10](../ssd/services/06-description-reconciliation-ssd.md#10-testing-and-acceptance-criteria)). Its acceptance criteria
2, 4, 6 and 7 are this design's, and all four held at the [gates](../reports/node-descriptions.md).

**Quality** is judged outside these criteria, on the same nodes under two profiles, by five questions. A change of the
prompt or of its context is judged the same way:

| Question | Read as |
|---|---|
| Does it say what the node is about? | the lead, against the node's documents |
| Does it say what joins the parts, or that little does? | the body's first paragraph, against the shared terms and names and the ties |
| Does it say what the sources leave out? | the body's last paragraph, against the parts that were not described |
| Is every statement in a source? | each marked paragraph against its source |
| Would a reader choose correctly where to look next? | the reviewer's judgement |

The sample holds corpus text and stays outside the repository; its report gives counts.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Risk | A description of a description drifts: a domain's text is two steps from any document. Mitigated by the passport's own terms and names in every context, by the shared terms and the ties, by the titles of the documents under the parts, and by marks that lead a reader from the domain to a community to a topic to a document. [Measured] It did at the gate, and less once a domain read its parts' first paragraphs alone (PL-144). |
| Risk | The three largest parts are not the most telling ones: three large topics may be generic, or alike. The profile offers both choices (`context.part_selection`); the gate found little between them (NQ-1). A topic that neither names is to be found inside its community by `find_nodes` with `parent`, and listed by `map` ([Toolset §5.9](01-toolset-ssd.md#59-find_nodes)). |
| Risk | No document passes the floor in a quarter of the topics (section 11.1). The fill by `share` covers it, and the figures tell the model (NQ-2). |
| Risk | A longer text raises the cost of a call. The default pre-warm makes fewer calls than version 2's (17 against 37 on the measured corpus), and everything else is paid when asked for, once per node and basis. |

### 11.1 Measured on a real corpus

[Measured, 2026-12-23] The corpus of the lifelong demo at its last epoch ([report](../reports/lifelong-demo.md)):
3,048 current documents, 44,066 current chunks, 1,193 topics, 63 level-1 communities and 20 domains, its text in two
scripts. Counted from the read contracts with the definitions of this document. One corpus and one run: the figures
say what to expect, not what holds everywhere.

| What | Figure |
|---|---|
| Topics per level-1 community | median 18, at most 43 |
| Level-1 communities per domain | median 3, at most 7; 12 of 20 domains have three or fewer |
| Share of a level-1 community's memberships in its 3 largest topics | median 0.49; quartiles 0.41 and 0.56; least 0.22 |
| The same in its 5 largest; in its 9 largest (described and listed) | median 0.65; median 0.86, least 0.53 |
| Share of a domain's memberships in its 3 largest communities | median 1.00; least 0.59 |
| Share of a domain's memberships in the nine topics under its description | median 0.45; quartiles 0.39 and 0.52; 0.36 to 0.40 in the three largest domains |
| Documents per topic; topics per document | median 18, at most 1,089; median 11, ninth decile 29 |
| Topics with three documents over a floor of 0.2; with none | counted in chunks: 614 (51 %); 312 (26 %). Counted in weight (`document_share`): 223 (19 %); 710 (60 %) |
| The same over a floor of 0.3, counted in chunks | 420 (35 %); 503 (42 %) |
| Share of a topic in its three sources | floor in chunks, then `share`: median 0.45. By `share` alone: median 0.54; quartiles 0.35 and 0.78 |
| Chunk–entity pairs: with a `mention` link; with a `name` link; with a `name` link only | 182,849; 756,646; 576,626 |
| The pairs only the name layer reaches, by entity | 63 % from 1,196 hub entities with a one-word form; 27 % from bridging entities with a one-word form; 10 % from forms of two words or more |
| Current chunks with a `mention` link; with a `name` link only; with no link | 38,067; 5,285; 714 |
| Topics whose leading script holds under 90 % of their chunks; under 60 % | 1,031 (86 %); 383 (32 %) |
| Communities whose three described topics differ in leading script; domains whose three described communities do | 27 of 63; 8 of 20 |
| Entities with a `mention` link; those whose mentions carry more than one label; the same among entities mentioned in two chunks or more | 89,963; 1,798 (2.0 %); 1,798 of 21,817 (8.2 %) |
| Mention links; those whose label is not their entity's | 182,849; 5,048 (2.8 %) |
| Hub entities; their share of the mention pairs; by type | 218 of 89,963; 11.5 %; 21 %, 12 % and 8 % in the three largest types, under 4 % in the others |
| Hub entities with half or more of their mentions in one domain; found in ten domains or more | 154; 132 |
| Rank agreement of the domains by a type's `density`, with hub entities and without | 0.97 to 1.00 over the six types; the five densest domains are the same in five types, four of five in the sixth |
| Of a domain's eight leading names, hubs and names with half their mentions in the domain | by count: 5.5 and 4; by count × `specificity`: 5 and 6; by count × `of_item`, summed from concepts: 4 and 7; from distinct chunks: 3 and 7 (medians over the domains) |
| Other domains in which one of a domain's eight leading names occurs | by count 7.5 of 19; by count × `of_item` 5.5; from distinct chunks 5 (medians over the domains of the eight names' median) |
| Distinct entities a concept mentions | median 80; ninth decile 778; at most 4,993; more than 200 in 370, of the 1,172 concepts that mention an entity (21 of the 1,193 mention none) |
| A domain's distinct entities kept under a cap of 200; of 1,000; of 5,000 | median 0.68, least 0.23; median 0.97, least 0.63; all |
| Rows of `node_entities` under a cap of 200; of 5,000 | 120,082; 336,204 |
| How often a chunk of a domain's leading name is counted, summed from concepts | about 2.1 times (median) |
| The two scripts, in chunks; the two languages of the larger one, told by their letters | 21,023 and 23,043; 15,274 and 7,769 |
| A cold pre-warm under the default profile (`top_n` 0) | 17 nodes selected, the domains of at least `min_size`; 17 texts |
| The same with `top_n` 20, the default of version 2 | 37 nodes selected (17 domains, 20 communities); under `generate`, 195 texts (17 + 45 + 133) |

The labels of the mentions are read from `entity_api.link_changes_v1`, the links added and not removed, on current
chunks. The figures by domain count a chunk once for each topic of the domain it activates, as a node's size does.

Not measured: how many `name` links are the entity (TQ-1 of the [Toolset](01-toolset-ssd.md#12-open-questions)). The
texts and their cost are in the [gates' report](../reports/node-descriptions.md).

---

## 12. Open questions

| # | Topic | Status |
|---|---|---|
| NQ-1 | Three sources at every level, the largest. | Decided (owner, 2026-12-24): 3 and `largest`. At the A2 gate, on 17 communities and domains, five parts read no better than three, and parts chosen to differ (`diverse`) little better than the largest. |
| NQ-2 | The floor `context.document_floor` 0.2, counted in chunks. | Open: a starting value, from the brief's "20–30 %". Measured (section 11.1): at 0.2 half the topics have three such documents and a quarter have none; at 0.3, 35 % and 42 %. Needed: a reading of the topics described from documents under the floor, which no gate made. |
| NQ-3 | Evidence from the graph for what joins the parts. | Decided and built: the edges between a community's described parts (section 5.3). |
| NQ-4 | A check of each paragraph against its sources by a second call. | Open, with the evidence it waited for: at the A2 gate most texts held a small statement that their source does not bear out (50 of 58 answers *partly*), and the number check finds few of them. It doubles the calls. Decided with the agent's support check of citations (RQ-5 of the [Runtime](04-agent-runtime-ssd.md#12-open-questions)), which asks the same. |
| NQ-5 | The route's model for longer text. | The `summary` route's, as measured for version 2. Whether a domain's description gains from a stronger model is a route setting and is judged on the sample. |
| NQ-6 | Per-link labels (an entity typed differently in different chunks). | OQ-1 of [Overview §11](00-agent-overview.md#11-open-questions); the profile uses the entity's label. |
| NQ-7 | A description for an entity. | Not planned: an entity has no passport ([06 §7.2](../ssd/services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts)). The agent's profile flow writes one as a note ([Flows §4](05-reference-flows.md#4-profile-one-named-entity)). |
| NQ-8 | A description in each reader's language, or in the language of the question. | Not offered: the profile names one language per corpus (section 5.5), and changing it is a change of profile. A text per language asked for would multiply the stored texts and their cost; opened by a corpus whose readers do not share a language. |
| NQ-9 | The name layer in the entity profile. | Not counted (section 4.1). Decided with TQ-1 of the [Toolset](01-toolset-ssd.md#12-open-questions): a labelled sample of the links only the name layer reaches, forms of two words or more apart from one-word forms. |
| NQ-10 | One call from what exists, against the pyramid (`context.missing_parts`). | Decided (owner, 2026-12-24): `passport`. Texts of the parts do help their parent: communities at the A2 gate, and domains since they read the first paragraphs alone, better on 12 of 15 and worse on none. But they cost up to 13 calls a domain, and a text written from passports is written again once its parts are described (section 6.2). The cheaper way, communities described from passports before the domains, did not help: better on 5 of 14 domains, worse on 8. |
| NQ-11 | A worker of its own for the pre-warm, so that the passport jobs do not wait for it. | Not planned while the default pre-warm is one level's calls (section 6.2). Reopened by a profile that pre-warms far more, with its measured time. |
| NQ-12 | The rank of a node's leading names. | Built as `chunks` times `of_item`, from the measurement of section 4.3. Open: whether the cards tell the domains apart for a reader, which the A1 gate's report asks the owner. An unchanged node keeps the `of_item` of its basis while the corpus grows around it. |
| NQ-13 | The cap of 5,000 entities a concept. | Open: the largest concept measured holds 4,993, the next 4,852. Past the cap the node, its community and its domain read as lower bounds, which the page marks. Raised, or replaced by an exact count per run, when a corpus shows it misleads (section 4.4). |
| NQ-14 | What the shipped prompt still says wrongly. | Open: the system text tells every node that its sources cover only a part, also one they cover whole, and the sentence for such a node suits several sources where 51 of 137 had one (PL-146). Any change is read by the five questions of section 10 first, and costs model requests. |
