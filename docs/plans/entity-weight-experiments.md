# Entity weight in the multilingual map: pre-registered experiments (issue #272)

**Status: run, keep 0** ([report](../reports/entity-weight-experiments.md)). E0, E1 and the verdict ran at `1ba28e8`. No
weight passed the screen, so nothing was confirmed and E3 was not loaded. The rest of this file is the plan as it stood
before the run, except one pin: PL-124 (#276) later added `max_share_l2` 0.5 to the `multilingual` profile, so the
design sets it back to null (`"analytics"`, under the arms' values), the profile the run read. This plan, the harness
`tools/topology` and its `design-entity.json` fix every rule before any grid point with an entity weight is read. No
rule changes after a result. A change to a rule after a result is a new revision of this file, with the reason. The
experiments follow [#260's](multilingual-topology-experiments.md)
([report](../reports/multilingual-topology-experiments.md)), whose product profile they start from.

## Question

The `multilingual` analytics profile (05 §3.1, PL-121) sets `lambda_ent` to 0, so the map's two levels group concepts
by meaning alone. Does a **small** entity weight, with the resolutions moved to suit it, make concepts that share
entities fall together more often? It must not merge level 2 or move the grouping from topic to language.

The answer is yes or no on three values of the `multilingual` profile: `lambda_ent`, `resolution_l1` and
`resolution_l2`. Nothing else changes: no product code, no growth profile, no engine arithmetic.

## What is known before any run

**#260 never tried a small weight.** Its smallest non-zero `lambda_ent` was 0.25. On the saved seed-42 graphs, read
at today's profile:

| Graph | Concepts | Entity edges per concept | Entity weight ÷ semantic weight at λ = 1 |
|---|---:|---:|---:|
| Qwen3, CAL | 245 | 82 | 7.4 |
| Gemini, CAL | 328 | 67 | 6.8 |
| Qwen3, VAL | 186 | 67 | 7.2 |
| Gemini, VAL | 174 | 53 | 6.7 |

At 0.25 the entity term therefore carried about 65 % of all edge weight. Qwen3's level 2 fell from 6 communities to 3
and its topic agreement there from 0.64 to 0.49. A tenth of the weight is λ ≈ 0.016. The ratio is steady across both
models and both set sizes, so a weight chosen on one may transfer.

**#260 moved the resolutions only at weight 0.** A second term changes the resolution the semantic graph effectively
gets. With an entity share `s` of the weight, the change is undone near `resolution_l1` ≈ 2 − s and `resolution_l2` ≈
0.25 + 0.75·s. The grid therefore varies the weight and both resolutions together.

**Today's map already keeps entity-sharing concepts together.** Its held-out entity cohesion (below) is about 0.31 at
both levels on Qwen3's CAL graph, so the room for a gain may be small. *Keep 0* is a likely and valid result.

## Measures

The harness adds these markers to every panel of a labelled set (`topology.panel`):

- **`entity_share`:** the entity terms' part of the supergraph's summed weight.
- **`entity_cohesion_l1`, `entity_cohesion_l2`**, held out:
  1. A graph's bridging entities are split in two halves. They are dealt in turn in order of their chunk count, ties
     by a hash of the identifier, so rare and common entities split evenly.
  2. For each half, both levels are detected with the mention term read from that half only (same weight,
     resolutions and Leiden seed).
  3. The partition is scored by modularity on the graph of the *other* half's entity term. Every concept is a node;
     a graph without weight scores 0.
  4. The marker is the mean over the two halves.

  The score is counted on entities the weight never saw, so it cannot rise just because the weight was added. A
  half's term keeps the full term's scale, since the formula divides by the concepts' entity counts. At weight 0 both
  partitions are the map's own.
- **`cross_chunk_cohesion_l1`, `cross_chunk_cohesion_l2`** (a diagnostic in no rule): the same partitions, scored on
  held-out graphs that count an entity for two concepts only through chunks that are not members of both. It shows
  whether a gain joins different parts of a topic, or only concepts that already share chunks.

The halves and their scoring graphs are built once per saved graph; every grid point reuses them.

## Rules (`tools/topology/design-entity.json`, `rule.entity`)

**Pairing.** The *base* is weight 0 at resolutions 2 and 0.25, today's profile, on the same saved graph. Every
comparison is between two maps of one graph and one growth seed (42, 7, 1234), so growth noise cancels.

**`holds(point, base)`** (`verdict.holds`):

1. Every part of `verdict.ready` that the base passes, the point passes. These are #260's absolute floors, the
   grouping by topic, the set's level-2 range, the primary bounds with the base as reference, and the guards. A part
   the base fails cannot fail the point.
2. Each level's `AMI_t` falls by at most 0.02 (`topic`).
3. Each level's `AMI_t − AMI_l` falls by at most 0.02 (`balance`). Entity keys rarely cross languages, so a map that
   drifted toward language would otherwise score well on the halves.
4. Level 2 keeps at least the base's number of communities.
5. Each level's entity cohesion falls by at most 0.005 (`cohesion`).

**Score and gain** (`verdict.gain`):

- `score` is the mean of the two levels' entity cohesion.
- `gain` is the point's score less the highest score among the same graph's weight-0 points that hold. The base is
  one of them.

So a gain that a resolution change alone gives does not count, and a weight-0 map that fails the rules never sets the
bar.

**Screen** (`verdict.pick_entity`), on the seed-42 grids of Qwen3's and Gemini's CAL graphs. A candidate has a weight
above 0 and:

- holds on both graphs;
- the next larger weight at the same resolutions also holds on both, so the pick does not sit on the edge of a
  collapse;
- its gain on Qwen3's graph is at least 0.02.

The pick is the highest gain. Within 0.005 of it the smaller weight wins, then the resolutions nearer today's. No
candidate means **keep 0**, and nothing is confirmed.

**Confirmation** (`verdict.confirm`), the pick against the base on each arm's three seeds:

- rules 1 and 5 at every seed;
- rules 2 and 3 on the median of the paired changes;
- level 2: the median count at least the base's median, and at every seed at least the lesser of the base's count
  less one and the set's number of topics;
- Qwen3 (`decides`): the median gain at least 0.02 and a gain above 0 at every seed;
- Gemini (`guards`): the rules only. It shares the profile and must not be harmed, but it is not the default model.

**Arms judged:**
- Qwen3 on CAL (eight topics), VAL (four topics never used for a choice) and L36 (36 topics, below);
- Gemini on CAL and VAL.

**Adoption** is proposed only when every judged arm passes. It stays open while one is missing (L36), and is refused at
the first that fails. On L36:
- the level-2 range is [8, 70];
- the next larger weight and the weight whose entity share is nearest the CAL pick's are shown, and decide nothing;
- if the pick fails there and the same-share weight passes, the report proposes normalising the entity term by its
  share, as a separate product change.

**The positive control:** λ 0.25 at today's resolutions is expected to fail rule 4, as in #260.

## Stages

| Stage | What runs | Cost |
|---|---|---|
| E0 | the four product arms (`e-qwen3-cal`, `e-gemini-cal`, `e-qwen3-val`, `e-gemini-val`), each `like` #260's product arm with its values frozen, regrown from the saved vectors at three seeds; each seed's graph is kept. Each arm's `expect` holds #260's seed-42 numbers, which it must reproduce | 12 growths on the processor |
| E1 | one grid on each of the 12 graphs (`shape`, `--seed` for 7 and 1234): λ {0, 0.008, 0.016, 0.035, 0.06, 0.1, 0.15, 0.25} × `resolution_l1` {1.5, 2, 2.5} × `resolution_l2` {0.15, 0.25, 0.35, 0.5, 0.7}, 120 points a graph; the entity share runs from 0 to about 65 % | about 1.3 s a point |
| Verdict | `verdict.py design-entity.json <dir>`: the screen, the pick or none, the confirmations | seconds |
| E3 | L36, on the owner's word | one load, no paid call |

The pick changes only analytics values, so its maps are read from the same saved graphs as the base's. No arm is
added after E1, and every result carries one commit and one design hash. E0 to the verdict needs no load and no paid
request: Gemini's vectors are the saved ones.

**E3, L36 (about 28k chunks).** The set is S360's 360 texts plus 24 new topic codes (`t13`–`t36`) × 3 editions × 10
articles, built by `corpus.py` from a spec outside the repository, by S360's criteria. It is loaded as one corpus on a
scratch stack built from develop, with Qwen3 and GLiNER on their servers (`IG_EMBEDDER_URL`, `IG_EXTRACTOR_URL`; PL-122)
and the model stack's default profiles. Then:

1. `topology.py export` writes `l36-qwen3.npz`.
2. `e-qwen3-l36-check` (stack order) recounts the entity layer against the stack's bridging anchors, or stops. Its
   seed-42 concept count is compared with the stack's in the report.
3. `e-qwen3-l36` runs at three seeds, then the same grid on each seed's graph, then the verdict.

## Run-book

In a folder outside the repository holding the full S360 export of both models (`s360-qwen3.npz`, `s360-gemini.npz`)
and #260's two product results (`b-qwen3-static-script-cap-shaped.json`, `p-gemini-static-script-cap-common.json`):

```
topology.py run design-entity.json <dir> <arm>                        # E0, one process per arm
topology.py shape design-entity.json <dir> <arm> [--seed 7 | 1234]    # E1, twelve processes
verdict.py design-entity.json <dir>                                   # the decision
```

Both commands need the graph image's numeric settings (`OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS` and
`MKL_NUM_THREADS` at 1).

## Expected outcomes (recorded before the run; not rules)

- The positive control fails level 2 on both CAL graphs.
- The entity share is near 5 % at λ 0.008 and 10 % at 0.016.
- The most likely result is *keep 0*, or a weight of 0.008–0.016 with `resolution_l2` at 0.35. Cross-chunk cohesion
  is expected to rise less than cohesion.
- Gemini's VAL base may fail the ten largest concepts' floor at some seeds, as in #260. Rule 1 then ignores that part
  for the pick.

## Not covered

- **The name layer and the hub caps** stay as the stack has them: name weight 0, caps 50 and 100.
- **A sparsified or share-normalised entity term** is a product change, proposed only if L36 asks for it.
- **Gemini at scale:** E3 loads Qwen3 only.
- **The warm start between runs:** the harness detects cold. An adoption is checked once live on a fresh corpus, in
  its own PR.
