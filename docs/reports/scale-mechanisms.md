# Scale mechanisms, the live gate: results (issue #301)

Question ([plan](../plans/scale-mechanisms.md), S1.5b): on the 36-topic corpus loaded through the product, which entity
weight `eta` holds everywhere with a median gain of at least 0 on `cal` and on `dev`? Every rule number was fixed in
`tools/topology/design-gate.json` at S1.5a's head of the time (`a4c5405`, design hash `f1539e51…`) before the load; the
chain's later rebases left that file as it was. The controls, the noise and the decision carry that commit, that hash
and an unmodified tree, under numpy 2.6.0rc1, scipy 1.18.1, scikit-learn 1.9.1, networkx 3.7, igraph 1.0.0 and leidenalg
0.12.0, with one BLAS thread. The load ran on a scratch Compose project of the gate's branch, with the Qwen3 embeddings
and the extractor on their servers: no paid call, no local GPU. Numbers marked **read-out** decide nothing. Every
graph's point at every seed and weight is in the grid files `topology.py` writes; `gate.py` writes the controls, the
noise and the decision (each failed rule by name, and the gains). The tables below summarise them.

## Answer

**No weight holds: the entity term stays in `multilingual` at weight 0.** The owner confirmed it on 2026-12-19, as
the plan's rule gives with no candidate (`gate.py decide`: outcome `stop`, pick none). At each `eta` of 0.05, 0.10,
0.15 and 0.20 the term merged the 36-topic map's level 2 under its range of 8–70 at one growth seed or more, and it
broke #278's rules on 10 to 13 of the 19 graphs (the selection sets, the hold-outs, the Gemini guard and the
quarters).

