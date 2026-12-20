# S2 Lifelong adaptive centring — implementation plan

## Context

S1 left centring where it was: a growth run centres every batch on its profile's script means, fitted once on eight
topics of one source. On other topics of the same source those means leave a common vector of 0.19–0.21, and the run
grows about a third fewer concepts (PL-130). S1.4a tried a mean learned over a script's first `N` rows and then
frozen; at three growth seeds, with the grain off in the deciding rules, it ended `leave`, inconclusive rather than
harmful ([report](../reports/scale-mechanisms-centring.md)).

The owner's brief of 2026-12-19 changes the requirement. The platform keeps one background graph that documents
enter continuously, in any order, with the subject and the genre changing over time. A mean frozen on the first
rows swaps the fitted set's bias for the first month's. The brief asks for centring that follows the run's
**current** chunks for the whole life of the corpus: sufficient statistics with retirements subtracted, a prior
that fades hyperbolically, a deadband so the frame moves rarely, and centroids re-projected from an anchor in the
raw space so that repeated moves do not add up.

**Outcome:** a growth profile with two new optional keys centres on the corpus's own running means. Without the
keys every profile and every existing corpus behaves as today, bit for bit. The two values are fixed by a harness
run on a hold-out and on a new multi-genre stream, then confirmed live. The milestone adds no roadmap stage.

The plan was approved after three reviews by the owner, each read against the code. Issues: epic #313, milestone
«S2 Lifelong adaptive centring»; issue #299 (S1.4b) is replaced by S2.2.

## What the specification states as measured

