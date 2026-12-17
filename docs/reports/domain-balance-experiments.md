# The balance of the map's top level: results (issue #276)

**Verdict: `max_share_l2` 0.5**, set in the `multilingual` analytics profile (PL-124). The
[plan](../plans/domain-balance-experiments.md) fixed the rules before the run. Revisions 1 and 2 ran at `851db76` and
`a4d6920`; their grids carry no provenance, so that order rests on local file times. Revision 3, after the review of
#277 fixed two faults of the search ([below](#revision-3-the-search-fixed)), ran at `066a30c` with `design-domains.json`
(sha256 `2299cd2f…`, unchanged since revision 1); each of its grids has its commit, its tree's state and the design hash
beside it. The inputs were copies of #272's twelve saved graphs: four arms (Qwen3 and Gemini, CAL and VAL) at three
growth seeds each.

The bound is the one arm that passed every rule, and it harmed neither map it moved. That is all the comparison can
show: it acts only above half, so it moved 2 of the 12 maps, and the fixed resolutions, which raise level 2's agreement
with the topics more, failed the level-1 to level-2 ratio. Live, on the product's own path (one batch, then its run),
it moved the demonstration's agreement with its fields from 0.17 (the same epochs without it) to 0.26; loaded at once,
0.54.

## Verdict on the calibration graphs (D1)

Each arm is compared with the base (`resolution_l2` 0.25, no bound) on the same graph and seed, by #272's rules and
the share. "Moved" counts the maps (graph × seed, 12 in all) whose level 2 differs from the base's. The changes are the
arm's minus the base's on the same map, median and range over the 12 maps. Every map is detected at the profile's
Leiden seed, 42.

| Arm | Passes | Maps moved | `AMI_t` L2 | Entity cohesion L2 | Fails on |
|---|---|---:|---|---|---|
| **bound 0.5** | **yes** | **2** | **0 (0 to +0.065)** | **0 (0 to +0.038)** | — |
| bound 0.4 | no | 8 | +0.020 (−0.005 to +0.104) | 0 (−0.047 to +0.038) | entity cohesion (Qwen3 CAL and VAL, Gemini VAL), and the level-1 to level-2 ratio (Gemini VAL) |
| fixed 0.5 | no | 6 | +0.043 (0 to +0.172) | +0.003 (0 to +0.045) | the level-1 to level-2 ratio (both CAL) |
| fixed 0.75 | no | 8 | +0.060 (0 to +0.233) | +0.005 (−0.009 to +0.045) | the ratio (both CAL), entity cohesion (Qwen3 VAL) |
| fixed 1 | no | 12 | +0.073 (−0.005 to +0.233) | +0.003 (−0.047 to +0.045) | the ratio (all four), entity cohesion (both VAL) |

No arm moves level 1, or level 2's agreement with the languages by more than 0.008.

The counts are at one detection seed. A reviewer's rerun of the base and the arms at 15 more Leiden seeds (192
graph-by-seed cases, on the fixed search) finds the bound failing no rule at any of them, but it would move more maps:
at the base, Gemini CAL at growth seed 1234 holds over half at 12 of the 16 seeds (up to 0.62), so "2 of 12" and "31–53
%" are seed 42's.

At the base, the largest level-2 community holds 31–53 % of the memberships. The bound moves only the two maps above
half. Both gain agreement with the topics, partly because a level 2 of fewer communities than topics gains it from any
split (on Qwen3 CAL, seed 42, four groups replace three):

| Map | Level 2 | Largest share | `AMI_t` L2 | `AMI_l` L2 | L1 ÷ L2 | Entity cohesion L2 |
|---|---|---|---|---|---|---|
| Qwen3 CAL, seed 42 | 3 → 4 | 0.53 → 0.38 | 0.49 → 0.55 | 0.008 → 0.010 | 3.3 → 2.5 | 0.301 → 0.330 |
| Gemini CAL, seed 7 | 7 → 8 | 0.53 → 0.28 | 0.61 → 0.68 | 0.006 → 0.007 | 1.86 → 1.63 | 0.327 → 0.365 |

Level 1 does not change anywhere: the bound acts on level 2 alone.

## Revision 1, and why the measure changed

Revision 1 (`851db76`) counted the share in concepts. Its verdict also picked the 0.5 bound; it moved Qwen3 CAL at
seeds 42 and 7. The diagnostic below then ran the bound on the random set's epochs. There the largest domain held 48 %
of the concepts but 76 % of the memberships, and was the main domain of 211 of the 250 articles. The page sizes a circle
by its memberships, so it would have drawn the same single large circle. Revision 2 counts memberships, the export's
member counts that `levels` already received. The arms, tolerances, graphs and pick rule did not change.

## Revision 3: the search fixed

The review of #277 found two faults of the search, not of the rules:

