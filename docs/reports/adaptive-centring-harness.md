# Adaptive centring, the harness: results (issue #315)

2026-12-20. Question ([plan](../plans/adaptive-centring.md), S2.1): should a growth run centre on means that follow
the corpus's current rows, and with which prior strength `N0` and deadband `eps`? Every rule number was fixed in
`tools/topology/design-adaptive.json`, committed on 2026-12-19 (`a67150c`) before any arm was grown; the arms were
grown from that evening to the early hours of 2026-12-20. The controls and Stage A were grown at `c579bc2` while `mg`
was still being built, before Stage 0 had run, against the plan's order: Stage 0's demands bind only the `mg`
streams, and Stage A reads nothing of them. The `mg` export's hash was then added (`c6f6ec7`), and Stage 0's carry
demand bounded by the batches that follow the first wave (`f5a5fd4`, below); stages B1 and B2 were grown at
`f5a5fd4`. Neither change touches a growth or rules 1–7; the second amends one of Stage 0's demands, which goes to
the owner with the `review` stop. Every arm records an unmodified tree, one BLAS thread, numpy 2.6.0rc1, scipy
1.18.1, scikit-learn 1.9.1, networkx 3.7, igraph 1.0.0 and leidenalg 0.12.0. `adaptive.py stage0` and
`adaptive.py decide` write Stage 0, the controls, the cascade and the verdict with their provenance; their last run,
at `9c978e3`, added each cell's differences and tolerances and changed no verdict. Those numbers come from their
output and the arms' result files; the stream's build counts come from the merge's and the loads' own records, and
the wall times from the run's logs. Numbers marked **read-out** decide nothing.

## Answer

**`review`: a stop for the owner.** The finalist, `adaptive-1500-0.015` (`N0` 1,500, `eps` 0.015), holds the core in
every cell. It holds rules 1–3, 5 and 6 everywhere, and gains by rule 7 on both main streams at five growth seeds and
on the two new seeds alone. It misses rule 4b, the median cosine between a centroid and its members' mean, in four of
the seven cells that read it. So the verdict cannot be `build`; it is not `leave`, since the core holds and both
main streams gain.

- **The gain is large.** On `mg` at its last wave the finalist's topic agreement at level 1 is 0.052 above
  `profile`'s (median of five seeds; tolerance 0.02), 63 % of the ceiling that `own`, the current rows on their own
  means, reaches (0.083). Under the foreign prior (`mgf`) it is 0.052 of 0.091, and at level 2 0.045 of 0.054. The
  largest level-2 share falls by 0.057 and 0.096. `profile` grows 415 concepts on `mg` (median), the finalist 793 and
  `own` 768: the profile's script means sit 0.27–0.39 from each genre's own means, and centring on them merges what
  the corpus's own frame keeps apart (PL-130).
- **At `mg`'s last wave most of the miss is the frame; after the retirement most is not.** `own`, the current rows
  on their own means with no move, is also below `profile` on rule 4b on `mg`: by 0.021 at the last wave, of the
  finalist's 0.036, and by 0.020 after the retirement, of its 0.055. At the last wave, at seed 42 (**read-out**),
  `regrown`, the rule's target over the current rows, held with no move, reads 0.797 against the finalist's 0.794.
  No `regrown` arm reads the mark after the retirement, and on `w24h` and `l36-cyr` no `own` arm separates the frame
  from the moves.
- **The re-projection is exact.** Rule 4a: the first wave's concepts, carried through 17 and 18 moves at `eps` 0.002
  with no pull, equal their direct projection within 6e-8 at every seed, against a bound of 1e-6 a move. The path
  pair at `eps` 0.015 (22 moves) reads alike with the anchor and with scales taken anew at every move (**read-out**).

What `review` left to the owner: build S2.2 with this pair, accepting the rule 4b cells below, or leave; and
whether the amended Stage 0 demand and Stage A's place before Stage 0 stand. **The owner decided on 2026-12-20 to
build S2.2 with `N0` 1,500 and `eps` 0.015.**

## The stream `mg`

Three genres (`g1`, `g2`, `g3`), eight topics each, built by `tools/topology/corpus.py` from public MediaWiki
projects in en, uk and ru, one specification a genre, kept outside the repository. `g2` reads its pages as rendered
(`"rendered": true`): its works sit where a plain extract does not reach. `g2` has no uk rows: the uk project holds
few pages of that genre, and they read as almost nothing. A genre's pages were merged into one load directory by a
rule fixed before its totals were read, and amended twice before any later genre's totals were read:

