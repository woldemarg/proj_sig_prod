# ADR 0008: LLM gateway

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [08](../services/08-llm-gateway-ssd.md), [`llm-gateway.openapi.yaml`](../contracts/llm-gateway.openapi.yaml) |

## Context

The brief lists an LLM gateway and names the gateway of the ADS project as a reference to study: reuse what fits,
do not copy what is specific to that project.

[Existing] The prototype calls no LLM. Its embedding model and its span-extraction model are loaded in-process.

[Existing, ADS] The ADS gateway is a small stateless HTTP service: an OpenAI-shaped chat endpoint whose `model` field
is a route key; a normalised usage block; several backend types; an ordered fallback; no retries in the gateway (the
caller owns deadline, retries and circuit breaker); start-up validation; structured logs and HTTP metrics. It has no
embeddings endpoint, no streaming, no caller authentication, no correlation identifiers and no token metrics, and an
unknown route silently falls back to a default route.

[Intended] The proposal needs an on-premises chat model for summaries (pre-generated and on demand, streamed) and an
embedding model for chunks and for questions (§5).

Three models are involved: embeddings, chat, span extraction. The question is which of them go behind a gateway.

## Decision

1. **One gateway serves chat completion and embeddings** behind route keys. Callers never name a provider model.
2. **It is written for this system on the ADS pattern.** Kept: route keys in an OpenAI-shaped request, normalised
   usage, statelessness, start-up validation, split timeouts, the empty-output rule, and the division of labour in
   which the gateway makes one attempt and the caller owns the deadline and the retries.
3. **Added**: embeddings; streaming; caller authentication with per-route permission; correlation and trace headers;
   token metrics; a route listing that tells callers which model a route resolves to.
4. **Changed**: an unknown route is an error; a provider's rate limit is passed on as a rate limit.
5. **Embedding routes have no fallback.**
6. **Span extraction is not behind the gateway.** It stays in-process in the `entity-extractor` worker.
7. **One backend type at first**: an OpenAI-compatible HTTP endpoint.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| No gateway: each service calls its model server directly | one component fewer; model servers already speak a common protocol | four callers each carry endpoint, credentials, timeouts and error handling; nothing pins the embedding model shared by ingestion and query; no single place for usage and limits |
| Deploy the ADS gateway as it is | no new code | no embeddings, streaming or authentication; route names and release cycle belong to another project; the silent default route is unsafe here |
| An off-the-shelf proxy as the gateway | routing, keys, streaming and embeddings exist | a larger dependency with its own state and configuration model for a small need; the error model, the route listing and the no-fallback rule for embeddings would still need a layer. It remains a valid *backend* behind this gateway. |
| Everything behind the gateway, including span extraction | one model access point | extraction is a bulk GPU job over millions of texts with local weights; an HTTP hop adds serialisation and a second GPU scheduler for no benefit; its output is spans, not text |
| Embeddings in-process in ingestion (as in the prototype) | fastest bulk path | the query path needs the same model in `navigation`; two copies of a model in two services is exactly the drift the profile check exists to prevent |

## Rationale

The gateway earns its place through embeddings as much as through chat: it is the one component that can guarantee
a question is embedded like the corpus. For chat it gives the description service what ADS's callers get: one place
for provider differences, and a clear rule about who retries.

Following ADS's pattern keeps two systems of the same organisation recognisably alike in operation, while not sharing
code keeps their route sets and releases independent.

## Consequences

- Bulk embedding pays an HTTP hop. Its cost is measured in Stage 1; a binary vector encoding is the remedy held in
  reserve.
- The gateway is on the path of every ingestion job and every dense search. It must be replicated where availability
  matters; search degrades to lexical ranking without it.
- Changing the model behind an embedding route is a data migration, not a configuration change, and the start-up
  profile check enforces that.
- The first version needs only the embeddings endpoint; chat and streaming arrive with the description service.

## Reconsider when

- Several providers with budgets, keys per team and usage billing are required: put a full proxy behind or in place
  of the gateway, keeping the contract.
- Bulk embedding through the gateway is measured to be the ingestion bottleneck and the encoding remedy is not
  enough: allow ingestion a direct, profile-checked path to the embedding server.

## Status

Accepted by the owner on 2026-12-04. Whether hosted providers may receive corpus text is a separate decision
([08 §12](../services/08-llm-gateway-ssd.md#12-open-questions-and-decisions), L-5).

Condition (owner, 2026-12-07; PL-62): summaries come from Claude Haiku through the Anthropic API. Decision 7's one
backend type is therefore joined by a second, `anthropic`, for chat, and L-5 is decided for chat: summary contexts,
chunk text included, go to that hosted provider, and a corpus whose text may not leave binds no `summary` profile.
Embeddings stay on the OpenAI-compatible type.
