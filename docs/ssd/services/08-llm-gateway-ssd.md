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
    NAV["navigation-api"] -->|"embeddings (query)"| GW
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
| Several backend types (two hosted providers, a proxy library, a local server) | **reduced** to one type at first: an OpenAI-compatible HTTP endpoint, which model servers and proxies commonly expose |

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

### 3.1 Route configuration

| Field | Meaning |
|---|---|
| `capability` | `chat` or `embeddings` |
| `backend` | name of a configured backend (`type`, `base_url`, name of the environment variable holding its key) |
| `model` | the provider's model identifier |
| `timeouts` | connect, read, write, pool |
| `max_concurrency` | requests in flight; beyond it the gateway answers `429` |
| `fallback` | chat only: further (`backend`, `model`) pairs |
| `dimensions`, `normalize`, `query_prefix`, `passage_prefix`, `max_input_tokens`, `max_batch` | embeddings only |
| `callers` | services allowed to use the route |

`query_prefix` and `passage_prefix` exist because several embedding models expect different instructions for
questions and for passages. Keeping them in the route means `ingestion` and `navigation` cannot disagree.

The routes file is JSON with three keys: `backends` (a name, then `type`, `base_url` and `key_variable`, the
environment variable that holds the provider key), `callers` (a service id, then the environment variable that holds
its service token) and `routes` (a route key, then the fields above). A route names a backend of the file, and every
variable the file names is set, or the gateway does not start.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Stateless; replicas behind the internal load balancer. Throughput is bounded by the model servers, not by the gateway. |
| Availability | Chat: degraded by fallback where configured. Embeddings: no substitute; callers queue and retry. |
| Reliability | No request is retried by the gateway, so a caller's deadline is honoured exactly and no request is duplicated behind its back. |
| Performance | No target is set here. The proposal's Phase 4 gate for interactive summaries (time to first token under 0.5 seconds) includes this hop; it is quoted in the [roadmap](../12-implementation-roadmap.md). To measure: added latency of the hop; time to first token; embedding throughput at the batch sizes ingestion uses. |
| Security | Service tokens per caller; provider keys only in the gateway's environment; outbound access restricted to configured endpoints; request and response bodies are never logged; limits on body size, batch size and `max_tokens`. |
| Observability | Metrics by route, caller and outcome: requests, latency, time to first token, tokens in and out, upstream errors by backend, in-flight requests, rejected requests. Logs: one line per request with route, caller, provider, model, status, duration, usage, correlation id. |
| Maintainability | A backend is one adapter with three operations (chat, chat stream, embed). A route is configuration. |

---

## 5. Data model and persistence

None. The gateway stores nothing. Its configuration (routes, backends, caller permissions) is a file mounted at
start-up; secrets come from the environment. A configuration change is a restart.

---

## 6. Interfaces and contracts

Machine-readable: [`llm-gateway.openapi.yaml`](../contracts/llm-gateway.openapi.yaml).

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/chat/completions` | `model` (route key), `messages[]` `{role, content}`, `temperature?`, `max_tokens?`, `stream?` | `id`, `created`, `model` (provider model), `route`, `provider`, `choices[]` `{index, message, finish_reason}`, `usage` |
| `POST /v1/embeddings` | `model` (route key), `input` (string or array of strings), `input_type` (`query` or `passage`) | `data[]` `{index, embedding}`, `model`, `route`, `provider`, `dimensions`, `usage` |
| `GET /v1/routes` | — | `routes[]` `{route, capability, provider, model, dimensions?, normalize?, query_prefix?, passage_prefix?, max_input_tokens?, max_batch?}` |
| `GET /health` | — | process is alive |
| `GET /ready` | — | configuration valid and every backend of a route reachable at start-up |
| `GET /metrics` | — | Prometheus text format |

Headers: `Authorization: Bearer <service token>`, `X-Caller: <service id>`, `traceparent`, optional
`X-Correlation-Id` ([10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)).

`usage`: `prompt_tokens`, `completion_tokens` (chat only), `total_tokens`, and `cached_prompt_tokens` when the provider
reports it.

Streaming (`stream: true`): `text/event-stream`; each event is a chunk in the OpenAI streaming shape; the last chunk
before `[DONE]` carries `usage`. A failure after the first chunk is sent as an `error` event with the common error
object, and the stream ends.

**Error mapping**

| Situation | Status | `code` | `retryable` |
|---|---|---|---|
| malformed request; empty `messages`; wrong capability for the route; an input longer than `max_input_tokens` (the item's index is in `details`) | 400 | `invalid_request` | false |
| missing or wrong token; caller not allowed on the route | 401 / 403 | `unauthenticated` / `forbidden` | false |
| unknown route | 404 | `not_found` | false |
| body or batch above the limit | 413 | `payload_too_large` | false |
| the model returned no content, or refused | 422 | `content_rejected` | false |
| route at `max_concurrency`; provider answered 429 | 429 | `rate_limited` | true, with `Retry-After` |
| provider rejected the request as invalid (4xx other than 408 and 429) | 400 (the provider's status in `details`) | `invalid_request` | false |
| provider error, connection failure, or provider authentication failure | 502 | `upstream_error` | true (false for authentication) |
| provider timeout | 504 | `upstream_timeout` | true |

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
   false.
2. **No retries.** One attempt per backend in the route's list.
3. **Fallback** applies to chat routes only, only on `upstream_error`, `upstream_timeout` or an empty completion, and
   only before any byte of a stream has been sent. The response's `provider` and `model` name the backend that
   answered.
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
| Configuration | `IG_GATEWAY_CONFIG` (path of the routes file), `IG_GATEWAY_MAX_BODY_BYTES` (a body above it, or one without a length, is refused before it is read), `IG_GATEWAY_LOG_LEVEL` |
| Secrets | the provider keys and the callers' service tokens, in the environment variables the routes file names |
| Network | inbound from the four callers only; outbound to the configured model endpoints only |
| External dependencies | the model endpoints |
| Health | `/health` (liveness), `/ready` (start-up validation passed) |

Model servers. [Intended] The proposal recommends a self-hosted inference server with continuous batching for the
chat model and warns against a single-user runtime for production (§5). Which servers and models are deployed is an
operational decision outside this contract; the gateway requires only an OpenAI-compatible endpoint.

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | route resolution; error mapping, one case per row of the table in section 6; prefix and normalisation of embeddings; fallback rules |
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
| L-2 | Which chat model and which embedding model are deployed, and on which servers. | Open; operational, with O-2 of [01 §16](../01-target-architecture.md#16-open-questions) for the embedding model |
| L-3 | A reference-vector probe to detect a changed embedding model. | Proposed for the first hosted deployment; unnecessary for a self-hosted model with pinned weights |
| L-4 | Service tokens as static secrets, or short-lived tokens from the identity provider. | Open; follows O-5 |
| L-5 | Hosted providers at all: may corpus text leave the deployment? | Open; a data-protection decision of the owner. The design works either way; the proposal assumes on-premises models. |
| L-6 | Priority between interactive and batch requests on one model server. | Open; decided after measuring pre-warm under interactive load |