- while a script's rows lie outside 4,000 within a tenth, the last-taken page of one of its topic-editions is left
  out, the one that brings the total closest to 4,000, where its topic-edition keeps 90 % of its target rows (the
  first merge of `g1` had left one topic's Cyrillic side at 150 rows);
- rows are counted by the script detected in each row's text, as Stage 0 counts them, not by the page's language
  (the first load of `g1` held 4,408 Latin rows by detection against 4,397 by language);
- a page whose bytes repeat an earlier page's is left out first, since ingestion registers it a duplicate with no
  rows (4 in `g1`, 15 in `g3`: pages listed under two topics).

Each genre went into a scratch Compose project of the database, the coordinator, the gateway (the Qwen3 embeddings
on the owner's server, no paid call), the proxy and ingestion, as one load, in the order `g1`, `g2`, `g3`. `g1` was
loaded twice: the first load was left as it was in its own corpus, since deleting its documents would have added
batches of retirements to the stream. The server's firewall refused one document of `g2` (121 rows, 1.4 % of the
wave), which is counted and not replaced, under the plan's threshold of 5 %.

| Wave | Genre | Documents | Batches | Rows, Latin script | Rows, Cyrillic script | Rows without letters |
|---|---|---:|---:|---:|---:|---:|
| `w1` | `g1` | 334 | 11 | 4,391 | 4,386 (uk 864, ru 3,522) | 1 |
| `w2` | `g2` | 356 | 9 | 4,144 | 4,370 (ru) | 1 |
| `w3` | `g3` | 1,438 | 8 | 3,869 | 4,024 (uk 367, ru 3,657) | 0 |

The export (`topology.py export`) holds 25,186 rows of 2,128 documents in 28 batches; each wave ends on a batch. The
retirement after `w2` takes half of each topic-language's documents of `g1`, drawn by seed: 162 documents, 3,746 rows.

## Stage 0

Every demand holds on the second run. The first failed one demand only: a walk at `eps` 0.002 had to move 20 times
after the first wave, and moved 17 times on the way to `w3` and 18 on the way through the retirement, a move at every
batch. A move is one batch's at most and `mg`'s own batches give 17 and 18 there, so no stream built on the stack's
batches could meet it. The demand is now 20 moves, or a move at every batch after the first wave where fewer follow
(`f5a5fd4`); the plan says the same.

| Form | Moves `w1` / `w2` / `w3` | `r` / `w3r` | Prior's weight at `w3` | Residual at `w3`, Cyrillic / Latin |
|---|---|---|---:|---|
| `adaptive-1500-0.015` | 10 / 8 / 4 | 1 / 5 | 0.105–0.108 | 0.033 / 0.034 |
| `adaptive-1500-0.025` | 8 / 5 / 3 | 1 / 3 | 0.105–0.108 | 0.033 / 0.032 |
| `adaptive-3000-0.015` | 9 / 7 / 4 | 1 / 4 | 0.190–0.195 | 0.058 / 0.056 |
| `adaptive-3000-0.025` | 8 / 5 / 2 | 1 / 3 | 0.190–0.195 | 0.063 / 0.065 |
| walk at 0.002, `N0` 1,500 | 11 / 9 / 8 | 1 / 8 | 0.105–0.108 | 0.033 / 0.032 |

- The genres' own means lie 0.32–0.36 apart by script, and 0.27–0.39 from the prior.
- `AMI(topic, language)` and `AMI(topic, script)` over the current rows: 0.028 and 0.008 at `w1`, 0.033 and 0.004
  at `w2`, 0.021 and 0.002 at `w3`, 0.042 and 0.011 after the retirement, 0.024 and 0.006 at `w3r`; all under 0.05.
- The path pair's `eps` is 0.015, the largest of 0.015, 0.01 and 0.005 that moves 20 times through the waves (22).

## Controls

All pass. The exports carry their hashes. `profile` on `cal` blocked, grown again through the new loop at seed 42,
equals S1's saved graph bit for bit. `adaptive-1500-0.025` on `cal` blocked, grown twice, gives the same centroids,
shares, scales and statistics. Every fork's tails go on from one state, and every learning arm keeps the tracking
bound at every mark. Rule 6's recount holds at every mark of every learning arm.

## The cascade

**Stage A** (three seeds; `cal` blocked, `w24h` interleaved, `w24h` by topics). Every form of the grid holds the core
in every cell and misses no cell of rules 1–3. The tie rules send the grid's two ends on: `adaptive-3000-0.025` and
`adaptive-1500-0.015`. On `cal` the two `eps` of one `N0` move at the same batches, so they are one arm there.

**Stage B1** (three seeds; `mg`, `mgf`, `own`). Both forms hold the core everywhere, and both gain by rule 7 on both
main streams. The finalist is the one with fewer missed cells: `adaptive-1500-0.015` misses rule 4b in three cells
(`w24h` interleaved, `mg` at `w3` and at `w3r`), `adaptive-3000-0.025` in four (also `w24h` by topics).

The pick turns on that one cell. There the finalist's median reads −0.0097 against the tolerance of 0.010 (seeds
−0.0118, −0.0097, −0.0057), the other form's −0.0129 (−0.0129, −0.0164, −0.0045). Had the finalist read 0.0004
lower, both would miss four cells, their shares of the ceiling on their weakest stream (0.573 and 0.565) would lie
within the slack, and the tie would go to the larger `eps`: `adaptive-3000-0.025`. Where both miss, the other form
misses by less, moves less and keeps fewer concepts (rule 4b's median difference from `profile`, moves, the median
of concepts; three seeds):

