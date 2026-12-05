# ADR 0004: Entity service boundary

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [03](../services/03-entity-ssd.md), [04 §7.3](../services/04-graph-ssd.md#73-structural-build), [01 §3.1](../01-target-architecture.md#31-where-the-two-interpretation-versus-persistence-lines-run) |

## Context

The brief asks whether entity extraction and entity resolution are one service or two, and where the line between
interpreting text and persisting the graph runs.

[Existing] In the prototype the three steps are functions in one process: extraction with a cache keyed by text
(lac: `v4_entity_bridges/mentions.py`, `extract`, `refresh`), "resolution" as exact matching of a normalised surface
form (`canon`), and graph building from the full list of forms on every run (lac: `v4_entity_bridges/graph.py`,
`EntityGraph.build`). Entities have no identity beyond their position in that build.

[Intended] The proposal adds alias resolution by blocking, a name layer maintained incrementally in both directions,
and degree caps that move with the corpus (§3, §4).

The steps differ operationally: extraction is a stateless GPU function of a text; resolution is stateful, serial per
corpus and CPU-bound; graph building is set arithmetic over incidence.

## Decision

1. **Extraction and resolution are one service, `entity`, with two worker roles** that scale and deploy separately.
2. **The service owns entity identity**: the registry, the surface forms, redirects.
3. **The service does not own the graph.** It publishes an ordered feed of link changes (add, remove, merge); the
   `graph` service applies it and owns incidence, degrees, statuses and co-mention.
4. **The name projection belongs to `entity`**, because it is an interpretation of text against the dictionary of
   forms, and because its incremental form needs the registry.
5. **Resolution may not read the graph.** Signals it needs about an entity's neighbourhood come from its own mention
   store.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Two services: extraction, resolution | cleanest scaling story | the extractor would own only a cache that exactly one consumer reads; the roles already scale separately; a service boundary adds a contract with no second consumer |
| Three services: extraction, resolution, entity graph | mirrors the three steps | the entity graph is one of the two layers of the dual graph, which has a single consistency boundary ([ADR 0005](0005-dual-graph-ownership-and-incremental-construction.md)) |
| One service for entities and their graph | no change feed needed | puts a GPU job, a registry and half of the dual graph behind one owner; the two graph layers would be published by different services and could not share an epoch |
| Resolution reads graph neighbourhoods for merge decisions | the proposal's "neighbourhood overlap" as stated | closes a dependency cycle `entity → graph → entity`; the same signal is available from co-occurrence in the mention store |

## Rationale

The line between interpretation and persistence runs where the question changes from "what does this text say?" to
"what follows for the graph?". Deciding that two surface forms are one entity is interpretation. Counting how many
chunks hold an entity, and whether that makes it a bridge or a hub, is graph structure: it depends on the whole
corpus and on a profile that has nothing to do with language.

The change feed is the price of that line. It buys three things: the structural layer can be re-thresholded without
touching text; resolution can be redone without re-extracting; and a merge of two entities is one explicit, ordered
fact instead of a silent rewrite.

## Consequences

- A new contract, `entity_api.link_changes_v1`, with exact semantics for add, remove and merge.
- Link data exists in two places for a while: as changes in the feed and as state in `graph`. The feed is not a
  store of record; it can be truncated and regenerated from mentions.
- The prototype's parity counts must be reproduced across the boundary; the equivalence tests of both services cover
  that ([03 §10](../services/03-entity-ssd.md#10-testing-and-acceptance-criteria),
  [04 §10](../services/04-graph-ssd.md#10-testing-and-acceptance-criteria)).
- The co-occurrence signal for alias merging is computed twice in spirit (once in `entity`, once as co-mention in
  `graph`) with different purposes and caps.

## Reconsider when

- A second consumer of raw mentions appears (for example relation extraction): the extractor role may then deserve
  its own contract.
- Alias resolution turns out to need graph-level evidence that the mention store cannot provide.

## Status

Accepted by the owner on 2026-12-04.
