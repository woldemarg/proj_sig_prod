# 08. LLM Gateway Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `llm-gateway` |
| **Deployables** | `llm-gateway` (stateless) |
| **Schema** | none |
| **Contract** | [`llm-gateway.openapi.yaml`](../contracts/llm-gateway.openapi.yaml) |
| **Decision record** | [ADR 0008](../adr/0008-llm-gateway.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).
"ADS" is the reference project named in the brief; its gateway was read at the source level
([00 §2](../00-system-architecture-overview.md#2-source-material)).

---

## 1. Purpose and scope

**Why it exists.** One service needs a text-generation model (`description`) and two need an embedding model
(`ingestion`, `navigation`). Without one access
point each would carry provider URLs, credentials, timeouts and error handling of its own, and nothing would guarantee
that a question is embedded with the model the corpus was embedded with.

**Responsible for**

- One HTTP interface for chat completion and for embeddings, independent of the provider behind it.
- **Routes**: stable names (`summary`, `embedding`) that callers use instead of model names; the mapping from a route
  to a provider and a model is deployment configuration.
- Telling callers which model a route currently resolves to, so that they can check it against a profile.
- Provider credentials, timeouts, error normalisation, token usage accounting.

**Not responsible for**

- Prompts, output validation, retries or deadlines. Those belong to the caller.
- Entity extraction. The span-extraction model runs inside `entity-extractor`
  ([03 §9](03-entity-ssd.md#9-deployment-and-configuration)): it is a bulk GPU job over local weights, not a request
  to a model service.
- Hosting models. Model servers are separate deployments that the gateway calls.
- Caching responses, storing conversations, or any state.

**Existing state.** [Existing] The prototype calls no LLM and loads its embedding model in-process (lac:
`v2_orchestrator/ingest.py`; `evalkit/embedder.py`). There is nothing to migrate; the service is new.

---

## 2. Context and architectural position

```mermaid
flowchart LR
    ING["ingestion-worker"] -->|"embeddings (passage)"| GW["llm-gateway"]
    NAV["navigation-api"] -->|"embeddings (query, passage)"| GW
    DW["description-worker"] -->|"chat"| GW
    DA["description-api"] -->|"chat, streamed"| GW
    GW -->|"OpenAI-compatible HTTP"| E1["embedding model server"]
    GW -->|"OpenAI-compatible HTTP"| E2["chat model server"]
    GW -.->|"optional"| E3["hosted provider"]
```

The gateway is the only component with outbound access to model endpoints. It has no database and no dependency on
any other service.

### 2.1 What is taken from the ADS gateway, and what is not

| ADS behaviour (ADS: `llm/server.py` and its backends) | Here |
|---|---|
| OpenAI-shaped `POST /v1/chat/completions`; the `model` field carries a route key, not a model name | **kept** |
| Response extended with `provider`, `route` and a normalised `usage` | **kept** |
| Stateless single process; configuration validated at start-up | **kept** |
| The gateway does not retry; the caller owns the deadline, the retries and the circuit breaker | **kept** |
| Separate connect, read, write and pool timeouts | **kept** |
| An empty completion is an error, not a result | **kept** |
| Structured output by validation and repair on the caller's side | **kept** (in `description`) |
| JSON logs in a common schema; Prometheus metrics; hardened container (read-only file system, no capabilities) | **kept** |
| Unknown route falls back to a default route | **changed**: `404`. A silent fallback would send a request to the wrong model. |
| Upstream `429` is returned as `502` | **changed**: `429` with `Retry-After`, so that callers can back off properly |
| No caller authentication, no correlation id | **added** |
| No embeddings endpoint | **added** |
| No streaming | **added** (for on-demand summaries) |
| HTTP metrics only | **added**: token usage per route and caller |
| Route names of an agent pipeline; per-request model override from an allow-list; cost field | **not carried over**: specific to ADS |
| Several backend types (two hosted providers, a proxy library, a local server) | **reduced** to three types: an OpenAI-compatible HTTP endpoint, which model servers and proxies commonly expose, the Anthropic Messages API for chat (PL-62), and Vertex AI's publisher models for embeddings (PL-109) |
| A provider configured by a block of environment variables, documented in a committed sample file | **kept** (section 9; PL-62) |

The gateway is written for this system following those patterns. It does not import or deploy ADS code: the two
projects have different route sets and release cycles ([ADR 0008](../adr/0008-llm-gateway.md)).

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| GW-1 | `POST /v1/chat/completions`: route key, messages, sampling parameters; returns the completion with usage. | Existing in ADS / Proposed here |
| GW-2 | Streaming of chat completions as server-sent events. | Proposed (needed by [06](06-description-reconciliation-ssd.md) DE-6) |
| GW-3 | `POST /v1/embeddings`: route key, one or many inputs, input type `query` or `passage`. | Proposed |
| GW-4 | `GET /v1/routes`: for each route its capability, provider, model identifier and, for embeddings, dimensions and normalisation. | Proposed (ADS has `GET /v1/model`) |
| GW-5 | Reject a request for an unknown route, or for a route of the other capability. | Proposed |
| GW-6 | Authenticate callers and restrict each caller to its routes. | Proposed |
| GW-7 | Normalise provider failures into the common error model. | Proposed |
| GW-8 | An ordered fallback list per chat route, tried when the first backend fails before any output was produced. | Existing in ADS / Proposed here |
| GW-9 | **No fallback for embedding routes.** A vector from another model is not a degraded answer, it is a wrong one. | Proposed |
| GW-10 | Report token usage in every response and as metrics. | Existing in ADS (response) / Proposed (metrics) |
| GW-11 | Limit concurrent requests per route. | Proposed |
| GW-12 | Propagate trace context and correlation id to logs and, where the provider accepts them, upstream. | Proposed |
| GW-13 | Tool calling in a chat completion: the caller's tools, the model's calls, their results, and the model's turn returned for replay unchanged. | Proposed (needed by the [agent](../../agent/04-agent-runtime-ssd.md)) |

### 3.1 Route configuration

| Field | Meaning |
|---|---|
| `capability` | `chat` or `embeddings`. [Proposed] A route is a chat route or an embeddings route, tagged by this field; a field of the other kind is refused at start-up (PL-62) |
| `backend` | name of a configured backend (`type`, `base_url`, name of the environment variable holding its key) |
| `model` | the provider's model identifier |
| `timeouts` | connect, read, write, pool |
| `max_concurrency` | requests in flight; beyond it the gateway answers `429` |
| `fallback` | chat only: further (`backend`, `model`) pairs; not tried for a request with tools (section 7, rule 3) |
| `max_tokens` | chat only. [Proposed] The most a request may ask for; a request above it is `invalid_request`, so a caller cannot run up the provider's bill (section 4; PL-86) |
| `context_tokens` | chat only. [Proposed, PL-160] The window of the route's model, in tokens, which `GET /v1/routes` lists beside `max_tokens`: an agent plans by both how much it may send and ask for. Of a route with a `fallback` it is the smallest window of its models, since any of them may answer a request without tools. The gateway checks neither a request's size nor the number itself: it is the deployment's statement about its model. Required of a route that names the caller `agent` |
| `effort`, `thinking` | chat only. [Proposed] The provider's effort level (`low` to `max`) and its thinking mode (`disabled` or `adaptive`; the chat model accepts `disabled` up to effort `high`), sent with every request of the route (PL-62) to an `anthropic` backend; an `openai` one is sent the effort alone, where the mode is `adaptive` (PL-162). Every chat route states both, since its backend or a fallback may be of either type |
| `dimensions`, `normalize`, `query_prefix`, `passage_prefix`, `max_input_tokens`, `max_batch` | embeddings only |
| `callers` | services allowed to use the route: `ingestion`, `navigation`, `description` or, [Proposed, PL-160], `agent` ([13](13-agent-ssd.md)) |

`query_prefix` and `passage_prefix` exist because several embedding models expect different instructions for
questions and for passages. Keeping them in the route means `ingestion` and `navigation` cannot disagree.

The routes file is JSON with three keys: `backends` (a name, then `type`, `base_url` and `key_variable`, the
environment variable that holds the provider key), `callers` (a service id, then the environment variable that holds
its service token) and `routes` (a route key, then the fields above). A route names a backend of the file, and every
variable the file names is set, or the gateway does not start; [Proposed, PL-188] the one an `openai` backend's
`hosts_variable` names (below) may be empty, and has to be there.

[Proposed] Inside the parsed string values of the file, `${NAME}` is replaced by the environment variable `NAME`, so a
deployment sets a backend's address or a route's model from its environment (section 9); a name that is unset
refuses the start. The replacement acts on values after parsing, so a variable cannot change the file's structure
(PL-62). The values that name a variable, `key_variable` and the callers' variables, are not replaced: a key written
where its variable's name belongs would otherwise reach the start-up error that names an unset variable (PL-86).

[Proposed, PL-96, PL-109] The Compose project's routes files are `gateway.json` (the stub's embeddings and chat; the
base file), `gateway.qwen3.json` (the stub's parity route and the stack's Qwen3 route), `gateway.gemini.json` (the same
and the `embedding_gemini` route on Vertex AI), [Proposed, PL-188] each one's two twins, `-anthropic` and `-openrouter`
(the same and that provider's `summary` and [Proposed, PL-165] `agent` routes), and `gateway.gate.json` (the retrieval
gate's corpus). The model override mounts the file of the embedder `IG_EMBEDDER` names, `qwen3` unless it is set
([Proposed, PL-132]), and its twin of the chat provider `IG_CHAT_PROVIDER` names, if it names one, so a deployment never
names an unset variable it does not use ([11
§2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)). A path that is no file refuses the
start with what chooses it: where a host lacks the file that a mistaken name asks for, Docker mounts a folder. Under `gemini` the Qwen3 route stays,
so a corpus bound to it keeps embedding; under `qwen3` there is no Gemini route.

Backend types. [Proposed] `type` is `openai`, an OpenAI-compatible HTTP endpoint, `anthropic`, the Anthropic
Messages API, or `vertex`, Vertex AI's publisher models. A backend type is one adapter (section 4). The `anthropic`
adapter serves chat only, since the provider serves no embeddings, and the `vertex` one embeddings only: a chat route
names an `anthropic` or an `openai` backend and an embeddings route an `openai` or a `vertex` one, and a route's
fallbacks may be of another type than its first (PL-62, PL-162).

[Proposed, PL-188] An `openai` backend may be a router, which passes a model on to one of several hosts. Its
`hosts_variable` names the environment variable that lists those that may serve it, by their names at the router, in
order, with commas between; each name is trimmed and the empty ones are dropped. With a name left, a chat request
carries `provider: {"order": [...], "allow_fallbacks": false}`, so none of the router's other hosts serves it (the
account's own endpoints there, if it has any, stay the router's to use); with none, a value of blanks included, or on
a server that is no router, nothing is sent. A fallback carries the hosts of its own backend. The variable's name is
not expanded, as `key_variable`'s is not, and on a backend of another type the field is refused, since a pin that is
read and not sent would mislead. Hosts of one model differ in speed, in window and in how they call tools, and each is
another party that reads the texts.

[Proposed, PL-109] The `vertex` adapter serves embeddings only. Its `base_url` is the region's publisher-models
address with the project in it (`https://<region>-aiplatform.googleapis.com/v1/projects/<project>/locations/<region>/publishers/google/models`,
from `${NAME}` values), and a request is one `POST {base_url}/{model}:predict` for the whole batch. Its `key_variable`
names the path of a Google credentials file, read at start-up: an authorized user's, as
`gcloud auth application-default login` writes it, or a service account's key; any other type, such as an external
account's, which names a program or an address to fetch from, refuses the start. The adapter fetches an OAuth access
token with it at the first request and again when the token expires, one fetch at a time; a token server that refuses
the credentials is `upstream_error`, not retryable, and one that cannot be reached is `dependency_unavailable`. The
request's input type is sent as the model's task type (`query` as `RETRIEVAL_QUERY`, `passage` as
`RETRIEVAL_DOCUMENT`; a probe is a passage), the route's `dimensions` as the output dimensionality, and
`autoTruncate: false`, so a text above the model's input limit is refused rather than cut. The provider's vector cut
to fewer dimensions is not of unit length, so such a route sets `normalize`. The answer names no model; its usage is
the sum of the token counts of its predictions.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Stateless; replicas behind the internal load balancer. Throughput is bounded by the model servers, not by the gateway. |
| Availability | Chat: degraded by fallback where configured. Embeddings: no substitute; callers queue and retry. |
| Reliability | No request is retried by the gateway, so a caller's deadline is honoured exactly and no request is duplicated behind its back. |
| Performance | No target is set here. The proposal's Phase 4 gate for interactive summaries (time to first token under 0.5 seconds) includes this hop; it is quoted in the [roadmap](../12-implementation-roadmap.md). To measure: added latency of the hop; time to first token; embedding throughput at the batch sizes ingestion uses. |
| Security | Service tokens per caller; provider keys only in the gateway's environment; outbound access restricted to configured endpoints; request and response bodies are never logged ([Proposed, PL-180] but for what section 6 lets through of a provider's refusal); limits on body size, batch size and `max_tokens`. |
| Observability | Metrics by route, caller and outcome: requests, latency, time to first token, tokens in and out, upstream errors by backend, in-flight requests, rejected requests. Logs: one line per request with route, caller, provider, model, status, duration, usage, correlation id. [Proposed, PL-180] A warning for each request that an `anthropic` backend refused, with the provider's reason (section 6). |
| Maintainability | A backend type is one adapter with the operations its type supports (chat, chat stream, embed; the `anthropic` type has no embed, the `vertex` type only embed). A route is configuration. |

---

## 5. Data model and persistence

None. The gateway stores nothing. Its configuration (routes, backends, caller permissions) is a file mounted at
start-up; secrets come from the environment. A configuration change is a restart. [Proposed] The file's string values
may name environment variables (`${NAME}`, section 3.1), so the provider block of section 9 sets a chat backend's
address and model without an edit of the file (PL-62).

---

## 6. Interfaces and contracts

Machine-readable: [`llm-gateway.openapi.yaml`](../contracts/llm-gateway.openapi.yaml). [Proposed] The document the
service generates keeps the `422` the contract declares for chat, so the two still compare equal (PL-62).

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/chat/completions` | `model` (route key), `messages[]` `{role, content}`, `temperature?`, `max_tokens?`, `stream?`; [Proposed, PL-161] `tools[]?`, `tool_choice?`, and in the messages `tool_calls[]?`, `replay?` of an `assistant` and `tool_call_id`, `is_error?` of a `tool` | `id`, `created`, `model` (provider model), `route`, `provider`, `choices[]` `{index, message, finish_reason}`, `usage`; `message` holds `tool_calls[]?`, `replay?` and [Proposed, PL-166] `reasoning?` |
| `POST /v1/embeddings` | `model` (route key), `input` (string or array of strings), `input_type` (`query` or `passage`) | `data[]` `{index, embedding}`, `model`, `route`, `provider`, `dimensions`, `usage` |
| `GET /v1/routes` | — | `routes[]` `{route, capability, provider, model, max_tokens?, context_tokens?, dimensions?, normalize?, query_prefix?, passage_prefix?, max_input_tokens?, max_batch?}` |
| `GET /health` | — | process is alive |
| `GET /ready` | — | configuration valid and every embeddings route's probe passing: [Proposed, PL-96] a route that failed it, or whose backend a request could not reach, is probed again until it passes; [Proposed] a chat route has no probe (section 7, rule 1; PL-62) |
| `GET /metrics` | — | Prometheus text format |

Headers: `Authorization: Bearer <service token>`, `X-Caller: <service id>`, `traceparent`, optional
`X-Correlation-Id` ([10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)).

`usage`: `prompt_tokens`, `completion_tokens` (chat only), `total_tokens`, and `cached_prompt_tokens` when the provider
reports it.

Streaming (`stream: true`): `text/event-stream`; each event is a chunk in the OpenAI streaming shape; the last chunk
before `[DONE]` carries `usage`. A failure after the first chunk is sent as an `error` event with the common error
object, and the stream ends. [Proposed] The gateway's first byte follows the provider's first text, so a failure
before any text is still a plain error and may fall back. A streamed answer cut off by `max_tokens` before any text
is one closing chunk with `finish_reason = length` and the usage, then `[DONE]` (PL-62). A chunk is sent for each text
delta as the provider sends it; the first chunk carries `role`, and only the closing one carries `finish_reason` and
`usage`, so the other chunks omit both fields. A provider's stream that breaks or ends before its message's stop is
`upstream_error`, an error event is mapped by its error type as below, and a refusal is `content_rejected`; after the
first chunk the failure is the `error` event, counted as its backend's upstream error, and no fallback is tried. A
caller that leaves closes the provider's stream. The time to the first chunk, from the
request's start, is counted by route and caller (`ig_gateway_first_token_seconds_total` over
`ig_gateway_first_tokens_total`) (PL-87).

[Proposed, PL-172] A request with `tools` is streamed too. A chunk's `delta` then holds a piece of the turn's `content`
or of its `reasoning`, each as the provider sends it, and the closing chunk holds the whole turn in `message`, the one
the same request without `stream` answers, `tool_calls` and `replay` included. The pieces are for a reader; the caller
keeps the `message`. No part of a call comes before it, so the stream is silent while the model writes its calls. A turn
that shows neither text nor reasoning, and any turn of an `openai` backend, is the closing chunk alone. There is no
fallback, as in the answer that is not streamed; a failure after a piece of reasoning is the `error` event, though no
text had come.

Tools. [Proposed, PL-161] A request may carry `tools`, each a function's name, description and the JSON Schema of its
arguments, with `strict: false` where the provider is not to hold them to it, and `tool_choice`, `auto` or `none`; no
tool can be forced. The model's turn comes back as an `assistant` message with its text in `content`, empty when it only
calls, its `tool_calls`, whose `arguments` are a JSON text, and its `replay`, the provider's own message of the turn,
opaque to the caller; `finish_reason` is then `tool_calls`. The caller sends the turn back unchanged, `replay` with it,
and after it one `tool` message for every call, in any order. The rules, each refused as `invalid_request` before a
provider is asked:

- every call of a turn is answered once, before any other message; the refusal names the call;
- a turn with `tool_calls` goes back with its `replay`, and a history that holds calls, results or a `replay` with its
  `tools`;
- the `system` messages come before the others, since a later one would change what every request of the loop begins
  with, which the provider has cached and which its thinking belongs to.

[Proposed, PL-166] A turn also carries `reasoning`, what the provider shows of the model's thinking in it, for a reader
to see; it is absent where the provider shows none and in the answer to a request without tools. A turn sent back may
hold it, since the caller returns the turn unchanged, and it is not read there: what returns to the model is the
`replay`.

An answer that `max_tokens` cut is `length`, with its text and its `reasoning` and with neither calls nor a `replay`,
since the cut may fall inside a call: the caller does not send it back and asks again with a higher `max_tokens`. A
finished turn may hold neither text nor calls, `stop` with an empty `content` and no `replay`: no refusal, and nothing
to send back; the caller asks on with a message of its own. The gateway does not check a call's arguments: the caller
does, before it runs anything.

Chat on an `anthropic` backend. [Proposed] The adapter translates the contract above (PL-62). It calls the provider's
Messages API through the provider's official SDK, with a client of its own, the SDK's retries off (section 7, rule 2)
and the route's timeouts. What it sends and refuses:

- `system` messages are joined, in their order, into the provider's `system` parameter; the other messages are sent
  as they come.
- A request that ends with an `assistant` message is `invalid_request`, on any backend: the model refuses a prefill.
- `temperature` is not sent, since the model refuses a value other than its default. `max_tokens` is sent; the
  provider has no default, so a request without it is `invalid_request`.
- The route's `effort` and `thinking` are sent. Without tools, thinking blocks are not passed on: only text reaches the
  caller. [Proposed, PL-166] With tools an `adaptive` route asks to have the thinking shown (`display: summarized`): the
  provider otherwise returns it empty, and bills it the same. The turn's `reasoning` is the text of its thinking blocks,
  those that hold any, a blank line between two. [Proposed, PL-183] A request that asks for no reasoning
  (`effort: none`) goes at effort `low` in the route's thinking mode: the newer models refuse a mode that is off, and at
  that level they think where they must.
- [Proposed, PL-161] With tools: each tool as a strict one, so that the provider holds the arguments to its schema,
  unless the caller says otherwise. [Reference] The provider bounds what the strict tools of a request hold together: 24
  optional parameters and 16 that are a union in its models up to version 5.5, a limit without a number in later ones;
  past it the request is `invalid_request`. [Measured, PL-163] A scope of the navigation contract is taken in one strict
  tool of a request and refused in two of four. The provider enforces a part of JSON Schema only; the SDK's own
  reduction closes every object, writes `oneOf` as `anyOf` and moves what is left, a length, a maximum or a pattern,
  into the description beside it, where the model reads it. A schema that the reduction cannot express is
  `invalid_request`, naming the tool. A turn's `replay` is `{role, content}` with the turn's content blocks, thinking
  and its signature included, and is sent in the turn's place; the results of its calls are one `user` message of
  `tool_result` blocks, in the calls' order.
- [Proposed, PL-161] With tools the provider is asked to cache the request at two places: up to its last block, by the
  request's own `cache_control`, since the next request of a loop begins with this one; and up to the system text, by a
  marker on it, since by the provider's reference a change of `tool_choice` drops what is cached of the messages and
  leaves the tools and the system text; PL-163's gate did not see the messages dropped. A prefix below the model's
  smallest cacheable one is not cached, and no error says so.
- [Proposed, PL-161] With tools the provider's answer is read as a stream also when the caller wants it whole, so a long
  turn does not wait on a silent connection until the read timeout. [Proposed, PL-172] One reading serves both: the
  whole answer is the end of the streamed one.

What it maps back:

| Provider's answer | Gateway's answer |
|---|---|
| `stop_reason` `end_turn` or `stop_sequence` | `finish_reason = stop` |
| `stop_reason` `max_tokens`, also when no text came (thinking shares the cap); [Proposed] `model_context_window_exceeded` alike, and, in a request without tools, `pause_turn` or `tool_use` with text, a turn that did not finish (PL-86) | `finish_reason = length` |
| [Proposed, PL-161] in a request with tools, `stop_reason` `tool_use`, or `end_turn` or `stop_sequence` of a turn that holds calls (PL-162) | `finish_reason = tool_calls`, with or without text |
| [Proposed, PL-161] any other `stop_reason`, or none, in a request with tools: the arguments never fitted the schema, or a reason this version does not know | `502 upstream_error`, retryable, with no call: a turn that did not finish runs nothing |
| `stop_reason` `refusal` | before any byte: `422 content_rejected`; after the first: an `error` event with `content_rejected` |
| no text and another stop reason (an empty completion) | the next backend of the route's `fallback`; with none left, `422 content_rejected`. [Proposed, PL-161] In a request with tools, `finish_reason = stop` with an empty `content` |
| usage | the Messages usage under the names above: `prompt_tokens` counts every input token, those read from or written to the provider's cache included; `completion_tokens` counts the output tokens, thinking included; `cached_prompt_tokens` the input read from the cache |

Chat on an `openai` backend. [Proposed, PL-162] The contract is in that API's shape, so a request is one
`POST {base_url}/chat/completions` over the gateway's own HTTP client, field for field:

- the messages in their places, `system` ones too; `max_tokens`; `temperature`, when the request has it; with tools,
  `tools` as they came and `tool_choice`;
- a turn with a `replay` goes back as that object, the server's own message with every field it sent, so a server's own
  field, such as its reasoning, returns to it;
- [Proposed, PL-166] a turn's `reasoning` is the field a server has for it, `reasoning` or `reasoning_content`, where it
  holds text: the API itself names none;
- the route's `effort` as `reasoning_effort`, where its `thinking` is `adaptive`; `xhigh` and `max` go as `high`, since
  the levels above it are not every server's. [Proposed, PL-183] A request with `effort: none` has `none` sent in its
  place. Not every server knows that value. One that refuses it answers `invalid_request`, and the caller may ask again
  without it, as the agent does; one that reads a level it does not know as another may reason more. Either is better
  given a route whose thinking is off, which says nothing of effort. Servers differ in how they are told so, and some
  think unasked;
- not sent: a `reasoning` in a turn sent back, a tool result's `is_error`, whose text says it, and any mark that a tool
  is strict, since which servers enforce a schema differs and the caller checks the arguments;
- beside the key, the headers of the caller's correlation id and trace context (GW-12);
- a stream asks for its usage (`stream_options.include_usage`). A request with tools is not read as a stream: the
  route's read timeout bounds the whole turn, and a caller that asked for a stream gets the closing chunk alone.

A `finish_reason` of `stop` and `length` is passed on; `content_filter`, or a text in the message's own `refusal` field,
is `content_rejected`; and a turn of calls is `tool_calls` also where the server ends it with `stop`, as some do.
[Measured] Some end a turn with `tool_calls` where the cap cut it inside a call: a turn that ends so and took all of
`max_tokens` is `length`.
Everything else follows the table above: any other end of a turn with tools is `upstream_error`, and an answer without
text an empty completion. Failures follow the table below by their status. A server that reports no usage is counted as
zero tokens. Servers differ in how they write a stream: only a line break ends a line of it, `[DONE]` ends it where it
comes, and the chunk of the usage may name neither an id nor choices.

**Error mapping**

| Situation | Status | `code` | `retryable` |
|---|---|---|---|
| malformed request; empty `messages`; wrong capability for the route; an input longer than `max_input_tokens` (the item's index is in `details`) | 400 | `invalid_request` | false |
| missing or wrong token; caller not allowed on the route | 401 / 403 | `unauthenticated` / `forbidden` | false |
| unknown route | 404 | `not_found` | false |
| body or batch above the limit | 413 | `payload_too_large` | false |
| the model returned no content and no fallback is left, or refused before the first byte | 422 | `content_rejected` | false |
| route at `max_concurrency`; provider answered 429 | 429 | `rate_limited` | true, with `Retry-After`; [Proposed] false when the provider says a spend limit is reached (PL-62), its own or, in a 400, one that the account's owner set (PL-180) |
| provider rejected the request as invalid (a 4xx not named below or above; an `anthropic` backend: 400 and 413, but for the 400s about its account: PL-180) | 400 (the provider's status in `details`) | `invalid_request` | false |
| provider error, connection failure, or a provider's 401, 402, 403 or 404: a wrong key or model name (402 and 404 of any backend type: PL-162); [Proposed, PL-180] an `anthropic` backend's 400 for an account without credit | 502 | `upstream_error` | true (false for those four and that 400) |
| provider timeout, its 408 and 504 included | 504 | `upstream_timeout` | true |
| [Proposed, PL-96] an embedding route's backend cannot be reached (no connection) | 503 | `dependency_unavailable` | true |

[Proposed] An `anthropic` backend's failures are mapped by the SDK's exception class and the provider's error type,
not by status alone, since an error inside a stream carries no useful status: a timeout and a 504 are
`upstream_timeout`; a connection failure and any other 5xx, an overload included, are `upstream_error`; 401, 402, 403
and 404 are `upstream_error`, not retryable, since they concern the gateway's configuration, not the caller's request;
400 and 413 are `invalid_request`; 429 is `rate_limited`, not retryable when the provider's error says a spend limit
is reached. On an embeddings route a 403 may also come from a filter before the model server that refuses the texts
of one request and not the key: a caller that embeds many texts reads it so
([02 §7.2](02-ingestion-ssd.md#72-ingestionprocess_document), [07 §8](07-navigation-ssd.md#8-integration-requirements)). A wrong key thus surfaces as a non-retryable `upstream_error` on the first request (PL-62). The SDK does
not check an answer's shape, so an answer that is no message, a body that is no JSON or JSON without a message's
fields, is `upstream_error` too, and the route's fallback may answer (PL-86). [Proposed, PL-96] On an embedding
route a connection failure is `dependency_unavailable`, not `upstream_error`, so that a caller can tell a backend
that is away, which comes back, from a failure that an input may cause again (02 §7.2); a chat route keeps
`upstream_error`, which its fallback reads.

[Proposed, PL-180] Two of the provider's 400s are about the account that the gateway's key belongs to and not about the
request, though their type is `invalid_request_error` as a malformed request's is: one for an account without credit,
which is mapped as the 402 `billing_error` is, and one for a spend limit that the account's owner set, which is mapped
as the provider's own spend limit is. Neither has an error code, so the start of its message tells it: `Your credit
balance is too low`, as the provider answered on 2026-12-26, and [Reference] `You have reached your specified API usage
limits` or `You have reached your specified workspace API usage limits`. Should the provider word one anew, it is
`invalid_request` again.

[Proposed, PL-180] A request that an `anthropic` backend refused (any 4xx, and an error inside a stream) has a warning
in the log beside its line, under the same correlation id: the backend, the provider's status, error type, error code
and request id, and its message where that is about the account, the model or a limit (`billing_error`,
`permission_error`, `not_found_error`, `rate_limit_error` and the two 400s above). The provider's message about the
request itself may quote it, as its reference shows, and one about the key may quote the key. Of these the log has the
position alone that such a message begins with (`messages.3.content.0`), or `withheld`; the request id is what the
provider's support finds the request by.

Versioning: `/v1`; [10 §10](../infrastructure/10-contracts-and-data-models.md#10-versioning-and-compatibility).

---

## 7. Processing logic and state transitions

The gateway holds no state between requests. A request passes these steps:

```mermaid
stateDiagram-v2
    [*] --> authenticated: token and caller valid
    authenticated --> resolved: route exists, capability matches, caller allowed
    resolved --> admitted: below max_concurrency
    resolved --> rejected: at max_concurrency (429)
    admitted --> upstream: call the route's backend
    upstream --> answered: success with content
    upstream --> fallback: failure before any output (chat routes with a fallback)
    fallback --> upstream: next backend
    upstream --> failed: failure, no fallback left
    answered --> [*]
    failed --> [*]
    rejected --> [*]
```

Rules:

1. **Start-up validation.** Every route names an existing backend; every backend's key variable is set; every
   embedding route is probed once and the returned vector length must equal `dimensions`. A failure keeps `/ready`
   false. [Proposed] A chat route has no probe: `/ready` stays the embedding probes, so a refused key or an
   unreachable chat provider never stops ingestion, which waits for `/ready`. An unset key variable, or an unset
   `${NAME}` of the routes file, refuses the start, as for every backend; a wrong key is a non-retryable
   `upstream_error` on the first request (PL-62). [Proposed, PL-96] An embedding route whose probe failed is probed
   again at a bounded pace until it passes, and `/ready` follows, so a gateway that started before its model server
   was up needs no restart. An embedding route whose request cannot reach its backend (`dependency_unavailable`)
   is marked unprobed again and probed at the same pace until it passes; a time-out or a failure the backend answers
   leaves it as it is, and a route that passed is never probed on a timer. `/ready` is therefore the gateway's one statement that every embedding route answers,
   and the callers that wait for it (ingestion, 02 §9) follow it.
2. **No retries.** One attempt per backend in the route's list. [Proposed] An `anthropic` backend's SDK client has its
   own retries off (PL-62).
3. **Fallback** applies to chat routes only, only on `upstream_error`, `upstream_timeout` or an empty completion, and
   only before any byte of a stream has been sent. The response's `provider` and `model` name the backend that
   answered. [Proposed] It is never tried on a refusal; an empty completion with no fallback left is
   `content_rejected`. The gateway's first byte follows the provider's first text, which is what lets a failure
   before any text fall back (PL-62). [Proposed, PL-161] A request with tools has no fallback: a turn that goes back
   belongs to the model that wrote it.
4. **Embeddings.** The prefix for the `input_type` is applied; the batch is sent as one upstream request when it fits
   `max_batch`, otherwise it is rejected (the caller chooses its batch size from `GET /v1/routes`); vectors are
   normalised to unit length when the route says so; the order of `data` follows the order of `input`.
5. **Deadline.** The caller's timeout closes the connection; the gateway cancels the upstream request.

**Division of labour with the caller** (the ADS pattern, kept):

| Concern | Gateway | Caller |
|---|---|---|
| One attempt, with per-phase timeouts | yes | — |
| Overall deadline, retries with back-off and jitter | — | yes |
| Circuit breaker | — | yes |
| Prompt construction; output validation and repair | — | yes |
| Choice of batch size for embeddings | publishes the limit | yes |

---

## 8. Integration requirements

| Caller | Route | Use | When the gateway fails |
|---|---|---|---|
| `ingestion-worker` | `embedding` (`passage`) | chunk vectors, in batches | the job retries with back-off; documents stay `processing` |
| `navigation-api` | `embedding` (`query`) | one vector per search | lexical fallback |
| `description-worker` | `summary` | pre-warming | the node is skipped and reported |
| `description-api` | `summary`, streamed | on-demand summaries | the passport is returned with an error |

Profile check. `ingestion` and `navigation` compare the corpus's `embedding` profile (model identifier, dimensions,
normalisation, prefixes) with `GET /v1/routes` at start-up and refuse to embed on a mismatch (`profile_mismatch`).
Changing the model behind the `embedding` route of a corpus that has data is a `rebuild_corpus` campaign, never a
configuration edit alone ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)).

Several corpora with different embedding models need several embedding routes; the profile names its route.

---

## 9. Deployment and configuration

| Aspect | Value |
|---|---|
| Runtime | CPU container, read-only file system, no capabilities, non-root |
| Replicas | one or more, stateless |
| Configuration | `IG_GATEWAY_CONFIG` (path of the routes file), `IG_GATEWAY_MAX_BODY_BYTES` (a body above it, or one without a length, is refused before it is read), `IG_GATEWAY_LOG_LEVEL`. [Proposed] The chat providers' blocks: `IG_ANTHROPIC_API_KEY`, `IG_ANTHROPIC_MODEL` (default `claude-haiku-5-5`, supplied by the deployment, since an unset name refuses the start), `IG_ANTHROPIC_BASE_URL` (PL-62), and [Proposed, PL-188] `IG_OPENROUTER_API_KEY`, `IG_OPENROUTER_MODEL` (default `google/gemma-4-26b-a4b-it`), `IG_OPENROUTER_BASE_URL`, `IG_OPENROUTER_HOSTS` (empty: the provider picks the host); which one is read is the routes file's choice. Vertex AI's: `IG_VERTEX_PROJECT`, `IG_VERTEX_LOCATION` (default `us-central1`), `IG_VERTEX_CREDENTIALS` (PL-109) |
| Secrets | the provider keys and the callers' service tokens, in the environment variables the routes file names. [Proposed] A chat provider's key is `IG_ANTHROPIC_API_KEY` (PL-62) or `IG_OPENROUTER_API_KEY` (PL-188); Vertex AI's credentials are a file, mounted read-only, whose path is in `IG_VERTEX_CREDENTIALS` (PL-109) |
| Network | inbound from the four callers only; outbound to the configured model endpoints only |
| External dependencies | the model endpoints |
| Health | `/health` (liveness), `/ready` (start-up validation passed, and every embedding route's probe passing: rule 1 of section 7) |

Model servers. [Intended] The proposal recommends a self-hosted inference server with continuous batching for the
chat model and warns against a single-user runtime for production (§5). Which servers and models are deployed is an
operational decision outside this contract; the gateway requires an OpenAI-compatible endpoint, or for chat the
Anthropic Messages API.

Embeddings server. [Proposed, PL-96] For the single-node reference the gateway's package ships an embeddings server
of its own, as it ships the stub: `python -m ig_llm_gateway.embedder`, behind the package's `local` extra, serves the
OpenAI embeddings shape for one model from a local folder. It is the server the `qwen3` growth profile was fitted on
(PL-64), moved into the package unchanged in what decides a vector: the same library and call, float32, the same
maximum length. It reads `IG_EMBEDDER_MODEL_DIR`, `IG_EMBEDDER_DEVICE` and `IG_EMBEDDER_HTTP_HOST` (`0.0.0.0` in a
container), never downloads a model, answers `/health` only once its model is loaded, checks the device's free
memory before it loads and refuses with the numbers below its share of the card
([11 §8](../infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks)), serves one request at a time,
and releases the allocator's cache after a request when no other waits. It runs in the Compose project's `embeddings`
service, on the internal `models` network only, from the files `model-init` laid out
([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)). A newer library build may give
vectors that differ in the last bits; the retrieval gate's live check, a mean cosine of at least 0.999 against the
recorded question vectors, decides whether its vectors are the fitted ones. [Proposed, PL-122] Or the Qwen3 route's
backend is a remote OpenAI-compatible server of the same model (`IG_EMBEDDER_URL`, 11 §2.1), and no `embeddings`
service runs. That server must serve the manifest's revision in float32 with last-token pooling, as this one does;
text-embeddings-inference so started matched this server's vectors at a cosine of at least 0.9999993 on test texts in
three languages. The gateway's probe checks only the vectors' size, so the model and its revision are the server's to
keep. httpx's request log, which names a backend's address, is held at `WARNING`, since such a server may check no
caller.

Chat provider. [Proposed, PL-188] A deployment names one of two (`IG_CHAT_PROVIDER`), or none (owner, 2026-12-28):
`anthropic`, below, or `openrouter`, a router that speaks the OpenAI chat API, whose routes files name an `openai`
backend with `hosts_variable` (section 3.1) and by default a model of open weights. Its routes have the values of the
first, but for one read timeout: a turn with tools is asked of an `openai` backend whole (section 6), and an `agent`
reply of 8,000 tokens took up to 240 s on the measured host, so that route waits 290 s, under the agent's own 300. How
long its summaries take, and the three times set in one order from that, are in
[06 §9](06-description-reconciliation-ssd.md#9-deployment-and-configuration).

[Proposed] The `summary` route of `anthropic` calls Claude Haiku through the Anthropic API (owner,
2026-12-07; L-2 and L-5 in section 12; PL-62). The provider is configured as the reference project configures one: a
block of environment variables, `IG_ANTHROPIC_API_KEY`, `IG_ANTHROPIC_MODEL` and `IG_ANTHROPIC_BASE_URL`, which the
routes file names as `${NAME}` (section 3.1). A committed `env.sample` documents every variable the deployment reads;
the real values live in an environment file that is never committed. The route starts at effort `low` with thinking
`disabled`: the output was a title and a few sentences then, and the proposal's target is a first token within half a
second. Stage 8 measured both settings of `thinking` on the reference corpus, the adaptive one under a larger cap, as
two routes of the live runs' routes file, `summary` and `summary_adaptive` (PL-93,
[report](../../reports/stage8-summaries.md)). Adaptive thinking thought on six of ten requests, and then wrote 1.5 to
2.4 times the output tokens, and its first text came up to 2.3 times later, for summaries of the same shape. M-demo's
gate repeated the comparison on five nodes: adaptive thinking thought on three, wrote 489 output tokens on average
against 224, and its first text came after a median of 2.86 s against 1.04 s (the times in the gate's
[report](../../reports/mdemo-upload-to-map.md); the tokens and the count of nodes that thought, from the samples outside
the repository, in M-run's [plan](../../plans/mrun-clone-to-map.md)); the texts had the same shape and the same faults,
which come from the prompt and its context. [Proposed, PL-102] So `thinking` stays `disabled`, the question the owner
left open at that gate is closed, and one chat route remains: `summary_adaptive` left with the live runs' routes files.
[Proposed, PL-165] **The route `agent`** is the agent's alone. It names the model `IG_AGENT_MODEL`,
that of the provider's `summary` unless set, and states the window `IG_AGENT_CONTEXT_TOKENS`, 200,000 unless set. Its
thinking is
`adaptive` at effort `medium`, since the work is a choice of calls and not a rewriting; its `max_tokens` is 16,384,
twice what the largest agent profile asks for, so that a reply the cap cut can be asked for again with a higher one;
four requests at once are as many as the turns a process of the agent runs. A deployment of the real models without a
chat provider has no such route; in the Compose project's base file it names the stub's model `agent`.

In the Compose project's base file the `summary` route names the stub, which answers the Messages shape, so tests call
no model. [Proposed, PL-138] Its text is a valid answer under the prompt's versions 2 and 3, in English: a profile of
version 3 whose `language` is of another script fails its check on the stub, which is the check working. [Proposed,
PL-161] Its model `agent` runs a script of tool calls over the tools it is sent: one call, two calls in one turn, then
text that cites the first chunk its results name, each told by the request alone. [Proposed, PL-162] It gives the same
answers in the OpenAI chat shape, at that API's own path.

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | route resolution; error mapping, one case per row of the table in section 6; prefix and normalisation of embeddings; fallback rules; with tools, every stop reason of the provider's SDK, each refused history, and a recorded exchange with the provider, replayed |
| Contract | the service against `llm-gateway.openapi.yaml`; each caller's client against a stub generated from the same file |
| Integration | against a stub provider that can delay, fail, return 429, return an empty completion, and break a stream midway |
| Security | a request without a token, with another service's token, and for a route the caller is not allowed, are each refused; no body appears in logs |
| End-to-end | an embedding batch from ingestion and a streamed summary from `description-api` against real model servers in the staging environment |

Acceptance criteria:

1. An unknown route returns `404` and never reaches a provider.
2. A provider `429` reaches the caller as `429` with `Retry-After`.
3. An embedding route with a wrong `dimensions` value keeps the service not ready.
4. With the first chat backend failing, the fallback answers and the response names it; with an embedding backend
   failing, the response is an error.
5. Token usage of every successful request appears in the response and in the metrics.
6. The gateway makes exactly one upstream attempt per backend per request.
7. [Proposed, PL-161] In a loop of tool calls every turn of the model reaches the provider again with the content it
   had, and each request after the first begins with the one before it. Read on 2026-12-25 with the stack's configured
   model: 254 of 254 turns, and 64 of 64 later requests answered from the cache
   ([report](../../reports/scope-and-tool-calling.md), PL-163).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable patterns | the ADS gateway's structure: route table, backend adapters, normalised usage, start-up validation, split timeouts, the empty-output rule, the logging and metrics set-up, the container hardening |
| Not reusable | the ADS code itself (different routes, no embeddings, no streaming, no authentication) |
| Simplest first version | embeddings only, one backend. It is all that Stages 1–4 of the roadmap need; chat and streaming arrive with the description service. |
| Extensibility | a new provider type is a new adapter; a new use is a new route; a new capability (for example reranking) is a new endpoint with its own route capability |
| Risk | bulk embedding over HTTP and JSON costs serialisation time against the prototype's in-process calls; to be measured in Stage 1. A binary encoding of vectors is the known remedy and can be added without breaking the contract. |
| Risk | interactive and batch chat requests share one model server; a large pre-warm can slow on-demand summaries. The pre-warm concurrency setting of `description` is the first control; separate routes with separate limits are the second. |
| Risk | a hosted embedding model can be changed or withdrawn by its provider, which silently invalidates a corpus. The start-up probe checks dimensions only; a fixed probe sentence with a stored reference vector would detect a changed model (section 12, L-3). |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| L-1 | One gateway for chat and embeddings, written for this system on the ADS pattern; entity extraction stays in-process. | Accepted (2026-12-04): [ADR 0008](../adr/0008-llm-gateway.md) |
| L-2 | Which chat model and which embedding model are deployed, and on which servers. | Chat decided by the owner on 2026-12-07 (PL-62): Claude Haiku through the Anthropic API for the `summary` route (section 9), with `thinking` disabled (PL-102). [Proposed, PL-188] On 2026-12-28 a second provider beside it, for a model of open weights behind a router; the deployment names which, and none is the default. [Proposed, PL-97] The embedding model of a new corpus of the single-node deployment is Qwen3-Embedding-0.6B, served by the package's embeddings server inside the Compose project or [Proposed, PL-122] by a remote server of the same model (section 9), [Proposed, PL-132] the recommended placement, unless `IG_EMBEDDER` names `gemini`, gemini-embedding-001 on Vertex AI (PL-109); which model a scaled deployment serves stays open, with O-2 of [01 §16](../01-target-architecture.md#16-open-questions) |
| L-3 | A reference-vector probe to detect a changed embedding model. | Proposed for the first hosted deployment; unnecessary for a self-hosted model with pinned weights |
| L-4 | Service tokens as static secrets, or short-lived tokens from the identity provider. | Open; follows O-5 |
| L-5 | Hosted providers at all: may corpus text leave the deployment? | Decided for chat by the owner on 2026-12-07 (PL-62): chunk text in summary contexts goes to a hosted provider. A corpus whose text may not leave binds no `summary` profile and keeps its passports. [Proposed, PL-165] Nor does it bind an `agent` one: a turn sends the provider the question and every passage it reads. For embeddings and entity extraction the proposal assumes on-premises models. [Proposed, PL-132] Decided for them by the owner on 2026-12-20: the recommended placement sends the passages, the questions and the extraction's texts to the operator's own servers of the two open models (PL-122), in the stack they stay local, and only `gemini` (PL-109) sends texts to a third party's embeddings. |
| L-6 | Priority between interactive and batch requests on one model server. | Open; decided after measuring pre-warm under interactive load |
