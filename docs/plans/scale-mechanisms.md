# S1 Scale mechanisms — implementation plan

## Context

The scale rehearsal (issue #282, [plan](scale-rehearsal-experiments.md),
[report](../reports/scale-rehearsal-experiments.md)) measured, on the saved 36-topic corpus, four mechanisms on which
a map's shape at hundreds of thousands of chunks depends: the `date` label in the entity layer, a community grain
that follows the map's width, an entity term that scales, and script means learned from the corpus. Its
pre-registered rules kept today's value at every stage, two of them by a margin of 0.0001–0.001. On 2026-12-18 the
owner decided to take all four into the product. This milestone does that, and fixes on a live gate the one value
still open: the entity weight `eta`.

Each mechanism is a profile parameter. Every stored profile and every existing corpus behaves as today; a new
corpus binds the new defaults. The milestone adds no roadmap stage.

Issues: epic #293, milestone «S1 Scale mechanisms».

## What the specification states as measured

The decisions rest on these numbers, and each traceability row carries its caveat:

| Item | Measured in #282 |
|---|---|
| Dates | without date links, a concept's entity edges fall 15 % on `dev` and 6 % on `dev-cyr`; reach 0.956–0.968. The round removed date links from a seven-label extraction; leaving the label out of the request moves 4.5 % of the other spans, so the product's layer is not the layer stage 3 ran on |
| Grain | `l36`'s level 2 at `p` 1 with `root` holds 11, 10, 9 communities in the range 8–70; `w24h` 8, 6, 5 against 6–50; `l36-cyr` 7, 6, 5 against 8–70. Readiness at the depth quarters was not read. Measured up to 512 concepts (factor 2.1) |
| Entity term | `lift` in the mutual frame: `eta` 0.05 holds on the four selection sets (gains +0.004, −0.002, +0.011, +0.004); 0.10 fails on `dev`; 0.15 was never measured; 0.20 holds. Every weight holds only under `lift`-mutual's own cohesion tolerance, five times wider than `today`-mutual's (0.104 against 0.020); at the narrower one it fails on `cal-cyr` at every weight, on `dev-cyr` at 0.05 and 0.10 and on `cal` at 0.10. Never read on a hold-out, a wide graph or along depth |
| Script means | the corpus's own means leave a residual of 0.005, fitted on all its rows; a mean of a script's first 2,000 rows leaves 0.04–0.05 (interleaved), 0.09–0.11 (blocked) or 0.09–0.13 (by topic). The profile's means, fitted on 6,883 rows of eight topics, leave 0.19–0.21 on other topics |
| Online means | not measured: every arm of #282 grew all its rows in one final space. S1.4a is the rule's first measurement |
| Search | navigation never centres a query and never reads the means; the online rule touches `graph` and `description` only |

## Design decisions fixed before coding

1. **Every mechanism is an optional profile parameter;** unset, the code behaves as today, bit for bit. New
   profile bodies are new profile ids: no existing corpus changes, and `tests/test_live_profiles.py` pins each new
   id in the PR that makes it.
2. **The online rule is tested in the harness before any product code** (S1.4a), with its rules committed before
   its first arm. Its outcome decides whether S1.4b is built.
3. **Normative text moves with behaviour.** A chapter's requirement, a parameter table, a read contract in 10 §8 or
   a migration changes in the PR that changes the code; S1.A adds only [Proposed] rows and pointers.
4. **The growth engine does not change** (`ig_graph/engine.py`); the online rule acts on the store's centroids and
   the rows before `engine.run_batch`. The parity workflow stays green on every PR.
5. **A rule failed by a mechanism alone is a stop for the owner,** never a silent default. The gate fixes only `eta`.
6. **One linear chain of PRs,** in the table's order: the packages share `tests/test_live_profiles.py`,
   `tools/topology/scale.py` and the analytics profile.

## Facts from the code that shape the design

- A corpus's analytics profile is fixed by its first run job (the coordinator's `FIXED`), and no `reanalyse`,
  `reextract` campaign exists: S1.1–S1.3 reach new corpora only, and a new analytics default runs live only on a new
  corpus.
