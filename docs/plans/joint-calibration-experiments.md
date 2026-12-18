# The extractor's threshold and the entity weight, picked together: pre-registered experiments (issue #278)

**Status: run, keep 0.5 and 0** ([report](../reports/joint-calibration-experiments.md)). Stages 0, 2 and 3 and the
probe ran at `2a1ca2a`. No pair of threshold and weight is a candidate, so the hold-out, scale and guard had nothing to
confirm. The probe's trigger fired (issue #280). The rest of this file is the plan as it stood before the run, plus
one run-book line on the reference file the borrowed corpus needs. This plan, the harness `tools/topology`
(`topology.py`, `entity_layer.py`, `joint.py`, `extraction.py`) and `design-joint.json` fix every rule before any
result of this round exists. A rule changed after a result is a new revision of this file, with the reason.

## Question

The multilingual map gives entities no weight (`lambda_ent` 0, [PL-123](../ssd/traceability-matrix.md)), and the
multilingual extractor keeps every span scored 0.5 or more. Can entities carry a weight, at the extractor threshold
that suits them, with communities that still follow the topic and not the language, and without a level-2 community
taking most of the map? Three things are settled together, so that they agree:

1. **The extractor's confidence threshold** (`threshold` of the `multilingual` extractor profile), 0.5 in every
   round so far. A higher one may give cleaner entities for a weight to rest on.
2. **The entity weight** (`lambda_ent` of the `multilingual` analytics profile), 0 today.
3. **The growth rule's script means** (R-12 of PR #277). They were fitted once on the calibration topics; on every
   other set measured they leave each script's centred vectors a common direction of norm about 0.27, against 0.005
   on the calibration set. This round probes it and decides nothing about it.

"Keep 0.5 and 0" is a valid result.

## What is known before any run

| Round | Result | Not tested |
|---|---|---|
| #260 ([report](../reports/multilingual-topology-experiments.md)) | centring by script, 1,000-row batches; `lambda_ent` 0 because 0.25 merged level 2 | weights under 0.25; any threshold but 0.5 |
| #272 ([report](../reports/entity-weight-experiments.md)) | weights 0.008 to 0.25: the best gain 0.013 against a bar of 0.02, so 0 kept | the share bound, which came after it (its grid ran with `max_share_l2` off); a threshold; more than 12 topics |
| #276 ([report](../reports/domain-balance-experiments.md)) | `max_share_l2` 0.5: level 2 searched upward until no domain holds over half | script means fitted on the corpus itself (R-12) |

Found in the code and the specification:

- **Every link keeps its score.** A chunk's mention link stores the extractor's score (`graph.chunk_entities`), and
  the harness recounts the entity layer from the links. The extractor keeps spans greedily by descending score, so
  a threshold's links should be a lower threshold's filtered by score (control 3 checks it on the server). One load
  at 0.3 then gives every threshold from 0.3 to 0.9.
- **No product change is needed to load at 0.3.** The coordinator registers any extractor profile and a corpus binds
  it; the entity worker serves it, since the threshold is read per job and is not in its model key.
