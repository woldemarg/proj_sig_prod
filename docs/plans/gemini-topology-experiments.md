# Gemini graph topology: pre-registered experiments (issue #206)

**Status: run on 2026-12-15 and 16; the results are in the [report](../reports/gemini-topology-experiments.md).** This
plan, the harness `tools/topology` and its `design.json` fixed every rule before any arm ran. A change to a rule after a
result is a new revision of this file, with the reason. The calibration these experiments test is specified in
[04 §3.3](../ssd/services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model) (PL-110).

## Question

The `gemini` growth profile is fitted by its concept count, and on the demonstration's texts it grows a map more
fragmented than Qwen3's ([report](../reports/gemini-growth-profile.md)). Which change, if any, gives Gemini's vectors
a graph that is **no worse than the Qwen3 control** by network markers: connected, traversable and readable as a mind
map? The experiments also test whether that change can come from a rule a future embedding model can reuse.

Qwen3 is the control, not the ideal. Every bound is one-sided: a graph healthier than the control always holds.

## What is known before any arm

**The harness reproduces the stack.** Both controls grow offline through the graph service's engine and the analytics
service's supergraph, detection and health markers. Under the graph image's numeric settings, they match the stack's
health report number for number:

| Control | Concepts | Memberships | Related pairs | Isolated | Components | Entity edges |
|---|---:|---:|---:|---:|---:|---:|
| Gemini (factor 0.33, 21 peers) | 522 | 25,609 | 484 | 144 | 153 | 2,440 |
| Qwen3 (factor 0.9, 7 peers) | 500 | 25,010 | 477 | 62 | 75 | 5,281 |

A growth takes 65–120 s on one numeric thread; a seed with its four panels, 3–5 minutes.

**The mechanism, measured.**

- **The first batch starves.** Its 369 rows go to the K-sweep. At seed 42, Gemini's sweep stops at 60 atoms, and
  the repair leaves 57 concepts; at the other two seeds, 80 and 74. Qwen3's runs to the cap of 200 at every seed and
  leaves 158–171. The sweep's elbow does it, not the merge bound: only 4 pairs of Gemini's atoms lie above
  `soft_merge_low`.
- **Later batches mint a fringe that recruits no one.** Both models mint about one concept per 1.2–1.3 orphans and
  keep nearly every atom. Gemini's 522 concepts are therefore 57 hubs and a fringe of 465; Qwen3's 500 are 162 and
  338. Gemini's first-batch concepts end with 96–97 % of all memberships, Qwen3's with 79–80 %. Only 14–16 % of
  Gemini's concepts gain a member after the batch that minted them, against 62–63 % of Qwen3's.
- **The assignment threshold sits at its floor** in every batch of both corpora.
- **Few chunks mention a bridging anchor:** 30.7 %, so entity edges cannot join a fringe concept on their own.
- **The control has flaws of its own.** In both controls, one to three level-2 communities hold 95 % of the
  memberships, and the rest of the top level is single concepts: 62 of Qwen3's 81 level-2 communities at seed 42,
  144 of Gemini's 169. Level 2 is barely coarser than level 1 (81 against 86).

**The geometry, measured** (`geometry.py card`, seconds per corpus):

| Vectors | Mean pairwise cosine | Nearest-neighbour cosine, median (5–95 %) | Hubness (skew of the 10-occurrence) | Ten nearest neighbours kept |
|---|---:|---:|---:|---:|
| Qwen3 | 0.2041 | 0.694 (0.568–0.817) | 1.73 | |
| Gemini | 0.6555 | 0.876 (0.816–0.931) | 2.33 | |
| Qwen3, centred | 0.00 | 0.613 (0.456–0.769) | 1.41 | 85 % |
| Gemini, centred | 0.00 | 0.633 (0.479–0.793) | 1.44 | 82 % |

The cone ratio of Gemini's vectors against Qwen3's is `ρ = (1 − 0.6555) / (1 − 0.2041) = 0.433`. Gemini's
nearest-neighbour cosines lie in a band less than half as wide as Qwen3's (0.115 against 0.249 from 5 % to 95 %),
and a threshold on the cosine scale must separate concepts inside it. Centring brings both models to nearly the
same geometry, and it drops Gemini's hubness below raw Qwen3's.

