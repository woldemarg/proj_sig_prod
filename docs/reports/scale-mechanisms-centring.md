# Online centring by script, in the harness: results (issue #295)

Question ([plan](../plans/scale-mechanisms.md), S1.4a): may a growth run learn each script's mean over its first `N`
rows, freeze it and move the concepts it has grown with it, where today every batch is centred on the profile's
means? Every rule number was fixed in `tools/topology/design-centring.json` on 2026-12-18, before the first arm of
this run was grown, and its arms the same day, before the first online arm. The decision, the 42 online arms (one
grown twice) and the reproduce control's regrowth carry one commit (`5700429`), one design hash (`cfe239ea…`) and an
unmodified tree, under numpy 2.6.0rc1, scipy 1.18.1, scikit-learn 1.9.1, igraph 1.0.0 and leidenalg 0.12.0. The 14
baselines reused from #282 (`profile`, `own` and `refit-2000`) carry #282's commit and design, under numpy 2.4.6,
scipy 1.18.0 and scikit-learn 1.9.0. Of the four `profile` arms grown here, one (and several `profile` grain grids)
ran at `5700429`'s tree before a rebase, and three at the branch's first commit, two of them from a modified tree and
one under that commit's design; one of the two, `cal` blocked, the baseline of a deciding miss, regrown at the
results' commit, gives the same panels at every quarter and seed, the same graph and the same means. No new load, no
paid call, no GPU. Numbers marked **read-out** decide nothing; every rule's numbers on every form, set, order and seed
are in the decision file `scale.py centring` writes, which the tables below summarise.

## Answer

**Online centring leaves S1: the growth keeps the profile's means.** Two forms passed rules 1–3 on `dev` in all three
arrival orders, `online-2000-raw` and `online-6000-scaled`. Each then missed rule 1 on `cal`, a harm set, in one or
two arrival orders, and `online-2000-raw` also on the thin set `l36-cyr`, each at one growth seed: a part of the
readiness check that today's map passes there failed at that seed. No form passed rules 1–3 everywhere, so the plan's decision is `leave` (`scale.py centring`): S1.4b is not built, and the live gate runs
without it.

- **The misses are narrow.** Of the readiness parts the two forms failed on the sets that decide:
  - level 1 over level 2 at 1.43, under the floor of 1.5 that today's map meets exactly at every seed (one more level-2
    community: 10 over 7);
  - the ten largest concepts at 0.294 of the memberships, above today's bound of 0.287;
  - level 2's topic agreement at 0.222, under the floor of 0.25, at one seed of `l36-cyr`.
- **Where the rules read the gain, there is none beyond the noise.** On `l36` with the grain on, `online-6000-scaled`
  raises level 2's topic agreement by 0.027 and `online-2000-raw` by 0.018, against a tolerance of 0.028; the largest
  level-2 share falls by 0.032 and 0.022, against 0.087 (read-out: neither form reached rule 7).
- **Online forms grow more concepts:** on `dev`, 323 to 752 against today's 273 to 492, near the corpus's own means
  (419 to 760). With the grain on, `l36` holds 575 to 644 concepts against 470 to 512.

