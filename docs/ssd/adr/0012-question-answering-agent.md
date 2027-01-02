# ADR 0012: Questions over the corpus are answered by an agent, a ninth service

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-25); decision 5 amended (owner, 2026-12-28) |
| **Date** | 2026-12-25 |
| **Specified in** | [`docs/agent`](../../agent/README.md): [Overview](../../agent/00-agent-overview.md), [Runtime](../../agent/04-agent-runtime-ssd.md), [Memory](../../agent/03-working-memory-ssd.md), [Toolset](../../agent/01-toolset-ssd.md); built by [the plan of increment A5](../../plans/agent-service.md) |

## Context

[Existing] The map lets a person explore a corpus step by step: a domain, a community, a topic, its documents, an entity
and where else it occurs. Nothing answers a question that takes many such steps, and nothing keeps what was found
between them. The proposal's Phase 4 included answer synthesis and a query router; the brief did not, and the
specification kept both out as open question O-6 ([01 §16](../01-target-architecture.md#16-open-questions)).

Constraint K2 ([00 §7](../00-system-architecture-overview.md#7-key-architectural-constraints)) says that no model other
than the question embedder runs at query time. It was written of retrieval: the graph walks tried in the prototype did not
beat the bridge query.

What an agent needs of the graph is built, and serves the map as well: descriptions with sources, a scope with its read
operations, and tool calling in the gateway.

## Decision

1. **Question answering is in scope**, as an agent: a loop in which a chat model calls tools, reads what they return,
   writes notes and answers with its sources.
2. **It is a service of its own, `agent`**: one deployable, `agent-api`, in its own container, with its own schema and
   database role. It is the ninth service.
3. **It has two ways out.** The graph is reached through `navigation`'s operations with the reader's identity, a model
   through `llm-gateway` alone ([ADR 0008](0008-llm-gateway.md)). It writes no data but its own.
4. **K2 holds for retrieval and is lifted for the agent alone.** Inside `search` no model runs but the question
   embedder, and the agent adds no ranking of its own. The agent is a chat model at question time, above retrieval.
5. **A corpus has an agent only when an `agent` profile is bound to it.** A deployment's default set holds one only
   where the operator has named a chat provider (amended 2026-12-28; until then no default set held one). A model is
   offered only when it holds the gate against plain retrieval ([Flows §7.4](../../agent/05-reference-flows.md)): the
   two that the repository names as defaults have held it, `claude-haiku-5-5` with the first version of the
   instruction, the open model with the second ([report](../../reports/agent-service.md)); one that an operator names
   in their place is theirs to measure.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| No agent: the map only | nothing to build or to pay for | a sweep over all domains, or a list of everything tied to one thing, is hours of clicks, and its result is kept nowhere |
| Answer synthesis inside `navigation` | no new service | the read path gains a chat model, long-running work and state of its own; its role writes nothing today |
| One retrieval and one model call, with a router over retrieval paths | cheap, quick, simple | it reads what one search ranks first. It is the baseline the agent has to beat, and stays the better way for a question whose answer sits in a few chunks |
| A hosted agent loop of the model's provider | no loop to write | built around one provider's interface, where the gateway is the only path to a model; corpus text and a turn's state would be kept outside the deployment |

## Rationale

The tools are operations that the page can offer too, so there is one read path to test and to secure, and a person can
repeat any step of an answer. A separate service keeps the read path without state and the agent without access: its
database role reads no text of a corpus, so an instruction injected through a document finds nothing to do.

Binding by profile makes the decision reversible for each corpus, and keeps a corpus whose text may not reach a hosted
model without an agent, as it is without summaries.

A named provider already sends the texts of every new corpus out for its summaries, so the agent as a default opens no
new way out, and a deployment that names none has neither.

## Consequences

- A ninth deployable to run: its schema, role and tokens, its path at the proxy and its route at the gateway.
- Text that a tool returned goes to the route's provider with the question, as a summary's context does. A corpus whose
  text may not leave is created with profiles that leave out `agent`, or has it unbound ([08
  §12](../services/08-llm-gateway-ssd.md#12-open-questions-and-decisions), L-5).
- A question costs many model calls, not one. Budgets of steps, seconds and tokens are part of the profile.
- The session holds a reader's questions, the answers and the agent's notes. They have the corpus's access level, and
  belong to the identity that asked.
- The graph library the loop runs on becomes a dependency of this service alone
  ([Loop](../../agent/07-loop-library.md)).

## Reconsider when

- The gate shows that the agent does not beat plain retrieval on the questions it is meant for: no profile is offered,
  and the baseline path is built in its place.
- One loop runs out of its budget on whole-corpus questions: workers per domain (AG-8).

## Status

Accepted by the owner on 2026-12-25 with the plan of increment A5. It closes O-6. Decision 5 was amended by the owner
on 2026-12-28 with [the plan of evals and demonstrations](../../plans/evals-and-demonstrations.md) (PL-188). The chat model of the route is a
separate decision (AG-9 of [the agent's register](../../agent/00-agent-overview.md)), taken on the
gate's measurements.
