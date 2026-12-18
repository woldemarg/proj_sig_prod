# The extractor's threshold and the entity weight, picked together: results (issue #278)

Question ([plan](../plans/joint-calibration-experiments.md)): can entities carry a weight in the multilingual map, at
the extractor threshold that suits them, with communities that still follow the topic and not the language, and
without a level-2 community taking over? Every rule, arm and grid was fixed in `tools/topology/design-joint.json`
before the stage that reads it. Every result carries one commit (`2a1ca2a`), one design hash (`f110a618…`) and an
unmodified tree. The two commits after the plan's (`fb8265d`, `2a1ca2a`) came before any stage was read; see
«Deviations». Numbers marked **read-out** decide nothing.

## Answer

- **Keep the threshold at 0.5 and `lambda_ent` at 0.** No pair of threshold and weight is a candidate, so nothing is
  adopted and no values PR follows. The "no" does not hang on one set:
  - on `cal` (8 topics), every weighted point at every shortlisted threshold costs level 2 a community at two of three
    seeds. Level 2's topic agreement then falls by 0.11–0.12, and the topic, balance and level-2 rules fail at all 18
    points;
  - on `dev-cyr`, held-out cohesion falls at some seed by more than its tolerance at 17 of 18 points;
  - where a weight holds, its gain is at the noise floor. On `dev` at 0.5 it is 0.009–0.013 against a tolerance of
    0.01.
- **The bound does what it was built for, and no more.** Weight 0.25 with the share bound off merges `cal`'s level 2
  into one community at every seed, as in #272. With the bound on, the share search raises `resolution_l2` to
  0.45–0.5 and level 2 keeps 3 communities. The base keeps 3 or 4. A merge from 4 to 3 leaves no community over
  half, so the bound does not see it.
- **A higher threshold makes the entity term cleaner, but not enough to change the answer.** Its topic precision
  rises from 0.34 at 0.5 to 0.41 at 0.8 on `dev`, while the concepts it reaches fall from 96 % to 93 %. No threshold
  turns a failing weight into a passing one.