- The analytics profile is strict (`extra="forbid"`): a new key is optional. A growth profile's extra keys are
  ignored by `latent._config`.
- `detect.detected` reads `share = profile.max_share_l2 or 1`: unset means one detection and no search.
- The cap of 50 is the structural layer's `anchor_status`; `entity_nodes_v1.specificity` is `ln(1 + N / d_a)`, so
  `N / d_a = expm1(specificity)`, with no new view.
- `services/analytics` declares neither numpy nor scipy; its container is limited to 2 GiB. The map answers at most
  200 nodes (`navigation_max_nodes`).
- Centring takes any mapping of script to mean (`ig_common.centring.centred`); a text of a script without a mean, or
  without letters, loses the average of the means.
- The growth job saves only the concepts a batch stamps (`store.save`), and the stamp marks a concept as changed for
  the passports. `description` reads the means once a job and each centroid in a statement of its own.
- PL-106 is in force: every epoch asks for a run, and the coalescing may skip an epoch.

## Work packages

| # | Id | Issue | Task | Type |
|---|---|---|---|---|
| 1 | S1.A | #294 | The decisions as traceability rows; this plan as the pre-registration | docs |
| 2 | S1.4a | #295 | Online centring in the harness: arms, rules, decision | tools + measurement |
| 3 | S1.1 | #296 | Extractor profile `multilingual` without `date` | code + measurement |
| 4 | S1.2 | #297 | Resolution factor, its level-2 cap, the narrowing share bound | code + measurement |
| 5 | S1.3 | #298 | Entity term: `lift`, mutual frame, `eta·rho`, in the default at weight 0 | code |
| 6 | S1.4b | #299 | Online centring in the growth job, if S1.4a says build | code |
| 7 | S1.5a | #300 | The gate's design, decision and wave loader, before any load | tools |
| 8 | S1.5b | #301 | The live load, the gate, `eta` in the default profile, the report | measurement |

S1.4a goes second: it is the only package whose outcome can change the milestone. Its PR opens as a draft with the
harness and the design; its growths run while S1.1–S1.3 are written; its results and decision are one more commit
on its branch, in a report no later branch touches.

## S1.A Decisions

- This plan; PL-127 (labels), PL-128 (grain), PL-129 (entity term), each [Proposed], and PL-130 (online centring),
  [Proposed, pending S1.4a], in the traceability matrix, each with the owner's decision, the round's evidence and its
  caveat from the table above.
- Pointers beside PL-126's notes: 03 §3.1 (`labels`), 04 §12 (G-3, G-8), 05 §12 (A-2). `AGENTS.md` and 12 §2 name
  the milestone and this plan.
- Issue #291 is closed as replaced by S1.1; #280 gets a comment pointing at S1.4a.

## S1.4a Online centring in the harness

**The rule,** per script `s` of the profile's `script_means`, per batch, before the batch is grown:

```
n_s, m_s, q_s  rows seen, their raw mean, their mean squared length
               a batch is taken whole while n_s < N before it; from n_s >= N the script is frozen
mu_s  = (1 - w) · prior_s + w · m_s                    w = min(1, n_s / N); n_s = 0: mu_s = prior_s
r_s   = sqrt(max(1e-12, q_s - 2<m_s, mu_s> + |mu_s|²))  the rows' root-mean-square distance from the new mu_s
d_s   = mu_s_new - mu_s_old                              zero for a frozen script or one without rows
c_u  <- normalize(c_u - sum_s p_us · d_s / k_us)         only when some d_s is not zero
k_us  = 1 (raw), r_s (scaled), r_s · max(0.1, L_u) (resultant); `none` moves no centroid
```

- `p_us` is the share of the pulls that made centroid `c_u`, by script. A text of a script without a mean, or
  without letters, counts `1/|S|` to each script: it is centred on the average of the means, which moves by the
  average of their moves. A retirement takes no pull back, as it moves no centroid back (04 §7.4).
