# Multilingual graph topology: results (issue #260)

Question ([plan](../plans/multilingual-topology-experiments.md)): which configuration gives a corpus of three
languages (Ukrainian, Russian, English) a map grouped by topic rather than by language, healthy by absolute floors,
under Gemini and under Qwen3; at which batch size; and does it hold on topics never used for choosing? Every rule
was fixed in `tools/topology/design-multilingual.json` before the arm it judges ran. Arms added after the results
are marked **post-hoc** and decide nothing by the rules; they answer questions the pre-registered arms raised.

## Answer

- **Centring by script is what moves both maps from language to topic; nothing short of it does.** Each vector less
  the mean of its text's script (Latin or Cyrillic), a constant of the model computed once from the calibration
  topics' vectors with no label, then brought back to unit length. On the calibration set (CAL: 8 topics, 6,883
  chunks) neither model's stored vectors give a multilingual-ready map under any supergraph values, nor does a
  frozen or a single global mean. Centred by script, with the supergraph values below, both do at all three seeds:
  level 1's agreement with the topics 0.733–0.757 against 0.013–0.014 with the languages for Qwen3, 0.769–0.788
  against 0.012–0.015 for Gemini.
- **One design serves both models.** The pre-registered order picked Qwen3's `static-script` and Gemini's
  `static-language`; Gemini's `static-script` failed under its own `shape` point (7–13 level-2 communities, a level
  ratio of 1.15 at one seed). **Post-hoc**, Gemini centred by script at Qwen3's `shape` point is multilingual-ready
  at all three seeds. The design proposed for the product (PR #269) is therefore the same for both models:
  - growth: centring by script, the cosine-scale values transferred from the reference space by the quantile maps
    (no search), `related_to_peer_count` 25, and the cap rule for `max_concept_count` and `dictionary_k_step`;
  - supergraph: `lambda_ent` 0 and no name term (the hub caps then move nothing), `resolution_l1` 2,
    `resolution_l2` 0.25.

  What remains per model is its two script means and the transfer. Centred, the two models' transferred values
  nearly coincide (the mixture, tolerance and activation values to the third digit; the assignment bounds 0.21–0.37
  against 0.23–0.40).
- **Batch size: the rules conflict, and the proposal is 1,000 rows with the cap rule.** On CAL both models are
  multilingual-ready at 400 rows and at 1,000 rows with the cap rule's 316, and neither at 2,000 or 4,000 rows, with
  or without the cap rule: at some seed level 2 falls to one or two communities. At 1,000 rows with the fixed cap of
  200, Qwen3 merges level 2 too and Gemini breaks the top-10 floor. Measured alone, only 400 rows keeps the first
  batch within the plan's 90 seconds (64–73 s, against 94–148 s at 1,000 rows), so B2 picks 400 rows for both
  models. Held out, the 400-row choices then fail at every seed: the ten largest concepts hold 0.436–0.452 of VAL's
  memberships under Qwen3 and 0.467–0.507 under Gemini (floor 0.35), where Qwen3's design at 1,000 rows holds
  0.26–0.29; and on Ukrainian alone Qwen3's level 2 merges to two communities at every seed. The proposal is
  therefore the 1,000-row design, with the model stack sealing 1,000 chunks a batch. Its first batch takes 94–148 s
  alone, once per corpus, beyond the plan's limit: which of the two sizes the product takes is the owner's decision.
  Its later batches take 0.7–4.6 s at p95, and a whole growth of CAL takes 104–150 s against 100–113 s at 400 rows.
  CAL holds 6,883 rows, so 2,000 rows make four batches: whether a large batch merges level 2 on a corpus of
  millions is not measured.
- **The hold-out (VAL: 4 topics, 2,578 chunks).**
  - **Qwen3:** its 1,000-row design holds at all three seeds (0.661–0.720 against 0.012–0.018).
  - **Gemini, pre-registered choice** (`static-language`, 1,000 rows): fails. At one seed the ten largest concepts
    hold 0.374 of the memberships (floor 0.35), and the map has 145 concepts (guard 160).
  - **Gemini, post-hoc design** (centred by script): misses the same floor by 0.001 at seed 42 (0.351), where the
    seed gate stops it. Grown on without the gate (post-hoc, information only), it passes at seed 7 and misses again
    at seed 1234 (0.363, with 155 concepts against the guard's 160).

  Grouping by topic holds in every centred hold-out, both batch sizes included (level 1: 0.66–0.75 against
  0.012–0.028). At 1,000 rows every Gemini hold-out is less concentrated than VAL's own reference (0.40–0.48).
- **The previous defaults fail the floors.** Qwen3's live profile at 400 rows (the reference) groups by topic (0.638–
  0.658 against 0.013–0.015) but its level 2 is 33–38 communities against 38–41 at level 1 (ratio 1.08–1.15, floor
  1.5) and its top ten concepts hold 0.35–0.40. Gemini's live profile groups partly by language on S40 (0.492 against
  0.320) and on VAL (0.43–0.49 against 0.10–0.12). The stack's own S360 corpus under the previous Qwen3 defaults shows
  the same map: level-1 agreement 0.56 against 0.023, 41 level-1 and 38 level-2 communities, 157 of 575 concepts
  isolated.