| Cell | Rule 4b, finalist | Rule 4b, other | Moves | Concepts |
|---|---:|---:|---:|---:|
| `w24h` interleaved | −0.020 | −0.015 | 11, 6 | 491, 441 |
| `w24h` by topics | −0.010 | −0.013 | 13, 9 | 880, 799 |
| `mg` `w3` | −0.036 | −0.026 | 22, 15 | 793, 699 |
| `mg` after the retirement (a mark, not a cell) | −0.076 | −0.049 | 19, 14 | 699, 583 |
| `mg` `w3r` | −0.055 | −0.047 | 24, 17 | 796, 705 |

**Stage B2** (seeds 0 and 1 for the finalist, `profile` and `own` on both main streams; the finalist on `l36-cyr`;
the read-outs at seed 42).

Medians over the seeds (the range in brackets), at each cell's mark:

| Stream | Mark | Arm | Seeds | Concepts | Topic agreement l1 | l2 | Largest l2 share | Rule 4b | Moves |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `cal` blocked | final | `profile` | 3 | 541 (518–562) | 0.613 (0.607–0.623) | 0.681 (0.663–0.683) | 0.273 (0.266–0.327) | 0.800 (0.791–0.801) | 0 |
| | | finalist | 3 | 574 (552–601) | 0.615 (0.591–0.627) | 0.693 (0.685–0.694) | 0.259 (0.252–0.266) | 0.802 (0.800–0.802) | 7 |
| `w24h` interleaved | final | `profile` | 3 | 335 (333–342) | 0.471 (0.468–0.486) | 0.368 (0.299–0.375) | 0.412 (0.357–0.413) | 0.805 (0.802–0.808) | 0 |
| | | finalist | 3 | 491 (464–504) | 0.506 (0.504–0.510) | 0.389 (0.366–0.402) | 0.310 (0.274–0.338) | 0.784 (0.776–0.786) | 11 |
| `w24h` by topics | final | `profile` | 3 | 538 (535–550) | 0.365 (0.355–0.369) | 0.277 (0.270–0.297) | 0.265 (0.192–0.285) | 0.764 (0.763–0.768) | 0 |
| | | finalist | 3 | 880 (879–904) | 0.368 (0.363–0.372) | 0.313 (0.305–0.323) | 0.214 (0.209–0.241) | 0.757 (0.752–0.758) | 13 |
| `l36-cyr` | final | `profile` | 3 | 331 (329–339) | 0.485 (0.485–0.491) | 0.359 (0.318–0.375) | 0.356 (0.354–0.423) | 0.821 (0.810–0.829) | 0 |
| | | finalist | 3 | 413 (409–443) | 0.508 (0.500–0.516) | 0.349 (0.345–0.393) | 0.277 (0.256–0.321) | 0.802 (0.795–0.805) | 9 |
| `mg` | `w3` | `profile` | 5 | 415 (399–421) | 0.325 (0.322–0.348) | 0.292 (0.283–0.319) | 0.320 (0.280–0.349) | 0.824 (0.821–0.834) | 0 |
| | | finalist | 5 | 793 (723–822) | 0.382 (0.372–0.390) | 0.320 (0.302–0.334) | 0.261 (0.246–0.267) | 0.793 (0.783–0.794) | 22 |
| | | `own` | 5 | 768 (726–789) | 0.410 (0.408–0.426) | 0.333 (0.301–0.351) | 0.234 (0.224–0.265) | 0.804 (0.800–0.807) | 0 |
| `mg` | `w3r` | `profile` | 5 | 407 (394–409) | 0.319 (0.310–0.347) | 0.286 (0.280–0.307) | 0.333 (0.311–0.360) | 0.802 (0.801–0.810) | 0 |
| | | finalist | 5 | 736 (672–764) | 0.383 (0.376–0.390) | 0.320 (0.292–0.344) | 0.274 (0.244–0.282) | 0.745 (0.743–0.755) | 24 |
| | | `own` | 5 | 826 (786–829) | 0.416 (0.405–0.421) | 0.340 (0.318–0.349) | 0.235 (0.197–0.256) | 0.782 (0.778–0.785) | 0 |
| `mgf` | `w3r` | `profile` | 5 | 631 (619–672) | 0.330 (0.316–0.332) | 0.291 (0.270–0.292) | 0.333 (0.304–0.422) | 0.730 (0.723–0.734) | 0 |
| | | finalist | 5 | 744 (740–770) | 0.378 (0.367–0.385) | 0.332 (0.318–0.337) | 0.252 (0.206–0.270) | 0.748 (0.735–0.756) | 23 |