- `r_s` comes from the cumulative state, so a batch with one row of a script, or none, cannot disturb it. Rows
  centred on a mean are divided by their distance from it, so the mean's move reaches them divided by `r_s`: on
  #282's graphs `r_s` is 0.89–0.92 for Qwen3 and 0.62–0.66 for Gemini, so `raw` falls short by about 10 % and 35 %.
- `L_u` is the length of the mean of the concept's members' rows as their batches centred them. A centroid points
  along that mean, which turns by the rows' move divided by its length: on #282's `profile` graphs `L_u` is
  0.45–0.59 for Qwen3 and 0.57–0.68 for Gemini (inter-quartile), so `scaled` moves a centroid about half the way.
  `resultant` divides by it as well, at least 0.1.
- The rule is written once, behind a per-batch hook of `grow` in `tools/topology/topology.py`; S1.4b moves it to
  `ig_common.centring`, and the harness imports it from there.
- `tools/topology/design-centring.json` holds the arms and every rule number, committed before any arm is grown.
  The decision is a command of `scale.py`. Report: `docs/reports/scale-mechanisms-centring.md`.
- **Controls,** before any rule is read:
  - the exports are #282's;
  - #282's `profile` arm on `dev`, regrown from this design, gives its panels and `s1` grid at every seed, so #282's
    baselines are reused;
  - one online arm grown twice gives the same panels and grid.

  A `none` arm equals `profile` exactly only while no mean moves, since at any finite `N` a script's mean moves from
  its first row. The tests pin that case.

**Arms:** `N` in {2,000, 6,000} by shift in {`none`, `raw`, `scaled`, `resultant`}, against #282's `profile`, `own` and
`refit-2000`. The sets' rows by script are printed first; a value of `N` that no saved set reaches in both scripts
leaves the grid.

**Stages,** as #282's: `dev` in its three orders first; only forms that pass go on to the harm sets `cal` and
`dev-cyr` in the three orders, then `l36`, `l36-cyr` and Gemini's `g-val`. Three growth seeds, five detection seeds.

**Rules,** each against `profile` on the same set, order and seed, with tolerances from this run's noise and
`design-scale.json`'s floors. Every rule is read under the product's analytics profile: `max_share_l2` 0.5
throughout, the grain off in rules 1–5 and on in rules 6–7. A read without the bound is reported and judges nothing.

1. ready at every seed;
2. `ami_topic` at both levels not below;
3. the largest level-2 share not above;
4. **the shift is accurate:** the median cosine between a concept's centroid and its members' mean under the run's
   final means is not below `profile`'s, which grew in one space, by more than its seed range (floor 0.01); the
   median angle is reported beside it;
5. **one script only:** on `l36-cyr`, whose 357 Latin rows are under a quarter of either `N`, `language_purity_l2`
   not above and `ami_topic_l2 − ami_language_l2` not below. The floors are the topic floor's 0.02 and #278's
   balance floor, 0.02;
6. **with the grain on** (`p` 1, `root`): rules 1–3 hold, and the concept count is reported beside `profile`'s and
   `own`'s;
7. **gain,** on `l36` with the grain on, at the median seed: `ami_topic_l2` higher beyond the tolerance; where it is
   within the tolerance, the largest level-2 share lower beyond its own.

**Decision:** among the forms that pass rules 1–6 everywhere, those that also pass rule 7 when any do, ranked by
rule 7's `ami_topic_l2`; within the tolerance by the lower largest level-2 share; then the simpler form (`none`,
`raw`, `scaled`, `resultant`); then the larger `N`. `none` winning means S1.4b needs no per-concept state and no
shift; the decided form is PL-130's.

- passes 1–7: S1.4b is built;
- passes 1–6 with no gain, or a form passes 1–3 everywhere and none passes 1–6: a stop for the owner, with the
  numbers, before anything is built;
- no form passes 1–3: online centring leaves S1, and the gate runs without it. Gemini failing alone only keeps the
  parameter out of `gemini-multilingual`.

## S1.1 Extractor profile without `date`