- **One language.** The proposal binds the multilingual profiles to every new corpus of the model stack, so they
  were also grown on one language (post-hoc: CAL's English and Ukrainian documents), where they centre by that
  script's mean alone.
  - **At 1,000 rows:** Qwen3 and Gemini are multilingual-ready on English, and Gemini on Ukrainian, where each
    previous default fails the floors. Qwen3 on Ukrainian (1,667 rows, two batches) merges level 2 to two
    communities at one seed, its other markers healthy.
  - **Against the previous defaults:** level 1's median agreement with the topics rises in every case, by 0.03 to
    0.33.
  - **At 400 rows:** Qwen3's level 2 merges on Ukrainian at every seed, and on English at one.
- **Against the expectations recorded before the run:**
  - **Qwen3** did not pass on its live profile or with a global mean; it needed the script means.
  - **Gemini's** pre-registered choice was `static-language`, inside the expected range; the script means serve it
    post-hoc.
  - **Peers** landed at 25, inside 15–25.
  - **Entity and name weights:** the expected `λ_ent` 0.25–0.5 and `γ_name` 0.25 merged level 2, so both are 0.
  - **Batch:** 1,000 rows, inside the expected 1,000–2,000, though the plan's own time limit points to 400.

## Data and controls

- **Sets.** S40 is L3.1a's forty texts (4 topics × 3 languages, 2,278 chunks). S360 is 12 topics × 3 editions × 10
  articles from public pages (`tools/topology/corpus.py`): 9,461 chunks, 4,452 English, 2,817 Russian, 2,192
  Ukrainian; the plan's estimate was about 20,500. CAL is topics t01–t08 (6,883 chunks), VAL t09–t12 (2,578). Topics
  are named by code only.
- **Load.** One scratch stack, chunking 960 / 128, the extractor `multilingual` on the GPU, each set loaded once per
  embedder: Qwen3 on the stack's GPU, Gemini through Vertex AI (paid, on the owner's word). Vectors and entity links
  exported with `topology.py export`; the texts stay outside the repository.
- **Controls.** Each corpus replayed in the stack's order under the stack's profiles reproduces the stack's numbers
  (`a-*-check` on S40, `b-*-check` on the whole of S360; `control_passed` for all four), so the harness grows what the
  stack grows.
- **References.** Qwen3's live profile at 400 rows, interleaved, three seeds, per set: `a-qwen3-live`,
  `b-qwen3-reference`, `c-qwen3-reference`. Every reference fails the absolute floors itself (level ratio, top-10
  share, level-2 range), which the floors exist to catch: they hold whatever the reference shows.

## Stage A: the transforms on S40

