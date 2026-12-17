# Entity weight in the multilingual map: results (issue #272)

Question ([plan](../plans/entity-weight-experiments.md)): does a small entity weight, with the resolutions moved to suit
it, make concepts that share entities fall together more often, without merging level 2 or moving the grouping from
topic to language? Every rule and arm was fixed in `tools/topology/design-entity.json` before the first grid point with
a weight was read. Every result carries one commit (`1ba28e8`, PR #273), one design hash (`a4b607e2…`) and an unmodified
tree. The design later gained one line, `"analytics": {"max_share_l2": null}`, which pins the profile the run read after
PL-124 added the share bound to it (#276): its hash changes, and a grid run again under it gives the same maps. Numbers
marked **post-hoc** decide nothing; they answer questions the result raised.

## Answer

- **Keep `lambda_ent` 0.** Six points passed the screen's rules on both models' CAL graphs, with the next larger
  weight holding too. The best Qwen3 gain among them is 0.013 (λ 0.06, resolutions 2 and 0.7), against the
  pre-registered 0.02. There is no pick, so nothing was confirmed, and the `multilingual` analytics profile stays as it
  is.
- **A small weight adds little.** Up to λ 0.035, a fifth of the edge weight, the best held-out cohesion at any
  resolutions rises above the best weight-0 map by at most 0.010 on Qwen3's graphs and 0.022 on Gemini's (median over
  three seeds, rules ignored). On Qwen3, 0.02 is reached only from λ 0.06–0.1, which is 30–43 % of the weight.
- **Much of what a higher `resolution_l2` gives, it gives without entities.** On Qwen3's CAL graph at seed 42, weight 0
  at resolutions 2 and 0.5 holds every rule and raises the score from 0.307 to 0.328. That map is the bar the gains are
  measured from. Over three seeds the same point breaks the level ratio floor, because level 2 comes too close to
  level 1. #260's 0.25 respects that floor.
- **The screen's best does not repeat** (diagnostic). At λ 0.06 with resolutions 2 and 0.7, the Qwen3 CAL gains are
  0.013, −0.002 and 0.014 at seeds 42, 7 and 1234. The point fails cohesion at seed 7 and the level ratio at
  seed 1234.
- **Gemini's VAL graph loses a level-2 community at any weight.** At seeds 7 and 1234, every weighted point from
  λ 0.008 (5 % of the weight) up has fewer level-2 communities than the base: 1–3 against 4, and 1–4 against 5.
- **Post-hoc, a large weight passes on Qwen3 alone, with the resolutions moved as the plan predicted.** Every one of
  the 105 weighted points was run through the three-seed confirmation:
  - none passes on all four arms, and none on Gemini's VAL;
  - two pass on both Qwen3 arms: λ 0.15 at resolutions 1.5 and 0.5, and λ 0.25 at 1.5 and 0.7 (52–65 % of the
    weight).

  The second point is where the plan's formula undoes the shift for a 65 % share (`resolution_l1` ≈ 1.35,
  `resolution_l2` ≈ 0.74). Its cross-chunk cohesion rises almost as much as its cohesion, so the gain is not merely
  from concepts that share chunks. It decides nothing:
  - it is not a small weight;
  - the profile is shared by both models, and it fails on both Gemini arms;
  - the screen needs the next larger weight to hold, and the grid has none above 0.25.
- **The 36-topic set is not loaded.** With no pick there is nothing to confirm at scale.

## Data and controls

- **Graphs (E0).** The four product arms of #260 (Qwen3 and Gemini on CAL, 8 topics, 6,883 chunks, and on VAL, 4
  topics, 2,578 chunks) were regrown from the saved vectors at seeds 42, 7 and 1234, and every seed's graph was kept.
  Each seed-42 graph reproduced #260's numbers (`control_passed` for all four):

  | Arm | Concepts | Related pairs | Memberships | L1 / L2 | AMI topic, L1 | AMI language, L1 |
  |---|---:|---:|---:|---|---:|---:|
  | `e-qwen3-cal` | 245 | 2,333 | 15,924 | 10 / 3 | 0.733 | 0.014 |
  | `e-gemini-cal` | 328 | 2,846 | 15,671 | 13 / 6 | 0.788 | 0.014 |
  | `e-qwen3-val` | 186 | 1,596 | 6,740 | 8 / 3 | 0.661 | 0.018 |
  | `e-gemini-val` | 174 | 1,471 | 6,506 | 8 / 3 | 0.691 | 0.021 |

- **Grids (E1).** 120 points on each of the 12 graphs. Each grid's base point (weight 0 at resolutions 2 and 0.25)
  equals its arm's own panel at that seed on every marker shown, held-out cohesion included.