- `services/entity/src/ig_entity/profiles.json`: `multilingual.labels` loses `date`. `parity` keeps seven: its labels
  are the reference fixture's header. `UNLEMMATISED` in `resolve.py` stays for `parity`. 03 §3.1 with it.
- **Check:** `tools/topology/extraction.py` against the public labelled set with six and with seven labels: strict F1
  per language at most 0.02 lower with six; a larger fall is a stop for the owner.

## S1.2 Grain

```
factor_l1 = max(1, K / K0)                     K: the run's exported concepts, K0: reference_concepts
factor_l2 = min(factor_l1, max_factor_l2)      unset: no cap
share     = max_share_l2 / sqrt(factor_l2)     unset max_share_l2: no bound and no search, as today
```

- `ig_analytics/profile.py`: optional `reference_concepts` (above 0) and `max_factor_l2` (at least 1).
  `ig_analytics/detect.py`: one pure function gives the two factors and the share, rounded to four decimals as the
  harness rounds it; each `leiden` call takes `resolution · factor`; the share search keeps its steps in the
  profile's units, as the harness's wrapper does.
- Markers `resolution_factor_l1`, `resolution_factor_l2` and the bound applied (key-value, no migration). 05 §3.1,
  §7.2, §7.4 and A-2 with it.
- `live.json`: `multilingual` gets `"reference_concepts": 246, "max_factor_l2": 10`.
- **Why 10:** level 2 holds about 10 communities at factor 2.1. A cap at 10 (about 2,500 concepts) stops level 2's
  resolution there, so past it level 2 grows more slowly than level 1. It bounds the resolution, not the count: at a
  fixed resolution the count keeps growing with the map (in the synthetic probe of #305's review, 68, 116, 197 and 333
  level-2 communities at 2,460, 5,000, 10,000 and 20,000 concepts), and past the map's 200 nodes the map shows the 200
  largest. Nothing was measured past 512 concepts; the cap is the identity on every measured graph, a safeguard no run
  has exercised. Level 1 is not capped.
- **Tests first:** the factor is never under 1; both levels are multiplied; the cap binds only level 2 and stops the
  bound with it; `reference_concepts` without `max_share_l2` runs one detection and no search; unset gives today's
  partition; the product equals the harness's wrapper at `p` 1 with `root`.
- **Check on the saved graphs, no load:** the product path reproduces the round's `p 1, root` panels; readiness at
  every quarter of `l36` and `w24`; `g-cal` and `g-val` not harmed. A quarter that is not ready is a stop for the
  owner before the default changes.

## S1.3 Entity term

```
t(u,a) = f~(u,a) · max(0, ln(f~(u,a) · N / d_a))     f~ = f(u,a) / M_u,  d_a >= 2, no upper cap
s(u,v) = <t_u, t_v> / sqrt((|t_u|² + tau²)(|t_v|² + tau²)),  u != v
kept when each concept is among the other's `peers` strongest
w(u,v) = lambda_sem · cos + lambda_ent · rho · s      rho = (mu_sem / mu_ent) · min(1, reach / 0.5)
```

Three sets of concepts, as `tools/topology/entity_kernels.py` has them:

| Quantity | Over |
|---|---|
| `tau²`, the median `|t_u|²` | concepts that share a positively weighted anchor with another concept, before the frame |
| `mu_ent` (kept weight a concept) and `reach` | concepts that keep a mutual pair, after the frame |
| `mu_sem` (semantic weight a concept) | all exported concepts |

- `profile.py`: optional `entity_term: {"kernel": "lift", "peers": 25}`, `peers` at least 1. Unset is AN-2's sum over
  bridging anchors at a raw `lambda_ent`, bit for bit as today. With it, `lambda_ent` is `eta`.