**How firm the exit is.** At three growth seeds the run is inconclusive rather than evidence of harm. The owner
accepted `leave` on these facts on 2026-12-19 (#303's review):

1. **The deciding floor does not separate the forms from today's map.** On `cal` blocked today's map holds 9/6, 9/6
   and 12/8 communities at levels 1 and 2, exactly 1.5 at every seed; the forms miss with 10/7 at one seed. In
   `cal`'s `topics` order today's map is under the floor at two seeds of three (1.375 and 1.222), so rule 1 excuses
   the forms there. Rules 2–4 take a tolerance from today's seed spread; rule 1's absolute floors take none.
2. **On `cal`, `online-6000-scaled` is today's growth.** The profile's means were fitted on `cal`, and the form never
   freezes there (3,355 Latin and 3,525 Cyrillic rows, under 6,000); its final residual is 0.0053 and 0.0046, the
   corpus's own. Its two misses on `cal` measure how far the readiness read moves between seeds, not the form.
3. **With the grain on (rule 6), the misses are gone.** Under the detection every new corpus gets from S1.2,
   `online-2000-raw` holds rules 1–3 on every Qwen3 set and order, `l36-cyr` included, and `online-6000-scaled` on
   all but `cal` interleaved; on `cal` blocked level 1 over level 2 is 2.3 to 3.3 for today's map and both forms.
   Rules 1–5 are judged with the grain off, as pre-registered.
4. **It cuts the other way too.** Rule 3 reads the difference of the seeds' medians (`scale.py centring`), where the
   plan says "on the same set, order and seed". Seed by seed both forms fail it on `dev` blocked in stage A (+0.079
   and +0.097 at one seed, against a tolerance of 0.057): `leave` one stage earlier, for another reason.

With `leave`, a growing corpus keeps the profile's means, which leave 0.19–0.21 on other topics (PL-130), and grows
fewer concepts: on `dev`, 273 to 492 where the corpus's own means grow 419 to 760. Nothing in S1 follows a corpus's
scripts as it grows.

## Data and controls

#282's saved run (the 36-topic corpus's Qwen3 export, #260's Gemini export) and its `profile`, `own` and `refit-2000`
arms; four `profile` arms #282 lacked were grown here (`blocked` and `topics` on `cal` and `dev-cyr`).

| Set | Rows | Latin | Cyrillic | Other | Role |
|---|---:|---:|---:|---|---|
| `dev` | 7,129 | 3,185 | 3,941 | 3 without letters | stage A, three orders |
| `cal` | 6,883 | 3,355 | 3,525 | 3 without letters | harm, three orders |
| `dev-cyr` | 4,038 | 95 | 3,941 | 2 without letters | harm, three orders |
| `l36` | 23,204 | 10,434 | 12,757 | 11 without letters, 2 CJK | wide (rule 7) |
| `l36-cyr` | 13,121 | 357 | 12,757 | 5 without letters, 2 CJK | thin (rule 5) |
| `g-val` | 2,578 | 1,270 | 1,308 | – | guard (Gemini, keyed by language group: 5 texts without letters count as Latin) |

`N` 6,000 is reached in both scripts only on `l36`; `N` 2,000 on `cal`, `dev` and `l36`. On `l36-cyr` the Latin rows
stay under a quarter of either `N`, as rule 5 asks.

**Controls.** All three passed before any rule was read:

| Control | Result |
|---|---|
| Exports | both hashes are #282's |
| Reproduce | #282's `profile` arm on `dev`, regrown from this design, gives its panels at every quarter and seed, its saved graphs byte for byte and its `s1` grid points, so #282's baselines are reused |
| Repeat | `online-2000-scaled` on `dev`, interleaved, grown twice, gives the same panels and grid |

## Stage A: `dev` in three orders

Eight forms, `N` 2,000 and 6,000 by the four shifts, against `profile` seed by seed. A form goes on when rules 1–3
hold in every order. Rules 4 and 6 are read here too, and decide only at the pick.

| Form | interleaved | blocked | topics | On |
|---|---|---|---|---|
| `online-2000-none` | 1, 4, 6 fail | 4 fails | all hold | no |
| `online-2000-raw` | 4 fails | all hold | all hold | **yes** |
| `online-2000-scaled` | 1, 4 fail | all hold | all hold | no |
| `online-2000-resultant` | 1, 4 fail | all hold | all hold | no |
| `online-6000-none` | all hold | 4 fails | 1, 6 fail | no |
| `online-6000-raw` | 1, 6 fail | all hold | 1, 6 fail | no |
| `online-6000-scaled` | all hold | all hold | all hold | **yes** |
| `online-6000-resultant` | 4 fails | 3, 4 fail | all hold | no |

## Stage B: the harm sets, the wide, the thin and the guard

The two forms that went on, on `cal` and `dev-cyr` in three orders, then `l36`, `l36-cyr` and `g-val` interleaved.
Each cell gives the rules that failed, then level 1's and level 2's topic agreement as the difference between the
form's median over the growth seeds and `profile`'s (Δ; rule 2 reads the median of the seed-by-seed changes, so on
`cal` interleaved and blocked the two signs differ at level 1), and the largest level-2 share's median.

| Cell | `online-2000-raw` | `online-6000-scaled` | `profile`'s share |
|---|---|---|---:|
| `cal` interleaved | all hold; +0.003, +0.013; 0.380 | **1**, 6 fail; +0.004, −0.005; 0.373 | 0.431 |
| `cal` blocked | **1** fails; +0.011, +0.010; 0.360 | **1** fails; +0.004, +0.004; 0.357 | 0.347 |
| `cal` topics | all hold; −0.011, −0.002; 0.414 | all hold; +0.011, +0.015; 0.370 | 0.374 |
| `dev-cyr` interleaved | all hold; +0.006, +0.069; 0.422 | all hold; +0.022, +0.146; 0.328 | 0.415 |
| `dev-cyr` blocked | all hold; +0.076, +0.030; 0.436 | all hold; +0.046, +0.007; 0.422 | 0.326 |
| `dev-cyr` topics | all hold; +0.079, +0.101; 0.377 | all hold; +0.070, +0.055; 0.440 | 0.442 |
| `l36` | all hold; +0.026, +0.005; 0.443 | all hold; +0.017, −0.017; 0.450 | 0.454 |
| `l36-cyr` (thin) | **1**, 4 fail; +0.007, +0.001; 0.470 | 4 fails; +0.015, +0.031; 0.440 | 0.481 |
| `g-val` (guard) | 1, 6 fail; −0.025, −0.003; 0.415 | all hold; −0.012, +0.007; 0.421 | 0.427 |

Rule 1 in bold fails on a set that decides. The guard only keeps a form out of the Gemini profile.

**What failed, seed by seed** (rule 1 reads each part of the readiness check that today's map passes on the cell):

| Form, cell | Part | Form's three seeds | Bound |
|---|---|---|---|
| `online-2000-raw`, `cal` blocked | level 1 over level 2 | 1.43, 1.50, 1.83 | at least 1.5 (today's: 1.50, 1.50, 1.50) |
| `online-6000-scaled`, `cal` blocked | level 1 over level 2 | 1.67, 1.43, 1.50 | at least 1.5 |
| `online-6000-scaled`, `cal` interleaved | the ten largest concepts' share of the memberships | 0.294, 0.254, 0.246 | at most 0.287, today's one-sided bound (today's: 0.257, 0.255, 0.239) |
| `online-2000-raw`, `l36-cyr` | level 2's topic agreement | 0.290, 0.222, 0.306 | at least 0.25 (today's: 0.290, 0.292, 0.288) |
| `online-2000-raw`, `g-val` | the share of concepts of one member | 0.109, 0.087, 0.125 | at most 0.091, today's one-sided bound (today's: 0.052, 0.046, 0.013) |

**Rule 4 (the shift's accuracy)** failed for both forms on `l36-cyr`: the median cosine between a concept's centroid
and its members' mean under the final means fell below today's by more than the tolerance (today's seed range, at
least 0.01); the median angle is 36.9° for each, against today's 34.9°. On `dev` interleaved it failed for
`online-2000-raw` (38.5° against 37.4°).

**Rule 5 (one script only)** held for both forms on `l36-cyr`: level-2 language purity rose by 0.000 for each, against
a tolerance of 0.02, and level 2's topic agreement less its language agreement changed by +0.001 (`online-2000-raw`)
and +0.032 (`online-6000-scaled`), against 0.02.

## Read-outs, deciding nothing

- **Rule 7, read although neither form reached it** (`l36`, interleaved, grain on, median seed):

  | Form | Δ level-2 topic agreement | Fall of the largest level-2 share | Concepts |
  |---|---:|---:|---|
  | `online-2000-raw` | +0.018 | 0.022 | 575, 614, 631 |
  | `online-6000-scaled` | +0.027 | 0.032 | 617, 621, 644 |
  | tolerance (today's seed spread, floors 0.02 and 0.05) | 0.028 | 0.087 | today's: 470, 512, 473 |

- **Concepts on `dev`** (median over the seeds), beside the references the plan names:

  | Order | `profile` | `online-2000-raw` | `online-6000-scaled` | `refit-2000` | `own` |
  |---|---:|---:|---:|---:|---:|
  | interleaved | 273 | 403 | 323 | 373 | 419 |
  | blocked | 360 | 502 | 488 | 482 | 534 |
  | topics | 492 | 752 | 664 | 678 | 760 |

- **The largest level-2 share without the bound** on `dev` (form against `profile`): `online-2000-raw` 0.754 against
  0.825 interleaved, 0.426 against 0.358 blocked, 0.510 against 0.542 by topics; `online-6000-scaled` 0.727, 0.507
  and 0.415.

## Deviations from #295

- **Four shifts, not three.** The plan's form list gained `resultant` in #302's review, so stage A read eight forms.
- **The `none` control.** #295 asked that a `none` arm at an `N` no set reaches equal `profile`. At a finite `N` a
  script's mean moves from its first row, so that cannot hold exactly; a test pins the exact case (no row of a
  prior's script), and the live repeat control replaced it.

## What follows

- **PL-130 records the exit:** the growth keeps the profile's means; S1.4b (#299) is not built; 04 G-8 says so.
- **The live gate (S1.5)** runs without online centring: its arms are `base`, `grain` and `all` at the `eta` values,
  `all` without the means.
- **Issue #280 (the growth rule)**, closed on 2026-12-18, gets this finding as a comment; reopening it is the
  owner's call. The misses are of one seed each on the sets that decide; a second read (more growth seeds, rule 1
  under the grain-on detection, a harm set whose prior is not its own mean), or a refit of a frozen mean at regrow,
  needs a pre-registration of its own.