- **Each entity's label** is readable through `entity_api.entities_v1`. A form that is only a number never becomes
  an entity (the `exact` resolution profile's `numeric_forms` is off); other date forms can.
- **The entity term grows with concept size.** Its numerator sums chunk counts, its denominator counts distinct
  entities (05 §3, `ig_analytics.supergraph`).
- **Caps that follow the corpus are specified, not registered.** 04 §3.2 gives a `corpus_relative` mode; only the
  `absolute` profile (50 and 100) exists, and G-3 leaves its scaling "open for a profile that weighs entities".

## Data: one load

**Corpus L36.** 36 topics × 3 editions (English, Ukrainian, Russian) × 10 articles from public pages
(`tools/topology/corpus.py`, its spec outside the repository; topics are known by code only), about 28 thousand
chunks. t01–t12 are the 360 articles of #260 and #272, reused as they are; t13–t36 are new.

**Load.** One Compose project of its own, from this round's branch, on the remote Qwen3 embeddings server and the
remote multilingual extractor, with no chat key. An extractor profile `multilingual` at `threshold` 0.3, registered
through `POST /v1/profiles` and bound to this corpus only through `PUT /v1/corpora/{id}`; every other value is the
`multilingual` profile's. No paid call and no local GPU. A text the servers' route refuses loses its document; the
load's record lists it, and a topic and language left under 8 articles gets a replacement through the spec.

**Sets.** Each is grown as a corpus of its own under today's growth profile. A Cyrillic twin holds the Ukrainian and
Russian documents of its set only.

| Set | Topics | Role | Cyrillic twin |
|---|---|---|---|
| `cal` | t01–t08 | selection: gain required | `cal-cyr`: gain of 0 or more |
| `dev` | t13–t24 | selection: gain required; topic and balance may not fall; new to every round | `dev-cyr`: the same, gain of 0 or more |
| `test` | t25–t36 | hold-out, read only after the pick is fixed: gain required | `test-cyr`: gain of 0 or more |
| `val` | t09–t12 | a small corpus: no harm only | none |
| `l36` | t01–t36 | scale: no harm, and the entity term must not vanish | `l36-cyr`: the same |

Level-2 ranges of *multilingual-ready*: `cal` [3, 25], `val` [2, 15], `l36` [8, 70] as in #272; `dev` and `test`
[4, 35]; a twin takes its set's. The Gemini guard reads #272's graphs of `cal` and `val` (`g-cal`, `g-val`).

**Arms** (`design-joint.json`): every arm is `like` #260's product arm of its embedder, so it grows under the frozen
values the live growth profile holds, and is centred by that profile's stored script means (`means:
"profile:<name>"`), as the stack centres: the export records each row's script by the stack's own rule
(`ig_common.centring.script`), so a chunk with no letters, or of a script without a mean, takes the average of the
script means here too. #260's Gemini exports, which the guard reads, record no scripts: there such a chunk takes the
Latin mean, as in #272's graphs the guard reproduces. The probe's arms centre by their own set's means, whole (`own`)
or of its first 1,000 rows in the interleaved order (`first`); a script with no rows there has no mean of its own,
and its rows take the average of the script means, as the stack would. Seeds 42, 7 and 1234; 1,000-row batches.

## Controls, before any result is read

Controls 1 and 2, and the placing of links on Gemini's rows, compare the text hashes both sides hold and list the
documents left out (`joint.py compare`, `joint.py borrow`).

1. **Vectors.** The reused articles' vectors match #260's export: the lowest cosine at least 0.9999.
2. **Links.** Kept at 0.5, at least 98 % of the reused chunks have as many mention links as #260's load. Not all:
   that load ran the extractor in the stack, this one on a remote server, so a score at the boundary may move.
3. **Filter equals extraction.** 200 sampled texts asked again at 0.5 and at 0.7 give the 0.3 spans scored at or above
   the threshold; a span apart counts only when its score is more than 0.001 from the threshold
   (`extraction.py same`).
4. **The stack's growth.** The arm `j-qwen3-l36-check` grows the whole corpus in the stack's batches and must give
   the stack's numbers at seed 42, as #260's stack checks did: concepts, related pairs, memberships, isolated
   concepts, components and entity edges, committed as its `expect` after the load and before any stage.
5. **The stack's entity layer.** On the whole corpus, the layer recounted at the stack's caps holds the stack's
   bridging entities with their specificity (`same_as_stack`, which `run` applies).

The Gemini guard's arms must reproduce #272's graphs (their `expect`: concepts, related pairs, memberships). Control 3
passes when no span apart lies beyond the boundary at either threshold; a text the route refuses at a threshold is
counted there, not compared. A control that fails stops the round before any stage is read; the report names it, and
what follows is a revision of this plan. `joint.py` runs no stage until controls 1 to 3 have passed (`compare.json`,
`same.json`), the stack check holds its `expect` and reproduced it, and every guard arm whose result is there
reproduced #272's graph (`joint.controls`).

## Measures

- **A point holds** against the base over a set's three seeds (`verdict.holds`, as #272 and #276 read it):
  1. every part of *multilingual-ready* the base passes, at every seed;
  2. each level's topic agreement, median change within 0.02;
  3. each level's topic-over-language balance (`AMI_t` − `AMI_l`), median change within 0.02;
  4. level 2 keeps its communities (the median count, and a floor at every seed);
  5. each level's held-out entity cohesion falls by no more than the threshold's cohesion tolerance at any seed;
  6. no level-2 community holds over half the memberships at any seed, where the base meets that.
- **Base**: weight 0 at today's resolutions (2 and 0.25) at the point's threshold, on the same graph; at weight 0 the
  map does not read the threshold, only its held-out halves do.
- **Held-out cohesion** is #272's (the bridging entities dealt into two halves; each half's map detected with its own
  term at the point's weight, and scored by modularity on the other half's), read at the point's own threshold. One
  change: a half's level 2 is detected at the `resolution_l2` the map kept, with no share search of its own, so that
  both halves and the map have level 2 at one scale. With the bound off this is #272's measure unchanged.
- **Score**: the mean of the two levels' held-out cohesion. **Gain**: a point's score less its own map's score at
  weight 0. **Strength**: the lower median gain of `cal` and `dev`, over the threshold's gain tolerance; each
  threshold has its own halves, and strength is how gains are compared across thresholds.
- **Entity share**: the entity term's part of the supergraph's edge weight at a point; it compares the size of a
  weight across thresholds.
- **The card** (`entity_layer.card`), per graph and threshold, at weight 1: each term's topic precision (the share of
  its weight between concepts of one majority topic); the share of concepts with an entity edge; the entity weight
  between concepts of different majority languages, of the same topic and of others; the entities over the hub cap
  and whether their chunks lie in one topic (at least 80 % of them); link purity by score band (the share of an
  entity's other links in the link's own topic); per label, its share of the bridging links, their purity and the
  term its own links alone would give; each term's incident weight against concept size (rank correlation and
  log-log slope), and the ratio of their means.

## Stages, each fixed before it is read

Every graph is grown first; a growth reads no entity and no weight. The grids are `topology.py shape --grid` on every
seed's saved graph; a run adds only the points a grid file lacks, all from one design and commit.

### Stage 0: noise (`joint.py noise`)

On `cal`, `dev` and `dev-cyr` only, so nothing under test and no hold-out is read: the base map at 16 detection seeds,
scored on every threshold's halves (grid `noise`).

- **Gain tolerance**, per threshold: the 95th percentile, over 10,000 draws, of the median over a set's three graphs
  of the score's difference between two detection seeds; the larger of `cal` and `dev`; at least 0.01. This is the
  null spread of the statistic stage 3 judges.
- **Cohesion tolerance** (rule 5), per threshold: the 95th percentile of a level's difference between two seeds on
  one graph, the largest over the levels and over `cal` and `dev`; at least 0.005. Rule 5 is read seed by seed, and #273's review
  found 0.005 inside that noise.
- **Fall tolerance**, per set (`dev`, `dev-cyr`): as the gain tolerance, for each level's topic agreement and balance,
  the largest; at most 0.02. A change smaller than two identical runs differ by is not a fall.

### Stage 2: threshold shortlist (`joint.py shortlist`)

Thresholds 0.3 to 0.9 by 0.1. The stage excludes and ranks; it reads no hold-out and picks nothing.

- **Out on a collapse**: on the public check, F1 on Ukrainian or on Russian below 0.75 of the F1 at 0.5. The check is
  1,000 labelled sentences of each of Ukrainian, Russian and English (WikiANN's test parts; person, organisation,
  location; exact character spans), each asked once at 0.3 with the profile's seven labels (`extraction.py check`).
- **Out on a starved layer**: on `dev` or `dev-cyr`, the median share of concepts with an entity edge below 0.75 of
  its value at 0.5.
- **Ranked** by the entity term's topic precision, the lower of `dev`'s and `dev-cyr`'s medians; a tie to the
  threshold nearer 0.5.

The shortlist is 0.5 and the two best other thresholds. Reported beside it: precision and recall per threshold, link
purity by band, and the cross-language weight split into same-topic and other-topic.

### Stage 3: threshold and weight together (`joint.py decide`)

Today's profile with the bound on, at today's resolutions, on three seeds of `cal`, `dev`, `cal-cyr` and `dev-cyr`
(grid `joint`).

**Grid.** The shortlist × `lambda_ent` {0, 0.035, 0.06, 0.1, 0.15, 0.25, 0.4}. Where 0.4 leaves the median entity share
on `cal` under 0.6 (the top of #272's range), a threshold's list goes on by doubling (0.8, 1.6, …) until the share
reaches 0.6 or the weight 6.4, so that every threshold is tried over the same range of influence; a threshold still
under 0.6 at 6.4 is reported `short` and judged on the weights tried; `decide` names the weight each
threshold still needs.

| Step | Rule |
|---|---|
| Candidate | a weight above 0 that holds (rules 1–6) on `cal`, `dev` and both twins; whose topic agreement and balance at both levels, on `dev` and `dev-cyr`, are not below the base's by more than the set's fall tolerance; with a median gain of at least the threshold's gain tolerance on `cal` and `dev`, and of 0 or more on each twin |
| Pick | among the candidates within 75 % of the best strength: the higher balance change (the mean over `dev`, `dev-cyr` and both levels; equal within the larger fall tolerance), then the smaller entity share on `cal`, then the higher strength, then the threshold nearer 0.5. No candidate: keep 0.5 and 0 |
| Refinement | at the pick's threshold and weight, one step of each resolution (`resolution_l1` 1.5 and 2.5, `resolution_l2` 0.15 and 0.35), each against today's map and gaining over its own weight-0 map. A neighbour replaces today's resolutions only when it is a candidate and, on `cal` and `dev`, both its gain and its score exceed the unrefined pick's by more than the gain tolerance; of several, the one whose smallest rise (of gain and score, on `cal` and `dev`) is largest |
| Hold-out | `test`: holds, median gain at least the tolerance. `test-cyr`: holds, gain 0 or more. `val`: holds |
| Scale | `l36` and `l36-cyr` hold, and the entity share at the pick is at least 0.75 of `cal`'s (`cal-cyr`'s) at the same values. Below that, the values are not proposed without a decision on the hub caps |
| Guard | Gemini's `cal` and `val` graphs with this load's links (borrowed by text hash): holds. A failure holds the values back; it does not move the pick |

The hold-out, scale and guard sets read the grid `check` at the pick and its bases, after the pick is fixed.

Diagnostics that decide nothing: the gain at the pick's neighbouring weights; the pick's gain scored on the 0.5
halves (grid `diagnostic`, `held_threshold` 0.5), which compares with #272; weight 0.25 at 0.5 with the bound off,
which merged level 2 in #272.

### Stage 1, reduced: a probe of the growth rule (R-12), read last

Twelve growths on `dev` and `dev-cyr` (three seeds each of `own` and `first`), against today's stored means.
Reported, deciding nothing: with the bound off (grid `off`), the largest level-2 community's share, and from the
arms' panels the mean cosine, the concepts, the ten largest concepts' share, topic agreement and balance; and the
pick's rules 1–6 on both arms' graphs (grid `check`).

With no pick, the probe reads the shares alone, at weight 0.

**Trigger for a round of its own**, on the saved exports and with no new load: on `dev` or `dev-cyr` the largest share
falls under `own` by at least 0.05 and by more than `cal`'s range over its seeds, or the pick fails its rules on either
arm's graphs. That round would add what a first-batch rule still needs: a script that arrives later, and blocked
orders.

### Read-out on scale and on the label set

L36 makes the corpus wider (more topics, the same 30 articles each), not deeper. The read-out says what this corpus
can measure; a change of formula is proposed only where a measurement supports it.

| Question | Measured |
|---|---|
| Does the cap of 50 remove the entities a topic turns on, or the general ones? | the card on `l36` against `cal` per shortlisted threshold: entities and links over the cap, and whether their chunks lie in one topic |
| Would caps that follow the corpus keep the term alive? | the pick and its base under `max_degree` ⌊√N⌋ and 2⌊√N⌋ (grid `scaled`) on `cal`, `dev` and `l36`: the rules, the gain and the entity share; the evidence G-3 asks for, which does not lift the scale gate |
| Does the entity term grow faster than the semantic term with concept size? | each term's incident weight against member count, per set |
| Would one number transfer better than a raw weight? | per set and threshold, the ratio of the two terms' mean incident weights, and the pick restated in it: a ratio steady where the entity share is not supports a self-normalised weight; a steady share supports the raw one |
| Which labels hold topics together, and which blur them? | per label on `dev` at the shortlisted thresholds: its share of the bridging links, their purity, its own term's topic precision and weight |
| What does a wider corpus do to the latent layer and level 2? | from the arms' panels on `cal` and `l36`: mean path, giant share, level-2 count and largest share against the topic count |

## What is proposed

| Result | Proposal |
|---|---|
| The pick passes with a threshold other than 0.5 | the `multilingual` extractor's `threshold`, as a new profile version for new corpora |
| The pick passes, and the scale gate and the guard pass | the analytics values in `multilingual`, as a new profile version |
| The pick passes, the scale gate fails | the values wait for a decision on the hub caps, the scaled-caps evidence beside it |
| The pick passes, the guard fails | the values wait; the report proposes binding the analytics profile per embedder |
| The probe's trigger fires | an issue for the R-12 round |
| A read-out supports a change of formula | an issue naming the measurement; nothing is built here |

A values PR ends with one live check: a fresh mixed corpus loaded in several steps on a stack from its branch, so
that the warm start and paced growth are covered.

## Run-book

The working directory holds the exports and every result; it stays outside the repository. Every command after step 2
runs from one pushed commit with the tree unmodified: `provenance` records both, `shape` refuses to add points to a
grid file of another design or commit, and a file keeps the mark of a modified tree once it has one. A grid is `topology.py shape design-joint.json <dir> <arm> --seed S --grid NAME
--where KEY=V1,V2 ...`, once per seed (42, 7, 1234); `--where` replaces the grid's lists, and a point the file holds
is not computed again.

1. Build t13–t36 (`corpus.py`), load L36 with the 0.3 profile, export it with its texts (`topology.py export ...
   --texts`) as `l36-qwen3.npz`; place its links on #260's Gemini export (`joint.py borrow`, `s360b-gemini.npz`).
   `run` also loads the reference embedder's vectors of an arm's corpus: `s360b-qwen3.npz` is #260's Qwen3 export of
   the same 360 documents, of which a frozen arm reads only the batch bounds.
2. Controls 1–3 (`joint.py compare design-joint.json <old> <new> <dir>/compare.json`, `extraction.py same
   design-joint.json <texts> <dir>/same.json`); commit the stack check's `expect` and push.
3. The two source arms' results are copied from #260's run: every `j-*` arm takes its frozen values from them, and
   they are never run here (`run` would grow them again on this corpus). Then `topology.py run design-joint.json
   <dir> <arm>`, one process per arm, for the stack check (controls 4 and 5) and every `j-*` arm, each named.
4. Stage 0: grid `noise` on `j-qwen3-cal`, `j-qwen3-dev` and `j-qwen3-dev-cyr`; `joint.py noise design-joint.json
   <dir>`.
5. Stage 2: `extraction.py fetch <sentences>` and `extraction.py check design-joint.json <sentences>
   <dir>/extraction.json`; `joint.py shortlist design-joint.json <dir>`.
6. Stage 3: grid `joint` with `--where threshold=<the shortlist>` on the four selection arms; `joint.py decide
   design-joint.json <dir>`. While `extend` names a weight, the grid is run again with `--where threshold=T
   lambda_ent=<the list with it>`; while the refinement's `need` names neighbours, with `--where threshold=T
   lambda_ent=0,W` and the neighbour's resolution; then `decide` again.
7. After the pick is fixed: grid `check` on `j-qwen3-test`, `j-qwen3-test-cyr`, `j-qwen3-val`, `j-qwen3-l36`,
   `j-qwen3-l36-cyr`, both `j-gemini-*` arms and the four probe arms, with `--where threshold=T lambda_ent=0,W` and,
   for a refined pick, both resolutions; grid `off` with `--where threshold=T` (0.5 with no pick) on `j-qwen3-cal`,
   `j-qwen3-dev`, `j-qwen3-dev-cyr` and the probe arms; `joint.py decide` again, which reads them.
8. The read-out: grid `scaled` at the pick and its base on `j-qwen3-cal`, `j-qwen3-dev` and `j-qwen3-l36`; grid
   `diagnostic` at the pick on the selection arms; grid `off` with `--where threshold=0.5 lambda_ent=0,0.25` on
   `j-qwen3-cal` (the positive control); the cards and panels the grids already hold; then the report.

## Expected outcomes (recorded before the run; not rules)

- **Threshold**: the shortlist is likely 0.5, 0.6 and 0.7; 0.9 should fall to the collapse rule. The public check
  guards against a collapse only: F1 on three labels says nothing of the profile's other four, and it is not a
  measure of the extractor's quality; topic precision on the corpus ranks.
- **Weight**: under the bound, the level-2 merge that refused the larger weights in #272 should not recur, so a pick
  between 0.06 and 0.15 at 0.5 is possible, and a larger raw weight at a higher threshold. The entity term is mostly
  keyed inside one script, so topic and balance may be what a larger weight fails. "Keep 0" remains valid.
- **Scale**: the cap of 50 likely drops more entities on the large set; whether the term keeps 0.75 of its share
  there is not known.
- **Labels**: date forms that are not plain numbers are the likeliest to link unrelated topics.
- **Growth rule**: `own` should lower the largest share on topics the means never saw; whether one batch gets close
  is not known.

## Not covered

- **Depth.** No subject here has more than 30 articles, so how the formulas behave on a corpus ten to fifty times
  deeper stays a hypothesis; the read-out gives its within-graph evidence only.
- A change of the supergraph's formula, the caps, the peer count or the share bound; the full R-12 comparison and its
  product change; resolutions beyond one step at the pick; labels as a lever (a threshold per label, a label
  dropped), the resolution profile and the name layer's weight; Gemini at scale (L36 is loaded for Qwen3 only).