- `export.py`, with the term only (since #306's review, only above `lambda_ent` 0): holdings and specificities include
  hub anchors, and one more count per concept, `M_u`: the concept's chunks in `graph_api.chunk_concepts_v1` that are
  current at the epoch's `through_batch_seq`, each chunk once, so `f~ <= 1`. `anchors` stays the bridging set that
  health and today's kernel read.
- `supergraph.py`: `T` is a sparse concepts-by-anchors matrix. `T · Tᵀ` is taken a block of rows at a time; each block
  drops its diagonal, then keeps its `peers` strongest per row, before the next is computed. Peak memory is the positive
  holdings and one block by `K`, never `K × K`. Of equal weights the higher concept is taken, as the engine does. When
  no concept keeps a mutual pair, `rho` is 0 and the edges are the semantic ones. numpy and scipy enter
  `services/analytics/pyproject.toml` at the workspace's pins.
- Markers `entity_rho`, `entity_reach`, `entity_share`. 05 AN-2 and §3.1 with it.
- `live.json`: `multilingual` gets `entity_term` at `lambda_ent` 0, so every run of the gate's load writes `rho` and
  reach; the weight comes in S1.5b. Since #306's review a run at weight 0 computes no term and writes neither.
- **Tests first:** `lift` is zero for an entity as frequent in a concept as in the corpus; one shared chance entity
  scores below ten shared; `f~ <= 1`; no concept is its own peer; every chunk duplicated changes nothing; the frame is
  symmetric, bounded by `peers`, equal to `entity_kernels` on a toy graph with ties, and the same for any block size;
  at weight 0 the edges equal the profile's without the term; a term that reaches nothing gives the semantic edges;
  shuffled export rows give the same edges (AN-11).

## S1.4b Online centring in the growth job

Built with the form and `N` that S1.4a decided.

- **Parameter:** growth profile key `script_means_rows` (`N`, at least 1), which `services/graph/tests/test_profiles.py`
  adds to the profile's pinned keys. Without it, or without `script_means`, a run centres on the profile's means as
  today, so the parity profile and acceptance criterion 5 hold bit for bit. A concept moves only while a script
  adapts; `resultant`'s `L_u` is then read from the members of the concepts that move.
- **Migration** `NNNN_graph_run_script_means.sql`: `graph.growth_runs.script_means` (the means a batch is centred on;
  null: the profile's) and `script_rows` (each script's `n_s`, `m_s`, `q_s`); `graph.concepts.script_pulls`, only if
  the decided form shifts; view `graph_api.growth_runs_v1 (corpus_id, growth_run, state, applied_batch_seq,
  script_means)`. 10 §8, 04 §3.1, §3.3 step 3c, §7.7, G-8 and criterion 5, and 06 in the same PR.
- `ig_graph/latent.py`, `_compute`: read the run's state, apply the rule, shift the loaded centroids, centre the batch
  and the touched members on the new means, then `engine.run_batch` as now. The state and the shifted centroids are
  written in step 10's transaction, behind the same `(applied_batch_seq, state_version)` check, so a retried job
  starts from what was committed.
- `ig_graph/store.py`: the pulls are written with the concepts a batch stamps; shifted centroids are written without
  the stamp, so the passports refresh only the concepts the batch touched.
- **Regrow** stays the administrative tool. The new run inherits a frozen script's mean, frozen, only when its profile
  has the same `script_means` and `script_means_rows` as the source run's; it then replays every chunk in that one
  space, which is what #282 measured. Under another prior, or for a script not yet frozen, it adapts as a first run
  does.
- `ig_description/concepts.py`, used by `communities.py` too: a centroid and the active run's means are read in one
  read-only REPEATABLE READ transaction; the view's `applied_batch_seq` comes with the centroid, and the means are
  re-read only when it moved.
- `graph/live.json`: `qwen3-multilingual` gets the parameter; `gemini-multilingual` only if S1.4a's Gemini guard
  passed.
- **Tests first:** a run adapts, then freezes at `N`, and later batches change no mean; a batch without rows of a
  script moves nothing of it; a letterless chunk's concept moves by the average; a retirement changes no share; a
  retried batch gives the same state; shifted concepts keep their `updated_batch_seq`; a regrow under the same prior
  centres its first batch on the inherited means, under another it adapts; a cancelled regrow leaves the active run's
  state; a passport refreshed while a batch commits reads a centroid and means of one batch; a profile without the
  parameter grows a run equal to today's.

## S1.5 The gate

**S1.5a, before any load:** the gate's design (`tools/topology/design-gate.json`), its commands in
`tools/topology/gate.py` (`scale.py` holds #282's stages), the wave loader (`tools/compose/waves.py`) and tests of
each rule on fabricated results. The design fixes the two open choices:

- **Ten detection seeds.** Each grid point is the median of ten detections, as #282's report proposed against
  `lift`'s held-out cohesion noise; the tolerances come from 50 detection seeds at `eta` 0, in disjoint blocks of ten
  (`joint.noise`), so they are the noise of a ten-seed median.
- **Each `eta` at its own cell's cohesion tolerance,** against the term at 0 on the same points. The same judgement
  at `today`-mutual's tolerance is a read-out, as in #282.

Every grid but the stack's own drops `date`: #282's Gemini graphs, the guard, come from a load with seven labels and
are judged on the product's six, as #282 judged them. Topic agreement against `base` is read at the larger of #278's
0.02 and this run's uncapped falls on `cal` and `dev`, as #282's grain stage read it; #278's rules keep their falls
capped at 0.02.

S1.4a left online centring out of S1, so the gate has no `means` arm and no arm with one fitted script.

**S1.5b, the run:**

1. A scratch Compose project from the gate's branch, `IG_EMBEDDER=qwen3`, both model servers remote (no paid call,
   no local GPU). The 36-topic corpus goes in four waves through the normal flow (`waves.py`: its files in path
   order, four contiguous quarters). After a wave its last batch is sealed and the load waits until the served run is
   based on the wave's last epoch; the map is read; then the next wave. One uninterrupted load would let the
   coalescing skip a quarter's epoch (PL-106). A re-run after a stop resumes at the first wave without its file. No
   campaign is started.
2. The stack's vectors and six-label links exported to the harness.
3. **Controls:** the run served after the last wave, named by its id, equals the harness on the same graph and seed
   (concepts, both levels, largest share, level 2's resolution, `rho`, reach, the entity share at the harness's four
   decimals; the factors follow from the concepts). The run starts from its predecessor, so `gate.py stack` replays
   it cold through the product's own steps, as the harness detects; what the edges alone decide (the entity share,
   `rho`, reach) and the concept count equal the run's stored metrics. The harness's regrowth in the stack's batches
   gives the graph, and its point at the run's profile and seed the run. The share of links that differ from #282's
   layer, both kept at 0.5 and less `date`, is reported.