**The finalist's cells:** each rule's median difference from `profile` and its tolerance, as `decide.json` records
them, over five seeds on `mg` and `mgf` and three elsewhere. The largest share and the purity must not rise beyond
their tolerance; the rest must not fall beyond theirs. Rule 1, readiness, holds in every part and rule 6's recount at
every mark, in every cell.

| Cell | Topic l1 | Topic l2 | Largest l2 share | Rule 4b | Purity l2 | Topic less language l2 | Missed |
|---|---:|---:|---:|---:|---:|---:|---|
| `cal` blocked | +0.002 / 0.020 | +0.011 / 0.020 | −0.022 / 0.050 | +0.002 / 0.010 | | | — |
| `w24h` interleaved | +0.038 / 0.020 | +0.033 / 0.020 | −0.102 / 0.050 | −0.020 / 0.010 | | | 4b |
| `w24h` by topics | +0.004 / 0.020 | +0.028 / 0.020 | −0.044 / 0.050 | −0.010 / 0.010 | | | — |
| `l36-cyr` | +0.022 / 0.020 | +0.027 / 0.020 | −0.100 / 0.050 | −0.015 / 0.010 | +0.000 / 0.020 | +0.028 / 0.020 | 4b |
| `mg` `w1` | +0.034 / 0.020 | +0.046 / 0.020 | −0.038 / 0.050 | | | | — |
| `mg` `w2` | +0.043 / 0.020 | +0.051 / 0.027 | −0.316 / 0.050 | | | | — |
| `mg` `w3` | +0.052 / 0.020 | +0.023 / 0.020 | −0.057 / 0.050 | −0.036 / 0.010 | | | 4b |
| `mg` `w3r` | +0.067 / 0.020 | +0.032 / 0.020 | −0.059 / 0.050 | −0.055 / 0.010 | | | 4b |
| `mgf` `w1` | +0.002 / 0.020 | +0.010 / 0.020 | −0.020 / 0.050 | | | | — |
| `mgf` `w2` | +0.014 / 0.020 | +0.019 / 0.020 | −0.140 / 0.050 | | | | — |
| `mgf` `w3r` | +0.052 / 0.020 | +0.045 / 0.020 | −0.096 / 0.050 | +0.014 / 0.010 | | | — |

**Rule 7, five seeds** (gain and ceiling: median differences from `profile`; tolerance 0.02 at every level):

