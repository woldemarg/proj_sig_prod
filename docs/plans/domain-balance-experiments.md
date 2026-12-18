# The balance of the map's top level: pre-registered comparison

**Status: revision 3, run: `max_share_l2` 0.5** ([report](../reports/domain-balance-experiments.md)). This plan, the
harness `tools/topology` and its `design-domains.json` fix every rule before any grid point with a changed level 2 is
read on the calibration graphs. A change to a rule after a result is a new revision of this file, with the reason
(below, *Revisions*). The comparison reuses the graphs of the [entity-weight experiments](entity-weight-experiments.md)
([report](../reports/entity-weight-experiments.md)) and grows nothing.

## Question

On the model stack's default profiles, two corpora outside the calibration sets show a top level that is too general:
the demonstration's 150 titles and 250 random articles in three languages. Level 1 parts them by subject. Level 2
then joins most level-1 communities into one: 81–84 % of the demonstration's concepts in one domain, beside one
domain of a single field and five isolated concepts, and every one of the random set's concepts in one domain at every
epoch of its load.

The cause is `resolution_l2` 0.25. Under the configuration-model quality, two level-1 communities join where the weight
between them is above a quarter of what chance gives them; on these corpora most pairs are, and the joins chain. Replays
of the demonstration's growth from its stored vectors rule out the order of the articles, the size of the concepts and
the weak edges; the warm start only slows a split. The script means, fitted once on the calibration topics, leave each
script's centred vectors a common direction on the other sets measured: its norm is 0.22–0.30 on the two corpora and
0.27–0.28 on the hold-out set, where level 2 held under half, against 0.005 on the calibration set. The same on both, it
is not shown to be the cause (revision 3). On #272's twelve calibration graphs the largest level-2 community holds 31–53
% of the memberships, so the value did not show the fault there. #260's shape step took it as the first of the points it
scored equal; nothing in that choice weighed the balance of level 2.

Which change of level 2 cures the imbalance without moving what the calibration found?

## Hypotheses (the arms)

| # | Change | Arms |
|---|---|---|
| H1 | **A share bound.** Level 2 is detected at `resolution_l2`, and again at every 0.05 above it up to 1 while one community holds more than `max_share_l2` of the memberships, its concepts' member counts summed, as the page sizes a circle (`ig_analytics.detect.levels`, a profile key that may be left out) | `max_share_l2` 0.5 and 0.4, at `resolution_l2` 0.25 |
| H2 | **A higher fixed resolution** | `resolution_l2` 0.5, 0.75, 1 without a bound |
| H3 | **Counting only real domains, and the largest one's share in the health report.** The page already draws a top-level community of under ten memberships as a pale ring without a label; the health report gains `share_max_l1` and `share_max_l2`, the memberships of a level's largest community over all | no arm: the number of single-concept domains (`l2_single`) is reported for every arm |

The bound stops at resolution 1, where two communities join only when the weight between them is above what chance
gives them; a community over the bound is cut no further. Where no rung is within the bound, level 2 is the first
rung whose largest community holds the least (revision 3). Every rung starts from the previous run's partition; with
the warm start a search that climbed is repeated from its own result until a result comes again, and keeps the least
of the rounds since, so a run on an unchanged graph returns its result (05 §10, stability; revision 3).

## Measures

`topology.py shape` reads each saved graph under the grid `resolution_l2` {0.25, 0.5, 0.75, 1} × `max_share_l2`
{none, 0.5, 0.4} at #272's base otherwise (`lambda_ent` 0, `resolution_l1` 2), with the panel of #272 and one marker
added, `l2_largest_share`: the health report's `share_max_l2`; revision 3 adds `l2_resolution`, its `resolution_l2`.

## Rules (`design-domains.json`, `rule.domains`)

On each of the four graphs (`e-qwen3-cal`, `e-qwen3-val`, `e-gemini-cal`, `e-gemini-val`), over its three seeds, an
arm against the base (`resolution_l2` 0.25, no bound):

1. **The entity rules** of #272 (`verdict.holds`), with the tolerances of `domains`: every part of *multilingual-ready*
   the base passes (the floors, the level-1 to level-2 ratio among them, the set's level-2 range); each level's topic
   agreement and its margin over the language agreement within 0.02 of the base's, on the median change; level 2's
   median count at least the base's; the held-out entity cohesion within 0.005 at every seed.
2. **The share:** no level-2 community over half the memberships at any seed.

An arm passes where every graph holds. **The pick** is the passing arm that moves the fewest maps (a graph's seed
whose level 2 differs from the base's), a tie to the earlier arm in the design's order (H1 before H2). No passing arm
keeps today's level 2.

## Outside the calibration sets (diagnostic, no rule)

The two corpora that showed the fault have no labels in the repository. Their stored epochs (the last four runs the
stack keeps, and every epoch of the random set) are detected again with each arm, the warm start chained from epoch to
epoch as the stack does: the largest community's share, the communities of five concepts or more, the share of the
previous epoch's concepts that stay together. On the demonstration a rough labelling of the titles by field, kept
outside the repository, gives the agreement of each document's main domain with its field.

## Revisions

**Revision 3** (this one), after the review of #277. Two faults of the search, not of the rules: a second run
from its own result could stop a rung lower (14 of 600 planted graphs of weak structure), and where no rung met the
bound level 2 was the map at resolution 1, cut further without coming nearer the bound. The search now repeats from
its result and falls back to the first rung with the smallest largest share; the panel records the resolution kept and
compares the share unrounded, and `shape` writes its provenance beside each grid. The arms, the rules, the tolerances
and the graphs are unchanged; D1, the verdict and both replays ran again.

**Revision 2.** Revision 1 (`851db76`) counted the share in concepts. Its verdict picked `max_share_l2`
0.5. The diagnostic then showed that the count misses the fault it is for. On the random set's last epoch, under that
bound, the largest domain holds 48 % of the concepts but 76 % of the memberships and the main domain of 211 of the 250
articles: the page, which sizes a circle by its memberships, would still show one large circle. A concept's member
count is in the export `levels` already reads. The arms, the tolerances, the graphs and the pick's rule are
unchanged; D1 and the verdict run again under the memberships.

## Stages

| Stage | What runs | Cost |
|---|---|---|
| D1 | `shape` with `design-domains.json` on the four arms' saved graphs, three seeds each, in a folder with copies of #272's result files, snapshots and vectors | minutes, CPU |
| Verdict | `verdict.py design-domains.json <dir>` | seconds |
| D2 | the diagnostic above | minutes |
| Live | the pick in the `multilingual` profile; the two corpora loaded again on a stack from the branch | one load each |

## Not covered

- `resolution_l1`, the entity weight and the growth profiles: as the stack has them.
- A level-2 resolution chosen per corpus by another criterion (a target count, a ratio band): the bound is the
  smallest change that cures the imbalance found.
