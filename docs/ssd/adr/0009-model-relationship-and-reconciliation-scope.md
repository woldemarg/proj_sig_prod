# ADR 0009: Scope of "Model Relationship and Reconciliation"

| | |
|---|---|
| **Status** | Proposed; **rests on an unresolved interpretation** |
| **Date** | 2026-12-04 |
| **Specified in** | [06](../services/06-description-reconciliation-ssd.md) |

## Context

The brief asks for "a dedicated service or equivalent architectural component for maintaining and reconstructing
relationships between the graph and the system's model-related representations". It adds that the precise
responsibility "must be established through examination of the existing documentation and code", must not be assumed
from the description, and that if the evidence is insufficient "the ambiguity [is to be documented] as an
architectural decision that requires resolution". This record is that decision.

**What was examined.** The prototype's code and documentation (the `lac` repository), the scaling proposal, and the
reference gateway. The phrase "model relationship" occurs in none of them, and none describes a reconciliation
component under any name (the prototype's code and documentation and the gateway's code were searched for both terms;
the proposal, written in Ukrainian, has no equivalent term).

**What exists that could be meant** (details and file references in
[06 §1.1](../services/06-description-reconciliation-ssd.md#11-what-the-evidence-shows)):

- Model outputs stored with the graph: chunk vectors; the latent concept model (concepts, `ACTIVATES`, `RELATED_TO`);
  mentions and what is derived from them.
- One recorded link between a model and its outputs: the mention cache's header with model, labels and threshold.
- No LLM output of any kind, and no description of any node.

**What the proposal intends that could be meant:** text descriptions of concepts and communities (statistical
passports and LLM summaries), a cache of them with a staleness flag, and lineage matching "so that cached LLM
descriptions need not be generated again"; redirect tables for merged concepts and entities.

## The interpretations

| | "Model-related representations" are… | "Maintaining and reconstructing relationships" is… | Evidence for | Evidence against |
|---|---|---|---|---|
| **A** | the latent concept model | growing and regrowing `ACTIVATES` and `RELATED_TO` | it is the only model-to-graph relationship in the existing code | the brief lists knowledge-graph construction as a separate item; these relationships are graph structure |
| **B** | the outputs of any ML model, by model version | tracking which model produced what, and reprocessing after a model change | the brief says "after … model changes"; the mention cache already does this in miniature | this is a rule and a scheduling function without data of its own; hard to call "a dedicated service" |
| **C** | descriptions that models produce about graph nodes | keeping descriptions attached to the right nodes and current as the graph and the communities change | the brief's sub-questions name "LLM processing" and "community results" as possible sources, and "graph updates or model changes" as triggers; the proposal's lineage and staleness design exists for exactly this; nothing else in the architecture owns it | none of the sources uses the brief's wording |
| D | a domain or ontology model (a schema of types) | aligning the graph with a schema | — | no schema exists or is intended; the proposal keeps "a living ontology without a predefined schema" |

## Decision

1. **The dedicated component is the node description service (`description`), reading C.** It owns passports and
   summaries and reconciles them with graph changes, community lineage and profile changes.
2. **Reading A is owned by `graph`** ([ADR 0005](0005-dual-graph-ownership-and-incremental-construction.md)).
3. **Reading B is a cross-cutting rule, owned by every service through profile stamps and by the coordinator through
   campaigns** ([ADR 0011](0011-identifiers-profiles-and-reprocessing.md)).
4. **Reading D is not adopted.**
5. **The interpretation is not treated as settled.** The specification of the component carries both names, and this
   record stays Proposed until the owner confirms the meaning.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| One "model" service for A, B and C together | matches the brief's single item literally | puts half of the dual graph, a reprocessing scheduler and an LLM-dependent cache behind one owner; three failure modes, three scaling profiles, no shared data |
| No dedicated component: descriptions inside `analytics` or `navigation` | one service fewer | `analytics` would gain an LLM dependency and a second pace of change; `navigation` would stop being read-only |
| Wait for the owner's answer before specifying anything | no risk of specifying the wrong thing | blocks the specification of a capability the proposal requires in any case; the answer changes naming and traceability, not the need |

## Rationale

Under each reading the work is real and has an owner in this architecture, so no interpretation leaves a gap. Reading
C is the only one that yields a component with its own data, its own external dependency and a duty no other
component can perform: it alone consumes both the graph's changes and the communities' lineage. It is also the reading
under which the brief's own sub-questions ("derived from graph structure, LLM processing, community results, or
another source"; "what needs to be reconstructed after graph updates or model changes") all have direct answers.

## Consequences

- If the owner confirms reading C: the record becomes Accepted and nothing else changes.
- If the owner intends A or B: that responsibility is already specified where it belongs; the description service
  keeps its function under its second name, and the traceability matrix is updated. No specification is invalidated.
- If the owner intends something else: a new record supersedes this one. The affected scope is Stage 7 of the
  roadmap; Stages 0 to 6 do not depend on the answer.

## What must be decided, and by whom

The owner of the brief: **which of A, B, C (or what else) the "Model Relationship and Reconciliation" component was
meant to be.** One sentence is enough.

## Status

Proposed. Not to be marked Accepted on the strength of this analysis alone.
