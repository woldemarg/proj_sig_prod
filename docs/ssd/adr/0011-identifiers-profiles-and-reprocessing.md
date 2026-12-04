# ADR 0011: Identifiers, profiles and reprocessing

| | |
|---|---|
| **Status** | Accepted (owner, 2026-12-04) |
| **Date** | 2026-12-04 |
| **Specified in** | [10 §2–§3](../infrastructure/10-contracts-and-data-models.md#2-core-identifiers), [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns) |

## Context

[Existing] In the prototype identity is position. A chunk is its row in the journal; a concept is its row in the
centroid matrix ("a concept's id is its row"; lac: `v3_combined_graph/engine.py`); an anchor or a name is its column
by first appearance in the current build (lac: `v4_entity_bridges/graph.py`, `EntityGraph.build`). This works only
because every run replays everything in the same order.

Configuration is a set of environment keys read at start-up (lac: `v4_entity_bridges/settings.py`). One place records
which configuration produced which data: the mention cache's header (model, labels, threshold), and a different
header discards the cache (lac: `v4_entity_bridges/mentions.py`, `read_cache`). The vector journal records only row
count and dimension, not the model. The product's default embedding model and the model behind the confirmed
retrieval result differ, and nothing in the stored data says which one produced a given file.

An incremental system with several services cannot use positions, and must be able to answer "which settings produced
this row?" for every row.

## Decision

1. **Stable identifiers, assigned once by the owning service on a natural key.** A retried creation returns the
   existing identifier. An identifier is never reused. Retirement, merging and splitting are statuses with redirects,
   not deletions.
2. **Typed references across services** (`chunk:…`, `concept:…`, `entity:…`, `community:…`), opaque to everyone but
   the owner.
3. **Content hashes where content decides identity**: a document version by the hash of its bytes; a mention row by
   the full hash of the chunk text and the extractor profile.
4. **Profiles.** Every setting that changes the content of derived data belongs to an immutable, content-addressed
   profile of one of ten kinds. Every derived row records the profile that produced it. A corpus binds one active
   profile per kind.
5. **Changing a profile never rewrites data by itself.** Existing rows stay valid for reading. Reprocessing is an
   explicit **campaign** run by the coordinator, of a kind that matches what changed.
6. **Two kinds of campaign.** Changes to chunking or to the vector space build a new corpus beside the old one and
   switch an alias. Everything else is reprocessed inside the corpus: extraction and resolution in place, the latent
   layer in a shadow run with an atomic switch, analytics as a new run, descriptions lazily.

## Alternatives considered

| Alternative | For | Against |
|---|---|---|
| Positional identifiers (the prototype) | no registry; compact | any change of order or any deletion renumbers everything; no reference survives a rebuild |
| Content-derived identifiers for everything (for example a concept identified by a hash of its centroid) | reproducible without a registry | concepts and communities change continuously; their identity is their history, not their content |
| Mutable configuration with one global "pipeline version" number | simple to explain | one number cannot say which stage's setting changed; any change invalidates everything or nothing |
| Reprocess automatically whenever a setting changes | never stale | a threshold edit could start GPU-days of work unasked; expensive work must be a decision |
| Migrate chunk identity in place when chunking changes | no second copy of the corpus | every downstream key depends on chunk identity; an in-place rewrite of all layers is harder to make safe than building beside and switching |

## Rationale

The mention cache's header is the prototype's one good answer to "what produced this?". The decision generalises it
to every stage and replaces "discard on mismatch" by "keep, mark, and reprocess on request", because at scale
discarding is not an option.

Separating profile from deployment configuration by one test (would different values produce different rows?) keeps
operational tuning free and content changes deliberate.

## Consequences

- Ten profile kinds to register and bind, and a profile stamp on all derived data: a column where rows of several
  profiles can coexist, or the state row of a layer that holds one profile at a time
  ([10 §3](../infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions)).
- A rebuild of a corpus needs storage for two copies for its duration.
- After a regrow of the latent layer, concept identifiers are new; communities and their descriptions start again.
  Stable identity is guaranteed across incremental updates, not across rebuilds.
- Mentions survive most changes: they are keyed by text and extractor profile, so re-chunking that leaves a text
  unchanged, and any change downstream of extraction, costs no GPU time.
- The parity import of the prototype's journal maps positions to identifiers once; after that positions have no
  meaning.

## Reconsider when

- Rebuilding beside becomes too costly for the corpus sizes reached: design an in-place chunk migration for the
  specific change needed.
- Profiles multiply through experimentation: add profile lineage (which profile a new one was derived from) before
  adding mutability.

## Status

Accepted by the owner on 2026-12-04. The embedding model and its centring rule for production (open question O-2) is
the first profile decision to make.