**What the product consumes.** The layout reads only the community hierarchy and sizes, never edges; a circle's area is
its memberships. A singleton community fills its parent's circle, so an isolated concept is three nested equal
circles. Search reads no concept. Description picks medoids by comparing stored chunk vectors with concept centroids.
Ingestion stores a document's vectors before its batch is sealed.

## The panel

Every growth reports this panel after batches 7, 14, 20 and 27, taken inside one pass over the batches. The primary
markers are in bold, with their healthy direction.

| Group | Markers |
|---|---|
| Size (guard) | concepts, memberships, related pairs |
| Members | median members, **single-member share** (lower), **ten largest concepts' share** (lower) |
| Mechanism | first-batch atoms and concepts, their share of the memberships, the recruiting share (concepts that gain a member after the batch that minted them), the orphan rate, clamped centroids |
| Latent layer | **isolated share** (lower), giant-component share |
| Supergraph | **isolated share** (lower), components, **giant-component share** (higher), global efficiency, mean path in the giant component, the largest degree's share, average clustering, entity edges |
| Map | level-1 and **level-2 communities** (a readable range), the level-2 communities that hold 95 % of the memberships, level-2 communities of one concept, the level-1 to level-2 ratio, level-1 modularity |
| Agreement (guard) | adjusted mutual information of the level-1 communities with the documents |

The controls' panel after the 27th batch, at seeds 42, 7 and 1234, from vectors without documents (so no
agreement):

| Marker | Qwen3 control | Gemini control |
|---|---:|---:|
| concepts | 500 / 480 / 505 | 522 / 569 / 562 |
| memberships | 25,010 / 25,006 / 25,188 | 25,609 / 26,056 / 25,763 |
| related pairs | 477 / 443 / 463 | 484 / 496 / 509 |
| median members | 5 / 5 / 6 | 1 / 1 / 1 |
| single-member share | 0.25 / 0.2417 / 0.2139 | 0.6188 / 0.5677 / 0.589 |
| ten largest concepts' share | 0.5024 / 0.4768 / 0.4618 | 0.9016 / 0.904 / 0.8959 |
| first-batch atoms | 200 / 200 / 200 | 60 / 80 / 80 |
| first-batch concepts | 162 / 158 / 171 | 57 / 74 / 74 |
| first-batch concepts' share of memberships | 0.8002 / 0.8022 / 0.7905 | 0.9697 / 0.961 / 0.9635 |
| recruiting share | 0.624 / 0.6271 / 0.6337 | 0.1437 / 0.1564 / 0.1637 |
| orphan rate | 0.0447 / 0.047 / 0.0461 | 0.0672 / 0.0729 / 0.0709 |
| latent isolated share | 0.26 / 0.3208 / 0.295 | 0.6054 / 0.6309 / 0.6228 |
| latent giant-component share | 0.336 / 0.35 / 0.3703 | 0.2797 / 0.2373 / 0.2224 |
| supergraph isolated share | 0.124 / 0.1646 / 0.1347 | 0.2759 / 0.304 / 0.3043 |
| supergraph components | 75 / 87 / 80 | 153 / 180 / 180 |
| supergraph giant-component share | 0.814 / 0.7771 / 0.8059 | 0.6916 / 0.6749 / 0.6584 |
| global efficiency | 0.2786 / 0.2706 / 0.29 | 0.2202 / 0.2057 / 0.2026 |
| mean path in the giant component | 2.86 / 2.681 / 2.674 | 2.39 / 2.43 / 2.321 |
| largest degree's share | 0.481 / 0.5324 / 0.5298 | 0.5144 / 0.4947 / 0.5419 |
| average clustering | 0.5113 / 0.513 / 0.5131 | 0.5158 / 0.4953 / 0.5014 |
| entity edges | 5,281 / 5,539 / 6,267 | 2,440 / 2,567 / 2,579 |
| level-1 communities | 86 / 96 / 91 | 180 / 205 / 197 |
| level-2 communities | 81 / 93 / 85 | 169 / 197 / 191 |
| level-2 communities holding 95 % of memberships | 3 / 3 / 3 | 1 / 1 / 2 |
| level-2 communities of one concept | 62 / 79 / 68 | 144 / 173 / 171 |
| level-1 to level-2 ratio | 1.062 / 1.032 / 1.071 | 1.065 / 1.041 / 1.031 |
| level-1 modularity | 0.465 / 0.4523 / 0.4539 | 0.525 / 0.5689 / 0.5248 |