- **Positive control.** λ 0.25 at today's resolutions merges level 2 to one or two communities on all six CAL graphs
  (base 3–7). There, level 2's topic agreement falls to 0–0.35, against 0.47–0.66 for the base. It fails rule 4, as in
  #260.
- **The entity share** is nearly the same on every graph:

  | λ | 0.008 | 0.016 | 0.035 | 0.06 | 0.1 | 0.15 | 0.25 |
  |---|---:|---:|---:|---:|---:|---:|---:|
  | entity share | 5–6 % | 9–11 % | 18–21 % | 28–31 % | 39–43 % | 49–53 % | 62–65 % |

## The base and the bar

The bar is the highest score among a graph's weight-0 maps that hold against the base. A gain is counted above it.
The score is the mean of the two levels' held-out entity cohesion.

| Graph | Seed | Base L1 / L2 | Base AMI topic, L1 / L2 | Base score | Bar at resolutions | Bar L1 / L2 | Bar score |
|---|---:|---|---|---:|---|---|---:|
| Qwen3, CAL | 42 | 10 / 3 | 0.733 / 0.489 | 0.307 | 2 / 0.5 | 10 / 6 | 0.328 |
| Qwen3, CAL | 7 | 9 / 3 | 0.733 / 0.473 | 0.342 | 2 / 0.7 | 9 / 6 | 0.361 |
| Qwen3, CAL | 1234 | 8 / 4 | 0.757 / 0.613 | 0.350 | the base | 8 / 4 | 0.350 |
| Gemini, CAL | 42 | 13 / 6 | 0.788 / 0.661 | 0.366 | 1.5 / 0.5 | 12 / 8 | 0.388 |
| Gemini, CAL | 7 | 13 / 7 | 0.769 / 0.611 | 0.336 | 2 / 0.35 | 13 / 8 | 0.355 |
| Gemini, CAL | 1234 | 10 / 4 | 0.769 / 0.572 | 0.367 | 2 / 0.5 | 10 / 6 | 0.372 |
| Qwen3, VAL | 42 | 8 / 3 | 0.661 / 0.765 | 0.384 | the base's map | 8 / 3 | 0.384 |
| Qwen3, VAL | 7 | 7 / 3 | 0.720 / 0.767 | 0.404 | 1.5 / 0.15 | 6 / 3 | 0.417 |
| Qwen3, VAL | 1234 | 8 / 3 | 0.689 / 0.749 | 0.394 | 1.5 / 0.15 | 7 / 3 | 0.408 |
| Gemini, VAL | 42 | 8 / 3 | 0.691 / 0.693 | 0.415 | the base's map | 8 / 3 | 0.415 |
| Gemini, VAL | 7 | 9 / 4 | 0.739 / 0.724 | 0.422 | 1.5 / 0.15 | 9 / 4 | 0.422 |
| Gemini, VAL | 1234 | 9 / 5 | 0.709 / 0.711 | 0.390 | 1.5 / 0.15 | 8 / 5 | 0.411 |

Gemini's VAL base fails the ten largest concepts' floor at seeds 42 and 1234 (0.351 and 0.363, floor 0.35), as in
#260. Rule 1 ignores that part.

## The screen (CAL, seed 42)

10 of the 105 weighted points hold on both graphs. Six of them have a next larger weight that holds too:

| λ | Resolutions | Qwen3 gain | Qwen3 L1 / L2 (base 10 / 3) | Qwen3 AMI topic, L2 (base 0.489) | Qwen3 cross-chunk vs the bar | Gemini gain | Gemini L1 / L2 (base 13 / 6) |
|---:|---|---:|---|---:|---:|---:|---|
| 0.008 | 2 / 0.35 | −0.002 | 10 / 4 | 0.549 | +0.003 | −0.011 | 12 / 6 |
| 0.008 | 2 / 0.5 | +0.002 | 10 / 6 | 0.637 | +0.005 | −0.002 | 12 / 7 |
| 0.016 | 2 / 0.5 | +0.001 | 10 / 6 | 0.637 | +0.005 | −0.001 | 12 / 7 |
| 0.035 | 2 / 0.5 | +0.009 | 10 / 5 | 0.594 | +0.015 | +0.010 | 13 / 7 |
| 0.06 | 2 / 0.7 | **+0.013** | 12 / 6 | 0.639 | +0.009 | +0.011 | 13 / 7 |
| 0.1 | 2 / 0.7 | +0.010 | 13 / 6 | 0.640 | +0.013 | +0.014 | 12 / 6 |