4. **Arms** on the export, three growth seeds, ten detection seeds, cohesion at 25: `base` (today's on the new
   layer), `grain`, and `all` (the grain with the term) at `eta` 0, 0.05, 0.10, 0.15, 0.20. Sets and quarters as in
   #282, and #282's Gemini graphs as the guard.
5. **Rules,** each against `base` on the same set, with tolerances from this run's noise and #278's floors: ready at
   every seed, set and quarter in every part of readiness that `base` passes (`scale.ready`, as #282's stages read it:
   where `base` leaves level 2 under its range, the range judges no arm, and the counts are recorded in PL-128); topic
   agreement at both levels not below `base`; `l36`'s level 2 within 8–70 at every seed; an `eta` holds by #278's rules,
   against `all` at 0, on every selection set, hold-out, quarter and the guard. Every detection the rules read is cold,
   the harness's arms and the product's replay of the stack's run alike, as in #278 and #282; the maps the stack served
   wave by wave (warm-started, the share search repeated) are read-outs. That is enough for a default fixed by comparing
   arms on one graph and seed, where a cold detection puts every arm on equal terms; warm start and the search's rounds
   are the product's own, tested in the analytics service, and the gate changes neither.
6. **`eta`:** a candidate is above 0, holds everywhere, and has a median gain of at least 0 on `cal` and on `dev`.
   Candidates are ranked by the smaller of those two gains; within the tolerance, the smaller `eta`. With no
   candidate the default keeps weight 0, and the result is a stop for the owner with every failed rule named.
7. **The final default, live:** `live.json` takes the chosen `eta`; the analytics image is rebuilt; a second corpus,
   which binds the new default, takes the whole corpus in one load; control 3 is repeated on it at the chosen
   `eta`, and its map is read. The first corpus cannot serve here: its analytics profile is fixed.
