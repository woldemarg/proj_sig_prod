# Growth rule, community grain and the entity term, rehearsed for scale on one corpus: pre-registered experiments (issue #282)

**Status: run, keep today's on every stage** ([report](../reports/scale-rehearsal-experiments.md)). Every stage ran
at `2fcb6d0`. Stage 1 kept the profile's means, stage 2 today's detection, and stage 3c found no candidate, so
stage 3d had nothing to transfer; the leak check moved the dates' route to "keep extracting, leave out". The rest of
this file is the plan as it stood before the run. This plan, the harness `tools/topology` (`topology.py`,
`entity_layer.py`, `entity_kernels.py`, `joint.py`, `extraction.py`, `scale.py`) and `design-scale.json` fix every
rule before any result of this round exists. A rule changed after a result is a new revision of this file, with the
reason.

## Question

Round #278 ([report](../reports/joint-calibration-experiments.md)) kept the extractor's threshold at 0.5 and the
entity weight at 0, and left three risks that grow with a corpus. This round takes them in the order the pipeline
meets them, on the corpus already loaded, as a first calibration of the map's growth at scale:

1. **The growth rule** (issue #280). The script means are fitted once on the calibration topics. On topics they
   never saw, each script's centred vectors keep a common direction, and level 2 merges. With means fitted on the
   corpus itself, a 12-topic unseen set's largest level-2 community falls from 0.83 to 0.55 of the map.
2. **The communities' grain.** Modularity at a fixed resolution merges more as the map widens. On 36 topics today's
   map has 16 level-1 and 5–7 level-2 communities, under #278's level-2 range of 8–70.
3. **The entity term.** Its weight stays 0 because every weight tried blurred the topics. Dates link unrelated
   topics most, and the cap of 50 chunks drops entities that belong to one topic. The owner's decision: dates leave
   the entities, by dropping the label from the extractor's profile.

For each one the round gives either one formula proposed for the product with its evidence, or "keep today's",
which is a valid result, and says what this corpus cannot show. Nothing in the product changes here: every
candidate is a harness prototype, and an adopted one reaches the product in its own PR.

## What is known before any run

Measured on #278's saved results:

| | 8 topics (`cal`) | 12 topics (`dev`) | 36 topics (`l36`) |
|---|---|---|---|
| Rows | 6,883 | 7,129 | 23,204 |
| Share of a term's weight inside one topic: semantic / entity | 0.74 / 0.51 | 0.52 / 0.32 | 0.51 / 0.21 |
| Entity edges / semantic pairs | 10,183 / 2,350 | 13,246 / 2,379 | 53,248 / 3,869 |
| Concept pairs the entity term links | 34 % | 40 % | 48 % |
| Entity weight over semantic weight, both at weight 1 | 7.8 | 8.7 | 11.8 |
| Level-1 communities per topic | 1.1 | 1.1 | 0.44 |

- **The entity term is less topical than the semantic term at every size, and dense.** Its edges grow faster than
  the square of the concept count. A formula that only rescales the term leaves both problems; a kernel must also
  change which pairs it links.
- **The corpus holds a depth ladder.** `l36` grows in interleaved order, so every batch holds every topic. Along its
  growth the concepts level off (429, 461, 466, 470 at the four quarters) while the median concept grows from 18 to
  62 members: the same width, 3.4 times deeper.
- **Two premises of the formula proposed with the issue do not hold here.** The entity-to-semantic ratio is not
  steady (7.8 to 11.8), and a peer count of `4·ln K` gives 22–25 at these sizes, which this corpus cannot tell from
  today's 25.

## Data: the corpus we have

No new load. #278's export of the 36-topic corpus (`l36-qwen3.npz`, Qwen3 vectors, every mention link with its
score and label, each row's script, the texts beside it) and #260's 360-document Gemini export (`s360b-gemini.npz`,
links placed by #278) are reused. Control 1 checks their hashes.

A size on a ladder is a **rung**. A formula ready for scale gives one outcome at every rung with one parameter value,
so each candidate is picked on small rungs and then applied unchanged on the others.

| Ladder | Rungs | Role |
|---|---|---|
| Width (topics) | `val` 4 (t09–t12), `cal` 8 (t01–t08), `dev` 12 (t13–t24), `w24` 24 (t01–t24) | selection |
| | `test` 12 (t25–t36), `w24h` 24 (t13–t36), `l36` 36 (t01–t36) | hold-out: read only after a stage's pick is written |
| Depth (rows per topic) | the earlier quarters of the interleaved growth of `l36` and `w24` | snapshots saved at each quarter; a quarter is judged on the rows it held (`prefix`) |
| Script | `cal-cyr`, `dev-cyr`, `test-cyr`, `l36-cyr`: the Ukrainian and Russian documents of their set | twins |
| Embedder | `g-cal`, `g-val`: the Gemini graphs of `cal` and `val` | guard |

Topics t25–t36 enter no selection rung (a design test pins it). Level-2 ranges of *multilingual-ready* are #278's,
plus [6, 50] for `w24` and `w24h`. Seeds 42, 7 and 1234; 1,000-row batches; every arm `like` #260's product arm of
its embedder, centred by the growth profile's stored script means (`profile:qwen3-multilingual`,
`profile:gemini-multilingual`) unless its rule refits them.

## Reading a map, and its noise

**A point is the median of five detections.** #278's stage 0 showed that one detection is a coin flip for level 2 on
a small graph. Each grid point of a growth seed's graph is detected at seeds 42, 7, 1234, 0 and 1 (`detections`),
and each of its numbers is their median (`entity_kernels.medians`); a grid key `seed` asks for one detection.

**The null is that estimator's.** Each base map is detected at 25 seeds (grids `noise` and `noise3`). A rule's null
is the difference between the medians of two disjoint blocks of five seeds, taken as the rule takes it: the median
over a set's three graphs for a gain or a fall, one graph for the per-seed cohesion rule. Its 95th percentile over
10,000 draws is the tolerance (`joint.noise` with `block` 5; block 1 is #278's). #278's floors stay as the smallest
effect that counts: 0.01 for a gain, 0.005 for cohesion, 0.02 for topic agreement and balance.

## Controls, before any stage is read

`scale.py controls` writes `controls.json`; no stage runs until it says `passed`.

1. **Exports.** Both exports' SHA-256 are #278's.
2. **Reproduce.** Every `s1-profile-interleaved-<set>` arm, today's rule regrown with quarter snapshots, gives #278's
   final panel of that set (`j-qwen3-<set>`, `j-gemini-cal`, `j-gemini-val`) exactly.
3. **Last quarter.** On `cal`, the snapshot saved after the last batch is the final graph.
4. **Prefix.** `cal`'s graph after batch 2, read through `prefix`, equals the arm `c-prefix-cal` grown on those
   rows alone: its panel and its `s1` grid points. A layer counted over the whole set would show here.
5. **Kernel.** Today's term through `entity_kernels` (`today`, dense) is the supergraph's entity edges on `cal`.
6. **Factor 1.** The `factor` grid (one detection at the profile's seed, resolution factor 1) gives the run's final
   panel: wrapping `detect.leiden` changes nothing at 1.
7. **Dates.** Without the `date` label, the mention links are exactly those of other labels, none of them dated, and a
   name link stays exactly when its entity keeps a mention (counted apart from `entity_layer.without`).

A control that fails stops the round; the report names it, and what follows is a revision of this plan.

## Stage 1: the growth rule (`scale.py grow`)

Which script means the growth centres on. **A fitted mean is frozen, and it replaces the profile's only together
with one regrow of what the corpus holds**, so stored centroids and new vectors always share one centred space.

| Rule | A script's mean | In the product |
|---|---|---|
| `profile` (today) | fitted on `cal`, shipped in the growth profile | no change |
| `refit-1000` | the mean of the script's first 1,000 rows | the profile's mean until the script holds 1,000 rows; then fit, freeze, regrow once |
| `refit-1000-shrunk` | `(n·mean + n0·profile's) / (n + n0)`, n = n0 = 1,000 | the same event; half of the prior is kept |
| `refit-2000` | the mean of the script's first 2,000 rows | the same event, later |
| `own` | all its rows | the ceiling: a stream cannot know it |

A script under the count keeps the profile's mean of that same script; a script the profile does not know takes the
average of the others (`geometry.fitted`). In the harness a refit arm grows every row under its final means: the
graph after the regrow. Its earlier quarters are a product state only from the batch where every script that reaches
the count has reached it (`scale.settled`); a quarter before that is today's graph, and is left out.

**Orders**, each rule in each: `interleaved`; `blocked` (language by language, so the Cyrillic rows come after the
Latin); `topics` (topic by topic, so a script's first 1,000 rows hold two to five topics).

**Measured** on grid `s1`, at threshold 0.5 and weight 0: the largest level-2 share with the share bound off (the
probe's measure), and with today's bound of 0.5 topic agreement at both levels, *multilingual-ready* and the concepts.
Each result also records each script's residual mean after centring (`geometry.residual`).

**Rules**, in this order:

1. **Premise.** On `dev`, in each order, *own's fall* = today's largest share − `own`'s (medians over the three
   graphs). Without a fall of at least 0.05 in some order, today's rule is kept and nothing more is read.
2. **Lead.** A candidate leads when, in every order with a fall of at least 0.05, it recovers at least half of it
   (today's largest share − the candidate's ≥ 0.5 × the fall).
3. **No harm,** on `cal` and `dev-cyr` in every order, for a leading candidate: its largest share not above today's
   by more than 0.05; topic agreement at each level not below today's by more than 0.02 (the median over the seeds
   of the paired change); *multilingual-ready* in every part today's map passes, with the concept guard read on its
   lower bound only (a refit is expected to grow more concepts).
4. **Pick:** the first that leads and does no harm of `refit-1000`, `refit-1000-shrunk`, `refit-2000`; else today's.
5. **Confirm,** for a pick: the same three checks on `test`, `test-cyr`, `val`, `l36`, `l36-cyr` and Gemini's
   `g-val` in interleaved order, and on `test` and `l36` in the pick's *worst order* (the lowest recovered share of
   its fall); on `test` the largest share may not rise at all. Unconfirmed, today's rule is decided.

**Phases.** `dev` in the three orders first (15 arms); only a leading rule is grown on `cal` and `dev-cyr`. `grow`
lists the arms it still lacks (`need`) and decides nothing while one is missing. Its decision names the graphs the
later stages read, the decided rule's interleaved arms of all 13 sets, and `k0`, the median concepts of its `cal`
graphs.

## Stage 2: the communities' grain (`scale.py grain`)

At weight 0, on stage 1's graphs. The candidate keeps the product's detection and multiplies both resolutions by one
factor while it runs (`topology.finer`):

```
factor = max(1, (K / k0)^p)      K: the graph's concepts;  k0: stage 1's
```

`p` = 0 is today's; `p` = 1 holds the grain as the map widens; 0.5 lies between. The floor of 1 means no graph is
detected more coarsely than today, so `val` and the twins keep today's resolutions. The share search and the warm
start are the product's own, in the profile's units. The level-2 share bound is today's 0.5 (`fixed`) or
`0.5 · min(1, sqrt(k0 / K))` (`root`). Six cells; the tolerance is `max(0.02, the fall null)` on `cal` and `dev`
(`scale.py noise … grain`, grid `noise`).

- **A cell passes** when on every selection rung (`val`, `cal`, `dev`, `w24`, `cal-cyr`, `dev-cyr`) it is
  *multilingual-ready* in every part today's detection is, at every seed, and on `cal` and `dev` topic agreement at
  each level is not below today's by more than the tolerance.
- **Score:** each level's median topic agreement on the cell's worst selection rung.
- **Pick:** of the passing cells, those within the tolerance of the best level-1 score; of those, within it of the
  best level-2 score (where the share bound can win, since it acts on level 2 only); then the smaller `p`; then
  `fixed`. It **replaces today's** only when it is above today's by more than the tolerance at one level and not
  below by more than it at the other.
- **Confirm** (grid `grain-check`): on `test`, `w24h`, `l36` and `l36-cyr` ready and topic agreement not below
  today's beyond the tolerance; ready at every earlier quarter of `l36` and `w24`; and on `l36` above today's by
  more than the tolerance at the level it won on. Otherwise today's detection stays.

## Stage 3: the entity term

On stage 1's graphs with stage 2's detection, threshold 0.5.

### 3a. Dates out (`extraction.py leak`)

The links labelled `date` are dropped, with the name links of entities left without a mention
(`entity_layer.without`); every later step runs on that layer. **Leak check:** 300 sampled chunks with a date span
are extracted again on the extractor's server without the label, and once with it. Dropping the label is confirmed
when under 5 % of the former date spans return under another label and under 2 % of the other spans change. If it
leaks more, the round goes on with the filtered layer, which is what "keep extracting, leave out" gives, and the
proposal becomes that route.

### 3b. Kernels, screened without detection (`scale.py screen`)

`f(u,a)`: member chunks of concept `u` that hold entity `a`; `M_u`: its member chunks; `d_a`: chunks that hold `a`;
`N`: all chunks; `A(u)`: its entities.

```
f~(u,a) = f(u,a) / M_u          q(a) = d_a / N          idf(a) = ln(1 + N / d_a)

today     s = SUM_a idf·min(f(u,a), f(v,a))   / sqrt(|A(u)|·|A(v)|)      2 <= d_a <= 50
relative  s = SUM_a idf·min(f~(u,a), f~(v,a)) / sqrt(|A(u)|·|A(v)|)      2 <= d_a <= max(50, floor(sqrt(N)))
cosine    s = <t_u, t_v> / sqrt((|t_u|^2 + tau^2)·(|t_v|^2 + tau^2))     2 <= d_a <= max(50, floor(sqrt(N)))
          t(u,a) = f~(u,a)·idf(a)
lift      the same s, with t(u,a) = f~(u,a)·max(0, ln(f~(u,a) / q(a)))  2 <= d_a, no cap

tau^2 = the median of |t_u|^2 over the concepts the term reaches, on the same graph
```

`tau` is the mass a thin profile lacks: without it two concepts that share one chance entity would score 1.0. A
frame is `dense` (every pair with `s > 0`, today) or `mutual` (a pair kept when each concept is among the other's
`k` strongest, `k` the growth profile's peer count: the engine's neighbour rule). Four kernels × two frames = eight
cells, read on `dev`, `dev-cyr`, `cal` and `w24`, each with and without dates (grid `screen`).

- **Out:** reach (the share of concepts with an entity edge) under 0.75 × today's on `dev` or `dev-cyr`; or edges a
  concept on `w24` over twice the cell's own on `cal` (a cost that grows with width). Medians over the seeds.
- **Shortlist:** the two cells left with the highest topic precision (the share of a term's weight inside one topic),
  by the lower of `dev`'s and `dev-cyr`'s; `today`-`dense` always runs beside them as the control.

### 3c. The weight (`scale.py weight`)

```
w(u,v) = w_sem(u,v) + eta·rho·s(u,v)
rho    = (mu_sem / mu_ent) · min(1, c / 0.5)
mu_sem = SUM of semantic edge weights / K;   mu_ent = SUM of s / concepts the term reaches;   c = their share
```

`eta` reads as "entity ties add this share of the average concept's semantic weight"; the weight fades only when the
term reaches under half the concepts. Grid `weight`: `eta` ∈ {0.05, 0.1, 0.2, 0.4, 0.8} for each shortlisted cell
and the control, on `cal`, `dev`, `cal-cyr` and `dev-cyr`. #278's candidate and pick rules (`joint.candidate`), each
cell judged against itself at `eta` 0, at its own tolerances (`scale.py noise … weight`, grid `noise3`): gain
`max(0.01, null)`, cohesion `max(0.005, null)`, fall `min(0.02, null)`.

- **Candidate:** holds on the four sets (rules 1–5, the level-2 share at most 0.5 where the base meets it, and on
  `dev` and `dev-cyr` topic agreement and balance not below the base beyond the fall tolerance); median gain at
  least the tolerance on `cal` and `dev`, 0 or more on the twins.
- **Pick:** of the candidates within 0.75 of the best strength, the higher balance (equal within the largest fall
  tolerance), then the smaller `eta`. No candidate: the weight stays 0 and the report says which rule each cell
  failed. The pick's raw weight `eta·rho` on `cal` is recorded with it.

### 3d. Transfer: the same number at every size (`scale.py transfer`)

The picked cell and `eta`, unchanged (grid `check3`):

| Where | Rule |
|---|---|
| `cal`, `dev`, `test` | holds; gain at least the tolerance |
| `test-cyr`, `val`, `w24h`, `l36`, `l36-cyr` | holds; gain 0 or more |
| each earlier quarter of `l36` and `w24` | holds; gain 0 or more |
| Gemini's `g-cal`, `g-val` | holds only; a failure holds the proposal back |

**Raw or normalised.** `cal`'s raw weight is applied as `lambda_ent` on every other graph as one more point (grid
`raw`). The normalised form `eta·rho` is proposed only when the raw one fails where the normalised passes, or the raw
weights differ across the graphs by more than 1.5 times. Otherwise the plain weight stays.

## Read-outs, deciding nothing

- **Emulated depth**, 4 and 16 times, for the capped cells on `l36` (grid `depth`, caps given): a cap `c(N)` at size
  `s·N` acts here as `c(s·N)/s` (on `l36` at 4 times: 12 for the fixed cap, 76 for the root rule). One-sided: it cuts
  the top and cannot add the entities a deeper corpus lifts from one chunk to several. A lower bound on reach.
- **Hubs along depth:** per quarter of `l36`, the entities and links over each cap and their one-topic share (grid
  `hubs`, the entity term's card).
- **Peers** 15, 25, 40 on `l36` and `w24` (grid `peers`).
- **Diagnostics** (grid `diagnostic`): `today`-`dense` with dates under today's detection (does #278's verdict
  reproduce); the pick at threshold 0.7 and with dates kept.
- **The proposal's table, row by row:** what was measured for each claim.

## What is proposed

| Result | Proposal, each its own issue and PR |
|---|---|
| Stage 1 decides a refit | the growth profile's fit-and-regrow event: when a corpus fits its script means and regrows, and how the profile keeps its own until then |
| Stage 2 replaces today's | the resolution factor (and the share rule) in the analytics profile, with `k0` |
| 3a confirms the leak check | the extractor profile's label set without `date`, as a new profile version |
| 3d passes | the kernel, its frame and `eta` in the analytics profile, and what the analytics export must carry for it |
| A stage keeps today's | nothing; the report says what failed |

Each ends with a live load of the 36-topic corpus on a scratch stack. A corpus that exists keeps the profiles it
bound, and its script means, until a regrow.

## Run-book

The working directory `<dir>` holds the exports and every result, outside the repository. Every command runs from
one pushed commit with the tree unmodified: `provenance` records both, and `shape` refuses to add points to a grid
file of another design or commit. A grid is `topology.py shape design-scale.json <dir> <arm> --seed S [--batch B]
--grid NAME [--where KEY=V1,V2 ...]`, once per seed (42, 7, 1234); `--where` replaces or adds a grid's lists, each
value JSON (a string quoted: `cell='"lift-mutual"'`). A point the file holds is not computed again, and a stage
reads only the points at the values decided before it (`scale.holding`): stage 2 those at stage 1's `k0`, stage 3
those at stage 2's detection, so a grid run with other values is listed as still needed, not read. Every command
runs with `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`.

1. Copy into `<dir>` #278's exports (`l36-qwen3.npz` with its texts, `s360b-qwen3.npz`, `s360b-gemini.npz`), the two
   source arms' results (`b-qwen3-static-script-cap-shaped.json`, `p-gemini-static-script-cap-common.json`: every arm
   is `like` one of them and is never run here) and the `j-*` results control 2 compares with.
2. **Controls.** `topology.py run design-scale.json <dir> <arm>`, one process per arm, for the eleven
   `s1-profile-interleaved-<set>` arms of `controls.reproduce` and `c-prefix-cal`. Grids: `s1` on
   `s1-profile-interleaved-cal` with `--batch 2` and on `c-prefix-cal`; `factor` on `s1-profile-interleaved-cal`.
   `scale.py controls design-scale.json <dir>`. Time one growth and one grid point here.
3. **Stage 1.** Run the `dev` arms in three orders, grid `s1` on each, `scale.py grow design-scale.json <dir>`; run
   and grid what its `need` lists, then `grow` again, until it writes `k0` and the graphs.
4. **Noise for stage 2.** Grid `noise` on the decided `cal` and `dev` graphs; `scale.py noise design-scale.json
   <dir> grain`.
5. **Stage 2.** Grid `grain --where k0=<k0>` on the six selection graphs; `scale.py grain design-scale.json <dir>`.
   When it replaces today's, grid `grain-check --where k0=<k0>` on what its `need` lists, the quarters with
   `--batch`; `grain` again.
6. **Stage 3a.** With `IG_EXTRACTOR_URL` set in the environment (never written out): `extraction.py leak
   design-scale.json <dir>/l36-qwen3.npz <dir>/leak.json`.
7. **Stage 3b.** Grid `screen` on the decided `dev`, `dev-cyr`, `cal` and `w24` graphs; `scale.py screen`.
8. **Stage 3c.** Grid `noise3 --where cell=<the shortlist>` on `cal`, `dev` and `dev-cyr`, then `scale.py noise
   design-scale.json <dir> weight`; grid `weight --where cell=<the shortlist>` on `cal`, `dev`, `cal-cyr` and
   `dev-cyr`; `scale.py weight`. From here every grid also takes stage 2's pick (`--where grain=P
   share_rule='"R"' k0=<k0>`) when it replaced today's.
9. **Stage 3d.** Grid `check3 --where cell='"C"' eta=0,E` on what `scale.py transfer` lists, the quarters with
   `--batch`; grid `raw --where cell='"C"' lambda_ent=<the pick's raw>` on the same less the guard and `cal`;
   `transfer` again.
10. **Read-outs**, then the report.

## Expected outcomes (recorded before the run; not rules)

- **Growth:** a refit passes in interleaved order and is at risk in `topics` order; the shrunk fit is safer there
  but removes only half of the offset, so it should sit near the half-recovery bar. With fitted means `l36` should
  grow well beyond 470 concepts, which widens the width ladder.
- **Grain:** `p` = 1 leaves `cal` and `dev` as they are (a factor near 1) and brings `l36`'s level 1 towards its
  topic count and its level 2 into range. The `root` share differs from 0.5 only on graphs wider than `cal`.
- **Entity term:** mutual frames are more precise than dense ones, and `lift` keeps a topic's head entities. Dates
  out raises precision by a few points. Whether any `eta` passes is not known; "keep 0" stays valid.
- **Peers:** flat between 15 and 40 at these sizes.

## Changes from the approved plan

- **Continuity** (the share of memberships that change level-1 community between today's map and a pick, against two
  detection seeds) is not read here: the harness keeps no partitions. The product's lineage measures the same thing
  between two runs (`ig_analytics.lineage`), so the live check of each adopted item reads it there.
- **Precisions** fixed with the code: stage 1's concept guard is one-sided; an order whose fall is under the premise
  asks no recovery; the worst order is the lowest recovered share of its fall; a refit's quarters before its fit are
  left out; the stage 3c fall tolerance is per set, since at `eta` 0 the map does not read the kernel; `tau` is read
  on the concepts the term links; the leak check does not pass without a date span asked again.

## Not covered

- **Real depth beyond 3.4 times, and maps of thousands of concepts.** The peers rule, a level 2 over hundreds of
  topics and the cost of detection there need a larger corpus.
- **The refill of the entity layer from below** as a corpus deepens: only a deeper corpus shows it.
- A stream rule that moves a mean with no regrow: every candidate here keeps one centred space.
- The Constant Potts Model itself: taken up only if `p` = 1 wins and uneven degrees make it differ.
- A threshold other than 0.5, the other labels as a lever, the name layer's weight, co-mention.
- Product changes, and re-extracting an existing corpus without dates.
- Gemini at scale: a guard on its saved 12-topic graphs only.