| Item | Measured |
|---|---|
| The profile's means | 273 concepts on `dev` against 419 under the corpus's own means (#282). 473 against 621 on `l36` is the profile's against S1.4a's `online-6000-scaled` with the grain on, not against the corpus's own means |
| The prior's weight | `N0/(N0 + n)`: at `N0` 3,000 it weighs 85.7 % at 500 rows, 9.1 % at 30,000 and 1.0 % at 300,000. On the stream `mg` a script ends at 12,000 rows, where the prior still weighs 11 % at `N0` 1,500 and 20 % at 3,000: the gain the stream can show is partial. The frame follows the mean of all current rows, not the newest genre's |
| Untouched concepts | a weight or an activation of a concept the batch did not touch is not recomputed on a move (the growth job reads the touched concepts' chunks only); a passport's medoids likewise. Recorded as limits, read in the harness |
| Stepwise shifts | S1.4a read 36.9° for two forms with different shift sizes and `N` on `l36-cyr`, against today's 34.9°. The difference is not shown to be accumulation: rule 4 compares a centroid with its members' mean, which also moves with memberships made under earlier means |

## Design decisions fixed before coding

| The brief | In the plan | Why |
|---|---|---|
| S2.A describes the model in 04 and updates PL-130 | S2.A holds this plan, a row PL-131 [Proposed, pending S2.1] and pointers. 04, 05, 06 and 10 §8 change in S2.2, with the behaviour | the rule of S1's review; `tests/test_database.py` holds the API views to 10 §8 |
| `p_us`: the share of a concept's active chunks | the share of the concept's **pulls**, weighted as the engine weights them (the owner's choice). A retirement changes neither the shares nor the anchor | a pull weighs `max(0.01, 0.05/√(n+1))` (`ConceptStore.update_concept_centroid`), so from 24 memberships a centroid is a moving average of its last few hundred pulls, not of its members; 04 §7.4: centroids are not moved back |
| `concepts.raw_anchor`, a vector | `anchor_scale`, one float8 a concept (approved by the owner): the anchor is `k_u·c_u + Σ p_us·active_s`, and a move keeps it exactly by carrying `k_u` | about 4 KB a concept saved (1.2 GB at 300,000), and its load and write on every pull. Cost: a float4 rounding of the centroid a move (under 1e-6 after 20 moves) instead of one in all |
| Stepwise shifts add up | the anchor stays, for path independence; the harness reads the two errors apart | see «What the specification states as measured» |
| 100 small moves equal one direct move | true between two touches of a concept. A touch re-anchors from the centroid, which carries the error of earlier moves; the pulls then replace it at 1 % a pull | the same update rule |
| Force a `RELATED_TO` update on a move | nothing to build | the growth job recomputes every pair on every batch, one of retirements only included |
| `r_s` stored beside the active means | derived from the statistics each batch | one decision in one place |
| Chunks without letters split `1/\|S\|` between scripts | in the shares only. The statistics count rows of the prior's scripts; such a row is centred on the average of the active means | `ig_common.centring.centred` |
| 7–9 growth seeds; `N0` in {2,000, 4,000} | a cascade (the owner's): three seeds to pick a form, five for the finalist; `N0` in {1,500, 3,000}. The tolerance is the null of the rule's own statistic («Tolerance») | S1.4a's tolerance, the seed range, grows with more seeds |
| Regrow starts at the exact target | so it does: the target over every current chunk, held through the replay. The harness's `own` arm is its limit without a prior; an arm `regrown` reads the product's own case | 04 §7.7; the replay's predicate in `ig_graph.latent` |
| Anchor against stepwise after 15–20 moves | a pair of arms at the `eps` that gives 20 moves on `mg`, at one seed, beside the candidates | the grid's own forms move 7–17 times |

## The mechanism

A run under a profile with the keys keeps, per script `s` of the profile's `script_means` (the prior), the scripts
in sorted order:

```
n_s, S_s        its rows of the script: their count and the sum of their stored vectors (float64)
active_s        the mean every row is centred on now;   shifts: how many times the means moved
```

and per concept `u`: `p_u`, its shares over the scripts (float4, summing to 1), and `k_u`, its anchor's scale.

Every batch, one of retirements only included:

```
1. count    add the batch's added rows, subtract its retired rows
2. target_s = (N0 · prior_s + S_s) / (N0 + n_s)
3. move     never in a regrow's replay job. If max_s |target_s - active_s| >= eps, every concept:
              v = k_u · c_u + sum_s p_us · (active_s - target_s);   k_u <- max(|v|, tiny)
              c_u <- v / |v|, or stays where |v| < tiny
            then active <- target (every script), shifts += 1
4. grow     the batch's rows centred on active, then the engine, as today; no rows, no engine call
5. touch    every concept the batch pulled or minted:  p_u (below);  k_u <- sum_s p_us · r_s
              r_s = sqrt(max(tiny, 1 - 2<target_s, active_s> + |active_s|²))
```

- **Radius.** `r_s` is the root mean square distance from `active_s` of the script's rows and of the prior's `N0`
  rows together, each prior row at unit length around `prior_s`. Stored vectors are unit length (02 §3.2), so the
  rows' mean squared length is 1 and the rule keeps no sum of squares. A script without rows reads
  `sqrt(1 - 2<prior_s, active_s> + |active_s|²)`, which is `sqrt(1 - |prior_s|²)` while its mean has not moved;
  nothing divides by `n_s`. It is `r` without the members' resultant length: in S1.4a `scaled` passed where
  `resultant` failed.
- **Anchor.** `a_u = k_u · c_u + Σ_s p_us · active_s` is the centroid taken back to the raw space, to first order.
  Step 3 is `c_u <- unit(a_u - Σ p_us · target_s)` and leaves `a_u` as it was, so between two touches a
  re-projection does not depend on how many moves there were.
- **Shares.**
  - *A pulled concept.* Each pull by a row of script `s`, in the engine's order: `p <- (1-a)·p + a·e_s`,
    `a = max(0.01, centroid_alpha/√(n_u+1))`; a row of no script of the prior pulls `1/|S|` each. Then the trust
    region: the engine puts a centroid that stepped too far at `before + t·(after - before)`,
    `t = max_centroid_step/|after - before|` (`clamp_steps`), so the shares become `before + t·(p - before)`. The
    engine reports only how many concepts it cut, so the rule learns `t` by running the batch's pulls through the
    engine's own `update_concept_centroid` on a copy of the batch's starting centroids. `engine.py` is not touched.
    The live profile's step is 0.111 and a concept of 24 memberships moves about 0.01 a pull, so a concept pulled
    some dozen times in a batch is cut: this is not a rare case.
  - *A minted concept.* `p_u = Σ_i w_iu · e_s(i) / Σ_i w_iu` over its minting batch's activations, `w` the
    engine's weights; its rows count evenly when the weights sum to zero (a rerouted row's weight is
    `max(cos, 0)`).
- **A retirement** leaves `p_u` and `k_u` as they are and lowers the member count, as today. A batch of
  retirements only still counts, and moves when the drift asks; the relations are recomputed after it, as today.
- **Limits** (04 and PL-131 record them):
  - memberships made before a move stay;
  - weights, activations and medoids of untouched concepts are in the frame of their last touch;
  - a script without a prior never gets a mean of its own;
  - the shares are a linear average of the pulls: the engine brings a centroid back to unit length after every
    pull, which weighs earlier pulls up to `1/L` more (`L`, the resultant length S1.4a's `resultant` used);
  - a move rewrites every centroid of the run in the batch's transaction, about 4 KB a concept. Moves thin out as
    `1/n`; Stage 5's scale modes bound the write.

## Work packages

Branches `s2/<id>-<slug>`, issues in Ukrainian, PRs in English, one linear chain into `develop`.

| # | Id | Task | Type | Issue |
|---|---|---|---|---|
| 1 | S2.A | The decision as a traceability row; this plan with every rule below as the pre-registration | docs | #314 |
| 2 | S2.1 | The rule in the harness, the multi-genre stream, the grid, the verdict | tools + measurement | #315 |
| 3 | S2.2 | The rule in `ig_common`, the growth job, the readers; migration | code | #316 |
| 4 | S2.3 | The live gate in waves with a retirement; the keys in the default profile; the report | measurement | #317 |

S2.1's PR opens as a draft with the harness and the design file; its growths run in the background; its results
and verdict are one more commit. S2.2 is written while they run and is pushed only on `build`, or on the owner's
word after `review`.

## S2.A Decision (docs only)

- This plan.
- `docs/ssd/traceability-matrix.md`: PL-131 [Proposed, pending S2.1]: the owner's decision, S1.4a's evidence and
  the limits above. PL-130 points at it.
- 04's open decisions G-8 and G-4 point at the row. No normative text, table or contract changes here.
- `12-implementation-roadmap.md` §2 and `AGENTS.md` name the milestone and this plan.

## S2.1 The harness

**Code.** The rule is written once, as two calls around the engine's batch; `topology.py` is not touched.

- `tools/topology/online.py`: the rule. `before`: count, target, move. `after`: shares and scales. Numpy only.
  S1.4a's `Seen`, `Walk` and `walk` stay as they are.
- `tools/topology/adaptive.py` (new):
  - the streams: orders, waves, the retirement's draw, the fork;
  - this milestone's growth loop: the engine's batch between the rule's two calls, a retirement as a batch of its
    own, applied as the growth job applies it, and a copy of the state where a stream forks. A seed's last state
    (the statistics, the means, `shifts`, the shares and scales) is saved beside its graph, for S2.3;
  - the current rows' view of a graph for `topology.panel`, so retired rows leave the panels; each point keeps the
    panel of every detection beside their median;
  - Stage 0's print, the tolerance, the rules and the verdict, reusing `verdict`'s bounds, absolute floors and
    grouping.
- `tools/topology/corpus.py`: a spec may give an edition's rows a topic (`rows`, at the spec's level or a topic's),
  counted as the `multilingual` chunking profile splits the texts; the edition then takes articles until its rows
  reach the count, and `linked` may be 0. One spec a genre then holds 1:1 by script with uneven languages.
- `tools/topology/design-adaptive.json`: the arms and every rule number, committed before any arm is grown.
- The report: `docs/reports/adaptive-centring-harness.md`, aggregates and topic and genre codes only.

**The stream `mg`.** Three genres, by code `g1`, `g2` and `g3`, in Ukrainian, Russian and English, built by
`corpus.py` from public MediaWiki projects of three genres, one spec a genre. The specs live outside the repository
and name topics by code.

- **The load:** a scratch Compose project with only the database, the coordinator, the gateway (the Qwen3
  embeddings on the owner's server, no paid call), the proxy and ingestion. No extraction, graph or passport runs:
  the harness needs texts, vectors and batch bounds, which `topology.py export` reads. A genre's directory is one
  load, so a wave ends on a batch bound, and the export keeps the stack's own batches; `mg` in waves is grown on
  those batches, as the live stack will grow them.
- **Balance:** 1:1 by script. A genre holds 4,000 Latin rows (English) and 4,000 Cyrillic (Ukrainian and Russian,
  as even as the projects allow: one language's projects are small in two genres). About 24,000 rows.
- **Topics:** eight a genre, 24 in all, each with rows in both scripts and with its genre's mix of languages.
- **Length:** a spec's own `min_length`: 3,000 characters as before, 1,000 for `g3`, whose texts are short.
- **The retirement:** after wave 2, half the documents of each topic of the first genre, drawn by seed within the
  topic and the language. Every topic stays active, so `AMI_t` is read over the same topics.

**Sets and orders.** The harness's orders: `interleaved`; `blocked`, language by language; `topics`, topic by
topic.

| Set | Rows | Orders | Role |
|---|---:|---|---|
| `cal` | 6,883 | blocked | stage A; harm. `profile` is its own oracle here: its means were fitted on `cal` |
| `w24h` | 13,743 | interleaved, topics | stage A; hold-out; harm |
| `mg` | about 24,000 | waves, forked after wave 2: wave 3; the retirement, then wave 3 | main evidence (wave 3); rule 6 (the retirement's tail) |
| `mg`, foreign prior | the same rows | waves with the retirement; the prior fitted on `g1`'s rows, and `profile` centred on it, static: the product as it would ship with means fitted on the first genre | main evidence; rule 6; stress |
| `l36-cyr` | 13,121 | interleaved | one script thin; the finalist only |

**Arms.** `adaptive` at `N0` in {1,500, 3,000} by `eps` in {0.015, 0.025}. Five detection seeds a point, as the
earlier designs have them. Controls:

- `profile`: the static means, the floor: the product profile's, and under the foreign prior that prior's. Its S1
  graphs are reused where saved (`cal` blocked, `w24h`
  interleaved, `l36-cyr`); one seed regrown through the new loop must equal the saved graph bit for bit;
- `own`: the current rows' own means, grown in one space, at `mg`'s two final states (wave 3; the retirement,
  then wave 3). It does not depend on the prior, so both `mg` streams share it. The ceiling;
- at one seed (42), read-outs and not candidates:
  - `regrown`, for the finalist at `mg`'s last wave: the target over the current rows, held. It is the product's
    regrow, and beside `adaptive` it reads what the memberships made under earlier means cost (04 G-4);
  - the path pair, `adaptive` and `step` (the same rule with `k_u` taken anew from the radii at every move, which
    is S1.4a's `scaled`), at `N0` 1,500 and the largest `eps` of 0.015, 0.01, 0.005 at which Stage 0 counts 20
    moves on `mg` in waves, else 0.002 (Stage 0 demands rule 4a's moves there).

**Stage 0, no growth.** The means depend on the rows and the retirements alone, so for every set, order and form
it prints: rows by script, language and wave, the genre means' distances by script, the prior's weight, the
current rows' residual under the active means after each wave, the moves in each wave and the largest. Before any
arm is grown:

- on `mg` in waves every form of the grid moves six times at least, and once at least in every wave;
- a walk at `eps` 0.002 moves 20 times at least after the first wave (rule 4a's), or at every batch after it where
  fewer batches follow (amended on 2026-12-20 in S2.1, after Stage 0's first run had moved at every one of them and
  before any arm on `mg` was grown: a move is a batch's at most, and `mg`'s own batches give 17 after the first wave
  to wave 3 and 18 to the retirement's tail; put to the owner with the verdict);
- every script holds 4,000 rows in every genre, within a tenth;
- over the current rows at every wave, and after the retirement, `AMI(topic, language)` and `AMI(topic, script)`
  are under 0.05, so an uneven share of two languages cannot pass for a topic.

A stream short of one is rebuilt (another project for the genre); short twice is a stop for the owner with the
printed distances.

**Tolerance.** A rule reads the median of the seed-by-seed differences between a form and `profile` on the same
set, order and wave. Its tolerance is the null of that statistic: over every pairing of `profile`'s own seeds
with one another that pairs no seed with itself (44 pairings at five seeds, 2 at three), the 0.95 quantile of the
median difference's absolute value, interpolated linearly between the ordered values (numpy's default); at least
the floor of S1.4a's design (0.02 for a topic agreement, 0.05 for the largest share, 0.01 for rule 4b, 0.02 for
rule 5's purity and balance). Enumerated, so no draw is random. At three seeds it is coarse and the floor carries
it. Unpaired differences overstate a paired one where a seed carries over: that is careful for rule 7, whose gain
must be larger, and lenient for rules 2, 3, 4b and 5, which let a form lose as much before it misses. The
construction is the owner's (the third review).

**Rules,** each against `profile` on the same set, order and growth seed, under the product's analytics profile
(`max_share_l2` 0.5 and the grain on).

1. **ready** (the parts of `verdict.ready`, one-sided in the concept guard, read seed by seed): in every part of
   readiness that `profile` passes at most of its seeds, the form passes at every seed but one at most, so with an
   odd number of seeds its median passes too. This reading replaces `scale.ready`'s, which asks every seed.
   - A primary marker holds within the loosest of three: `profile`'s one-sided bound; `own`'s on the same stream
     and wave, where an `own` arm is grown; a healthy level, `single_member_share` 0.15, `isolated_share` 0.15,
     `top10_share` 0.35. So a form is not charged for concepts that a wrong prior had merged (in S1.4a the guard's
     bound of 0.091, made from today's 0.052, 0.046 and 0.013, failed a graph at 0.109, 0.087 and 0.125).
     Readiness's absolute floors stay as they are.
   - On `mg` level 2's range is `[⌈T/4⌉, 2T]`, `T` the topics with current rows at the wave; the other sets keep
     their recorded ranges.
2. topic agreement at both levels not below;
3. the largest level-2 share not above;
4. **the re-projection:**
   - (a) without growth: the first wave's concepts, with their shares and scales, carried through the rest of the
     stream's means at `eps` 0.002 with no pull equal their direct projection under the final means, within 1e-6
     a move;
   - (b) the median cosine between a centroid and its members' mean under the final means is not below
     `profile`'s beyond the tolerance;
5. **one script thin** (`l36-cyr`): level-2 language purity not above, topic less language agreement not below;
6. **retirement:** after it the statistics equal a recount over the current rows (1e-9, relative), and rules 1–3
   hold at the wave after;
7. **gain,** on the two main streams at the last wave, level by level (1 and 2). `gain` is the form's median
   difference of the level's topic agreement, `ceiling` is `own`'s.
   - A level **judges** where `ceiling` is 1.5 tolerances at least.
   - On a judging level the form gains when `gain` is one tolerance at least, or half of `ceiling` at least with
     the difference above zero at every seed but one at most.
   - The form gains on the stream when it gains on a judging level; rule 2 holds the other level. As in S1.4a,
     it also gains when the topic agreement holds within the tolerance and the largest level-2 share is lower
     beyond its own.
   - A stream on which no level judges shows neither a gain nor a miss.

**The core:** what no verdict trades. Wherever a form is grown: readiness's absolute floors and its grouping (by
topic and not by language at both levels, level 2's topic floor and range), in every part `profile` passes, read
as rule 1 reads them; rule 4a; rule 6's recount. On `cal`, where `profile` is its own oracle, a break of the core
is a cell for the owner and not an exit: no failure on `cal` ends the work without the owner (epic #313).

**Controls,** before any rule is read: the exports' hashes; a saved `profile` graph regrown through the new loop; a
repeat; a fork's two tails share every batch up to wave 2; the tracking bound
`|own_s − active_s| <= N0/(N0+n_s) · |own_s − prior_s| + eps` after every wave.

**The cascade.** Every choice below is fixed here, before any arm is grown.

- **Stage A,** three seeds (42, 7, 1234): the four forms on `cal` blocked and on `w24h` in its two orders. A form
  that breaks the core on `w24h` is out. A miss of rules 1–3, or of the core on `cal`, is a cell for the verdict,
  and on `cal` it is a miss against an oracle. **At most two** forms go on:
  - the first: the fewest missed cells; ties to the larger `eps`, then the larger `N0` (the careful end);
  - the second, among the rest: the fewest missed cells; ties to the smaller `N0`, then the smaller `eps` (the
    adaptive end). So four forms that stage A cannot tell apart send the grid's two ends to `mg`.
  - No form holds the core on `w24h`: `leave`.
- **Stage B1,** the same three seeds: those forms and `profile` on `mg` (the fork) and under the foreign prior,
  and `own` at its two states. A form that breaks the core on either `mg` stream is out; none left: `leave`. The
  **finalist:**
  - the fewest missed cells over stages A and B1;
  - then the larger share of the ceiling recovered on its weakest main stream. On a main stream the share is
    `gain / ceiling` at the judging level where it is larger (a level judges only where `ceiling` is 1.5
    tolerances at least, so the share is defined); a stream where no level judges is left out, and the weakest
    stream is the one with the smaller share. Two forms whose shares differ by at most the tolerance over the
    ceiling, both of the stream and level the smaller share was read on, are tied, as are two forms without a
    judging stream;
  - ties to the larger `eps`, then the larger `N0`.
- **Stage B2:** two new seeds (0, 1) for the finalist, `profile` and `own` on both main streams; the finalist on
  `l36-cyr` at the three seeds; `regrown` and the path pair at seed 42.

**Verdict,** on the finalist: over five seeds on the main streams, over three elsewhere. A cell is a rule on a
set, order and wave.

- **`build`:** it holds rules 1–6 in every cell and gains by rule 7 on every main stream that judges, one at
  least. S2.2 is built with its pair.
- **`review`,** a stop for the owner with the table of trade-offs: it holds the core outside `cal`, and either
  - gains on a main stream but misses elsewhere: a part of rule 1 (the core on `cal` included), rules 2, 3, 4b or
    5, rules 1–3 after the retirement, or rule 7 on the other stream; or
  - no level of either main stream judges, so the streams cannot show a gain.

  The table gives each missed cell against its tolerance, the ceilings, `regrown` beside the form and the other
  form's three-seed readings.
- **`leave`:** it breaks the core outside `cal`, or a main stream judges and it gains on none. PL-131 records it
  with the numbers.

The three are exclusive and cover every case: without the core outside `cal`, `leave`; with it, `build` when
every cell holds and some main stream judges and every judging one gains, `leave` when a stream judges and none
gains, else `review`.

The report also gives the finalist's rule 7 on the two new seeds alone: the pick was made on the other three.

**Cost,** at S1.4a's rate of about 0.02 core-hours a thousand rows a seed, one process a seed and one BLAS thread
each; the first `mg` seed's wall time corrects it before the rest start.

| Stage | Grown | Core-hours |
|---|---|---:|
| 0 | nothing | under 0.1 |
| A | 4 forms × 3 seeds on `cal` blocked and `w24h` in two orders; `profile` on `w24h` in `topics` order; one control seed | about 9.5 |
| B1 | 2 forms and `profile` × 3 seeds on `mg` (fork) and under the foreign prior; `own` at two states | about 13 |
| B2 | 2 more seeds for the finalist, `profile` and `own` on both streams; the finalist on `l36-cyr`; three read-outs at one seed | about 8.5 |
| S2.3 | one replay at most | about 0.5 |
| | | **about 32** |

## S2.2 The product

Built with the pair S2.1 decided. Nothing touches `engine.py`.

- **Profile keys** `prior_strength_rows` and `centring_shift_threshold`, both or neither, with `script_means`.
  Without them a run centres on the profile's means as today.
- **`libs/ig_common/src/ig_common/centring.py`:** the rule moved from `online.py` (the frame, the move, the shares
  and scales), which the harness then imports. The trust region's cut imports the engine, so it moves to
  `ig_graph.adaptive`.
- **Migration** `0038_graph_adaptive_centring.sql`:
  - `graph.growth_runs`: `script_stats jsonb` (per script `n` and `S`; the batch's drift and prior weight),
    `script_means jsonb` (the active means; null: the profile's) and `shifts integer`;
  - `graph.concepts`: `anchor_scale double precision` and `script_shares real[]`, null on other runs. The array's
    order is `sorted(script_means)` of the run's profile, defined once in `centring.py` and stated in 04;
  - view `graph_api.growth_runs_v1 (corpus_id, growth_run, growth_profile, applied_batch_seq, shifts,
    script_means, centring)` over the active run, as the concept views are; 10 §8 names `description` and
    `analytics` as its consumers.
- **`ig_graph.store`:** a concept's scale and shares are read and saved beside its centroid. A new write stores the
  centroid and the scale of every **unstamped** concept after a move, in pages, without touching
  `updated_batch_seq`, so passports refresh only what the batch touched.
- **`ig_graph.latent`:**
  - steps 1–5 around `engine.run_batch`. The move happens before it, so the trust region reads the moved
    centroids. A retired row is subtracted with its stored vector, which ingestion never deletes. A batch without
    added rows runs steps 1–3 and skips the engine, as today;
  - step 10, one transaction, in this order: `ADVANCE`, which also writes the statistics, the means and `shifts`
    behind its `(applied_batch_seq, state_version)` check; the unstamped concepts, when the batch moved;
    `store.save`; `WRITES`. The batch's drift and moves go into `growth_log.statistics`.
- **Regrow.** The first replay job of a run under a profile with the keys reads every current chunk (the replay's
  own predicate, over every batch up to the active marker, which no normal job moves while the campaign is open,
  04 §7.7) before it creates the run: in pages by key, outside any transaction, keeping only `n` and `S`, with
  `task.check()` between pages; the worker's heartbeat keeps the lease from its own thread. The run is created
  with that target as its means. Every replay job counts its rows and skips step 3. After the switch the deadband
  runs as on any run, and finds no drift from the replay.
- **`ig_description`.** One statement returns the centroids it reads with the run's `shifts` and, on its first
  row, its means (the run's, else its profile's), joined to `growth_runs_v1` **on the basis epoch's
  `growth_run`**, which the job reads from `graph_api.epochs_v1`. One snapshot, so one frame under any
  interleaving. After a regrow's switch the join finds no row, and the node is left to the job of the switch's
  epoch: a reader gets its epoch's frame or nothing (the concept views show the active run only, so the old run's
  centroids could not be read with its means). `concepts.refreshed` and `communities.levelled` both read through
  it, and the job's one read of the profile's means goes.
- **`ig_analytics`:** `export` reads the view for its run's basis epoch's `growth_run` in the same way; `run`
  writes the markers `centring_prior_weight` and `centring_pending_drift`, each the largest over the scripts, and
  `centring_shift_count` (key-value, no migration), and none when the view has no row.
- **Documents, in the same PR:** 04 (§3.1, §3.3 step 3c, §5, §7.2, §7.4, §7.7, G-8), 05 §7.4, 06 (the medoids'
  frame), 10 §8, PL-131 to its final text, `AGENTS.md`'s layout lines.
- **Tests first** (`libs/ig_common/tests/test_centring.py`, `tests/test_grow_latent.py`, `tests/test_regrow.py`,
  `tests/test_description_concepts.py`, `tests/test_analytics_run.py`):
  - the radius is finite for a script without rows, for a letterless row on a corpus of one script, and after
    every row of a script is retired;
  - without a move a re-projection returns the centroid; 25 moves equal one direct move within 1e-6 a move; a
    concept whose `|v|` vanishes keeps its centroid;
  - one pull from a pure state: the engine's result equals the share update, for 0 to 40 memberships (the rate
    and its floor, held to the engine);
  - a batch with an absorbed atom, a lone orphan and a clamped step: the pulls replayed through the engine's
    update and cut by `clamp_steps` give the store's centroids bit for bit, and a clamped concept's shares are
    `before + t·(linear − before)`;
  - a minted concept's shares follow its activation weights; evenly when they sum to zero;
  - a retired row leaves the statistics as if never added, and changes no share and no scale;
  - a batch of retirements only that crosses `eps` moves every centroid, stamps none but the retired rows'
    concepts, calls no engine, and writes the relations as the moved centroids give them;
  - below `eps` nothing is rewritten; at `eps` every centroid is, no `updated_batch_seq` moves, and a concept the
    batch also pulled holds its pulled centroid;
  - a retried batch gives the same state; a stale read is discarded;
  - a regrow reads its frame in pages, never moves it over the replay, and ends with the statistics of the rows
    it grew; a cancelled one leaves the active run's state;
  - a passport refreshed while a move commits reads a centroid and means of one frame; one refreshed after a
    regrow's switch, on the old run's epoch, reads no frame and writes nothing; the markers likewise;
  - a profile without the keys grows a run equal to today's.

## S2.3 The live gate

No arm is grown again: the stack's seed is 42, so its run is S2.1's seed-42 arm, and the gate proves that.

1. A scratch Compose project from the gate's branch, `IG_EMBEDDER=qwen3` on the owner's server, every service up.
   The entity service runs its stub model, by a scratch override kept outside the repository: the profile under
   test weighs entities 0, and the gate reads none. The corpus is created with the growth profile
   `qwen3-multilingual` plus the decided keys, registered through the API. Its body is the one `live.json` will
   take, so its id is the default's.
2. `mg` goes in through `tools/compose/waves.py`, which learns two things: a directory a wave, and a retirement
   step. S2.1's directories, in S2.1's order; after wave 2 it deletes the harness's own draw of the first genre's
   documents (`DELETE` on a document, then a seal, which makes a batch of retirements only) and waits for the
   served run as after a load. `adaptive.py` reads each row's retiring batch beside the export.
3. **Control,** on the live export against S2.1's:
   - the rows, the batch bounds and the vectors' hashes are equal: the stack must equal S2.1's saved seed-42
     graph and state at every wave and after the retirement: concepts, both levels, the largest share, both
     factors, read at the analytics profile's own detection seed (42) and not at the median of five, and bit for
     bit the statistics, the active means and the number of moves. Nothing is grown;
   - a seal cut a batch elsewhere (a seal takes the versions ready at that moment), or the server's vectors differ
     in their last bits: the live export is replayed once through the harness. The replay must equal the stack in
     the same way, and its readings at the last wave must lie within the tolerance of the finalist's seed range
     in S2.1.
4. **Live reads,** at every wave: no centroid row's stamp moved without a pull; the three health markers are in
   the served run's report; a passport written across a move holds medoids of one frame.
5. **Decision:** the control and the live reads hold: S2.1's verdict stands for the product, and
   `services/graph/src/ig_graph/live.json` takes the keys in `qwen3-multilingual`, `tests/test_live_profiles.py`
   its new id. Otherwise a stop for the owner; the default stays.
6. `docs/reports/adaptive-centring.md`, 12 §2; the stack removed by name.

## Left out of S2 on purpose

- `gemini-multilingual`: the stream cannot be embedded there without a paid call; it keeps its static means.
- A corpus on an older growth profile: it keeps its means until it is regrown under the new one.
- Recomputing weights, activations and medoids of untouched concepts after a move.
- The exact composition of a centroid by script (the factor `1/L` above).
- A gain on the hold-out `w24h`, `mg` in a mixed order, and the form the cascade did not pick beyond three seeds.
- A mean for a script the prior does not name; query centring in search (not in the system).
- An automatic regrow trigger (04 G-4) and the approximate scale modes.

## Working rules for every PR

- One issue, one branch `s2/<id>-<slug>`, one PR into `develop`; the chain is linear, in the table's order, each
  branch on the one before it, rebased after each merge. The owner merges.
- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only change.
  Database tests run against a server of the developer's own, so the catalogue test runs before every push that
  touches a view. The parity workflow runs on every PR; no line of `engine.py` changes.
- A measurement records its rules, with their date, before its first run; reports carry aggregates and topic and
  genre codes only.
- Every PR gets an independent review before it is opened; its findings applied or declined in the body.

## Verification

- S2.1: Stage 0's demands, the controls, then the cascade and the verdict from the design file; every number in the
  report comes from it. The verdict recorded in PL-131.
- S2.2, on `build`: a corpus under the keys centres on its own running means; a profile without them grows as
  today; the parity workflow is green.
- S2.3: the waves with a retirement, the control against S2.1's saved graph, the live reads and the report.
- Diff and PR text free of topic and genre names, machine paths and server addresses.

## Risks

- Every value S2 fixes is measured on one stream of three genres and three languages, built from public projects;
  a corpus of other genres, scripts or a hundred times the size may answer differently.
- The prior still weighs 11–20 % at the stream's end, so `own`'s ceiling overstates what any form can reach there.
- Memberships made under earlier means stay, and an untouched concept's weights and medoids are in the frame of its
  last touch; `regrown` at one seed reads what that costs, and 04 G-4 stays open.
- A move rewrites every centroid of the run in one transaction: the write grows with the map until Stage 5's modes.
- The embeddings server's firewall has refused some texts: refused documents are counted, and a genre that loses
  more than 5 % is drawn again from other pages of its projects.
- Three seeds pick the finalist; its gain on the two new seeds alone is reported beside the five.