Seed 42 only for the transforms (the seed gate), 400 rows a batch, the live values transferred. *X* is the card's
cross-language score (higher: a text's neighbours less bound to its language).

| Transform | Qwen3 AMI_t / AMI_l (L1) | X | Gemini AMI_t / AMI_l (L1) | X |
|---|---:|---:|---:|---:|
| none (live) | 0.655–0.666 / 0.030–0.032 | 0.514 | 0.492 / 0.320 | 0.429 |
| frozen (first 1,200 rows) | 0.600 / 0.050 | 0.513 | 0.677 / 0.059 | 0.448 |
| static, global | 0.656 / 0.024 | 0.513 | 0.659 / 0.209 | 0.440 |
| static, by script | 0.679 / 0.024 | 0.685 | 0.739 / 0.037 | 0.746 |
| static, by language | 0.699 / 0.013 | 0.743 | 0.803 / 0.018 | 0.784 |

- **H1 holds in part.** A global mean moves Gemini toward topics (0.492 → 0.659) but leaves it half by language
  (AMI_l 0.209).
- **H2 holds.** Means per script or per language raise X from 0.43 to 0.75–0.78 for Gemini and from 0.51 to
  0.69–0.74 for Qwen3, and lower AMI_l to 0.04 or less.
- No S40 arm is multilingual-ready at the profile's resolutions: the level ratio stays at 1.09–1.4 (floor 1.5). The
  resolution step of `shape` is what meets it.

## Stage B1: the transform on CAL, 1,000 rows

| Arm | AMI_t / AMI_l (L1) | AMI_t (L2) | communities L2 | ratio | concepts | ready |
|---|---:|---:|---:|---:|---:|---|
| Qwen3 reference (live, 400 rows) | 0.638–0.658 / 0.013–0.015 | 0.38–0.48 | 33–38 | 1.08–1.15 | 388–424 | no: top-10, ratio, range |
| Qwen3 live | 0.591–0.669 / 0.009–0.013 | 0.37–0.43 | 18–32 | 1.17–1.22 | 202–207 | no: 8 parts |
| Gemini live | 0.557–0.624 / 0.025–0.059 | 0.42–0.50 | 37–56 | 1.09–1.16 | 577–643 | no: 7 parts |
| Qwen3 `static-script-cap-shaped` | 0.733–0.757 / 0.013–0.014 | 0.47–0.61 | 3–4 | 2.0–3.3 | 245–246 | **yes** |
| Gemini `static-script-cap-shaped` | 0.744–0.800 / 0.008–0.014 | 0.47–0.67 | 7–13 | 1.15–1.86 | 284–328 | no: ratio |
| Gemini `static-language-cap-shaped` | 0.733–0.786 / 0.008–0.013 | 0.37–0.41 | 3 | 4.0–4.3 | 299–326 | **yes** |
| Gemini `static-script`, Qwen3's shape (post-hoc) | 0.769–0.788 / 0.012–0.015 | 0.57–0.66 | 4–7 | 1.86–2.5 | 284–328 | yes |

Every arm before them in the order failed, at the profile's values or transferred, with the fixed or the scaled cap:
Qwen3's live (with its `shape`), frozen and global arms, and Gemini's live arm; Gemini's frozen and global means had
not passed stage A's screen (X 0.44–0.45, below 0.5). `verdict.py --table` lists every arm.

## The supergraph's values (`shape`)

`shape` varied peers, `λ_ent`, the hub caps and the name term on each family's saved graph, then the two resolutions
on its best three points. Means over each step-1 cell's three peer counts, on the centred graphs:

| Term | Qwen3 AMI_l (L1) | Qwen3 AMI_t (L2) | Qwen3 communities L2 | Gemini AMI_t (L2) | Gemini communities L2 |
|---|---:|---:|---:|---:|---:|
| none | 0.014 | 0.68 | 21 | 0.76 | 23 |
| entity, `λ_ent` 0.25–1 | 0.008–0.009 | 0.37–0.45 | 4–5 | 0.49–0.56 | 4–6 |
| name, `γ_name` 0.25 | 0.007 | 0.37 | 2 | 0.37–0.39 | 3 |
| both | 0.008–0.009 | 0.38 | 2 | 0.40–0.50 | 3–4 |

- **H3a does not hold once the vectors are centred.** The entity term moves the language agreement by less than
  0.01 at any weight, and merges level 2 across topics. The name term does the same.
- **H3b holds weakly.** Raising the hub caps from (50, 100) to (⌊√N⌋, 2⌊√N⌋) = (82, 164) raises the cross-language
  share of the entity weight from 0.402 to 0.409 (Qwen3) and from 0.455 to 0.476 (Gemini); the name layer's share is
  0.41–0.48. With no entity weight the caps move nothing, so G-3's scaling stays open for a profile that weighs
  entities.
- The second step chose `resolution_l1` 2 and `resolution_l2` 0.25 for Qwen3 at peers 25; the post-hoc arm applies
  the same point to Gemini.

## Stage B2: the batch size

CAL, interleaved order, each model at its B1 choice; the cap rule `cap(B) = min(500, round(200·√(B/400)))`, with
`dictionary_k_step` = round(cap/10), against the fixed 200.

| Batch | cap | Qwen3 AMI_t (L1) | Qwen3 L2 | Qwen3 ready | Gemini AMI_t (L1) | Gemini L2 | Gemini ready |
|---:|---:|---:|---:|---|---:|---:|---|
| 400 | 200 | 0.717–0.737 | 4–5 | yes | 0.771–0.783 | 3–5 | yes |
| 1,000 | 200 | 0.739 | 2 | no: range | 0.739 | 3 | no: top-10 0.383 |
| 1,000 | 316 | 0.733–0.757 | 3–4 | yes | 0.733–0.786 | 3 | yes |
| 2,000 | 200 | 0.705 | 2 | no | 0.761 | 2 | no |
| 2,000 | 447 | 0.713 | 2 | no | 0.730–0.768 | 2–3 | no |
| 4,000 | 200 | 0.775 | 1 | no | 0.791 | 1 | no |
| 4,000 | 500 | 0.732 | 2 | no | 0.799 | 2 | no |

- **Quality.** The largest ready batch within 0.02 of the best median AMI_t is 1,000 rows with the scaled cap for
  both models. Gemini's level-2 agreement is higher at 400 rows (0.54–0.57) than at 1,000 (0.37–0.41); Qwen3's is
  similar (0.54–0.65 against 0.47–0.61).
- **Order (H4).** Language-blocked order keeps the grouping by topic under static means: Qwen3 at 400 rows
  0.675–0.712 against 0.014–0.015, and at 2,000 rows with the cap rule 0.683–0.695 (both ready); Gemini at 400 rows
  0.744 against 0.014, though with 588 concepts against the guard's 546 (gated), and at 2,000 rows with the cap rule
  0.719–0.751 against 0.025–0.027 (ready). Blocked at 2,000 rows, level 2 keeps 4–8 communities where the interleaved
  order of the same size merges it to two: whether a large batch merges level 2 depends on how it mixes the topics,
  not on its size alone. The frozen mean under blocked order, the stress case, held on S40 too (0.73 against
  0.01–0.08).
- **Time.** Under load (up to twelve arms at once) the candidates breached the limits, so each was measured again
  alone (`run --alone`: the scratch stack paused, one arm at a time).

  | Batch | cap | Qwen3 first batch | Qwen3 later p95 | Gemini first batch | Gemini later p95 |
  |---:|---:|---:|---:|---:|---:|
  | 400 | 200 | 71–73 s | 4.6–6.2 s | 64–65 s | 7.0–7.8 s |
  | 1,000 | 316 | 125–148 s | 0.7–1.4 s | 94–105 s | 4.0–4.6 s |

  At 1,000 rows the first batch breaches the 90-second limit for both models. The first batch's dictionary sweep up
  to the cap is most of a growth's cost: 90–99 % of a whole CAL growth at 1,000 rows, 57–72 % at 400. A whole
  growth of CAL takes 100–113 s at 400 rows (19 batches) and 104–150 s at 1,000 (8), so the smaller batch costs no
  more in all and gives the first map sooner.
- **B2's choice is 400 rows for both models**: the largest batch that is ready, within 0.02 of the best median
  agreement (Qwen3 0.719 against 0.733 at 1,000 rows; Gemini's 0.783 is the best) and within the time limits. Stage C
  then holds it out, and it fails there for both models (below); the 1,000-row design holds for Qwen3.
- **Gemini centred by script at 400 rows** (post-hoc, alone: first batch 65 s) groups by topic at seed 42 (0.781
  against 0.014) but keeps 9 level-2 communities against 12 at level 1 at Qwen3's resolutions (ratio 1.33, floor
  1.5), where the seed gate stops it. Its own `shape` point needs the name term (`γ_name` 0.25, resolutions 2 and
  0.5), which the product's supergraph does not have.

## Stage C: the hold-out on VAL

Values, means and batch frozen from CAL; VAL's own reference.

| Arm | AMI_t / AMI_l (L1) | communities L2 | top-10 | concepts | ready |
|---|---:|---:|---:|---:|---|
| Qwen3 reference (live, 400 rows) | 0.709–0.722 / 0.017–0.021 | 17–20 | 0.40–0.48 | 266–270 | no: top-10, single, ratio, range |
| Gemini live (400 rows) | 0.429–0.485 / 0.103–0.121 | 67–96 | 0.35–0.42 | 726–848 | no: 10 parts |
| Qwen3 `static-script` | 0.661–0.720 / 0.012–0.018 | 3 | 0.26–0.29 | 185–187 | **yes** |
| Gemini `static-language` | 0.702–0.710 / 0.021–0.028 | 3–4 | 0.32–0.37 | 145–172 | no: top-10, concepts |
| Gemini `static-script` (the post-hoc design) | 0.691 / 0.021 | 3 | 0.351 | 174 | no (gated): top-10 |
| the same, seeds 7 and 1234 (post-hoc, ungated) | 0.709–0.739 / 0.022 | 4–5 | 0.322, 0.363 | 155–174 | seed 7 only |
| Qwen3 at 400 rows, B2's choice (`c-qwen3-400`) | 0.738 / 0.021 | 3 | 0.436 | 170 | no (gated): top-10 |
| Gemini at 400 rows, B2's choice (`c-gemini-400`) | 0.692 / 0.026 | 5 | 0.507 | 150 | no (gated): top-10, concepts |
| the same two, seeds 42, 7, 1234 (post-hoc, ungated) | 0.676–0.747 / 0.017–0.026 | 3–5 | 0.436–0.452, 0.467–0.507 | 150–170 | no seed |

H5 holds for Qwen3's 1,000-row design and for neither model's 400-row choice: the time limit's batch concentrates
the unseen topics' map at every seed. For Gemini at 1,000 rows the grouping holds and the concentration floor does
not, by 0.001 to 0.024 at three of its six hold-out seeds (one per-language, two per-script).

## One language (post-hoc)

CAL's documents of one language, three seeds each, against the previous defaults (Qwen3's live profile at 400 rows,
the set's reference; Gemini's live profile at 400 rows) and the multilingual profiles at 1,000 rows; the last two rows
are Qwen3's design at 400 rows.