## Rules

All parameters are in `design.json`'s `rule`; `verdict.py` applies them to the result files.

### Fitting

- **Factor, at seed 42 only.** `fit_factor`'s rule, as its docstring states it: "by 0.1 from the top down to the first
  factor that grows at least `target` concepts, then by 0.01 above it; the count nearest `target` among the factors
  that leave a related pair, the larger factor on a tie." The top is 1.5 and the target 500 concepts. On Gemini's raw
  vectors this is #206's fit: it stops at 0.3 and searches 0.31–0.39.
- **The sweep varies the five cosine values only.** Every other rule uses `ρ`, which does not change along the grid
  and is the same in fitted and transferred arms:
  - `reconstruction_error_tolerance` and `dead_concept_penalty` are multiplied by `ρ`;
  - `max_centroid_step` is multiplied by `√ρ`;
  - `mixture_ratio` becomes `1 − ρ · (1 − mixture_ratio)`.
- **Peers** are the count whose related pairs are nearest 477, the smaller on a tie. This needs no regrowth.
- **Seeds 7 and 1234** run with exactly the values chosen at seed 42.
- **Transferred arms** (`transfer`, `transfer-full`, `centred-transfer`) run no factor fit. The five cosine values go
  through the quantile map from Qwen3's cosine distribution to the arm's (200,000 random pairs each, fixed seed);
  `soft_merge_low` goes through the nearest-neighbour quantiles. Their concept count is an outcome; only their peers
  are fitted.

### Judging: no worse than the control

- **Width** of a marker: the control's seed range, `max − min` over its three seeds, but at least `ε`. `ε` is 0.03 for
  a share and 10 for the level-2 count.
- **Bounds.** A marker holds when all three of the arm's seeds satisfy its bound. A value on the healthy side of
  the control always holds. The floor of 10 level-2 communities is a product number for a readable top level, the
  owner's to change in `design.json`. With the controls' numbers (`verdict.py` prints them):

| Marker | Healthy | Qwen3 control, 3 seeds | Bound | Gemini control, 3 seeds |
|---|---|---:|---|---:|
| latent isolated share | lower | 0.26 / 0.3208 / 0.295 | at most 0.3816 | 0.6054 / 0.6309 / 0.6228 |
| supergraph isolated share | lower | 0.124 / 0.1646 / 0.1347 | at most 0.2052 | 0.2759 / 0.304 / 0.3043 |
| single-member share | lower | 0.25 / 0.2417 / 0.2139 | at most 0.2861 | 0.6188 / 0.5677 / 0.589 |
| ten largest concepts' share | lower | 0.5024 / 0.4768 / 0.4618 | at most 0.543 | 0.9016 / 0.904 / 0.8959 |
| supergraph giant-component share | higher | 0.814 / 0.7771 / 0.8059 | at least 0.7402 | 0.6916 / 0.6749 / 0.6584 |
| level-2 communities | range | 81 / 93 / 85 | 10 to 105 | 169 / 197 / 191 |

  The Gemini control fails all six.
- **Guards.**
  - The concept count lies within 40 % of 500, from 300 to 700, at every seed. This also stops a pass by merging
    everything.
  - The agreement with the documents is not below the control's lowest seed by more than 0.05, or by more than the
    control's own seed range if that is larger.
- **Verdict *no worse than the control*:** all six primary markers hold and both guards hold.
- **Label *reduces fragmentation*,** for the report only. On both isolated shares, the giant-component share and the
  single-member share, the arm's worst seed beats raw's best seed by at least half the gap between raw's and the
  control's medians.
