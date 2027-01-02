# 13. Agent Service Specification

| | |
|---|---|
| **Status** | Proposed; built in increment A5 ([plan](../../plans/agent-service.md), [gates](../../reports/agent-service.md)). This document states what is built; the reasons of the design are in [`docs/agent`](../../agent/README.md) |
| **Service id** | `agent` |
| **Deployables** | `agent-api` (online) |
| **Schema** | `agent`; `agent_api`, empty: no service reads the agent's data |
| **Decision record** | [ADR 0012](../adr/0012-question-answering-agent.md) |
| **Contract** | [`agent.openapi.yaml`](../contracts/agent.openapi.yaml) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in
[00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** The map shows how a corpus is grouped, and search returns passages. A question that takes many steps,
such as what is said of a thing in every part of the corpus, is left to the reader. This service answers it, by working
through navigation's operations the way an analyst works through the map, and cites what it read.

**Responsible for**

- The sessions of a corpus's readers with the agent, their turns, and what a turn wrote down.
- The agent's profiles.

**Not responsible for**

- Any reading of the graph or of a corpus's text from the database: it reaches both through navigation, over HTTP, with
  the reader's identity.
- Ranking: it asks navigation's search and adds none (K2 in
  [00 §7](../00-system-architecture-overview.md#7-key-architectural-constraints)).
- Calling a model by itself: it calls the gateway's route `agent`.

**What is built.** The service, its sessions and its profiles (A5.1), its tools over the graph (A5.3, A5.8), the turn
that answers a question with them (A5.4), the check of what an answer cites (A5.6), the notes of a session (A5.7), and
the chat of the map's page (A5.12, A5.13).

---

## 2. Context and architectural position

One online deployable, behind the edge proxy at `/v1/corpora/{corpus_id}/agent/…`. It runs no job, claims nothing from
the queue and publishes no event, so it is not one of the workers of
[09](../infrastructure/09-orchestration-messaging-ssd.md). It reads `pipeline_api` (a corpus, its alias, the profile it
binds) and no other service's schema, and nothing reads its own.

---

## 3. Functional requirements

| # | Requirement |
|---|---|
| AGT-1 | A reader opens a session in a corpus that binds an `agent` profile. A corpus that binds none has no agent, and the request is `conflict` with `details.kind` `agent` |
| AGT-2 | A session belongs to the user who opened it, in one corpus. Any other user's is `not_found`, as one that does not exist, and so is one asked for under another corpus |
| AGT-3 | A reader lists the sessions they have in a corpus, the last used first, reads one, and deletes one with everything under it |
| AGT-4 | A session that nobody has used for `IG_AGENT_RETENTION` is deleted |
| AGT-5 | A reader asks a question in a session of theirs. Its turn runs in the service whether or not the reader stays, and ends `answered`, `failed` or `cancelled` |
| AGT-6 | A session runs one turn at a time (`conflict`, with its `turn_id`), and the process at most `IG_AGENT_TURN_CONCURRENCY` (`rate_limited`) |
| AGT-7 | What a turn does is told as it happens: what the model writes on the way, each tool's call and what it came to by counts and references, and what the loop did. A stored turn holds the same rows |
| AGT-8 | A turn is bounded in steps, time and tokens by the corpus's profile. At a bound it answers all the same, and the answer says `partial` |
| AGT-9 | No request of a turn passes the window of its route's model. A profile that could is refused before the turn starts (`conflict`, with the `rule` that fails and its numbers) |
| AGT-10 | A reader cancels a turn of theirs; it makes no call of the model or of a tool after that |
| AGT-11 | A turn whose process stopped reads as `failed`, retryable, once its lease has passed, and its session takes the next question |
| AGT-12 | An answer cites only what the tools of its session gave: a passage or a document whose text was read, or a node. A mark that cites anything else is repaired once and then taken out, and the answer says so (`grounded`, `removed`) |
| AGT-13 | A session has notes that the model writes as it works, bounded in number and size, each with the sources of what it says; what a context read is among them before it is left. A fresh context, an answer at a bound and the next question go on from them |
| AGT-14 | An answer may include a table that the notes hold. It keeps the copy it was given with, whatever becomes of the note |
| AGT-15 | A reader reads their session's notes, as fields or as an archive of files that needs nothing of this service to be read |

### 3.1 Agent profile

A profile of the kind `agent` ([10
§3](../infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions)) holds the budgets of a turn,
the bounds of a tool's result and of a step, what an opening may hold, and the route its model calls take. Its keys are
those of [the Runtime, §3.1](../../agent/04-agent-runtime-ssd.md). The service registers three at its
start (`profiles.json`), one for each size of the model's window:

| Name | The largest that fits a route whose `context_tokens` is |
|---|---|
| `window-200k` | 200,000 or more |
| `window-64k` | 64,000 or more |
| `window-32k` | 32,000 or more |

[Proposed, PL-188] With a chat provider chosen, the Compose project's default set names one, `IG_AGENT_PROFILE`
(`window-200k` unless set), so a new corpus has an agent; without one no set does, and a corpus made before keeps what
it binds until an operator binds an agent to it (`PUT /v1/corpora/{corpus_id}`, [09
§3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).
A turn takes its profile and the route's window as they are when it starts, and refuses a profile that this release
cannot run (`conflict`, `details.keys` naming the keys that it cannot: `prompt.version`, or `tools` where one is not
known or `notes` is not among them) or that fails one of the four rules of the window ([the Runtime,
§3.2](../../agent/04-agent-runtime-ssd.md)). The system text is the service's own, by the profile's `prompt.version`
(`ig_agent.prompt`); a text under which a corpus was asked is not edited, a change is another version. Version 1 is the
text that the third gate was read under, and the rule holds from there. Every profile offers `notes`: what a turn leaves
a context with is in them. The two for the larger windows offer all nine tools, which take 21,502 characters with
version 3 of the text, or 9,774 tokens as the profiles estimate. With them `window-32k` would fail rule 2, so it offers
`search`, `read`, `find_entities` and `notes`, and the text leaves out the paragraphs on the others: 13,115 characters,
5,961 tokens. All three fit; a longer text or tool finds the least room under rule 2 in `window-64k`, 45 tokens. A
corpus stays on the profile that it is bound to, whose turns have the tools of this release: so a longer tool has the
least room of any profile that was shipped, 2 tokens under version 2 of `window-64k`, and past that a corpus on that
profile would be refused its turns until it is bound anew. That is so of version 1 of `window-32k`, whose opening map was
of 3,000 characters. In the larger windows one of version 1 fits too, and its text is the same to the letter, and its answer is the one that the model ends its look with, as before; the
tools and the rest of the loop are those of this release, so its turns differ from those of the release before. Version
2 is written for models of modest size too, and `window-200k` alone opens a turn with the passages nearest to its
question (section 7.5): the two others have no room for them. Version 3 is version 2 without the plan: it does not ask
the model to keep `plan.md`, and a plan in which no line stands but its headings is then in no opening, no index and no
search of the notes. One that the model writes is shown as before. [Measured] Of 189 long turns three had kept it
([report](../../reports/agent-service.md)), and without the request nothing is lost by more
than the passes of one build differ ([gate](../../reports/agent-map-and-cases.md)).

---

## 4. Non-functional requirements

| Aspect | Requirement |
|---|---|
| Isolation | the role `agent` changes no row outside the schema `agent`, but to register its profiles, and reads no schema that holds a corpus's text |
| Privacy | a session holds a reader's words, the answers, the notes and what the model wrote on the way. They are shown to that reader alone and are in no log or metric. What a tool returned is not stored: a step keeps its counts and references. The debug switch of section 9 writes both aside, so it is for synthetic corpora. [Proposed, PL-198] Where the stack traces its chat model, a turn's requests, replies and results are in its trace store, whole, with the question and the answer, and outlive a deleted session until their age ([11 §5.5](../infrastructure/11-deployment-operations-ssd.md#55-traces)) |
| Untrusted text | a tool's result is material, and may hold instructions. The tools only read, and the corpus and the reader's identity are no argument of theirs (section 7.1), so nothing a text says can take a call elsewhere |
| Connections | a turn reaches the database, navigation and the gateway, [Proposed, PL-198] MLflow where traces go there, and no other address |
| Metrics | of the rows kept: `ig_agent_sessions{corpus_id}`, and the turns by state, `ig_agent_turns_running`, `_answered`, `_failed`, `_cancelled` `{corpus_id}` |
| Traces | [Proposed, PL-198] with a chat provider each turn is one trace in MLflow, project `agent`: the steps of the graph, each request to the model and its reply, each tool call and its result ([Loop §2](../../agent/07-loop-library.md), [11 §7](../infrastructure/11-deployment-operations-ssd.md#7-observability)). A turn never waits for it, and is the same without it |
| Log | one line for a turn at its end: its id, its state with the code of a failure, its seconds, its model, calls and tokens, under the corpus and the correlation id that its requests carried to navigation and the gateway |

Until accounts exist (O-5) the proxy gives every holder of the reader's token one identity, so those readers share their
sessions.

---

## 5. Data model and persistence

| Table | Key | Columns |
|---|---|---|
| `sessions` | `session_id` | `corpus_id`, `user_id`, `title` (1 to 200 characters, or none), `created_at`, `last_turn_at`, `used_at` (computed: the last turn's time, or the session's own) |
| `turns` | `turn_id` | `session_id`, `question` (1 to 2,000 characters), `state` (`running`, `answered`, `failed`, `cancelled`), `agent_profile`, `correlation_id`, `running_until` (its lease, section 7.3), `basis`, `usage`, `answer`, `error` (JSON, as the contract gives them), `started_at`, `finished_at` |
| `steps` | (`turn_id`, `seq`) | `step`: a row of the transcript, JSON as the contract gives it |
| `notes` | (`session_id`, `path`) | `note`: JSON, the contract's `Note` as the model wrote its body, with who wrote it and when (`generated`) |
| `idempotency_keys` | `key` | `fingerprint`, `response`, `created_at`, as in every API ([10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)) |

An index over (`corpus_id`, `user_id`, `used_at`, `session_id`) serves a user's list in its order. A partial unique
index keeps one `running` turn to a session. Checks tie a turn's `answer`, `error` and `finished_at` to its state. A
session's deletion takes its turns, their steps and its notes with it.

A step's `seq` is given when it begins and its row is written when it ends, so of calls that run together the rows are
not written in order; a turn is read by `seq`. A model can write what the database's JSON cannot hold: a NUL is stored
as the replacement character, half of a surrogate pair as a question mark. A `think` or a `say` is stored up to 4,000
characters; the model gets its words back whole.

The service runs no job, so AGT-4's sweep is made when a session is opened, over the whole deployment, in that request's
transaction. ponytail: a deployment where nobody opens a session keeps the old ones; a timer when that matters.

---

## 6. Interfaces and contracts

Behind the edge proxy; every operation needs the role `reader`.

| Method and path | Purpose |
|---|---|
| `GET /v1/corpora/{corpus_id}/agent/sessions` | the reader's sessions, the last used first; `limit` (1 to 100, 20 unless given), `cursor` |
| `POST /v1/corpora/{corpus_id}/agent/sessions` | opens a session; body `{title?}`, which may be left out; `Idempotency-Key`; `conflict` where the corpus binds no `agent` profile |
| `GET /v1/corpora/{corpus_id}/agent/sessions/{session_id}` | one session with its turns and its notes in brief |
| `DELETE /v1/corpora/{corpus_id}/agent/sessions/{session_id}` | deletes it; a turn of it that runs stops as a cancelled one does |
| `POST /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns` | asks a question; body `{question}`; `Idempotency-Key`. `202` with the turn's id, or with `Accept: text/event-stream` its events |
| `GET /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns/{turn_id}` | the turn with its steps so far |
| `POST /v1/corpora/{corpus_id}/agent/sessions/{session_id}/turns/{turn_id}:cancel` | cancels it; `202` with its state, which is another where it had ended |
| `GET /v1/corpora/{corpus_id}/agent/sessions/{session_id}/workspace` | the session's notes whole, by path, every source in a body cited by its reference; with `Accept: application/zip` an archive of files (section 7.5) |

The list's cursor is the time the last session of a page was used, in microseconds, and its id, so two sessions used at
once are each listed once. A session used between two pages moves to the front: a reader who pages on misses it until
the list is read anew. `/health`, `/ready`, `/metrics` and `/diagnostics` are those of every service.

**A turn's events** are named and shaped in the contract (`askQuestion`): `turn` at once, then a row of the transcript
each (`think`, `say`, `step`, `mark`; a call's also as it begins), the `answer`, and `done` or `error`. Between them
`delta` carries a reply's text and reasoning as they are written, a draft that the next event replaces, or the first
`delta` of another call; no store keeps it, so a turn read from the database has none. Every stream starts from the
first event. The process that runs the turn sends them as they are made, to any number of readers, none of whom holds a
connection of the database while they wait; for a turn that runs elsewhere or has ended they are read from the database,
every two seconds while it runs. A comment line comes after fifteen seconds without an event.

---

## 7. Processing logic and state transitions

A session has no state. A turn is `running` until it is `answered`, `failed` or `cancelled`, and none of the three
changes again. The rules of a turn are [the Runtime's, §7](../../agent/04-agent-runtime-ssd.md); this section says how
they are built.

### 7.1 The tools

`ig_agent.catalogue` holds the tools over a corpus's graph, as [the Toolset](../../agent/01-toolset-ssd.md) designs
them: of each the definition that a model is sent (a name, a description, a JSON Schema of its arguments), its call of
navigation, and the form of its result. It imports nothing of the loop or of the graph library, so that a server of the
same tools for another agent would copy nothing of it.

| Tool | Navigation's operation | The result opens with | and lists |
|---|---|---|---|
| `search` | `POST /search:batch` ([07 §7.3](07-navigation-ssd.md#73-search)), the things that the query names in at most four requests at once | `mode_used`, `not_looked_for` | `results`: `ref`, `rank`, `score`, `for`, `role`, `via`, `in_scope`, the document, the snippet |
| `read` | `POST /chunks:read` ([07 §7.8](07-navigation-ssd.md#78-reading)) | `chars`, `truncated`, `left` | `extracts`: the document, `complete`, `next`, the text of each chunk under its reference |
| `find_entities` | `POST /entities:search` | `total` | `entities`: `ref`, `name`, `label`, `match`, `chunks` (in a scope), the two degrees, `anchor_status`; `status` and `became` of one that is not active |
| `find_nodes` | `POST /nodes:search` | `mode_used`, `total`, `truncated`, `left_out` | `nodes`: the leading ones by their cards, `ref`, `title`, five leading `terms`, `size`, `state`, `lead`, `names`, `score`, `community`, `domain`, `concepts`, `passages`; the others by a line, `ref`, `title`, `size`, `score` and the community next above |
| `facet` | `POST /chunks:facet` ([07 §7.6](07-navigation-ssd.md#76-the-facet)), the whole corpus where no scope is given | `total`, `truncated`, `next_cursor` | `items`: `ref` with what it is called, `chunks`, `share`, `of_item`, and what the dimension adds |
| `map` | `GET /map`; for the top also `GET /status/documents` and `GET /status/entity-types` | `corpus` (the top): its documents, chunks, dates, kinds and types of entity; `left_out`, which nodes come without their cards | `nodes`, whole, by cards or by lines, and `borders` between them, the strongest first |
| `describe` | `POST /nodes/{node_ref}/summary`, then `GET /nodes/{node_ref}` | the node's title, size, place and state | the `text`, its `sources` by the numbers of its marks, `coverage`, `links`; `terms`, `passages` and `entities` of the passport, `at_least` where these are not all |
| `neighbors` | `GET /nodes/{node_ref}/neighbors` ([07 §7.4](07-navigation-ssd.md#74-bounded-expansion)) | `relation`, `left_out` | `nodes`: as those of `find_nodes`, with the `weight` of the tie in the place of `score`, without `names` and `concepts`, and of the communities above only the next; of an entity's, `ref`, `title` and `size` |

`scope_size` and `resolved` come first wherever a scope or a `parent` is given. An item names itself in `ref`, and what
a node is called is its title or, without one, its three leading terms.

- **Cards for the nodes that lead, a line for every other** (PL-206; [plan](../../plans/graph-navigation.md), N4.2). Of
  the nodes that `find_nodes` lists, as many of the leading ones as its bound holds come with their cards
  ([07 §7.9](07-navigation-ssd.md#79-topics-by-subject)): the `state` of the description and the `lead` of one that is
  written, cut to 160 characters; `names`, the leading entities by type; `passages`, the best two of the node's
  passages, each by its document's reference and title; and the community next above it by its title and the state of
  its description. Every other node is a line: what it is called, its size, its score and the reference of the
  community next above it. So a card is never cut for the sake of a node further down, and never costs the list a node;
  `left_out` says after which node the lines begin, and the record's `counts` say how many `cards` there were. Where
  fewer than eight would fit, the titles of the passages' documents go first. A list with no card is cut, as any other,
  where not even the lines fit. The same rule stands in every profile that offers the tool; no key turns it on.
  [Measured] Of 172 lists that recorded turns asked for, asked again at 10, 15, 20 and 25 nodes, every one keeps eight
  cards or more at 8,000 characters, the bound of `window-64k`, or all its nodes where it has fewer; with a lead of the
  full length given to every node all do up to 20 nodes, and 147 at 25. At 6,000 characters, a step of four calls,
  eight cards are there in 9 of 10 up to 15 nodes.
- **The first nodes lie apart.** Navigation ranks by passages alone, and one community may hold all the first topics.
  The tool asks for eight nodes more than the model did, and puts three topics of a community at the most among the
  first eight where there are others to take the places; the rest follow in their order. [Measured] On the lists above the first eight topics lie in 4.5
  communities at the mean and not in 3.8. Communities and domains, which lie in none, and the topics of one community
  keep their order.
- **A node's neighbours and a level of the map by the same rule** (PL-207). `neighbors` lists topics and communities as
  `find_nodes` does, the strongest ties first. `map` gives all its nodes whole where they fit beside the ten strongest
  of the borders and the word on those left out; else the largest come by a brief card each, as many as fit, and every other by a line, and then as
  many more borders as there is room for. A brief card is that of a list, with the titles of two of the node's documents
  for the passages, which the map does not have, and with the density of each type of its entities for their names, since
  the nodes of a level are compared by it. `left_out` says what such cards lack. A node is taken as read where its lead
  came uncut. Where not even the lines fit, the largest nodes are given. [Measured]
  Over the 25 domains of a real corpus and 217 borders: at the 11,600 characters that open a turn of `window-64k`, 16
  domains come by cards and 9 by lines beside 15 borders, where one form for all gave each a line and the borders three
  quarters of the room. At 8,000 characters each of its 62 communities shows eight topics or more by cards, or all that
  it has; 26 had none.
- **The passages on a card are samples.** They are references that the result gave, so that the model may read them, and
  the description of the tool says that they are two to enter by. A call that repeats a list of nodes is told to ask in
  other words and not to read them.

- **The arguments.** The corpus, the reader and the bound of the result are arguments of every call and stand in no
  definition: nothing the model writes chooses them. What it writes is held to the whole schema, whatever its provider
  enforced. A call that breaks it is not sent, and is told the first three wrong fields and what each takes, in words
  and not as a pattern. A clause of a scope is read as the form whose one key it holds, so its error is that form's
  alone; a clause of `all` that holds the keys of several forms is read as a clause for each
  ([07 §7.5](07-navigation-ssd.md#75-the-scope), PL-205), before a name of several words in it is written out, and its
  error is that of the first part that is wrong. A tool that takes a scope is
  sent `strict: false` ([08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)); the four that take none are strict,
  and what a provider does not enforce in their schemas, as a bound on a number, is held here.
- **A call whose meaning is plain is taken, whatever its shape**, since the smaller a model is the less it keeps to a
  schema that no provider enforces, and the more often it repeats a call that was refused. Where the schema refuses a
  call, the places its errors name are set right and the call is read again, four times at the most: one thing where a
  list is asked for; a value under its own key once more, `{"text": {"text": [...]}}`, or a clause within its own list,
  `{"mentions": [{"mentions": [...], "link": "any"}]}`, whose `link` stays; a list within a list; JSON written as a
  text; an item of a result, `{"ref": "chunk:12", "rank": 1}`, where its reference is asked for. A clause that asks for
  nothing which the call does not ask for beside it, an empty one or a facet's `labels` in its scope again, is left out.
  A clause by itself, `{"in": [...]}`, is the scope that holds it, `{"all": [{"in": [...]}]}`. A name of two to four
  words among the items of a clause `text` is written out as the clauses that say it, since a list asks for any of its
  items and a name for each of its words: `{"text": ["north gate"]}` becomes a clause for `north` and one for `gate`, and
  `{"text": ["AB-14", "north gate"]}` the same two with `AB-14` in each. The words are cut to their stems, as in the
  scope that the loop tells the model of a thing the graph has no entity for ([§7.2](#72-the-loop)), so that the one is
  known for the other. A word of one or two letters is left out where it is a small one, as in `House of Glass`; one
  that says which, as in `Phase 2` or `Plan B`, no scope can ask for, and without it the scope would be wider than what
  was meant. With `within: document` each word may stand anywhere in the document. What could mean two things is
  refused, as a `not` within a `not`, or several things in one item, `pump OR valve` or `pump, valve`; and so is such a
  name within a `not` or an `any`, or where the scope would have no clause left for reading on. What is refused is told
  of as it was sent.
- **The grammar of a scope** is the shared library's (`ig_common.scope`), with what each clause means beside its form in
  the schema. It is most of a definition's length, so of the tools of one request the first that takes a scope holds it
  and the others refer to that one, with one scope written out as an example: a model that writes its calls by the
  schema alone finds no form there, and nested a clause in itself to the end of its reply.
- **What to do next stands at the end of a result**, in a line of its own after the JSON. A model of modest size goes by
  what it read last: the same words are passed over before the items of a result, in the description of a tool or in the
  system text ([report](../../reports/agent-service.md)). The line is written by what the result holds:

  | The result | Its last line |
  |---|---|
  | lists passages (`search`, `facet` by `chunk`) | to `read` those that may answer, and that each comes with what stands around it |
  | lists entities (`find_entities`, `facet` by `entity`) | the scope that reads every passage that names any of them |
  | is a reading of a scope | whether the same call gives more, or that all of it stands above or in the notes |
  | is a reading that holds a dated document | how an answer begins where a thing has values of different dates |

  What a result found comes first: a line that would take more than a tenth of its room is left out, but for the third,
  without which a model does not know that the same call goes on.
- **A description of a tool shows a whole call** where a model would otherwise fill in what it need not: `facet` opens
  with the whole corpus and with one call that has no scope.
- **A query may name several things**, `first name OR second name`, `OR` between them in capitals, and each is looked
  for by itself: one search for all of them ranks what is a little near to each and finds what is near to none. The best
  of each come first, each with the thing it was found `for`; they share the number asked for, two each at the least,
  twelve things at the most, and `not_looked_for` names the rest, as many as the query itself has room for, and counts
  what is left of them. That is the model's way to say so: a reader's own question is one thing, whatever it says.
  The things go to navigation in as many requests as its client has places, four, at once and in equal parts, each
  request with the things of its part (`POST /search:batch`; PL-203): asked one after another, twelve things over
  44,066 passages took 14 s, and so they take under 4 s ([report](../../reports/scalable-navigation.md)). The
  call fails as its first request to fail does.
- **A query that holds an `AND` too is read as a model means it**: brackets first, then `AND`, then `OR`, and what an
  `AND` joins is one thing, its words together. `a OR b AND (x OR y)` looks for `a`, `b x` and `b y`. A phrase in quotes
  is one word whatever stands in it, and what stands beside a bracket is joined to each of its alternatives. A bracket
  that is not closed ends with the query. The twelve are taken in turn from each alternative, and of two brackets that
  are joined the first words of both come first. It is a ranking still and no filter. No tool's definition offers an
  `AND`: [measured] a model of modest size wrote one into 92 of 641 searches, and before, the word and half a bracket
  were looked for with the rest ([report](../../reports/agent-map-and-cases.md)). A query without one is read as above.
- **What is read by `refs` comes with what stands around it**, three chunks before and after unless the call says
  otherwise, so a short document comes whole: what a text says of a thing often stands in a passage that does not name
  it. Where the room ends before the first passage asked for, that passage is read without what stands around it. A
  `scope` is read as it is.
- **A scope is read on by the same call.** `read` with a `scope` and no `refs` leaves out the chunks whose text the
  context holds or the turn has noted down (section 7.5), and where some are left its end says how many and that the
  same call gives those that follow. Where more than four times as many are left as such a call gives that has its step
  to itself, it says to narrow the scope or to search in it: one that shares its step with three others gives a third
  of that and would be given up too soon. Where none is left, the scope is asked for once more as it was written, and
  the result gives its size and, under `already_read`, its passages by document without their text a second time, as
  many as the call's room holds; its end says how many there are and that all of them were read, and stand above or in
  the notes. [Measured] Told that only in a last line, beside a size of 0, the model of 26 billion parameters took the
  thing for one that is nowhere and searched for it again ([report](../../reports/agent-service.md)). A scope that
  holds nothing says so by its size. A chunk that was cut for its room is not yet read. One that is retired since no
  scope takes: navigation gives it in its error's `details`, and the reading is asked for without it. ponytail: they
  are left out by the clauses that a scope has room for, 200 chunks each; where a context holds more, the end says to
  narrow the scope, since the same call would give the same again.
- **The bound.** A result, a failure among them, is one line of JSON, and that line after it, of at most the characters
  it is called with, which are 1,000 at the least. A listing is cut at an item, and `cut` says how many of how many
  items fit and what makes room; a page of `facet` is asked for again as long as what fits, three times at most, so that
  its cursor goes on from the last item shown, and where not one fits it gives none. Of the map's nodes cards go before
  a node does, as above, and a description loses the names of its entities first, then its passages and entities, then
  all but its text, and only then a part of that. Of the references read as others, each with all it became, a result
  shows the first ones, at most twenty and at most a quarter of its bound, and their number; a document's title is cut
  at 200 characters. A reading is not cut: navigation is asked for nine tenths of the bound, the rest being for the JSON
  around the text, and where that takes more, as around many short extracts, for less, three times at most and the last
  time for less than half in proportion, since the JSON around one text does not shrink with it (`too_large` where even
  that does not fit). So `left` and `next` say where to read on, and where the room and not the model's own `max_chars`
  ended the reading, `cut` says that fewer references or calls leave more for each. In one case the rest of a text is
  not reached so: navigation cuts a first chunk that is longer than the whole budget and goes on after it ([07
  §7.8](07-navigation-ssd.md#78-reading)). There `cut` says that the chunk is to be read alone with more room. A chunk
  that was asked for and had no room is among the references that the result gave, unread.
- **A description that is not there is written on request**, and the tool waits for it: it reads the node again every
  two seconds, for as long as `limits.describe_seconds` and the turn's time allow, or until the turn is cancelled. Then
  the node answers by its passport with `state: generating`, and so does one whose text cannot be written: with `why`
  where the request for it is refused, or with `state: failed` where its writing began.
- **Beside the text for the model** a result has its sizes by name, the epoch and the run it was computed from, and the
  references it gave, each once, with whether its text was given too (a chunk that `search` lists is `read`, for its
  snippet, and so is a node whose description or lead was given; [Runtime §5](../../agent/04-agent-runtime-ssd.md)):
  what a turn's step shows, and what a citation is checked against (section 7.4). It has the texts of a reading too, and
  the room from which the same call would give more: what the loop knows of a context it takes from there, never from
  the text that the model was shown, which may quote anything.
- **A failure is a result**: the common error object ([10
  §7](../infrastructure/10-contracts-and-data-models.md#7-error-model)), and for one that may pass what to do meanwhile.
  Its message is cut at 1,000 characters, and at half the bound.

`ig_agent.navigation` is the client. A request carries the reader's `X-User-Id` and `X-User-Roles` and the turn's
`X-Correlation-Id`. At most four are at navigation from the whole process, half of its pool of connections, which the
map's page shares; a place is held for one request. A failure that is retryable is asked once more after a second, and
then reported: a statement that navigation cancelled at its timeout is one, so its report says to narrow the scope.
Navigation silent for thirty seconds is `upstream_timeout`, and an answer that is no JSON object `upstream_error`.

### 7.2 The loop

`ig_agent.loop` runs a turn as a graph of LangGraph, whose nodes are the states of the loop:

| Node | Does | Goes on to |
|---|---|---|
| `opened` | begins a history: the first of a turn from the question, the top of the map, the index of the notes and the passages nearest to the question; the one after a hand-off from the notes themselves in the place of those passages (section 7.5) | `model` |
| `model` | one request with `tool_choice: auto` | `complete` with an answer; `tools` with calls; `again` with neither |
| `complete` | holds an answer against what is left, where the profile's `context.look_on` is on (below) | `model`, or `findings` where the context is full, with something left; else `rewrite`, or `check` where the context read no passage and did not begin with the last of several notes, or where the draft is the answer as it is (section 7.5) |
| `again` | leaves out a reply that the cap cut, that is empty, that has a call written in it as text, or that makes more calls than a step can answer, and asks once more, without reasoning | `model`, or `findings` as after `tools`, and where nothing came of it (`reason` `nothing`): after a second in a row, or where the gateway failed after an answer was sent back. The turn then answers with what it has |
| `tools` | runs the reply's calls and appends their results | `model`; `findings` where the context is full or a budget has ended |
| `findings` | writes down what the context read, by a request of its own and calls of `notes` that the loop makes (section 7.5); without a request where the tools gave nothing | `opened` for a fresh context, `answer` at a budget's end |
| `rewrite` | where the profile's `context.rewrite` is on: writes the answer in a context of its own, a request without tools, from the passages that were read, the notes and the draft that the model ended with (section 7.5). It asks for no reasoning. Where the reply is no answer, or keeps less than the draft, it asks once more; the draft is the answer where nothing better comes | `check` |
| `answer` | the same at a budget's end, where as many of the passages go as fit; over the draft that was sent back, as `rewrite` does, where there is one and it has room, and beside it where it has other sources only; else it asks once more after a reply that is no answer, without reasoning, and a second one fails the turn (`upstream_error`, `reason` `no_answer`), or does so with the gateway's `content_rejected`, which without tools stands for an empty text and for a refusal | `check` |
| `check` | checks the answer's sources (section 7.4) and stores it | `repair`, once, where a mark fails; else the end |
| `repair` | asks for the answer again with `tool_choice: none`, telling which marks failed, repeated once as `answer` is; with no answer the first one stays | `check` |

- **A call written as text is no answer.** A small model sometimes ends a reply with a call in words, which nothing
  runs. The catalogue knows one by its form (`writes`): a tag of calls that opens one, a tool's name with one of that
  tool's own arguments, a line that begins with a tool's name and an object, an object that names a tool and its
  arguments, a line that begins with an object under a tool's name, or a tag of a tool's name before an object, the last
  two with one of that tool's own arguments in the object. A tool's name in a sentence, a call set as code inside a line, as the log and the headings of results have it, and a function
  of that name with arguments of its own are none; a call set as code that is all of the last line, as a model copies it
  from there, is one, also with a stray word before it. With tools the model is told so and goes on; without them it is
  asked once more, and then what stands for an empty reply stands for this one (the draft, the answer not repaired, or
  the turn's failure). [Measured] Of the 8,669 answers that the runs before 2027 had stored the rule takes seven, each
  of them such a text.
- **An answer is taken where nothing is left** (`complete`). The loop names what is left by two things. A request with
  the question and the draft alone, without tools or reasoning and not streamed, asks for the parts of the question that
  have no answer; one that is cut or fails names none. And `ig_agent.unread` counts, for each thing that the turn looked
  for in `search`, in `find_entities` or in a scope, the passages on it that a `read` of its scope would give: what a
  search showed a part of, and what was cut, is unread, and so is what a context read that was left without noting it
  down. They are those linked to the entities of that very name together, by `link: any`, or by `mention` where any
  leaves more than 100 or where the model was told of those, or, where there are none, those that hold each word of it
  that has three letters or digits. A word of five letters or more, of four in Cyrillic, where the last one changes with
  the case, is asked for without its last third, and a designation, which has other signs, as it stands. A text with
  more than four such words is a sentence and has none. A thing with more than 100 passages is passed over, and of the
  others the twelve with the most are told. The model is told that its draft is kept, and gets it back with them, each by
  its name, its scope and its count, and with the call that reads one on, or with the request to read several in one
  step, as many as `limits.parallel` allows and as its bound gives 5,000 characters each. The mark of it (`again`,
  `reason` `unfinished`) keeps the references that the draft cites and how many of its marks fail, and none of its
  text. A thing is
  told of until a `read` asks for it by its scope (`followed`), and none where all were told of and no count fell since;
  the parts are told of as long as they become fewer. A line of which neither the whole nor a word of four letters
  stands in the question is no part of it, so that "none" ends the look in any language. The request for the parts is
  one of the turn's calls, though it fails, and is not made where no call would be left after it. The last thing that
  the turn looked for is counted first, the names before the entities that a scope asked for, since a name may be that
  of several, and no more than 36 are, three times what is told; each name is looked up once in a turn and a place with
  nothing unread counted once, and the count ends with the turn's time, with its cancel, and with a call that navigation
  does not answer, which counts its thing as neither read nor empty: the next look asks for it again. An answer longer
  than a reply may be (`limits.output_tokens`), as several put together may come to be, is not held against anything,
  since no reply would write it whole again. [Measured] Asked only whether that was all, the open model of 26 billion
  parameters went on from 25 of 25 answers to wide questions and from 67 of 75 to single ones, which were done
  ([report](../../reports/agent-service.md)).
- **An answer that was sent back is kept** (`draft`) until the turn ends, through a hand-off too, and is the answer
  where the gateway fails after it (`partial`). One that cites nothing and leaves parts out is not kept. A later one
  takes its place where it keeps half of its sources, as in section 7.5; where it has other sources only, the two stand
  together; where it adds none, the first stands. What stands is what a repair is asked of: it takes the place of the
  last message, and its length is counted. Where the window has no room for the repair, the marks that fail are taken
  out without it.
- **A context after a hand-off opens with what is unread** besides the notes: the same count, of all that the turn
  looked for, where `context.look_on` is on. The notes take that much less. An answer that comes there still goes back
  for what no `read` has asked for yet.
- **What the turn has of the map is counted** (`ig_agent.coverage`, PL-208), where `context.look_on` is on and the
  profile has `map` and `facet`: of each community how many passages `search` listed and `read` gave in any context of
  the turn, and how many of those were read, if only in part. Navigation counts them, `POST /chunks:facet` by community
  over 200 references at most at a time, and no model is asked. A community is *unopened* where four of those passages
  or more lie in it, a fifth of them all or more, and none was read. A draft that goes back for another reason is told
  of them, three at most, each by its title, its count and the scope that reads on there, where they and the communities
  in which the passages that the draft cites lie are three or more in all: a question about one thing has no use for it.
  A context after a hand-off is told the same, by the communities that the turn read in. It happens once a turn, the
  mark of it names them (`unopened`), and no draft goes back for them alone. The answer keeps the whole count
  (`coverage`). A passage that was retired since is left out of the count. Where navigation does not answer, the turn
  goes on without it and asks for it no more: a navigation that is silent holds a turn up by a minute, its request and
  one repeat. It is counted after the turn's time too, for the writer of the answer. [Measured] Over recorded turns, as
  of the first draft of each, 3 and 1 of 32 turns about one fact would be told (`claude-haiku-5-5` and the open model of
  26 billion parameters), and 26 of 128 and 11 of 96 wide ones. Over a corpus of 44 thousand passages a request for 20
  of them takes 0.3 s at the median and one for 200 takes 0.45 s, the same with four at once; an answer needs two, for
  those it read and the others, and a draft that goes back up to three more.
- **What the model is sent** begins with the tools and the system text, the same bytes in every request, and after them
  grows and is never edited, so that a provider's cache holds it. A reply goes back as it came, with its `replay` and
  without its `reasoning`, which is a reader's. Of a reply's text a line that stands three times or more running is
  kept once: [measured] asked without reasoning, a model wrote the mark of its reasoning 2,579 times before an answer.
  The request that writes down what a context read has a system text of its own and no tools.
- **A request after the first of a context is measured before it is sent**: the last one as the gateway counted it, its
  reply, and what was appended since at the profile's `chars_per_token`; the first is within the window by the profile's
  rules (section 3.1). A server that counts no tokens cannot serve a turn (`upstream_error`). Past
  `context.handoff_tokens` it is not sent: what the context read is written down, and a fresh context follows.
- **The loop's own lines** (`ig_agent.prompt`) stand at the end of the last result of a step, never in a message of
  their own after it, and are a message where a reply was left out and there is no result ([08
  §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)): what is left of the budgets once the notice share of any is
  spent, that a reply was cut, that calls were not run, that the graph moved on, that a second reading ended with no
  note written but the plan, and where else to look while the model has looked for nothing itself.
- **The budgets** are read before each request with `auto`. Of the steps two are kept, to write down what was read and
  for the answer, so a turn makes `budget.steps` calls and three more at the most: a repeat of the answer's request,
  the repair, and its repeat; or four, where a draft is written again: that request and its repeat, and the same two. A
  request for the notes that fails is one of the steps. One without reasoning (`effort: none`) that the gateway refuses
  (`invalid_request`), as where a server does not know that value, goes again with the route's own effort, and is no
  other call. A call begun before the turn's time ended is waited for, and of
  a step's calls none is begun after it; a request begun after it, as the answer's may be, may still be tried again for
  a minute.
- **The calls of a reply** run together, `limits.parallel` at once, and share `limits.step_chars` in equal parts, less
  600 characters for the loop's own lines and 120 for the frame of each result; a call takes no more than
  `limits.read_chars` (`read`, `notes`) or `limits.result_chars` (any other). The calls of `notes` run after the others,
  one by one in the order given, so a note may cite what the same reply read. Where a part would be less than the 1,000
  characters that a result may need, the calls that find no room are not run: each has a result that says so, and the
  model is told to ask for fewer. A call of a tool that the profile does not offer, or whose arguments are no JSON
  object, or one nested deeper than 32 levels or with a number that is not finite, is a result with an error too.
- **`read` keeps to references that the turn was given.** One that no result of the session holds and the question does
  not name is left out before the call, and the result says which; where nothing else was asked for, the call is an
  error that says how to come by references. A document whose id is copied with one or two digits wrong is read as the
  one that was given: no other is so near. Any other reference is a number, and one digit more or less is another
  passage's. A `scope` without a clause beside them is left out, since it would add the whole corpus. A model of modest
  size writes numbers of its own, which in a corpus stand for any passage at all. Beside a `scope` one whose text
  stands in the context or was noted down is left out too: the scope is what is left to read.
- **A call that a context holds the whole answer of is not run again in it.** The same tool with the same arguments,
  letter for letter, is an error (`repeated`) that says so and names the first six passages that its result listed and
  the context has not read. A reading that goes on by the same call is no whole answer, and neither is a result that was
  cut for its room, once a call has more of it. [Measured] An
  open model of 26 billion parameters spent a third of its calls so, two larger models next to none
  ([report](../../reports/agent-service.md)). A call that was refused may be made again, and so may `describe`, which
  may have a text by then, and `notes`; a fresh context holds no answers and asks anew.
- **A reply is read as it is written** (`ig_common.gateway.turn`): each piece goes to the turn's stream at once, and the
  closing chunk holds the whole message, which is what the loop works on and keeps. One that breaks off once some of it
  was shown is taken back by a `mark` (`again`, `reason` `broken`) and asked for once more, which counts as no other
  call.
- **A failure of a tool is the model's to deal with**, navigation out of reach among them; the turn goes on. A failure
  of the gateway that the turn's time does not outlast, or that breaks off a reply for the second time, ends the turn
  with its code; one that would read as the reader's fault, such as a refused service token, is `internal_error`.
- **The basis** of a turn is the newest epoch and run that a result named. When it changes during the turn, or the one
  that the turn opens with is not that of the session's newest note, a `mark` and a line to the model say so.

### 7.3 A turn's life

`ig_agent.turns` runs a turn on a thread of its own, begun by a request and not owned by it.

1. **Asked.** The gateway's routes are read first (`GET /v1/routes`), before the request takes a connection of the
   database, so that a silent gateway holds none. Then in one transaction, which holds the session's row: a turn of the
   session that a stopped process left is ended; another that runs refuses this one; the profile is read and checked
   against its route's window (`dependency_unavailable` where the gateway could not be reached or serves no such route,
   `details.route` naming it); the row is written as `running`; a place of the process is taken. A repeated
   `Idempotency-Key` returns the first turn. A request that fails gives its place back.
2. **Run.** A step's row, the notes it changed, and the turn's `usage` and `basis` are written together, and only while
   the turn's state is `running`. A turn is run by one process alone, so its state is the whole fence: once it is
   cancelled, deleted with its session, or ended by its lease, the thread's next write finds nothing to write, and the
   thread stops. The state is also read before each call, of the model with each repeat that the gateway's client makes,
   and of a tool; so no call begins after that. A cancel or a deletion is heeded between the pieces of a reply too: the
   gateway's stream is closed, and with it the provider's, and nothing of the reply is kept. It waits for a piece, so
   for the first one, for the end of the calls that a model writes, and for the whole reply of a backend that streams
   none ([08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)); one that reached another process of the service
   waits for the next call or write.
3. **Kept alive.** A second thread renews `running_until` every third of `IG_AGENT_TURN_LEASE`, whatever the first one
   waits for. It leaves off when the turn is over, or when the turn has run past its time by six calls of the model,
   each as long as the gateway may be silent in one: the one in flight and the five that may follow it. So a thread that
   hangs is in the end taken for dead, and its readers are let go. ponytail: it keeps its place in the process until a
   restart.
4. **Ended.** The answer with the notes it made `stable`, or the error, is written with the state. A turn that fails
   leaves the notes it wrote. A turn whose lease has passed is ended `failed`
   (`internal_error`, `reason` `interrupted`, `finished_at` the end of the lease) by the next request that reads or uses
   its session. A process that is told to stop leaves the open streams after five seconds and ends without its turns'
   threads, inside the time that Docker gives it. It finishes no turn: there is nothing to resume, and the reader asks
   again (RQ-8 of the Runtime).

ponytail: the bound on the turns at once is the process's; it becomes the deployment's when there is a second replica.

### 7.4 An answer's sources

`ig_agent.ledger` holds one rule ([the Runtime, §7.5](../../agent/04-agent-runtime-ssd.md)). The ledger is the `refs` of
the session's steps, those of its earlier turns first: every reference a tool gave, and whether its text was given too.

- **A mark** is a pair of square brackets that is meant as a source, by what stands in it outside a bracket of its own.
  It names a reference, well formed or not (`[chunk:12]`, `[see chunk:12]`), or it holds nothing but references without
  their colon, footnotes' ids and numbers (`[chunk 12]`, `[^1]`, `[3, 12034]`). Its parts stand between commas or
  semicolons. Any other bracket is text: a link, a word, a note's path, numbers that all have a year's four digits, and
  one that its paragraph does not close. A mark inside another or over two lines is not missed.
- **Three forms are written out**, as a model writes them on its own. A run of neighbours, `chunk:12-15`, at most ten,
  stands for each chunk in it. What a mark says of its sources, a document's title, date or kind, is set after those it
  follows, or before the first of what a semicolon sets apart, after that one, in round brackets: `[chunk:12, letter,
  2026-05-01; chunk:40, report]` as `[chunk:12] (letter, 2026-05-01), [chunk:40] (report)`. It goes with them where none
  of them holds. A number right after a chunk is the chunk of that number where the session was given one, since a model
  names the kind once for several (`[chunk:12, 40]`); any other number is a source that fails, but for a year and for
  one among the words. After a semicolon the count begins anew, so `[chunk:12, letter; 40, report]` names two chunks. In
  an answer a whole reference that stands outside a mark, bare or in round brackets, is given its own: a reader opens it
  and it is held to the rule. A dash with a space beside it is the sentence's there (`chunk:12 – 14 units`), and what
  stands in a link or another address is left alone. A note's bare reference is a source of it where it holds, and text
  where it does not, since a note may name what is still to be read. Three readings are beyond the rule: words that
  stand before each of several sources with commas alone between them are read as if they stood after, but for the first
  of them; a number that a mark says of a chunk, where a chunk of that number was given too, is that chunk; and a
  chunk's bare number that has words of its own (`[chunk:12 (a letter); 55 (a report)]`) is not taken for a source, and
  stays words that no one checks.
- **What is left is read again** until it stays as it is: a bracket around a mark may read as one once the mark in it is
  written out, and no stored text holds a mark that was not checked. One pass takes a time that grows with the length
  alone. Marks nested in marks take a pass for each depth; no reply of the gates held such.
- **A reference in another spelling is read as navigation gives it**: with a space after its colon, in capitals, or a
  document's id as a chunk's, `chunk:<uuid>`.
- **It holds** part by part. A part holds when it is a reference in navigation's forms and in the
  ledger: a chunk with its text, a document with the text of a chunk of it, a node by any tool that gave it.
- **It fails** as `not read`, `given by no tool` or `no reference`. The model is told each part that failed once, by its
  reason, in 1,200 characters at the most, and writes the answer again, with the highest cap that the window leaves,
  since the answer may have needed it. What fails after that is taken out: a bracket keeps the references that hold, one
  that keeps none goes with the space before it. The answer is stored with `grounded: false` and `removed`, their
  number. Where a repair says nothing beside its marks and what they say of their sources, or the gateway fails it, the
  first answer is kept, less its own.
- **`citations`** numbers the references that hold in the order they come first. A chunk or a document has its
  document's title and the chunk that a reader opens, which for a document is the first of its chunks that the session
  read.

The check says that a source exists and was read, not that it says what the answer claims. Four limits are known: a
bracket of numbers in a piece of code (`row[0]`) or in an interval (`[0, 10]`) is taken for a mark, a chunk's bare
number between 1000 and 2999 for a year, a reference that an answer names as not read yet for a source that fails (the
system text asks for words there), and the line that defines a footnote keeps its text when its mark goes.

### 7.5 The notes

`ig_agent.workspace` holds a session's notes and the tool that writes them, as [the
Memory](../../agent/03-working-memory-ssd.md) designs them; `ig_agent.opening` says what a context has of them,
`ig_agent.bundle` writes them as files.

- **They are read once in a turn** and lie in its memory, since one process alone runs a session's turn. What a call
  changed goes to the database with the call's row.
- **The tool `notes`** has eight commands: `view`, `create`, `str_replace`, `insert`, `delete`, `rename`, `search`,
  `deprecate`. A model is sent one flat object of all their arguments, the form a provider takes, with what each command
  takes in the description; what it writes is held to the form of its command, and mended as any call is (section 7.1).
  A note's text is `content` to the model and `body` in the contract, and what the index says of a note is made from it.
  An `insert` into a note that is not there begins it, one of a text that the note holds as whole lines is refused
  (`conflict`), and a `create` of the plan that has a title at the most shows the plan.
- **A note** is `plan.md`, which the loop makes with the session's first question, or lies in a folder that is its type:
  `findings`, `entities`, `nodes`. A rename keeps it there. Its name is letters and digits of any alphabet with hyphens
  between them. Capitals, spaces and other signs are written so, and `.md` is added, in every command's path.
- **Every write is held to all the rules** ([Memory §6](../../agent/03-working-memory-ssd.md)) as the note then stands:
  the marks of its body, its sources and its `resource` by the ledger's rule (section 7.4), and the references of its
  `scope`; a source cited or a scope counted in for a finding; what a note is about for the others; a body of 1 to 8,000
  characters, without definitions of footnotes; a scope of 2,000; one continuation. A write that breaks one is refused
  with the rule and changes nothing. The refusal's code says which kind it was: `unread`, `unsourced`, `too_long`,
  `conflict`, `not_found` or `invalid_arguments`. A reference in the body is listed among the `sources` by itself; the
  model names a source only for a footnote.
- **A context opens** with the question, the top of the map, the index of the notes, the plan (under version 3 of the
  system text, once a line stands in it) and the session's earlier turns, each within what the window's rules count for
  it (section 3.1). The top is what the tool `map` gives without a `parent`, read once in a turn and kept as its first
  step, so that an answer may cite what it named; where it could not be read, its place says why and the turn goes on.
  Of the index the newest lines that fit, and the number of the older notes by folder. The earlier turns are numbered in
  the order they were asked: the last one answered, its question cut at a quarter of the bound and its answer at half; a
  line for each other, as many of the last as fit; and in the place of its line each answer that fits whole, the last
  first. After a hand-off come the last calls, ten at the most and as many as 1,000 characters hold, a line each: what
  was asked, and what it came to or why it was refused. Then come the notes that the turn wrote and those it opened,
  whole, as many as half of the room beside a full step holds, and the names of the rest. The top of the map gives way
  where it does not fit beside them.
- **What a context read is written down before it is left** (`findings`), at a hand-off and at a budget's end, whatever
  the model asks for at that moment. The request holds the question, the earlier turns and what the tools gave: the
  passages as plain text by document, of one that a search listed and nothing read the part that it showed, and the
  results of the other tools. It goes without tools, with a system text of its own and with `effort` `none` ([08
  §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)). Its text becomes `findings/read-N.md`, by calls of `notes`
  that the loop makes and keeps as steps: cut at a line where a note holds a sixth of what a full step leaves of the
  window (1,000 characters at the least, a full note at the most) and gone on with in the next; without the rounds of a
  model that writes again what it wrote; less the marks that name nothing read, of which a line that has no other says
  "(no source holds)"; and with the passages looked through as its scope where it cites nothing. Where the session has
  no room for all of them, as many of these as it takes give way, the oldest first, none that an answer used or that is
  of this turn; where that is not enough, nothing is kept or lost. A `read` with a scope passes over what was so noted;
  where the text did not come, was cut or was not kept, it does not. [Measured] Asked to call `notes` for it, the open model of 26 billion parameters did so 7 times of 19
  ([report](../../reports/agent-service.md)).
- **A turn begins with the passages nearest to its question**, whole, as many of the first 20 of a search as
  `context.nearest_chars` hold; 0 leaves them out. The loop makes the search and the reading itself and keeps both as
  steps, so an answer may cite them. A follow-up is searched with the question before it, since by its own words it
  names nothing. After them stands where to look on: by a name, by a type, in other words. It takes nothing from the
  model, which has the same tools and budget: [measured] left to begin by itself, an open model of 26 billion parameters
  told less than the same model did of those passages alone ([report](../../reports/agent-service.md)). A line says in
  which communities those passages lie, the five of the most, by a `facet` that is a step too, and where to look on
  names the map as well (PL-208).
- **The answer is written in a context of its own**, where the profile's `context.rewrite` is on, as the shipped ones
  have it. Where its context read passages, or began after a hand-off with several notes, of which an opening shows the
  last that fit, the model's answer is a draft (`again`, `reason` `draft`, with the references that it cites and how
  many of its marks fail, and none of its text): the question, the notes, every passage of its context as plain text, by
  document and in the document's order, and the draft are sent once more, and that reply is the answer. [Measured] At
  the end of a long context the model of 26 billion parameters left out what stood far above, whatever it was told
  there; the draft keeps what it had right, the order of dated values first. The draft stays where the passages do not
  fit beside it, where the gateway fails or is silent for longer than its client waits, or where, asked for twice, the
  reply is no answer, cites nothing that holds or keeps less than half of what the draft and its included notes cite:
  the same model sometimes wrote a call out as text there, which is no answer (section 7.2), or what it would look for
  next. An answer that is written over a draft is asked for without reasoning, the first time too. [Measured] Of 17 such
  requests of long turns that asked for it 13 were cut in the middle of it and 2 brought calls in words; without it all
  17 brought an answer ([report](../../reports/agent-service.md)). And of each of two models 40 that had ended by
  themselves with it were sent again without: on the mean what they told of what was asked was 0.54 for 0.52 (the model
  of 26 billion parameters, in a ninth of the tokens) and 0.56 for 0.56 (`claude-haiku-5-5`), none was cut, and of the
  passages that they cite the share that bears on the question was 89 % for 92 % and 79 % for 83 %. A passage and its
  document are one source in that count, whichever of them a text names, and a passage named by its number alone,
  `[88]`, is that passage where the session read it: such a mark fails the check of section 7.4, which has it written
  out. (A number that can be a year is text there and here.) Where the repair does not mend them and the text is left
  with less than half of the draft's sources, the draft is the answer after all. After a hand-off the notes hold what
  the contexts before it read, and the answer is written from them and the passages at hand. A line of a passage that
  begins as a title or a reference does there is quoted (`> `), so that no text of a corpus stands as another
  document's. No passage says where on the map it lies, so where the communities that the turn read in and the unopened
  ones are three or more together (section 7.2), a block of 600 characters at most does: how many passages it read in
  the six largest of them, and how many it was given of the unopened ones. It names places by their titles and no source
  by its reference, and asks for nothing. [Measured] Over recorded turns 60 and 63 of 64 wide ones would have it, and 13
  and 16 of 32 about one fact, which a search takes over several communities too.
- **A draft that holds is the answer as it is** (`ledger.settles`), and nothing is written again: one reply in a turn of
  one context, where each mark of it holds and it cites a document at the least and half of the documents that the turn
  read, if only in part. Of the passages that a turn opens with, which no one asked for, those documents count that the
  draft cites. What such a draft leaves out a second writing left out too, on the mean: [measured] over the recorded
  turns of two models it ends 54 of 64 about one fact and 96 of 198 wide ones in the window of 64,000 tokens, and 18 of
  32 wide ones in that of 200,000, and no model tells less of what was asked. The window of 32,000 was not read. Any
  draft whose marks hold would end more, and the model of 26 billion parameters then tells less. A draft put together of
  two replies is always written again, since no model wrote it as one, and so is one after a hand-off: its context has
  not read what the notes hold.
- **An answer at a budget's end** is written so too, over a draft only where one was sent back (section 7.2), and from
  as many of the passages as fit. The
  notes stand before them, within `context.notes_chars`: whole, those the turn wrote, the first one first, and after
  them those it opened; what does not fit is named, the last ones before the first, since those were written from the
  passages that stand here too. A turn that has neither passages nor a note but its plan answers after
  what else it found, where the window has room for that, the answer and its repair.
- **A table is included** by a line of the answer that holds a note's path in double square brackets. It stands for the
  note and those that continue it. The answer keeps one copy of each (`inclusions`), under the first mark that reaches
  it, a footnote's mark written as the reference it stands for, and `citations` numbers the marks of the copies where
  they stand. A deprecated note is left out. The mark of a note that is not there or is the plan, or that has nothing
  left to stand for, fails as a source's does. A mark that shares its line is given one of its own where the line says
  nothing else, but for a list's sign, emphasis, punctuation and sources, which go to the next line. Beside words, or in
  a table's cell, it names the note and includes nothing: it is left as its path, which the page's list of notes has, but
  for a plan without a line.
- **An earlier answer is a note to read alone**, `answers/<n>.md`, by the number of its question in the session. A turn
  makes them from the stored turns as it begins, the notes that one included in their places. `view`, `search`, after
  the notes, and the whole index have them; an opened one is among the notes that a new context and the writing of an
  answer hold, and a command that would change one is refused. An answer includes none, since each would hold those
  before it again: a mark of one that has a line of its own fails, and the repair writes out what is needed. Beside
  words its path gives way to its question, since the page's list of notes has no such path.
- **A note that an answer used is `stable`**: one it included, and one that its turn wrote or opened and that rests on a
  source the answer cites. The answer names them in `notes`.
- **As files** ([the Open Knowledge Format's](../../agent/03-working-memory-ssd.md) layout): a note is Markdown under
  YAML front matter, a key and a JSON value a line, with its footnotes defined at the end; `index.md` carries the
  format's version, and `log.md` the session's last 200 calls.

ponytail: `search` looks for words as they are written, through the notes in memory, 200 at the most; full text of the
database when a workspace outgrows that.

### 7.6 The page's chat

The map's page ([07 §9](07-navigation-ssd.md#9-deployment-and-configuration)) has a second tab beside a node's details,
Chat, on a corpus that binds an `agent` profile, or where its address asks for it: `#<corpus>/chat`,
`#<corpus>/chat/<session>`. The chat's state is its own, so nothing that is opened on the map disturbs it, and while a
turn runs the tab says so.

- **One canvas** shows a turn: the question, then its rows in their order (section 6), then the answer. The stream and
  the stored turn give one model, and one function draws it, so a chat that is read again looks as it did. A page that
  is loaded in the middle of a turn, or whose stream broke, reads the turn every two seconds until it has ended.
- **A tool's row** is its name, its input in one line, and the counts and the time it came back with; opened, the input
  whole and the references it gave. A thought shows its first four lines until it is opened.
- **A draft** stands under the rows while a reply is written, and leaves as the contract says: a repair or a repeat
  takes it off, the reply's own row or the answer takes its place.
- **The text of the model**, but for a thought, is drawn as Markdown: headings, lists one in another, tables, bold,
  italic, code. Anything else, a link and a tag among them, is shown as it is written, and every string is set as text
  ([11 §6](../infrastructure/11-deployment-operations-ssd.md)). What a table's row holds beyond its head's cells stands
  in the last of them.
- **A reference** in a mark is a button that opens its node, entity or chunk in the details. A document opens at a chunk
  of its own that was read, which an answer's citation and a tool's row name; in a note and beside the calls nothing
  names one, so there a document is its title. In an answer a mark is a number, titled by its source; the numbered
  sources are listed under the text. A note that the answer includes stands in the place of its mark, its references
  numbered with the answer's.
- **Under an answer** the page says what it took (calls of the model, seconds, tokens and those from the cache) and the
  epoch it read, whether its look was ended for it, and how many of its marks did not hold and were taken out.
- **Two drawers** hang over the canvas. Conversations lists the reader's sessions, the latest hundred, each to open or
  to delete, and says that everyone with the same token shares the list, since a role's token is one user (O-5). Notes
  shows the session's notes, to read, and the plan among them once a line stands in it.

The session a corpus's chat was last on is kept for the browser's session under the corpus's name, once it was read: an
address that names one the service does not know leaves it. Signing out clears it. Stop works once the service has given
the turn its id. A question that is refused because a turn of its session runs, asked from another tab, goes back to its
box, and the session is shown again with that turn.

### 7.7 The baselines

`ig_agent.baseline` is what the agent's answers are held against ([Flows §7.2](../../agent/05-reference-flows.md)):
plain retrieval with one call of the model. It is a command of the service's container, `python -m ig_agent.baseline
<corpus>`, with the service's settings, and no operation leads to it. It reads one question from its standard input and
prints its answer in the form of a turn.

1. **The first baseline** makes one `search` with the question, `bridge`, `k` 20. **The second** makes it in a scope:
   where the entities of the question's name are mentioned, the exact matches of `find_entities` or, where none is
   exact, its first item; for a question without a name, or whose name is not found, in the first topic that
   `find_nodes` gives for it. Where that gives none, it searches the whole corpus as the first does.
2. The chunks are read whole with `read`, asked again for those that had no room in a result.
3. The model is asked once on the agent's route, without tools, under the agent's own sentences on sources, dates and
   what is not known. A reply that the cap cut is asked for once more with twice the cap; an empty one the gateway
   refuses, and the turn has failed.
4. The answer is held to the rule of section 7.4. A mark that fails is taken out, and there is no repair.

---

## 8. Integration requirements

| With | Carries |
|---|---|
| PostgreSQL | the schema `agent`; reads of `pipeline_api`; `pipeline.register_profile` at the start |
| `navigation` | each tool's request, as the reader (section 7.1) |
| `llm-gateway` | `GET /v1/routes` as a turn starts; `POST /v1/chat/completions` with tools for each call of the model, on the profile's route ([08 §3.1](08-llm-gateway-ssd.md#31-route-configuration)), with the service's own token |

---

## 9. Deployment and configuration

| Aspect | `agent-api` |
|---|---|
| Runtime | CPU container of its own, from its own image |
| Library | `langgraph`, the graph's runtime, pinned, in this service alone ([Loop §1](../../agent/07-loop-library.md)); [Proposed, PL-198] MLflow's tracing package, by the extra `tracing` of `ig-common` |
| Configuration | `IG_DATABASE_URL`; `IG_AGENT_HTTP_HOST` (`127.0.0.1`), `IG_AGENT_HTTP_PORT` (8087); `IG_AGENT_RETENTION`, seconds, from an hour to a century, 90 days unless set; `IG_AGENT_TURN_CONCURRENCY` (4: a turn holds one call of the model at a time, and the route admits four); `IG_AGENT_TURN_LEASE`, seconds (120); `IG_NAVIGATION_API_URL`; `IG_LLM_GATEWAY_URL`; `IG_SERVICE_TOKEN`, the agent's at the gateway; [Proposed, PL-198] `IG_MLFLOW_URL` and `IG_TRACE_DAYS`, where a turn's traces go and for how long ([11 §4](../infrastructure/11-deployment-operations-ssd.md#4-configuration)). For a synthetic corpus only, and in no Compose file: `IG_AGENT_DEBUG`, a folder, and `IG_AGENT_DEBUG_CORPORA`, names with commas between; a turn of a corpus named there writes each request to the model and its reply as a line of `<turn_id>.jsonl` |
| Database role | `agent`: all rights on the schema `agent`; `SELECT` on `pipeline_api`; `EXECUTE` on `pipeline.register_profile` and on no other function of the queue |
| Health | `/ready` when the database is reachable and migrated. Navigation and the gateway are not asked: a turn says which of them it cannot reach |

The process registers its profiles before it serves, and ends when the database is out of reach, so that its restart
policy starts it again.

---

## 10. Testing and acceptance criteria

| Level | Tests |
|---|---|
| Database | a session's owner, corpus and alias; the list page by page with two sessions used at once; a repeated key; the sweep; the grants held exact against [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| Loop | against a scripted model and navigation: each edge of section 7.2; a cut and an empty reply, and one with a call written in it, at a step, at the answer and at its repair; a reply that breaks off once and twice; what is shown of a reply before what came of it; each budget's notice and end; a hand-off; a step's shared bound and the calls it has no room for; each request beginning with the one before it; an answer repaired, repaired in vain, and repaired by a reply that is no answer; no request past the window, on each shipped profile, from a model that asks for the most; each rule of the window |
| Notes | each command and each rule on a workspace by hand; a chain after a rename and a deletion; three thousand commands at random, after which the rules hold and the store has what the memory has; a note written as a file and read back; an archive; what a context opens with at every bound; a hand-off, a budget's end and an answer with a table; through the API, a second turn, another reader, a deletion, and a write that fails with its step |
| Sources | each kind of mark, valid, listed only, unknown and malformed; a bracket with several; what is text and no mark; what is left of a text |
| Turns | through the API, on the database: an answer that cites what an earlier turn of its session read, and the same answer in another session; the stream against the stored turn and the contract; a cancel and a reader that leaves in the middle of an answer; what refuses a turn, and the place it gives back; two questions in one session; a cancel and a deletion while the turn runs; each failure's code; a step that outlasts the lease, a process that stopped, a thread that hangs; a turn that may reach no address but its three |
| Baselines | on recorded answers of navigation and a scripted model: what each asks and in which order, with two exact names, with none and with as many as a request lists; chunks read in several goes; a reply that the cap cut; a failure; its sentences on sources held to the agent's |
| Contract | the generated OpenAPI document against the committed one |
| Process | registers three profiles, the same twice; ends without its database; a graph of two nodes run and streamed by the library on the services' Python |
| Edge | every path of the contract reaches `agent-api` through the proxy |
| Page | `tests/web`: a turn from its stream and from its stored rows, equal; the draft of a reply and what ends it; each construct of the Markdown and what stays text; what a reference opens; an included note; a question that is refused, repeated, followed after its stream broke, stopped or left; the two drawers |
| Tools | what the catalogue imports; each definition against the gateway's contract, with no name of a corpus or a reader in it; each request against navigation's; a bad call's message; each result's form, its cut at a bound and its references; a failure that passes and one that does not; a fifth request that waits; the card of a turn; a planted instruction; the tools against navigation's own app on a small corpus |

The increment's acceptance criteria are [the Runtime's,
§10](../../agent/04-agent-runtime-ssd.md).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| The modules | `api` (the sessions and the operations), `turns` (a turn's life and its rows), `loop` (what a turn does), `unread` (what the graph has of what a turn looked for), `coverage` (where on the map its passages lie), `replies` (what a reply of the model is, and how one goes back to it), `held` (what a context holds, and what a call may still ask given that), `prompt` (what the loop says to the model), `profile` (the profile and the window's rules), `transcript` (the shapes that the loop makes, the store keeps and the stream carries), `catalogue` and `navigation` (the tools). `ledger` holds the rule of a citation, for an answer and a note; `workspace`, `opening` and `bundle` the notes (section 7.5). The loop knows its store by a protocol, so it runs without a database |
| The page's modules | in `web`: `talk` (a question's way: asked, followed, stopped), `chat` (a turn and its rows), `answer` (what cites, the answer, a note), `markdown`, `shelf` (the drawers), `place` (the address and the session kept) |

---

## 12. Open questions and decisions

Those of [the Runtime, §12](../../agent/04-agent-runtime-ssd.md).
