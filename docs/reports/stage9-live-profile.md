# Stage 9 live growth profile (WP9.7)

Question (plan WP9.7, decision 28; PL-64): which growth profile does the live corpus bind? The live upload embeds
its chunks with Qwen3-Embedding-0.6B, unit length and without centring (O-2, decided for this corpus). The parity
growth profile's thresholds belong to the prototype's centred 384-dimension vectors, and the profile holds five values
on the cosine scale, not one threshold.

## Answer

- **The `qwen3` growth profile is the parity profile with the cosine distance of its five cosine-scale values
  multiplied by 0.9** (`tools/live/profiles.json`; since PL-97, the graph service's `live.json`). On the reference
  articles' 3,115 chunks, embedded by Qwen3, it grows **319 concepts, 353 related pairs and 7,899 memberships**. The
  reference, grown from its own vectors under the parity profile, has 387, 730 and 6,400, the M1 gate's counts.
- **It is not a calibration.** The factor keeps the live map from being one concept or three thousand. It was chosen
  from the grid set before the sweep by the rule decision 28 states, and the grid was not refined: the concept count
  falls from 799 at 0.8 to 319 at 0.9.
- **Qwen3's vectors share a component.** Their mean pairwise cosine is 0.216, against 0.008 for the centred parity
  vectors. Every cosine is raised, so every value on the cosine scale must rise with it. A factor `s` on the cosine
  distance, `v ↦ 1 − s · (1 − v)`, raises them all, keeps each below 1 and keeps their order.
- **Low factors leave the engine almost no related pairs.** At 0.3 the assignment thresholds pass 0.79: about 1,400
  concepts and 21 related pairs. The related pairs peak at 0.7 (1,907) and fall below the reference's 730 from 0.9.

## The grid

The five values the factor scales are those the engine compares with a cosine (`ig_graph.engine`): the two bounds of
the assignment threshold, the lower bound of a soft merge, the activation alignment and the related pair's minimum
weight. Every other value of the parity profile is kept.

| factor | min_assign_threshold | max_assign_threshold | soft_merge_low | min_activation_alignment | related_to_min_weight | concepts | related pairs | memberships |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.3 | 0.790 | 0.835 | 0.865 | 0.760 | 0.745 | 1,428 | 21 | 3,305 |
| 0.4 | 0.720 | 0.780 | 0.820 | 0.680 | 0.660 | 1,509 | 223 | 4,010 |
| 0.5 | 0.650 | 0.725 | 0.775 | 0.600 | 0.575 | 1,451 | 832 | 4,993 |
| 0.6 | 0.580 | 0.670 | 0.730 | 0.520 | 0.490 | 1,531 | 1,622 | 5,872 |
| 0.7 | 0.510 | 0.615 | 0.685 | 0.440 | 0.405 | 1,424 | 1,907 | 6,408 |
| 0.8 | 0.440 | 0.560 | 0.640 | 0.360 | 0.320 | 799 | 1,037 | 6,983 |
| **0.9** | **0.370** | **0.505** | **0.595** | **0.280** | **0.235** | **319** | **353** | **7,899** |
| 1.0 (parity values) | 0.300 | 0.450 | 0.550 | 0.200 | 0.150 | 191 | 245 | 7,879 |
| reference: its own vectors, parity profile | 0.300 | 0.450 | 0.550 | 0.200 | 0.150 | 387 | 730 | 6,400 |

The rule: the factor whose concept count is nearest the reference's, among the factors that leave a related pair; the
lower factor on a tie. 0.9 is 68 concepts from the reference, 1.0 is 196 and 0.8 is 412.

## Method

1. `live.py embed` read the reference journal's chunk texts (`IG_REFERENCE_JOURNAL`, checked against the fixture's
   checksum) and sent them to the host's Qwen3 server (`tools/retrieval/embedder.py`) as the gate's `qwen3` embedding
   profile embeds a passage: no prefix, unit length, no centring. 3,115 vectors of 1,024 dimensions, in about three
   minutes on the host's GPU. The vectors hold the corpus's content and stay outside the repository.
2. `live.py sweep` grew them through the engine offline (`ig_graph.engine.replay`), in the reference corpus's eight
   batches, once per factor, and the reference's own vectors once under the parity profile. Each growth ran in a
   process of its own with one numeric thread, under the graph image's settings (`OPENBLAS_NUM_THREADS=1`,
   `OMP_NUM_THREADS=1`, `OPENBLAS_CORETYPE=Haswell`): ten and a half minutes for the nine growths on 16 cores.
3. `tests/test_live_tools.py` holds the scaling, the choice and `profiles.json` equal to the parity profile at 0.9
   (the last, since PL-97, `services/graph/tests/test_profiles.py`).

## Use

`tools/compose/demo.py --live` binds corpus `live` to the gate's `qwen3` embedding profile and this growth profile
(decisions 28 to 30). The live upload is reported at the Stage 9 gate (WP9.8) and gates nothing.

## Reproduce

`tools/live/`, `tools/retrieval/embedder.py` and `tests/test_live_tools.py` left the repository with M-run's model
override (PL-96, PL-103); they can be read in the history at M-demo's merge.

```bash
# the host's Qwen3 server on port 8090, in an interpreter with its packages
<interpreter> -B tools/retrieval/embedder.py <Qwen3 model directory> <log file>
IG_REFERENCE_JOURNAL=<journal> uv run python tools/live/live.py embed <vectors.npy>
uv run python tools/live/live.py sweep <vectors.npy>
```