| Set | Profile | AMI_t (L1) | top-10 | single-member | communities L2 | ready |
|---|---|---:|---:|---:|---:|---|
| English, 3,227 chunks | Qwen3, previous | 0.682–0.717 | 0.38–0.42 | 0.15–0.16 | 15–18 | no: top-10, ratio |
| | Qwen3, `qwen3-multilingual` | 0.725–0.735 | 0.26–0.27 | 0.030–0.045 | 3 | **yes** |
| | Gemini, previous | 0.524–0.599 | 0.51–0.59 | 0.47 | 53–71 | no: 9 parts |
| | Gemini, `gemini-multilingual` | 0.731–0.753 | 0.28–0.31 | 0.02–0.04 | 3–5 | **yes** |
| Ukrainian, 1,667 chunks | Qwen3, previous | 0.555–0.631 | 0.351–0.415 | 0.11–0.15 | 11–14 | no: top-10, ratio |
| | Qwen3, `qwen3-multilingual` | 0.778–0.793 | 0.20–0.23 | 0.01–0.03 | 2–3 | no: level 2 at one seed |
| | Gemini, previous | 0.424–0.488 | 0.40–0.43 | 0.44–0.48 | 68–72 | no: 10 parts |
| | Gemini, `gemini-multilingual` | 0.805–0.822 | 0.20–0.22 | 0.02–0.03 | 3–5 | **yes** |
| English | Qwen3, the same at 400 rows | 0.720–0.754 | 0.335–0.341 | 0.049–0.078 | 2–3 | no: level 2 at one seed |
| Ukrainian | Qwen3, the same at 400 rows (ungated) | 0.695–0.719 | 0.328–0.339 | 0.06–0.09 | 2 | no: level 2 at every seed |

