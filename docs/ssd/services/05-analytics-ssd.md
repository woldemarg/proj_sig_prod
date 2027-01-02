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
    G[("graph_api<br/>concepts, concept_related,<br/>chunk_concepts, chunk_entities,<br/>entity_nodes, entity_comention,<br/>epochs, redirects")] -->|"one snapshot read"| W["analytics-worker<br/>in-memory projection"]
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
| AN-1 | Build the supergraph over the active concepts of the newest epoch from one consistent read, bounded by that epoch's batch (section 7.2; PL-54). | Intended (proposal §4) |
| AN-2 | Edge weight: `w(u,v) = λ_sem · m(u,v) · cos(c_u, c_v) + λ_ent · Σ_{a ∈ A(u) ∩ A(v)} idf(a) · min(f_{u,a}, f_{v,a}) / sqrt(|A(u)| · |A(v)|)`. [Proposed, PL-129] Under a profile's `entity_term` the sum is replaced by `rho · s(u,v)`, the term below the terms' table. | Intended (proposal §4) |
| AN-3 | Detect communities with a method that guarantees connected communities and accepts a resolution parameter. | Intended (proposal §4: Leiden) |
| AN-4 | Produce a hierarchy of at least two levels above concepts. | Intended (proposal §4) |
| AN-5 | Start from the previous run's partition when one exists. | Intended (proposal §4, "warm start") |
| AN-6 | Match communities to the previous run by Jaccard overlap and record lineage events. | Intended (proposal §4) |
| AN-7 | Keep `community_id` across runs for a continuing community. | Intended (proposal §4) |
| AN-8 | Keep the previous run current until the new run has been written completely. | Proposed |
| AN-9 | Publish the supergraph edges and the aggregated edges between communities for navigation. | Proposed |
| AN-10 | Compute topology health markers for each graph layer at the run's epoch: the markers of section 7.4, the structural layer's reproducing the prototype's (PL-56). | Existing (marker definitions) / Proposed (placement) |
| AN-11 | Be deterministic for a fixed input, profile and seed. | Proposed |

Terms of AN-2:

| Symbol | Definition | Source contract |
|---|---|---|
| `cos(c_u, c_v)` | the cosine of the two concepts' centroids, which a related pair records as its weight, in single precision ([04 §5](04-graph-ssd.md#5-data-model-and-persistence)); the export reads it there and reads no centroid (PL-68) | `graph_api.concept_related_v1` |
| `m(u,v)` | 1 if `u` and `v` are related (mutual nearest neighbours), else 0 | `graph_api.concept_related_v1` |
| `A(u)` | bridging anchors mentioned by the chunks of `u` | `chunk_concepts_v1` joined with `chunk_entities_v1` (`link_type = mention`) and `entity_nodes_v1` (`anchor_status = bridging`) |
| `f_{u,a}` | number of chunks of `u` that mention `a` | the same join, aggregated |
| `idf(a)` | `log(1 + N / degree(a))` | `entity_nodes_v1.specificity` |

[Proposed, PL-54] A pair of concepts is an edge of the supergraph when its combined weight `w(u,v)` is positive; a pair
of weight 0 is no edge. The two terms are kept apart on the edge (`w_semantic`, `w_entity`).

[Proposed, PL-129] **The entity term under `entity_term`.** The kernel `lift` reads every anchor of two chunks or more,
bridging and hub alike, with no upper bound on its chunks: its weight leaves an anchor as frequent in a concept as in
the corpus at 0 by itself. In the frame of `peers` mutual neighbours it keeps a pair when each concept is among the
other's `peers` strongest, as the growth engine keeps its related pairs:

```
t(u,a) = f~ · max(0, ln(f~ · N / d_a))                      f~ = f_{u,a} / M_u
s(u,v) = <t_u, t_v> / sqrt((|t_u|² + τ²)(|t_v|² + τ²))      u ≠ v, kept in the mutual frame
w(u,v) = λ_sem · m(u,v) · cos(c_u, c_v) + λ_ent · rho · s(u,v)
rho    = (μ_sem / μ_ent) · min(1, reach / 0.5)
```

| Symbol | Definition | Over |
|---|---|---|
| `M_u` | the chunks of `u` at the epoch, each once | `chunk_concepts_v1`, bounded as the frequency table is |
| `N`, `d_a` | the corpus's current chunks; the chunks that mention `a` (`mention_degree`); `N` is the integer `expm1(idf(a)) · d_a`, since `idf(a) = ln(1 + N / d_a)` | `entity_nodes_v1` |
| `τ²` | the median `|t_u|²` | the concepts that share an anchor of positive weight with another, before the frame |
| `μ_ent`, `reach` | the kept weight a concept; the share of the exported concepts that keep a pair | the concepts that keep a pair, after the frame |
| `μ_sem` | `λ_sem` times the semantic weight a concept, `Σ cos / K` | all `K` exported concepts |

Of equal weights the higher concept is taken. `rho` puts the term at about the share `λ_ent / (1 + λ_ent)` of a
concept's weight while it reaches half the concepts or more, and fades below that; a term that keeps no pair has `rho`
0, and the edges are the semantic ones. `rho` is 0 too, so the term gives no edge at any `λ_ent`, where `μ_sem` is 0:
with `λ_sem` 0 or no related pair. With `λ_ent` 0 a run does not compute the term, which would add no edge, and writes
none of its markers (section 7.4).

### 3.1 Analytics profile

