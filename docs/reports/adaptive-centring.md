# Adaptive centring, the live gate: results (issue #317)

2026-12-20. Question ([plan](../plans/adaptive-centring.md), S2.3): does the product, loaded through the stack with
the harness's stream in waves and a retirement, grow what S2.1's harness grows under the finalist's pair, `N0` 1,500
and `eps` 0.015, and do its frame, its markers and its passports hold while the means move? Every rule was fixed in
`tools/topology/adaptive_gate.py` and the gate section of `tools/topology/design-adaptive.json` at `24fb6b7`, before
the load. One check was loosened at `8a56d87`, after the first wave and before the control ran (below,
«Deviations»); the replay was grown there. The review then tightened the control (`fe40582`): with a replay it also
requires the live export's rows and the stack's retirement to be the harness's, and it records how far the vectors
lie apart. The control was run again there on the same replay. Both commits carry the design hash `958b75cb…` and
an unmodified tree, under numpy 2.6.0rc1, scipy 1.18.1, scikit-learn 1.9.1, networkx 3.7, igraph 1.0.0 and
leidenalg 0.12.0, with one BLAS thread. `adaptive_gate.py snapshot` wrote each step's reading from the database, and
the second run of `adaptive_gate.py control` wrote the checks and the decision. The numbers below come from their
files. Numbers marked **read-out** decide nothing.

## Answer

**The gate holds: `qwen3-multilingual` carries the pair.** The stack's vectors differ from S2.1's in their last
bits, so by the plan's second branch the live export was replayed once through the harness. At every step (each
wave, and the batch of retirements after the second) the served run equals that replay: its frame, centroids, shares
and memberships bit for bit, its latent graph's counts and its detection's communities exactly, and its largest
level-2 share, level-2 resolution, resolution factors and anchors' scales within 1e-9 relative. The replay's readings
at the last step lie within the finalist's range over S2.1's five growth seeds, widened by the tolerance. Every live
read holds:

- no concept's stamp moved without a pull, a mint or a lost member;
- the three markers equal the frame's values in the four step-end reports;
- the 1,503 passports of the four steps' epochs hold the representative chunks the run's frame gives, 443 of them
  written after the batch of retirements moved the means. A passport written while a move commits is held by S2.2's
  database test, not by this gate.

So S2.1's verdict and the owner's decision to build stand for the product: `services/graph/src/ig_graph/live.json`
gives `qwen3-multilingual` the keys `prior_strength_rows` 1,500 and `centring_shift_threshold` 0.015, and
`tests/test_live_profiles.py` pins its new id, `growth:qwen3-multilingual@5799069d212a`. A corpus created from now on
binds it; an existing corpus keeps the profile it was bound with. `gemini-multilingual` keeps the profile's means
(plan, «Left out»).

## The load

The stack was a scratch Compose project built from the gate's branch. Its product code is S2.2's head (`046dd32`):
the gate's commits change only tools, their tests and documents. Every service ran. The Qwen3 embeddings came from
the owner's server, with no paid call, and the entity service ran its stub model through an override kept outside
the repository: the profile under test weighs entities 0. The corpus was bound explicitly:

- the growth profile `qwen3-multilingual@5799069d212a`, `live.json`'s body with the two keys, registered through
  the API. Its body is the one `live.json` now holds, so its id is the default's;
- `multilingual@a93adc83efa7` for analytics, the chunking `multilingual@020910d65670` and the embedding
  `qwen3@ca9b4ffcdd5b`.

