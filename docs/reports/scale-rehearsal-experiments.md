# Growth rule, community grain and the entity term, rehearsed for scale: results (issue #282)

Question ([plan](../plans/scale-rehearsal-experiments.md)): on the corpus already loaded, which formula would the map
need at scale where round #278 found a risk: the script means the growth centres on, the grain of the communities,
and the entity term? Every rule, arm and grid was fixed in `tools/topology/design-scale.json` before the stage that
reads it. Every result carries one commit (`2fcb6d0`), one design hash (`86c7a55f…`) and an unmodified tree; the
leak check's file carries no provenance block, see «Deviations». No new load, no paid call, no GPU. Numbers marked
**read-out** decide nothing.

## Answer

- **The growth rule: keep the profile's script means.** The corpus's own means shrink a 12-topic set's largest
  level-2 community in every arrival order, by 0.06 to 0.22. Every rule that fits a script's mean on its first 1,000
  or 2,000 rows recovers all of that in interleaved order, but in blocked order (language by language, topic by
  topic) each raises the largest community above today's. The lead rule needs every order, so none leads. The "no"
  is weak: it rests on the largest share with the share bound off, just above today's highest growth seed. With the
  bound on, as the product runs, `refit-2000`'s largest share in that order is below today's (0.31 against 0.35), the
  others 0.04–0.06 above it, and every refit's level-2 topic agreement is higher. Issue #280 gets the finding and the
  next test.
- **The grain: keep today's detection, by 0.0001.** A factor `max(1, (K/k0)^p)` on both resolutions does what the
  plan expected: it leaves every graph narrower than `cal` untouched and, at `p` 1, takes a 24-topic map from 14 to
  21 level-1 communities. The pre-registered tie-break took the smaller `p`, 0.5, whose rise (0.0199) missed the bar
  of 0.02. Read afterwards, `p` 1 holds on every hold-out and on 36 topics takes level 1 from 16 to 22 and level 2
  from 7 to 9 (median). A level-2 share bound that narrows with width adds to it on the wide hold-outs: with it,
  level 2 on 36 topics is in its range at every seed and its topic agreement rises from 0.32 to 0.42. The selection
  score could not see either, since a rung the factor cannot touch pinned its level 2.
- **Dates: keep extracting, leave them out.** Asked again without the `date` label, the extractor returns 2.9 % of
  the former date spans under another label (bound 5 %), but 4.5 % of the other spans change (bound 2 %): the label
  set is part of every span's score. As pre-registered, the route becomes "keep the label, leave its links out of
  the entity term". Without dates the term's topic precision rises by 0.02–0.05 and its reach stays.
