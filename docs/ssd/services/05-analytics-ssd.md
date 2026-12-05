# 05. Community Detection and Graph Analytics Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `analytics` |
| **Deployables** | `analytics-worker` |
| **Schema** | `analytics`; read contracts in `analytics_api` |
| **Decision record** | [ADR 0006](../adr/0006-community-detection-on-analytical-projection.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** A map of a large corpus needs levels above the concept: groups of concepts, and groups of those.
Finding them is a computation over the whole graph, with a memory and run-time profile unlike any other stage, and its
results must keep their identity from one run to the next so that descriptions and bookmarks survive.

**Responsible for**

- Building the **attractor supergraph**: a weighted graph over concepts that combines the latent relation and the
  entities two concepts share.
- Detecting communities on it and arranging them in levels (L0 concepts → L1 communities → L2 domains).
- **Lineage**: matching the communities of a run to those of the previous run, keeping identifiers where a community
  continues, and recording births, deaths, merges, splits and size changes.
- Topology health reports of the graph layers.

**Not responsible for**

- Changing the graph. The service reads `graph_api` and writes only its own schema.
- Naming or describing communities ([06](06-description-reconciliation-ssd.md)).
- Layout coordinates ([07](07-navigation-ssd.md)).
- Health markers that need ground-truth labels; those remain in the evaluation harness.

**Existing state.** [Existing] The prototype has no community structure in its graph. It runs Louvain on the
co-mention graph and on `RELATED_TO` only to report modularity and agreement with article labels as health markers
(lac: `v4_entity_bridges/health.py`, `entity_markers`, `concept_markers`; `docs/v4-entity-bridges/health-markers.md`).
The first version of the prototype had a second level of concepts (`SUPER_CONCEPT_OF`; lac:
`docs/v1-topological-manifold/graph-schema.md`, `v1_single_pass/`); the v4 graph has no such relation. Everything
below the health reports is new.

---

## 2. Context and architectural position

```mermaid
flowchart LR
    G[("graph_api<br/>concepts, concept_related,<br/>chunk_concepts, chunk_entities,<br/>entity_nodes, epochs, redirects")] -->|"one snapshot read"| W["analytics-worker<br/>in-memory projection"]
    W --> A[("analytics<br/>runs, supergraph_edges,<br/>communities, lineage,<br/>health_reports")]
    A -.->|analytics_api| D["description"]
    A -.->|analytics_api| N["navigation"]
```

The worker is the only process that holds a whole-graph structure in memory, and only for the duration of a run. The
operational database is never asked to run a graph algorithm.

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| AN-1 | Build the supergraph over the active concepts of the newest epoch from one consistent read. | Intended (proposal §4) |
| AN-2 | Edge weight: `w(u,v) = λ_sem · m(u,v) · cos(c_u, c_v) + λ_ent · Σ_{a ∈ A(u) ∩ A(v)} idf(a) · min(f_{u,a}, f_{v,a}) / sqrt(|A(u)| · |A(v)|)`. | Intended (proposal §4) |
| AN-3 | Detect communities with a method that guarantees connected communities and accepts a resolution parameter. | Intended (proposal §4: Leiden) |
| AN-4 | Produce a hierarchy of at least two levels above concepts. | Intended (proposal §4) |
| AN-5 | Start from the previous run's partition when one exists. | Intended (proposal §4, "warm start") |
| AN-6 | Match communities to the previous run by Jaccard overlap and record lineage events. | Intended (proposal §4) |
| AN-7 | Keep `community_id` across runs for a continuing community. | Intended (proposal §4) |
| AN-8 | Keep the previous run current until the new run has been written completely. | Proposed |
| AN-9 | Publish the supergraph edges and the aggregated edges between communities for navigation. | Proposed |
| AN-10 | Compute topology health markers for each graph layer at the run's epoch. | Existing (marker definitions) / Proposed (placement) |
| AN-11 | Be deterministic for a fixed input, profile and seed. | Proposed |

Terms of AN-2:

| Symbol | Definition | Source contract |
|---|---|---|
| `c_u` | centroid of concept `u` | `graph_api.concepts_v1` |
| `m(u,v)` | 1 if `u` and `v` are related (mutual nearest neighbours), else 0 | `graph_api.concept_related_v1` |
| `A(u)` | bridging anchors mentioned by the chunks of `u` | `chunk_concepts_v1` joined with `chunk_entities_v1` (`link_type = mention`) and `entity_nodes_v1` (`anchor_status = bridging`) |
| `f_{u,a}` | number of chunks of `u` that mention `a` | the same join, aggregated |
| `idf(a)` | `log(1 + N / degree(a))` | `entity_nodes_v1.specificity` |

### 3.1 Analytics profile

| Parameter | Meaning | Value |
|---|---|---|
| `lambda_sem`, `lambda_ent` | weights of the two terms | Open: the proposal gives the formula without values |
| `min_edge_weight`, `max_edges_per_concept` | sparsification of the supergraph | Proposed; off unless the measured edge count requires it |
| `method` | community detection method and quality function | Intended: Leiden with the configuration-model quality function and a resolution parameter |
| `hierarchy` | how L2 is obtained: a second detection on the aggregated graph with its own resolution, or the method's own aggregation levels | Open: the proposal names both |
| `resolution_l1`, `resolution_l2` | resolution per level | Open; to calibrate against the level sizes wanted for the map |
| `warm_start` | start from the previous partition | true |
| `seed` | random seed | fixed per profile |
| `lineage.theta` | Jaccard threshold for a continuation | Intended: in 0.4–0.5 (proposal §4) |
| `lineage.size_change` | relative size change that makes a continuation an expansion or a contraction | Open |
| `lineage.containment` | share of a community that must move into another for a merge or a split to be recorded | Open |

[Existing] The prototype detects communities only as a health marker: networkx Louvain on the entity co-mention graph,
default resolution, seed 42 (`v4_entity_bridges/health.py`, `entity_markers`). No value above can be carried over from
it. The Open values are an output of Stage 6's calibration study, which registers the first calibrated `analytics`
profile ([12](../12-implementation-roadmap.md#stage-6-communities)).

**[Proposed] Demo profile, uncalibrated.** Until the study is done, M-demo runs on a profile that sets only values
which need no calibration:

| Parameter | Value | Why |
|---|---|---|
| `lambda_sem`, `lambda_ent` | 1, 0 | one term, so there is no balance between terms to calibrate; communities follow the concept relations alone |
| `hierarchy` | a second detection on the aggregated graph | one of the two the proposal names; it needs only the aggregated graph, which the run builds anyway (`community_edges`) |
| `resolution_l1`, `resolution_l2` | 1 | the quality function's own default, at which it is modularity; the prototype's Louvain also runs at its default |
| `lineage.theta` | 0.5 | in the proposal's range |
| `lineage.size_change`, `lineage.containment` | unset | lineage records continuation, birth and death only; a merged or split community shows as retired, and its successor as a birth |

The other parameters are as in the table above. No gate is measured on this profile, and the map's level sizes are
whatever it yields. The calibrated profile replaces it through a `reanalyse` campaign.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Memory and time grow with the number of concepts and supergraph edges, not with the number of chunks: the chunk-level joins are aggregated in the database before export. Runs are coalesced: at most one queued run per corpus. |
| Reliability | A failed run leaves no partial result visible. Readers see one run at a time. |
| Isolation | The worker runs with its own memory limit; exhausting it fails the run and nothing else. |
| Performance | No target is set here. The proposal's Phase 3 gates are quoted in the [roadmap](../12-implementation-roadmap.md): "hierarchy update <10 s per 100K attractors" and "high ID stability between adjacent batches (Jaccard continuation >0.85)". [Proposed] Communities are recomputed per run, not per batch, so the second gate is measured between consecutive runs. [Intended] The proposal's own model estimate puts the supergraph for 10 million chunks (about 100,000 concepts and 2.5 million edges) at roughly 140 MB in memory; this is an estimate to verify, not a measurement. To measure: export time, edge count, peak memory, detection time, write-back time. |
| Security | Reads `graph_api`; no external network access. |
| Observability | Per run: concepts, edges by term, communities per level, modularity, lineage event counts, share of concepts that changed community, durations per phase, peak memory. Stored in `runs.metrics` and exported as metrics. |
| Maintainability | The run is a pipeline of pure steps (export → weights → detect → match → write) with the library behind one function, so that the library can be changed (section 12, A-3). |

---

## 5. Data model and persistence

| Table | Key | Main columns |
|---|---|---|
| `runs` | `run_id`; unique `job_id`; unique (`corpus_id`, `based_on_epoch`, `analytics_profile`) among succeeded runs | `status`, `previous_run_id`, `growth_run`, `started_at`, `finished_at`, `metrics` (jsonb) |
| `current_run` | `corpus_id` | `run_id` (the newest succeeded run; shown as `runs_v1.current`, for display only) |
| `supergraph_edges` | (`run_id`, `concept_lo`, `concept_hi`) | `weight`, `w_semantic`, `w_entity` |
| `communities` | `community_id` | `corpus_id`, `level`, `status`, `born_run`, `last_run` |
| `run_communities` | (`run_id`, `community_id`) | `level`, `parent_id`, `size` (concepts), `chunks` |
| `community_members` | (`run_id`, `concept_id`) | `community_id` (level 1) |
| `community_edges` | (`run_id`, `level`, `community_lo`, `community_hi`) | `weight` (sum of supergraph weights across the cut) |
| `lineage` | (`run_id`, `ordinal`) | `level`, `event`, `from_ids`, `to_ids`, `jaccard` |
| `health_reports` | (`run_id`, `layer`, `marker`) | `value` |

Notes:

- `communities` holds identity; `run_communities` holds what a community was in one run. The read contract
  `communities_v1` left-joins identity with each kept run's facts, so a community whose runs were all pruned still
  appears once, with its status and no run. Every per-run contract carries `run_id`; a consumer
  names the run it reads (the run of its job, or the run `navigation` serves) instead of following `current_run`,
  which can move while a job is running ([10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts),
  rule 5).
- The run key has no `campaign_id`: a `reanalyse` campaign runs under a new `analytics_profile`, which already makes
  the key new, and a repeat on the same epoch and profile should return the existing run.
- Per-run tables are partitioned by `run_id`. A deployment keeps the current run and a configured number of earlier
  runs; `communities` and `lineage` are kept, so that an old `community_id` always resolves to a status and to its
  successors.
- A community of the previous run that has no successor gets `status = retired`. A community absorbed by a merge gets
  `merged`; one replaced by a split gets `split` ([10 §4.4](../infrastructure/10-contracts-and-data-models.md#44-node-status-concept-entity-community)).
- Everything here is recomputable from the graph, except identity: recomputing from nothing assigns new
  `community_id` values. Backups therefore include `communities` and `lineage`.

**Provenance.** A run names its epoch, its profile and its predecessor. A community's membership in a run is explicit.
A supergraph edge keeps its two terms separately, so that a reader can tell a semantic tie from a shared-entity tie.

---

## 6. Interfaces and contracts

The service has no HTTP API. An operator requests a run through the coordinator
([09 §3](../infrastructure/09-orchestration-messaging-ssd.md#3-interfaces)).

| Direction | Name | Contract |
|---|---|---|
| consumes job | `analytics.detect_communities` | scope: epoch; ordered and coalesced; input `{epoch}`; result = payload of `analytics.run.completed.v1` |
| emits | `analytics.run.completed.v1` | `run_id`, `based_on_epoch`, `levels`, `communities_by_level`, `lineage` (counts per event), `analytics_profile` |
| reads | `graph_api.epochs_v1`, `concepts_v1`, `concept_related_v1`, `chunk_concepts_v1`, `chunk_entities_v1`, `entity_nodes_v1`, `concept_redirects_v1`, `entity_comention_v1` | in one `REPEATABLE READ` transaction |
| publishes | `analytics_api.runs_v1`, `communities_v1`, `community_members_v1`, `community_edges_v1`, `supergraph_edges_v1`, `lineage_v1`, `health_reports_v1` | [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) |

`based_on_epoch` is the newest epoch visible in the run's read transaction, which may be newer than the epoch in the
job's scope. It is a lower bound in the sense of [04 §6](04-graph-ssd.md#6-interfaces-and-contracts).

Errors: [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model). A run that exceeds its time limit
fails with `retryable = false`: the input has not changed, so a repeat would fail again. A run stopped by its memory limit is
seen as a lost lease and is retried within the job type's `max_attempts`; after that the operator raises the limit or
changes the profile.

---

## 7. Processing logic and state transitions

### 7.1 Run states

```mermaid
stateDiagram-v2
    [*] --> running: job claimed, run row created for the job
    running --> succeeded: results written, pointer switched
    running --> failed: error or limit
    failed --> running: the job is retried and reopens its row
    succeeded --> superseded: a later run succeeded
    failed --> [*]
    superseded --> [*]
```

### 7.2 Steps of a run

| Step | Action |
|---|---|
| 1. Open | Create the run row (`running`) for the job's `job_id`, or reopen the job's existing row. |
| 2. Export | In one `REPEATABLE READ` transaction: the newest epoch, recorded as the run's `based_on_epoch` (if a succeeded run exists for that epoch and profile, the export ends there, and a `READ COMMITTED` transaction deletes this row and completes the job with that run: `complete_job` appends events, which needs a snapshot newer than its lock, [09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)); active concepts with centroids; `RELATED_TO` pairs with weights; the concept–anchor frequency table `(concept_id, entity_id, f)`, aggregated in the database; anchor specificities. |
| 3. Supergraph | Semantic term for related pairs. Entity term for every pair of concepts that share at least one bridging anchor: computed anchor by anchor, so the cost per anchor is bounded by the square of the number of concepts holding it, and that number is bounded by the anchor cap. Combine, sparsify if the profile says so. |
| 4. Level 1 | Detect communities on the supergraph. Initial partition: the previous run's membership for concepts that still exist (old ids mapped through `concept_redirects_v1`), singletons for new concepts. |
| 5. Level 2 | Aggregate the supergraph by level-1 community (`community_edges`, level 1) and detect again, or take the method's next aggregation level, as the profile says. Aggregate once more for `community_edges`, level 2. |
| 6. Lineage | Section 7.3, for each level. |
| 7. Health | Section 7.4. |
| 8. Write | In one transaction: per-run rows, new `communities` rows and status changes, `lineage`, the run's `metrics`, `status = succeeded`, the previous run `superseded`, `current_run` switched; append `analytics.run.completed.v1`; complete the job. |

If no previous run exists, step 4 starts from singletons and step 6 records every community as a `birth`.

After a `regrow` of the latent layer, concept ids are new and no redirect connects them to the old ones. The run then
has no usable predecessor: all communities are births and the old ones are retired. This is stated to the operator in
the campaign description ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)).

### 7.3 Lineage matching

For a level, let `C` range over the communities found in this run and `F` over the communities of the previous run,
both as sets of concepts (level 2 flattened to concepts; previous ids mapped through redirects).
`J(C, F) = |C ∩ F| / |C ∪ F|`.

| Event | Rule | Identifier |
|---|---|---|
| `continuation` | `C` and `F` are each other's best match and `J > lineage.theta` | `C` takes `F`'s `community_id` |
| `expansion` / `contraction` | a continuation whose size changed by more than `lineage.size_change` | kept; the event is recorded for the description service |
| `merge` | `C` is not a continuation, and two or more previous communities each have at least `lineage.containment` of their concepts in `C` | new id; `from_ids` lists the predecessors, which become `merged` |
| `split` | `F` is not continued, and two or more current communities each have at least `lineage.containment` of their concepts from `F` | new ids; `F` becomes `split`; `from_ids = [F]` |
| `birth` | `C` has no predecessor by the rules above | new id |
| `death` | `F` has no successor by the rules above | `F` becomes `retired` |

Only candidate pairs that share a concept are compared (an inverted index from concept to previous community), so the
cost follows the number of concepts.

[Intended] The proposal defines the Jaccard test and the event names (§4). The containment rule for merges and splits
and the tie-breaking are [Proposed] here, because the proposal does not define them.

### 7.4 Health reports

Markers per layer, computed on the exported projection:

| Layer | Markers | Prototype source |
|---|---|---|
| Latent | concepts, isolated concepts, `RELATED_TO` edges, components, degree distribution | `DualGraph.counts`; `concept_markers` |
| Structural | bridging anchors, co-mention edges, degree distribution and maximum, clustering, modularity of a community partition | `entity_markers` |
| Supergraph | edges by term, share of concepts with no edge, modularity per level, community size distribution | new |

Markers that compare communities with article labels (`NMI(communities, labels)`, purity) are not computed here: the
production corpus has no labels.

### 7.5 Idempotency and recovery

A repeated job finds its own row by `job_id`, or a succeeded run for the same epoch and profile, and returns it. A
crashed run leaves a `running` row whose job lease expires; the retried job reuses the row and restarts from step 2.
Step 8 enforces the unique key among succeeded runs. Nothing is visible to readers
before step 8 commits.

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `graph` | one long snapshot read | the read holds a transaction open for the export only (step 2), not for the computation; a statement timeout bounds it |
| `description` | consumes `analytics.run.completed.v1`, reads lineage and membership | if description is behind, summaries keep their previous basis; nothing here waits |
| `navigation` | reads the run it serves; builds a layout per run | between a run and its layout, navigation serves the previous run with its layout ([07 §7](07-navigation-ssd.md#7-processing-logic-and-state-transitions)) |
| `coordinator` | run policy and coalescing | [09 §6](../infrastructure/09-orchestration-messaging-ssd.md#6-scheduling) |

Sequence: the analytics branch of
[01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | Value |
|---|---|
| Runtime | CPU container with a memory limit sized from measurement; no GPU |
| Replicas | one is enough; more only to serve several corpora at once |
| Configuration | `IG_ANALYTICS_MEMORY_LIMIT`, `IG_ANALYTICS_THREADS`, `IG_ANALYTICS_EXPORT_TIMEOUT`, `IG_ANALYTICS_KEEP_RUNS` |
| Run policy | owned by the coordinator: `analytics.min_epochs_between_runs`, `analytics.changed_fraction` ([09 §6.2](../infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy)) |
| Secrets | database credential (role `analytics`) |
| External dependencies | PostgreSQL |
| Health | `/ready` when the database is reachable |

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | the weight formula on hand-computed cases; lineage rules on constructed partitions (one case per event type, plus ties) |
| Integration | a failed run leaves the previous run current; a repeated job returns the same run; per-run rows of pruned runs are gone while identities resolve |
| Contract | the event and the seven read contracts |
| Determinism | two runs on the same epoch with the same profile give identical membership |
| Stability | a run on an unchanged graph continues every community; a run after one added batch on the reference corpus reports its continuation share |
| Quality | planted-partition graphs: the planted communities are recovered; on the reference corpus the level-1 partition is compared with the article labels in the evaluation harness (outside this service) |
| End-to-end | epoch → run → `analytics.run.completed.v1` → passports and layout follow |

Acceptance criteria:

1. Every active concept of the run's epoch belongs to exactly one level-1 community, and every level-1 community to
   exactly one level-2 community.
2. Every community is connected in the supergraph.
3. A second run on the same epoch and profile changes no `community_id`.
4. After any run, every `community_id` ever published resolves to a status and, if not active, to successors or to
   `retired`.
5. The health report of the reference corpus reproduces the prototype's topology markers for the structural layer
   (clustering 0.49; lac: `docs/v4-entity-bridges/health-markers.md`).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable | the marker definitions of `v4_entity_bridges/health.py`; nothing else exists |
| Library | the proposal names a parallel C++ implementation with warm start for the first version and a dynamic variant later. Whether the chosen library accepts an initial partition and a resolution parameter together must be verified before it is adopted (A-3). |
| Simplest first version | full detection with warm start on every run. A dynamic (frontier-based) algorithm is justified only if measured run time breaks the run policy. |
| Risk | the two terms of the weight have different scales; without calibration one of them decides the partition. `w_semantic` and `w_entity` are stored separately to make this visible. |
| Risk | warm start trades stability for the chance of staying in a poor partition. A periodic cold run, compared with the warm one by modularity, is a cheap check. |
| Risk | level sizes depend on the resolution values, and the right sizes are a product decision about the map (how many top-level domains a person can read), not a statistical one. |
| Risk | the entity term can add many weak edges in a corpus with many mid-degree anchors; sparsification parameters exist for that case. |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| A-1 | Community detection runs on an in-memory projection in a separate worker, not in the database. | Accepted (2026-12-04): [ADR 0006](../adr/0006-community-detection-on-analytical-projection.md) |
| A-2 | Values of `lambda_sem`, `lambda_ent`, the resolutions, `lineage.size_change`, `lineage.containment`. | Open; needs a calibration study on the evaluation corpora and a decision on the wanted level sizes. Until then M-demo uses the uncalibrated demo profile (section 3.1) |
| A-3 | Library choice. | Open; candidates are named by the proposal; the criteria are connected communities, resolution parameter, warm start, deterministic seeding, licence |
| A-4 | **Local selectivity.** [Intended] The proposal (§3) lets an entity that is a hub in the whole corpus keep a bridging role inside one community where it is selective. Applying it in the structural build would make the graph depend on analytics, and analytics on the graph. If adopted, this service computes it as an additional edge set (`local_bridges`: entity, community, chunks) that navigation reads; `anchor_status` in `graph` does not change. | Open; not in the first version. Needed: evidence that hubs carry useful bridges inside communities. |
| A-5 | More than two levels above concepts. | Proposed: two, as the proposal; the tables do not limit the number |
| A-6 | Run cadence: after every epoch (the proposal) or by policy. | Proposed: by policy, coalesced. Until run time is measured, the policy runs after every epoch (`analytics.min_epochs_between_runs = 1`, [09 §6.2](../infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy)); the thresholds are revised after measuring |
| A-7 | Communities for the structural layer alone (the prototype's co-mention communities align better with article fields than `RELATED_TO`'s). | Not planned: the supergraph's entity term carries that signal; revisit if calibration shows it lost |
