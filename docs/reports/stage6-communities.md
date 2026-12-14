# Stage 6 gate: communities (WP6.9)

Question ([12 Stage 6](../ssd/12-implementation-roadmap.md)): does a run of `analytics.detect_communities` build two
levels of communities over the supergraph of both layers, with stable identifiers, lineage and health markers? Does it
run as a coalesced job after the epochs, recover from a stopped process, and reproduce the prototype's structural
markers on the reference corpus?

## Verdict

**Stage 6 passes its gate.**
- Every acceptance criterion of [05 §10](../ssd/services/05-analytics-ssd.md#10-testing-and-acceptance-criteria) and
  each of its test rows has a test, except the comparison with document labels, which waits for Stage 5 (PL-53).
- CI runs those tests from the text-free fixture. The parity workflow also runs the reference corpus through the
  Compose project to a run on its eighth epoch (`tools/compose/demo.py`).
- On the stack, the eight epochs published together are covered by one coalesced run on the eighth. Every one of its
  387 active concepts is in exactly one level-1 community inside one level-2 community. Its structural markers equal
  the prototype's: counts exactly, modularity within 0.0004.

**One decision is the owner's before Stage 9 builds a map:** the demo profile's default. With the starting values
(entity weight 0.5, level-2 resolution 0.25), level 2 puts 364 of the 387 concepts in one community, so the top of
the map would be one circle. [The grid](#the-grid-for-the-default) shows the alternatives. The row with level-2
resolution 0.5 gives 13 level-2 communities, the largest with 165 concepts. Stage 7 does not depend on the choice.
The owner picked that row at the Stage 7 gate (2026-12-08; PL-77).

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 05 §10.1 every active concept in one level-1 community, each of those in one level-2 community | `tests/test_analytics_levels.py` (the reference corpus, eighth epoch, and after each batch); `tests/test_analytics_run.py` (`checked`: the stored run is the pure steps' result, read as navigation); `tools/compose/demo.py` on the stack |
| 05 §10.2 every community connected in the supergraph | `tests/test_analytics_levels.py`; `services/analytics/tests/test_detect.py` (generated graphs, and communities the library returns disconnected, which are cut into their parts) |
| 05 §10.3 a second run on the same epoch and profile changes no `community_id` | `tests/test_analytics_run.py::test_a_job_that_finds_a_run_on_its_epoch_and_profile_completes_with_that_run` |
| 05 §10.4 every published `community_id` resolves | `tests/test_analytics_run.py::test_the_rows_of_runs_beyond_the_kept_ones_are_pruned_and_every_community_id_resolves`: four runs, one kept, a planted run that merges and splits |
| 05 §10.5 the structural markers against `fixtures/reference/health.json` | `tests/test_analytics_health.py` (text-free fixture, CI); `tools/compose/demo.py` on the stack |
| Unit rows: weights, lineage under both profiles, supergraph markers | `services/analytics/tests/test_supergraph.py`, `test_lineage.py`, `test_health.py` |
| Integration rows | `tests/test_analytics_run.py` (a failed run, a repeated job, pruning); `tests/test_analytics_export.py` (the export bounded by its epoch's batch, one snapshot, a retired chunk not yet applied) |
| Contract row: the event and the seven views | `tests/test_analytics_contracts.py`, `tests/test_database.py` (columns and grants against 10 §8); every run test's worker validates the event against its schema |
| Determinism row | `services/analytics/tests/test_detect.py::test_the_steps_give_one_membership_whatever_the_order_of_the_export_s_rows` |
| Stability row | `tests/test_analytics_run.py::test_a_run_on_an_unchanged_graph_continues_every_community_and_supersedes_the_previous_run`; the share after each batch below |
| Quality row: planted partitions | `services/analytics/tests/test_detect.py::test_planted_communities_are_recovered`; the comparison with labels waits for Stage 5 |
| Resilience row | `tests/test_dual_pipeline.py`, first test (below) |
| End-to-end row; 09 §11 end to end with the run | `tests/test_dual_pipeline.py`; `tools/compose/demo.py`. Passports and the layout follow in Stages 7 and 9 |

## The reference corpus through the stack

`tools/compose/demo.py` on a fresh Compose project: corpus `demo` bound to the parity profiles and the analytics
`demo` profile, the recorded mentions and the reference corpus imported from the text-free fixture. The eight batches
are sealed together, so the eight epochs follow one another and one coalesced run covers them (PL-53). Its lineage is
29 births: 18 level-1 and 11 level-2 communities.

| Structural marker | Run | Reference |
|---|---:|---:|
| bridging anchors | 522 | 522 |
| co-mention edges | 1,198 | 1,198 |
| isolated anchors | 59 | 59 |
| components | 76 | 76 |
| giant component | 406 | 406 |
| degree maximum | 30 | 30 |
| clustering | 0.49296 | 0.49296 |
| modularity | 0.81030 | 0.80994 |

The supergraph has 5,232 edges among 387 concepts: 730 with a semantic term and 4,760 with an entity term. It has 9
components, 8 of them isolated concepts. A second run of the tool on the same stack imports nothing and checks again.

| Step | Seconds |
|---|---:|
| export | 0.051 |
| supergraph | 0.017 |
| detection | 0.139 |
| lineage | 0.001 |
| health | 0.116 |
| write | 0.068 |

The analytics process peaked at 87 MiB of resident memory. On the reference corpus, a run is a fraction of a second.
No run time limit is set, as PL-54 decided.

The tests grow the latent layer on the developer's machine, and the stack grows it in Linux images. The two graphs are
not identical: a few concepts differ by one to three member chunks, and related weights by about 1e-4, from the
engine's floating-point arithmetic on the two platforms (M1 pins its reference run per image). Every count is equal.
That is why the stack's run has 18 level-1 communities where the host's test has 17, and 4,760 entity edges where it has
4,757.

## One batch at a time

`tests/test_analytics_levels.py` (marker `parity`) extracts and resolves every batch of the reference fixture, then
grows both layers one batch at a time, with a run after each epoch, so consecutive runs are one batch apart (05 §10,
stability; PL-53). "Kept" is the share of the previous run's level-1 communities that kept their identifier, counting
continuations, expansions and contractions. "Changed" is the share of the previous run's concepts that are not in their
level-1 community's continuation.

| Epoch | Concepts | Level 1 | Level 2 | Kept | Changed | Level-1 events |
|---:|---:|---:|---:|---:|---:|---|
| 1 | 102 | 11 | 6 | | | 11 births |
| 2 | 172 | 17 | 9 | 0.545 | 0.490 | 5 continuations, 1 expansion, 2 merges, 9 births, 1 death |
| 3 | 237 | 13 | 6 | 0.235 | 0.797 | 2 continuations, 2 expansions, 3 merges, 6 births, 6 deaths |
| 4 | 307 | 14 | 8 | 0.308 | 0.819 | 4 continuations, 2 merges, 1 split, 6 births, 3 deaths |
| 5 | 347 | 15 | 8 | 0.571 | 0.410 | 6 continuations, 1 expansion, 1 contraction, 2 merges, 5 births, 2 deaths |
| 6 | 358 | 16 | 9 | 0.933 | 0.118 | 13 continuations, 1 contraction, 2 births, 1 death |
| 7 | 375 | 16 | 9 | 0.812 | 0.268 | 13 continuations, 1 merge, 2 births |
| 8 | 387 | 17 | 11 | 0.875 | 0.144 | 14 continuations, 3 births, 2 deaths |

Batches 2 to 5 each add 13 to 69 % to the corpus's concepts, and communities merge, die and are born. Batches 6 to 8
add 3 to 5 % each, and 81 to 93 % of the level-1 communities keep their identifiers. All seven lineage events occur.
At level 2, the last three runs keep 8 of 8, 8 of 9 and 8 of 9 of their predecessors' communities.

## The grid for the default

The same test computes, on the eighth epoch's export, the supergraph and both levels for each pair of entity weight
`lambda_ent` and level-2 resolution `resolution_l2`. The semantic weight and the level-1 resolution stay 1. The
starting default is the row marked *.

| `lambda_ent` | `resolution_l2` | Edges | Components (isolated) | Level 1 (largest) | Level 2 (largest) | Modularity, level 2 |
|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.1 | 730 | 20 (19) | 35 (33) | 21 (284) | 0.386 |
| 0 | 0.25 | 730 | 20 (19) | 35 (33) | 23 (117) | 0.665 |
| 0 | 0.5 | 730 | 20 (19) | 35 (33) | 29 (54) | 0.763 |
| 0 | 1 | 730 | 20 (19) | 35 (33) | 35 (33) | 0.774 |
| 0.25 | 0.1 | 5,230 | 9 (8) | 18 (70) | 9 (379) | 0.000 |
| 0.25 | 0.25 | 5,230 | 9 (8) | 18 (70) | 10 (370) | 0.017 |
| 0.25 | 0.5 | 5,230 | 9 (8) | 18 (70) | 13 (161) | 0.393 |
| 0.25 | 1 | 5,230 | 9 (8) | 18 (70) | 18 (70) | 0.450 |
| 0.5 | 0.1 | 5,230 | 9 (8) | 17 (83) | 9 (379) | 0.000 |
| **0.5** | **0.25** * | 5,230 | 9 (8) | 17 (83) | 11 (364) | 0.028 |
| 0.5 | 0.5 | 5,230 | 9 (8) | 17 (83) | 13 (165) | 0.382 |
| 0.5 | 1 | 5,230 | 9 (8) | 17 (83) | 17 (83) | 0.443 |
| 1 | 0.1 | 5,230 | 9 (8) | 19 (81) | 10 (374) | 0.012 |
| 1 | 0.25 | 5,230 | 9 (8) | 19 (81) | 11 (366) | 0.026 |
| 1 | 0.5 | 5,230 | 9 (8) | 19 (81) | 14 (161) | 0.389 |
| 1 | 1 | 5,230 | 9 (8) | 19 (81) | 19 (81) | 0.443 |
| 2 | 0.1 | 5,230 | 9 (8) | 19 (88) | 10 (370) | 0.015 |
| 2 | 0.25 | 5,230 | 9 (8) | 19 (88) | 12 (362) | 0.031 |
| 2 | 0.5 | 5,230 | 9 (8) | 19 (88) | 14 (161) | 0.386 |
| 2 | 1 | 5,230 | 9 (8) | 19 (88) | 19 (88) | 0.441 |

What the grid shows:
- **The entity term joins the corpus.** Without it, the supergraph is the 730 related pairs, with 20 components and 19
  isolated concepts, and level 1 has 35 communities, many of one concept. Any positive entity weight adds about 4,500
  pairs. The supergraph then has 9 components, and level 1 has 17 to 19 communities, whatever the weight from 0.25
  to 2.
- **The level-2 resolution decides the top of the map.** At 0.1 and 0.25, level 2 holds 362 to 379 of the 387
  concepts in one community: one circle with a few small ones beside it. At 1, level 2 repeats level 1. At 0.5,
  level 2 has 13 or 14 communities, the largest with 161 to 165 concepts.
- **Recommendation:** entity weight 0.5 and level-2 resolution 0.5, which keeps the starting entity weight and gives
  17 level-1 and 13 level-2 communities. The values remain uncalibrated: the calibration is Stage 5's.

## Resilience

`tests/test_dual_pipeline.py`, first test, now binds the analytics profile and runs two analytics workers beside those
of the graph and entity processes. Each process is stopped once: the sealer before its commit, the scheduler in the
middle of a pass, the resolver and the structural build inside their write transactions, and now a run inside its
write, whichever epoch it reached. Another worker of the same process then runs the job. The test ends as an
undisturbed run ends (PL-53): the graph's counts and rows as before, every job `succeeded`, one succeeded run on the
third and last epoch, and every active concept in one of its level-1 communities. The number of runs depends on timing
and is not compared.

## Stage review

A correctness review and an over-engineering audit read the whole stage on this branch before the gate's last run.
Neither found a must-fix.

**Correctness review**
- *The per-batch test built the structural layer through batch 8 before its first run* (should-fix). Its runs then saw
  the co-mention links of later batches, so consecutive runs were not one batch apart. Fixed: the test now extracts and
  resolves every batch first, then builds the structural layer one batch at a time in step with the latent layer. The
  table [above](#one-batch-at-a-time) comes from the fixed test.
- *The detection library holds the interpreter lock* (should-fix). Measured: a detection of 25.8 s on a generated
  graph stopped a thread that beat every 50 ms for 19 s. The worker's heartbeat is such a thread, so a detection longer
  than the job type's lease would lose the job. On the reference corpus a detection takes 0.14 s. Recorded in 05 §9
  (PL-71): Stage 5 measures detection on its corpora and, before a detection nears the lease, runs it in a child
  process or sets the lease. A `ponytail:` comment marks the call.
- *A late attempt could reopen a completed run* (nit). Opening a run's row by its job also matched a `succeeded` row.
  It now matches a `running` or `failed` row only, and an attempt that finds the row succeeded stops as on a lost
  lease (PL-71). A test proves it; the mutant without the condition fails that test.
- *The stability evidence is weak* (nit). 05 §10 asks for the continuation share after one added batch to be
  reported, and sets no threshold. The share is evidence for the warm start, not a pass: it is 0.24 to 0.57 after
  batches 2 to 5, which each add 13 to 69 % of the concepts, and 0.81 to 0.93 after the last three. What is tested is the other half of
  the row: a run on an unchanged graph continues every community.
- *Three statements in the documents* (nits). 05 §7.2 step 2 now reads the newest epoch and checks for an existing run
  before the export, as the handler does (PL-71). Plan decision 3 states PL-66's rule: `analytics` is fixed from the
  corpus's first run job, and `analytics:run` is `conflict` while a campaign is open. The README's stage row no longer
  says "in progress".

**Over-engineering audit**

Applied:
- one `groups` function in `detect.py` gives a partition's parts to the run, the health report and the tests;
- the tests load the demo profile with `profile_set`;
- the coordinator's `operator_run` lost a branch for an unbound profile, which the API refuses before the call;
- the supergraph's weights are one comprehension, without a separate case for a zero entity weight;
- `Export.through` is gone: nothing read it;
- `demo.py` reads the peak memory from the run's metrics, not from the container's process table;
- the tests reuse `health.graph`, one `claim_run` helper and one cycle constant; a repeated test half and a type alias
  are gone.

Kept, with reasons:
- the planted-row contract tests (`tests/test_analytics_contracts.py`). The handler writes those rows now, but the
  tests plant what no run of the reference corpus produces (every run pruned, redirects), and they are 05 §10's
  contract row.
- the coordinator's table of kinds fixed after their first job (`FIXED`) with its one row. WP7.1 adds `passport`.

## Carried to the owner

- **The default analytics profile: decided.** The owner picked the row with level-2 resolution 0.5 of
  [the grid](#the-grid-for-the-default) at the Stage 7 gate (2026-12-08; PL-77); it is the registered default that
  Stage 9 builds the map on.
- **The detection library's licence: decided.** Only `leidenalg` (GPL-3.0-or-later) has all four properties
  ([stage6-library-check](stage6-library-check.md)). The owner accepted its licence on 2026-12-08 (PL-72), so PR #136
  may merge.
- **Merge order.** PRs #131 to #137 come before this one, in that order.