No gain reaches 0.02, so the verdict is *keep 0*. The verdict file lists the five judged arms as open and sets
`adopt` to false, because without a pick none of them is confirmed.

On Qwen3's graph alone, points at `resolution_l1` 1.5 with λ 0.035–0.25 hold and gain 0.021–0.032. Each of them fails
on Gemini's graph. There, topic agreement falls by more than 0.02 at one of the levels, and at most of these points
level 2 also loses communities.

## What the weight buys (diagnostic, rules ignored)

The best score at each weight over all 15 resolution pairs, less the bar, as the median over three seeds:

| Graph | 0 | 0.008 | 0.016 | 0.035 | 0.06 | 0.1 | 0.15 | 0.25 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Qwen3, CAL | +0.003 | +0.007 | +0.008 | +0.010 | +0.019 | +0.027 | +0.030 | +0.032 |
| Gemini, CAL | +0.006 | +0.007 | +0.009 | +0.015 | +0.018 | +0.023 | +0.027 | +0.033 |
| Qwen3, VAL | +0.000 | +0.004 | +0.003 | +0.010 | +0.024 | +0.033 | +0.040 | +0.040 |
| Gemini, VAL | +0.004 | +0.011 | +0.016 | +0.022 | +0.020 | +0.018 | +0.027 | +0.029 |

Held-out cohesion does respond to the weight, so the measure is not flat, but it responds slowly. The weight-0
column is above 0 where a weight-0 map that fails the rules scores higher than the bar.

## Post-hoc: every weighted point through the confirmation

The three-seed confirmation (`verdict.confirm`) was run on all 105 weighted points for each judged arm:

| Arm | Points that pass |
|---|---:|
| Qwen3, CAL | 3 |
| Qwen3, VAL | 11 |
| Gemini, CAL | 7 |
| Gemini, VAL | 0 |
| both Qwen3 arms | 2 |
| all four | 0 |

λ 0.25 at resolutions 1.5 and 0.7, one of the two that pass on both Qwen3 arms:

| Arm | Gains at seeds 42, 7, 1234 | L1 / L2 | Base L1 / L2 | Result |
|---|---|---|---|---|
| Qwen3, CAL | 0.032, 0.014, 0.036 | 9 / 5, 8 / 4, 8 / 5 | 10 / 3, 9 / 3, 8 / 4 | passes |
| Qwen3, VAL | 0.040, 0.008, 0.058 | 7 / 3, 6 / 3, 5 / 3 | 8 / 3, 7 / 3, 8 / 3 | passes |
| Gemini, CAL | 0.025, 0.040, 0.033 | 10 / 5 at each seed | 13 / 6, 13 / 7, 10 / 4 | fails: level 1's topic agreement falls by 0.023–0.029, level 2's median count is 5 against 6 |
| Gemini, VAL | 0.038, 0.028, 0.028 | 7 / 3, 6 / 3, 7 / 3 | 8 / 3, 9 / 4, 9 / 5 | fails level 2 |

On Qwen3 its cross-chunk cohesion rises by 0.024–0.048 over the base's on CAL, against 0.032–0.052 for its cohesion.
At a seed, level 1 loses up to three communities.

## Against the expectations recorded before the run

- **The positive control** merged level 2 on both CAL graphs, as expected.
- **The entity share** was 5–6 % at λ 0.008 and 9–11 % at 0.016, as expected.
- **Keep 0** was the result, as expected. The other expected outcome, 0.008–0.016 with a higher `resolution_l2`, held
  on both graphs but gained −0.002 to +0.002.
- **Cross-chunk cohesion** was expected to rise less than cohesion. Measured against the bar, it did on Gemini, at the
  three candidates with a positive gain. On Qwen3 it rose more at five of the six.
- **Gemini's VAL base** failed the top-ten floor at two seeds, as expected.

## What follows

- **No change.** The `multilingual` analytics profile is unchanged, there is no adoption PR, and the 36-topic set is
  not loaded for this question.
- **The grid already covered** the entity term's share from 5 % to 65 % of the edge weight. A share-normalised term
  would only rescale it, so it is not proposed.
- **One route stays open, post-hoc and not proposed:** an analytics profile for Qwen3 alone, with a dominant entity
  term and `resolution_l1` below 2. The model stack already binds the growth profile per embedder and the analytics
  profile for all of them (`analytics=multilingual`). Taking that route needs the owner's word, then three things:
  - a new pre-registration whose grid reaches past λ 0.25, so that the next weight exists;
  - its confirmation on the 36-topic set;
  - a product change that binds an analytics profile per embedder.