| Stream | Level | Gain | Ceiling | Share of the ceiling | Gains |
|---|---|---:|---:|---:|---|
| `mg` (`w3`) | 1 | 0.052 | 0.083 | 0.63 | yes |
| | 2 | 0.023 | 0.041 | 0.56 | yes |
| `mgf` (`w3r`) | 1 | 0.052 | 0.091 | 0.58 | yes |
| | 2 | 0.045 | 0.054 | 0.82 | yes |

On the two new seeds alone (the pick was made on the other three): `mg` level 1 +0.059 of 0.082, level 2 not judged
(a ceiling of 0.011); `mgf` level 1 +0.060 of 0.092, level 2 +0.047 of 0.064. The finalist gains on both streams.

## The trade-offs (`review`)

Rule 4b in the finalist's cells, the median difference from `profile` against its tolerance (the floor, 0.01, in
every cell):

| Cell | Finalist | `own` | Rule 4b |
|---|---:|---:|---|
| `cal` blocked | +0.002 | — | holds |
| `w24h` interleaved | −0.020 | — | misses |
| `w24h` by topics | −0.010 | — | holds, at the bound |
| `l36-cyr` | −0.015 | — | misses |
| `mg` `w3` | −0.036 | −0.021 | misses |
| `mg` `w3r` | −0.055 | −0.020 | misses |
| `mgf` `w3r` | +0.014 | +0.052 | holds |

- **On `mg`, `own` misses rule 4b too.** The likely reason: the profile's means leave a common component in every
  row, and a centroid and its members' mean share it, so `profile`'s cosines start higher. Under the foreign prior
  `profile`'s means are the first genre's own, and there the finalist and `own` are both above it.
- **What the moves add.** At `mg`'s last wave, at seed 42 (**read-out**), against `profile`'s 0.829: `own` 0.804,
  `regrown` 0.797, the finalist 0.794. `regrown` keeps the prior's weight of about a tenth and makes no move, so at
  that mark the prior's weight costs about 0.008, and the moves with the memberships made under earlier means about
  0.003. After the retirement the finalist is 0.055 below `profile` and `own` 0.020; no read-out at that mark splits
  the rest between the frame, the moves and the retirement.
- **`regrown` beside the finalist** (seed 42, `mg` `w3`, **read-out**): 790 concepts, topic agreement 0.4068 and
  0.3367, the largest level-2 share 0.236, against the finalist's 723, 0.3725, 0.3335, 0.263 and `own`'s 758, 0.4081,
  0.3407, 0.258. A regrow reaches the ceiling's topic agreement.
- **The path pair** (seed 42, `mg` `w3`, **read-out**): `adaptive` and `step` at `eps` 0.015 read 0.794 and 0.794 on
  rule 4b, 0.3725 and 0.3723 at level 1, 0.3335 and 0.3236 at level 2.
- **The other form**, `adaptive-3000-0.025` (three seeds), misses rule 4b in four cells (`w24h` in both orders, `mg`
  at `w3` and `w3r`) and holds every other rule and the core; at `mg`'s last wave its topic agreement is 0.385 and
  0.306, its rule 4b 0.802.

## Cost

About 7 core-hours over 86 arm seeds, under an hour and a half of wall time at six processes: the controls 6
minutes, Stage A 36, Stage B1 22, Stage B2 14. An `mg` arm took 4–6 minutes, `own` 8–12. The plan had estimated about
32 core-hours from S1.4a's rate; S1's saved `profile` graphs on `cal` blocked, `w24h` interleaved and `l36-cyr`
were read, not grown.

## Limits

- Three growth seeds pick the finalist and five judge it; the two new seeds alone agree with the five. The pick of
  `N0` and `eps` turns on one cell held by 0.0004 (Stage B1); the other form is not read beyond three seeds.
- The horizon: the largest arm grew 25,186 rows and 904 concepts and moved 24 times. At the end the prior still
  weighs 0.11–0.12 on `mg`, 0.21 on `w24h`, 0.31 on `cal` and 0.81 on `l36-cyr`, where one script is thin. The path
  pair reads one seed. No arm reads a corpus far larger than `N0`, or a drift into regions it has not seen.
- Rule 4b reads the cosine under the final means; it does not separate a concept's age from its frame, and
  `regrown` reads one seed at one mark.
- `w24h` and `cal` judge harm only; no gain is read there.
- The weights, activations and medoids of concepts a batch did not touch stay in the frame of their last touch; the
  harness reads none of them.
