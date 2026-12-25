# 13. Agent Service Specification

| | |
|---|---|
| **Status** | Proposed; built package by package ([plan](../../plans/agent-service.md)). This document states what is built and grows with each package; the design of the whole is [`docs/agent`](../../agent/README.md) |
| **Service id** | `agent` |
| **Deployables** | `agent-api` (online) |
| **Schema** | `agent`; `agent_api`, empty: no service reads the agent's data |
| **Decision record** | [ADR 0012](../adr/0012-question-answering-agent.md) |
| **Contract** | [`agent.openapi.yaml`](../contracts/agent.openapi.yaml), whole from the start; an operation not yet built carries the package that builds it |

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

**What is built.** The service, its sessions and its profiles (A5.1), and the first two of its tools, which nothing
calls yet (A5.3). A turn, which answers a question, comes with A5.4 of the plan.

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

None is in a deployment's default set, so a corpus has no agent until an operator binds one (`PUT
/v1/corpora/{corpus_id}`, [09
§3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).
Nothing reads a profile's keys yet: the turn does, from A5.4, and what it adds to them, the tools and the system text,
comes in a profile of another id.

---

## 4. Non-functional requirements

| Aspect | Requirement |
|---|---|
| Isolation | the role `agent` changes no row outside the schema `agent`, but to register its profiles, and reads no schema that holds a corpus's text |
| Privacy | a session holds a reader's words. It is shown to that reader alone and is in no log or metric |
| Metrics | `ig_agent_sessions{corpus_id}`: the sessions kept |

Until accounts exist (O-5) the proxy gives every holder of the reader's token one identity, so those readers share their
sessions.

---

## 5. Data model and persistence

| Table | Key | Columns |
|---|---|---|
| `sessions` | `session_id` | `corpus_id`, `user_id`, `title` (1 to 200 characters, or none), `created_at`, `last_turn_at`, `used_at` (computed: the last turn's time, or the session's own) |
| `idempotency_keys` | `key` | `fingerprint`, `response`, `created_at`, as in every API ([10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)) |

An index over (`corpus_id`, `user_id`, `used_at`, `session_id`) serves a user's list in its order.

The service runs no job, so AGT-4's sweep is made when a session is opened, over the whole deployment, in that request's
transaction. ponytail: a deployment where nobody opens a session keeps the old ones; a timer when that matters.

---

## 6. Interfaces and contracts

Behind the edge proxy; every operation needs the role `reader`.

| Method and path | Purpose |
|---|---|
| `GET /v1/corpora/{corpus_id}/agent/sessions` | the reader's sessions, the last used first; `limit` (1 to 100, 20 unless given), `cursor` |
| `POST /v1/corpora/{corpus_id}/agent/sessions` | opens a session; body `{title?}`, which may be left out; `Idempotency-Key`; `conflict` where the corpus binds no `agent` profile |
| `GET /v1/corpora/{corpus_id}/agent/sessions/{session_id}` | one session with its turns and its notes, both empty until the packages that write them |
| `DELETE /v1/corpora/{corpus_id}/agent/sessions/{session_id}` | deletes it |

The list's cursor is the time the last session of a page was used, in microseconds, and its id, so two sessions used at
once are each listed once. A session used between two pages moves to the front: a reader who pages on misses it until
the list is read anew. `/health`, `/ready`, `/metrics` and `/diagnostics` are those of every service.

---

## 7. Processing logic and state transitions

A session has no state. Its turns will: [the Runtime, §7](../../agent/04-agent-runtime-ssd.md).

### 7.1 The tools

`ig_agent.catalogue` holds the tools over a corpus's graph, as [the Toolset](../../agent/01-toolset-ssd.md) designs
them: of each the definition that a model is sent (a name, a description, a JSON Schema of its arguments), its call of
navigation, and the form of its result. It imports nothing of the loop or of the graph library, so that a server of the
same tools for another agent would copy nothing of it.

| Tool | Navigation's operation | The result opens with | and lists |
|---|---|---|---|
| `search` | `POST /search` ([07 §7.3](07-navigation-ssd.md#73-search)) | `scope_size` and `resolved` (with a scope), `mode_used` | `results`: `chunk_ref`, `rank`, `score`, `role`, `via`, `in_scope`, the document, the snippet |
| `read` | `POST /chunks:read` ([07 §7.8](07-navigation-ssd.md#78-reading)) | `scope_size` and `resolved` (with a scope), `chars`, `truncated`, `left` | `extracts`: the document, `chunks`, `complete`, `next`, the text |

- **The arguments.** The corpus, the reader and the bound of the result are arguments of every call and stand in no
  definition: nothing the model writes chooses them. What it writes is held to the whole schema, whatever its provider
  enforced. A call that breaks it is not sent, and is told the first three wrong fields and what each takes. A clause of
  a scope is read as the form whose one key it holds, so its error is that form's alone. A tool that takes a scope is
  sent `strict: false` ([08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts)).
- **The grammar of a scope** is the shared library's (`ig_common.scope`), with what each clause means beside its form in
  the schema. It is most of a definition's length, so of the tools of one request the first that takes a scope holds it
  and the others refer to that one.
- **The bound.** A result, a failure among them, is one line of JSON of at most the characters it is called with, which
  are 1,000 at the least. A listing is cut at an item, and `cut` says how many of how many fit and what makes room. Of
  the references read as others, each with all it became, a result shows the first ones, at most twenty and at most a
  quarter of its bound, and their number; a document's title is cut at 200 characters. A reading is not cut: navigation
  is asked for nine tenths of the bound, the rest being for the JSON around the text, and where that takes more, as
  around many short extracts, for less, three times at most and the last time for less than half in proportion, since
  the JSON around one text does not shrink with it (`too_large` where even that does not fit). So `left` and `next` say
  where to read on, and where the room and not the model's own `max_chars` ended the reading, `cut` says that fewer
  calls leave more. In one case the rest of a text is not reached so: navigation cuts a first chunk that is longer than
  the whole budget and goes on after it ([07 §7.8](07-navigation-ssd.md#78-reading)). There `cut` says that the chunk is
  to be read alone with more room.
- **Beside the text for the model** a result has its sizes by name, the epoch and the run it was computed from, and the
  references it gave, each once, with whether its text was given too, for which it may be cited (a chunk that `search`
  lists is `read`, for its snippet; [Runtime §5](../../agent/04-agent-runtime-ssd.md)): what a turn's step shows, and
  what a citation will be checked against.
- **A failure is a result**: the common error object ([10
  §7](../infrastructure/10-contracts-and-data-models.md#7-error-model)), and for one that may pass what to do meanwhile.
  Its message is cut at 1,000 characters, and at half the bound.

`ig_agent.navigation` is the client. A request carries the reader's `X-User-Id` and `X-User-Roles` and the turn's
`X-Correlation-Id`. At most four are at navigation from the whole process, half of its pool of connections, which the
map's page shares; a place is held for one request. A failure that is retryable is asked once more after a second, and
then reported: a statement that navigation cancelled at its timeout is one, so its report says to narrow the scope.
Navigation silent for thirty seconds is `upstream_timeout`, and an answer that is no JSON object `upstream_error`.

---

## 8. Integration requirements

| With | Carries |
|---|---|
| PostgreSQL | the schema `agent`; reads of `pipeline_api`; `pipeline.register_profile` at the start |
| `navigation` | each tool's request, as the reader (section 7.1) |

The gateway's route `agent` and its caller are configured ([08 §3.1](08-llm-gateway-ssd.md#31-route-configuration))
ahead of the turn that calls them.

---

## 9. Deployment and configuration

| Aspect | `agent-api` |
|---|---|
| Runtime | CPU container of its own, from its own image |
| Library | `langgraph`, the graph's runtime, pinned, in this service alone ([Loop §1](../../agent/07-loop-library.md)) |
| Configuration | `IG_DATABASE_URL`; `IG_AGENT_HTTP_HOST` (`127.0.0.1`), `IG_AGENT_HTTP_PORT` (8087); `IG_AGENT_RETENTION`, seconds, from an hour to a century, 90 days unless set |
| Database role | `agent`: all rights on the schema `agent`; `SELECT` on `pipeline_api`; `EXECUTE` on `pipeline.register_profile` and on no other function of the queue |
| Health | `/ready` when the database is reachable and migrated. Navigation and the gateway are not asked: a turn says which of them it cannot reach |

The process registers its profiles before it serves, and ends when the database is out of reach, so that its restart
policy starts it again.

---

## 10. Testing and acceptance criteria

| Level | Tests |
|---|---|
| Database | a session's owner, corpus and alias; the list page by page with two sessions used at once; a repeated key; the sweep; the grants held exact against [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) |
| Contract | the generated OpenAPI document against the committed one |
| Process | registers three profiles, the same twice; ends without its database; a graph of two nodes run and streamed by the library on the services' Python |
| Edge | every path of the contract reaches `agent-api` through the proxy |
| Tools | what the catalogue imports; each definition against the gateway's contract, with no name of a corpus or a reader in it; each request against navigation's; a bad call's message; each result's form, its cut at a bound and its references; a failure that passes and one that does not; a fifth request that waits; both tools against navigation's own app on a small corpus |

The increment's acceptance criteria are [the Runtime's,
§10](../../agent/04-agent-runtime-ssd.md).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| One module for the API | the statements stand beside the operations that run them, as in `description`; a `store` module when the turn's rows need one |

---

## 12. Open questions and decisions

Those of [the Runtime, §12](../../agent/04-agent-runtime-ssd.md).
