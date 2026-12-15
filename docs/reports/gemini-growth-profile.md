# Gemini growth profile (issue #206)

Question (04 §3.1; PL-109): which growth profile does a corpus embedded by gemini-embedding-001 bind? The `gemini`
embedding profile asks Vertex AI for 768 dimensions and scales each vector to unit length, without centring. The
`qwen3` growth profile was fitted to Qwen3's vectors ([stage 9's report](stage9-live-profile.md)), and a growth profile
belongs to the geometry of the vectors it grows.

## Answer

- **The `gemini` growth profile is the parity profile with the cosine distance of its five cosine-scale values
  multiplied by 0.33** (the graph service's `live.json`). On the texts of the demonstration's 150 public article
  titles (9,536 chunks in 27 batches), embedded by Gemini, it grows **522 concepts, 123 related pairs and 25,609
  memberships**. The same texts embedded by Qwen3 grow 500, 477 and 25,010 under the `qwen3` profile, the target.
- **It is not a calibration.** As in stage 9, the factor keeps the map from being a handful of concepts or a few
  thousand, by the same rule: the concept count nearest the target among factors that leave a related pair.
- **Gemini's vectors share a larger component.** Their mean pairwise cosine is 0.6555, against 0.2041 for Qwen3's
  on the same chunks, so every cosine-scale value must rise further. At Qwen3's factor, 0.9, Gemini's corpus grows
  4 concepts.
- **The related pairs are fitted apart: 21 peers** (`related_to_peer_count`, 7 in the parity profile). At seven
  peers the corpus keeps a quarter of Qwen3's related pairs (123 against 477), whatever the floor; 21 peers give 484.
  The peers and the floor are read only where the related pairs are drawn, after growth, so this fit moves no
  concept (section "The related pairs").
- **Its map is more fragmented than Qwen3's.** Gemini's corpus gathers its memberships in a few hub concepts: the
  ten largest hold 90 % of them, against 50 % under `qwen3`, and the median concept has one member, against five. No
  factor from 0.28 to 0.40 comes near Qwen3's spread (section "How the members spread"). On the stack its run found
  180 level-1 and 169 level-2 communities, with 144 concepts alone in theirs; Qwen3's corpus, 86, 81 and 62. The
  cause is the vectors' shared component, which the growth profile cannot remove; `IG_EMBEDDER=qwen3` gives the
  denser map.

## The grid

The five values the factor scales, `v ↦ 1 − s · (1 − v)`, are those the engine compares with a cosine
(`ig_graph.engine`); every other value of the parity profile is kept. The first grid, set before the sweep as stage
9's, is too coarse for these vectors: the concept count falls from 1,685 at 0.3 to 69 at 0.4, and its rule would
choose 0.4, 431 concepts from the target.

| factor | min_assign_threshold | max_assign_threshold | soft_merge_low | min_activation_alignment | related_to_min_weight | concepts | related pairs | memberships |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.3 | 0.790 | 0.835 | 0.865 | 0.760 | 0.745 | 1,685 | 260 | 22,653 |
| 0.4 | 0.720 | 0.780 | 0.820 | 0.680 | 0.660 | 69 | 43 | 27,460 |
| 0.5 | 0.650 | 0.725 | 0.775 | 0.600 | 0.575 | 28 | 29 | 27,696 |
| 0.6 | 0.580 | 0.670 | 0.730 | 0.520 | 0.490 | 14 | 28 | 26,993 |
| 0.7 | 0.510 | 0.615 | 0.685 | 0.440 | 0.405 | 7 | 17 | 18,335 |
| 0.8 | 0.440 | 0.560 | 0.640 | 0.360 | 0.320 | 4 | 6 | 10,645 |
| 0.9 | 0.370 | 0.505 | 0.595 | 0.280 | 0.235 | 4 | 6 | 10,645 |
| 1.0 (parity values) | 0.300 | 0.450 | 0.550 | 0.200 | 0.150 | 3 | 3 | 9,596 |

A second grid between 0.3 and 0.4, by 0.01, under the same rule:

| factor | min_assign_threshold | max_assign_threshold | soft_merge_low | min_activation_alignment | related_to_min_weight | concepts | related pairs | memberships |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.31 | 0.783 | 0.8295 | 0.8605 | 0.752 | 0.7365 | 1,061 | 196 | 23,701 |
| 0.32 | 0.776 | 0.824 | 0.856 | 0.744 | 0.728 | 774 | 148 | 24,850 |
| **0.33** | **0.769** | **0.8185** | **0.8515** | **0.736** | **0.7195** | **522** | **123** | **25,609** |
| 0.34 | 0.762 | 0.813 | 0.847 | 0.728 | 0.711 | 332 | 138 | 26,409 |
| 0.35 | 0.755 | 0.8075 | 0.8425 | 0.720 | 0.7025 | 229 | 89 | 27,008 |
| 0.36 | 0.748 | 0.802 | 0.838 | 0.712 | 0.694 | 160 | 80 | 27,381 |
| 0.37 | 0.741 | 0.7965 | 0.8335 | 0.704 | 0.6855 | 105 | 50 | 27,553 |
| 0.38 | 0.734 | 0.791 | 0.829 | 0.696 | 0.677 | 91 | 59 | 27,618 |
| 0.39 | 0.727 | 0.7855 | 0.8245 | 0.688 | 0.6685 | 75 | 45 | 27,512 |
| target: Qwen3's vectors, `qwen3` profile (0.9) | 0.370 | 0.505 | 0.595 | 0.280 | 0.235 | 500 | 477 | 25,010 |

0.33 is 22 concepts from the target, 0.34 is 168 and 0.32 is 274.

## The related pairs

A related pair is a mutual nearest neighbour among each concept's `related_to_peer_count` nearest, above the cosine
floor `related_to_min_weight` (`ig_graph.engine.calculate_knn_topology`). Both values are read only when a snapshot
draws the pairs, after growth, so they change no concept, membership or batch. On the 522 concepts of factor 0.33:

- **The floor is not what limits them.** At seven peers, lowering the floor from the fitted 0.7195 raises the pairs to
  at most 168, reached at 0.555 and unchanged down to 0.4.
- **The peers are.** Gemini's concepts share their nearest neighbours among a few, so few neighbourhoods are mutual.
  At the fitted floor:

| `related_to_peer_count` | 7 | 10 | 12 | 14 | 16 | 18 | 20 | **21** | 22 | 25 | 30 | 40 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| related pairs | 123 | 183 | 233 | 285 | 352 | 406 | 457 | **484** | 507 | 574 | 676 | 850 |

21 is the count nearest Qwen3's 477, by the same rule as the factor's. The floor stays at the factor's value.

## How the members spread

Members per concept after the 27th batch, and the share of all memberships the ten largest concepts hold:

| growth | concepts | median members | concepts under 10 members | ten largest, share |
|---|---:|---:|---:|---:|
| target: Qwen3's vectors, `qwen3` | 500 | 5 | 320 | 0.50 |
| 0.28 | 2,742 | 1 | 2,638 | 0.65 |
| 0.30 | 1,685 | 1 | 1,619 | 0.81 |
| 0.31 | 1,061 | 1 | 1,009 | 0.87 |
| **0.33** | **522** | **1** | **479** | **0.90** |
| 0.36 | 160 | 2 | 124 | 0.94 |
| 0.40 | 69 | 5 | 38 | 0.97 |

A lower factor splits the hubs' fringe into single-member concepts before it splits the hubs: at 0.28 the ten largest
still hold 65 % of the memberships, and 96 % of the concepts have fewer than ten members. Gemini's mean pairwise
cosine of 0.66 puts most chunks near the same few centroids whatever the thresholds; centring the vectors would be a
new embedding profile, outside this issue.

## Method

1. A Compose stack (`compose.yaml` and `models.yaml`) loaded the 150 titles of `web/demo/titles.txt` into two
   corpora: one bound to the deployment's defaults, the `gemini` embedding profile, and one bound to the `qwen3`
   embedding and growth profiles. Each holds 9,536 chunks in 27 batches of at most 400. Only these public texts went
   to Vertex AI.
2. A one-off sweep read each corpus's added chunk vectors, batch by batch, from `ingestion_api.batch_chunks_v1` and
   grew them through the engine offline (`ig_graph.engine.replay`): the Qwen3 corpus once under `qwen3`, the Gemini
   corpus once per factor. Each growth ran in a process of its own with one numeric thread, under the graph image's
   settings (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `OPENBLAS_CORETYPE=Haswell`). The vectors hold the texts'
   content and stay outside the repository.
3. The related pairs were drawn again from the 522 final concepts at each floor and peer count, by the engine's own
   function.
4. The members' spread was read from each growth's final concepts.
5. `services/graph/tests/test_profiles.py` holds `live.json`'s `gemini` profile equal to the parity profile at 0.33
   with 21 peers, and `tests/test_live_profiles.py` its id, `growth:gemini@37ae42aaede1`.

## The Gemini corpus on the stack

The load of the 150 titles and the embedding of their chunks took 14.5 minutes, about the 14 the M-run gate measured
for Qwen3 on the host's GPU ([report](mrun-clone-to-map.md)). The 27th epoch came 6.5 minutes after the last
document, entity extraction being the slowest stage, and the layout 11 seconds later: about 21 minutes from the load
to the map, with the batches sealed at the load's end.

The run on the 27th epoch, under 21 peers, found 180 level-1 and 169 level-2 communities, with 144 concepts alone in
their level-1 community; at seven peers it had found 209 and 203. Qwen3's corpus, loaded the same way and grown under
`qwen3`, found 86 and 81, with 62 concepts alone. The supergraph joins Gemini's concepts by 2,440 entity edges, against
5,281 for Qwen3's: few large concepts share fewer names with the rest.

## Use

A corpus created on the model stack binds `embedding:gemini@55c0ad726fd7` and `growth:gemini@37ae42aaede1` unless
`IG_EMBEDDER` names `qwen3`. A corpus keeps the profiles it was bound with. The fit gates nothing; its map is more
fragmented than Qwen3's (section "How the members spread").