- **The grain passes every rule.** Against today's detection on the same graphs, the factor with the narrowing share
  bound (S1.2) is ready wherever today's detection is, on every graph and quarter, and loses no topic agreement beyond
  the tolerance (at most 0.009, on `g-cal`'s level 1). It puts `l36`'s level 2 at 8, 10 and 10 communities (today's
  detection: 5, 7, 5) and its topic agreement at 0.40–0.41 (0.30–0.33). Readiness is read against today's detection
  (plan, step 5): on `w24h` and `l36-cyr` both leave level 2 under its range, the grain at 4, 5, 4 and 7, 4, 4
  ([PL-128](../ssd/traceability-matrix.md)). It was already the default, so nothing changes.
- **The term merges level 2.** Against the grain's 8, 10, 10, `l36` keeps 7, 7, 9 communities at 0.05 and 7, 7, 6 at
  0.20. The Gemini guard `g-val` keeps 3 at every seed and weight, against the grain's 3, 4, 5.
- **Its gain is real but small.** The median gain in entity cohesion is positive on `cal` at every weight (+0.014 to
  +0.024) and on `dev` from 0.10 (+0.009 to +0.013), against a noise of 0.01. At 0.05, `dev` loses 0.002.
- **Control 3 passed exactly.** The stack's served run, replayed cold through the product's steps, equals the harness
  on the same graph and seed in every marker it reports.

## The load

The gate's corpus bound the deployment's defaults: the extractor `multilingual@eb3f8d76eff5` (six labels), the
growth `qwen3-multilingual@ab6f1bf74226` and the analytics `multilingual@a93adc83efa7` (the grain, with the term at
weight 0), the pins of `tests/test_live_profiles.py`. Its 1,080 files (1,077 documents and 3 duplicates) went in four
waves (`tools/compose/waves.py`). After each upload the wave's last batch was sealed, the load waited until the
served run was based on the wave's last epoch, and the map was read. The four waves took about 23 minutes, with no
failed job.

| Wave | Documents | Epoch | Concepts | Communities l1 / l2 | Largest level-2 share | Factor | `rho` | Reach | Map's top level |
|---|---:|---:|---:|---|---:|---:|---:|---:|---|
| 1 | 270 | 8 | 472 | 23 / 9 | 0.226 | 1.92 | 3.80 | 0.956 | 9 nodes |
| 2 | 270 | 15 | 488 | 24 / 8 | 0.300 | 1.98 | 4.31 | 0.975 | 8 nodes |
| 3 | 269 | 20 | 494 | 23 / 8 | 0.342 | 2.01 | 4.55 | 0.974 | 8 nodes |
| 4 | 268 | 25 | 496 | 23 / 8 | 0.336 | 2.02 | 4.88 | 0.976 | 8 nodes |

At every wave the served map is in the range of 8–70 at level 2 and holds no entity edge (entity share 0). The share
search raised level 2's resolution to 0.35 at waves 1 and 2, 0.30 at wave 3, and left it at the profile's 0.25 at wave
4. The bound, 0.5 over the root of the factor, fell from 0.361 at wave 1 to 0.352 at wave 4.

## Data and controls

The stack's chunks, vectors and six-label links were exported to the harness (`topology.py export`): 23,204 chunks of
1,077 documents in 25 batches, with 411,193 links. Matched by hash, every chunk's vector is #282's (cosine 0.999996 or
more), but the stack's arrival order is not #282's. Every arm was therefore grown here, at three growth seeds, and
none of #282's numbers is reused: the 13 sets of #282 (the two Gemini ones from #282's saved Gemini export) and
`stack`, the export grown in the stack's own batches, which control 3 reads. A grid point is the median of 10
detection seeds. `base` is today's detection on the new layer, `grain` the default's (`reference_concepts` 246), and
each `eta` is the term on the `grain` point.

All controls passed before any arm was read (`gate.py controls`):

| Control | Result |
|---|---|
| The graph | the stack's run and the harness's growth of the export at seed 42 both hold 496 concepts, 58,425 memberships and 3,965 related pairs |
| The run | the served run (epoch 25), replayed cold through the product's export, supergraph and detection under its own profile, equals the harness's point at the same seed: 25 and 8 communities, largest level-2 share 0.33564, level-2 resolution 0.25, `rho` 4.87580, reach 0.97581, entity share 0 |
| Stored | the run's stored concepts, entity share, `rho` and reach equal the replay's |
| Epoch, seed | the run is the one served on the corpus's last epoch, at the profile's seed 42 |
| The layer | 8.1 % of the links differ from #282's layer at the same threshold, less `date` (read-out: PL-127's caveat) |

The served run has 23 communities at level 1 and the replay 25: the product detected it warm, from the run before
it (`warm_start`), while the replay and the harness detect cold. The factor (2.016 on both levels) follows from the
equal concept counts.

## Noise

Measured with the term at weight 0 (`gate-noise`), over 50 detection seeds in blocks of 10: the 95th percentile of
10,000 draws.

| Tolerance | Value |
|---|---|
| Gain, on `cal` and `dev` | 0.01 in both frames (the floor) |
| Entity cohesion at one seed | `lift`-mutual 0.0075, `today`-mutual 0.0061 (floor 0.005) |
| #278's fall in topic agreement and balance | `dev` 0.0101, `dev-cyr` 0.0006 (cap 0.02) |
| Topic fall, uncapped | `cal` 0.0018, `dev` 0.0102; the topic tolerance is the larger of these and #278's 0.02, so 0.02 |

Read-out: a median of ten detections moves less than #282's single detection did. The cohesion tolerance is 0.0075
here, against 0.104 in #282.

## The grain against today's detection

On the seven sets of 144 to 256 concepts the factor is 1, or at most 1.04 at one seed of `cal`, `cal-cyr` and `test`,
and the grain's points are today's to within 0.004. Elsewhere, level 2 mostly widens and its largest community
mostly shrinks.
Values are per growth seed, today's detection → the grain:

| Graph (topics) | Level 2 | Largest level-2 share | Topic agreement l2 |
|---|---|---|---|
| `l36` (36) | 5, 7, 5 → 8, 10, 10 | 0.44, 0.46, 0.44 → 0.34, 0.21, 0.25 | 0.31, 0.33, 0.30 → 0.40, 0.41, 0.41 |
| `l36-cyr` (36) | 4, 4, 3 → 7, 4, 4 | 0.48, 0.46, 0.43 → 0.25, 0.41, 0.43 | 0.29, 0.30, 0.22 → 0.36, 0.30, 0.28 |
| `w24` (24) | 7, 5, 5 → 9, 8, 8 | 0.44, 0.36, 0.48 → 0.24, 0.20, 0.28 | 0.44, 0.41, 0.41 → 0.51, 0.50, 0.50 |
| `w24h` (24) | 3, 3, 4 → 4, 5, 4 | 0.42, 0.47, 0.42 → 0.42, 0.42, 0.41 | 0.25, 0.25, 0.29 → 0.29, 0.30, 0.31 |
| `dev` (12) | 5, 4, 5.5 → 4.5, 5, 7 | 0.36, 0.48, 0.47 → 0.36, 0.40, 0.45 | 0.46, 0.45, 0.45 → 0.44, 0.49, 0.48 |
| `g-cal` (8) | 6, 8, 5 → 7, 8, 5 | 0.31, 0.28, 0.37 → 0.25, 0.29, 0.38 | 0.66, 0.68, 0.64 → 0.72, 0.68, 0.63 |
| `l36` at b6, b12, b18 | 6, 5, 5 → 8.5, 8, 7; 5, 5, 5 → 8, 7, 9; 5, 7, 5 → 8, 10, 8 | | |
| `w24` at b5, b9, b13 | 6, 5, 5 → 7, 6, 7; 6, 5, 5 → 8, 8, 9; 5, 5, 5 → 8, 8, 8 | | |

Read-out: `w24h` (range 6–50) and `l36-cyr` (8–70) stay under their ranges with the grain, as they are with today's
detection; #282 read 8, 6, 5 and 7, 6, 5 there on its own graphs. The plan's range rule reads `l36` alone.

## The weight

Each `eta` is read against the term at 0 (the `grain` point) by #278's rules at `lift`-mutual's tolerance, and against
`base` by the gate's own rules:

| `eta` | `l36`'s level 2 (8–70) | Graphs breaking #278's rules | Against `base` | Gain `cal` / `dev` |
|---|---|---:|---|---|
| 0.05 | 7, 7, 9 | 10 | range on `l36` | +0.0195 / −0.0021 |
| 0.10 | 8, 7, 9 | 12 | range on `l36` | +0.0192 / +0.0095 |
| 0.15 | 8, 7, 9 | 12 | range on `l36`; topic on `val` and `g-cal` | +0.0136 / +0.0090 |
| 0.20 | 7, 7, 6 | 13 | range on `l36`; topic on `val` and `g-val`; readiness on `test` | +0.0244 / +0.0126 |

What breaks, rule by rule:

- **Level 2 merges** (#278's rule 4: level 2's median count at least the term-at-0's, and at every seed at least that
  less one). It breaks on `l36` and its b18 quarter at every weight (b18: 8, 7.5, 7 at 0.05, against 8, 10, 8), on
  `g-val` at every weight (3, 3, 3 against 3, 4, 5), and on `g-cal` at every weight (6, 6, 5 at 0.05 and 5, 5, 5 at
  0.10, against 7, 8, 5). From 0.10 it also breaks on `test-cyr` and `w24@b9`, from 0.15 on `l36@b12` and `w24@b13`,
  and at 0.20 on `l36-cyr`. Every readiness failure is the same merge read by the range guard: `l36` and `l36@b18` at
  every weight; `test` (3 at one seed, range 4–35) and `w24@b9` at 0.20.
- **Entity cohesion falls at a seed** (#278's rule 5, tolerance 0.0075). It falls by 0.008 to 0.080, at one to three
  seeds, on 6 to 8 graphs at each weight: always on the Cyrillic sets (`cal-cyr`, `test-cyr` and `l36-cyr` at every
  weight, `dev-cyr` from 0.10) and on `g-cal`; also on `dev` at 0.05, `val` up to 0.15, `test` at 0.10 and 0.20, and
  a quarter at 0.10 (`w24@b13`) and 0.15 (`l36@b18`).
  The largest falls are `test-cyr` −0.058 at 0.05 and −0.061 at 0.10 (all three seeds), and `cal-cyr` −0.068 at 0.15
  and −0.080 at 0.20.
- **Topic agreement or balance fall** (#278's rules 2–3, tolerance 0.02): on `g-cal` at 0.10 and 0.15, on `val` at
  0.15 and 0.20, and on `l36` and `g-val` at 0.20.
- **#278's fall** (`dev` 0.0101, `dev-cyr` 0.0006): on `dev-cyr` at 0.05 and 0.20.

The term's share of the weight is η/(1+η) as #282 measured: 0.045–0.048 at 0.05, 0.085–0.091 at 0.10, 0.123–0.130 at
0.15 and 0.157–0.167 at 0.20, over every graph and seed (read-out). At `today`-mutual's narrower cohesion tolerance
no weight holds either (read-out).

## Against the round's readings

PL-129 recorded what #282 read on its selection sets: 0.05 held on all four (gains +0.004, −0.002, +0.011, +0.004),
0.10 failed on `dev`, 0.15 was never measured, and 0.20 held; every weight held only under `lift`-mutual's own
cohesion tolerance, five times `today`-mutual's. No weight was read on a hold-out, a wide graph or along depth. Here
every weight was read on all of these, and two things change:

- **The tolerance narrowed.** With ten detections a point, cohesion is read at 0.0075 instead of 0.104, and the
  Cyrillic sets fail it at every weight. At 0.05 `dev` loses 0.002 again.
- **The wide graphs decide.** Every weight fails on the merge that #282 could not see without a wide graph. It
  merges `l36` and its b18 quarter at every weight, `w24`'s b9 quarter from 0.10, and `l36`'s b12 and `w24`'s b13
  quarters from 0.15. The Gemini guard merges at every weight.

## Deviations from the plan

- **No second corpus (step 7).** With no `eta`, the final default is the profile the load already ran (the term at
  weight 0). Its control 3 passed with the entity share, and its map was read at each of the four waves. The owner
  decided on 2026-12-19 that no second load runs.

That is the one departure. Before the load, S1.5a amended steps 3, 4, 5 and 8 of the plan's S1.5 (#309). It fixed ten
detection seeds a point, with every tolerance measured for that estimator. It dropped the `means` arm, since S1.4a
left online centring out of S1 ([report](scale-mechanisms-centring.md), with #303). It also dropped control 3's
means at the freeze.

## What follows

- `multilingual` keeps `lambda_ent` 0 with `entity_term` set, and a weight is one profile value away. Since #306's
  review a run computes the term only above weight 0, so a run of this default writes no `rho`, reach or entity share
  ([05 §7.4](../ssd/services/05-analytics-ssd.md#74-health-reports)). The load above ran at `a4c5405`, before that
  change, which is why its runs report them and control 3 could read them.
- At every weight the term merges level 2 on the widest graph and on the Gemini guard, while its cohesion gain is one
  to two noise units. A further round would have to change what the term does to level 2, not its weight. That is a
  decision for the owner, outside S1.
- S1.4b (#299) stays unbuilt, by S1.4a's decision. The scratch stack is removed.