- **Hold-out** (`--holdout`, 14 batches of 27).
  - Every quantity taken from the data comes from batches 1–14 only: the mean, the leading directions, `ρ` and the
    quantile maps.
  - A fitted arm's targets at seed 42 are the Qwen3 control's own concepts and related pairs after batch 14.
  - The graph then grows on to batch 27 at all three seeds, with nothing refitted.
  - The arm passes when that graph is *no worse than the control* by the same bounds.
- **Adoption.** The rule is the same sentence as in 04 §3.3. An arm is adoptable only when it is *no worse than the
  control* and passes the hold-out. Among adoptable arms the cheapest family wins (P, then V, then M), a tie going to
  the higher agreement with the documents. If no arm is adoptable, no growth profile is calibrated, and the
  count-fitted factor stays the fallback.
- **The analytics values are fixed** during families P, V and M: every arm is judged under the `demo` analytics
  profile. `shape` runs only afterwards.
- **Controls.** Both must equal the stack's numbers above under the image's numeric settings. A mismatch means the
  environment differs, and no arm is read until it is resolved.

### Candidate health bounds: scored, gating nothing

These absolute bounds need no old model. Their values are not validated, so the report scores them for every arm and
both controls and proposes values (G-9 in 04 §12).

| Candidate | Bound | Qwen3 control | Gemini control |
|---|---|---|---|
| supergraph giant-component share | at least 0.70 | holds (0.78–0.81) | fails (0.66–0.69) |
| supergraph isolated share | at most 0.18 | holds (0.12–0.16) | fails (0.28–0.30) |
| ten largest concepts' share | at most 0.30 | fails (0.46–0.50) | fails (0.90) |
| single-member share | at most 0.15 | fails (0.21–0.25) | fails (0.57–0.62) |
| recruiting share | at least 0.45 | holds (0.62–0.63) | fails (0.14–0.16) |
| level-2 communities | 10 to 100 | holds (81–93) | fails (169–197) |
| level-1 to level-2 ratio | at least 1.5 | fails (1.03–1.07) | fails (1.03–1.07) |
| agreement with the documents | above 0, a random grouping's | not measured: no documents | not measured: no documents |

The Qwen3 control fails three candidates, so these values are a direction rather than a gate. The level-1 to
level-2 ratio depends on the analytics resolutions, so it belongs to `shape`.

## Arms

The arms are grouped by where the change would live, which is also its cost.

| Family and adoption cost | Arm | Change | What it tests |
|---|---|---|---|
| Controls | `control-qwen3`, `control-gemini` | the live profiles, fixed | the harness equals the stack |
| **P: the growth profile only.** A profile file and `regrow`; no code. | `transfer` | the five cosine values by the quantile map, no sweep | the calibration's step 3a without a search |
| | `transfer-full` | `transfer`, plus the tolerance, step and mixture rules of `ρ` | the whole rule set without a search |
| | `raw` | fitted, nothing else | the fit equals #206's (0.33, 21 peers) |
| | `tolerance` | the two reconstruction values × `ρ` | the starved first batch (60 atoms against 200) |
| | `mixture` | `mixture_ratio` by `ρ` | secondary memberships piling onto hubs |
| | `tolerance-mixture` | both | their interaction |
| | `step` | `max_centroid_step` × `√ρ` | a trust region looser than the cone |
| | `soft-merge` | `soft_merge_low` from the nearest-neighbour quantiles, the other four by the factor | the merge bound on an axis of its own |
| **V: a stored transform of the vectors.** Code, and the G-8 decision. | `centred-transfer` | centred, the values transferred and the `ρ` rules, no sweep | the whole procedure on centred vectors without a search |
| | `centred-frozen-transfer` (revision 2) | `centred-transfer` with the mean of the first 3 batches only | the procedure with a mean a deployment can freeze |
| | `centred` | minus the corpus mean, unit length | the shared component causes the hubs and the fringe |
| | `centred-frozen` | minus the mean of the first 3 batches only | a frozen mean is enough (a running mean breaks ING-6) |
| | `centred-abtt` | minus the mean and the top 8 directions | removing more than the mean helps |
| | `qwen3-centred` | Qwen3 minus its mean | falsification: centring should help Gemini far more |
| **M: a model request.** Paid re-embedding, a new embedding profile, `rebuild_corpus`. | `clustering` | vectors of task type `CLUSTERING` at 768 dimensions, fitted | the model's own clustering mode |
| | `clustering-centred` | the same, centred | whether the two combine |
| **T: after growth, no regrowth.** | `shape` on the adoptable arm and both controls | peers 5 / 7 / 10, `lambda_ent` 0.25 / 0.5 / 1, level-1 resolution 1–6, level-2 resolution 0.5–3 (revision 3) | the map's shape: top-level circles, their coverage, the level-1 to level-2 ratio |