8. A rule failed by `grain` alone changes no default by itself: a stop for the owner, with its numbers.
9. `docs/reports/scale-mechanisms.md`, 12 §2, the README where the demonstration changes; the stack removed by name.

## Left out of S1 on purpose

- Maps of thousands of concepts, depth beyond about three times, a wide Gemini corpus (no paid re-embedding).
- A refit of a frozen mean after the corpus's topics change, and any automatic regrow trigger (04 G-4 stays open).
- Campaigns that would re-extract or re-analyse an existing corpus.
- Query centring in search: not in the system today.
- The peers rule and the structural caps: unchanged.
- A width-ordered load. The gate's waves deepen a map that is at full width from the first (each wave holds every
  topic), so no load or arm takes a map across `reference_concepts` under warm start. The synthetic probe of #305's
  review (400 to 2,000 concepts, +10 % a step, each run warm-started from the one before) found the moving factor adding
  about one point of churn a step at most: 0.088 to 0.095 of the previous run's concepts left their level-2 community a
  step with the grain, 0.119 to 0.128 without.

## Working rules for every PR

- One issue, one branch `s1/<id>-<slug>`, one PR into `develop`; the chain is linear, in the table's order, each
  branch on the one before it, rebased after each merge. The owner merges.
- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only change.
  Database tests run against a server of the developer's own, so the catalogue test runs before every push that
  touches a view.
- A measurement records its rules, with their date, before its first run; reports carry aggregates and topic codes
  only.
- Every PR gets an independent review before it is opened; its findings applied or declined in the body.

## Verification

- S1.4a's decision recorded, and S1.4b built or its exit recorded in PL-130.
- New corpora: six labels, grain by width, the entity term with the gate's `eta`, and online centring if built.
- Every stored profile and existing corpus behaves as today; the parity workflow is green; `engine.py` unchanged.
- S1.5b's four waves, its controls, the second corpus under the final default, the report.
- Diff and PR text free of topic names, machine paths and server addresses.

## Risks

- Every value S1 adopts was measured on one 36-topic corpus of three languages; a corpus of other topics, other
  languages or a hundred times the size may answer differently (left out above).
- Memberships made before the freeze stay as assigned. A script freezes only after `N / share` rows of the corpus
  have arrived: at `N` 6,000, a script that holds a third of the rows freezes after 18,000.
- A passport's medoid and a stored activation of an untouched concept are stale until that concept is touched.
- A mean frozen before a corpus's topics change stays; no regrow in S1 refits it, since a replay meets the same first
  rows first.
- The level-2 cap bounds level 2's resolution, not its count, and no run has exercised it. At a fixed resolution the
  count keeps growing with the map, and past the map's 200 nodes the map shows the 200 largest communities: in the
  synthetic probe of #305's review level 2 held 197 communities at 10,000 concepts and 333 at 20,000, inside the chunks
  the milestone is for. Where a real corpus crosses 200 is not known; a bound on the count, or a third level (05 A-5),
  is the owner's decision.
- The grain assumes groups of similar size, as the 36-topic corpus has. In the same probe the factor cut a cohesive
  group of 0.40 of the concepts into 28 level-2 communities at 2,460 concepts and 68 at 10,000 (7 and 9 at today's
  resolutions), siblings with nothing above them; a group of 0.40 of the memberships met the narrowed bound (0.158 from
  2,460 concepts on), so each run made 32 level-2 detections where it had made one, and the whole map was detected at
  the rung that shaved that group. At width the bound means no level-2 community over about 16 % of the memberships; a
  floor under it would be one profile key.
- The grain's factor moves as a corpus widens, which no load of S1 exercised under warm start (left out above): the
  probe of #305's review found little churn from it, and nothing measures it on a corpus.
- Means nearer the corpus's own may grow more concepts (#282: the corpus's own grew about 50 % more than the
  profile's), which raises the grain factor; S1.4a's rule 6 reads the two together.