- **The growth rule deserves its own round (issue #280).** On 12 topics the script means never saw, means fitted on
  the corpus itself shrink the largest level-2 community, with the bound off, from 0.83 to 0.55 of the memberships
  (median). The bar was a fall of 0.05 and more than `cal`'s seed spread (0.16). Means from the first 1,000 rows get
  part of the way.
- **What the read-out measured.** None of it moves a profile:
  - the cap of 50 removes entities a single topic turns on;
  - dates are the label that links unrelated topics most;
  - the entity term does not vanish on a set 3.4 times larger: its share grows;
  - a raw weight transfers across sizes better than a self-normalised one would.

## Data and controls

**Corpus L36.** 36 topics in English, Ukrainian and Russian, 10 public articles per topic and edition
(`tools/topology/corpus.py`): 1,080 files. Topics t01–t12 are #260's 360 files. t13–t36 were built for this round,
topic by topic, from an ordered list of candidates outside the repository. Three candidates were skipped (two too
short, one without both Cyrillic editions), each code going to the next candidate.

- **The load.** A scratch stack from the round's branch, both models on the owner's servers: Qwen3 embeddings and the
  multilingual GLiNER behind a profile at threshold 0.3. The corpus was loaded in four steps (360, 120, 240 and 360
  documents), sealed as 26 batches.
- **What came in.** No document was refused. Three came back as duplicates of a document already there (twice within
  a topic, once across two), so t17 has 9 English articles and t22 and t29 have 9 Ukrainian ones. That is above the
  plan's floor of 8, so nothing was replaced. 1,077 documents, 23,204 chunks; the plan had estimated about 28,000.

| Set | Topics | Rows | Role | Cyrillic twin (rows) |
|---|---|---:|---|---|
| `cal` | t01–t08 | 6,883 | selection | `cal-cyr` (3,656) |
| `dev` | t13–t24 | 7,129 | selection, topic and balance may not fall | `dev-cyr` (4,038) |
| `test` | t25–t36 | 6,614 | hold-out | `test-cyr` (4,074) |
| `val` | t09–t12 | 2,578 | no harm | — |
| `l36` | t01–t36 | 23,204 | scale | `l36-cyr` (13,121) |

**Controls.** All five passed before any stage was read (`joint.controls`):

| Control | Result |
|---|---|
| 1. The reused articles' vectors | 9,461 of 9,461 rows matched by text hash, lowest cosine 0.999996 (bar 0.9999) |
| 2. Links at 0.5 against #260's load | the same link count per chunk on 0.9894 of the chunks (bar 0.98) |
| 3. Links filtered by score = extraction at the threshold | 200 sampled texts: 200 equal at 0.5; 198 at 0.7, the other 2 apart only within 0.001 of the threshold; none refused |
| 4. The stack's growth | at seed 42 the harness gives the stack's six numbers on the whole corpus in its 26 batches: 452 concepts, 3,665 related pairs, 58,622 memberships, 0 isolated, 1 component, 0 entity edges |
| 5. The stack's entity layer | recounted at the stack's caps, it holds the stack's bridging entities and their specificity |

The Gemini guard's arms reproduced #272's graphs: `cal` 328 concepts, 2,846 related pairs, 15,671 memberships; `val`
174, 1,471 and 6,506. At the load's threshold, 0.3, every grid's weight-0 point equals its arm's own panel at that seed
on every marker, held-out cohesion included. At another threshold, every marker but the held-out cohesion is equal;
that one is scored on the threshold's own layer.

## Stage 0: noise

Each selection graph's base map was detected at 16 detection seeds, at weight 0, and scored on each threshold's own
held-out layer.

| Threshold | 0.3 | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 | 0.9 |
|---|---:|---:|---:|---:|---:|---:|---:|
| gain null (95th percentile of the median over 3 graphs) | 0.0030 | 0.0026 | 0.0028 | 0.0029 | 0.0028 | 0.0034 | 0.0052 |
| gain tolerance (floor 0.01) | 0.01 | 0.01 | 0.01 | 0.01 | 0.01 | 0.01 | 0.01 |
| cohesion tolerance, rule 5 (floor 0.005) | 0.0079 | 0.0076 | 0.0068 | 0.0070 | 0.0062 | 0.0088 | 0.0555 |

The null spread of a gain is a quarter to a half of the floor, so the floor of 0.01 governs. Topic agreement or
balance on `dev` counts as a fall only beyond 0.0102, and on `dev-cyr` beyond 0.012.

**Read-out.** Detection noise alone moves level 2 on small sets:
- `cal`'s graph at seed 7 gives 3 level-2 communities at 7 detection seeds, 4 at 8 and 5 at one, with level 2's
  topic agreement anywhere from 0.47 to 0.63;
- at seed 1234 it gives 4 at all 16 detection seeds.

## Stage 2: the threshold shortlist

| Threshold | 0.3 | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 | 0.9 |
|---|---:|---:|---:|---:|---:|---:|---:|
| public check F1, Ukrainian | 0.579 | 0.595 | 0.611 | 0.606 | 0.595 | 0.542 | **0.415** |
| public check F1, Russian | 0.403 | 0.412 | 0.422 | 0.432 | 0.438 | 0.445 | 0.418 |
| public check F1, English (reported) | 0.557 | 0.561 | 0.564 | 0.558 | 0.553 | 0.542 | 0.488 |
| entity term's topic precision, `dev` | 0.315 | 0.321 | 0.337 | 0.351 | 0.376 | 0.405 | 0.468 |
| entity term's topic precision, `dev-cyr` | 0.372 | 0.382 | 0.399 | 0.422 | 0.449 | 0.468 | 0.539 |
| concepts with an entity edge, `dev` | 0.978 | 0.973 | 0.963 | 0.960 | 0.945 | 0.927 | 0.850 |
| concepts with an entity edge, `dev-cyr` | 0.977 | 0.975 | 0.973 | 0.964 | 0.941 | 0.913 | 0.813 |

The public check is 1,000 WikiANN test sentences per language (person, organisation, location), none refused by the
server.
- **Collapse.** 0.9 is out: its Ukrainian F1 is below 0.75 of the F1 at 0.5.
- **Starved.** No threshold falls below 0.75 of 0.5's coverage.
- **Ranking.** The rest rank by the lower of the two topic precisions.

**The shortlist is 0.5, 0.8 and 0.7.** Russian F1 is low at every threshold. The rule reads it only against 0.5, as a
guard against collapse, not as a measure of quality.

## Stage 3: the threshold and the weight

The grid is the shortlist × `lambda_ent` {0, 0.035, 0.06, 0.1, 0.15, 0.25, 0.4} at today's resolutions (2 and 0.25),
with the bound on, on three seeds of `cal`, `dev` and their twins. No threshold needed its list extended: the entity
share passed 0.6 within the listed weights.

| `lambda_ent` | 0.035 | 0.06 | 0.1 | 0.15 | 0.25 | 0.4 |
|---|---:|---:|---:|---:|---:|---:|
| entity share at 0.5 (four sets, three seeds) | 0.19–0.24 | 0.29–0.36 | 0.40–0.48 | 0.50–0.58 | 0.63–0.70 | 0.73–0.79 |
| entity share at 0.8 | 0.18–0.21 | 0.27–0.31 | 0.38–0.43 | 0.48–0.53 | 0.61–0.65 | 0.71–0.75 |

| Set | Weighted points that hold (of 18) | Rules that fail | Gain: max / median |
|---|---:|---|---|
| `cal` | 0 | topic, balance and level 2 at all 18; cohesion at 9 | 0.017 / 0.005 |
| `dev` | 8 | readiness and level 2 at 8 (seed 7 drops to 3 level-2 communities, under the range of 4); cohesion at 6; topic, balance and fall at 3 | 0.013 / 0.009 |
| `cal-cyr` | 9 | cohesion at 9 | 0.048 / 0.026 |
| `dev-cyr` | 1 | cohesion at 17 | 0.018 / 0.008 |

**No candidate.** A candidate must hold on all four and clear the gain tolerance on `cal` and `dev`. With no pick,
refinement, the hold-out, the scale gate and the Gemini guard have nothing to confirm.

**What drops `cal`.** At seeds 7 and 1234 the base has 4 level-2 communities, and any weight leaves 3, with the bound
on. At the smallest weight, level 2's topic agreement falls from 0.58 to 0.46 at seed 7 and from 0.61 to 0.49 at seed
1234, while level 1's moves by less than 0.002. At seed 1234 the base gives 4 at every detection seed, so there the
merge is the weight's. At seed 7 the base sits on the edge already (stage 0).

**What the weight buys where it holds.**
- On `dev` at 0.5, five weights of six hold. The gain is 0.009 at 0.035 and 0.012–0.013 from 0.06 to 0.4, just
  above the floor of 0.01; 0.15 fails cohesion.
- On `cal-cyr` the gain is larger (up to 0.048), but cohesion fails at half the points.
- On `dev-cyr` the median gain is positive, but at some seed a level's held-out cohesion falls past its tolerance at
  almost every point.

## The growth rule: probe (read last)

The probe grew `dev` and `dev-cyr` with today's script means (fitted on `cal`) and with two kinds of means of their
own: of the whole set (`own`, a ceiling) and of its first 1,000 rows in the interleaved order (`first`, a rule a
stream could follow). The figures are at weight 0 and threshold 0.5, with the bound off:

| Set | Script means | Largest level-2 share (seeds 42, 7, 1234) | Level-2 communities | Concepts | Topic agreement, level 2 |
|---|---|---|---|---:|---|
| `cal` | today's | 0.46, 0.60, 0.43 | 3, 3, 4 | 243–250 | 0.44–0.61 |
| `dev` | today's | 0.83, 0.83, 0.72 | 3, 2, 3 | 259–291 | 0.23–0.34 |
| `dev` | `own` | 0.55, 0.64, 0.55 | 4, 3, 5 | 411–430 | 0.35–0.43 |
| `dev` | `first` | 0.67, 0.59, 0.75 | 5, 4, 3 | 299–321 | 0.31–0.44 |
| `dev-cyr` | today's | 0.76, 0.83, 0.77 | 3, 2, 3 | 196–221 | 0.23–0.25 |
| `dev-cyr` | `own` | 0.77, 0.78, 0.78 | 3, 3, 3 | 273–295 | 0.23 |
| `dev-cyr` | `first` | 0.78, 0.67, 0.62 | 3, 3, 4 | 251–276 | 0.23–0.40 |

**The trigger fires.** On `dev`, `own` lowers the largest share by 0.27 (median), against the bars of 0.05 and
`cal`'s spread over seeds (0.164).
- On the Cyrillic-only set, `own` changes nothing. One script's mean moves every row alike, so the effect lives
  between scripts.
- `first` lowers the share on `dev` by 0.15 (median), and on `dev-cyr` at two seeds of three.
- The follow-up round is issue #280. It covers a script that arrives later and blocked orders, on the saved exports
  with no new load.

## Read-out: scale and labels

**The cap of 50** (an entity in more chunks leaves the term), weight 0:

| Set, threshold | Entities over the cap | Their links | Of them, in one topic | Of all bridging entities, in one topic |
|---|---:|---:|---:|---:|
| `cal`, 0.5 / 0.7 / 0.8 | 0.4 % / 0.6 % / 0.5 % | 8.3 % / 10.0 % / 9.6 % | 100 % / 100 % / 100 % | 80 % / 81 % / 82 % |
| `l36`, 0.5 / 0.7 / 0.8 | 0.8 % / 0.6 % / 0.6 % | 13.7 % / 10.5 % / 9.9 % | 36 % / 59 % / 67 % | 69 % / 70 % / 71 % |

The cap removes few entities but a tenth of the links. On 8 topics every entity it removes belongs to one topic. On 36
topics a third to two thirds of them still do, more of them as the threshold rises.

**Caps that follow the corpus** (the specification's ⌊√N⌋ and 2⌊√N⌋ against 50 and 100), at the positive control's
weight 0.25 and 0.5 in place of a pick:

| Set | Entity share: 50/100, ⌊√N⌋, 2⌊√N⌋ | Gain over weight 0 under the same caps: 50/100, ⌊√N⌋, 2⌊√N⌋ | Level-2 communities and largest share, ⌊√N⌋ |
|---|---|---|---|
| `cal` | 0.657, 0.671 (82/164), 0.678 | 0.006, 0.017, 0.004 | 3, 0.43 |
| `dev` | 0.693, 0.703 (84/168), 0.713 | 0.013, 0.015, 0.014 | 5, 0.47 |
| `l36` | 0.747, 0.801 (152/304), 0.805 | 0.009, 0.006, 0.004 | 4, 0.47 |

The entity term does not vanish on the larger set: at a fixed weight its share is 0.747 on `l36` against 0.657 on
`cal` (Cyrillic twins: 0.732 against 0.642), 1.14 times. The scale gate's 0.75 would hold. Caps that follow the
corpus add 1–6 points of share. They do not raise the weight's gain consistently, and on `l36` the larger caps lower
it. Each caps setting has its own scoring graph, so only gains compare across them. The scaling stays open (04 G-3):
this measurement does not support it.

**Size and the two terms** (weight 0.25, threshold 0.5): per concept, each term's incident weight against its member
count.

| Set | Rank correlation, entity / semantic | Log-log slope, entity / semantic | Mean incident ratio, semantic / entity |
|---|---|---|---:|
| `cal` | 0.83 / 0.81 | 0.47 / 0.29 | 0.123 |
| `dev` | 0.84 / 0.83 | 0.47 / 0.37 | 0.107 |
| `l36` | 0.89 / 0.85 | 0.50 / 0.44 | 0.084 |
| `cal-cyr` / `dev-cyr` / `l36-cyr` | 0.79 / 0.67, 0.83 / 0.65, 0.89 / 0.85 | 0.46 / 0.29, 0.53 / 0.27, 0.48 / 0.40 | 0.134 / 0.118 / 0.091 |

The entity term grows faster with a concept's size than the semantic term on every set. Between `cal` and `l36` the
ratio of the terms' mean incident weights moves by a third (0.123 to 0.084), while the entity share at a fixed weight
moves by 0.09. The share is the steadier of the two, which supports the raw weight over a self-normalised one. This is
measured at one weight.

**Labels** (`dev`, threshold 0.5; at 0.7 and 0.8 persons stay the purest and most precise of the frequent labels, and
dates the least):

| Label | Share of the bridging links | Link purity (one topic) | Topic precision of its own term | Its term against the full term |
|---|---:|---:|---:|---:|
| person | 0.316 | 0.952 | 0.493 | 0.77 |
| location | 0.280 | 0.551 | 0.286 | 1.18 |
| date | 0.187 | 0.330 | 0.173 | 1.09 |
| organization | 0.127 | 0.797 | 0.401 | 0.57 |
| product | 0.046 | 0.962 | 0.477 | 0.32 |
| event | 0.033 | 0.865 | 0.413 | 0.48 |
| creative work | 0.012 | 0.967 | 0.324 | 0.31 |

- **Dates** carry a fifth of the bridging links, with the lowest purity and the lowest precision. A higher threshold
  trims them (0.114 of the links at 0.8), so part of 0.8's precision is fewer dates.
- **Locations** give the heaviest term at middling precision.
- **Persons** are the cleanest.

**A wider corpus**, from the arms' own panels (medians over three seeds):

| Set | Rows | Concepts | Mean path | Level 1 / level 2 | Largest level-2 share | Topic agreement, L1 / L2 | Language agreement, L1 |
|---|---:|---:|---:|---|---:|---|---:|
| `val` (4 topics) | 2,578 | 205 | 2.99 | 9 / 3 | 0.43 | 0.64 / 0.76 | 0.017 |
| `cal` (8) | 6,883 | 246 | 2.61 | 9 / 4 | 0.43 | 0.73 / 0.58 | 0.014 |
| `dev` (12) | 7,129 | 273 | 2.57 | 13 / 5 | 0.47 | 0.63 / 0.45 | 0.007 |
| `test` (12) | 6,614 | 226 | 2.52 | 12 / 4 | 0.41 | 0.48 / 0.33 | 0.016 |
| `l36` (36) | 23,204 | 473 | 3.18 | 16 / 7 | 0.44 | 0.50 / 0.32 | 0.005 |

Language agreement stays at 0.005–0.02 everywhere, so the map groups by topic and not by language at every size.
- **Two levels coarser than the topics.** On 36 topics, level 1 holds 16 communities and level 2 holds 5–7. That is
  under `l36`'s pre-registered level-2 range of [8, 70], so on the wide set the base itself misses that part of
  readiness.
- **Concepts per topic.** The set has 3.4 times the rows of `cal` but 1.9 times its concepts.

At 25 peers and resolution 2, the map joins neighbouring topics rather than splitting them.

## Against the expectations recorded before the run

- **Threshold.** The expected shortlist was 0.5, 0.6 and 0.7. It came out as 0.5, 0.8 and 0.7: topic precision rose
  with every step. 0.9 fell to the collapse rule, as expected.
- **Weight.** A pick between 0.06 and 0.15 at 0.5 was thought possible under the bound. The bound stopped the total
  merge (one community) but not the loss of one level-2 community on `cal`, and `dev-cyr` failed cohesion.
- **Scale.** More entities over the cap on the large set: yes at 0.5 (0.8 % against 0.4 %), and fewer of them
  topic-specific. The term kept its share; it grew.
- **Labels.** Dates were expected to link unrelated topics most. They do.
- **Growth rule.** `own` was expected to lower the largest share on unseen topics. It does on the mixed set, not on
  the Cyrillic one. A first batch gets about half the way.

## Deviations from the plan

- **Two harness changes after the plan's commit, before any stage (PR #279).**
  - A dry run of control 4 on the first 480 documents grew the stack's concepts but missed one membership and one
    related pair. The cause was centring: the harness gave chunks without letters the Latin mean, the stack the
    average of the script means.
  - The export now records each row's script by the stack's own rule (`fb8265d`). After that, the dry run matched the
    stack's growth log at every batch.
  - Control 4 compares six numbers, as #260's stack checks did, not the concept count alone. Its expected values were
    committed after the load (`2a1ca2a`).
- **The reference file of the borrowed corpus.** `run` also loads the reference embedder's vectors for an arm's
  corpus, here `s360b-qwen3.npz`, which the run-book did not name. A frozen arm reads only its batch bounds from it.
  #260's Qwen3 export of the same 360 documents was placed there, as #272's guard arms had it. The first run of
  `j-gemini-cal` stopped on the missing file before any result and was run again.
- **With no pick.** The `check` grid on the hold-out and guard arms and the `diagnostic` grid were not run. The
  read-out used:
  - grid `check` on `l36` and `l36-cyr`: at weight 0 for the cards at the three thresholds, and at 0.25 for the share
    under today's caps;
  - grid `scaled` at weight 0.25, the positive control's, in place of a pick.

  None of these decides anything.

## What follows

- **Nothing to adopt.** The `multilingual` extractor stays at 0.5 and the analytics profile at `lambda_ent` 0, so no
  values PR follows.
- **Issue #280** covers the growth rule.
- **Two read-outs answer questions a later round could take up, if the owner wants:**
  - dates as a label of the entity term;
  - the hub cap removing topic-specific entities.

  Neither by itself makes a weight pass here: the failures are a level-2 community on 8 topics and a seed-level fall
  of cohesion on the Cyrillic twin.
- **The `l36` exports and every result** are kept outside the repository for #280. This round's scratch stack is
  removed.
