# 06. Model Relationship and Reconciliation Service Specification (Node Description Service)

| | |
|---|---|
| **Status** | Proposed; **the scope needs the owner's confirmation** (section 1.3) |
| **Service id** | `description` |
| **Deployables** | `description-worker`, `description-api` |
| **Schema** | `description`; read contracts in `description_api` |
| **Decision record** | [ADR 0009](../adr/0009-model-relationship-and-reconciliation-scope.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

The brief asks for a component "for maintaining and reconstructing relationships between the graph and the system's
model-related representations" and requires that its meaning be established from the documentation and the code, not
assumed. This section records that investigation. The rest of the document specifies the component under the reading
the evidence supports best.

### 1.1 What the evidence shows

| Question of the brief | Finding | Evidence |
|---|---|---|
| What model-related objects and relationships exist today? | Three kinds, all produced by models, none by an LLM. (1) Chunk vectors from the embedding model. (2) The latent model: concepts (centroids) with `ACTIVATES` between chunks and concepts and `RELATED_TO` between concepts. (3) Mentions from the extraction model, and the anchors, names and co-mention derived from them. | [Existing] lac: `v2_orchestrator/chunk_journal.py`; `v3_combined_graph/engine.py`; `v4_entity_bridges/mentions.py`, `graph.py` |
| How are they created and maintained? | By deterministic replay: every run recomputes the whole graph from the journal and the mention cache. Nothing is maintained incrementally, so nothing can go out of step. | [Existing] lac: `v4_entity_bridges/main.py`; `v3_combined_graph/engine.py`, `replay` |
| Are they derived from graph structure, LLM processing, community results, or another source? | From model outputs over text (vectors, spans) and from arithmetic over those. No LLM is called anywhere. No community result is stored. | [Existing] lac: `requirements.txt` lists an embedding library and the span extractor and no LLM client; `v4_entity_bridges/health.py` uses communities only as a marker |
| Which link between a model and its outputs is recorded? | One: the mention cache's header holds the model, the labels and the threshold, and a different configuration starts the cache afresh. The vector journal records no model identity. | [Existing] lac: `v4_entity_bridges/mentions.py`, `read_cache`; `embeddings_meta.json` |
| What does the proposal add? | Text representations of nodes that the prototype lacks ("the attractors have no textual representation"): a statistical passport for every node, LLM summaries for some, a cache of them with a staleness flag, and lineage so that "cached LLM descriptions need not be generated again". Also redirect tables for merged concepts and entities. | [Intended] proposal §4 and §5 |

### 1.2 Three readings, and where each one lives

| | Reading | What "reconstruct after graph updates or model changes" means | Owner in this architecture | Dedicated component justified? |
|---|---|---|---|---|
| A | "Model" is the **latent concept model**; the relationships are `ACTIVATES` and `RELATED_TO`. | growing the latent layer per batch; regrowing it after a change of the embedding or growth profile | `graph` ([04](04-graph-ssd.md)) | No. These relationships *are* one of the two graph layers. A separate owner would split the dual graph's consistency boundary. |
| B | "Model" is any **machine-learning model**; the relationship is "which model and configuration produced this row". | reprocessing derived data after a model or parameter change | every service, by profile stamps ([10 §3](../infrastructure/10-contracts-and-data-models.md#3-processing-profiles-and-versions)); the coordinator, by campaigns ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) | No. It is a rule every service follows plus a scheduling function, with no data of its own. |
| C | "Model-related representations" are the **descriptions that models produce about graph nodes**: passports and LLM summaries. The relationship is node ↔ description. | recomputing passports when membership changes; carrying, staling or retiring summaries when nodes merge, split, continue or die, and when the prompt or the model changes | **this service** | Yes. It has its own data, its own failure mode (the LLM), its own scaling unit, and a reconciliation duty nobody else can hold: it is the only consumer of both graph changes and community lineage. |

A fourth reading was considered and set aside: "model" as a **domain or ontology model** (a schema of entity and
relation types) to be reconciled with the graph. No such schema exists or is intended: the proposal keeps "a living
ontology without a predefined schema", and the prototype has no typed relations
([00 §7](../00-system-architecture-overview.md#7-key-architectural-constraints)).

### 1.3 What remains to be decided

The evidence cannot tell which reading the author of the brief had in mind. It does show that under every reading the
work has an owner, and that reading C is the only one that needs a component. **The owner is asked to confirm that the
component named "Model Relationship and Reconciliation" is this description service** ([ADR 0009](../adr/0009-model-relationship-and-reconciliation-scope.md),
O-1 in [01 §16](../01-target-architecture.md#16-open-questions)).

If the answer is another reading, the consequences are limited: readings A and B are already specified where they
belong, and the functions below are required by the proposal in any case; only the name and the traceability to the
brief change. Nothing before Stage 7 of the [roadmap](../12-implementation-roadmap.md) depends on the answer.

### 1.4 Scope under reading C

**Responsible for**

- A **passport** for every active concept and community, computed without an LLM: characteristic terms, characteristic
  entities, representative chunks.
- **Summaries** (a title and a short text) generated by an LLM for selected nodes in advance and for any node on
  demand, and their cache.
- **Reconciliation**: keeping passports and summaries attached to the right nodes, and marking them stale, as the graph
  and the communities change.

**Not responsible for**

- The nodes themselves, their membership or their identity (`graph`, `analytics`).
- Answering questions over the corpus (O-6 in [01 §16](../01-target-architecture.md#16-open-questions)).
- The model: every call goes through the gateway ([08](08-llm-gateway-ssd.md)).

---

## 2. Context and architectural position

```mermaid
flowchart LR
    G[("graph_api<br/>epoch_changes, concepts,<br/>chunk_concepts, chunk_entities,<br/>redirects")] --> W["description-worker"]
    A[("analytics_api<br/>runs, members, lineage")] --> W
    I[("ingestion_api<br/>chunks, chunk_vectors")] --> W
    E[("entity_api<br/>entities")] --> W
    W --> D[("description<br/>term stats, passports,<br/>summaries")]
    W -->|"chat (pre-warm)"| GW["llm-gateway"]
    NAV["navigation-api"] -->|"POST .../summary"| API["description-api"]
    API --> D
    API -->|"chat, streamed"| GW
    D -.->|description_api| NAV
```

The worker is driven by events (a new epoch, a new run). The API is driven by a person opening a node. Both write
summaries through the same generation step and the same key, so they cannot produce two summaries for one node.

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| DE-1 | Every active concept and community has a passport. No LLM call is involved. | Intended (proposal §5, Tier 0) |
| DE-2 | Passport terms: the highest-weighted unigrams and bigrams by class-based TF-IDF, `w(x, c) = tf(x, c) · log(1 + A / f(x))`. | Intended (proposal §5) |
| DE-3 | Passport entities: the bridging anchors of the node ranked by frequency in the node times corpus specificity. | Intended (proposal §5) |
| DE-4 | Passport chunks: the chunks nearest to the node's centroid, chosen with maximal marginal relevance for diversity. | Intended (proposal §5) |
| DE-5 | After each run, pre-generate summaries for the top level and for the largest nodes below it. | Intended (proposal §5, Tier 1) |
| DE-6 | Generate a summary on demand for any node that has none or a stale one, streamed, and cache it. | Intended (proposal §5, Tier 2) |
| DE-7 | Mark a summary `stale` when the membership of its node has shifted beyond a threshold since generation. | Intended (proposal §5, `is_stale`) |
| DE-8 | Reconcile after an epoch: recompute passports of changed concepts; follow concept redirects. | Proposed |
| DE-9 | Reconcile after a run: apply lineage to summaries of communities. | Intended (the purpose of lineage in proposal §4) / Proposed (rules) |
| DE-10 | A stale summary remains readable until its replacement exists. | Proposed |
| DE-11 | One generation per node at a time, across the worker and all API replicas. | Proposed |
| DE-12 | Record on every passport and summary the basis and the profile it was computed from. | Proposed |

Terms of DE-2: `tf(x, c)` is the frequency of term `x` in the texts of node `c`; `f(x)` its frequency over all nodes of
the same level; `A` the average number of terms per node.

### 3.1 Passport profile

| Parameter | Meaning | Value |
|---|---|---|
| `terms.count` | terms kept in a passport | Intended: 5–8 |
| `terms.ngrams` | n-gram range | Intended: 1–2 |
| `terms.tokeniser`, `terms.stop_words` | per language | Open |
| `terms.kept_per_node` | how many term counts are stored per node | Proposed; bounds storage, to calibrate |
| `entities.count` | entities kept | Intended: 5 |
| `medoids.count`, `medoids.candidates`, `medoids.diversity` | representative chunks | Intended: 3–5 chunks, diversity about 0.3; the candidate pool is Proposed |
| `sketch.size` | size of the membership sketch | Proposed |

### 3.2 Summary profile

| Parameter | Meaning | Value |
|---|---|---|
| `route` | gateway route for generation | `summary` |
| `prompt` | prompt template and its version | Open (to be written and evaluated) |
| `context.chunks`, `context.max_input_tokens` | context packet | Intended: 5–8 chunks, about 2,000 input tokens |
| `output.max_tokens`, `output.shape` | output | Intended: about 250 tokens; a title, three or four sentences, the main links to neighbouring nodes |
| `language` | language of the summary | Open: the corpus language or the reader's |
| `stale_shift` | membership shift that makes a summary stale | Intended: 15–20% (proposal §5) |
| `prewarm.levels`, `prewarm.top_n` | what is generated in advance | Intended: all of L2 and the largest nodes below; the proposal's example is about 5% of the nodes |
| `concurrency` | parallel generations per corpus | deployment-dependent |

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Availability | Passports do not depend on the LLM. With the gateway down, the map stays labelled; summaries stay as they are. |
| Scalability | Passport work follows the nodes that changed, not the corpus. Summary generation is bounded by the gateway route's concurrency limit. `description-api` is stateless. |
| Reliability | Keyed upserts on (`node_ref`) with a basis; a repeated job recomputes nothing that is current. One node's failed generation does not fail a pre-warm job. |
| Performance | No target is set here. The proposal's Phase 4 gates are quoted in the [roadmap](../12-implementation-roadmap.md): pre-warming under 40 minutes, time to first token under 0.5 seconds, a summary within 3–5 seconds. To measure: passport refresh time per changed node; tokens in and out per summary; time to first token; generation time; share of on-demand requests served from cache. |
| Security | Chunk text is untrusted input to the model: it is delimited in the prompt and the output is stored and served as plain text. A summary discloses corpus content and has the same access level as the corpus. Prompts and completions are not logged; token counts are. |
| Observability | Metrics: passports refreshed; summaries by state; generations by origin and outcome; staleness transitions by cause; gateway errors by code. Every generation records usage from the gateway response. |
| Maintainability | Reconciliation rules are a table of (change → action), tested case by case. The generation step is one function used by both deployables. |

---

## 5. Data model and persistence

| Table | Key | Main columns |
|---|---|---|
| `node_terms` | (`corpus_id`, `node_ref`, `term`) | `tf` |
| `term_totals` | (`corpus_id`, `level`, `term`) | `f` |
| `level_stats` | (`corpus_id`, `level`) | `nodes`, `terms_total` (for `A`) |
| `passports` | (`corpus_id`, `node_ref`) | `top_terms`, `top_entities`, `medoid_chunks` (jsonb), `member_count`, `members_sketch`, `basis` (jsonb `{epoch, run_id?}`: the epoch for a concept, the run and its `based_on_epoch` for a community), `passport_profile`, `updated_at` |
| `summaries` | (`corpus_id`, `node_ref`) | `state`, `title`, `text`, `links` (jsonb), `members_sketch`, `basis`, `summary_profile`, `origin`, `generated_at`, `generating_until`, `usage` (jsonb), `error` (jsonb), `requests` (count of on-demand requests) |
| `applied` | (`corpus_id`, `stream`) | `epoch` or `run_id` last reconciled |

Notes:

- `members_sketch` is a fixed-size signature of the node's member set (chunks for a concept, concepts for a
  community) from which the Jaccard similarity of two member sets can be estimated without storing the sets. The
  shift of DE-7 is one minus that estimate between the summary's sketch and the passport's current sketch.
- A summary row is the cache. There is one current summary per node; a regenerated summary replaces the text in
  place, so readers never see a gap.
- `node_terms` is derived and can be rebuilt from chunk texts. Summaries are the only data here that cost LLM time;
  they are included in backups.
- Summaries of nodes that became `retired`, `merged` or `split` are kept for the retention period of the deployment
  and then deleted.

**Provenance.** A passport names its basis and lists the chunks it shows. A summary names the profile (model route and
prompt version), the basis, and through the passport of that basis the chunks that were in its context.

---

## 6. Interfaces and contracts

### 6.1 HTTP (`description-api`, internal: called by `navigation` only)

| Method and path | Request | Response |
|---|---|---|
| `POST /v1/corpora/{corpus_id}/nodes/{node_ref}/summary` | body `{refresh?: boolean}`; `Accept: text/event-stream` or `application/json` | see below |

Behaviour by state of the node's summary:

| State | `text/event-stream` | `application/json` |
|---|---|---|
| `fresh` (and `refresh` not set) | one `summary` event, then `done` | `200` with the summary |
| `stale` | a `summary` event with the stale text and `state: stale`; then `delta` events of the new text; then `done` | `200` with the stale summary and `state: stale`; generation continues in the background |
| `absent`, `failed` | `meta` (passport, basis), `delta` events, `done` | `202` with the passport and `state: generating` |
| `generating` (another request owns it) | `meta` with `state: generating`; the connection waits for the row to become `fresh` and sends `summary`, `done` | `202` |

Stream events: `meta`, `summary` `{title, text, links, state, basis, generated_at}`, `delta` `{text}`, `done`, `error`
(the error object of [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model)).

Errors: `not_found` (unknown node or a node with a terminal status; the response names its successors when redirects
or lineage give them), `dependency_unavailable` (gateway down: the passport is still returned in `details`),
`rate_limited`, `content_rejected` (the model's output failed validation twice).

Authentication: service token of `navigation`; the user's identity and correlation id are forwarded for audit
([10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions)).

### 6.2 Jobs, events, read contracts

| Direction | Name | Contract |
|---|---|---|
| consumes job | `description.refresh_concepts` | scope: epoch; ordered, coalesced |
| consumes job | `description.refresh_communities` | scope: run; ordered; enqueued only when the concept passports have reached the run's `based_on_epoch` ([01 §8](../01-target-architecture.md#8-orchestration-strategy)) |
| consumes job | `description.prewarm` | scope: run; only if a `summary` profile is bound to the corpus |
| emits | `description.passports.updated.v1` | `scope`, `basis`, `nodes_updated`, `summaries_staled`, `passport_profile` |
| emits | `description.summaries.generated.v1` | `origin`, `count`, `summary_profile`; `node_refs` when there are at most 100 |
| calls | `llm-gateway` `POST /v1/chat/completions`, route `summary` | [08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts) |
| reads | `graph_api.epoch_changes_v1`, `concepts_v1`, `chunk_concepts_v1`, `chunk_entities_v1`, `entity_nodes_v1`, `concept_redirects_v1`, `concept_related_v1` | |
| reads | `analytics_api.runs_v1`, `communities_v1`, `community_members_v1`, `community_edges_v1`, `lineage_v1` | |
| reads | `ingestion_api.chunks_v1`, `chunk_vectors_v1`; `entity_api.entities_v1` | |
| publishes | `description_api.passports_v1`, `description_api.summaries_v1` | [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) |

---

## 7. Processing logic and state transitions

### 7.1 Summary states

```mermaid
stateDiagram-v2
    [*] --> absent
    absent --> generating: pre-warm or request
    generating --> fresh: output valid, stored
    generating --> failed: gateway error or invalid output
    failed --> generating: next request after the cool-down
    fresh --> stale: membership shift, lineage event
    fresh --> generating: request with refresh
    stale --> generating: pre-warm or request (old text stays readable)
    fresh --> closed: node retired, merged or split
    stale --> closed: node retired, merged or split
    generating --> closed: node retired, merged or split (the result is discarded)
    failed --> closed: node retired, merged or split
    closed --> [*]: retention period ends
```

While a row with earlier text is `generating` or `failed`, readers of `summaries_v1` still get that text, with the
state. A summary of another `summary` profile than the bound one is read as `stale`: `summaries_v1` compares the
row's `summary_profile` with the binding, so a profile change needs no job.

### 7.2 Passports of concepts (`description.refresh_concepts`)

For the epochs above `applied.epoch`, from `graph_api.epoch_changes_v1`:

| Change | Action |
|---|---|
| `created`, `members_changed` | recompute the node's term counts from its member chunks and apply the difference to `term_totals`; recompute top entities and medoids; store the passport with the new sketch |
| `merged` | delete the absorbed concept's passport and term counts (their difference leaves `term_totals`); the surviving concept arrives as `members_changed`; the absorbed concept's summary is closed |
| `split` | as `merged` for the original; the successors arrive as `created` and have no summary |
| `status_changed` to `dormant` or `retired` | delete the passport; close the summary |

Then, for every node touched: compare the summary's sketch with the new passport's; beyond `stale_shift`, set the
summary `stale`. Last, a set-based check repairs drift from any earlier failure: active concepts without a passport are
recomputed, passports of concepts that are no longer active are removed. Emit
`description.passports.updated.v1` (`scope = concepts`).

Top terms are re-ranked for the touched nodes only. Because `f(x)` and `A` move with every batch, the terms of an
untouched node can become slightly out of date; they are re-ranked when the node is next touched or by the periodic
full re-rank of a `repassport` campaign. This approximation is deliberate.

### 7.3 Passports and summaries of communities (`description.refresh_communities`)

For the run named by the job, per level.

Precondition: `applied.epoch` of the concept stream is at or beyond the run's `based_on_epoch`, because a community
passport is built from its member concepts' stored term counts, entities and medoids. The trigger guarantees it; the
job checks it and fails as retryable if it does not hold.

1. Passport for every community of the run: term counts are the sums of the member concepts' stored counts; entities
   and medoids are chosen among the members' own; the centroid is the member-count-weighted mean of the member
   concepts' centroids.
2. Apply lineage (`analytics_api.lineage_v1`) to summaries:

| Lineage event | Summary of the community |
|---|---|
| `continuation` | kept; then the sketch test of DE-7 decides `fresh` or `stale` |
| `expansion`, `contraction` | `stale` |
| `merge` | the predecessors' summaries are closed; the new community has none |
| `split` | the original's summary is closed; the successors have none |
| `birth` | none |
| `death` | closed |

3. Emit `description.passports.updated.v1` (`scope = communities`), which triggers pre-warming.

"Closed" means the row stays for the retention period with the node's terminal status and is no longer served as
current.

### 7.4 Pre-warming (`description.prewarm`)

Select the nodes of the profile's `prewarm.levels`, plus the `prewarm.top_n` largest nodes below them, whose summary
is `absent` or `stale`. Generate with the profile's concurrency. A node that fails is recorded and skipped. Emit one
`description.summaries.generated.v1` with `origin = prewarm`.

[Intended] The proposal also pre-warms the most visited nodes. `summaries.requests` counts on-demand requests per
node so that this can be added without a new data flow; it is not used in the first version (section 12, D-3).

### 7.5 Generation step (shared)

1. Claim the node: set `state = generating` and `generating_until` on the summary row if it is not already claimed and
   unexpired. A caller that loses the claim waits or returns, as in section 6.1.
2. Build the context from the current passport: terms, entities, the texts of the representative chunks, and the
   titles or terms of the neighbouring nodes (related concepts, or communities joined by the heaviest edges; for a
   community also its largest children). Trim to `context.max_input_tokens`.
3. Call the gateway (`summary` route; streamed for a request, not streamed for pre-warming). The caller owns the
   deadline and the retries ([08 §7](08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions)).
4. Validate the output shape. On failure, one repair attempt with the validation error in the prompt; then `failed`.
5. Store title, text, links, the passport's sketch and basis, the profile, usage; `state = fresh`. For a request,
   append `description.summaries.generated.v1` with `origin = on_demand`.

### 7.6 Idempotency and recovery

| Work | Key | Repeat behaviour |
|---|---|---|
| concept passports | `applied.epoch` and the passport's basis | recomputes only nodes changed above the offset |
| community passports | (`node_ref`, `run_id`) | skips passports already on that basis |
| pre-warming | summary state | generates only `absent` and `stale` |
| generation | the claim on the row | an expired claim is taken over; a late writer that lost its claim discards its result |

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `graph` | reads changes per epoch | this service is behind: passports name an older basis; readers can see it |
| `analytics` | reads a run and its lineage | a run completes before the concept passports of its epoch exist: the community refresh is not enqueued until they do (the precondition of section 7.3), so community passports are never built from missing concept data |
| `llm-gateway` | chat calls | down or rate-limited: requests return the passport with an error; pre-warming retries with back-off and reports the nodes it could not generate |
| `navigation` | calls the API; reads both contracts | navigation shows the passport whenever there is no fresh summary |
| `coordinator` | jobs and events | [09 §7](../infrastructure/09-orchestration-messaging-ssd.md#7-reliability) |

Sequence: the description branch of
[01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | `description-worker` | `description-api` |
|---|---|---|
| Runtime | CPU container | CPU container, stateless |
| Replicas | one or more; passport jobs are one per corpus and ordered, so replicas serve several corpora at once, and pre-warming runs beside them | two or more for availability where required |
| Configuration | `IG_DESCRIPTION_PREWARM_CONCURRENCY`, `IG_DESCRIPTION_RETENTION` | `IG_DESCRIPTION_REQUEST_DEADLINE`, `IG_DESCRIPTION_GENERATING_LEASE`, `IG_DESCRIPTION_FAILED_COOLDOWN` |
| Shared | `IG_LLM_GATEWAY_URL`, service token, database credential (role `description`) | the same |
| External dependencies | PostgreSQL; `llm-gateway` for pre-warming only | PostgreSQL; `llm-gateway` |
| Health | `/ready` when the database is reachable | `/ready` when the database is reachable; the gateway's state is reported, not required |

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | the term weight on hand-computed cases; medoid selection; the sketch's Jaccard estimate against exact sets; the reconciliation tables of sections 7.2 and 7.3, one case per row |
| Integration | a merged concept leaves no passport behind; `term_totals` equals the sum of `node_terms` after any sequence of changes; two concurrent requests for one node cause one gateway call; a stale summary stays readable during regeneration |
| Contract | the HTTP endpoint and its stream events; the two events; the two read contracts; the gateway call against the gateway's contract with a stub |
| Failure | gateway down, slow, rate-limited, returning an invalid shape: the states of section 7.1 are reached and nothing blocks |
| End-to-end | epoch → concept passports; run → community passports → pre-warmed summaries; a request for a cold node streams a summary and a second request is served from the cache |

Acceptance criteria:

1. After the refresh jobs for an epoch and a run have succeeded, every active concept and community has a passport on
   that basis or a later one.
2. With no `summary` profile bound and no gateway deployed, criterion 1 still holds.
3. No summary is served as current for a node whose status is not `active`.
4. A run on an unchanged graph makes no summary stale.
5. One planted merge and one planted split of communities produce exactly the transitions of section 7.3.

Quality of the generated text is evaluated outside these criteria: a reviewed sample per corpus language before a
`summary` profile is adopted (section 12, D-2).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable from the prototype | nothing: the prototype has no descriptions. Its visualisation writes a concept as an identifier and a density, with no label (lac: `v4_entity_bridges/viz.py`, `materialize`). |
| Reusable from ADS | the caller-side pattern for the gateway: deadline and retries owned by the caller, a circuit breaker, validate-and-repair for structured output (ADS: `llm/` clients) |
| Simplest first version | passports only (Tier 0). It needs no gateway and makes the map readable. Summaries follow when the gateway exists. |
| Risk | term statistics for very large nodes; bounded by `terms.kept_per_node`, at the price of an approximate `f(x)` |
| Risk | the staleness threshold decides LLM cost: too low regenerates constantly, too high serves outdated text. The proposal's 15–20% is a starting value. |
| Risk | a summary can state things its context does not support. The context is fixed and small, and the passport is shown next to the summary so that a reader can check it. |
| Risk | multilingual corpora: term extraction needs per-language tokenisation and stop-word lists; a wrong choice gives passports of function words |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| D-1 | Is this service what the brief means by "Model Relationship and Reconciliation"? | **Open; the owner decides** ([ADR 0009](../adr/0009-model-relationship-and-reconciliation-scope.md)). Blocks Stage 7 only. |
| D-2 | Model, prompt and language for summaries; acceptance of text quality. | Open; needs a model available behind the gateway and a reviewed sample |
| D-3 | Pre-warming by visits. | Deferred; the counter exists |
| D-4 | Deep analysis of a large node on request (the proposal's map-reduce over claims). | Open; not in the first version; it is question answering in all but name and is decided with O-6 |
| D-5 | Values of `stale_shift`, `prewarm.top_n`, `terms.kept_per_node`, `sketch.size`. | Open; starting values from the proposal where it gives them |
| D-6 | Seeding a merged community's summary from its predecessors' summaries. | Not planned; revisit if merges are frequent and regeneration cost matters |
| D-7 | Retention period for closed summaries. | Open; an operational setting |
