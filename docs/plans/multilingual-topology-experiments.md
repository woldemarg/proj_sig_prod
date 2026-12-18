# Multilingual graph topology: pre-registered experiments (issue #260)

**Status: run** (2026-12-16, on the owner's word); the results are in the
[report](../reports/multilingual-topology-experiments.md). This plan, the harness `tools/topology` and its
`design-multilingual.json` fixed every rule before any arm ran; no rule changed after a result. Arms added after the
results (`"stage": "post"`) are labelled post-hoc in the report and decide nothing. A change to a rule after a result
is a new revision of this file, with the reason. The
calibration these experiments extend is
[04 §3.3](../ssd/services/04-graph-ssd.md#33-calibrating-a-growth-profile-for-an-embedding-model); the harness is
#206's ([plan](gemini-topology-experiments.md), [report](../reports/gemini-topology-experiments.md)).

## Question

On a corpus in Ukrainian, Russian and English, which default parameters give a graph whose map groups **by topic, not
by language**, and stays as healthy as the Qwen3 reference? The parameters are:

- the vector transform;
- the growth values;
- the supergraph's values (related peers, `λ_ent`, the entity caps, a name-layer term, the resolutions);
- the batch size `seal.max_chunks` and the concept cap.

The experiments also say which of the two embedders groups by topic. They leave a short path to calibrate the next
embedder or extractor.

## What is known before any arm

**The map groups by language under Gemini.** L3.1b ([report](../reports/demo-l3-probes.md)) loaded forty texts, four
topics in three languages:

- Under `gemini`, level 1 is *mixed*: `AMI_t` 0.540 against `AMI_l` 0.343, `X` 0.43, 67 communities, and 76 % of the
  chunks in their community's majority language.
- Under `qwen3` it is *by topic*: 0.664 against 0.040, `X` 0.52, 26 communities.

**Gemini's shared component.** #206 found that every Gemini vector shares one component. Subtracting a mean frozen on
the first three batches repairs the graph's health; growth values alone do not.

**The entity term binds within a language.** The supergraph's weight is
`w = λ_sem·m·cos + λ_ent·Σ_a idf(a)·min(f_u,a, f_v,a) / √(|A(u)|·|A(v)|)` (05 AN-2). Its entity part reads only
`mention` links of *bridging* anchors (`ig_analytics/export.py`). An anchor's key is its surface form, lemmatised within
a language (L3.2, L3.4), so a name written in two scripts is two anchors. An anchor in more than `max_degree` = 50
chunks is a hub and is dropped. 04 §3.2 proposes scaling `max_degree`, and `bridge_degree` (the name layer's cap) with
it, by the corpus's size (G-3, open). The name layer, a link wherever an entity's form appears in a chunk, relates
nothing in the supergraph today.

**The cap is the first batch's concept count.** In #206's fresh run, the first batch's K-sweep reached
`max_concept_count` (200 atoms at 400 rows) for the Qwen3 control and the centred Gemini arms. A larger batch with the
same cap therefore mints fewer first concepts per row. Later batches extracted 0 to 91 atoms.

**Batch size has never been calibrated.** The demonstration expects 20 to 43 thousand chunks, 50 to 107 epochs at 400
rows. The target is millions.

**Cost.** A growth of 9.5 thousand chunks took 2 to 4 minutes on one numeric thread; a seed with its panels takes
about twice that.

**Fixed, not tested:**

- chunking 960 / 128 (L3.1b);
- the extractor `multilingual` (L3.3, merged with #257);
- the languages uk, ru and en;
- the two embedders, `gemini` and `qwen3` (the owner's choice).

## Hypotheses

- **H1.** Centring Gemini (a frozen or a static global mean) moves its map toward topics.
- **H2.** Static per-language means remove the language component that is left: `X` rises and `AMI_l` falls.
- **H3a.** A lower `λ_ent` lowers `AMI_l`.
- **H3b.** The hub caps drop the anchors that cross languages. Raising `max_degree` and `bridge_degree` with N, or
  adding the name layer, raises the cross-language share of the entity weight.
- **H4.** A language-blocked order hurts a frozen mean, whose window then holds one language, but not a static one.
  Larger batches cut the epochs at a cost per batch.
- **H5.** Values chosen on CAL and frozen hold on topics never used for choosing (VAL).

## The sets

The texts stay outside the repository. Topics are named only by codes.

**S40** is L3.1a's forty texts, titled `<lang>-<topic letter><n>`. It is for screening only: nothing is adopted from
S40.

**S360** is 12 topics × 3 editions × 10 articles, about 20.5 thousand chunks at 960 characters.
`tools/topology/corpus.py` builds it from a spec outside the repository. For each topic and edition:

- 5 articles are one subject per language, linked across the three editions;
- 5 are independent members of the same category;
- every article holds at least 3,000 characters and is not a disambiguation page;
- the subcategories the spec excludes (bound to one country or place) are skipped;
- the seed is 42.

The files are named `<nn>-<topic>-<lang>.txt`. The loader sorts paths, so the stack loads S360 interleaved by index,
topic and language. A manifest records each file's topic, edition, title, SHA-256 and whether the article is linked
or independent; the SHA-256 pins the text, since a page changes under its title. The spec's format is in `corpus.py`.

**CAL** is topics `t01`–`t08` (240 documents, about 13.7 thousand chunks). **VAL** is `t09`–`t12` (120 documents,
about 6.8 thousand). Both are subsets of one S360 corpus per embedder: the harness takes them by topic code and
recounts the entity layers over their rows.

**Labels enter only the measures**, never a transform or a fitted value. A deployment has no labels.

## The panel

#206's panel and trace stay as they are. Added:

- **Per level (L1, L2): `AMI_t`, `AMI_l`, `T` and `L`**, by L3.1b's definitions. Each chunk goes to its strongest
  concept, then to that concept's community. `T` and `L` are the chunks of each community's majority topic, or
  language, over all chunks.
- **The card's `s_topic`, `s_cross`, `e_cross` and `X`** (L3.1b), on the arm's transformed vectors. They filter
  transforms in stage A; they are not part of the graph rule.
- **Cross-language shares** of the semantic, mention and name terms: the share of each term's weight on edges whose two
  concepts have different majority languages.
- **Language mixing inside concepts:** 1 − the mean majority-language share of the concepts' members. Once languages
  merge inside concepts, the edge shares understate the binding.
- **Cost:** the first batch's seconds, the 95th percentile of the later batches', the total, the epochs, and the atoms
  each batch extracted.
- **The language heuristic's agreement** with the file labels, and its share of ties.

## Rules

Every parameter below is in `design-multilingual.json`'s `rule`; `verdict.py` applies them.

### The reference

There is one reference per set (S40, CAL, VAL): Qwen3 on its live profile at 400 rows a batch, interleaved, three
seeds.

- **Bounds.** Each primary marker's one-sided bound comes from it, as in #206: latent isolated share, isolated share,
  single-member share and top-10 share lower; giant share higher. A value on the healthy side always holds.
- **Targets.** A fitted value aims at the reference's seed-42 concepts and related pairs.
- **Checks against the stack.** The `*-check` arms grow S40 and the whole S360 in the stack's own order and batches.
  Their `expect` numbers are the stack's health report, committed before stage A as in #206. Over a whole corpus,
  `run` also checks that the entity layer recounted at the stack's caps (50, 100) equals the stack's bridging anchors
  and specificities, and stops otherwise.

### Multilingual-ready

An arm is *multilingual-ready* when all of the following hold at every seed.

**Health, relative:** every primary marker within the reference's bound.

**Health, absolute.** A weak reference cannot loosen these:

| Marker | Floor |
|---|---|
| giant share | at least 0.65 |
| isolated share | at most 0.20 |
| top-10 share | at most 0.35 |
| single-member share | at most 0.20 |
| communities L1 / L2 | at least 1.5 |

In #206 every centred graph failed the 1.5 ratio at the profile's resolutions. `shape`'s resolution step is what can
meet it; if no arm does, the report says so.

**By topic** (graph markers only; `X` is not part of it):

- L1: `AMI_t` ≥ 2 × `AMI_l`.
- L2: `AMI_t` ≥ 2 × `AMI_l`, and `AMI_t` ≥ 0.25.
- L2 communities in [3, 25] on CAL, in [2, 15] on S40 and VAL. #206's floor of 10 came from a 150-document set with
  no topic structure of this size.

**Concept guard:** within ±40 % of the reference's seed-42 count. From 2,000 rows a batch the band is
[0.4×, 1.4×]: a few large batches mint fewer small orphan concepts.

**Topic guard:** level 1's `AMI_t` is not below the reference's lowest seed by more than 0.05.

**Seed gate:** an arm stops after seed 42 when the rule already fails there; its verdict is then *no*.

### Transforms

A transform applies to every row and, in the product, to every query.

- **`frozen`** is #206's: the mean of the corpus's first 1,200 rows (`mean_rows`), counted in rows so that the batch
  size does not change it. A deployment holds the first growth until the mean freezes. In a language-blocked order the
  window holds one language: that is the stress case.
- **`static`** uses means computed once from all of CAL's rows and shipped with the profile:
  - `global`: one mean;
  - `script`: a Latin mean (`en`) and a Cyrillic mean (`uk` and `ru` together);
  - `language`: the en, uk and ru means.

  Each row's group comes from its text alone (`geometry.group`, at export), without a model:
  - Latin letters at least as many as Cyrillic ones → `en`;
  - else `uk` when і ї є ґ outnumber ы э ъ ё, `ru` when the reverse holds;
  - a tie → the Cyrillic mean.

  The means file holds the global, Latin, Cyrillic, en, uk and ru means. Every row is brought back to unit length.
  On CAL a static mean is a look-ahead; S40 and VAL test it out of sample.

Every transform takes the reference profile's values transferred into its geometry, with #206's rules `tolerance`,
`step` and `mixture`.

### The supergraph's values (`shape`)

`shape` reads a saved seed-42 graph and regrows nothing.

**Step 1:** 48 points at the profile's resolutions:

- related peers {7, 15, 25};
- `λ_ent` {0, 0.25, 0.5, 1};
- caps (`max_degree`, `bridge_degree`) {(50, 100), (⌊√N⌋, 2⌊√N⌋)};
- a name weight `γ_name` {0, 0.25}.

**The best 3:** of the step-1 points whose level 1 is by topic and whose isolated share is at most 0.20, the highest
`AMI_t` − `AMI_l`.

**Step 2:** on each, level-1 resolution {0.25, 0.5, 1, 2} × level-2 resolution {0.1, 0.25, 0.5, 1}, only with the
level-2 resolution below the level-1 one: 10 points. Level 2 is Leiden on the graph of level-1 communities, so a
resolution at or above level 1's rarely merges anything.

**The weight** is `w = λ_sem·w_sem + λ_ent·w_mention + γ_name·w_name`. The name term has the mention term's form over
the name layer, at `bridge_degree`, with its own `|A(u)|`. It is additive, so `λ_ent` = 0 keeps it. The related pairs
and the entity layers are computed once per peer count and per caps.

**The pick** (`verdict.py --shape`): of the last step's points that are multilingual-ready on their one seed, the
highest `AMI_t` − `AMI_l` at level 1. A 3-seed confirmation arm then grows the pick.

### The choice

Per embedder, in two steps.

**B1** picks the cheapest multilingual-ready configuration, in this order:

1. supergraph values only, on the live profile;
2. `frozen`;
3. `static-global`;
4. `static-script`;
5. `static-language`.

A tie goes to the higher median `AMI_t` at level 1. #206 showed that growth values alone fail, so there is no
growth-values family.

**B2** keeps B1's choice and picks the **largest batch** among the interleaved arms that:

- are multilingual-ready;
- hold their median `AMI_t` (L1) within 0.02 of B2's best;
- keep the first batch within 90 s and the later batches' 95th percentile within 30 s.

Times are wall times with the stage's processes in parallel. A breach is measured again alone before it decides
(`topology.py run --alone`, whose times B2 then reads). B2 sets the growth batch only; how often analytics runs stays
05 A-6's policy, which the report may revise.

**The cap rule:** `cap(B) = min(500, round(200 · √(B / 400)))`, which gives 200, 316, 447 and 500, with
`dictionary_k_step` = round(cap / 10). The sweep therefore keeps about 10 fits, and both caps stay below the vector
widths (768 and 1,024). The fixed 200 is compared at every size but 400, where the two coincide.

### The hold-out (C)

An arm `like` a B2 choice runs on VAL. It keeps the choice's keys and freezes the choice's engine values (`frozen`):
growth values, peers, cap, batch size, supergraph values and static means. Only a `frozen` mean is computed from VAL's
own first rows, and the caps' ⌊√N⌋ from VAL's N. H5 holds when the arm is multilingual-ready against VAL's reference.

**The models:** both embedders' winners are compared on CAL and VAL by the same rule. Gemini's, the deployed embedder's,
is the proposed default; the report says which one grouped by topic.

## Arms

`design-multilingual.json` registers the arms whose definition does not depend on a result:

- stage A's controls and transforms on S40;
- the stack checks on S360;
- CAL's and VAL's references;
- the live profiles at B1's 1,000 rows and on VAL.

The arms of later stages follow mechanically from the rules above. Each is added to the design file as a commit before
it runs, and each result records the design's hash.

| Stage | Set | Arms per embedder | Goes on |
|---|---|---|---|
| A | S40, 400 rows a batch, interleaved | the stack check; live; `frozen`, `static-global`, `static-script`, `static-language`; `frozen` language-blocked, and the best transform language-blocked; `shape` on each | a control always; a transform when its card's `X` ≥ 0.5 and level 1 is not by language at any seed (`AMI_l` ≥ 2 × `AMI_t`) |
| B1 | CAL, 1,000 rows, interleaved | live; stage A's survivors; `shape` on each; a 3-seed confirmation of the picked supergraph values; the reference at 400 | B1 |
| B2 | CAL | B1's choice: 400, 1,000, 2,000 and 4,000 rows × cap {200, sublinear} (7 points), interleaved; language-blocked at 400 and 2,000 | B2 |
| C | VAL | each embedder's B2 choice, frozen; Gemini's live profile; the reference | H5 |

There are about 60 to 80 growths after the seed gate.

**Expected outcomes, recorded before the run.** These are not rules; the report compares against them.

- Qwen3 passes on its live profile or with `static-global`.
- Gemini's choice lies between `static-global` and `static-language`.
- The supergraph's values land near peers 15–25, the scaled caps, `λ_ent` 0.25–0.5 with `γ_name` 0.25.
- The batch lands at 1,000–2,000 rows.

## Order of running

On the owner's word:

1. **The set.** `corpus.py` builds S360 from public pages, at no cost.
2. **The load.**
   - A scratch stack with the real models and the extractor `multilingual`, on the GPU when no other stack holds it.
     On the processor it takes about 3 minutes per 400 chunks.
   - A chunking profile of 960 / 128 is registered for the probe, as L3.1b did.
   - Two corpora per embedder, S40 and S360; the mention cache serves the second embedder.
   - Gemini goes through Vertex AI: about 7 million input tokens (23 thousand chunks of about 300), paid.
3. **Export** all four corpora, then commit the stack checks' `expect` numbers.
4. **Run:** stage A, the screen, B1, B2, C. Up to 8 processes at once, one numeric thread each, on 16 cores: about 1
   to 2 hours of wall time with the load.
5. **The report:** `docs/reports/multilingual-topology-experiments.md`, with `verdict.py --emit-profiles` for each
   embedder's choice.

## Run-book

The variables below are the graph image's numeric settings and MKL's; `run` and `shape` refuse to start without the
first three. `$D` is a folder outside the repository, `$SPEC` the set's spec there.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_CORETYPE=Haswell
T=tools/topology M=$T/design-multilingual.json

# 1. the set
uv run python $T/corpus.py $SPEC $D/s360

# 3. export (IG_ADMIN_DATABASE_URL names the scratch stack's administrator)
uv run python $T/topology.py export <s40 corpus id under qwen3> $D/s40-qwen3.npz
uv run python $T/topology.py export <s360 corpus id under gemini> $D/s360-gemini.npz   # and the other two

# 4. a stage: one process an arm; the reference of a set first, so the others take its targets and seed gate
uv run python $T/topology.py run $M $D a-qwen3-live
uv run python $T/topology.py run $M $D a-gemini-static-language
uv run python $T/topology.py shape $M $D a-gemini-static-language
uv run python $T/verdict.py $M $D --shape a-gemini-static-language
uv run python $T/verdict.py $M $D --table

# 5. the winners' profiles
uv run python $T/verdict.py $M $D --emit-profiles $D/profiles <B2 choice>
```

Each arm writes `$D/<arm>.json` and its seed-42 graph `$D/<arm>.snapshot.npz`. A static arm also writes the means it
used, `$D/<arm>.means.npz`. `--emit-profiles` writes `<out>/<arm>.json`:

- the growth profile with the worker's exact modes;
- the analytics profile;
- the structural profile at the arm's caps, with `link_degree` = max(10, ⌊0.2·√N⌋) (04 §3.2);
- `IG_INGESTION_SEAL_MAX_CHUNKS`;
- the means file;
- the product changes the configuration needs: the transform at ingestion and on queries (04 G-8), and the name term
  in `ig_analytics.supergraph` when `γ_name` > 0.

### Calibrating a new embedder or extractor

**A new embedder:** load S360 (or S40 for a first look) under it, then:

1. `geometry.py card --labels` on its export, for `X` raw and centred;
2. the transfer, through a transform arm with `transfer`;
3. one growth at 1,000 rows;
4. `shape`;
5. `verdict.py --emit-profiles`.

**A new extractor or normaliser:** the vectors and the growth do not change. Export the corpus's entity links again,
then run `shape` on the saved graphs and `verdict.py --emit-profiles`.

## Not covered, with reasons

- **Other embedding models:** the owner chose Gemini and Qwen3 only.
- **The scale modes `ann` and `sampled`:** Stage 5.
- **An entity key that crosses scripts:** a product feature. If H3b holds, the report names it as the next step.
- **The product changes a winner needs** (the transform at ingestion and on queries, a name term in the supergraph):
  each is its own PR, after the report.
- **Analytics cadence:** 05 A-6's policy, measured separately.
