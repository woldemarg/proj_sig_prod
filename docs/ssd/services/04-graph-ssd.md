# 04. Knowledge Graph Construction and Enrichment Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `graph` |
| **Deployables** | `graph-latent`, `graph-epochs` (publishes epochs), `graph-structural` (each: one active job per corpus) |
| **Schema** | `graph`; read contracts in `graph_api` |
| **Decision record** | [ADR 0005](../adr/0005-dual-graph-ownership-and-incremental-construction.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** The product is a dual graph over one set of passages: a latent layer of concepts grown from the
embedding space and a structural layer of entities named in the text. They are one consistency boundary: a reader must
see both layers built from the same batches. This service owns that graph and states when it is consistent.

**Responsible for**

- The latent layer: concepts (centroids), chunk–concept memberships and their weights (`ACTIVATES`), and the relation
  between concepts (`RELATED_TO`).
- The structural and name layers: chunk–entity incidence (`MENTIONS`, `NAMES`), each entity's degree and bridging
  status in both layers, entity specificity, and co-mention between entities (`CO_MENTIONED`).
- Epochs: numbered points at which both layers have applied the same batches, with the counts and thresholds in force.
- Concept consolidation (merging and splitting) and the redirects that keep old concept references resolvable.

**Not responsible for**

- Deciding what an entity is ([03](03-entity-ssd.md)), or what a chunk is and what its vector is
  ([02](02-ingestion-ssd.md)).
- Communities, the supergraph and lineage ([05](05-analytics-ssd.md)).
- Descriptions of concepts ([06](06-description-reconciliation-ssd.md)).
- Ranking for retrieval ([07](07-navigation-ssd.md)). The service stores the links that the bridge query walks; it does
  not answer queries.

---

## 2. Context and architectural position

```mermaid
flowchart LR
    ING[("ingestion_api<br/>batch_chunks, chunk_vectors")] --> L["graph-latent"]
    ENT[("entity_api<br/>link_changes")] --> S["graph-structural"]
    L --> LT[("concepts, chunk_concepts,<br/>concept_related, redirects")]
    S --> ST[("entity_nodes, chunk_entities,<br/>entity_comention")]
    LT --> E["graph-epochs"]
    ST --> E
    E --> EP[("epochs, epoch_changes")]
    LT -.->|graph_api| DOWN["analytics, description, navigation"]
    ST -.->|graph_api| DOWN
    EP -.->|graph_api| DOWN
```

The latent and the structural role write disjoint tables and never wait for each other. The latent role depends on
`ingestion` only; the structural role depends on `entity` only. They meet in the epoch, which a third role publishes,
so that a ready epoch waits for neither layer's later batches.

[Existing] In the prototype both layers are rebuilt in memory for every batch from the replayed engine state and the
full list of mention forms (lac: `v4_entity_bridges/main.py`; `graph.py`, `DualGraph.build`). The target keeps the
same graph and replaces the rebuild by incremental application.

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| GR-1 | Apply sealed batches to the latent layer strictly in `batch_seq` order, rows in `position` order. | Existing (`engine.py`, `replay`) |
| GR-2 | Reproduce the growth step of the prototype: assignment, centroid update with inertia, orphan handling, concept minting with repair, absorption of near-duplicate new concepts, the trust region. | Existing (`engine.py`, `run_batch`) |
| GR-3 | Maintain `RELATED_TO` as mutual k-nearest centroids above a floor. | Existing (`calculate_knn_topology`) |
| GR-4 | Maintain the weight of each membership as the chunk's normalised activation times the positive cosine between the chunk and the concept's current centroid. | Existing (`v3_combined_graph/graph.py`, `concept_weights`) |
| GR-5 | Apply entity link changes strictly in `change_seq` order; maintain incidence and degrees for the `mention` and `name` link types. | Proposed (replaces `EntityGraph.build`) |
| GR-6 | Classify each entity per layer as singleton, bridging or hub against the `structural` profile's caps. | Existing (`EntityGraph.build`: `degree >= 2` and `degree <= max_degree`) |
| GR-7 | Maintain co-mention between bridging anchors held by at most `link_degree` chunks. | Existing (`graph.py`, `comention`) |
| GR-8 | Expose entity specificity `log(1 + N / degree)`, where `N` is the number of current chunks. | Existing (`EntityGraph.build`: `np.log1p(n / kept_degree)`) |
| GR-9 | Support caps that grow with the corpus. | Intended (proposal §4) |
| GR-10 | Remove the links of retired chunks from both layers. | Proposed |
| GR-11 | Publish an epoch when both layers have applied a batch, and after every consolidation or threshold sweep. | Proposed |
| GR-12 | Record which nodes changed in each epoch. | Proposed |
| GR-13 | Merge near-duplicate concepts and split overgrown ones in a background job; keep redirects. | Intended (proposal §4, `concept_redirects`) |
| GR-14 | Regrow the latent layer under a new `growth` profile beside the active one and switch atomically. | Proposed |

### 3.1 Growth profile

The prototype's growth parameters are carried over unchanged in name and meaning ([Existing] `engine.py`,
`EngineConfig`; their values and reasons: lac `docs/v3-combined-graph/configuration.md`):

| Group | Parameters |
|---|---|
| Assignment | `top_k_assign`, `mixture_ratio`, `adaptive_percentile`, `min_assign_threshold`, `max_assign_threshold` |
| Centroid update | `centroid_alpha`, `max_centroid_step` |
| Minting | `concepts_per_chunk`, `max_concept_count`, `dictionary_k_min`, `dictionary_k_step`, `reconstruction_error_tolerance`, `dead_concept_penalty`, `max_dead_concept_ratio`, `dictionary_batch_size`, `dictionary_input_scale`, `min_activation_alignment`, `soft_merge_low`, `random_seed` |
| Relation | `related_to_peer_count`, `related_to_min_weight` |

New parameters [Proposed]:

| Parameter | Meaning |
|---|---|
| `neighbor_search` | `exact` (all pairs, as the prototype) or `ann` (an index over centroids) |
| `threshold_estimate` | `exact` or `sampled` (with `threshold_sample_size`) |
| `weight_refresh_epsilon` | a membership weight is refreshed when its concept's centroid has moved by more than this since the last refresh; `0` refreshes every touched concept |
| `consolidation.*` | merge and split criteria (section 7.6) |
| `script_means` | optional (PL-121): a script's name → its mean, as wide as the embedding profile's vectors; the growth reads each stored vector less the mean of its chunk's script, at unit length (section 3.3, step 3c). Absent, the vectors are read as stored; means of another width fail the job as `profile_mismatch` |
| `prior_strength_rows`, `centring_shift_threshold` | optional, both or neither, with `script_means` (PL-131): adaptive centring, `N0` (from 0) and `eps` (above 0). The run's means follow its current rows, shrunk to the profile's by `N0` rows, and move when the largest drift reaches `eps` (section 3.3, step 3c). One key alone, either without `script_means` or out of its bound fails the job as `profile_mismatch`. Absent, the run centres on the profile's means as before |

The parity profile is `neighbor_search = exact`, `threshold_estimate = exact`, `weight_refresh_epsilon = 0`,
consolidation off (no `consolidation` keys), no `script_means`, with the reference run's values of the prototype's
parameters. It is the graph service's default profile set: a file shipped with the service and registered at its
start-up (09 §3.1).