On one script the centring is a single fixed mean, the kind of transform #206 measured for Gemini (its product
profile carries none). The means come from CAL's rows, so these rows are part of the data the means were computed
from; VAL is the test on data they were not.

## Proposed for the product (PR #269)

None of this is in the product at this report's commit. PR #269 proposes it and records it in the traceability
matrix as PL-121; the batch size is the owner's decision (the answer, above).

- **A text's script** (a new module, `ig_common.centring`): the one most of its letters are written in, by their
  Unicode names; a text of another script, or without letters, takes the average of the means. On the 11,739 chunks
  of S40 and S360 this key agrees with the harness's script group on every chunk with letters; the 10 chunks without
  letters took the Latin mean in the harness (3 of them in CAL, 5 in VAL) and would take the average in the product.
- **Two growth profiles**, `qwen3-multilingual` and `gemini-multilingual`: the script means as `script_means`
  (`verdict.py --emit-profiles`), with the 1,000-row design's values (`max_concept_count` 316, `dictionary_k_step`
  32, `related_to_peer_count` 25). Under them `graph.grow_latent` would read each stored vector less its script's
  mean at unit length, bit for bit the harness's `static-script` transform, and description would pick
  representative chunks in the same space. Search would keep ranking by the stored vectors (G-8, placement B). A
  centred chunk keeps 0.87 (Qwen3) and 0.78 (Gemini) of its ten nearest neighbours on CAL; the neighbours it drops
  are mostly of its own script (same-script share 0.891 → 0.824 for Qwen3, 0.912 → 0.761 for Gemini), the number
  the owner's acceptance of the two spaces (G-8, condition 3) rests on.
