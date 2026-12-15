# Gemini graph topology: results (issue #206)

Question ([plan](../plans/gemini-topology-experiments.md), revisions 1–3): which change, if any, gives the vectors
of gemini-embedding-001 a graph **no worse than the Qwen3 control** by network markers, connected, traversable and
readable as a mind map, and can the change come from a rule a future embedding model can reuse? Every rule was fixed
in `tools/topology/design.json` before the arm it judges ran; the [calibration](../ssd/services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model)
it tests is PL-110.

## Answer

- **Centring repairs Gemini's graph; a growth profile alone does not.** With the vectors' mean subtracted and every
  value transferred by the cone ratio and the quantile maps, with no search, Gemini's graph holds all six primary
  bounds at all three seeds, and holds them again in the hold-out, where everything taken from the data comes from
  the first 14 of 27 batches. Without centring, the transferred profiles leave the ten largest concepts with 95 % of
  the memberships and grow under 300 concepts (section "The arms").
- **The proposed calibration is `centred-frozen-transfer`:** subtract the mean of the corpus's first three batches
  (1,052 of 9,536 chunks), scale each vector to unit length, and grow under the values below. Its graph is healthier
  than the Qwen3 control on every primary marker:

| Marker (3 seeds) | Gemini, live profile | `centred-frozen-transfer` | its hold-out | Qwen3 control | Bound |
|---|---:|---:|---:|---:|---:|
| concepts | 522–569 | 370–399 | 414–470 | 480–505 | 300–700 |
| supergraph isolated share | 0.28–0.30 | 0.018–0.033 | 0.054–0.060 | 0.12–0.16 | ≤ 0.205 |
| supergraph giant-component share | 0.66–0.69 | 0.96–0.98 | 0.92–0.94 | 0.78–0.81 | ≥ 0.740 |
| latent isolated share | 0.61–0.63 | 0.13–0.15 | 0.22–0.24 | 0.26–0.32 | ≤ 0.382 |
| single-member share | 0.57–0.62 | 0.04–0.07 | 0.05–0.08 | 0.21–0.25 | ≤ 0.286 |
| ten largest concepts' share | 0.90 | 0.21–0.22 | 0.21–0.22 | 0.46–0.50 | ≤ 0.543 |
| level-2 communities | 169–197 | 10–17 | 29–37 | 81–93 | 10–105 |
| recruiting share | 0.14–0.16 | 0.90–0.92 | 0.86–0.90 | 0.62–0.63 | candidate ≥ 0.45 |

- **No verdict can be given yet.** The exported vectors hold no documents, so the agreement guard (AMI with the
  documents) is unknown, and the rule gives no verdict without it. Measuring it needs a fresh load of the 150 titles
  under both embedding profiles, which sends the texts to Vertex AI again: the owner's call.