[Proposed, PL-64] M-demo's live corpus, embedded by Qwen3 without centring
([02 §3.2](02-ingestion-ssd.md#32-embedding-profile)), binds a growth profile `qwen3` fitted by a sweep on one axis:
a factor `s` on the cosine distance of every cosine-scale value of the parity profile, `1 − s·(1 − value)` (the two
bounds of the assignment threshold, the soft-merge bound, the activation alignment, the related-pair weight). A
component shared by all vectors changes cosines in this way, and centring took such a component out of the parity
vectors; the factor keeps every value below 1 and the values in their order. The engine grows the reference
articles' Qwen3 vectors offline at a grid of factors, and the factor whose concept count is nearest the reference's
on the same texts is registered; a factor that leaves no related pair is out. The sweep is reported and is not a
calibration.

[Proposed, PL-97] The `qwen3` profile becomes a default of the service: a file `live.json` beside `profiles.json`,
registered at start-up with it, so a deployment can name it for a new corpus without a tool. Its content is the
sweep's result at the fitted factor 0.9 ([report](../../reports/stage9-live-profile.md)); the id does not change. Every
`profiles.json` stays as it is, as the tests and tools that read it expect.

[Proposed, PL-109] `live.json` holds a second growth profile, `gemini`, for corpora embedded by the `gemini` embedding
profile ([02 §3.2](02-ingestion-ssd.md#32-embedding-profile)), fitted by the same sweep: the same public texts
embedded by both models, the Qwen3 corpus grown under `qwen3` as the target, the Gemini corpus at a grid of factors.
Gemini's vectors share a larger component (mean pairwise cosine 0.66 against Qwen3's 0.20), so the factor is lower:
0.33 ([report](../../reports/gemini-growth-profile.md)). Its related pairs are fitted apart: Gemini's concepts share
their nearest neighbours among a few, so at seven peers the corpus keeps a quarter of Qwen3's pairs whatever the floor,
and `related_to_peer_count` 21 gives the count nearest Qwen3's. Peers and floor are read only where the related pairs
are drawn, after growth, so this fit moves no concept. A corpus keeps the growth profile it was bound with; the fit is
not a calibration either.

[Proposed, PL-121] `live.json` holds a calibrated growth profile per embedder for corpora of several languages,
`qwen3-multilingual` and `gemini-multilingual`, the model stack's default
([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).
Each is section 3.3's steps 3a and 3c on a labelled set of three languages
([report](../../reports/multilingual-topology-experiments.md)): its vectors centred by script (`script_means`,
step 3c), its cosine-scale values transferred from the reference space to the centred one (step 3a),
`related_to_peer_count` 25, and `max_concept_count` and `dictionary_k_step` by the cap rule (step 3c) at the batch
the model stack seals. Centred, the two models' transferred values nearly coincide (the mixture, tolerance and
activation values to the third digit; the assignment bounds 0.21–0.37 against 0.23–0.40), so the transfer, not a
sweep, is what remains per model. `qwen3-multilingual` also takes adaptive centring's keys (step 3c, PL-131), so
its runs centre on their corpora's current rows.

### 3.2 Structural profile

| Parameter | `absolute` mode | `corpus_relative` mode |
|---|---|---|
| `max_degree` (anchor layer hub cap) | 50 | `min(max(50, floor(α · N^β)), d_hard)`, with α = 1.0 and β = 0.5 as starting values and β to be calibrated in 0.45–0.55 |
| `link_degree` (co-mention cap) | 10 | one of `floor(0.2 · sqrt(N))` or the 95th percentile of the bridging degrees, floor 10 |
| `bridge_degree` (name layer cap) | 100 | scaled by the same rule as `max_degree`, from 100 |
| `d_hard` | — | hard ceiling; above it an entity's incidence is not kept at all |

[Existing] The `absolute` values are the prototype's defaults (lac: `v4_entity_bridges/settings.py`). [Intended] The
`corpus_relative` formulas are the proposal's (§4); it gives no value for `d_hard` and no scaling rule for
`bridge_degree`, so both are parameters to calibrate, not decisions (section 12, G-3).

`N` is the number of current chunks of the corpus at the batch being applied.

### 3.3 Calibrating a growth profile for an embedding model

[Proposed, PL-110] A growth profile belongs to the geometry of the vectors it grows (section 3.1). The count-fitted
factor of PL-64 and PL-109 keeps a map's size near a target, not its shape. On the same texts, Gemini's vectors under
the fitted `gemini` profile grow a map with more than twice as many isolated concepts as Qwen3's, and ten concepts hold
nine tenths of its memberships ([report](../../reports/gemini-growth-profile.md)). So a growth profile for a new
embedding model is calibrated by the pipeline below, as `qwen3-multilingual` and `gemini-multilingual` were (PL-121).
The harness is `tools/topology`, and the experiments that test the pipeline on Gemini's vectors are pre-registered in
the [topology experiments' plan](../../plans/gemini-topology-experiments.md).

1. **Reference baseline.** It has two roles, and neither keeps texts or vectors.
   - **The calibration distributions:** the reference space's quantiles of random-pair cosines and of
     nearest-neighbour cosines, and its mean cosine. They need no row alignment, so they still serve after a change of
     chunker or chunk size, although chunk size moves them too.
   - **The control's panel:** the network markers of the reference corpus grown under its own profile, on three
     seeds, with its growth curve. It is a fair gate only while the calibration corpus and its chunking are the
     baseline's.
2. **Geometry card.** The card of the new space, computed in seconds without growth: the mean pairwise cosine, the two
   quantile sets, the variance share of the leading directions and the hubness. It also gives the cone ratio
   `ρ = (1 − mean cosine of the new vectors) / (1 − mean cosine of the reference's)`.
3. **The cheapest intervention first.**
   - **3a. Growth values only.**
     - The cosine-scale values of section 3.1 go through the quantile map from the reference's random-pair cosines
       to the new space's; `soft_merge_low` goes through the nearest-neighbour quantiles.
     - `reconstruction_error_tolerance` and `dead_concept_penalty` are multiplied by `ρ`, and `max_centroid_step` by
       `√ρ`.
     - `mixture_ratio` becomes `1 − ρ · (1 − mixture_ratio)`.
     - The peers are fitted to the reference's related-pair count.

     The embedding profile and search do not change, and a corpus moves by `regrow` (section 7.7).
   - **3b. A frozen transform of the vectors**, only when 3a is not adoptable: the vectors minus a frozen mean, never a
     running one written into them (ING-6: a chunk's stored vector would then depend on the documents before it;
     3c's adaptive centring moves only a growth's reading of the stored vectors), and optionally minus the leading
     directions. Where the transform lives is G-8 (below).
   - **3c. Multilingual corpora.** [Proposed, PL-119, PL-121] A multilingual model places each script's texts around
     a mean of their own, so a corpus of several languages grows a map that groups by script and language before
     topic. Its calibration also reads, on a labelled set, each level's agreement with the topics and with the
     languages ([plan](../../plans/multilingual-topology-experiments.md),
     [report](../../reports/multilingual-topology-experiments.md)).
     - **Centring by script.** A growth profile's `script_means` maps a script to its mean. The growth reads each
       stored vector less the mean of its chunk's script, at unit length: the script most of the chunk's letters are
       written in, by their Unicode names (`ig_common.centring`); a script without a mean, or a text without letters,
       takes the average of the means. The means are constants of the model, fitted once on a sample of its vectors
       grouped by script, with no label; they live in the growth profile (G-8, placement B). On the labelled set the
       stored vectors of neither model gave a ready map, nor did a frozen or a global mean; centred by script both
       did, at three seeds (Gemini's script arm post-hoc, its pre-registered choice being the per-language means):
       level 1's agreement with the topics 0.73–0.79 against 0.01 with the languages. On four topics held out,
       Qwen3's profile held at three seeds; Gemini's kept the grouping and missed the ten largest concepts' floor
       (0.35) at two, by 0.001 and 0.013, the second also below the concept guard (155 against 160).
     - **Adaptive centring** (PL-131, [plan](../../plans/adaptive-centring.md)). With `prior_strength_rows` (`N0`)
       and `centring_shift_threshold` (`eps`) a run keeps its own frame: per script of `script_means`, in their
       sorted order, the count `n` and the float64 sum `S` of its current rows' stored vectors, and the means `active`
       every row is centred on now, moved `shifts` times. Around each batch (section 7.2): its added rows counted, its
       retired ones subtracted in the order they were added, so that the sums do not depend on the order a batch
       lists them in; the target `(N0 · prior + S) / (N0 + n)`; where the largest drift of a target from its active
       mean reaches `eps`, every concept is re-projected onto the target from its anchor `k · c + Σ p_s · active_s`
       (its `anchor_scale` `k` and its `script_shares` `p`) and the means become the target; the batch's rows are
       centred on the active means; the shares of every concept the batch pulled follow its pulls at the engine's
       own rate, cut as the trust region cut its step, a minted concept's follow its activation weights, and each
       touched concept's scale is `Σ p_s · r_s`, `r_s` the root mean square distance of the script's rows and of the
       prior's `N0` rows from its active mean. A row of no script of the prior is counted nowhere and centred on the
       means' average; a script without a prior never gets a mean of its own. `ig_common.centring` holds the rule,
       `ig_graph.adaptive` its use of the engine. Limits: memberships made before a move stay; the weights,
       activations and representative chunks of untouched concepts stay in the frame of their last touch; the shares
       are a linear average of the pulls; a move rewrites every centroid of the run in the batch's transaction. The
       harness's pair is `N0` 1,500 and `eps` 0.015: on a stream of three genres in three languages with a
       retirement, at five growth seeds, it raised level 1's agreement with the topics by 0.052 over the profile's
       means, about 60 % of what the corpus's own means reach; in four of the harness's seven cells (that stream's
       last wave and the wave after its retirement, a hold-out and a set with one script thin) it left a centroid's
       cosine with its members' mean 0.015 to 0.055 below the profile's
       ([report](../../reports/adaptive-centring-harness.md)). `qwen3-multilingual` carries the pair: on that stream,
       loaded through the stack in waves with its retirement, the served run equalled the harness's replay of the
       stack's own vectors at every step ([live gate](../../reports/adaptive-centring.md)). `gemini-multilingual`
       keeps the profile's means.
     - **The cap rule.** The first batch's dictionary sweep ends at the cap, so the cap is the first batch's concept
       count: `max_concept_count` = min(500, round(200·√(B/400))) for a batch of `B` rows, and `dictionary_k_step` =
       round(`max_concept_count`/10); at 400 rows it is the parity profile's 200.
     - **The batch.** The model stack seals 1,000 chunks a batch
       ([02 §7.3](02-ingestion-ssd.md#73-sealing)), and the multilingual profiles take the cap rule's 316 there. On
       the labelled set both models were ready at 400 and at 1,000 rows and neither at 2,000 or 4,000, where level 2
       merged. Only 400 rows kept the first batch within the experiments' 90 seconds (64–73 s alone, against 94–148 s
       at 1,000 rows), but its choices concentrated the held-out topics' map at every seed (the ten largest concepts
       held 0.44–0.51 of the memberships) and merged level 2 on one language. At 1,000 rows the held-out maps were
       less concentrated (Qwen3's held, Gemini's as above), and the first batch's time, once per corpus, is the
       owner's to accept. As a job in the image the 1,000-row first batch took 177 s from start to completion on a
       stack still loading the corpus (167 s on a quiet one), so `graph.grow_latent`'s lease is 360 s: twice it,
       rounded up to the minute (migration 0037, in place of the 240 s measured at the reference corpus's 382 rows).
     - **The supergraph.** The entity term and a name-layer term merged level 2 across topics and moved no grouping
       by language once the vectors were centred, so the multilingual analytics profile weighs neither
       ([05 §3.1](05-analytics-ssd.md#31-analytics-profile)); the hub caps then move no community (G-3).
4. **Gate and hold-out.** An arm is adoptable only when it is *no worse than the control* and passes the hold-out.
   Among adoptable arms the cheapest family wins (growth values, then a stored transform, then a model request), a tie
   going to the higher agreement with the documents. If no arm is adoptable, no growth profile is calibrated and the
   count-fitted factor stays the fallback, still not a calibration.
   - **No worse than the control.** Every bound is one-sided, so a graph healthier than the control always holds. At
     each of three seeds:
     - the latent and the supergraph isolated shares, the single-member share and the ten largest concepts' share
       are at most the control's worst seed plus its seed range;
     - the supergraph's giant-component share is at least the control's worst seed minus its seed range;
     - the level-2 community count lies between a readable floor and the control's highest seed plus its range;
     - a range is never narrower than a fixed `ε`;
     - the concept count is within 40 % of the target;
     - the agreement of the level-1 communities with the documents (adjusted mutual information) is not below the
       control's lowest seed by more than a margin.
   - **Hold-out.** Every quantity taken from the data comes from the first half of the batches: the mean, the leading
     directions, `ρ`, the quantile maps, and a fitted factor and peers, the latter fitted against the control's counts
     after the same batches. The graph then grows on all batches at three seeds and is judged by the same bounds.

**Roll-out.**

- **Compatibility.** A growth profile names the vector space it was calibrated for by the fields that decide a stored
  passage vector: model, dimensions, unit length, passage prefix, centring and the transform's hash. The coordinator
  refuses a binding that differs in any of them. A change of route, batch size or timeouts changes the embedding
  profile's id, but not this key.
- **Moving a corpus.** `regrow` for a new growth profile; `rebuild_corpus` for a new embedding profile
  ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)); then `reanalyse` and
  `repassport`.
- **Order.** The growth calibration comes before the analytics calibration
  ([05 §12](05-analytics-ssd.md#12-open-questions-and-decisions), A-2), since the level sizes depend on the topology.
- **Scale modes.** Growth profiles in the `ann` and `sampled` modes are calibrated by the same pipeline.

**Where a frozen transform lives (G-8).** The source of the mean decides which placements are possible:

| Source of the mean | Placement it allows | Why |
|---|---|---|
| a constant of the model, kept in the profile | A or B | known before any document is embedded |
| the corpus's own first batches | B only | ingestion stores a document's vectors before those batches are sealed, so the mean is not yet known; it would live with the growth run |

The two placements compare as follows:

| Placement | Vectors | Code touched | Moving a corpus | Search and the map |
|---|---|---|---|---|
| A: a new embedding profile that stores transformed vectors | one space everywhere | the ingestion worker, which refuses such a profile today ([02 §7.2](02-ingestion-ssd.md#72-ingestionprocess_document)); the query path of navigation, which falls back to lexical search under it ([07 §8](07-navigation-ssd.md#8-integration-requirements)) | `rebuild_corpus` (Stage 5, not built) | one space; search changes and needs the retrieval gate |
| B: the growth profile transforms on read | stored raw; the graph lives in the transformed space | the latent growth's reads of the vectors; description, which must apply the same transform when it picks medoids | `regrow` (section 7.7) | two spaces: the map groups by the transformed cosine, search ranks by the raw one |

B is possible only if description applies the transform and one of these holds:

1. the query path re-ranks its candidates in the transformed space, which changes search and needs the retrieval
   gate;
2. dense search is off for the corpus;
3. the card's neighbour overlap (the share of each row's ten nearest neighbours a transform keeps) shows that the two
   spaces rank alike, and the owner accepts the two-space design on that number.

**Absolute health bounds (G-9).** The control's panel needs an old model on the same corpus, so it cannot gate a
corpus with other chunking or a model with no predecessor. Absolute bounds of a healthy grown graph would. The
markers and their healthy directions are fixed here; their values are not. The experiments score these candidates
for every arm and both controls:

- a giant component of at least 0.70 of the supergraph;
- a supergraph isolated share of at most 0.18;
- a ten-largest share of at most 0.30;
- a single-member share of at most 0.15;
- a recruiting share of at least 0.45: the concepts that gain members after the batch that minted them;
- 10 to 100 level-2 communities;
- a level-1 to level-2 ratio of at least 1.5;
- agreement with the documents above that of a random grouping.

The report proposes values from these scores. Once validated, they replace the control's panel as the gate wherever
the chunking differs from the baseline's.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | The work for one batch must be bounded by the batch and by what the batch touches, not by the corpus. The two exceptions in the prototype (section 7.2, steps 3 and 8) are bounded by the `ann` and `sampled` modes. Each role is serial per corpus; corpora are independent. |
| Reliability | A batch is applied in one transaction together with its marker (latent growth computes its result outside it first, section 7.2); a repeated job is a no-op. Concept ids are never reused. |
| Determinism | With a fixed profile, the same batches in the same order yield the same latent layer on the same platform (the prototype's property: `random_seed`, fixed row order). The result also depends on the build of the BLAS behind scipy and on its thread count: the image pins one thread and the Haswell kernels, under which every run measured gives the same result (Windows and Linux on one workstation, with all its cores or four); the prototype's own environment, with other builds of the same versions, differs from the first batch on ([Stage 0 parity spike](../../reports/stage0-parity-spike.md)). Parity is checked against a fresh prototype run on the same environment. |
| Performance | No target is set here. The proposal's gates for this area are quoted in the [roadmap](../12-implementation-roadmap.md): more than 95% of evidence completeness kept up to a million chunks and beyond, and p95 graph expansion under 10 ms. To measure: job duration per batch against the number of concepts and chunks; memory of the centroid state. |
| Security | No external network access. Reads `ingestion_api` and `entity_api` only. |
| Observability | Metrics per batch, from the prototype's own statistics (`run_batch` `stats`): rows, threshold, orphans, extracted, kept, lone-orphan assignments, largest centroid step, clamped centroids; the threshold and the step are rounded to four places, and the step (`max_step`) is the one a centroid was asked to take, before the trust region pulls it back to `max_centroid_step`, so it can exceed that limit while every applied step stays within it. Plus: link changes applied, status changes, co-mention edges, epoch lag behind the newest sealed batch. The values are also stored in `growth_log`. `/metrics` serves every number of each corpus's latest batch in its active run, as `growth_log` holds them with the batch's counters, as the gauge `ig_graph_batch_<name>` labelled `corpus_id`; the epoch lag is the coordinator's `pipeline_lag_batches` ([09 §10](../infrastructure/09-orchestration-messaging-ssd.md#10-deployment-and-configuration)). |
| Maintainability | The growth step is a pure function of (state, batch, profile) with the persistence around it; the prototype's functions are ported one to one and tested against recorded inputs and outputs. |

---

## 5. Data model and persistence

**Latent layer**

| Table | Key | Main columns |
|---|---|---|
| `growth_runs` | `growth_run` | `corpus_id`, `growth_profile`, `embedding_profile`, `state` (`building`, `active`, `retired`), `applied_batch_seq`, `state_version` (incremented by every job that writes centroids or member counts), `campaign_id` (the `regrow` campaign that builds the run, unique when set; null for the corpus's first run); under adaptive centring (section 3.3, step 3c) its frame: `script_stats` (jsonb: per script the `count` and `total` of its current rows, and the `prior_weight` and `pending_drift` the batch left, each the largest over the scripts), `script_means` (jsonb, the active means; null: the profile's) and `shifts` (how many times they moved; 0 otherwise) |
| `concepts` | `concept_id` | `corpus_id`, `growth_run`, `run_ordinal` (the engine's row: minting order within the run; unique per run), `centroid` (vector), `member_count`, `created_batch_seq`, `updated_batch_seq`, `status`, `redirect_to` (set for `merged`; null for `split`, whose successors are in `concept_redirects`), `weights_centroid` (the centroid at the last weight refresh; null when equal); under adaptive centring `anchor_scale` (float8) and `script_shares` (float4[], in the order of `sorted(script_means)`), null on other runs |
| `chunk_concepts` | (`corpus_id`, `chunk_id`, `concept_id`) | `activation`, `weight`, `assigned_batch_seq`, `multiplicity` (the engine's activations of the pair: two atoms that an existing concept absorbs can give one chunk that concept twice) |
| `concept_related` | (`concept_lo`, `concept_hi`) | `weight` (cosine); an index on `concept_hi` serves a concept's relations from that side ([07 §7.4](07-navigation-ssd.md#74-bounded-expansion); PL-44) |
| `concept_redirects` | (`from_concept_id`, `to_concept_id`) | `kind` (`merge`, `split`), `epoch`. [Proposed] The table and `concept_redirects_v1` are created in Stage 6 with their first reader, `analytics`, and stay empty until consolidation (section 7.6) writes a merge or a split: nothing writes one before then (PL-52) |
| `growth_log` | the job's `idempotency_key` | `growth_run`, `batch_seq` (null for a consolidation), the batch statistics (under adaptive centring with `centring`: the `drift` the batch found and whether the means `moved`), the assignment threshold, the counters after the batch (an epoch's `counts`), durations, the job's result (a repeated completion returns it) |

**Structural and name layers**

| Table | Key | Main columns |
|---|---|---|
| `entity_nodes` | `entity_id` | `corpus_id`, `mention_degree`, `name_degree`, `any_degree` (the entity's chunks by the link, and by either, a chunk with both counted once; PL-164), `anchor_status`, `name_status` (`singleton`, `bridging`, `hub`), `status` |
| `chunk_entities` | (`corpus_id`, `chunk_id`, `entity_id`, `link_type`) | `label`, `score` |
| `entity_comention` | (`corpus_id`, `entity_lo`, `entity_hi`) | — (`corpus_id` in the key, as `entity_comention_v1` publishes it, so a corpus's edges are counted and read without a join; PL-24) |
| `structural_state` | `corpus_id` | `structural_profile`, `applied_change_seq`, `applied_batch_seq`, current `max_degree`, `link_degree`, `bridge_degree` (the profile and caps of the newest build: a threshold sweep replaces them), `current_chunks` |
| `structural_log` | the job's `idempotency_key` | `corpus_id`, `cause`, `batch_seq` (null for a cause other than `batch`), `through_change_seq`, the counters after the job (an epoch's structural `counts`, and a repeated completion's result with the job's input); the marker of an applied build (section 7.8; PL-24). Its durations are the job's own times in `pipeline.jobs` (PL-38) |

**Publication**

| Table | Key | Main columns |
|---|---|---|
| `epochs` | (`corpus_id`, `epoch`) | `cause`, `through_batch_seq`, `through_change_seq`, `growth_run`, `structural_profile`, `job_id` (for a cause other than `batch`: the publishing job, part of the epoch's unique key, section 7.5), `published_at`, `counts` (jsonb), `thresholds` (jsonb) |
| `pending_changes` | (`corpus_id`, `batch_seq`, `node_ref`) | `change`; `batch_seq` is the batch whose application produced the change (for a consolidation or a threshold sweep: the lower of the two layers' applied `batch_seq` at that moment, the latent one alone while no structural profile is bound; a threshold sweep takes the structural one, which on the quiet corpus its campaign needs is that lower marker, so the epoch that the job triggers, whose `through_batch_seq` is that lower marker, carries the change); written by both roles, moved into `epoch_changes` at publication (section 7.5); none is written for a corpus that binds no `growth` profile, which has no epoch (PL-33) |
| `epoch_changes` | (`corpus_id`, `epoch`, `node_ref`) | `change` |

Notes:

- `member_count` is the number of memberships, not of distinct chunks, as in the prototype (`ConceptStore.chunk_counts`:
  "memberships, not chunks"): the sum of its memberships' `multiplicity`. The inertia of the centroid update
  depends on it.
- `counts` holds the counters the batch jobs maintain incrementally, under the prototype's keys where one exists
  (`DualGraph.counts`, `EntityGraph.build`): concepts, memberships, `RELATED_TO` edges, entity nodes by status,
  attachments, co-mention edges. Connected components, isolated nodes and degree distributions are corpus-wide work
  and belong to the analytics health report ([05 §7.4](05-analytics-ssd.md#74-health-reports)). The latent layer's
  counters are `concepts`, `memberships` (no prototype key) and `related_to_edges`; `growth_log` records them after
  each batch. The structural layer's are the prototype's `anchors`, `singleton_anchors`, `hub_anchors`,
  `bridging_anchors`, `attachments` and `comention_edges`, and `names_bridging` (PL-24); `structural_log` records them
  after each job. They are integers of set logic, so one reference serves every platform. `thresholds` holds `assign_threshold`, the assignment threshold the batch applied, rounded to four
  places (null at a cold start and for a batch of retirements only). Until the counters are kept incrementally, `memberships` is counted
  in each batch's transaction, and the structural counters over the corpus's entity nodes in each build's (PL-38).
- `specificity` is not stored. `graph_api.entity_nodes_v1` computes it from the degree and `current_chunks`.
- A concept's vector index (for the `ann` mode) is an index on `concepts.centroid` restricted to the active run.
- Tables that grow with the corpus (`chunk_concepts`, `chunk_entities`) are partitioned by corpus; until Stage 5 each has
  one default partition ([11 §5.1](../infrastructure/11-deployment-operations-ssd.md#51-postgresql)).

**Graph identifiers.** `concept_id` is assigned from a sequence at minting and is the node identity everywhere.
[Existing] The prototype uses the row number ("a concept's id is its row"), which is stable there only because the
replay is deterministic. Entity node identity is `entity_id` from the registry.

**Provenance.** A membership is traceable to the batch that assigned it (`assigned_batch_seq`) and through the chunk
to its document. A concept is traceable to the batch that minted it and to the growth log of that batch. A structural
link is traceable through `entity.link_changes` to a mention span or a projected form.

---

## 6. Interfaces and contracts

The service has no HTTP API.

| Direction | Name | Contract |
|---|---|---|
| consumes job | `graph.grow_latent` | scope: batch; ordered; input `{batch_id, batch_seq}`; a `regrow` replay job carries the campaign's `campaign_id` and, on the job of its last batch, `switch = true` (section 7.7); result = payload of `graph.latent.grown.v1` |
| consumes job | `graph.build_structural` | scope: batch, or corpus for a consolidation, a threshold sweep or a `reresolve`; ordered by `through_change_seq`; input `{batch_seq, through_change_seq, cause}` (`batch_seq` null unless `cause = batch`); result = payload of `graph.structural.built.v1` |
| consumes job | `graph.consolidate_concepts` | scope: corpus; shares the ordering key of `graph.grow_latent` |
| consumes job | `graph.publish_epoch` | scope: batch or corpus; ordered on its own key, by `through_batch_seq` for a batch, by the key's highest sequence for a corpus scope ([10 §5](../infrastructure/10-contracts-and-data-models.md#5-job-contract)); input `{through_batch_seq, cause}`, `through_batch_seq` null for a cause other than `batch` (step 1 of section 7.5 sets it); claimed by `graph-epochs` |
| emits | `graph.latent.grown.v1`, `graph.structural.built.v1`, `graph.epoch.published.v1` | [10 §6.2](../infrastructure/10-contracts-and-data-models.md#62-event-catalogue) |
| reads | `ingestion_api.batch_chunks_v1`, `chunk_vectors_v1`, `chunks_v1` | |
| reads | `entity_api.link_changes_v1`, `entities_v1` | |
| publishes | `graph_api.concepts_v1`, `chunk_concepts_v1`, `concept_related_v1`, `concept_redirects_v1`, `growth_runs_v1` | active growth run only |
| publishes | `graph_api.entity_nodes_v1`, `chunk_entities_v1`, `entity_comention_v1` | |
| publishes | `graph_api.epochs_v1`, `epoch_changes_v1` | |

Column lists: [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts).

**What an epoch guarantees to a reader.** The graph tables hold the current state; they are not versioned by epoch. A
reader that opens one `REPEATABLE READ` transaction and reads the newest epoch `E` sees a graph that contains
everything through `E.through_batch_seq` in both layers. It may also contain a later batch in one layer that the other
has not applied yet. The epoch is therefore a **lower bound**, and the `basis` a consumer records means "at least this
epoch". Chunk-level rows can be cut exactly at the epoch by `assigned_batch_seq` and the chunk's `batch_seq`; centroids
and degrees cannot. Section 12, G-5, records why this is accepted.

Errors: [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model). `profile_mismatch` when a chunk
vector of the batch is not of the growth run's `embedding_profile`; `conflict` when a job's `batch_seq` is not the
successor of the applied one, and when `graph.publish_epoch` asks for a batch that a bound layer has not applied
(section 7.5).

---

## 7. Processing logic and state transitions

### 7.1 State of a batch inside the service

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> latent_applied: graph.grow_latent
    pending --> structural_applied: graph.build_structural
    latent_applied --> both_applied: graph.build_structural
    structural_applied --> both_applied: graph.grow_latent
    both_applied --> published: graph.publish_epoch
    published --> [*]
```

### 7.2 Latent growth

`graph.grow_latent` computes steps 1 to 9 from a read of the batch and the run state, outside any write transaction,
while a heartbeat keeps its lease. It then applies step 10 in one transaction per batch, which first locks the growth
run's row (a regrow's first replay job creates it instead, section 7.7) and re-checks step 1 and `state_version`: a batch already applied completes without changes (a `regrow` replay job also without an event, section 7.7); a changed
`state_version` discards the result and computes again. Each step names the prototype function it ports
(lac: `v3_combined_graph/engine.py`).

| Step | Action | Prototype | Scale mode |
|---|---|---|---|
| 1 | Check that `batch_seq` follows `growth_runs.applied_batch_seq`; otherwise complete (already applied) or fail (`conflict`). A corpus without an active run gets its first one here, under the job's `growth` profile and the corpus's `embedding` profile. | `replay` | — |
| 2 | Load the added chunks' vectors in `position` order. Remove the memberships of retired chunks (section 7.4). A batch that adds no chunk (a document emptied by its new version, [02 §7.2](02-ingestion-ssd.md#72-ingestionprocess_document), or deleted) only retires: steps 3 to 7 change nothing. | — | — |
| 3 | Compute the assignment threshold: the configured percentile of centroid–centroid cosines, clamped between the minimum and the maximum; the minimum when there are fewer than ten concepts. | `compute_adaptive_threshold` | `sampled`: the percentile over a random sample of centroid pairs with a fixed seed |
| 4 | Cold start (no concept yet): mint from all rows (step 6). | `run_batch` | — |
| 5 | Otherwise, for each row: the cosines to all centroids **as they were before the batch**; if the best is below the threshold the row is an orphan; else it joins up to `top_k_assign` concepts that are within `mixture_ratio` of the best and above the threshold, and each pulls its centroid towards the row with a step that decays with the square root of the concept's member count. | `run_batch`, `ConceptStore.update_concept_centroid` | `ann`: the candidate concepts of a row come from the centroid index |
| 6 | Orphans: two or more are minted from; a single one joins its nearest concept. Minting runs the dictionary sweep on the scaled rows, repairs the atoms (sign, near-duplicates, weak links, coverage), lets an existing concept closer than `soft_merge_low` absorb a new one, and appends the rest. | `_mint`, `extract_concepts`, `_omp_extract`, `repair_extraction` | `ann`: the absorption check queries the index |
| 7 | Trust region: a centroid that existed before the batch and moved further than `max_centroid_step` is pulled back onto that radius. | `clamp_steps` | — |
| 8 | Recompute `RELATED_TO`: both concepts in each other's `related_to_peer_count` nearest and cosine above `related_to_min_weight`. | `calculate_knn_topology` (all pairs) | `ann`: only for concepts whose centroid changed in this batch and for the concepts that had or gain them as neighbours |
| 9 | Refresh weights: for every concept whose centroid moved beyond `weight_refresh_epsilon` since its last refresh, and for every new membership: `weight = activation / (sum of the chunk's activations) × max(cos(chunk, centroid), 0)`. | `concept_weights` (all memberships) | bounded by the touched concepts |
| 10 | Write concepts, memberships, relations, the growth log, pending changes and the applied marker; append `graph.latent.grown.v1`; complete the job. A `regrow` replay job writes no pending change and appends no event (section 7.7). | — | — |

Under adaptive centring (section 3.3, step 3c) the rule runs around the engine on the same read. Before step 3 the
batch's added rows are counted into the run's frame and its retired rows, read with their stored vectors, subtracted
in the order they were added (their batch, then their position); where the largest drift reaches `eps`, and the job is
no `regrow` replay, every concept moves onto the target, so the threshold, the assignment and the trust region read
the moved centroids. A batch of retirements only still counts and may move, and calls no engine. Steps 5 to 7 take the
batch's rows centred on the active means, and so does step 9 for the members it refreshes. After step 7 the shares and
scales of the concepts the batch pulled or minted follow: the cut of step 7 is learned by replaying the batch's pulls
through the engine's own update on a copy of the centroids it started from (`ig_graph.adaptive.touch`, which the
harness also runs). A replay that misses the engine's centroids fails the job (`internal_error`, not retryable): the
shares would follow pulls the engine did not make, and every later move would re-anchor on them. Step 10 writes,
in this order and in its one transaction: the applied marker with the frame (`script_stats`, `script_means`,
`shifts`) behind the same check; after a move the centroid and the scale of every concept the batch did not stamp, in
pages, with its `updated_batch_seq` as it was, so that readers refresh only what the batch touched; the touched
concepts with their shares and scales; then the rest. The batch's drift and whether it moved go into the growth log.

Properties that the port must keep:

- **Row order.** The cosines of step 5 are taken once, before the batch, so *which* concepts a row joins does not
  depend on the order of rows. The centroid pulls are sequential, and the step size depends on the member count at
  the time of the pull, so the *resulting centroids* do depend on the order. `position` fixes it.
- **Batch size.** Minting sees only the orphans of one batch; the dictionary sweep's range depends on their number.
  Different batch boundaries give a different graph. Batch boundaries are therefore part of the input: `ingestion`
  records them when it seals, the growth log records each batch's size, and a regrow replays the recorded batches.
- **Seed.** The dictionary learner is seeded by `random_seed`.
- **Activation.** The stored `activation` is the cosine at assignment time, or the absolute dictionary coefficient for
  minted memberships; it is never rewritten. `weight` is the derived value of step 9. The two kinds are in
  different units: a coefficient is computed on rows scaled by `dictionary_input_scale` (10 in the parity
  profile) and runs above 1 (median 3.6, at most 10.2, in the reference corpus's first batch), while a cosine
  is at most 1. A chunk's memberships are all of one kind, and step 9 normalises them per chunk, so a
  consumer that ranks or thresholds memberships across chunks or batches reads `weight`, not `activation`.

Working state. [Proposed] Until Stage 5 the worker keeps no cache: it loads the run's centroids and counts from the
tables for every job, so every batch proves the round trip. From Stage 5 the worker holds the centroid matrix and member counts of the active run in memory between jobs and
verifies them against `growth_runs.state_version` when it claims a job; on mismatch (another replica grew,
consolidated or switched the run) it reloads. The database is the
system of record; the in-memory copy is a cache of one writer.

### 7.3 Structural build

`graph.build_structural`, one transaction per job, in set-based statements.

0. **Marker.** If the job's `idempotency_key` has a `structural_log` row, complete with the logged counters and write
   nothing. A job of cause `batch` needs the preceding batch applied (`structural_state.applied_batch_seq`; the first
   batch excepted), or it fails with `conflict` (retryable).
1. Read `entity_api.link_changes_v1` above `structural_state.applied_change_seq` up to the job's
   `through_change_seq`, in order.
2. Apply: `add` inserts a `chunk_entities` row and increments the entity's degree for the link type; `remove` deletes
   and decrements. `any_degree` moves by the pairs of a chunk and an entity among the changes that hold a link of
   either type afterwards, less those that held one before; only the changed pairs are read (PL-164). A constraint
   keeps it between the greater of the two degrees and their sum. `merge` moves the links of the absorbed entity to its
   target, keeps one link where a chunk had both, recomputes the target's degrees and marks the absorbed node `merged`
   (from Stage 5; until then a `merge` change fails the job as not retryable, PL-27).
3. For cause `batch`, update `current_chunks` from the batch's added and retired counts; in `corpus_relative` mode
   recompute the caps.
4. Re-evaluate `anchor_status` and `name_status` for every entity touched in step 2, and, if a cap moved, for the
   entities whose degree lies between the old and the new value of that cap (an index range scan on the degree).
5. Maintain `entity_comention` for the entities whose anchor status or eligibility changed, and for the entities
   that gained or lost a `mention` link: delete their edges and re-derive them from `chunk_entities` (two bridging
   anchors, each held by at most `link_degree` chunks, sharing a chunk through `mention` links).
6. Write pending changes if the corpus binds a `growth` profile (`created` for a new entity node, `status_changed` for
   an entity whose anchor or name status moved) and the job's `structural_log` row with the counters after it,
   advance `applied_change_seq` (and `applied_batch_seq` when `cause = batch`), append `graph.structural.built.v1`,
   complete the job.

[Proposed, PL-24] The log row, not the change offset, marks an applied build: a batch without link changes, a threshold
sweep and a `reresolve` without a net change all arrive with `through_change_seq` equal to the applied offset, and
each must still run, once. `current_chunks` and `applied_batch_seq` move only for cause `batch`.

The jobs of one corpus are ordered by `through_change_seq`, which orders batch jobs and consolidation jobs in the
order `entity` emitted their changes. Three causes other than `batch` use the same steps:

| `cause` | Trigger | What differs |
|---|---|---|
| `consolidation` | `entity.batch.resolved.v1` from `entity.consolidate` (Stage 5) | the link changes are `merge` changes; `applied_batch_seq` does not move |
| `threshold_sweep` | a `restructure` campaign ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) | no link changes; the job runs on the stage's normal ordering key with the key's highest sequence as its sequence and its `through_change_seq`, and runs steps 3 to 6 under the new `structural` profile, the campaign's, which is not checked against the layer's: step 4 re-evaluates every entity of the corpus and step 5 derives every co-mention edge again (the same result as re-evaluating only the entities whose degree lies between an old and a new cap, linear in the corpus); step 6 files the status changes at the layer's `applied_batch_seq` and records the new profile and caps in `structural_state`; `applied_batch_seq` and `current_chunks` do not move; the event's subject is the corpus (PL-40) |
| `reresolve` | `entity.batch.resolved.v1` of cause `reresolve` (PL-21) | the link changes are the replay's net change; scope corpus; `applied_batch_seq` and `current_chunks` do not move, and the pending changes are filed at `applied_batch_seq`, as a sweep's are |

Each ends with an epoch of the same cause (section 7.5).

Status rule, both layers ([Existing] `EntityGraph.build`, `EntityGraph.names`):

| Degree `d` | Status | Meaning |
|---|---|---|
| `d < 2` | `singleton` | bridges nothing |
| `2 ≤ d ≤ cap` | `bridging` | part of the layer |
| `d > cap` | `hub` | left out: bridges everything |

The cap is `max_degree` for the anchor layer and `bridge_degree` for the name layer. Names relate nothing: there is no
co-mention in the name layer. A name link exists for every entity that has the matched form
([03 §5](03-entity-ssd.md#5-data-model-and-persistence)), so entities that share a form have equal name degrees and the
expansion equals the prototype's. `names_bridging` counts entities; criterion 3 of section 10 counts distinct forms
(PL-25).

Unlike the prototype, the incidence of singletons and hubs is stored (up to `d_hard`), so that an entity can become
bridging when its degree or the cap changes, without re-reading the corpus. Read contracts expose the status;
consumers that reproduce the prototype's graph filter on `bridging`.

### 7.4 Retirement of chunks

A retired chunk leaves the graph in the batch that lists it as `retire`.

| Layer | Effect |
|---|---|
| Latent | its memberships are deleted and the member counts of its concepts are decremented by their `multiplicity`. **Centroids are not moved back**: the centroid update is an exponential average and is not invertible. A concept left without members becomes `dormant`; it keeps its centroid and can receive chunks again. Under adaptive centring its stored vector also leaves the run's frame, subtracted in the order the rows were added (section 7.2), and its concepts' shares and scales stay as they were; the drift it leaves can move the means, a batch of retirements only included (section 3.3, step 3c). |
| Structural and name | handled by the `remove` link changes from `entity`; degrees fall and statuses are re-evaluated. |

Consequence: after many retirements a centroid still carries the influence of chunks that are gone. The drift is
bounded per batch by the trust region but not corrected. The remedy is a `regrow` campaign; the ratio of retired to
current chunks since the last regrow is exported as a metric (`ig_graph_retired_ratio`, PL-41) so that an operator
can decide (section 12, G-4).

### 7.5 Epoch publication

`graph.publish_epoch` runs when both `graph.latent.grown.v1` and `graph.structural.built.v1` exist for a batch, and
after a consolidation, a threshold sweep, a regrow switch (`rebuild`) and the closing build of a `reextract` or
`reresolve` campaign (`reresolve`). An epoch of a cause other than `batch` is corpus-scoped: it takes its key's
highest sequence and a null `through_batch_seq`, which step 1 resolves (PL-21).

1. Verify both markers (`growth_runs.applied_batch_seq`, `structural_state.applied_batch_seq`) are at or beyond the
   requested `through_batch_seq`; only the latent marker while no `structural` profile is bound (below). For a cause
   other than `batch`, `through_batch_seq` is the lower of the two markers. A marker below a batch's
   `through_batch_seq` fails the job with `conflict`, not retryable: the trigger broke, and the corpus's later
   epochs wait for an operator.
2. Assign the next `epoch` under a per-corpus transaction lock, so that two publications of one corpus never
   interleave; for cause `batch`, copy into `counts` the counters that `growth_log` and `structural_log` recorded for
   `through_batch_seq`, so that a later batch already applied by either layer adds nothing to them (another cause
   copies the newest of each, a consolidation's included); record the thresholds in force, the active `growth_run`,
   the `structural_profile` the layer was built under, the `through_change_seq` of the `structural_log` row it
   copies and, for a cause other than `batch`, the job's id.
3. Move the `pending_changes` rows with `batch_seq` at or below `through_batch_seq` into `epoch_changes`, one row per
   node: `merged` or `split` if any of its rows says so, else `created`, else `status_changed`, else
   `members_changed`. Rows of later batches stay for a later epoch, so a change is never filed under an epoch whose
   batches do not include it.
4. Append `graph.epoch.published.v1` with the numbers of changed concepts and entities; complete the job.

The latent role can apply batch *N + 1* before the epoch of batch *N* is published (the two layers do not wait for
each other), or while it is being published; steps 2 and 3 are what keep that batch out of epoch *N*. The markers of step 1
and the counters of step 2 are read in one statement, so that a batch applied meanwhile adds nothing to an epoch of
another cause either (PL-193).

Epoch uniqueness: one epoch per (`corpus_id`, `through_batch_seq`, `cause`) for cause `batch`; for other causes the
job id (`epochs.job_id`) is part of the key, so each such job publishes once.

**Before the structural layer exists** (Stage 2, [12](../12-implementation-roadmap.md)): while the corpus has no
`structural` profile bound, `graph.latent.grown.v1` alone triggers the epoch, step 1 checks the latent marker only,
and the epoch records no structural profile. Invariant 3 of
[01 §15](../01-target-architecture.md#15-invariants) covers the layers that are bound.

### 7.6 Consolidation

`graph.consolidate_concepts` [Intended: proposal §4] runs on a timer under the latent ordering key.

- **Merge.** Candidate pairs: concepts whose centroids are closer than `consolidation.merge_cosine`. A pair merges
  only if their anchor sets also overlap by at least `consolidation.merge_anchor_overlap`. The larger concept
  survives; memberships move; the centroid is the member-count-weighted mean, renormalised; the absorbed concept gets
  `status = merged` and a redirect.
- **Split.** A concept whose member count exceeds `consolidation.split_size` is re-extracted from its members with the
  minting step. If more than one concept results, the original gets `status = split` and redirects to the successors.

The anchor overlap is read from this service's own `chunk_entities`, so the job needs no other service. The job emits
`graph.latent.grown.v1` with `cause = consolidation`; an epoch with that cause follows.

[Existing] The prototype never merges two existing concepts and never removes one (`engine.py`: "Concepts are never
removed"); only a newly extracted atom can be absorbed, in `_mint`. Consolidation is new behaviour and is off in the
parity profile. Its thresholds have no validated values (section 12, G-2).

### 7.7 Regrowing

A `regrow` campaign enqueues one `graph.grow_latent` job per batch that the active run has applied, each carrying
the campaign's `campaign_id` and the ordering key `graph.grow_latent|<corpus_id>|<campaign_id>`. The campaign starts
only on a quiet corpus, and while it is open no normal job of the corpus is created
([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), rules 2 and 4), so replay jobs
never meet normal work (PL-19, PL-21).

- **The run.** The coordinator cannot write this service's schema, so the first replay job creates the new
  `growth_run` (state `building`, `campaign_id` set, the active run's `embedding_profile`) in its transaction, after
  removing a run that a cancelled `regrow` left `building`, with its rows in `concepts`, `chunk_concepts`,
  `concept_related` and `growth_log`; later replay jobs find the run by `campaign_id`. That transaction first renews
  the job's lease, which locks the job's row against a cancel, so a job of a cancelled campaign removes and creates no
  run. A replay job checks its profile against the registry and the run it builds, never against the corpus's
  binding, which still names the old profile.
- **Replay.** A replay job runs section 7.2 into rows of the new run, on the chunks its batch added that no batch up
  to the active run's marker retires: the new run grows as if the retired chunks had never been, so their drift
  (section 7.4) is gone (PL-41). It emits no event and writes no pending change, also when it is run again for a
  batch that the run has applied.
- **Adaptive centring** (section 3.3, step 3c). Before it creates the run, the first replay job reads its target:
  every chunk that the replay grows, over every batch up to the active run's marker, in pages by chunk id, outside
  any transaction, the lease checked between pages, keeping only each script's count and sum. The run is created with
  that target as its means. Every replay job counts its rows into the run's frame and never moves it, so the run ends
  with the counts and sums of the rows it grew and, after the switch, no drift from the replay.
- **Switch.** The job of the last batch (`switch = true`) in its transaction switches the states (`building` →
  `active`, `active` → `retired`), increments `state_version`, writes `created` pending changes for the concepts of the
  run it activates, and emits `graph.latent.grown.v1` with `cause = rebuild`. The coordinator then binds the new
  profile and the event triggers an epoch with that cause, which closes the campaign. A crash before this commit
  leaves the old run active. Because only the switch writes pending changes, a cancelled `regrow` leaves none for
  the next batch's epoch to file. Run again, the switch job emits its event again, which the event log keeps once.

Readers keep the active run until the switch. A batch sealed during the campaign is grown after it, on the new run
(or on the old one after a cancel). Concept ids of the new run are new; there are no redirects from the old run, and
descriptions and communities are recomputed.

### 7.8 Idempotency and recovery

| Job | Marker | Repeat behaviour |
|---|---|---|
| `grow_latent` | `applied_batch_seq` of the job's growth run (a regrow writes a new run, so its replay is new work) | completes without changes; a `regrow` replay job also without an event |
| `build_structural` | the `structural_log` row under the job's `idempotency_key` (PL-24) | completes with the logged counters and writes nothing |
| `publish_epoch` | the epoch's unique key | returns the existing epoch |
| `consolidate_concepts` | the job's `idempotency_key` in `growth_log` | completes without changes |

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `ingestion` | reads batch contents and vectors | a vector missing for a chunk of a sealed batch violates the sealing contract: the job fails as not retryable (`not_found`; `profile_mismatch` when the chunk has a vector under another embedding profile only) and the stage waits for an operator |
| `entity` | reads the change feed up to a high-water mark | the feed was truncated below the applied offset: harmless. Retention never truncates above it ([03 §5](03-entity-ssd.md#5-data-model-and-persistence)): a `reresolve` appends only its net change against the entity service's own links, so it does not restore changes the graph has not read |
| `analytics`, `description`, `navigation` | they read `graph_api` | none at run time |
| `coordinator` | jobs, events, the join for epochs | a dead job in one layer stops epochs for the corpus; outside a campaign the other layer continues to apply batches ([09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns), rules 2 and 6) |

Sequence: the two graph branches and the epoch in
[01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | `graph-latent` | `graph-epochs` | `graph-structural` |
|---|---|---|---|
| Jobs claimed | `graph.grow_latent`, `graph.consolidate_concepts` | `graph.publish_epoch` | `graph.build_structural` |
| Runtime | CPU container; memory for the centroid matrix of the corpus of its job (from Stage 5, of each corpus it caches) and for one batch of vectors | CPU container | CPU container |
| Replicas | one or more; the ordering key allows one active job per corpus | the same | the same |
| Configuration | `IG_DATABASE_URL` (role `graph`), `IG_GRAPH_HTTP_HOST`, `IG_GRAPH_HTTP_PORT` (`/health`, `/ready`, `/metrics`; default 8082), `IG_GRAPH_POLL_SECONDS` (the worker's poll interval; default 1); `IG_GRAPH_STATE_CACHE_CORPORA` (from Stage 5: how many corpora's centroid state to keep in memory); the numeric library's thread count and kernel are fixed in the image, not configured (see Determinism in §4); the consolidation schedule is in `pipeline.timers` | the same: the three workers run in the one graph process, each on its own thread (PL-38, PL-193) | the same; no statement timeout, since a long build keeps its lease by the worker's heartbeat |
| Secrets | database credential (role `graph`) | the same | the same |
| External dependencies | PostgreSQL with the vector extension | PostgreSQL | PostgreSQL |
| Health | `/ready` when the database is reachable and at the release's last migration or beyond; a database out of reach when the worker starts ends the process, which its restart policy starts again | the same | the same |

Everything that changes the graph's content is in the `growth` and `structural` profiles, not in deployment
configuration, with one exception: the batch boundaries. `ingestion` sets them by its seal thresholds and records
them, and a regrow replays the recorded boundaries (section 7.2, "Batch size";
[11 §4](../infrastructure/11-deployment-operations-ssd.md#4-configuration)).

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | each ported function against inputs and outputs recorded from the prototype; the status rule; co-mention derivation; cap formulas |
| Integration | a batch applied twice leaves one result; a crash before commit leaves none; retirement decrements counts and removes links; `merge` link changes keep one link per chunk (Stage 5, PL-27); a batch without link changes still moves the batch marker and the chunk count, once; a build job run again writes nothing and answers with its logged counters; with batch *N + 1* applied by either layer before the epoch of batch *N* is published, that epoch's changes and counters contain nothing from batch *N + 1*, also when it is applied during the publication; an epoch is published while a growth runs and others are queued |
| Contract | the three events; the ten read contracts |
| Equivalence | incremental structural build over a sequence of batches equals `EntityGraph.build` over the whole incidence, for the reference corpus and a generated corpus, including entities that cross each cap in both directions |
| Scale modes | `ann` and `sampled` against `exact` on the reference corpus: differences in threshold, memberships and `RELATED_TO` are reported; the acceptable difference is decided on the retrieval suite, not on counts alone |
| End-to-end | eight batches produce eight epochs with `cause = batch` |

Acceptance criteria:

1. **Latent parity.** With the parity profile and the imported reference journal, after the eighth batch the latent
   layer has the concept count, membership count and `RELATED_TO` edge count of a fresh prototype run on the same
   environment (documented baseline on the prototype's environment: 387, 6,400 and 731; lac: `docs/v4-entity-bridges/health-markers.md`), and the same
   count after each earlier batch.
2. **Structural parity.** With the `absolute` profile: 522 bridging anchors, 1,874 singletons, no hub, 1,681
   attachments and 1,198 co-mention edges after the eighth batch.
3. **Name parity.** 815 distinct `form_words` among name-bridging entities, and the passages reached by a bridge
   expansion equal the prototype's in-process result on 200 random seed sets.
4. Every epoch satisfies invariant 3 of [01 §15](../01-target-architecture.md#15-invariants).
5. A `regrow` with an unchanged profile ends with the same counts, centroids, memberships and relations as the active
   run when no chunk has retired, and otherwise with those of a growth of the current chunks alone (PL-41).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable as is | `run_batch` and everything it calls, as a library with `ConceptStore` replaced by a store that loads from and writes to the tables; `comention` and the status rule as reference implementations for the equivalence test |
| Replaced | `GraphSnapshot` and the per-batch rebuild; positional concept, anchor and name ids; the Neo4j publisher (`v4_entity_bridges/publish.py`) |
| Dependencies carried over | the dictionary learner and cosine routines of the prototype's numeric stack (lac: `pyproject.toml`); a version change of the learner can change minted concepts and must pass the parity test |
| Risk | approximate neighbour search changes which concepts a row joins near the threshold; the effect on retrieval is unknown until measured |
| Risk | the in-memory centroid state of a large corpus (concepts × dimensions × 4 bytes) and the K×K computations of the `exact` mode bound how long the parity profile stays usable; the switch point to `ann` is to be measured, not assumed |
| Risk | `corpus_relative` caps change statuses of many entities in one batch when `N` crosses a step of the formula; the sweep is set-based but its cost must be measured |
| Risk | consolidation changes concept identity under descriptions and communities; redirects and lineage absorb it, but a too-eager merge rule causes churn. Start with it off. |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| G-1 | One service owns both layers and epochs; incremental application replaces the rebuild. | Accepted (2026-12-04): [ADR 0005](../adr/0005-dual-graph-ownership-and-incremental-construction.md) |
| G-2 | Consolidation thresholds (`merge_cosine`, `merge_anchor_overlap`, `split_size`) and schedule. | Open; no validated values exist. Needed: an experiment on the evaluation corpora. |
| G-3 | Values of `d_hard`, β, the `link_degree` rule and the scaling of `bridge_degree`. | Open; the proposal gives ranges and alternatives. Needed: the calibration run the proposal's Phase 2 gate implies. [Proposed, PL-119] The multilingual experiments measure one scaling, `max_degree` = ⌊√N⌋ and `bridge_degree` = 2⌊√N⌋, against the `absolute` caps ([plan](../../plans/multilingual-topology-experiments.md)). [Proposed, PL-121] Their choice weighs no entity, so the caps moved no community and the scaling stays open for a profile that weighs entities ([report](../../reports/multilingual-topology-experiments.md)). [Proposed, PL-125] The joint calibration of the extractor's threshold and the entity weight measures, on a set 3.6 times wider, the entities over the cap of 50 and whether their chunks lie in one topic, and its pick under ⌊√N⌋ and 2⌊√N⌋; a pick whose entity term loses over a quarter of its share on the whole set waits for a decision on the caps ([plan](../../plans/joint-calibration-experiments.md)). Run with no pick: the entities over the cap were 0.4–0.8 % of the entities and 8–14 % of the links, all of them in one topic on 8 topics and 36–67 % on 36. At weight 0.25 the entity term's share grew on the wider set, and ⌊√N⌋ and 2⌊√N⌋ raised it by 1–6 points without raising its gain consistently, so the scaling stays open ([report](../../reports/joint-calibration-experiments.md)). [Proposed, PL-126] The scale rehearsal measures ⌊√N⌋ for two kernels that weigh an entity by its share of a concept's chunks, and a kernel with no cap, whose weight leaves a general entity by itself, along width and depth ([plan](../../plans/scale-rehearsal-experiments.md)); run: ⌊√N⌋ keeps almost every link and is less precise than 50 at every quarter of a growth about 3 times deeper, and keeping a pair only between mutual neighbours holds a concept's entity edges near 8 at every width and depth whatever the cap ([report](../../reports/scale-rehearsal-experiments.md)). [Proposed, PL-129] The owner adopted `lift` in the mutual frame for the supergraph's entity term, which then reads hub anchors too: a general entity is weighed down by the kernel rather than dropped by the cap, and the structural caps themselves do not change (S1.3, [plan](../../plans/scale-mechanisms.md)). |
| G-4 | When to regrow after retirements. | Open; the metric is defined, the threshold is not. [Proposed, PL-131] Under adaptive centring the harness read, at one growth seed, what memberships made under earlier means cost against a regrow from the current rows' target: about 0.003 of a centroid's cosine with its members' mean at the multi-genre stream's last wave, and nothing after its retirement, where no regrow was grown ([report](../../reports/adaptive-centring-harness.md)); the threshold stays open. |
| G-5 | An epoch is a lower bound, not a snapshot. Exact snapshots would need versioned rows in the largest tables. No consumer needs exactness: every derived structure is replaced by the next run and names its basis. | Proposed; revisit if a consumer must reproduce a past state |
| G-6 | Does the latent layer keep the prototype's vector space (centred, 384 dimensions) or move to the uncentred space of the validated retrieval result? Decided with O-2 in [01 §16](../01-target-architecture.md#16-open-questions); either way it is one `embedding` profile per growth run. | Decided for new corpora with O-2: vectors are stored uncentred, 1,024 dimensions, Qwen3's by default (PL-97, PL-132), and a `-multilingual` growth profile centres them by script when it reads them (PL-121). The parity corpora keep the prototype's space. Open for production, as O-2 is |
| G-7 | Whether `RELATED_TO` in `ann` mode must be exactly mutual k-nearest or may be approximate. | Open; decided by the scale-mode test |
| G-8 | [Proposed, PL-110] Where a frozen transform of the vectors lives, when growth values alone calibrate no profile (section 3.3, step 3b): a new embedding profile that stores transformed vectors, or a growth profile that transforms them on read. The source of the mean limits the choice, and the second placement leaves search and the map in two spaces. | The placement is built, B with means that follow the corpus (PL-121, PL-131, at the end of this row); open: the owner's acceptance of search and the map reading two spaces. How it came: a transform is needed: on the demonstration's corpus no growth profile alone is no worse than the control, while every centred arm but one is no worse than the control and passes its hold-out, the agreement with the documents measured on a fresh load. The rule adopts `centred`, whose mean is the whole corpus's, a source step 3b does not allow; among the arms whose mean the table above allows it adopts `centred-frozen`. The report proposes `centred-frozen-transfer` (the same mean, values that need no search) for the owner's decision ([report](../../reports/gemini-topology-experiments.md)). [Proposed, PL-121] For a corpus of several languages the mean is a constant of the model per script, and placement B is taken (section 3.3, step 3c): the growth reads the transform, description applies it where it picks representative chunks ([06 §3](06-description-reconciliation-ssd.md#3-functional-requirements)), and search ranks by the stored vectors, as the retrieval gate measured it. Nothing else compares a stored vector with a centroid: search compares the query with stored chunk vectors, analytics compares centroids with centroids. The card's neighbour overlap on the labelled set is 0.87 for Qwen3 and 0.78 for Gemini, the neighbours the transform drops being mostly of the chunk's own script ([report](../../reports/multilingual-topology-experiments.md)); the owner's acceptance of the two spaces on these numbers (condition 3) is open. [Proposed, PL-126] Whether a corpus fits each script's mean on its own first rows, freezes it and regrows once, so that its centroids and new vectors stay in one space, is measured against the profile's means and the corpus's whole ones, in three arrival orders ([plan](../../plans/scale-rehearsal-experiments.md)); run: a fit on a script's first 1,000 or 2,000 rows recovers the corpus's own fall when the load interleaves and raises the largest level-2 community (share bound off) when it arrives language by language, so the profile's means stay (issue #280) ([report](../../reports/scale-rehearsal-experiments.md)). [Proposed, PL-130] The owner decided on 2026-12-18 that a growth run learns each script's mean as it grows, shrunk to the profile's mean and frozen at `N` rows, with no regrow, if the harness's pre-registered rules pass ([plan](../../plans/scale-mechanisms.md)); run: two of eight forms passed the first set in every arrival order and each then missed readiness on a harm set at one growth seed, so a growth run keeps the profile's means ([report](../../reports/scale-mechanisms-centring.md)). [Proposed, PL-131] The owner decided on 2026-12-19 on means that follow the corpus's current rows for its whole life, behind two optional growth-profile keys, if the harness's pre-registered verdict is `build`, or on the owner's word after `review` ([plan](../../plans/adaptive-centring.md)); the harness returned `review` ([report](../../reports/adaptive-centring-harness.md)), and the owner decided on 2026-12-20 to build it with `N0` 1,500 and `eps` 0.015; it is built behind those keys (section 3.3, step 3c): the run's means are then its own, and description reads them with the centroids ([06 §3](06-description-reconciliation-ssd.md#3-functional-requirements)); since the live gate held, `qwen3-multilingual` carries them ([report](../../reports/adaptive-centring.md)) |
| G-9 | [Proposed, PL-110] Absolute health bounds of a grown graph, which would gate a corpus that no control covers (section 3.3). The markers and their directions are fixed; the values are not, and the Qwen3 control itself misses three of the candidates. | Open; the [experiments' report](../../reports/gemini-topology-experiments.md) proposes the candidates' values as they stand, the ratio read under the corpus's own analytics values; validated at Stage 5 |
