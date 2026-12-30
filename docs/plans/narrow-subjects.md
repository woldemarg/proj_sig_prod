# N1: narrow subjects

**Status: read on both models, 2026-12-30; the store of sentence windows and the search over it not merged**, by the
owner's decision of that day ([report](../reports/narrow-subjects.md#the-decision)). N1.1 and the reading of N1.5 are
built; N1.2 and N1.3 were built on branches that are kept as a record; N1.4 goes on in epic #535. What follows is the
plan as it was approved.

Milestone N1, approved on 2026-12-29 after two reviews, which held it against the code and the recorded runs; the cap
of its paid reading is 10 USD. It is the milestone after A5H and joins two issues: a search that finds the same said in
other words (#515), and the map's locator for a subject that is a small part of its topic (#514). The tree it was
written on is `develop` at `48e75af6`; every number below was read from the code, from recorded runs or from the served
corpora.

## Context

A5H.3's first reading showed where the agent loses a subject that has no name: it states nearly all that its tools
return (81 of 89 planted passages on Haiku, 70 of 72 on the open model), and the tools return too little of 312.

| Fault | Measured | Issue |
|---|---|---|
| `search` ranks a passage by one vector of all its sentences | sentences that share a word with the question: stated 75 and 61 of 89; that share none: 6 and 9 of 223 | #515 |
| `find_nodes` ranks a topic by its centroid | the topic that holds most of a subject (0.09 of its passages) stands 47.5th of 59, chance 30; S0b fails on all three corpora | #514 |

Both are one loss: a narrow meaning is averaged away, in a passage's vector and in a topic's centre. So both get one
remedy: **a finer unit of comparison (sentence windows) and one pool of candidates, from one vector of the question,
that `search` ranks and `find_nodes` groups by node.** Outcome wanted: the agent, on both models, finds subjects told
in other words by its tools alone, at a cost that holds on a large corpus, and there is a measured answer to whether
`context.places` is worth opening next.

## Decisions

| # | Decision | Rule |
|---|---|---|
| D1 | Scope | one milestone, five packages; `context.places` (~16 USD) stays outside |
| D2 | #515's bars on `dev-cases-2`, read in `bridge`, the agent's mode | **go** (build and ship): today's `bridge` + 0.12 of the 312 in the first 20, and + 0.22 of the 220 with no shared word in the first 50. By the scout's `hybrid` numbers (0.23, 0.06) that is 0.35 and 0.28; the absolute bars are written into #515 once N1.1 has read today's build and before any way is read. **Target**, reported and stopping nothing: the issue's 0.40 and 0.35 |
| D3 | #515's «retrieval gate not lower» | the MuSiQue set of `tools/retrieval/harness.py` is gone since A3. In its place: (a) a corpus that binds no windows answers `search` as today, held by tests; (b) with windows, the families that name a thing (4 sweeps by type, 10 focused, 10 profiles, 10 rosters, 6 chains, 6 follow-ups) lose in the first 20 no more than 0.02 together and 0.05 any one |
| D4 | Paid reading | `claude-haiku-5-5` and `google/gemma-4-26b-a4b-it`, one pass, against A5H.3's recorded passes. Expected 3.7 USD, up to 7.4 if both need the repeat, **cap 10 USD** |
| D5 | Windows are opt-in per corpus | an optional profile kind `windows`, in no deployment default; the default flips in a follow-up |
| D6 | Room for the map | `places − without ≥ 0.25` and `without ≤ 0.65`, on the build that ships. This row decides room in N1.1 and N1.4. `accepted`, by which version 2 was frozen, stays as it is and is printed; its exit code decides nothing here |
| D7 | When #514 closes | only on what the default stack runs: the chosen arm holds S0b, the sentences and D6 **with windows off**. The reading with windows on is printed beside it |

## Measured for this plan (read-only)

**Scout** on `dev-cases-2`, by scripts outside the repository over the ranking of `hybrid`: the share of the planted
passages in the first 20 / 50:

| Group | n | `hybrid` | best sentence | sentence + 0.3·words |
|---|---|---|---|---|
| subjects, all | 312 | 0.23 / 0.29 | **0.41 / 0.53** | 0.36 / 0.46 |
| shares a word | 92 | 0.72 / 0.83 | 0.97 / 0.97 | 0.93 / 0.98 |
| shares none | 220 | 0.03 / 0.06 | 0.17 / **0.35** | 0.12 / 0.24 |
| the 4 sweeps by a question | 28 | 0.36 / 0.43 | 0.46 / 0.54 | **0.61 / 0.71** |

No single lexical weight serves both kinds of sweep. The agent asks `bridge` (`catalogue.Search.mode`, `loop.nearest`),
which the scout did not read: hence D2.

**Windows on real text** (the repository's splitter, 1,024/128; every 12th text of the lifelong set, 4,147 passages):

| | Sentences a passage | Pieces under 40 characters | After joining them | 2 step 1 | 2 step 2 | 3 step 1 | 3 step 2 |
|---|---|---|---|---|---|---|---|
| `lifelong` | 6.8 | 0.32 | **4.8** (median 120 characters) | 3.9 | 2.7 | 3.1 | 2.2 |
| `dev-cases-2` | 10.7 | 0.08 | 9.9 (median 63) | 8.9 | 5.2 | 7.9 | 4.7 |

A real passage holds half the sentences of a planted one: the store is smaller, and the gain may be smaller too.

| Heap, by 3 rows a page at `halfvec(1024)` and 7 at `halfvec(512)` | Windows | 1024 | 512 |
|---|---|---|---|
| lifelong (44k passages), one sentence | 209k | 545 MiB | 234 MiB |
| lifelong, 3 step 2 | 98k | 254 MiB | 109 MiB |
| 1M passages, one sentence → 3 step 2 | 4.8M → 2.2M | 12.1 → 5.6 GiB | 5.2 → 2.4 GiB |

An HNSW index is about as large again. Writing at the scout's 165 a second: up to 21 minutes for lifelong.

**The code**:

| Fact | In the code | What it changes |
|---|---|---|
| Two vectors of one question | `search` embeds it as a **query**, uncentred. `scoped.search_nodes` embeds it as a **passage**, and `nodes.search` subtracts the growth run's script mean (07 §7.9). Each `embedded` is two gateway requests. A corpus whose embedding profile centres gets no dense search | `find_nodes` takes the pool's vector: design 4, N1.1, N1.4 |
| Where a profile kind is listed | the id check of migrations 0003 and 0044; `common.schema.json`; `coordinator.openapi.yaml`, `ProfileKind`; the coordinator's `ProfileKind` and `OPTIONAL` (outside it a kind needs a deployment default, or the coordinator does not start). `REBUILT` and `PER_BATCH` kinds cannot change on a sealed corpus. `PUT /corpora/{id}` unbinds every kind left out of the request | five places, and a bind that keeps the rest: design 2, N1.2 |
| Requests at once | one agent process has one `Navigation` with 4 slots for all its turns and tools; the 12 things of one `search` go one after another. A5H.3 ran one agent process for each model over one navigation and read both models at once: 8. Navigation's pool is 8 connections, a ninth request waits up to 5 s and fails. PostgreSQL runs on defaults (`shared_buffers` 128 MB, less than the store) | the bar is 8 in flight: N1.2, N1.4 |
| The gateway's vectors | 1,024 long under the stand's profile; `gateway.vectors` refuses another length | a 512 store is cut by the caller: the vector rules |
| The runner's cap | `Spend.allow` adds **every row of the spend file it is given** and reads `design.json`'s `spend.cap`, now 30 under package `A5H`; A5H's file holds 13.09 USD | N1.0 |

Also: candidates are the dense and lexical top 200; dense search is an exact scan; navigation ends a statement at 5 s.
The Stage 0 spike: one HNSW index over the shared partition gives a small corpus beside a big one 0.40 of its
neighbours and refuses vectors of another dimension; an index per corpus 0.998. The database that A5H.3's passes were
asked over is kept, with the lifelong corpus and both of version 2, so no corpus is loaded again.

## The shared design

**1. One unit.** `libs/ig_common/src/ig_common/windows.py`, `windows(text, sentences, step, least, most) -> [(start,
end)]`: cut at `.!?…` and line breaks; a piece under `least` (40) characters joins its neighbour, which also takes up
the torn ends that the chunks' overlap leaves; one over `most` is cut at spaces.

**2. One store.** Migration `ingestion_chunk_windows`: `ingestion.chunk_windows (corpus_id, windows_profile, chunk_id,
ordinal, char_start, char_end, vector halfvec)`, primary key in that order, so that a scope's chunks are met by the
key; partitioned as `chunk_vectors`; the vector `STORAGE PLAIN`. View `ingestion_api.chunk_windows_v1`; function
`ingestion_api.window_search_v1(corpus_id, vector, k)`: the `k` current **chunks** by their best window, with its
offsets. Its body is the seam for an index, its signature stays.

Profile kind `windows`, `{sentences, step, least, most, dimensions}`: **optional** as `summary` and `agent` are,
**bindable after the first seal** and **not rebuilt with the corpus** (in `OPTIONAL`, in neither `REBUILT` nor
`PER_BATCH`), in no deployment default. It is added in the five places above and in SSD 09 §3.2 and 10. A sealed corpus
is bound by `PUT /corpora/{id}` with **its whole profile map plus `windows`**; a kind left out would be unbound.

**Vector rules**, written into the SSD:
- a window is embedded as a passage is, without centring; the question's vector is the query's, with its instruction;
- **one vector of the question** for `search` and for `find_nodes`: the pool's;
- **one space for cosines that are joined.** If the chosen form is 512, one function `windows.cut(vector, 512)`, the
  first 512 and unit length again, is applied to each window before it is stored, to the query before
  `window_search_v1`, and to a passage's stored vector for its part of the score. The gateway's check of 1,024 stays:
  the cut is the caller's, after it, and needs no flag of the embedder;
- another unit or dimension is another profile id; a scan reads one id.

**3. One writer, after the load.** `python -m ig_ingestion windows <corpus>` (`ig_ingestion/windows.py`): embeds
through `gateway.vectors` what has no rows under the bound profile, deletes the rows of retired chunks, ends with
`ANALYZE` (#518's lesson). Idempotent, resumable. A corpus whose embedding profile centres is refused. Not inside
`process_document`, which would delay the first map. `ponytail:` a command now; a queue job after each seal is
[Proposed] in the SSD and a follow-up issue.

**4. One pool in navigation.** `search.pool(...)`: the union of the dense, lexical and window lists, where a corpus
binds windows, and every chunk of it has all its parts, read by key where a list lacks them. `find` ranks the pool;
`nodes.search` groups it, from the same query vector, uncentred.

**5. `bridge` keeps its geometry.** The residual is computed from the seeds' passage vectors, `vector(1024)`; no
`halfvec` enters `BRIDGE`. A bridged chunk from outside the pool, scored today by its passage's cosine, gets its best
window too. Both held by tests on hand-computed vectors.

**6. One bench, no model.** `tools/agent/narrow.py`, grown from the scout scripts; vectors cached outside git.

| Command | Gives |
|---|---|
| `vectors <corpus> <cache>` | passages, windows of each unit, vectors; counts, bytes, seconds |
| `search <set> <corpus> <cache>` | per way and group: share in the first 20, 50, 200, median place |
| `nodes <set> <corpus> <cache>` | per locator arm, windows off and on: S0b, the sentences and D6's room, by `places.py`'s functions; ends with 0 by those three rows |
| `served <set> <corpus>` | the same shares asked of the running `POST /search`, `bridge` and `hybrid` |
| `timed <corpus>` | p50, p95, worst of `window_search_v1`, `/search`, `/nodes:search` with 1, 4 and 8 in flight, and of a search for 12 things |

The bench chooses; the running stand decides: every number that closes an issue is read through the served tools.

## Packages

One issue, one branch `n1/n1.<k>-<slug>`, one PR into `develop` each; the owner merges. Before each PR: tests first,
mutants on every new rule, an independent read-only review of the diff, the full `scripts/check.py`.

### N1.0 Set-up, #521
Plan to `docs/plans/narrow-subjects.md`, GitHub milestone and epic (Ukrainian), roadmap rows. Both issues edited, each
with a comment that says what changed:
- **#515**: D2's bars (absolute numbers after N1.1's first read) and D3's two checks in place of the gate;
- **#514**: its line «no migration» becomes: the locator adds none of its own and changes no HTTP field, and may read
  the window store of #515; room by D6; closed by D7.

`tools/agent/design.json`: `spend.package` `N1` and `spend.cap` 10, and **a spend file of its own**, since the runner
adds up the whole file. The stand is started from the kept database; navigation as it was at A5H.3's passes is kept
beside it as «before».

### N1.1 The bench and the choice (0 USD), #522
`windows.py`, `narrow.py` and tests; in `score.py` the exact paired test of the mean, beside `ahead` (A5H planned it
for A5H.4 and never built it); `places.py` prints the questions at the ceiling (`largest` within 0.05 of `oracle`),
`ahead` on the rest, and D6's row. **First reading:** the scout's rows reproduced, then `served` on today's build in
`bridge`, from which D2's absolute bars are written.

Chosen on `dev-cases-2` and `lifelong` alone, one stage after another so that 12 subjects are not fitted:

| Stage | Compared |
|---|---|
| 1. unit | one sentence; 2 step 1; 2 step 2; 3 step 1; 3 step 2 |
| 2. fusion | `max(passage, window)` + w·words, w of 0, 0.1, 0.3; `max(passage + 0.3·words, α·window)`, α of 1 and 1.2, which takes nothing from a window without shared words; reciprocal ranks of the three lists |
| 3. feedback | off; the question's vector plus the mean of its 3 or 5 best windows as one more list |
| 4. form | 1,024 or 512 dimensions (cut and unit length, as the vector rules say), half precision |
| locator | every arm groups **the pool of the query vector**, computed by the bench and not asked of today's `find_nodes`: depth 100, 200, 400; node score: count, share of the node, or surprise z = (h − N·s/C) / √(N·(s/C)(1 − s/C)) |

Printed beside the locator arms and shipped by none: today's centroid ranking, and the same with the question embedded
as a query, which closes what TQ-6 left open.

**Rules, fixed before a number is read.** A search way must hold D2's go bars and D3(b); of those, the highest share of
«shares none» in the first 50; within 0.02 of it the fewest bytes a passage wins (step 2 and 512 dimensions before
anything larger), then the fewest constants. **Exit:** no way holds the go bars → no store, the limits go into #515.

The locator arm is chosen on the pool **with windows off**: it must hold S0b, the sentences and D6 on `dev-cases-2`,
and S0b off the ceiling on `lifelong`; of those, the highest median share of the sentences. Then:

| What holds | `find_nodes` ships | #514 |
|---|---|---|
| with windows off | the pool's ranking for every corpus; the centroid path and its centring are deleted | closed |
| only with windows on | the pool's ranking where a corpus binds windows, today's elsewhere | stays open until the default binding ships |
| neither | unchanged; the limits go into TQ-6 | closed by its own last branch: `context.places` is not opened |

**The other wording.** What two more wordings of a question add, for `search` and for the grouped nodes, at equal
total: the tool gives three things 20 results together. On `dev-cases-2` the wordings are written blind, by a fresh
reader given the questions and nothing else, and committed before a reading (a planted sentence as a query would find
its own copies); on `lifelong` they are the models' own recorded searches. If the first 20 gain over 0.15, an issue
follows N1.5: one line in the description of `search`, saying what several wordings do, not for which kind of question,
with its own paired reading.

### N1.2 The store, and what it costs, #523
SSD first: `02-ingestion-ssd.md`, `10-contracts-and-data-models.md`, `07-navigation-ssd.md`,
`09-orchestration-messaging-ssd.md` §3.2. Then the migration (the next free number when the branch is cut; grants to
`navigation` and `navigation_reader`), `routines.sql`, the kind in its five places, ingestion's profile set,
`SCHEMA_VERSION` of ingestion and navigation, the writer. Tests: the writer is idempotent and resumable, retired rows
go, a corpus that centres is refused; the coordinator starts with no default of the kind; **a sealed corpus is bound
and keeps its other kinds** (the bind reads the corpus's map and sends it whole with `windows`: of the kinds left out
the coordinator refuses only the fixed ones and drops the rest without a word); an unbound corpus is untouched.

Written for the three corpora of the stand through that bind; vectors, bytes and minutes recorded. `timed` on
`lifelong` decides:
1. **exact scan** if p95 of `window_search_v1` ≤ 1.0 s with **8 in flight**; 1 and 4 in flight and a search for 12
   things are printed. Timed on the Compose defaults; if only `shared_buffers` stands in the way, that setting is the
   rung before an index;
2. else **HNSW**, one partial index per corpus and profile on the column cast to the profile's dimension, made by the
   writer for a corpus past the size where the exact scan fails; smaller corpora stay exact. The body takes 6·k windows
   under `iterative_scan = relaxed_order`, keeps the best of each chunk and sorts again. Accepted at 0.95 of the exact
   scan's 200 chunks;
3. if a search for 12 things is still over 5 s, one call with several vectors is proposed as an issue, not built here.

### N1.3 `search` over the pool, #515
`search.py` (`pool`, the chosen fusion in both modes, the scoped statement `listed`), `api.py` (the bound profile; the
query cut where the form is 512; `scores.window` under `explain`, additive in `navigation.openapi.yaml`), `preview.py`:
where the window outscored the passage, its start counts as one more met word of full weight in `previews`, so that a
common word at the passage's head no longer wins over it and a rare name weighs as much. Tests: the pool by hand; the
vector sent to `window_search_v1` has the profile's length and unit norm; the scope path; `bridge`; without windows
today's answers.

Read: `served` on `dev-cases-2` in `bridge`, D2 and D3; previews of the named families that hold the name, no fewer
than today; `timed` on `lifelong`, no statement ended by the limit; then `test-cases-2` once, recorded as it falls.

### N1.4 `find_nodes` by the pool, #514
`scoped.search_nodes` embeds the question **as a query** and `nodes.search` groups the pool by topic or community, a
chunk counted once a node, scored by the chosen arm; without a vector the words of titles answer, as today; request and
response fields unchanged. **07 §7.9 is amended in this package** (a query, no centring), with `01-toolset-ssd.md` §5.9
and §12 and, where the centroid path goes, its row of `growth_runs_v1` among the read contracts. Tests on levels 0, 1,
2, `parent`, size, the lexical fallback, and that the vector grouped is the one `search` ranks by.

Read with `places.py` through the agent's tools, `dev-cases-2` and `lifelong`, then `test-cases-2` once: S0b, the
sentences and D6's row, **windows off deciding (D7)** and windows on printed; `accepted` is printed and its exit code
is not read. p95 ≤ 1.0 s with 8 in flight, the embedding counted. TQ-6 closed with the numbers; traceability,
`evals/README.md`.

### N1.5 The agents' reading (paid), #524
«Before»: A5H.3's recorded passes. «After»: the same stand and corpora, the new navigation, windows bound; the agent
unchanged, checked by the first request of three questions; both models read at once, as A5H.3 was. 86 questions of
`test-cases-2` with plain-retrieval baselines (they search too) and the 18 lifelong ones; a smoke of two questions
first. It reads the tools with windows bound, which is not yet the default: its result is what the follow-up that flips
the default rests on. Rules per model, fixed before:

| Rule | Holds when |
|---|---|
| R1 gain | over the 16 sweeps that name nothing, mean recall is above «before» with p < 0.05 by the exact paired test (65,536 sign assignments); the 12 by subject and the sign test printed. **At 0.05 ≤ p < 0.10** both arms are asked the 16 twice more, «before» on the kept image, and the medians of three passes are read once at 0.05. The second look adds about 0.01 to the chance of a false gain; the report says so |
| R2 other words | sentences sharing no word that are stated (before 6 and 9 of 223), beside what the tools returned of them; reported |
| R3 harmless | profiles, lists and chains **together** (26) fall by no more than 0.03; the first gate's rules that held before still hold (the open model missed rule 1 before) |
| R4 cost | tool calls and USD a question ≤ 1.25 × before; a miss is reported |
| R5 real corpus | lifelong, 18 questions: fails only if the documents cited are behind «before» with p < 0.05 by the paired test, or the marks inside fall by more than 0.05 from the recorded passes' own share (0.79 and 0.78 in the report) |

Report `docs/reports/narrow-subjects.md`, roadmap rows, README percent. Follow-ups: the queue job with the default
binding (which also closes #514 if it stayed open); the other wording; `context.places` if #514 closed by its first
row, and R1 held on at least one model with R3 on both.

## Spend

| Item | USD |
|---|---|
| N1.0–N1.4 | 0 |
| smoke; 86 questions with baselines; 18 lifelong, both models | 3.7 |
| the repeat of R1, 16 sweeps × 2 passes × 2 arms, for each model that stands at the edge | up to 3.7 |
| **cap** | **10**: `spend.cap` of `design.json`, over N1's own spend file |

## Verification

- `uv run python scripts/check.py` green on every head; mutants named in each PR.
- `narrow.py search` reproduces 0.23 and 0.41 before a new way is believed; `served` reads today's `bridge` first.
- The stand's corpora are bound to `windows` through the coordinator and keep every other kind (`GET` before and
  after).
- `narrow.py served`, `narrow.py timed` and `places.py` on the running stand give the numbers that close #515 and #514;
  `test-cases-2` is read once for each.
- Without windows: recorded searches of the stand asked again, equal answers.
- R1–R5 printed from the runs' records; 20 answers a model read by eye.

## Risks

| Risk | Held by |
|---|---|
| A planted sentence is foreign to its passage, and real passages hold half as many sentences: the gain may shrink | `lifelong` read in N1.1, N1.4 and R5; the report says for which corpus a number holds |
| The locator holds only with windows, which the default stack lacks | D7: #514 stays open, and the report says so |
| A better `search` removes the map's room | D6; then that is the answer on `context.places` |
| Weights and α belong to one embedding model | constants of the chosen way are named with the model; another model is measured again |
| One pass shows only a large gain: under 0.12 on the open model is mostly missed | said in the report; R1's second look |
| Two models at 0.05 each: one chance in ten that one shows a gain without effect | said in the report, as A5H's rule did |

## Left out

`context.places`; the system text and tool descriptions; the queue job and the default binding; several vectors in one
call; another embedding model; an index for `chunk_vectors`; #518 and #519, first in the owner's order and independent
of this.