- **The entity term: `lambda_ent` stays 0.** No kernel, frame and weight is a candidate. What the round learned:
  - the frame decides more than the kernel. Keeping a pair only when each concept is among the other's 25
    strongest (the engine's own neighbour rule) raises topic precision by 0.09–0.27 for every kernel and holds a
    concept's entity edges near 8 at every width and depth. The dense term's edges double from 8 to 24 topics;
  - `lift`-mutual, which weighs an entity by how much more often it occurs in a concept than in the corpus and needs
    no cap, holds on all four selection sets at 16 % of the weight. It misses only the gain bar, by 0.001. Its
    held-out cohesion is five times as noisy as that of today's kernel in the same frame, and at that kernel's
    tolerance it fails on `cal-cyr` at every weight;
  - the self-normalised weight `eta·rho` does what the proposal claimed: the entity share is η/(1+η) within 0.02 on
    every set and kernel (0.01 up to `eta` 0.2), while `rho` differs 30 times between kernels.
- **What this corpus cannot show.** Maps of thousands of concepts (the peers rule, a level 2 over hundreds of
  topics), depth beyond about 3 times, and the entity layer's refill from below as a corpus deepens.

## Data and controls

#278's export of the 36-topic corpus (`l36-qwen3.npz`, Qwen3 vectors, every mention link with its score and label,
each row's script) and #260's Gemini export, both checked by hash. Every graph was grown under today's means in
interleaved order with three growth seeds, each saving its quarters; stage 1's other arms were grown on `dev` only,
since no candidate led.

| Set | Topics | Rows | Concepts (three seeds) | Role |
|---|---|---:|---|---|
| `val` | t09–t12 | 2,578 | 204, 206, 205 | selection, stage 2 |
| `cal` | t01–t08 | 6,883 | 246, 243, 250 | selection |
| `dev` | t13–t24 | 7,129 | 259, 273, 291 | selection |
| `w24` | t01–t24 | 16,590 | 434, 491, 446 | selection, stages 2 and 3b |
| `test` | t25–t36 | 6,614 | 226, 220, 226 | hold-out |
| `w24h` | t13–t36 | 13,743 | 335, 333, 342 | hold-out |
| `l36` | t01–t36 | 23,204 | 470, 512, 473 | hold-out, depth ladder |

Each has a Cyrillic twin where the plan names one (`cal-cyr`, `dev-cyr`, `test-cyr`, `l36-cyr`), and Gemini's
`g-cal` and `g-val` are the guard.

**Controls.** All seven passed before any stage was read (`scale.py controls`):

| Control | Result |
|---|---|
| 1. Exports | both hashes are #278's |
| 2. Reproduce | the eleven graphs regrown under today's rule give #278's final panels exactly, both Gemini graphs included |
| 3. Last quarter | the snapshot saved after `cal`'s last batch is its final graph |
| 4. Prefix | `cal`'s graph after batch 2, read through `prefix`, equals an arm grown on those rows alone, panel and entity card |
| 5. Kernel | today's term through `entity_kernels` equals the supergraph's entity edges |
| 6. Factor 1 | one detection at a factor of 1 equals the run's panel on every common marker |
| 7. Dates | without `date`, the mention links are exactly the other labels', and a name link stays only where a mention keeps its entity |

## Stage 1: the growth rule

Each rule grown on `dev` (12 topics the profile's means never saw) in three orders and three growth seeds; every
point is the median of five detection seeds. The fall and the recovery are in the largest level-2 share with the
share bound off (the probe's measure), medians over the three graphs.

| Rule | Order | Largest level-2 share (per seed) | Concepts | Topic agreement l1 / l2 | Residual script mean, Cyrillic / Latin |
|---|---|---|---:|---|---|
| `profile` (today) | interleaved | 0.82 (0.83, 0.82, 0.72) | 273 | 0.63 / 0.45 | 0.19 / 0.21 |
| | blocked | 0.36 (0.35, 0.36, 0.51) | 360 | 0.57 / 0.50 | 0.19 / 0.21 |
| | topics | 0.54 (0.45, 0.54, 0.54) | 492 | 0.46 / 0.37 | 0.19 / 0.21 |
| `own` (ceiling) | interleaved | 0.64 | 419 | 0.65 / 0.50 | 0.005 / 0.004 |
| | blocked | 0.29 | 534 | 0.63 / 0.58 | 0.005 / 0.004 |
| | topics | 0.32 | 760 | 0.50 / 0.42 | 0.005 / 0.004 |
| `refit-1000` | interleaved | 0.62 | 357 | 0.63 / 0.47 | 0.13 / 0.09 |
| | blocked | **0.51** (0.51, 0.46, 0.59) | 388 | 0.57 / 0.52 | 0.17 / 0.17 |
| | topics | 0.44 | 597 | 0.45 / 0.37 | 0.20 / 0.17 |
| `refit-1000-shrunk` | interleaved | 0.60 | 357 | 0.64 / 0.47 | 0.12 / 0.11 |
| | blocked | **0.40** (0.40, 0.40, 0.43) | 462 | 0.59 / 0.52 | 0.13 / 0.14 |
| | topics | 0.52 | 654 | 0.49 / 0.41 | 0.15 / 0.14 |
| `refit-2000` | interleaved | 0.63 | 373 | 0.64 / 0.45 | 0.05 / 0.04 |
| | blocked | **0.52** (0.52, 0.51, 0.53) | 482 | 0.61 / 0.57 | 0.11 / 0.09 |
| | topics | 0.41 | 678 | 0.51 / 0.39 | 0.13 / 0.09 |

| | interleaved | blocked | topics |
|---|---:|---:|---:|
| `own`'s fall (premise: at least 0.05 in some order) | 0.184 | 0.064 | 0.223 |
| `refit-1000` recovered (lead: at least half of each fall) | 0.209 | −0.154 | 0.106 |
| `refit-1000-shrunk` recovered | 0.223 | −0.046 | 0.020 |
| `refit-2000` recovered | 0.193 | −0.159 | 0.129 |

What a script's first rows hold, on `dev`:

| Order | Latin: topics in the first 1,000 / 2,000 rows | Cyrillic: topics in the first 1,000 / 2,000 rows | Cyrillic: languages there |
|---|---|---|---|
| interleaved | 12 / 12 | 12 / 12 | both |
| blocked | 5 / 8 | 6 / 11 | Russian only |
| topics | 5 / 8 | 4 / 7 | both, about 55 / 45 |

- **The premise holds.** The corpus's own means shrink `dev`'s largest level-2 community in every order.
- **No refit leads, so none was grown on the harm sets, nothing was confirmed and `profile` is decided.** Every
  refit recovers more than `own`'s whole fall in interleaved order. In `topics` order `refit-2000` recovers more than
  half (0.129 of 0.223), `refit-1000` just under it (0.106 against 0.111), the shrunk fit almost nothing (0.020). In
  blocked order every refit raises the largest share above today's (0.40–0.52 against 0.36).
- **The "no" is weak, and rests on one measure in one order.**
  - In blocked order today's largest share spreads from 0.35 to 0.51 over the three growth seeds. `refit-1000`'s and
    `refit-2000`'s medians (0.51, 0.52) lie just above today's highest seed, and all three of `refit-2000`'s seeds
    (0.51–0.53) above all of today's; the shrunk fit's 0.40 lies inside the range.
  - The measure is the probe's, with the share bound off. With the bound on, as the product runs, the refits' largest
    share in blocked order is 0.31–0.40 against today's 0.35, and their level-2 topic agreement 0.52–0.57 against
    0.50. With the bound off, `refit-1000`'s agreement is lower than today's (0.46 against 0.50), `refit-2000`'s level
    with it (0.50) and the shrunk fit's higher (0.52).
  - Level 2 follows language under no rule (language agreement 0.003–0.008).
  - Without the blocked order, `refit-2000` would have led and gone on to the harm sets.
- **The few-topics account does not explain it either.** In `topics` order a script's first rows hold as few topics
  as in blocked order, or fewer, and there the refits help. In blocked order the Cyrillic mean is fitted on Russian
  alone, yet the map does not split by language. The residual's size does not explain it: blocked `refit-1000`
  leaves 0.17, under today's 0.19–0.21, and gives the larger community. What the blocked order changes is not
  established here.
- **Growth order alone moves the map more than any rule.** Under today's means, `dev`'s largest level-2 share is
  0.82 interleaved, 0.36 blocked and 0.54 by topic, with 273, 360 and 492 concepts. Order is how a corpus arrives,
  not a parameter: a risk to know, not a lever.
- **A first-rows fit does not reach the corpus's own means even when the load interleaves.** After 1,000 rows of
  each script the residual is 0.09–0.13, after 2,000 rows 0.04–0.05; the corpus's own leave 0.005.

## Stage 2: the communities' grain

`k0` = 246, the median concepts of `cal`'s three graphs. The fall null over 25 detection seeds, from the medians of
disjoint blocks of five, is 0.0038 on `cal` and 0.0064 on `dev`, so the floor of 0.02 is the tolerance.

| Set | Concepts | Factor at `p` 1 | Level-1 communities / topics: today → `p` 1 | Level-2 communities: today → `p` 1 |
|---|---:|---:|---|---|
| `val` | 205 | 1 | 9 / 4 → 9 | 3 → 3 |
| `cal` | 246 | 1 | 9 / 8 → 9 | 4 → 4 |
| `dev` | 273 | 1.11 | 13 / 12 → 13 | 5 → 5 |
| `w24` | 446 | 1.81 | 14 / 24 → 21 | 8 → 9 |
| `cal-cyr` | 238 | 1 | 11 / 8 → 11 | 3 → 3 |
| `dev-cyr` | 219 | 1 | 11 / 12 → 11 | 4 → 4 |

| Cell (`p`, share bound) | Passes | Worst-rung topic agreement l1 / l2 |
|---|---|---|
| 0, fixed (today) | yes | 0.573 / 0.411 |
| 0, root | no: on `w24` level 2 gains communities and level 1 none, so the level-1 to level-2 ratio falls under its floor | 0.573 / 0.411 |
| 0.5, fixed | yes | 0.593 / 0.411 |
| 0.5, root | yes | 0.593 / 0.411 |
| 1, fixed | yes | 0.608 / 0.411 |
| 1, root | yes | 0.608 / 0.411 |

- **Today's detection stays, by the pre-registered rule and by 0.0001.** `p` 0.5 and 1 are both within the tolerance
  of the best level-1 score, so the rule takes the smaller, 0.5. Its rise over today's, 0.0199, misses the bar of
  0.02; `p` 1 rises by 0.035. No hold-out was read for the decision.
- **The factor acts where the plan expected, and only there.** Its floor leaves every graph narrower than `cal`
  untouched: `val` and both twins give the same map in every cell. On `dev` (factor 1.11) the median counts stay
  and level-1 topic agreement rises by 0.009 at `p` 1, one seed gaining a level-1 community. On `w24`
  (1.81) `p` 1 takes level 1 from 14 to 21 communities for 24 topics, level 2 from 8 to 9 with its largest community
  from 0.45 to 0.30, and level-2 topic agreement from 0.44 to 0.49. Today's detection misses `w24`'s pre-registered
  level-2 range (6–50) at one seed, with 4 communities; `p` 1 meets it at every seed.
- **Why the rule could not see it.** A cell's score is its worst selection rung. At level 1 that is `w24`, the rung
  the factor acts on most. At level 2 it is `dev-cyr`, where the factor is 1 by its floor, so every cell scores 0.411
  and level 2 cannot decide. The pick then took the smaller `p` among cells level with the best, and compared that
  pick, not the best, with today's: a tolerance that is not transitive (0.5 is level with 1, and with today's, while
  1 is not level with today's).
- **The share bound cannot show its effect on the selection score.** It acts on level 2 only, which `dev-cyr` pins.
  On the selection rungs it lowers `dev`'s largest level-2 share at every `p` (0.47 to 0.35–0.41) without moving its
  topic agreement, equals `fixed` on `w24` at `p` 1, and at `p` 0 breaks the level ratio there.

**Read-out: the grain on the hold-outs.** Stage 2 kept today's detection, so its confirmation was not part of the
decision. The `grain-check` grid was read on the hold-outs afterwards, to say whether the tie-break cost a real gain.

| Graph (topics) | Concepts | Level 1: today / `p` 0.5 / `p` 1 | Level 2 | Largest level-2 share | Topic agreement l1 | Topic agreement l2 |
|---|---:|---|---|---|---|---|
| `test` (12) | 226 | 11 / 11 / 11 | 4 / 4 / 4 | 0.37 / 0.37 / 0.37 | 0.471 / 0.471 / 0.471 | 0.331 / 0.331 / 0.331 |
| `w24h` (24) | 335 | 15 / 17 / 18 | 4 / 4 / 5 | 0.44 / 0.44 / 0.44 | 0.467 / 0.470 / 0.471 | 0.271 / 0.271 / 0.299 |
| `l36` (36) | 473 | 16 / 19 / 22 | 7 / 7 / 9 | 0.45 / 0.40 / 0.37 | 0.495 / 0.506 / 0.519 | 0.322 / 0.342 / 0.398 |
| `l36-cyr` (36) | 331 | 15 / 16 / 17 | 4 / 4 / 4 | 0.48 / 0.48 / 0.46 | 0.480 / 0.483 / 0.485 | 0.290 / 0.290 / 0.295 |

`p` 1 is ready and loses no topic agreement on any hold-out, and on `l36` it rises by more than the tolerance at
level 1 (+0.024): it passes the confirmation's checks on the final graphs, while the quarters' readiness, which the
confirmation also asks, was not read. On `l36` it raises level-2 topic agreement by 0.076; its level 2 has 10, 7 and
9 communities, so one seed stays under the range of 8–70.

With the `root` share bound beside `p` 1, level 2 rises further on the wide hold-outs, and every cell stays ready:

| Graph | Level 2 per seed, `p` 1 fixed / root | Largest level-2 share | Topic agreement l2 |
|---|---|---|---|
| `w24h` | 5, 4, 5 / 8, 6, 5 | 0.44 / 0.41 | 0.299 / 0.368 |
| `l36` | 10, 7, 9 / 11, 10, 9 | 0.37 / 0.26 | 0.398 / 0.419 |
| `l36-cyr` | 4, 4, 4 / 7, 6, 5 | 0.46 / 0.36 | 0.295 / 0.359 |

## Stage 3a: dates out

300 chunks with a date span, sampled from the 9,282 that hold one at threshold 0.5, were extracted again on the
extractor's server: once with every label of the profile and once without `date`. No request was refused.

| | Measured | Bound | |
|---|---:|---:|---|
| Former date spans returned under another label | 0.029 (of 525) | under 0.05 | passes |
| Other spans changed (lacking or added, away from a former date span) | 0.045 (of 2,030) | under 0.02 | fails |

- **Dropping the label is not confirmed.** The dates do not move into other labels, but removing one label from the
  request moves 4.5 % of the other spans: GLiNER reads the label list together with the text, so the label set is
  part of every span's score. Repeat variation is not the cause: asked again with the same labels, #278's control 3
  found 200 of 200 texts equal at 0.5.
- **As pre-registered, the proposal becomes "keep extracting, leave out".** The extractor's profile keeps `date`; the
  entity layer leaves the date-labelled links, and the name links of entities left without a mention, out of the
  entity term. That is the layer every later step of this round ran on.

**Read-out: the term with and without dates** (today's kernel, dense):

| | `dev` with / without dates | `dev-cyr` with / without dates |
|---|---|---|
| Topic precision | 0.337 / 0.389 | 0.399 / 0.420 |
| Reach | 0.963 / 0.956 | 0.973 / 0.968 |
| Entity edges a concept | 51.1 / 43.2 | 43.3 / 40.5 |

## Stage 3b: the kernels, screened

With dates out; medians over the three graphs.

| Cell | Topic precision `dev` / `dev-cyr` / `cal` / `w24` | Reach `dev` / `dev-cyr` | Edges a concept `cal` → `w24` | Out |
|---|---|---|---|---|
| today, dense (control) | 0.389 / 0.420 / 0.585 / 0.319 | 0.956 / 0.968 | 33 → 75 | cost |
| today, mutual | 0.596 / 0.646 / 0.761 / 0.592 | 0.952 / 0.968 | 7.8 → 8.1 | |
| relative, dense | 0.395 / 0.442 / 0.566 / 0.322 | 0.956 / 0.968 | 36 → 90 | cost |
| relative, mutual | 0.494 / 0.576 / 0.659 / 0.502 | 0.952 / 0.968 | 8.1 → 8.0 | |
| cosine, dense | 0.439 / 0.496 / 0.600 / 0.361 | 0.956 / 0.968 | 36 → 90 | cost |
| cosine, mutual | 0.595 / 0.675 / 0.735 / 0.614 | 0.952 / 0.968 | 7.5 → 7.8 | |
| lift, dense | 0.508 / 0.603 / 0.663 / 0.443 | 0.959 / 0.973 | 36 → 89 | cost |
| lift, mutual | **0.609** / 0.723 / 0.750 / 0.628 | 0.956 / 0.973 | 7.9 → 8.1 | |

Chance (the share of concept pairs of one majority topic): 0.097 on `dev`, 0.104 on `dev-cyr`, 0.141 on `cal`, 0.049
on `w24`.

- **Shortlist: `lift`-mutual and `today`-mutual, with `today`-dense as the control.** `cosine`-mutual is third, 0.0009
  behind `today`-mutual, and above it on `w24`; `lift`-mutual leads on every set.
- **The frame decides more than the kernel.** The mutual frame raises topic precision by 0.09–0.27 for every kernel,
  and holds a concept's entity edges near 8 at every width. Every dense cell's edges more than double from `cal` to
  `w24`, so all four are out on cost.
- **No kernel loses reach.** Every cell reaches 0.95–0.97 of the concepts.
- **The kernel proposed with the issue (`relative`) is the weakest of the new ones in either frame.**

## Stage 3c: the weight

Today's detection (stage 2 kept it), dates out, threshold 0.5. Tolerances from 25 detection seeds at `eta` 0, per
cell:

| Cell | Gain | Held-out cohesion | Fall (`dev` / `dev-cyr`) |
|---|---:|---:|---|
| today, dense (control) | 0.01 (floor) | 0.005 (floor) | 0.0064 / 0.0037 |
| today, mutual | 0.01 (floor) | 0.0196 | 0.0064 / 0.0037 |
| lift, mutual | 0.01 (floor) | 0.1038 | 0.0064 / 0.0037 |

Each point: the median gain over its own weight-0 map, and whether it holds (the rules failed otherwise).

| Cell | `eta` | Entity share | `cal` | `dev` | `cal-cyr` | `dev-cyr` |
|---|---:|---:|---|---|---|---|
| lift, mutual | 0.05 | 0.046 | +0.004 holds | −0.002 holds | +0.011 holds | +0.004 holds |
| | 0.1 | 0.088 | −0.006 holds | +0.007 topic, balance, level 2, fall | +0.015 holds | +0.007 holds |
| | 0.2 | 0.161 | +0.009 holds | +0.010 holds | +0.006 holds | +0.006 holds |
| | 0.4 | 0.278 | +0.023 holds | +0.014 level 2 | +0.019 holds | +0.017 holds |
| | 0.8 | 0.434 | +0.054 holds | +0.018 holds | +0.025 holds | +0.010 ready |
| today, mutual | 0.05 | 0.045 | +0.003 holds | −0.006 cohesion | +0.004 holds | +0.000 cohesion |
| | 0.1 | 0.086 | +0.004 level 2, cohesion | −0.010 cohesion | +0.002 cohesion | −0.005 cohesion |
| | 0.2 | 0.159 | +0.009 level 2, cohesion | +0.007 cohesion | −0.021 cohesion | −0.000 cohesion |
| | 0.4 | 0.274 | +0.012 level 2 | +0.016 level 2 | +0.013 cohesion | +0.024 holds |
| | 0.8 | 0.430 | +0.006 topic, balance, level 2, cohesion | +0.013 cohesion | +0.033 cohesion | +0.014 holds |
| today, dense | 0.05 | 0.045 | +0.002 level 2 | +0.003 cohesion | +0.010 holds | +0.002 cohesion |
| | 0.1 | 0.087 | +0.001 level 2, cohesion | +0.002 cohesion | +0.003 cohesion | +0.005 holds |
| | 0.2 | 0.160 | +0.001 topic, balance, level 2, cohesion | +0.001 cohesion | −0.008 cohesion | +0.005 holds |
| | 0.4 | 0.276 | +0.007 topic, balance, level 2, cohesion | +0.011 cohesion | +0.010 holds | +0.009 cohesion |
| | 0.8 | 0.432 | +0.003 topic, balance, level 2, cohesion | +0.012 holds | +0.006 cohesion | +0.020 cohesion |

- **No candidate, so `lambda_ent` stays 0.**
- **`lift`-mutual is the first entity term that holds at a weight that matters.** At `eta` 0.2 (16 % of the weight)
  it holds on all four sets and misses only the gain bar: +0.009 on `cal` and +0.010 on `dev` against 0.01 (0.0088
  and 0.0099 before rounding). At 0.8 it gains 0.054 and 0.018, and `dev-cyr` loses multilingual-readiness. Today's
  kernel, in either frame, fails held-out cohesion or level 2 at almost every point, as in #278.
- **Part of that holding is its own noise.** `lift`-mutual's held-out cohesion moves between detection seeds five
  times as much as `today`-mutual's (tolerance 0.104 against 0.020). Judged at `today`-mutual's tolerance
  (**read-out**), it fails cohesion on `cal-cyr` at every weight, on `dev-cyr` at 0.05 and 0.1 and on `cal` at 0.1.
- **The normalisation does what the proposal claimed.** At every `eta` the entity share is η/(1+η) within 0.02, on
  all four sets and for every kernel, and within 0.01 up to 0.2: 0.045–0.046 at 0.05, 0.158–0.163 at 0.2,
  0.429–0.438 at 0.8 (η/(1+η) 0.444). `rho` differs
  by kernel more than 30 times (0.11–0.13 today-dense, 0.20 today-mutual, 3.5–3.9 lift-mutual) and across the four
  sets by at most 1.15 times. The fade under half reach never acted.

## Stage 3d: transfer

No grid was run: stage 3c has no pick, so `scale.py transfer` proposed nothing (`transfer.json`).

## Read-outs, deciding nothing

**Diagnostics** (grid `diagnostic` on the four weight sets, judged by stage 3c's rules against the same map at weight
0 with the same threshold and dates; tolerances as in stage 3c, measured at 0.5 with dates out). With no pick, the
plan's "pick at 0.7 and with dates kept" was read for the nearest miss, `lift`-mutual.

- **#278's verdict reproduces.** Today's dense term with dates at threshold 0.5 costs `cal` a level-2 community at
  every weight and is a candidate nowhere.
- **Dates out is what lets `lift`-mutual hold at 0.2.** With dates kept it fails level 2 on `cal` and `dev` there.
- **Threshold 0.7 gives no candidate either.** The nearest point, `lift`-mutual at 0.4 with dates out, holds on
  `cal`, `dev` and `cal-cyr` with gains of 0.015–0.023 and fails the fall rule on `dev-cyr`.
- The points at 0.5 with dates out equal stage 3c's.

**Peers** (today's detection, weight 0, dates out):

| Graph | Peers | Related pairs | Components | Isolated concepts | Level 1 / level 2 | Largest level-2 share | Topic agreement l1 / l2 |
|---|---:|---:|---:|---:|---|---:|---|
| `w24` | 15 | 1,986 | 11 | 10 | 26 / 18 | 0.35 | 0.591 / 0.502 |
| | 25 | 3,758 | 1 | 0 | 14 / 8 | 0.45 | 0.573 / 0.438 |
| | 40 | 6,600 | 1 | 0 | 13 / 4 | 0.46 | 0.567 / 0.386 |
| `l36` | 15 | 2,052 | 14 | 11 | 30 / 20 | 0.37 | 0.509 / 0.364 |
| | 25 | 3,869 | 3 | 2 | 16 / 7 | 0.45 | 0.495 / 0.322 |
| | 40 | 6,677 | 1 | 0 | 13 / 4 | 0.45 | 0.487 / 0.300 |

Not flat, against the expectation. Fewer peers give a finer map that follows the topics better at both levels, at
the cost of fragments: at 15 peers about 10 concepts are left alone and the graph falls into 11–14 components.

**Hubs along depth** (`l36`'s quarters, dates out, medians over three graphs):

| Quarter | Concepts | Median members | Links over the cap of 50 | Hubs with their links in one topic | Entity term's precision at 50 / at ⌊√N⌋ | Semantic term's precision |
|---|---:|---:|---:|---:|---|---:|
| 1 (6 batches) | 440 | 17 | 8.7 % | 0.73 | 0.309 / 0.304 | 0.473 |
| 2 (12) | 463 | 30 | 10.3 % | 0.60 | 0.268 / 0.246 | 0.473 |
| 3 (18) | 470 | 42 | 12.2 % | 0.50 | 0.258 / 0.227 | 0.484 |
| 4 (24) | 473 | 50 | 13.2 % | 0.47 | 0.259 / 0.216 | 0.476 |

At a fixed width, the entities over the fixed cap carry more links as the corpus deepens, and fewer of them belong to
one topic. The cap of 50 keeps the dense term more precise than ⌊√N⌋ at every quarter: what it removes is half
general and half topical at depth.

**The term along depth** (`l36`, dates out):

| Cell | Precision, quarters 1 → 4 | Edges a concept, quarters 1 → 4 | Mean incident weight, semantic over entity, 1 → 4 |
|---|---|---|---|
| today, dense | 0.309 → 0.259 | 47 → 93 | 0.11 → 0.10 |
| today, mutual | 0.511 → 0.542 | 8.0 → 7.7 | 0.21 → 0.23 |
| relative, mutual | 0.494 → 0.466 | 8.0 → 8.0 | 4.2 → 14.4 |
| cosine, mutual | 0.539 → 0.555 | 7.7 → 7.9 | 3.2 → 4.3 |
| lift, mutual | 0.565 → 0.579 | 7.9 → 8.4 | 3.5 → 5.0 |

**Emulated depth** on `l36`, each cap divided as a corpus 4 and 16 times deeper would set it (today's 50 to 12 and 3;
⌊√N⌋ to 76 and 38): reach stays 0.95–0.97 for every capped cell. A lower bound, since the emulation cannot add the
entities a deeper corpus would lift from one chunk to several.

**The proposal's table, row by row.**

| Claim (with the issue) | Proposed | What this round measured |
|---|---|---|
| At depth a topic's head entities cross the cap of 50, become hubs and leave the supergraph; the entity share goes to 0 | the cap `max(50, ⌊α√N⌋)` | Along `l36`'s depth (the median concept 17 → 50 members) the links over 50 rise from 8.7 % to 13.2 %, and the hubs with their links in one topic fall from 0.73 to 0.47. The term does not vanish: it reaches 0.94 → 0.97 of the concepts. ⌊√N⌋ keeps almost every link (1.3 % over it) and is less precise than 50 at every quarter. At an emulated 16 times the depth, reach stays 0.95. The cap matters less than the frame. |
| `W_ent / W_sem ≈ 7` is steady; at depth `min(f_u, f_v)` grows faster than its denominator | relative frequencies `f/M_u`, or L2-normalised TF-IDF | Not steady over width: 7.8 to 11.8 (#278). Along depth today's ratio holds (semantic over entity 0.11 → 0.10 dense, 0.21 → 0.23 mutual). Relative frequencies drift the most, `relative`-mutual 4.2 → 14.4; the L2-normalised `cosine` 3.2 → 4.3, `lift` 3.5 → 5.0. `relative` is also the least precise new kernel. |
| A fixed `k` becomes local on 5,000–15,000 concepts | `k(K) = clip(⌊c·ln K⌋, 15, 40)` | Not testable here: the graphs have 205–473 concepts (medians), where `⌊4·ln K⌋` gives 21–24, beside today's 25. Peers are not flat on `w24` and `l36`: 15 gives a finer map that follows the topics better, at the price of 11–14 components; 40 a coarser one. |
| A fixed resolution merges small topics (the resolution limit), and the bound 0.5 lets 200 topics fall into 3 domains | a share bound `min(0.5, c/√K)`, or CPM | The resolution limit shows already: 14 level-1 communities for 24 topics, 16 for 36. Scaling both resolutions by `(K/k0)^p` at `p` 1 lifts `w24` to 21 and `l36` to 22, and with the shrinking bound beside it `l36`'s level 2 is in its range at every seed; the rule kept today's by 0.0001. CPM was not tested. |
| `eta` = 0.15 always means "entities add about 15 % of a concept's semantic weight", whatever the extractor, threshold or size | `w = w_sem + eta·min(kappa_max, mu_sem/mu_ent)·w~_ent` | Holds on the four sets measured: the entity share is η/(1+η) within 0.02 for every kernel (0.01 up to 0.2), with `rho` 30 times apart between kernels. No `eta` passed, so whether one number transfers along width and depth was not reached. |

## Against the expectations recorded before the run

| Expected | Found |
|---|---|
| A refit passes in interleaved order and is at risk in `topics` order; the shrunk fit sits near the half-recovery bar | Every refit passes in interleaved order; in `topics` order `refit-2000` passes and `refit-1000` is just under; every one fails in blocked order, which was not expected. The shrunk fit is far under the bar in `topics` order (0.020). |
| With fitted means `l36` grows well beyond 470 concepts | Not read: no refit was grown on `l36`. On `dev`, `own` grows 419–760 concepts against 273–492. |
| `p` 1 leaves `cal` and `dev` as they are and brings `l36`'s level 1 towards its topic count and level 2 into range | As expected for level 1 (read-out for `l36`: 16 → 22); level 2 reaches the range at two of three seeds, at all three with the `root` bound. Not picked. |
| The `root` share differs from 0.5 only on graphs wider than `cal` | As expected. |
| Mutual frames are more precise than dense ones, and `lift` keeps a topic's head entities | Mutual is more precise for every kernel, by 0.09–0.27; `lift` is the most precise kernel in both frames by the screen's measure (the lower of `dev`'s and `dev-cyr`'s), though today's kernel leads in the mutual frame on `cal`. |
| Dates out raises precision by a few points | 0.02–0.05. |
| Whether any `eta` passes is not known | None passes; one misses by 0.001. |
| Peers are flat between 15 and 40 | Not flat. |

## Deviations from the plan

- **The leak check's file has no provenance block.** `extraction.py leak` writes its result without one; it ran from
  `2fcb6d0` with the tree unmodified, between the controls and stage 2, like every other step.
- **Read-outs past the plan's list,** each deciding nothing: the grain on the hold-outs (stage 2 kept today's, so the
  plan ran no `grain-check`); `lift`-mutual judged at `today`-mutual's cohesion tolerance; the diagnostics read for
  the nearest miss, since there is no pick; the `depth` grid read at the real quarters as well as at emulated depth.
- **Stage 1's analysis beyond its rule** (the first rows' topics and languages, language agreement, residual norms)
  was read after the decision, to explain it; it changes nothing.

## What follows

- **Issue #280 (the growth rule)** gets stage 1's finding. The case worth testing next is `refit-2000` in blocked
  order on more growth seeds and a second set, judged on the largest share with the bound on and off and on level-2
  topic agreement together. What the blocked order changes is open.
- **Dates leave the entity term by exclusion, not by the extractor's label set:** an issue for the product, with the
  exclusion as an analytics or entity-layer setting and the extractor's profile unchanged.
- **Not adopted, and the two nearest misses for a next round** (each needs its own pre-registration):
  - the resolution factor at `p` 1 with the `root` share bound, under a pick rule that compares the best cell, not the
    smallest level one, and a level-2 score that a rung the factor cannot touch does not pin;
  - `lift` in the mutual frame at `eta` 0.2, read with more detection seeds so that its held-out cohesion noise
    shrinks.
- Nothing in the product changes in this round.