- **A second run on an unchanged graph could return another map.** Each rung starts from the previous run's
  partition; from a climbed search's own result, a lower rung can already be within the share. On planted graphs of
  weak structure this happened at 14 of 600 graphs. A search that climbed is now repeated from its result until a
  result comes again, and keeps the least of the rounds since; the next run starts there and keeps it too.
- **Where no rung met the bound, level 2 was the map at resolution 1**, cut further without coming nearer the bound,
  since a level-1 community over the share cannot be cut. Level 2 is now the first rung whose largest community holds
  the least.

The run also records the resolution level 2 was kept at (the health report's `resolution_l2`), and the panel compares
the share unrounded. D1, the verdict and both replays below ran again on the fixed search:

- **Bound 0.5:** every one of the 12 maps is the same as in revision 2, and the verdict is the same.
- **Bound 0.4** moves 8 maps instead of 11. On the three where 0.4 cannot be met (Qwen3 VAL at seeds 42 and 1234,
  Gemini VAL at 1234, a largest share of 0.42–0.43 that no resolution up to 1 lowers), it now keeps the base's map. It
  still fails.
- **The paced replay** gives the map each run on the branch's stack served, at all 17 epochs.
- **The first stack's replay** differs at one epoch: the random set's fourth, under the bound, has the same largest
  share (0.43) in 3 real domains instead of 4.

## Outside the calibration sets (D2, diagnostic)

The live stack's stored epochs of the two corpora were detected again with each arm through `detect.levels`, warm
started from epoch to epoch as the stack does. The demonstration has its last four epochs (8–11); the random set has
all six. "Real" domains hold five concepts or more. A document's main domain holds most of its chunks' memberships.
The demonstration's agreement is with a rough labelling of its titles by field into ten groups, kept outside the
repository.

**The demonstration's 150 titles** (277 concepts at epoch 11, 15–17 level-1 communities):

| Arm | Largest share, epochs 8–11 | Real domains | Articles by main domain, epoch 11 | AMI with the fields |
|---|---|---|---|---:|
| today (0.25) | 0.84 → 0.76 | 2 | 125, 24 | 0.24 |
| **bound 0.5** | **0.36–0.41** | **4** | **68, 34, 26, 21** | **0.52** |
| bound 0.4 | 0.23–0.38 | 4–7 | 68, 34, 26, 21 | 0.52 |
| fixed 0.5 | 0.34–0.41 | 4 | 68, 34, 26, 21 | 0.52 |
| fixed 0.75 | 0.28–0.41 | 5–6 | 68, 27, 22, 21, 11 | 0.57 |
| fixed 1 | 0.22–0.24 | 7 | 37, 31, 29, 23, 12, 12, 5 | 0.54 |

**250 random articles in three languages** (215 → 358 concepts, 15–16 level-1 communities):

| Arm | Largest share, epochs 1–6 | Real domains | Articles by main domain, epoch 6 |
|---|---|---|---|
| today (0.25) | 1.00 at every epoch | 1 | 250 |
| **bound 0.5** | **0.35–0.46** | **3–5** | **131, 88, 31** |
| bound 0.4 | 0.30–0.35 | 4–7 | 95, 76, 39, 38, 2 |
| fixed 0.5 | 0.45 → 0.79 | 3 → 2 | 218, 32 |
| fixed 0.75 | 0.30–0.43 | 5–6 | 96, 77, 40, 25, 10, 2 |
| fixed 1 | 0.20–0.35 | 7–9 | 67, 54, 53, 40, 12, 12, 10, 2 |

As the random set grows, a fixed 0.5 drifts back into one dominant domain (0.77–0.79 from epoch 4). The bound does
not, since it is checked on every run.

Between epochs the bound keeps most of a domain's concepts together: the agreement of consecutive level-2 partitions
on their shared concepts is 0.80–0.86 on the demonstration and 0.52–0.91 on the random set. At today's value it is
0.81–1.00 and 1.00, but those values come from a level 2 that is one community.

## Live run (a stack from the branch at `073e263`)

A stack built from the branch, with remote Qwen3 and GLiNER as on the stack where the fault was seen, loaded both
corpora's stored texts again. The new corpora bound the same profiles, except for the new `multilingual`. One
demonstration article fails embedding on both stacks, so each holds the same 149 and 250 documents. They were loaded
two ways:

- **at once:** growth outran analytics, which coalesced to one or two runs;
- **paced:** one of the original batches or uploads at a time, each waiting for its epoch's run, as the first stack
  ran them.

| Corpus | Stack | Runs | Largest share of the memberships | Real domains, last run | Articles by main domain, last run | AMI with the fields |
|---|---|---:|---|---:|---|---:|
| Demonstration | first stack, 0.25 | 9 | 0.75–0.84 (epochs 8–11) | 2 | 124, 25 | 0.23 |
| | branch, at once | 2 | 0.42 at both | 4 | 61, 49, 23, 16 | 0.54 |
| | branch, paced | 11 | 0.30–0.50 | 3 | 80, 56, 13 | 0.26 |
| Random set | first stack, 0.25 | 6 | 1.00 at every epoch | 1 | 250 | — |
| | branch, at once | 1 | 0.36 | 4 | 120, 69, 57, 4 | — |
| | branch, paced | 6 | 0.36–0.41 | 3 | 121, 79, 50 | — |

**Control.** The same detection run offline on the paced runs' saved epochs, warm started from epoch to epoch, gives the
stack's share at every epoch, and with the fixed search the very map the stack served at each of the 17 epochs. Without
the bound, the same epochs end with 0.77 of the demonstration's memberships in one domain (AMI 0.17) and every one of
the random set's.

Consecutive paced runs agree on their shared concepts at 0.76–0.95 (demonstration) and 0.52–0.94 (random set). The
resolution the bound kept moved between 0.25 and 0.7 over the demonstration's epochs and stayed at 0.45–0.55 over the
random set's.

**Identifiers.** On the same saved epochs, matched without the concepts' redirects (which they do not keep), the share
of the previous run's level-2 communities that keep their identifier (an expansion or a contraction included; 05 §10)
is:

| Corpus | With the bound | Without it |
|---|---|---|
| Demonstration (10 runs after the first) | 0.87 on average, 0.60 at the lowest | 0.92, 0.67 |
| Random set (5) | 0.93, 0.67 | 1.00, where level 2 is one community |

Over the demonstration's runs, level 2's lineage events are 46 continuing (41 continuations, 4 expansions, 1
contraction), 8 births, 5 deaths and 1 merge with the bound, and 39 continuing, 8 births and 4 deaths without it.
A lost identifier closes the domain's summary, and a new one is generated at the next pre-warm or click.

On synthetic growth (a reviewer's study, 150 runs an arm, 3 % more concepts a run; the bound's arm ran again on the
fixed search), the bound never acts on well separated corpora. On weakly separated ones a domain of five concepts or
more loses its identifier in 11–17 % of runs, against 3–5 % without the bound and 11–14 % at a fixed 0.5. Where one
subject holds 70 % of the texts, the share sits at the bound and the kept resolution moves from run to run: 21–39 %,
against 3–5 %. The bound costs top-level identifiers as a higher resolution does, and more where a corpus sits at the
threshold.

**What the bound does not do.** It keeps any domain to at most half the map, not to one subject. At the paced
demonstration's last epoch, the bound stops at the first resolution within it, 0.30, where the largest domain holds
0.48. The largest of its three domains holds articles of seven of the ten field groups, and most of four of them. Loaded
at once, the same corpus gives two field groups a domain each, nearly alone. Offline on the paced epochs, a bound of 0.4
gives five domains (AMI 0.40) and a fixed resolution of 1 gives seven (0.51); on the calibration graphs the first lost
entity cohesion and the second the level-1 to level-2 ratio. How many top-level domains the map shows is the product
decision 05 §11 names.

## Hypothesis 3

The demonstration has 3–4 level-2 communities of one concept under every arm. They are concepts without an edge,
which the health report already counts (`isolated_concepts`), and the page draws as pale rings without a label. No
arm changes them, and the number of communities keeps its meaning. The health report gains `share_max_l1` and
`share_max_l2`, the share of the memberships held by each level's largest community, and `resolution_l2`, the
resolution level 2 was kept at.

## Cost

A run over the share detects level 2 again on the graph of level-1 communities, on tens to hundreds of nodes where
level 1 runs on the concepts: at most 16 detections from 0.25 a round. A search that climbed runs a second round from
its result, and a third where that one returns another: never more than three on the paced epochs or the planted
graphs of the stability test. A run within the share does one, as before. On the paced epochs the fixed search took
1–20 level-2 detections a run and at most 0.11 s. Live, on the first search, the detection step took 0.03 s on the
demonstration on both stacks, and 0.17 s against 0.06 s on the random set, where the bound climbed to 0.55.

## Not covered

- The demo profile and the reference corpus: unchanged; the bound is the `multilingual` profile's.
- The step of 0.05 between resolutions: the search's grain, not calibrated.
- A corpus created before this change keeps its analytics profile. The operations API refuses to change the profile
  of a corpus that has had a run, and the `reanalyse` campaign that would change it is not served yet; such a corpus
  gets the bound by being loaded again as a new corpus.
- Labels on a set that shows the fault: the calibration graphs never showed it (a largest base share of 0.53), and
  the demonstration's field groups are a rough labelling kept outside the repository. A labelled confirmation is open
  work.