`qwen3-centred` is a check and is never adopted.

## Order of running

The arms run later, on the owner's word.

1. **Data.** A scratch Compose stack with the real models loads the 150 titles of `web/demo/titles.txt` into two
   corpora, one under the `gemini` and one under the `qwen3` embedding and growth profiles, as the
   [report's method](../reports/gemini-growth-profile.md#method) did. Both are exported with their documents and text
   hashes, and the Gemini corpus with its texts. Vectors and texts stay outside the repository. The vectors exported
   while preparing this plan hold no documents, so the agreement guard cannot be evaluated on them. The new stack's
   health report on each corpus's last epoch gives the controls' `expect` numbers, and its batch count the curve's
   last point; both are committed to `design.json` before step 2. `run` refuses a curve or a hold-out that does not
   fit the vectors' batches.
2. **Controls.** Both again, for the full panel, the trace and the curve. `verdict.py` prints the bounds, and gives no
   verdict while a control differs from its stack's numbers.
3. **Geometry cards** of both models, raw and centred. No growth is needed.
4. **Fast wave:** the three transferred arms, 12 growths (a peers fit and three seeds each), about 15 minutes with
   one process an arm. This shows at once whether the transfer rules repair the first batch.
5. If a transferred P arm is *no worse than the control*, its hold-out runs next. The other arms are then evidence,
   not a precondition, and a profile file for `regrow` is already in hand.
6. **The fitted arms of P, then of V:** about 220 growths, roughly 50 minutes on 16 cores with one process an arm and
   one numeric thread each. No GPU is used.
7. **`embed`**, the paid step (the demonstration's public texts only), then family M.
8. **Hold-out** for every other arm that is *no worse than the control*.
9. **`shape`** on the adoptable arm and both controls, then `verdict.py`, written up as
   `docs/reports/gemini-topology-experiments.md` with proposed values for the candidate health bounds.
10. **Afterwards:** a `regrow` of a scratch corpus under the adopted profile and the owner's look at its map; the
    retrieval gate, if the stored vectors or the query path change.

## Run-book

The variables below are the graph image's numeric settings and MKL's; `run` and `shape` refuse to start without the
first three. `$D` is a folder outside the repository.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_CORETYPE=Haswell
T=tools/topology

# 1. data (IG_ADMIN_DATABASE_URL names the scratch stack's administrator)
uv run python $T/topology.py export <qwen3 corpus id> $D/qwen3.npz
uv run python $T/topology.py export <gemini corpus id> $D/gemini.npz --texts

# 2-3. controls and cards
uv run python $T/topology.py run $T/design.json $D control-qwen3
uv run python $T/topology.py run $T/design.json $D control-gemini
uv run python $T/geometry.py card $D/gemini.npz
uv run python $T/geometry.py card $D/gemini.npz --centre

# 4-6. arms, one process an arm
uv run python $T/topology.py run $T/design.json $D transfer
uv run python $T/topology.py run $T/design.json $D <arm> --holdout

# 7. the paid step (IG_VERTEX_PROJECT, IG_VERTEX_LOCATION and IG_VERTEX_CREDENTIALS set)
uv run python $T/embed.py $D/gemini.npz.texts.json $D/gemini.npz $D/gemini-clustering.npz

# 9. shape and the verdict
uv run python $T/topology.py shape $T/design.json $D <arm>
uv run python $T/verdict.py $T/design.json $D --table
```

Each arm writes `$D/<arm>.json` (or `<arm>.holdout.json`) with its derived values, fitted factor and peers, grid,
per-seed trace and curve, and its provenance: the design's hash, the commit and whether the tree differed from it,
the numeric variables and the library versions. A run without `--holdout` also writes the seed-42 graph,
`$D/<arm>.snapshot.npz`, which `shape` reads.

## Cost

| Step | Growths | Time |
|---|---:|---|
| controls | 6 | 11 and 16 minutes, two processes |
| fast wave | 12 | about 15 minutes, one process an arm |
| fitted P and V arms | about 220 | about 50 minutes on 16 cores |
| family M | about 50 | about 25 minutes, after `embed` |
| hold-outs | 4 to 30 an arm | shorter: the fit grows 14 batches |
| `shape` | none | 270 grid points an arm, about 10 minutes |

`embed` sends about 300 requests of 32 texts, about one million input tokens, at the model's list price.

## Not covered, with reasons

- **3,072 dimensions and the task type `SEMANTIC_SIMILARITY`:** the same `embed` command, one more paid pass each,
  on the owner's word. They are kept out of the `clustering` arm so that the task type is its only change.
- **Changes to the engine:** its arithmetic is frozen.
- **Retrieval quality under Gemini:** no Gemini gate corpus exists.
- **Whether a mean transfers to a corpus in other languages or another domain:** this corpus cannot show it. It is a
  Stage 5 check on a sample of the scale corpus.

## Changes from the approved plan

- **No re-export while preparing.** The scratch stack whose corpora the first harness read is gone, so the files
  read here hold no documents, text hashes or texts. The run starts with a fresh load (step 1 of the order).
- **No agreement with the control's partition.** The plan named it as a tie-break when rows align; the adoption
  rule's tie-break is the agreement with the documents, so it was never read and is not computed.
- **Provenance is the harness's own.** `tools/parity`'s environment record is not reused, since the tools do not
  import one another; the result files record the design's hash, the commit, the numeric variables and the library
  versions.
- **The recruiting share is scored** among the candidates, read from each seed's trace.
- **The control misses three candidates, not two:** its single-member share, 0.21–0.25, is above 0.15 as well.
- **The fast wave is 12 growths, not 9:** each transferred arm also grows once to fit its peers.

## Revisions

- **Revision 2 (2026-12-15, after the fast wave, before any other arm).** One arm added, `centred-frozen-transfer`;
  no rule changed. `centred-transfer` held every bound at its three seeds with the mean of all rows, but a deployment
  can only subtract a mean frozen before most of the corpus arrives: a running mean breaks ING-6, and the corpus's
  later batches are not known when its first are stored (G-8). The added arm takes the mean of the first three
  batches, as `centred-frozen` does for the fitted arms.
- **Revision 3 (2026-12-15, after `shape` on `centred-transfer`).** The `shape` grid moves upward; no rule changed,
  and `shape` gates nothing. On `centred-transfer`'s graph, the first grid (level-1 resolution 0.5–1, level-2
  0.25–0.75) gave 8–14 level-1 communities, five of them single concepts, and 1–4 level-2 communities holding 95 % of
  the memberships: the supergraph is nearly one component (giant share 0.99, level-1 modularity at most 0.40). More
  peers only merged communities, and the related floor changed nothing, since centred values put it near zero. Level
  2 is detected on level 1's communities, so it can only be finer once level 1 is. The grid is now peers 5, 7 and
  10, no floor shift, `lambda_ent` 0.25, 0.5 and 1, level-1 resolution 1 to 6 and level-2 resolution 0.5 to 3. Its
  values are inputs for the analytics calibration (A-2), not a profile.
- **Revision 4 (2026-12-16, after the first report, on the owner's word).** The first vectors held no documents, so
  the agreement guard was unknown and the rule gave no verdict. The 150 titles were loaded again on a scratch stack,
  one corpus per embedding profile, and exported with their documents. Both fresh corpora hold the same 9,536 chunks,
  150 documents and 27 batch bounds as the first load; 4 vectors differ, from one revised article. The extractor ran
  on the processor. No rule changed: the controls' `expect` numbers become the fresh stack's own, and every arm of
  families P and V, the check arm and the hold-outs run again on the fresh vectors. The fitting targets stay 500
  concepts and 477 related pairs, parameters of the rule.