| Parameter | Meaning | Value |
|---|---|---|
| `lambda_sem`, `lambda_ent` | weights of the two terms | Open: the proposal gives the formula without values |
| `min_edge_weight`, `max_edges_per_concept` | sparsification of the supergraph | Proposed; not built: a profile that sets either is refused until a measured edge count asks for sparsification (PL-54) |
| `method` | community detection method and quality function | Intended: Leiden with the configuration-model quality function and a resolution parameter (`leiden`) |
| `hierarchy` | how L2 is obtained: a second detection on the aggregated graph with its own resolution, or the method's own aggregation levels | Proposed: `aggregate`, the second detection, is the one value this version accepts (PL-54); the proposal names both |
| `resolution_l1`, `resolution_l2` | resolution per level | Open; to calibrate against the level sizes wanted for the map |
| `max_share_l2` | the largest share of the memberships (a community's concepts' member counts summed) one level-2 community may hold: over it, level 2 is detected again at higher resolutions (section 7.2, step 5) | [Proposed, PL-124] in (0, 1], and may be left out: level 2 is then one detection at `resolution_l2`, as it is when `resolution_l2` is 1 or more, where no higher resolution is tried |
| `reference_concepts`, `max_factor_l2` | the map's width, in exported concepts, that the resolutions are set for, and the most level 2's resolution may be multiplied on a wider map: on K concepts level 1 is detected at `resolution_l1` times `max(1, K / reference_concepts)`, level 2 at `resolution_l2` times that factor capped at `max_factor_l2`, and `max_share_l2` is divided by the square root of level 2's factor (section 7.2, steps 4 and 5) | [Proposed, PL-128] a positive count and at least 1; either may be left out: without `reference_concepts` both levels are detected at their resolutions and held to `max_share_l2`, and without `max_factor_l2` level 2's factor is level 1's |
| `entity_term` | the entity term's kernel, `lift`, and its frame, `peers` mutual neighbours, in place of AN-2's sum; `lambda_ent` is then the weight on the scale `rho` (section 3) | [Proposed, PL-129] an object of the two, `peers` a positive count; may be left out: the entity term is AN-2's sum over the bridging anchors |
| `warm_start` | start from the previous partition | true |
| `seed` | random seed | fixed per profile; an integer from 0 below 2^63, the library's range (PL-69) |
| `lineage.theta` | Jaccard threshold for a continuation | Intended: in 0.4–0.5 (proposal §4) |
| `lineage.size_change` | relative size change that makes a continuation an expansion or a contraction | Open; unset, no expansion or contraction is recorded |
| `lineage.containment` | share of a community that must move into another for a merge or a split to be recorded | Open; unset, no merge or split is recorded |

[Existing] The prototype detects communities only as a health marker: networkx Louvain on the entity co-mention graph,
default resolution, seed 42 (`v4_entity_bridges/health.py`, `entity_markers`). No value above can be carried over from
it. The structural layer's modularity marker is computed the same way, and the detection library is not run on that
graph (section 7.4; PL-56). The model stack's default, `multilingual`, has its values from experiments on labelled sets
(PL-121, PL-123 to PL-129; below); the level sizes wanted for the map are still the owner's to name (A-2).

[Proposed, PL-54] **Shape.** A profile's configuration is one JSON object whose keys are the parameters above, with
`lineage` as a nested object. The demo profile:

```json
{"lambda_sem": 1, "lambda_ent": 0.5, "method": "leiden", "hierarchy": "aggregate",
 "resolution_l1": 1, "resolution_l2": 0.5, "warm_start": true, "seed": 42,
 "lineage": {"theta": 0.5, "containment": 0.5, "size_change": 0.25}}
```

`lineage.containment` and `lineage.size_change` may each be left out; the table above says what lineage then records.

**[Proposed, PL-54] Demo profile, uncalibrated.** Until the calibration study is done, M-demo runs on the `demo`
profile, which starts from these values:

| Parameter | Value | Why |
|---|---|---|
| `lambda_sem`, `lambda_ent` | 1, 0.5 | both terms. With `lambda_ent` 0 the supergraph is the related-pairs graph alone; no community spans two of its components (section 10, criterion 2), so every component, an isolated concept included, is at least one community of its own at both levels |
| `hierarchy` | `aggregate` | it needs only the aggregated graph, which the run builds anyway (`community_edges`) |
| `resolution_l1` | 1 | the quality function's own default, at which it is modularity; the prototype's Louvain also runs at its default |
| `resolution_l2` | 0.5 | below level 1's. A second detection at level 1's resolution finds nothing to merge, since the first is already stable against merging its own communities, so level 2 would repeat level 1. [Proposed, PL-77] The owner's pick from the Stage 6 grid (2026-12-08); it started at 0.25, which put 364 of the reference corpus's 387 concepts in one level-2 community |
| `warm_start`, `seed` | true, 42 | a start from the previous run and a fixed seed (AN-5, AN-11) |
| `lineage.theta` | 0.5 | in the proposal's range |
| `lineage.containment` | 0.5 | most of a community's concepts. Unset, a merge or a split shows as a death and a birth, and the retired community names no successor |
| `lineage.size_change` | 0.25 | a continuation that grows or shrinks by more than a quarter of its concepts is recorded as an expansion or a contraction |

