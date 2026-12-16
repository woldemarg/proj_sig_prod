# Gemini graph topology: results (issue #206)

Question ([plan](../plans/gemini-topology-experiments.md), revisions 1–4): which change, if any, gives the vectors
of gemini-embedding-001 a graph **no worse than the Qwen3 control** by network markers, connected, traversable and
readable as a mind map, and can the change come from a rule a future embedding model can reuse? Every rule was fixed
in `tools/topology/design.json` before the arm it judges ran; the [calibration](../ssd/services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)
it tests is PL-110.

## Answer

- **Centring repairs Gemini's graph; a growth profile alone does not.** With the vectors' mean subtracted and every
  value transferred by the cone ratio and the quantile maps, with no search, Gemini's graph is no worse than the
  Qwen3 control at all three seeds: every primary bound holds and both guards hold, the agreement with the documents
  included. It holds again in the hold-out, where everything taken from the data comes from the first 14 of 27
  batches. No growth profile without centring is no worse than the control: each misses primary bounds, and each
  falls below the agreement guard (section "The arms").
- **The rule's verdict.** The first vectors held no documents, so the agreement guard was unknown; the 150 titles were
  loaded again and exported with their documents (plan revision 4). Every arm of family V is no worse than the
  control; no arm of family P is. Four of the five V arms pass their hold-outs too; `centred-abtt` does not (4–6
  level-2 communities against the floor of 10). The adoption rule (the cheapest family, a tie to the higher median
  agreement with the documents) adopts `centred`: median 0.294, against 0.284 for `centred-transfer`, 0.270 for
  `centred-frozen` and 0.263 for `centred-frozen-transfer`. Its mean is the whole corpus's, which a corpus that grows
  a batch at a time has only at its end, a source 04 §3.3 step 3b does not allow (a frozen mean, from a constant of
  the model or the corpus's first batches: G-8). Among the arms whose mean step 3b allows, the rule adopts
  `centred-frozen` (0.270).
- **Proposed for the owner's decision: `centred-frozen-transfer`.** Subtract the mean of the corpus's first three
  batches (1,052 of 9,536 chunks), scale each vector to unit length, and grow under the values below. Of the adoptable
  arms with a frozen mean, `centred-frozen` agrees with the documents a little more (median 0.270 against 0.263, inside
  both arms' seed ranges), but its factor and peers come from a search of growths against the control's concept count;
  the transferred values need none. Preferring no search over that margin is the author's criterion, stated after the
  results, not the rule's. Its graph is healthier than the Qwen3 control on every primary marker and agrees with the
  documents more closely:

| Marker (3 seeds) | Gemini, live profile | `centred-frozen-transfer` | its hold-out | Qwen3 control | Bound |
|---|---:|---:|---:|---:|---:|
| concepts | 491–567 | 352–395 | 435–448 | 487–512 | 300–700 |
| supergraph isolated share | 0.27–0.30 | 0.030–0.065 | 0.040–0.055 | 0.11–0.14 | ≤ 0.171 |
| supergraph giant-component share | 0.66–0.69 | 0.93–0.96 | 0.94–0.96 | 0.76–0.84 | ≥ 0.686 |
| latent isolated share | 0.58–0.61 | 0.18–0.20 | 0.23 | 0.26–0.29 | ≤ 0.323 |
| single-member share | 0.54–0.63 | 0.05–0.06 | 0.05–0.06 | 0.19–0.22 | ≤ 0.262 |
| ten largest concepts' share | 0.90 | 0.22–0.23 | 0.19–0.23 | 0.45–0.49 | ≤ 0.517 |
| level-2 communities | 160–191 | 16–29 | 21–28 | 70–89 | 10–108 |
| agreement with the documents (AMI) | 0.06–0.19 | 0.25–0.27 | 0.26–0.28 | 0.19–0.23 | ≥ 0.142 |
| recruiting share | 0.15–0.17 | 0.91–0.93 | 0.88–0.90 | 0.62–0.70 | candidate ≥ 0.45 |

- **Adoption needs code and decision G-8.** Centring is family V: the growth profile would transform the stored
  vectors on read (placement B), with the mean kept in the growth run, and description would apply the same transform
  when it picks medoids. Search would rank by the raw cosine while the map groups by the centred one (section "What
  adoption needs").
- **The map needs its own analytics values.** Under the `demo` analytics profile (level-1 resolution 1, level-2
  0.5), the centred graph's top level is 16 communities, two of which hold 95 % of the memberships. At level-1
  resolution 4 and level-2 resolution 2 it is 33 communities, 15 of which are needed for 95 %. Neither control
  reaches a readable top level at any resolution, since each of its isolated concepts stays a top-level circle of its
  own (section "The map's shape").
- **The proposed health bounds of G-9 hold as candidates, but one separates nothing.** Every graph centred on its
  mean but `centred-abtt`'s hold-out holds each candidate but the level ratio, which holds under the map's own
  resolutions; that hold-out over-merges and fails the level-2 candidate (4–6 communities). Every uncentred graph,
  the Qwen3 control included, misses at least three. The agreement candidate, above a random grouping, holds for
  every graph, the live Gemini one included (section "Candidate health bounds").

## Data and controls

The vectors come from a fresh load of the demonstration's 150 public article titles on a scratch stack, one corpus
bound to the `gemini` embedding profile (768 dimensions) and one to `qwen3` (1,024), each exported with its documents.
Both hold 9,536 chunks in 27 batches, the same chunks, documents and batch bounds as the load of [the growth-profile
report](gemini-growth-profile.md#method); 4 vectors of each model differ from that load's, from one revised article.
Both controls were grown again through the engine and the analytics service under the graph image's numeric settings
and matched the fresh stack's health report number for number (`control_passed` in both result files):

| Control | Concepts | Memberships | Related pairs | Isolated | Components | Entity edges |
|---|---:|---:|---:|---:|---:|---:|
| Gemini (factor 0.33, 21 peers) | 491 | 25,803 | 454 | 135 | 144 | 1,969 |
| Qwen3 (factor 0.9, 7 peers) | 487 | 24,876 | 507 | 56 | 66 | 5,532 |

The latent growth reads only the vectors and the batch bounds, and its path depends on every row: the 4 changed
vectors, in batch 14, and differences below the fifth decimal in the others move the stack's Gemini graph from 522
concepts to 491 and Qwen3's from 500 to 487. The seeds move them as much (Gemini 491–567, Qwen3 487–512).

The bounds `verdict.py` drew from the Qwen3 control's three seeds:

| Marker | Bound |
|---|---|
| latent isolated share | at most 0.3233 |
| supergraph isolated share | at most 0.1706 |
| single-member share | at most 0.2623 |
| ten largest concepts' share | at most 0.5165 |
| supergraph giant-component share | at least 0.6856 |
| level-2 communities | 10 to 108 |
| concepts (guard) | 300 to 700 |
| agreement with the documents (guard) | at least 0.1417: the control's lowest seed, 0.1917, less the margin 0.05 |

The Gemini control fails all six bounds and the agreement guard.

## The arms

Each arm grew at seeds 42, 7 and 1234 under the `demo` analytics profile; `verdict.py` judged the result files. The
ranges are over the three seeds.

| Arm | Family | ρ | Factor | Peers | Supergraph isolated share | Giant-component share | Single-member share | Ten largest | Level-2 communities | AMI with the documents | No worse | Reduces fragmentation | Hold-out |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| control-qwen3 | control | | 0.9 | 7 | 0.11–0.14 | 0.76–0.84 | 0.19–0.22 | 0.45–0.49 | 70–89 | 0.19–0.23 | yes | | |
| control-gemini | control | | 0.33 | 21 | 0.27–0.30 | 0.66–0.69 | 0.54–0.63 | 0.90 | 160–191 | 0.06–0.19 | no | | |
| transfer | P | 0.433 | none | 34 | 0.07–0.14 | 0.86–0.93 | 0.40–0.46 | 0.94–0.96 | 14–20 | 0.09 | no | no | |
| transfer-full | P | 0.433 | none | 23 | 0.19–0.25 | 0.73–0.79 | 0.39–0.42 | 0.95–0.96 | 63–76 | 0.04–0.12 | no | no | |
| raw | P | | 0.33 | 22 | 0.27–0.29 | 0.66–0.69 | 0.54–0.63 | 0.90 | 157–195 | 0.06–0.21 | no | no | |
| tolerance | P | 0.433 | 0.34 | 21 | 0.24–0.28 | 0.69–0.74 | 0.55 | 0.91–0.93 | 142–162 | 0.04–0.06 | no | no | |
| tolerance-mixture | P | 0.433 | 0.34 | 22 | 0.24–0.28 | 0.69–0.74 | 0.55–0.56 | 0.91–0.93 | 148–167 | 0.04–0.07 | no | no | |
| mixture | P | 0.433 | 0.33 | 22 | 0.29–0.31 | 0.65–0.70 | 0.55–0.65 | 0.90–0.91 | 183–189 | 0.06–0.20 | no | no | |
| step | P | 0.433 | 0.33 | 20 | 0.25–0.32 | 0.64–0.71 | 0.57–0.63 | 0.88–0.90 | 175–259 | 0.06–0.13 | no | no | |
| soft-merge | P | 0.433 | 0.33 | 31 | 0.27–0.28 | 0.69–0.71 | 0.56–0.64 | 0.93–0.94 | 150–157 | 0.06–0.12 | no | no | |
| centred-transfer | V | 1.256 | none | 5 | 0.020–0.046 | 0.95–0.98 | 0.03–0.04 | 0.18–0.19 | 10–19 | 0.27–0.29 | yes | yes | yes |
| centred-frozen-transfer | V | 1.222 | none | 5 | 0.030–0.065 | 0.93–0.96 | 0.05–0.06 | 0.22–0.23 | 16–29 | 0.25–0.27 | yes | yes | yes |
| centred | V | | 1.12 | 4 | 0.046–0.059 | 0.93–0.95 | 0.05–0.07 | 0.17–0.19 | 28–33 | 0.26–0.30 | yes | yes | yes |
| centred-frozen | V | | 1.09 | 4 | 0.053–0.070 | 0.91–0.94 | 0.08–0.09 | 0.20–0.22 | 32–44 | 0.24–0.29 | yes | yes | yes |
| centred-abtt | V | | 1.21 | 4 | 0.011–0.022 | 0.97–0.99 | 0.03–0.04 | 0.12–0.13 | 10–16 | 0.18–0.20 | yes | yes | no |
| qwen3-centred (check) | | | 1.12 | 4 | 0.054–0.063 | 0.93–0.94 | 0.04–0.06 | 0.15–0.16 | 33–39 | 0.25–0.29 | yes | | |

The latent isolated share, the sixth primary marker, follows the supergraph's: 0.09–0.23 for the centred arms,
0.16–0.64 for the uncentred Gemini arms and 0.26–0.29 for the control. `transfer` and `transfer-full` also fail the
concept guard, with 103–135 and 269–285 concepts.

**Why a growth profile alone fails.** Two mechanisms make the live map, and the profile reaches only the first.

- **The starved first batch.** Gemini's K-sweep stops at 60–80 atoms where Qwen3's reaches its cap of 200. Scaling the
  reconstruction tolerance by ρ repairs it: `transfer-full`, `tolerance` and `tolerance-mixture` reach 200 atoms at
  every seed. Every arm that keeps the parity tolerance (`raw`, `mixture`, `step`, `soft-merge`, `transfer`) stays
  at 60–80.
- **The hubs.** With the first batch repaired, the first-batch concepts still end with 97–99 % of the memberships,
  and the ten largest concepts with 91–96 %. Every chunk lies within a narrow cosine band of the same few centroids
  (the nearest-neighbour cosines of Gemini's vectors span 0.82–0.93 from 5 % to 95 %, against 0.57–0.82 for Qwen3's),
  so the first concepts recruit everything and later ones recruit few: 19–30 % of these arms' concepts gain a member
  after their first batch, against 62–70 % of the control's. No threshold separates chunks inside that band, and the
  concepts follow the band rather than the documents: these arms agree with the documents at 0.04–0.12.

**Why centring works.** Subtracting the mean removes the component every vector shares. Centred, both models have
nearly the same geometry (mean cosine 0, nearest-neighbour median 0.63 against 0.61, hubness 1.44 against 1.41), and
each centred row keeps 82 % of its ten nearest neighbours. The transferred values then fall in the range where they
separate chunks: in the centred arms 81–95 % of the concepts recruit after their first batch, and the first batch
holds about half the memberships instead of 96–97 %.

**Which centring.** The fitted `centred` arm grows to the count target (442–501 concepts at factor 1.12) and holds
every bound too, but 23–27 of its 28–33 level-2 communities are single concepts; the transferred arms let the count
follow the geometry (346–395) and leave 7–25. Its twin with the frozen mean, `centred-frozen`, does the same (483–506
concepts at factor 1.09, 27–35 single concepts among 32–44). Removing the eight leading directions as well
(`centred-abtt`) holds the bounds at 10–16 level-2 communities, at the readable floor, with one of them holding 95 %
of the memberships at every seed, and agrees least with the documents of the centred arms (0.18–0.20); on the first
load's vectors it fell below the floor (5–10).

**The check on Qwen3.** Centring Qwen3's vectors, at its own fitted factor, also improves its graph: the supergraph
isolated share falls from 0.11–0.14 to 0.054–0.063, the ten largest concepts' share from 0.45–0.49 to 0.15–0.16, and
the agreement with the documents rises from 0.19–0.23 to 0.25–0.29. Gemini gains more in ratio (the ten largest fall
about fivefold and the isolated share five- to tenfold, against about threefold and twofold for Qwen3), as the plan
predicted, but the shared component is not Gemini's alone: it shapes the control's hubs as well. A frozen mean is
therefore a candidate step for any model the engine grows, not a repair for one model.

**The values are stable.** The transfer reads only the two cosine distributions and the mean cosine, so the values
barely move with the sample the mean comes from:

| Value | Qwen3 control | Gemini, live (0.33) | whole corpus's mean | first 3 batches' mean (proposed) | first 14 batches' mean (hold-out) |
|---|---:|---:|---:|---:|---:|
| ρ | | | 1.2564 | 1.2218 | 1.2638 |
| `min_assign_threshold` | 0.37 | 0.769 | 0.1928 | 0.2193 | 0.1951 |
| `max_assign_threshold` | 0.505 | 0.8185 | 0.3984 | 0.4232 | 0.3967 |
| `soft_merge_low` | 0.595 | 0.8515 | 0.5119 | 0.5157 | 0.5151 |
| `min_activation_alignment` | 0.28 | 0.736 | 0.0742 | 0.1058 | 0.0719 |
| `related_to_min_weight` | 0.235 | 0.7195 | 0.0247 | 0.0577 | 0.0212 |
| `reconstruction_error_tolerance` | 0.015 | 0.015 | 0.0188 | 0.0183 | 0.0190 |
| `dead_concept_penalty` | 0.05 | 0.05 | 0.0628 | 0.0611 | 0.0632 |
| `max_centroid_step` | 0.1 | 0.1 | 0.1121 | 0.1105 | 0.1124 |
| `mixture_ratio` | 0.8 | 0.8 | 0.7487 | 0.7556 | 0.7472 |
| `related_to_peer_count` | 7 | 21 | 5 | 5 | 5 |

**The hold-outs.** Each transferred centred arm took its mean, ρ and quantile maps from batches 1–14 (4,964 of
9,536 chunks), grew on to batch 27 at three seeds with nothing refitted, and was no worse than the control:
`centred-transfer` with 356–372 concepts, a supergraph isolated share of 0.022–0.035 and 11–19 level-2 communities;
`centred-frozen-transfer` as in the answer's table. The fitted centred arms refitted their factor and peers on the
same batches against the control's counts after them: `centred` (factor 1.12, 4 peers) grew 457–497 concepts with a
supergraph isolated share of 0.050–0.068 and 30–35 level-2 communities, and `centred-frozen` (1.10, 4 peers) 434–458,
0.051–0.077 and 29–38, both no worse than the control. `centred-abtt` (1.22, 4 peers) fails with 4–6 level-2
communities, below the floor of 10: the over-merging its full run already showed (10–16).

## The map's shape

`shape` redraws a saved graph's related pairs and reruns the analytics service's detection over a grid of peers
(5, 7, 10), `lambda_ent` (0.25, 0.5, 1) and both resolutions (level 1: 1–6; level 2: 0.5–3), without regrowing
(plan revision 3). On seed 42's graph, at `lambda_ent` 0.5 and each arm's fitted peers, the level-1 and level-2
communities, the level-2 communities that hold 95 % of the memberships, the level-2 communities of one concept, and
the level-1 to level-2 ratio:

| Resolutions (level 1, level 2) | `centred-frozen-transfer` (5 peers) | `centred-transfer` (5 peers) | Qwen3 control (7 peers) | Gemini control (10 peers, the grid's largest; its own 21 is outside the grid) |
|---|---|---|---|---|
| 1, 0.5 (`demo`) | 21 / 16 / 2 / 12 / 1.31 | 14 / 10 / 2 / 7 / 1.4 | 79 / 73 / 3 / 56 / 1.08 | 190 / 183 / 1 / 151 / 1.04 |
| 2, 1 | 32 / 21 / 6 / 12 / 1.52 | 26 / 14 / 5 / 7 / 1.86 | 92 / 78 / 6 / 56 / 1.18 | 200 / 191 / 3 / 151 / 1.05 |
| 3, 1.5 | 44 / 26 / 9 / 12 / 1.69 | 37 / 20 / 11 / 7 / 1.85 | 99 / 84 / 12 / 56 / 1.18 | 205 / 192 / 6 / 151 / 1.07 |
| **4, 2** | **57 / 33 / 15 / 12 / 1.73** | **49 / 26 / 15 / 7 / 1.89** | 108 / 90 / 15 / 56 / 1.2 | 214 / 199 / 6 / 151 / 1.08 |
| 6, 3 | 80 / 45 / 25 / 12 / 1.78 | 73 / 37 / 24 / 8 / 1.97 | 128 / 99 / 24 / 58 / 1.29 | 225 / 205 / 10 / 151 / 1.1 |

- **The resolutions, not the peers or the entity weight, shape the top level.** Of the 225 points of each centred
  graph, 87 and 91 give a readable top level (10–40 level-2 communities, at least 5 needed for 95 %, level 1 at least
  1.5 times level 2); at level-1 resolution 4 and level-2 resolution 2, every peers and `lambda_ent` value gives
  19–34 level-2 communities, 12–18 of them needed for 95 %. More peers join the isolated concepts (12 single-concept
  communities at 5 peers, 7 at 7 and at 10, on `centred-frozen-transfer`) and add related pairs (472, 711, 1,086).
- **The controls cannot be made readable by analytics.** Each isolated concept is a community at both levels, so
  Qwen3's top level never falls below 49 single concepts (56 at its own 7 peers), and Gemini's live graph never below
  151. Fragmentation is a growth matter; the resolutions only divide what is connected.
- **Modularity falls as the resolution rises** (0.38 at the `demo` values, 0.24 at 4 and 2): the standard modularity
  of a finer partition, not a worse one.
- **Proposed analytics values for the centred Gemini profile:** level-1 resolution 4, level-2 resolution 2,
  `lambda_ent` 0.5, the rest of `demo`. They are inputs for the analytics calibration (A-2), read on one seed's graph;
  the `demo` profile is bound by Qwen3 corpora too and is not changed.

## Candidate health bounds (G-9)

Scored at each arm's worst seed under the `demo` analytics profile:

| Candidate | Value | Qwen3 control | Gemini control | Uncentred Gemini arms (P) | Centred on the mean |
|---|---|---|---|---|---|
| supergraph giant-component share | at least 0.70 | holds | fails | `transfer` and `transfer-full` hold, the fitted arms fail | holds |
| supergraph isolated share | at most 0.18 | holds | fails | `transfer` holds, the rest fail | holds |
| ten largest concepts' share | at most 0.30 | fails | fails | fail | holds |
| single-member share | at most 0.15 | fails | fails | fail | holds |
| recruiting share | at least 0.45 | holds | fails | fail | holds |
| level-2 communities | 10 to 100 | holds | fails | `transfer` and `transfer-full` hold, the fitted arms fail | holds, but `centred-abtt`'s hold-out fails (4–6) |
| level-1 to level-2 ratio | at least 1.5 | fails | fails | fail | fails under `demo`; 1.7–1.9 at resolutions 4 and 2 on the two graphs `shape` read |
| agreement with the documents | above a random grouping's (AMI above 0) | holds | holds | hold | holds |

"Centred on the mean" is `centred`, `centred-frozen`, `centred-transfer`, `centred-frozen-transfer` and both their
hold-outs, `centred-abtt` and its hold-out, and the check `qwen3-centred`. `centred-abtt`'s hold-out holds every
candidate but the level-2 count, the level ratio included (1.8–2.5 under `demo`).

**Proposed for G-9: the first seven candidates' values as they stand,** with the level-1 to level-2 ratio read under the
corpus's own analytics values. On this corpus every one of them but the ratio holds for each graph centred on its mean
but `centred-abtt`'s hold-out, which fails the level-2 count by over-merging, the failure of its hold-out verdict; every
uncentred graph, the Qwen3 control included, misses at least three. No value needs moving to draw that line, and the
level-2 candidate marks an over-merged graph too. **The agreement candidate separates nothing:** the adjusted agreement
of any grouping that follows the texts is above a random one's, and the live Gemini graph's is too. Nor does another
absolute value separate the graphs: the uncentred arms reach 0.21 at their best seed and `centred-abtt` starts at 0.18.
Agreement stays the relative guard of the rule, against a control on the same corpus. The values are validated on one
corpus and one pair of models; Stage 5 validates them on the scale corpus's sample before they gate anything.

## What adoption needs

The adoption rule picks the cheapest family that is no worse than the control and passes its hold-out. No P arm is no
worse than the control, so the choice falls to family V, which needs code and decisions. Family M (`clustering` and
`clustering-centred`, a paid re-embedding) was not run: family V already holds and the rule stops at the cheapest
family that does.

1. **G-8: where the mean lives.** A mean from the corpus's first batches allows only placement B: the growth profile
   centres the vectors it reads, with the mean kept in the growth run, and description applies the same transform when
   it picks medoids. A corpus loaded in one go, as the demonstration's is, has its first three batches before the
   first growth; a corpus that grows a batch at a time would wait for its third batch, or regrow its first two once
   the mean is known. A mean kept as a constant of the model would allow placement A as well, but one corpus cannot
   show that a mean transfers to another.
2. **Search under B.** The map groups by the centred cosine while dense search ranks by the raw one. Each centred row
   keeps 82 % of its ten nearest neighbours, the number the owner's acceptance of the two-space design (condition 3 of
   04 §3.3) would rest on; otherwise the query path re-ranks in the centred space and the retrieval gate runs.
3. **An analytics profile for the map** with the resolutions above, bound to Gemini corpora (A-2).
4. **A scratch corpus regrown under the adopted profiles,** and the owner's look at its map, before the `gemini`
   growth profile changes.

## Method

- Vectors: a fresh load of the 150 titles on a scratch stack, one corpus per embedding profile, exported with
  `topology.py export --texts` (vectors, batch bounds, documents, text hashes, recorded mentions and anchors). The
  extractor ran on the processor. The files hold the texts' content and stay outside the repository. The first round
  of this report ran on the earlier load's vectors, which held no documents; plan revision 4 records the change.
- On the scratch stack, the Gemini corpus's second growth job read its memberships through a plan that the
  statistics of the Qwen3 corpus, loaded first, had chosen, and ran for ten minutes; its statistics were refreshed and
  the job retried. The harness then matched that stack number for number, so the retry changed nothing measured.
- Every growth ran through `ig_graph.engine` and every panel through the analytics service's supergraph, detection and
  health functions, in a process of its own with one numeric thread under the graph image's settings
  (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `OPENBLAS_CORETYPE=Haswell`).
- Rules: `design.json` at plan revision 4; each result file records the design's hash and the commit it ran at.
- Commands, from the repository root, with the vectors' folder as `<dir>`:
  `python tools/topology/topology.py run tools/topology/design.json <dir> <arm> [--holdout]`,
  `python tools/topology/topology.py shape tools/topology/design.json <dir> <arm>`,
  `python tools/topology/verdict.py tools/topology/design.json <dir> --table`.
- Cost: two loads of the 150 titles, one of them embedded through Vertex AI (about one million tokens); on the
  processor, 16 arms, five hold-outs and four `shape` grids of 225 points; no GPU for the arms.