- **Adoption needs code and decision G-8.** Centring is family V: the growth profile would transform the stored
  vectors on read (placement B), with the mean kept in the growth run, and description would apply the same transform
  when it picks medoids. Search would rank by the raw cosine while the map groups by the centred one (section "What
  adoption needs").
- **The map needs its own analytics values.** Under the `demo` analytics profile (level-1 resolution 1, level-2
  0.5), the centred graph's top level is 10–17 communities, two of which hold 95 % of the memberships. At level-1
  resolution 4 and level-2 resolution 2 it is 25–27 communities, 14 of which are needed for 95 %, with level 1 about
  twice as fine. Neither control reaches a readable top level at any resolution, since each of its isolated concepts
  stays a top-level circle of its own (section "The map's shape").
- **The proposed health bounds of G-9 hold as candidates.** Together they separate every graph centred on its mean
  from every uncentred one; the Qwen3 control misses three of them (section "Candidate health bounds").

## Data and controls

The vectors are the two corpora of [the growth-profile report](gemini-growth-profile.md#method): the demonstration's
150 public article titles, 9,536 chunks in 27 batches, embedded once by Gemini (768 dimensions) and once by Qwen3
(1,024). Both controls were grown again through the engine and the analytics service under the graph image's numeric
settings and matched the stack's health report number for number (`control_passed` in both result files):

| Control | Concepts | Memberships | Related pairs | Isolated | Components | Entity edges |
|---|---:|---:|---:|---:|---:|---:|
| Gemini (factor 0.33, 21 peers) | 522 | 25,609 | 484 | 144 | 153 | 2,440 |
| Qwen3 (factor 0.9, 7 peers) | 500 | 25,010 | 477 | 62 | 75 | 5,281 |

The bounds `verdict.py` drew from the Qwen3 control's three seeds:

| Marker | Bound |
|---|---|
| latent isolated share | at most 0.3816 |
| supergraph isolated share | at most 0.2052 |
| single-member share | at most 0.2861 |
| ten largest concepts' share | at most 0.543 |
| supergraph giant-component share | at least 0.7402 |
| level-2 communities | 10 to 105 |

The Gemini control fails all six.

## The arms

Each arm grew at seeds 42, 7 and 1234 under the `demo` analytics profile; `verdict.py` judged the result files. The
ranges are over the three seeds; "unknown" is the rule's answer while the agreement with the documents cannot be
measured.

| Arm | Family | ρ | Factor | Peers | Supergraph isolated share | Giant-component share | Single-member share | Ten largest | Level-2 communities | No worse | Reduces fragmentation | Hold-out |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|
| control-qwen3 | control | | 0.9 | 7 | 0.12–0.16 | 0.78–0.81 | 0.21–0.25 | 0.46–0.50 | 81–93 | unknown | | |
| control-gemini | control | | 0.33 | 21 | 0.28–0.30 | 0.66–0.69 | 0.57–0.62 | 0.90 | 169–197 | no | | |
| transfer | P | 0.433 | none | 32 | 0.13–0.16 | 0.84–0.87 | 0.44–0.45 | 0.95–0.96 | 16–36 | no | no | |
| transfer-full | P | 0.433 | none | 23 | 0.17–0.22 | 0.73–0.82 | 0.40–0.42 | 0.95–0.96 | 55–74 | no | no | |
| raw | P | | 0.33 | 21 | 0.28–0.30 | 0.66–0.69 | 0.57–0.62 | 0.90 | 169–197 | no | no | |
| tolerance | P | 0.433 | 0.34 | 19 | 0.26 | 0.69–0.72 | 0.53–0.56 | 0.89–0.94 | 158–161 | no | no | |
| tolerance-mixture | P | 0.433 | 0.34 | 18 | 0.24–0.26 | 0.70–0.72 | 0.52–0.57 | 0.91–0.94 | 157–160 | no | no | |
| mixture | P | 0.433 | 0.33 | 22 | 0.27–0.31 | 0.67–0.68 | 0.57–0.62 | 0.90 | 175–204 | no | no | |
| step | P | 0.433 | 0.33 | 19 | 0.27–0.29 | 0.66–0.71 | 0.57–0.64 | 0.88–0.90 | 186–216 | no | no | |
| soft-merge | P | 0.433 | 0.33 | 31 | 0.30–0.33 | 0.65–0.68 | 0.60–0.66 | 0.92–0.94 | 182–207 | no | no | |
| centred-transfer | V | 1.256 | none | 5 | 0.023–0.032 | 0.97–0.98 | 0.02–0.03 | 0.18–0.19 | 10–14 | unknown | yes | unknown |
| centred-frozen-transfer | V | 1.222 | none | 5 | 0.018–0.033 | 0.96–0.98 | 0.04–0.07 | 0.21–0.22 | 10–17 | unknown | yes | unknown |
| centred | V | | 1.11 | 4 | 0.048–0.056 | 0.94 | 0.06–0.09 | 0.18–0.19 | 30–32 | unknown | yes | |
| centred-frozen | V | | 1.09 | 4 | 0.036–0.064 | 0.92–0.95 | 0.07–0.09 | 0.21–0.23 | 24–37 | unknown | yes | |
| centred-abtt | V | | 1.21 | 4 | 0.006–0.017 | 0.98–0.99 | 0.03 | 0.12 | 5–10 | no | yes | |
| qwen3-centred (check) | | | 1.12 | 4 | 0.042–0.057 | 0.92–0.94 | 0.04–0.06 | 0.15–0.16 | 31–39 | unknown | | |

The latent isolated share, the sixth primary marker, follows the supergraph's: 0.13–0.16 for the two transferred
centred arms, 0.10–0.24 for the other centred ones, 0.23–0.67 for the uncentred Gemini arms and 0.26–0.32 for the
control.

**Why a growth profile alone fails.** Two mechanisms make the live map, and the profile reaches only the first.

- **The starved first batch.** Gemini's K-sweep stops at 60–80 atoms where Qwen3's reaches its cap of 200. Scaling the
  reconstruction tolerance by ρ repairs it: `transfer-full`, `tolerance` and `tolerance-mixture` reach 199–200 atoms
  at every seed. Every arm that keeps the parity tolerance (`raw`, `mixture`, `step`, `soft-merge`, `transfer`) stays
  at 60–80.
- **The hubs.** With the first batch repaired, the first-batch concepts still end with 97–99 % of the memberships,
  and the ten largest concepts with 89–96 %. Every chunk lies within a narrow cosine band of the same few centroids
  (the nearest-neighbour cosines of Gemini's vectors span 0.82–0.93 from 5 % to 95 %, against 0.57–0.82 for Qwen3's),
  so the first concepts recruit everything and later ones recruit few: 18–31 % of these arms' concepts gain a member
  after their first batch, against 62–63 % of the control's. No threshold separates chunks inside that band.

**Why centring works.** Subtracting the mean removes the component every vector shares. Centred, both models have
nearly the same geometry (mean cosine 0, nearest-neighbour median 0.63 against 0.61, hubness 1.44 against 1.41), and
each centred row keeps 82 % of its ten nearest neighbours. The transferred values then fall in the range where they
separate chunks: in the centred arms 90–96 % of the concepts recruit after their first batch, and the first batch
holds about half the memberships instead of 96 %.

**Which centring.** The fitted `centred` arm grows to the count target (481–498 concepts at factor 1.11) and holds
every bound too, but 24–27 of its 30–32 level-2 communities are single concepts; the transferred arms let the count
follow the geometry (332–399) and leave 7–13. Its twin with the frozen mean, `centred-frozen`, does the same
(470–498 concepts at factor 1.09, 18–30 single concepts among 24–37). Removing the eight leading directions as well
(`centred-abtt`) overshoots: one level-2 community holds 95 % of the memberships, and level 2 falls to 5–10
communities, below the readable floor.

**The check on Qwen3.** Centring Qwen3's vectors, at its own fitted factor, also improves its graph: the supergraph
isolated share falls from 0.12–0.16 to 0.04–0.06 and the ten largest concepts' share from 0.46–0.50 to 0.15–0.16.
Gemini gains about twice as much in ratio (the ten largest fall fivefold, the isolated share about sixfold, against two-
to threefold for Qwen3), as the plan predicted, but the shared component is not Gemini's alone: it shapes the control's
hubs as well. A frozen mean is therefore a candidate step for any model the engine grows, not a repair for one model.

**The values are stable.** The transfer reads only the two cosine distributions and the mean cosine, so the values
barely move with the sample the mean comes from:

| Value | Qwen3 control | Gemini, live (0.33) | whole corpus's mean | first 3 batches' mean (proposed) | first 14 batches' mean (hold-out) |
|---|---:|---:|---:|---:|---:|
| ρ | | | 1.2564 | 1.2218 | 1.2638 |
| `min_assign_threshold` | 0.37 | 0.769 | 0.1928 | 0.2193 | 0.1951 |
| `max_assign_threshold` | 0.505 | 0.8185 | 0.3984 | 0.4232 | 0.3964 |
| `soft_merge_low` | 0.595 | 0.8515 | 0.5119 | 0.5157 | 0.5151 |
| `min_activation_alignment` | 0.28 | 0.736 | 0.0742 | 0.1058 | 0.0719 |
| `related_to_min_weight` | 0.235 | 0.7195 | 0.0247 | 0.0577 | 0.0212 |
| `reconstruction_error_tolerance` | 0.015 | 0.015 | 0.0188 | 0.0183 | 0.0190 |
| `dead_concept_penalty` | 0.05 | 0.05 | 0.0628 | 0.0611 | 0.0632 |
| `max_centroid_step` | 0.1 | 0.1 | 0.1121 | 0.1105 | 0.1124 |
| `mixture_ratio` | 0.8 | 0.8 | 0.7487 | 0.7556 | 0.7472 |
| `related_to_peer_count` | 7 | 21 | 5 | 5 | 4 |

**The hold-outs.** Each transferred centred arm took its mean, ρ and quantile maps from batches 1–14 (4,964 of
9,536 chunks), grew on to batch 27 at three seeds with nothing refitted, and held every primary bound:
`centred-transfer` with 337–367 concepts, a supergraph isolated share of 0.030–0.055 and 13–24 level-2 communities;
`centred-frozen-transfer` as in the answer's table. They ran once every primary bound held, before the agreement
guard could be measured. The fitted centred arms' hold-outs wait for the verdict the plan asks before one runs.

## The map's shape

`shape` redraws a saved graph's related pairs and reruns the analytics service's detection over a grid of peers
(5, 7, 10), `lambda_ent` (0.25, 0.5, 1) and both resolutions (level 1: 1–6; level 2: 0.5–3), without regrowing
(plan revision 3). On seed 42's graph, at `lambda_ent` 0.5 and each arm's fitted peers, the level-1 and level-2
communities, the level-2 communities that hold 95 % of the memberships, the level-2 communities of one concept, and
the level-1 to level-2 ratio:

| Resolutions (level 1, level 2) | `centred-frozen-transfer` (5 peers) | `centred-transfer` (5 peers) | Qwen3 control (7 peers) | Gemini control (10 peers) |
|---|---|---|---|---|
| 1, 0.5 (`demo`) | 15 / 12 / 2 / 7 / 1.25 | 16 / 10 / 2 / 8 / 1.6 | 86 / 81 / 3 / 62 / 1.06 | 200 / 192 / 1 / 161 / 1.04 |
| 2, 1 | 26 / 15 / 6 / 7 / 1.73 | 24 / 15 / 6 / 8 / 1.6 | 98 / 86 / 7 / 62 / 1.14 | 207 / 199 / 3 / 161 / 1.04 |
| 3, 1.5 | 40 / 20 / 9 / 7 / 2.0 | 38 / 21 / 11 / 8 / 1.81 | 107 / 92 / 11 / 62 / 1.16 | 215 / 204 / 5 / 161 / 1.05 |
| **4, 2** | **54 / 27 / 14 / 7 / 2.0** | **52 / 25 / 14 / 8 / 2.08** | 116 / 96 / 14 / 62 / 1.21 | 224 / 210 / 6 / 161 / 1.07 |
| 6, 3 | 78 / 42 / 26 / 7 / 1.86 | 76 / 39 / 25 / 8 / 1.95 | 138 / 106 / 22 / 62 / 1.30 | 231 / 215 / 8 / 161 / 1.07 |

- **The resolutions, not the peers or the entity weight, shape the top level.** The 225 points of each centred graph
  give a readable top level (10–40 level-2 communities, at least 5 needed for 95 %, level 1 at least 1.5 times level
  2) at 90 and 93 points; at level-1 resolution 4 and level-2 resolution 2, every peers and `lambda_ent` value gives
  20–29 level-2 communities, 12–17 of them needed for 95 %. More peers join the isolated concepts (7 single-concept
  communities at 5 peers, 5 at 7, 4 at 10) and add related pairs (481, 726, 1,087).
- **The controls cannot be made readable by analytics.** Each isolated concept is a community at both levels, so
  Qwen3's top level never falls below 62 single concepts, and Gemini's live graph never below 161. Fragmentation is
  a growth matter; the resolutions only divide what is connected.
- **Modularity falls as the resolution rises** (0.39 at the `demo` values, 0.24 at 4 and 2): the standard modularity
  of a finer partition, not a worse one.
- **Proposed analytics values for the centred Gemini profile:** level-1 resolution 4, level-2 resolution 2,
  `lambda_ent` 0.5, the rest of `demo`. They are inputs for the analytics calibration (A-2), read on one seed's graph;
  the `demo` profile is bound by Qwen3 corpora too and is not changed.

## Candidate health bounds (G-9)

Scored at each arm's worst seed under the `demo` analytics profile:

| Candidate | Value | Qwen3 control | Gemini control | Uncentred Gemini arms (P) | Centred on the mean | `centred-abtt` |
|---|---|---|---|---|---|---|
| supergraph giant-component share | at least 0.70 | holds | fails | `transfer` and `transfer-full` hold, the fitted arms fail | holds | holds |
| supergraph isolated share | at most 0.18 | holds | fails | `transfer` holds, the rest fail | holds | holds |
| ten largest concepts' share | at most 0.30 | fails | fails | fail | holds | holds |
| single-member share | at most 0.15 | fails | fails | fail | holds | holds |
| recruiting share | at least 0.45 | holds | fails | fail | holds | holds |
| level-2 communities | 10 to 100 | holds | fails | `transfer` and `transfer-full` hold, the fitted arms fail | holds | fails |
| level-1 to level-2 ratio | at least 1.5 | fails | fails | fail | fails under `demo`; 2.0–2.1 at resolutions 4 and 2 on the two graphs `shape` read | holds |
| agreement with the documents | above a random grouping's | not measured | not measured | not measured | not measured | not measured |

"Centred on the mean" is `centred`, `centred-frozen`, `centred-transfer` and `centred-frozen-transfer` with both
hold-outs, and the check `qwen3-centred`.

**Proposed for G-9: the candidates' values as they stand,** with the level-1 to level-2 ratio read under the corpus's
own analytics values. On this corpus every candidate but the ratio holds for each graph centred on its mean; every
uncentred graph, the Qwen3 control included, misses at least three; and `centred-abtt`, which over-merges, misses the
level-2 range. No value needs moving to draw that line. They are validated on one corpus and one pair of models;
Stage 5 validates them on the scale corpus's sample before they gate anything.

## What adoption needs

The adoption rule picks the cheapest family that is no worse than the control and passes its hold-out. No P arm is no
worse than the control, so the choice falls to family V, which needs code and decisions:

1. **The agreement guard.** A fresh load of the 150 titles under both embedding profiles, exported with documents,
   measures the agreement with the documents and lets the rule give its verdict. It sends the texts to Vertex AI
   again (about one million tokens).
2. **G-8: where the mean lives.** A mean from the corpus's first batches allows only placement B: the growth profile
   centres the vectors it reads, with the mean kept in the growth run, and description applies the same transform when
   it picks medoids. A corpus loaded in one go, as the demonstration's is, has its first three batches before the
   first growth; a corpus that grows a batch at a time would wait for its third batch, or regrow its first two once
   the mean is known. A mean kept as a constant of the model would allow placement A as well, but one corpus cannot
   show that a mean transfers to another.
3. **Search under B.** The map groups by the centred cosine while dense search ranks by the raw one. Each centred row
   keeps 82 % of its ten nearest neighbours, the number the owner's acceptance of the two-space design (condition 3 of
   04 §3.3) would rest on; otherwise the query path re-ranks in the centred space and the retrieval gate runs.
4. **An analytics profile for the map** with the resolutions above, bound to Gemini corpora (A-2).
5. **A scratch corpus regrown under the adopted profiles,** and the owner's look at its map, before the `gemini`
   growth profile changes.

## Method

- Vectors: the two corpora of [the growth-profile report](gemini-growth-profile.md#method), exported from the scratch
  stack with their batch bounds, recorded mentions and anchors, but no documents. They stay outside the repository.
- Every growth ran through `ig_graph.engine` and every panel through the analytics service's supergraph, detection and
  health functions, in a process of its own with one numeric thread under the graph image's settings
  (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `OPENBLAS_CORETYPE=Haswell`).
- Rules: `design.json` at plan revision 2 for the arms (revision 3 moved only the `shape` grid, which `run` does not
  read). A result file records the design's hash and the commit at the time it was written, so the round-2 files,
  written after revision 3 was committed, name revision 3's hash.
- Commands, from the repository root, with the vectors' folder as `<dir>`:
  `python tools/topology/topology.py run tools/topology/design.json <dir> <arm> [--holdout]`,
  `python tools/topology/topology.py shape tools/topology/design.json <dir> <arm>`,
  `python tools/topology/verdict.py tools/topology/design.json <dir> --table`.
- Cost: 242 growths, one to forty minutes each with up to eleven arms sharing sixteen cores, and four `shape` grids
  of 225 points; no GPU and no paid request.