**[Proposed, PL-121] Multilingual profile.** The service's `live.json`, registered at start beside `profiles.json` as
the graph service's is, holds `multilingual`, the model stack's default
([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)):
the demo profile with `lambda_ent` 0, `resolution_l1` 2 and `resolution_l2` 0.25, chosen with the multilingual growth
profiles on a labelled set of three languages ([04 §3.3](04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model),
step 3c; [report](../../reports/multilingual-topology-experiments.md)). On vectors centred by script the entity term moved no grouping by language (level 1's
agreement with the languages stayed near 0.01 at every weight) and merged level 2 across topics (Qwen3's level-2
agreement with the topics 0.64 at weight 0, 0.39–0.49 above it), and a name-layer term did the same; the two
resolutions were the shape step's choice for both models. [Proposed, PL-124] It also sets `max_share_l2` 0.5. On
corpora whose subjects are not strongly separated, level 2 at 0.25 joined most level-1 communities into one: 76–84 %
of the memberships on the demonstration's titles, all of them on 250 random articles in three languages. Under the
bound no level-2 community held over half on any of them; it cannot split what no resolution up to 1 splits, such as
a level-1 community that holds over half alone. On the calibration graphs it moved the 2 of 12 maps over half and
passed every rule; fixed resolutions of 0.5 to 1 raised level 2's agreement with the topics more, but broke the level-1
to level-2 ratio
([report](../../reports/domain-balance-experiments.md)). [Proposed, PL-128] It also sets `reference_concepts` 246, the
median concepts of the scale rehearsal's calibration graphs, and `max_factor_l2` 10. At fixed resolutions level 2
merged as the map widened, to 5–7 communities on 36 topics against a range of 8–70. On the rehearsal's saved graphs
this detection gives the rehearsal's points at `p` 1 with the narrowing bound at every seed, and is ready wherever
today's is: on the hold-out sets, at every earlier quarter of the two widest growths and on the Gemini sets. On 36
topics (470–512 concepts, factors 1.9–2.1) level 2 holds 9–11 communities, its agreement with the topics rises from
0.322 to 0.419 and its largest share falls from 0.45 to 0.26 (medians; [plan](../../plans/scale-mechanisms.md),
[rehearsal](../../reports/scale-rehearsal-experiments.md)). On the live gate's graphs of the same corpus level 2 holds
8–10 communities, and on 24 held-out topics and on the 36 topics' Cyrillic texts it stays under its range, as with
today's detection ([report](../../reports/scale-mechanisms.md)). The cap is the identity on every measured graph. It
stops level 2's factor at about 2,500 concepts, which bounds level 2's resolution, not its count: at a fixed resolution
the count keeps growing with the map, and past the map's 200 nodes the map shows the 200 largest. Nothing was measured
past 512 concepts (PL-128's caveats). [Proposed, PL-129] It also sets `entity_term` `lift` with 25 peers, at
`lambda_ent` 0: no edge changes, and a run computes nothing of the term while its weight is 0 (section 3). The
milestone's live gate found no weight above 0 that holds: on the 36-topic corpus every weight from 0.05 to 0.20 merged
level 2 under its range at one growth seed or more, so the weight stays 0 ([report](../../reports/scale-mechanisms.md)).
On the rehearsal's graphs AN-2's sum was less topical and denser than the semantic term, and its edges grew with the
map, from 33 a concept on `cal` to 75 on `w24`; `lift` in the mutual frame came nearest the round's rules, at about 8
edges a concept at every width and depth
([plan](../../plans/scale-mechanisms.md), [rehearsal](../../reports/scale-rehearsal-experiments.md)).
With `lambda_ent` 0 every component of the related-pairs
graph is at least one community; on the set the largest held 99–100 % of the concepts. The demo profile stays the
reference corpus's and the stub stack's.

`method` is as in the table above. These are starting values, not a calibration, and no gate is measured on them. The
values this table held before (weights 1 and 0, both resolutions 1, both lineage thresholds unset) cannot serve: the
top level would hold at least one community per component of the related-pairs graph, level 2 would repeat level 1,
and a merge or a split would name no successor. The Stage 6 gate reports components, isolated concepts, edges by term
and level sizes for these values and for a grid of entity weights and level-2 resolutions around them, computed
offline from one export; the owner confirms the default or picks another row of the grid, and may change the two
lineage thresholds, before Stage 9 builds a map on it ([12](../12-implementation-roadmap.md#stage-6-communities)).
[Proposed, PL-77] At the Stage 7 gate (2026-12-08) the owner picked entity weight 0.5 and level-2 resolution 0.5, and
kept the lineage thresholds; the table holds the pick. The calibrated profile replaces the demo profile through a
`reanalyse` campaign.

A profile without `lineage.containment` and `lineage.size_change` records continuation, birth and death only: a
merged or split community shows as retired, and its successor as a birth. A test profile keeps that behaviour.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Memory and time grow with the number of concepts and supergraph edges, not with the number of chunks: the chunk-level joins are aggregated in the database before export. Runs are coalesced: a newer epoch raises the queued run instead of adding one ([09 §6.1](../infrastructure/09-orchestration-messaging-ssd.md#61-trigger-rules)). |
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
| `run_communities` | (`run_id`, `community_id`) | `level`, `parent_id`, `size` (concepts), `memberships` (the sum of its concepts' member counts: a chunk in several of them counts in each; PL-52) |
| `community_members` | (`run_id`, `concept_id`) | `community_id` (level 1) |
| `community_edges` | (`run_id`, `level`, `community_lo`, `community_hi`) | `weight` (sum of supergraph weights across the cut) |
| `lineage` | (`run_id`, `ordinal`) | `level`, `event`, `from_ids`, `to_ids`, `jaccard` |
| `health_reports` | (`run_id`, `layer`, `marker`) | `value` |

Notes:

- `communities` holds identity; `run_communities` holds what a community was in one run. The read contract
  `communities_v1` left-joins identity with each kept run's facts, `size` and `memberships` among them (PL-52), so a
  community whose runs were all pruned still appears once, with its status and no run. `memberships` is named for
  what it counts: a membership, not a distinct chunk, as `member_count` in
  [04 §5](04-graph-ssd.md#5-data-model-and-persistence). Every per-run contract carries `run_id`; a consumer
  names the run it reads (the run of its job, or the run `navigation` serves) instead of following `current_run`,
  which can move while a job is running ([10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts),
  rule 5).
- The run key has no `campaign_id`: a `reanalyse` campaign runs under a new `analytics_profile`, which already makes
  the key new, and a repeat on the same epoch and profile should return the existing run.
- [Proposed, PL-54] Per-run tables are plain tables, not partitioned: a partition per run needs DDL at run time, which
  arrives with Stage 5, for ingestion too. The write of a run (section 7.2, step 8) deletes the rows of
  `supergraph_edges`, `run_communities`, `community_members`, `community_edges` and `health_reports` of every run but
  the new current run and the `IG_ANALYTICS_KEEP_RUNS` most recent earlier runs (default 3). `runs`, `communities` and
  `lineage` keep every row, so that an old `community_id` always resolves to a status and to its successors. A consumer
  that names a pruned run finds no rows: a community-passport job then completes without work, and the map answers as
  for a corpus without a served run ([07 §7.1](07-navigation-ssd.md#71-which-run-is-on-the-map)). Partitions replace
  the `DELETE` when a run's rows are too many to delete in the write.
- [Proposed, PL-80] Beside the keys, the tables have the indexes that navigation's reads of the served run use
  (migration 0033): `run_communities` by `community_id` (a community's rows in every kept run) and by (`run_id`,
  `parent_id`) (a community's children), `community_members` by (`run_id`, `community_id`), `supergraph_edges` by
  (`run_id`, `concept_hi`) and `community_edges` by (`run_id`, `level`, `community_hi`) (`BRIDGES` from the higher
  end), and a GIN index on `lineage.from_ids` (the event that ended a community).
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
| reads | `graph_api.epochs_v1`, `concepts_v1`, `concept_related_v1`, `chunk_concepts_v1`, `chunk_entities_v1`, `entity_nodes_v1`, `concept_redirects_v1`, `entity_comention_v1`, `growth_runs_v1` | in one `REPEATABLE READ` transaction. `concept_redirects_v1` maps the previous run's concepts (section 7.2, step 4; section 7.3), `entity_comention_v1` gives the structural health markers and `growth_runs_v1` the latent layer's centring markers (section 7.4). Not `epoch_changes_v1`: a run reads the whole graph, not its changes (PL-52) |
| publishes | `analytics_api.runs_v1`, `communities_v1`, `community_members_v1`, `community_edges_v1`, `supergraph_edges_v1`, `lineage_v1`, `health_reports_v1` | [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) |

`based_on_epoch` is the newest epoch visible in the run's read transaction, which may be newer than the epoch in the
job's scope. It is a lower bound in the sense of [04 §6](04-graph-ssd.md#6-interfaces-and-contracts): the export leaves
out every row newer than that epoch's batch (section 7.2, step 2), and the values the graph changes in place are the
newest (PL-54).

Errors: [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model). [Proposed, PL-54] No run time limit
is set before Stage 5 measures run time; the export's statement timeout (`IG_ANALYTICS_EXPORT_TIMEOUT`) bounds the
read. Once a limit is set, a run that exceeds it fails with `retryable = false`: the input has not changed, so a repeat
would fail again. A run stopped by its memory limit is seen as a lost lease and is retried within the job type's
`max_attempts`; after that the operator raises the limit or changes the profile.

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

[Proposed, PL-106] A run begins when the coordinator's run policy asks for one
([09 §6.2](../infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy)): every epoch asks, and the
coalescing keeps one run running and one queued on the newest epoch, so the map follows the first epoch and may skip
epochs.

### 7.2 Steps of a run

| Step | Action |
|---|---|
| 1. Open | Create the run row (`running`) for the job's `job_id`, or reopen the job's existing row. |
| 2. Export | First the newest epoch and a succeeded run on it under the job's profile: if one exists, a `READ COMMITTED` transaction deletes this row and completes the job with that run (`complete_job` appends events, which needs a snapshot newer than its lock, [09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service)). Otherwise, in one `REPEATABLE READ` transaction: the newest epoch again, recorded as the run's `based_on_epoch` (an epoch published since the check is the export's, PL-71); active concepts with member counts (PL-68); `RELATED_TO` pairs with weights; the concept–anchor frequency table `(concept_id, entity_id, f)`, aggregated in the database; anchor specificities; the co-mention pairs of the structural health markers (PL-56). [Proposed, PL-129] Under the profile's `entity_term` above `lambda_ent` 0, the frequency table holds the hub anchors too, with every held anchor's `mention_degree`, and each concept's chunks are counted. Every statement is bounded by the epoch's batch, as stated below the table (PL-54). |
| 3. Supergraph | Semantic term for related pairs. Entity term for every pair of concepts that share at least one bridging anchor: computed anchor by anchor, so the cost per anchor is bounded by the square of the number of concepts holding it, and that number is bounded by the anchor cap. [Proposed, PL-129] Under `entity_term` above `lambda_ent` 0, the term of section 3 instead: the profiles are a sparse matrix of concepts by anchors, whose product with itself is taken a block of concepts at a time, each block keeping its concepts' `peers` strongest before the next is computed, so the memory holds the positive holdings (about 50 bytes each, with their matrix) and a block by the concepts, never the concepts squared; its time follows the pairs that share an anchor, near the concepts squared where hub anchors reach most of them. Combine; a pair of positive combined weight is an edge. Nothing is sparsified: a profile that sets sparsification is refused (section 3.1; PL-54). |
| 4. Level 1 | Detect communities on the supergraph at `resolution_l1`, [Proposed, PL-128] times the map's factor where the profile sets `reference_concepts` (section 3.1). With `warm_start`, the initial partition is defined on concepts (PL-55): a concept starts in the level-1 community it had in the previous run, the successor of a redirected concept in its predecessor's (`concept_redirects_v1`), and a new concept alone. A concept that several redirected concepts end at, and that had no community of its own, starts in the one that held the most of them, a tie to the lower `community_id` (PL-69). |
| 5. Level 2 | Aggregate the supergraph by level-1 community (`community_edges`, level 1) and detect again at `resolution_l2` (`hierarchy = aggregate`; PL-54), [Proposed, PL-128] times level 2's factor where the profile sets `reference_concepts`. With `warm_start`, a level-1 community starts in the previous run's level-2 community that held the most of its concepts (a tie to the lower `community_id`), and alone when none of its concepts had one; this start is defined on concepts too, so level 2 needs no lineage (PL-55). [Proposed, PL-124] Under `max_share_l2` (over the square root of level 2's factor, PL-128), while the largest level-2 community holds more than that share of the memberships, level 2 is detected again at every 0.05 above `resolution_l2` up to 1, in the profile's units and each times the factor, each detection from the same start; the first within the share is level 2. When none is, as where one level-1 community holds over the share alone, level 2 is the first of those whose largest community holds the least. The search ends at 1 in the profile's units, level 2's factor in the library's: at factor 1, two communities stay joined there only where the weight between them is above what chance gives them. From a search's result as the start, a lower resolution can be within the share; so with `warm_start` a search that went past `resolution_l2` is repeated from its result until a result comes again; of the rounds since it came first, the one whose largest community holds the least, then at the lowest resolution, is kept, and the next run on an unchanged graph, which starts there, keeps it too (section 10, stability). The resolution kept, in the profile's units, is the health report's `resolution_l2`, beside the two factors and the bound (section 7.4). Aggregate once more for `community_edges`, level 2. |
| 6. Lineage | Section 7.3, for each level. |
| 7. Health | Section 7.4. |
| 8. Write | In one transaction: per-run rows, new `communities` rows and status changes, `lineage`, the run's `metrics`, `status = succeeded`, the previous run `superseded`, `current_run` switched, the rows of runs beyond those kept deleted (section 5; PL-54); append `analytics.run.completed.v1`; complete the job. |

[Proposed, PL-54] **The export's bound.** Let `B` be the `through_batch_seq` of `based_on_epoch`. The latent layer
may apply batch `B + 1` before the epoch of `B` is published, so the graph can already hold rows of a later batch. The
export leaves out what is newer than `B`: a concept created after it (`created_batch_seq`), a
membership assigned after it (`assigned_batch_seq`), a chunk sealed after it (the latent layer assigns a chunk's
memberships in the batch that adds it, so the membership bound leaves the chunk out), and a related pair with an end
outside the exported concepts. A chunk counts as current when it was not retired at or before `B`, the test the entity
service's resolution already applies: a chunk that a sealed batch after `B` retires still counts until a layer
applies that batch. Once the latent layer has, the chunk has no membership left to read, and once the structural
layer has, no mention. Since the latent layer has applied `B`, the membership bound applies this test, and the export
reads no chunk (PL-68). A concept of a batch after `B` has no structural links and no passport yet, which is why it
stays out. Values the graph changes in place (related-pair weights, statuses, member counts, degrees, specificities,
co-mention pairs) cannot be cut and are the newest: that is the lower bound of
[04 §6](04-graph-ssd.md#6-interfaces-and-contracts).

If no previous run exists, or `warm_start` is false, steps 4 and 5 start from singletons; without a previous run step 6
records every community as a `birth`.

[Proposed, PL-69] At either level, the start's communities and the library's result are cut into their connected
parts (criterion 2). The library moves a node only for a gain above its rounding threshold, so a part joined to the
rest of its community by nothing (a node without an edge) or by weights too small to move it would stay where it
started. The library runs until an iteration changes nothing, but started again from its result with the same seed
it visits the nodes in another order and can still raise the quality. Each level is therefore started again while
the library gains more than a billionth of the edges' total weight, and then its start is kept. The quality grows by
more than that at every restart, so the restarts end, also on graphs whose exact ties would let the library go round
partitions of equal quality; on generated graphs both levels take at most six calls. A run on an unchanged graph,
started from the kept partition, returns it, as the stability row of section 10 asks.

After a `regrow` of the latent layer, concept ids are new and no redirect connects them to the old ones. The run then
has no usable predecessor: all communities are births and the old ones are retired. This is stated to the operator in
the campaign description ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)).

### 7.3 Lineage matching

For a level, let `C` range over the communities found in this run and `F` over the communities of the previous run,
both as sets of concepts. Level 2 is matched on its concepts, not on its level-1 children (PL-55). A previous concept
is replaced by its successors in `concept_redirects_v1` (a split concept by all of them, a chain followed to its end).
`J(C, F) = |C ∩ F| / |C ∪ F|`.

| Event | Rule | Identifier | `from_ids` → `to_ids` |
|---|---|---|---|
| `continuation` | `C` and `F` are each other's best match and `J > lineage.theta` | `C` takes `F`'s `community_id` | `[F]` → `[F]` |
| `expansion` / `contraction` | a continuation whose number of concepts grew (an expansion) or shrank (a contraction) by more than `lineage.size_change` times `F`'s | kept; this row replaces the continuation's | `[F]` → `[F]` |
| `merge` | `C` is not a continuation, and two or more previous communities not yet placed each have at least `lineage.containment` of their concepts in `C` | new id; the predecessors become `merged` | the predecessors → `[C]` |
| `split` | `F` is not yet placed, and two or more current communities not yet placed each have at least `lineage.containment` of their concepts from `F` | new ids; `F` becomes `split` | `[F]` → the successors |
| `birth` | `C` has no predecessor by the rules above | new id | `[]` → `[C]` |
| `death` | `F` has no successor by the rules above | `F` becomes `retired` | `[F]` → `[]` |

[Proposed, PL-55] One row per event: a merge is one row with all its predecessors, a split one row with all its
successors. `from_ids` and `to_ids` are set for every event, empty where the event has no side; `jaccard` is `J(C, F)`
for the three continuing events and null for the others. The rules apply in the table's order, and a community placed
by an earlier rule is not considered by a later one, so every community of either run is in exactly one row of its
level. Ties go to the higher `J`, then to the lower `community_id`; a community of this run, which has no identifier
yet, is ranked by the lowest `concept_id` it holds. The same order decides a community that two rows could take.
Without `lineage.size_change` no expansion or contraction is recorded, and without `lineage.containment` no merge or
split (section 3.1).

An `expansion` or a `contraction` is a continuation: the community keeps its identifier. The continuation share of a
level is the number of the previous run's communities that kept their identifier (continuation, expansion and
contraction rows) over the number of the previous run's communities of that level (PL-55).

Only candidate pairs that share a concept are compared (an inverted index from concept to previous community), so the
cost follows the number of concepts.

[Intended] The proposal defines the Jaccard test and the event names (§4). The containment rule for merges and splits,
the rows and the tie-breaking are [Proposed] here, because the proposal does not define them.

### 7.4 Health reports

Markers per layer, computed on the exported projection.

[Proposed, PL-56] Each marker is one row of `health_reports` (`layer`, `marker`, `value`). A count is an integer; a
component counts an isolated node as one of its own.

| `layer` | Node set and edges | Prototype source |
|---|---|---|
| `latent` | the exported concepts; their related pairs | `DualGraph.counts`; `concept_markers` |
| `structural` | the bridging anchors (`anchor_status = bridging`), isolated ones included; the co-mention pairs between them (`entity_comention_v1`). This is the co-mention graph as the prototype builds it | `entity_markers` |
| `supergraph` | the exported concepts; the supergraph's edges (section 3) | new |

| `layer` | `marker` | Unit | Definition | Against the reference |
|---|---|---|---|---|
| `latent` | `concepts`, `related_edges` | count | nodes, edges | — |
| `latent` | `isolated_concepts`, `components`, `giant_component`, `degree_max` | count | nodes without an edge; connected components; nodes of the largest component; the largest degree | — |
| `latent` | `centring_prior_weight`, `centring_pending_drift`, `centring_shift_count` | share, 0 to 1; distance; count | [Proposed, PL-131] under adaptive centring only ([04 §3.3](04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model), step 3c): the largest weight the profile's mean keeps in a script's target, `N0 / (N0 + n)`; the largest distance of a target from its active mean that the last batch left below `eps`; how many times the run's means moved. Read from `graph_api.growth_runs_v1` for the run's epoch's growth run in the export's snapshot; none when that run is no longer the active one (a regrow switched it out) | — |
| `structural` | `bridging_anchors`, `comention_edges` | count | nodes, edges | equal |
| `structural` | `isolated_anchors`, `components`, `giant_component`, `degree_max` | count | as in `latent` | equal |
| `structural` | `clustering` | coefficient, 0 to 1 | the mean local clustering coefficient over every node, a node of degree below 2 counting 0 (networkx `average_clustering`) | within 0.01 |
| `structural` | `modularity` | score, −0.5 to 1 | the modularity of the partition networkx's Louvain finds on the co-mention graph at its default resolution with seed 42, as the prototype computes it | within 0.01 |
| `supergraph` | `edges`, `edges_semantic`, `edges_entity` | count | edges; edges with a positive semantic term; edges with a positive entity term (an edge can have both) | — |
| `supergraph` | `isolated_concepts`, `components` | count | as in `latent` | — |
| `supergraph` | `communities_l1`, `communities_l2`, `size_max_l1`, `size_max_l2` | count | communities of each level; concepts in the level's largest community | — |
| `supergraph` | `share_max_l1`, `share_max_l2` | share, 0 to 1 | the memberships of the level's community that holds the most of them, over all memberships; `share_bound_l2` bounds the second (`max_share_l2`, narrowed by level 2's factor; PL-124, PL-128), and a second above it, where the profile sets it, means that no resolution up to 1 in the profile's units brought level 2 within it | — |
| `supergraph` | `resolution_l2` | resolution | the resolution level 2 was detected at, in the profile's units: the profile's `resolution_l2`, or the higher one the share bound kept (section 7.2, step 5; PL-124) | — |
| `supergraph` | `resolution_factor_l1`, `resolution_factor_l2`, `share_bound_l2` | factor; share, 0 to 1 | [Proposed, PL-128] what each level's resolution was multiplied by (1 without `reference_concepts`), and the share level 2 was held to (none without `max_share_l2`) (section 3.1) | — |
| `supergraph` | `entity_rho`, `entity_reach`, `entity_share` | scale; share, 0 to 1; share, 0 to 1 | [Proposed, PL-129] under `entity_term` above `lambda_ent` 0 only: the scale `rho` the term's weight takes, the share of the exported concepts its pairs link, and the entity term's share of the edges' combined weight (section 3) | — |
| `supergraph` | `modularity_l1`, `modularity_l2` | score, −0.5 to 1 | the weighted modularity at resolution 1 of the level's partition, level 2 taken by its concepts | — |

[Proposed, PL-56] **The reference.** `tools/parity` captures the structural markers from the prototype's structural
layer of the reference corpus into `fixtures/reference/health.json`: each marker's value with its definition, its node
set and the version of the library that computed it. Counts and the degree maximum must equal the reference;
`clustering` and `modularity` must agree within 0.01, absolute. Clustering does not depend on the order of the nodes,
so a larger difference in it means the graphs differ. Louvain's result does depend on the order in which it visits
the nodes and each node's neighbours: the service adds both in order, so its result does not depend on the order of
the export's rows (AN-11), while the prototype's co-mention matrix leaves each row's neighbours unsorted; that is what
the tolerance absorbs. The detection library
is not run on the co-mention graph. If the service's library version and the capture's disagree beyond the tolerance,
the disagreement is reported to the owner as a PL row, not tuned away.

Markers that compare communities or anchors with article labels (`NMI(communities, labels)`, purity, the label-spanning
and cross-label shares) are not computed here: the production corpus has no labels.

### 7.5 Idempotency and recovery

A repeated job finds its own row by `job_id`, or a succeeded run for the same epoch and profile, and returns it. A
crashed run leaves a `running` row whose job lease expires; the retried job reuses the row and restarts from step 2.
Step 8 enforces the unique key among succeeded runs. Nothing is visible to readers
before step 8 commits.

[Proposed, PL-70] An attempt whose lease ran out may still be computing while another attempt of its job runs, or
after that one has completed the run. An attempt checks its lease before each step and stops when the heartbeat has
found it gone. Step 8 locks the run's row first and stops, as on a lost lease, when another attempt has completed the
run (the row is `succeeded`, or gone); a row a late attempt marked `failed` meanwhile does not stop it, since
`complete_job` refuses an attempt that no longer holds the job. A failure marks the row `failed` only while it is
`running`. Step 2 reads the newest epoch before the export, and a job that finds a succeeded run on it under its
profile completes with that run's `analytics.run.completed.v1` again, its payload rebuilt from the run's `metrics`;
a job that event triggers has the key of the run, so it is enqueued once. `runs.metrics` holds the supergraph's
health markers (section 7.4), the number of concepts, the event's communities per level and lineage counts,
`changed` (the share of the previous run's concepts not wholly in their level-1 community's continuation, a concept
followed through its redirects: 1 after a `regrow`; null when the previous run held no concept, or without one), the
seconds of each step and the process's peak resident memory, which bounds the run's.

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
| Runtime | CPU container with a memory limit sized from measurement; no GPU. The detection library holds the interpreter lock while it optimises a partition, so the worker's heartbeat waits for a detection: 0.14 s on the reference corpus. Stage 5 measures detection on its corpora and, before a detection nears the job type's lease, runs it in a child process or sets the lease (PL-71) |
| Replicas | one is enough; more only to serve several corpora at once |
| Configuration | `IG_DATABASE_URL` (role `analytics`), `IG_ANALYTICS_HTTP_HOST`, `IG_ANALYTICS_HTTP_PORT` (`/health`, `/ready`, `/metrics`; loopback and 8085 by default; PL-67), `IG_ANALYTICS_MEMORY_LIMIT` (the container's limit; the detection library runs on one thread, so there is no thread setting, PL-69), `IG_ANALYTICS_POLL_SECONDS` (the worker's poll interval; default 1), `IG_ANALYTICS_EXPORT_TIMEOUT` (the export's statement timeout; default 300 s, PL-70), `IG_ANALYTICS_KEEP_RUNS` (earlier runs whose rows are kept beside the current one; default 3). No run time limit before Stage 5 measures run time (PL-54) |
| Run policy | owned by the coordinator: `analytics.min_epochs_between_runs`, `analytics.changed_fraction` ([09 §6.2](../infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy)) |
| Secrets | database credential (role `analytics`) |
| External dependencies | PostgreSQL |
| Health | `/ready` when the database is reachable and at the release's last migration or beyond; a database out of reach when the process starts, as it registers the service's profile set (09 §3.1), ends the process, which its restart policy starts again (PL-67) |

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | the weight formula on hand-computed cases, both terms, and a pair of weight 0 that is no edge; lineage rules on constructed partitions (one case per event type, plus ties), under the demo profile and under a profile without the two lineage thresholds; the supergraph's health markers on hand-made graphs |
| Integration | a failed run leaves the previous run current; a repeated job returns the same run; per-run rows of pruned runs are gone while identities resolve; a concept, a membership and a chunk of a batch after the epoch's are left out of the export, with every related pair that ends at such a concept, and a chunk that a sealed, not yet applied batch retires still counts (PL-54) |
| Contract | the event and the seven read contracts |
| Determinism | [Proposed, PL-54] the pure steps called twice on one export, the second time with its rows shuffled, give identical membership |
| Stability | a run on an unchanged graph continues every community; [Proposed, PL-124] under `max_share_l2` too, on planted graphs of weak structure where the share bound climbs. [Proposed, PL-53] The continuation share after one added batch (section 7.3) is measured with one job at a time: the reference corpus grown one batch at a time with a run after each, so that consecutive runs are one batch apart; it counts every community that kept its identifier, an `expansion` or a `contraction` included, and the lineage events by type are reported beside it |
| Quality | planted-partition graphs: the planted communities are recovered. The comparison of the reference corpus's level-1 partition with the article labels waits for Stage 5's evaluation harness (outside this service) and is not part of the Stage 6 gate (PL-53) |
| Resilience | [Proposed, PL-53] each process stopped once while a corpus is processed; the result is compared on the graph's counts, one succeeded run on the last epoch, every active concept in one level-1 community and every job succeeded, not on the number of runs or of communities, which depend on timing |
| End-to-end | epochs → run → `analytics.run.completed.v1` → passports and layout follow. [Proposed, PL-53] Epochs published together are covered by one coalesced run, so a gate asks for a succeeded run on the last epoch, not for a run per epoch |

Acceptance criteria:

1. Every active concept of the run's epoch belongs to exactly one level-1 community, and every level-1 community to
   exactly one level-2 community.
2. Every community is connected in the supergraph.
3. A second run on the same epoch and profile changes no `community_id`.
4. After any run, every `community_id` ever published resolves to a status and, if not active, to successors or to
   `retired`.
5. The health report of the reference corpus reproduces the prototype's topology markers for the structural layer
   (clustering 0.49; lac: `docs/v4-entity-bridges/health-markers.md`): against `fixtures/reference/health.json`, the
   counts and the degree maximum equal, `clustering` and `modularity` within 0.01 (section 7.4; PL-56). The
   structural layer is grown in CI from the text-free fixture, so the criterion is checked there.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable | the marker definitions of `v4_entity_bridges/health.py`; nothing else exists |
| Library | the proposal names a parallel C++ implementation with warm start for the first version and a dynamic variant later. Whether the chosen library accepts an initial partition and a resolution parameter together must be verified before it is adopted (A-3). |
| Simplest first version | full detection with warm start on every run. A dynamic (frontier-based) algorithm is justified only if measured run time breaks the run policy. |
| Risk | the two terms of the weight have different scales; without calibration one of them decides the partition. `w_semantic` and `w_entity` are stored separately to make this visible. |
| Risk | warm start trades stability for the chance of staying in a poor partition. A periodic cold run, compared with the warm one by modularity, is a cheap check. |
| Risk | level sizes depend on the resolution values, and the right sizes are a product decision about the map (how many top-level domains a person can read), not a statistical one. [Proposed, PL-124] The share bound of section 7.2, step 5, keeps one top-level domain from holding over half the map wherever a resolution up to 1 can; it does not make a domain one subject, and how many domains the map shows stays that decision. |
| Risk | the entity term can add many weak edges in a corpus with many mid-degree anchors; sparsification parameters are named for that case and refused until a measured edge count asks for them (section 3.1). |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| A-1 | Community detection runs on an in-memory projection in a separate worker, not in the database. | Accepted (2026-12-04): [ADR 0006](../adr/0006-community-detection-on-analytical-projection.md) |
| A-2 | Values of `lambda_sem`, `lambda_ent`, the resolutions, `lineage.size_change`, `lineage.containment`. | Chosen by experiment for new corpora of the model stack: `multilingual` (PL-121, PL-124, PL-128; `lambda_ent` 0, PL-125, PL-129). Open: the wanted level sizes, the owner's, and a check on a scale corpus. How the values came, in order: M-demo uses the demo profile of section 3.1, decided for M-demo only (owner, 2026-12-08, PL-77): weights 1 and 0.5, resolutions 1 and 0.5, `lineage.containment` 0.5, `lineage.size_change` 0.25, the Stage 6 gate's grid row picked from starting values with level-2 resolution 0.25 (PL-54); not a calibration. [Proposed, PL-110] The study runs after the growth calibration of [04 §3.3](04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model), since the level sizes depend on the topology. On the demonstration's corpus a centred Gemini graph gives a readable top level at resolutions 4 and 2, read on one seed's graph (the [report](../../reports/gemini-topology-experiments.md)'s "The map's shape"): an input for the study. The markers of the topology experiments (the giant component's share, the level-2 communities that hold 95 % of the memberships, the level-1 to level-2 ratio, the agreement with the documents) are candidates for the health report of section 7.4 at Stage 5, and are not added now. [Proposed, PL-119] On a labelled three-language set the multilingual experiments measure `lambda_ent`, a name-layer term added to the weight and the resolutions, by each level's agreement with the topics against that with the languages ([plan](../../plans/multilingual-topology-experiments.md)). [Proposed, PL-121] For corpora of several languages those experiments choose the `multilingual` profile (section 3.1; [report](../../reports/multilingual-topology-experiments.md)). [Proposed, PL-123] Whether a small `lambda_ent`, with the resolutions moved to suit it, raises the map's held-out entity cohesion without merging level 2 or moving its grouping toward language was measured by pre-registered experiments on the saved graphs ([plan](../../plans/entity-weight-experiments.md)): no weight passed, and the profile keeps 0 ([report](../../reports/entity-weight-experiments.md)). [Proposed, PL-124] A level 2 whose largest community holds over half the memberships is detected again at higher resolutions (`max_share_l2` 0.5 in `multilingual`): of a bound of 0.4 and fixed higher resolutions, the one change that passed every pre-registered rule on the same graphs; the fixed values raised level 2's agreement with the topics more but broke the level-1 to level-2 ratio ([plan](../../plans/domain-balance-experiments.md), [report](../../reports/domain-balance-experiments.md)). [Proposed, PL-125] `lambda_ent` is picked again with the extractor's `threshold`, under the share bound: on the two selection sets and their Cyrillic twins, a weight is a candidate only where topic agreement and the topic-over-language balance do not fall and its held-out cohesion gain clears the noise measured on the same graphs ([plan](../../plans/joint-calibration-experiments.md)). Run: no candidate, because every weight cost the 8-topic selection set a level-2 community at two seeds of three, and the Cyrillic development twin's cohesion fell at a seed at 17 of 18 points; `lambda_ent` stays 0 ([report](../../reports/joint-calibration-experiments.md)). [Proposed, PL-126] Two values that would follow a map's width are measured on rungs of 4 to 36 topics and at the quarters of a growth: a factor `max(1, (K/k0)^p)` on both resolutions, with a level-2 share bound that narrows with width; and an entity weight `eta` on a scale that follows the semantic term, over four kernels in two frames ([plan](../../plans/scale-rehearsal-experiments.md)); run: the decision rule kept today's resolutions by 0.0001, although `p` 1 lifts a 36-topic map from 16 to 22 level-1 and from 7 to 9 level-2 communities, and no `eta` passed, `lambda_ent` stays 0; `eta·rho` gives the entity share η/(1+η), within 0.02, on every set and kernel ([report](../../reports/scale-rehearsal-experiments.md)). [Proposed, PL-128, PL-129] The owner adopted on 2026-12-18 the factor at `p` 1 on both resolutions, with a level-2 cap of 10 and the narrowing share bound (S1.2), and the entity term `lift` in the mutual frame at `eta·rho`, its `eta` fixed by the milestone's live gate (S1.3, S1.5b; [plan](../../plans/scale-mechanisms.md)). S1.2 built the factor and the bound: `reference_concepts` 246 and `max_factor_l2` 10 in `multilingual` (section 3.1), checked on the rehearsal's saved graphs (PL-128). S1.5b's live gate found no `eta`: at every weight from 0.05 to 0.20 the 36-topic map's level 2 fell under its range at one growth seed or more, and `lambda_ent` stays 0 in `multilingual` (owner, 2026-12-19; [report](../../reports/scale-mechanisms.md)) |
| A-3 | Library choice. | Decided (owner, 2026-12-08): `leidenalg` on `igraph`, GPL-3.0-or-later, the only candidate with connected communities, a resolution parameter, warm start and deterministic seeding together ([stage6-library-check](../../reports/stage6-library-check.md); PL-72) |
| A-4 | **Local selectivity.** [Intended] The proposal (§3) lets an entity that is a hub in the whole corpus keep a bridging role inside one community where it is selective. Applying it in the structural build would make the graph depend on analytics, and analytics on the graph. If adopted, this service computes it as an additional edge set (`local_bridges`: entity, community, chunks) that navigation reads; `anchor_status` in `graph` does not change. | Open; not in the first version. Needed: evidence that hubs carry useful bridges inside communities. |
| A-5 | More than two levels above concepts. | Proposed: two, as the proposal; the tables do not limit the number |
| A-6 | Run cadence: after every epoch (the proposal) or by policy. | Proposed: by policy, coalesced. Until run time is measured, the policy runs after every epoch (`analytics.min_epochs_between_runs = 1`, [09 §6.2](../infrastructure/09-orchestration-messaging-ssd.md#62-analytics-run-policy)), coalesced to one run running and one queued on the newest epoch (PL-106, which lifts PL-100's wait for the newest sealed batch); the thresholds are revised after measuring |
| A-7 | Communities for the structural layer alone (the prototype's co-mention communities align better with article fields than `RELATED_TO`'s). | Not planned: the supergraph's entity term carries that signal; revisit if calibration shows it lost |