S2.1's three genre directories went in through `tools/compose/waves.py`, one directory a wave, in S2.1's order.
After the second wave it deleted the 162 documents of the first genre that `adaptive_gate.py retire` draws, exactly
as the harness does (S2.1's `retired.json`). It then sealed them as a batch of retirements only and waited for the
served run. Each step waited until the run on its newest epoch was served.

| Step | Documents | Batches | Moves | Concepts | Memberships | Prior's weight | Pending drift | Passports checked |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| wave 1 | 334 | 1–11 | 10 | 591 | 19,976 | 0.255 | 0.0066 | 591 |
| wave 2 | 356 (1 refused) | 12–20 | 18 | 658 | 39,795 | 0.150 | 0.0114 | 133 |
| retirement | 162 deleted | 21 | 19 | 561 | 31,295 | 0.182 | 0 | 443 |
| wave 3 | 1,438 | 22–29 | 24 | 680 | 50,394 | 0.124 | 0 | 336 |

Moves, prior's weight and pending drift are the run's own markers (`centring_shift_count`, `centring_prior_weight`
and `centring_pending_drift`, the last two the largest over the scripts). The batch of retirements only moved the
means once, with no engine call. The retirement raised the prior's weight again, since it lowered the current rows'
count. The server's firewall refused the same document of the second genre as in S2.1, which is counted and not
replaced.

The served map at each step, and the product's detection replayed cold on the same epoch, which is what the control
compares (the served run starts from its predecessor's levels):

| Step | Communities l1 / l2, served | Largest level-2 share, served | Communities l1 / l2, cold | Largest level-2 share, cold | Level-2 resolution, cold |
|---|---|---:|---|---:|---:|
| wave 1 | 34 / 6 | 0.306 | 37 / 6 | 0.276 | 0.25 |
| wave 2 | 36 / 17 | 0.208 | 38 / 20 | 0.262 | 0.85 |
| retirement | 30 / 15 | 0.232 | 33 / 15 | 0.255 | 0.70 |
| wave 3 | 36 / 16 | 0.211 | 41 / 14 | 0.300 | 0.55 |

## The control

**The exports.** The live export (`adaptive_gate.py export`) holds S2.1's 25,186 rows of 2,128 documents: its 28
batch ends of added rows, its documents, titles and text hashes are all equal. The stack's retired rows are the
harness's draw: 3,746 rows of 162 documents, all retired in batch 21, between the second wave's last batch and the
third's first. The vectors are bit-identical in 18,988 rows, and the rest differ by at most 3.4e-4: the embedding
server is not deterministic across loads. By the plan's second branch the finalist was
therefore grown once on the live export through the harness, at seed 42, the product profile's (`adaptive-1500-0.015`
on the live stream, 243 s).

**The stack against the replay.** At every step:

| Check | What is compared | wave 1 | wave 2 | retirement | wave 3 |
|---|---|---|---|---|---|
| frame | each script's count, sum and active mean, bit for bit; the number of moves | holds | holds | holds | holds |
| concepts | every centroid and chunk count, bit for bit | holds | holds | holds | holds |
| anchors | the shares bit for bit; the scales within 1e-9 relative | holds | holds | holds | holds |
| members | every membership with its activation weight, bit for bit | holds | holds | holds | holds |
| graph | concepts, memberships and related pairs, equal | holds | holds | holds | holds |
| detection | the cold replay's communities at both levels, largest level-2 share and level-2 resolution, against the harness at the served run's detection seed (42), within 1e-9 relative | holds | holds | holds | holds |
| factors | the served run's resolution factors against those its concept count gives, within 1e-9 relative | holds | holds | holds | holds |

84, 84, 76 and 104 scales differ from the replay's, by at most 6.7e-16. A scale is a two-term sum, and the
container's BLAS fuses it (one rounding) where the host's does not (two). The first wave proved this concept by
concept: all 104 concepts the last batch touched equal the fused sum.

**The readings.** These are the replay's, at the last step, each the median of the five detection seeds. Each is
held to the finalist's range over S2.1's five growth seeds on S2.1's export, widened by the tolerance of `profile`'s
seeds on the same stream and mark (S2.1's rule):

| Reading | Live replay | Finalist's range in S2.1 | Tolerance | Holds |
|---|---:|---|---:|---|
| level-1 topic agreement | 0.382 | 0.376 – 0.390 | 0.02 | yes |
| level-2 topic agreement | 0.344 | 0.292 – 0.344 | 0.02 | yes |
| largest level-2 share | 0.287 | 0.244 – 0.282 | 0.05 | yes |

**Read-out:** at seed 42 with detection seed 42, S2.1's finalist grew 672 concepts on S2.1's export, with 39 / 12
communities and a largest level-2 share of 0.279. On the live export it grew 680, with 41 / 14 and 0.300. The
vectors' last bits alone move a growth run, which is why the plan replays rather than compares across exports.

## Live reads

- **Stamps.** Between the four steps, 226, 540 and 426 concepts were restamped. Each one was pulled or minted into (it
  holds a membership assigned after the earlier step's batch) or lost a member. 365, 118 and 232 centroids moved
  with their stamp unchanged, all in steps where the means moved (8, 1 and 5 times). No restamp is unexplained.
  A move rewrites every centroid of the run without restamping it, so passports refresh only what a batch touched.
- **Markers.** In the four step-end reports, `centring_prior_weight`, `centring_pending_drift` and
  `centring_shift_count` equal the values the run's columns give.
- **Passports.** At every step the snapshot recomputed, from the run's frame, the representative chunks of every
  passport written for the step's epoch, and compared them with the stored ones: 1,503 passports, none differs.
  At the retirement step the 443 passports were refreshed after that batch moved the means. Each snapshot was taken
  at idle, after its step's last move. A passport refreshed while a move commits reads one frame by S2.2's database
  test (`tests/test_description_concepts.py`), which this gate does not repeat.

## Deviations

- **The scales are held to 1e-9, not bit for bit.** The module first held the anchors' scales bit for bit, which is
  stricter than the plan: the plan asks bit for bit of the statistics, the active means and the number of moves.
  The first wave's early check showed the scales off by one unit in the last place (4.4e-16), from fused
  multiply-adds in the container. The check was amended to the gate's float tolerance (`gate.same`, 1e-9 relative)
  at `8a56d87`, test first, before the control ran. The shares and everything the plan lists stay bit for bit.
- **The first wave was restarted.** It was started without one wave a directory, so the loader would have cut the
  first genre into four waves. It was stopped after 83 of 334 documents were registered and before any seal, and
  rerun as one wave. The loader is idempotent per document and seals only at its end, so the wave is one load in
  the same document order. `waves.py` now cuts every directory into `--waves` parts, one by default, so a step's
  call no longer depends on how many directories it names.

## What this does not show

The pair's gain over the profile's means is S2.1's, read on the harness at five growth seeds; the gate shows that the
product grows what the harness grows, not a new gain. The limits S2.1 recorded stand: rule 4b's miss in four of
seven cells ([harness report](adaptive-centring-harness.md)), the frame of untouched concepts' weights and
representative chunks, and the stream's single order. Besides:

- **Which deployments take it.** A corpus created without profiles binds `${IG_EMBEDDER}-multilingual`
  (`deploy/compose/models.yaml`). Only a stack whose `IG_EMBEDDER` is `qwen3` binds the pair; Compose's default
  embedder is Gemini, whose profile keeps its means.
- **Taking it back.** A corpus created without profiles binds the newest registered profile of the name, and a
  profile's id is its body's hash, registered once. Once a stack has registered `5799069d212a`, reverting
  `live.json` registers nothing new. New corpora go back to the profile's means only by an explicit binding of the
  old profile, or by a profile registered after it.
- **Existing corpora.** A corpus bound earlier changes only by a `regrow` that rebinds its growth profile. No live run
  regrew one; S2.2's database tests hold a regrow under the keys.
- **The served map while the means move.** The means moved in 24 of the 29 batches (10 of 11, 8 of 9, 1 of 1, 5 of
  8). The four step-end runs' `changed`, the share of the previous run's concepts that left their community's
  continuation, reads 0.014, 0.000, 0.302 and 0.044; the 0.302 is the batch of retirements, which also moved the
  means once, and nothing here separates the two causes. No stack under the profile's means was loaded beside it, so
  how much more the served map changes under the pair is not measured.
- **Scale.** The pair keeps more concepts on the same rows: in S2.1 793 against the profile's 415 on `mg` at `w3`,
  880 against 538 on `w24h` by topics. Here 680 concepts hold 25,186 rows, one for about 37. Every bound that follows
  the concept count (the engine's all-pairs steps in its exact modes, a move's rewrite) is reached at fewer
  documents than under the profile's means; when Stage 5's approximate modes start is the owner's call.