- **An analytics profile**, `multilingual`: the `demo` profile with `lambda_ent` 0, `resolution_l1` 2,
  `resolution_l2` 0.25.
- **The model stack's defaults:** it would bind them to a new corpus and seal 1,000 chunks a batch (`models.yaml`);
  the stub stack would keep 400. Existing profiles would not change. An existing corpus would keep its profiles and
  its sealed batches, and seal its later batches at 1,000 rows. The growth engine's arithmetic would not change.

## Caveats

- **Timing under load.** The arms ran up to twelve at a time on one 16-core host. Their first-batch times were 1.1
  to 4.8 times those of the same seeds alone, so every time limit was judged on the candidates' alone runs, as the
  plan says. Alone means nothing of the harness or the stack running beside the arm; the host's own processes still
  ran.
- **Set size.** CAL is 6,883 chunks; the batch-size result is about a few batches of a small corpus, not about a
  corpus of millions, where 1,000 rows a batch makes thousands of epochs.
- **Post-hoc arms** (`p-*`) were added after the results they follow up and are labelled as such in the design
  (`"stage": "post"`); no rule picks them. The information arms (`i-*`) grew a gated arm's other seeds: each is
  that arm (`"like"` its calibration arm, on its set) on a copy of the design with `"seed_gate": false`, and is not in
  the repository's design. The hold-out arms of the 400-row choices (`c-*-400`) were added once the alone timing
  settled B2; the rule that they apply was fixed before.
- **Identifier.** PL-119 names two rows of the traceability matrix (this plan's and the L2.2 documents page's); the
  collision predates this report and is not renumbered here.

## Method

- Vectors and links: `topology.py export` of the four corpora of the scratch stack (S40 and S360 under each
  embedder); means of the static transforms from CAL's rows (`<arm>.means.npz`).
- Every growth ran through `ig_graph.engine` and every panel through the analytics service's supergraph, detection
  and health functions, in a process of its own with one numeric thread under the graph image's settings.
- Rules: `design-multilingual.json`; each result file records the design's hash and the commit it ran at.
- Commands, from the repository root, with the vectors' folder as `<dir>`:
  `python tools/topology/topology.py run tools/topology/design-multilingual.json <dir> <arm> [--alone]`,
  `python tools/topology/topology.py shape tools/topology/design-multilingual.json <dir> <arm>`,
  `python tools/topology/verdict.py tools/topology/design-multilingual.json <dir> [--table]`,
  `python tools/topology/verdict.py tools/topology/design-multilingual.json <dir> --emit-profiles <out> <arm>`.
- Cost: S40 and S360 embedded once through Vertex AI; on the processor 171 seeded growths (13 of them alone, for
  the time limits) and 13 `shape` grids.
