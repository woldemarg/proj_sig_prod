# M2: prototype parity, the retrieval gate (WP4.9)

Question ([07 §10](../ssd/services/07-navigation-ssd.md#10-testing-and-acceptance-criteria), criteria 1 and 2;
[12 Stage 4](../ssd/12-implementation-roadmap.md#stage-4-read-path-v0-and-the-retrieval-gate); plan decision 16):
does the deployed service, queried over HTTP through the proxy, keep the prototype's bridge query? The proposal's
Phase 1 gate asks for no regression of recall@5; the owner's rule of 2026-12-06 judges it.

## Verdict

**The gate passes.** On the 1,600 test questions the service's `bridge` gives recall@5 0.6016 against the
prototype's 0.6028 in process: −0.0011 [−0.0052, +0.0032], an interval not wholly below zero, and above the service's
own `hybrid` (0.5817). The bridge step is exact: from the same seeds it reaches the prototype's passages for
every one of the 3,200 MuSiQue questions, as it does for the 200 seed sets of the reference corpus.

| | |
|---|---|
| Layer (a), the port | the SQL bridge step's chunks equal the prototype's `EntityGraph.bridges` for 3,200 of 3,200 questions (development and test), from the reference's own seeds; on the reference corpus for the 200 seed sets, with the top 5 of the same base scores (WP4.6, criterion 1); in two of them, cases 35 and 81, the base's second and third scores differ by less than 1e-6, so the ranking takes the prototype's seeds and which of the two the base picks is not compared (decision 16); the ranking functions equal the prototype's on recorded inputs (WP4.6) |
| Layer (b), the test split | `bridge` 0.6016 against 0.6028: −0.0011 [−0.0052, +0.0032]. `hybrid` 0.5817 against 0.5850: −0.0033 [−0.0067, +0.0003]. The service's `bridge` minus the in-process `hybrid` (0.585): +0.0166. The `bridge` difference lies inside the prototype's parity margin of 0.02 |
| The rule | the interval of (service − in process) `bridge` is not wholly below zero, and the service's `bridge` is above its `hybrid`: both hold on the test split, run once, and on the development split |
| Recorded vectors | each hit's dense score equals the recorded vectors' cosine to 2.5e-07: the stub replayed the recorded question vectors and the service read the recorded passage vectors |
| Live question vectors | agree with the recorded ones: mean cosine 1.00000005, lowest 0.99999991, over 1,600 questions. With them, `bridge` 0.6016 against 0.6028, −0.0011 [−0.0052, +0.0032]; `hybrid` 0.5817; the rule holds |
| No graph database (E-22) | no service, tool, dependency or Compose service reads one; the gate corpus, its name layer and every search are PostgreSQL |

## How it ran

```text
uv run python tools/retrieval/harness.py replay <IG_GATE_REPLAY, an absolute path>
docker compose -f deploy/compose/compose.yaml -f deploy/compose/gate.yaml up --wait --build
<the prototype's interpreter> tools/retrieval/harness.py bridges bridges.json
uv run python tools/retrieval/harness.py sets <database URL> gate bridges.json sets.json
uv run python tools/retrieval/harness.py run dev gate dev.json
uv run python tools/retrieval/harness.py run test gate test.json
<the prototype's interpreter> tools/retrieval/embedder.py <model folder> served.jsonl
IG_GATE_ROUTES=gateway.live.json docker compose ... up --wait llm-gateway
uv run python tools/retrieval/harness.py run test gate live.json
uv run python tools/retrieval/harness.py vectors served.jsonl vectors.json
```

The host server, `gateway.live.json` and `IG_GATE_ROUTES` left the repository with M-run's model override (PL-96,
PL-103), and can be read in the history at M-demo's merge; the live check now runs on `models.yaml`
([11 §2.1](../ssd/infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)).

**The corpus.** The gate corpus of WP4.2 ([stage4-gate-corpus](stage4-gate-corpus.md)): the 31,869 MuSiQue passages, a
chunk each, with the recorded passage vectors and mentions, its name layer equal to the prototype's. The Compose project
of this branch migrated it forward; nothing in it was rebuilt.

**The override.** `deploy/compose/gate.yaml` gives the gateway the corpus's route `embedding_qwen3`
(`gateway.gate.json`). For the verdict run the stub answers it with the recorded question vectors: `harness.py replay`
writes each under the text the gateway sends, the profile's query prefix and the question. A text the file lacks, such
as the gateway's start-up probe, gets a seeded vector of their dimension (PL-48).

**The harness.** `harness.py run` sends every question of a split through the proxy, as role `reader`, in `hybrid` and
`bridge` with `k = 5`, four requests at a time, and checks that each search ran in its mode (no lexical fallback). It
reads each hit's passage from the chunk endpoint, and scores recall@5 against the question's gold passages. The
in-process numbers are the prototype's recorded rows of the confirmed result, every passage a candidate. The paired
bootstrap is the prototype's: the mean of (service − in process) over 1,000 resamples of the questions with seed 42,
and its 2.5 and 97.5 percentiles; on a fixed input it gives the prototype's numbers (`test_harness.py`). Then, on every
16th question one at a time, it times each mode and the one- and two-hop subgraph of the bridge's two seeds.

**Layer (a).** `harness.py bridges` computes, with the prototype's own modules, each question's base ranking (the
cosine plus 0.1 times the min-max scaled BM25 over every passage), its top 2 and the passages that `EntityGraph.bridges`
reaches from them through names the question does not hold. `harness.py sets` runs the service's `BRIDGE` statement as
role `navigation` from the same two seeds, with the question's word sequences, and compares the passages it reaches,
the seeds with them.

## The development split

`n` and the lexical configuration were fixed on these questions and then frozen: 200 candidates of each list, the
BM25 score in SQL (PL-42, PL-43), a lexical score of 0 outside the lexical list (PL-45). They are the service's
defaults, and the lexical spike had chosen them on the same questions in process; the service gives the spike's
number for them, 0.6088.

| | service | in process | (service − in process) [95 %] | questions that differ (up / down) |
|---|---:|---:|---|---|
| `bridge` | 0.6088 | 0.6041 | +0.0047 [+0.0009, +0.0085] | 50 (35 / 15) |
| `hybrid` | 0.5899 | 0.5965 | −0.0066 [−0.0105, −0.0033] | 47 (12 / 35) |

## The test split

Run once, on the frozen configuration.

| | service | in process | (service − in process) [95 %] | questions that differ (up / down) |
|---|---:|---:|---|---|
| `bridge` | 0.6016 | 0.6028 | −0.0011 [−0.0052, +0.0032] | 60 (29 / 31) |
| `hybrid` | 0.5817 | 0.5850 | −0.0033 [−0.0067, +0.0003] | 47 (18 / 29) |

A question's recall@5 is a share of its two to four gold passages, so a difference is a quarter, a third, a half or
two thirds. The service's ranking differs from the prototype's only in its candidate lists and its lexical scores:
PostgreSQL's `simple` lexemes in place of the kit's `\w+` tokens, and BM25 over a candidate union in place of every
passage ([stage4-lexical-spike](stage4-lexical-spike.md)). `hybrid` weighs the lexical score three times as much as
the bridge's base does, and loses more.

## The live run

The gateway's route reached Qwen3-Embedding-0.6B on the host's GPU, made as the recorded vectors were: the same
revision of the model, float32, at most 1,024 tokens, unit length (`tools/retrieval/embedder.py`). The server loaded
the model only after checking that the GPU had 4 GiB free; the GPU held less than 3 GiB in all while it ran. It
logged every text it embedded; `harness.py vectors` compares each logged vector with the recorded one by its text, the
profile's query prefix and the question.

Two attempts stopped early, after about 650 and 290 searches: in one second, three embeddings waited past the 2 s
that the gateway allows for a connection and navigation for a search's vector, while the others took 0.1 to 0.25 s,
and their searches fell back to lexical, which the harness refuses to count. The server then spoke HTTP/1.0, so the
gateway opened a connection to the host for every question, and a connection occasionally stalled. With HTTP/1.1 the
gateway keeps its connections, and the run was repeated from the start under the same settings as the verdict run;
its numbers are those below.

| | |
|---|---|
| Questions embedded | 1,600; texts that are no question of the set: 1 (the gateway's start-up probe) |
| Cosine to the recorded vector | mean 1.00000005, lowest 0.99999991: at least 0.999, so the prefix bytes are the ones the vectors were made with |
| `bridge` | 0.6016 against 0.6028 in process: −0.0011 [−0.0052, +0.0032] |
| `hybrid` | 0.5817 against 0.5850: −0.0033 [−0.0067, +0.0003] |
| The owner's rule | holds; per question, `bridge` differs on 60 and `hybrid` on 47, the questions of the verdict run |
| Dense scores | at most 8.5e-07 from the recorded cosines |
| Search time, p50 / p95, ms | lexical, `hybrid`, `bridge`: 504 / 660; 1,127 / 1,380; 1,210 / 1,530; the model on the host adds about 192 ms to the verdict run's `hybrid` |

## Time

Through the proxy, one request at a time, on 100 questions of each split (every 16th), with the
recorded vectors; p50 / p95 in milliseconds.

| run | lexical | `hybrid` | `bridge` | one hop | two hops |
|---|---:|---:|---:|---:|---:|
| development | 456 / 602 | 892 / 1,098 | 999 / 1,265 | 16 / 22 | 41 / 73 |
| test | 474 / 660 | 935 / 1,140 | 1,053 / 1,292 | 15 / 26 | 36 / 64 |

`lexical` is the BM25 statement and the snippets. `hybrid` adds the question's embedding through the gateway and the
exact dense scan, which reads all 31,869 vectors (about 130 MB) for every search: about 0.46 s. `bridge` adds its one
statement from the two seeds: about 0.12 s. The expansions start from the bridge's two seeds over every relation of v0.
The prototype's whole bridge query takes about 6 ms in process ([07 §4](../ssd/services/07-navigation-ssd.md)).

## For Stage 5

- **The dense scan.** Exact search reads every vector of the corpus, which PostgreSQL keeps out of line, for each
  search. After the stack started, the first searches took more than the navigation API's 5 s statement timeout,
  until the vectors were cached: they are larger than PostgreSQL's default 128 MB of shared buffers. Warm, the scan
  takes about 0.46 s at 31,869 chunks. The per-corpus vector index of Stage 5 (PL-30) is the remedy; the gate needs
  the exact scan, so that no approximation confounds it.
- **The lexical step.** The BM25 score in SQL ranks every chunk the question's OR query matches, nearly all of them:
  about 0.47 s at the median.

## Checks

- `tools/retrieval/test_harness.py`: recall@5, the bootstrap against the prototype's numbers, the replay file's texts,
  the live check's agreement and its prefix bytes. `services/llm_gateway/tests/test_gateway.py`: the stub's replay.
- Hand mutants of the replay and the harness, each killed by a test or a run (listed in the pull request).
- The development and test runs' files hold every question's recall in both modes; the differences of the test run
  are below.

## Differences per question, test split

### `bridge`

| question | service | in process |
|---|---:|---:|
| `q_e8695a77167a` | 0.000 | 0.667 |
| `q_0f58135220ba` | 0.500 | 1.000 |
| `q_139fac12a4d6` | 0.500 | 1.000 |
| `q_145d67b735be` | 0.500 | 1.000 |
| `q_1563954d203d` | 0.500 | 1.000 |
| `q_3d06f18e972e` | 0.500 | 1.000 |
| `q_5f6617d5d494` | 0.500 | 1.000 |
| `q_7539d364ab77` | 0.500 | 1.000 |
| `q_8954f6602373` | 0.500 | 1.000 |
| `q_9a985c684910` | 0.500 | 1.000 |
| `q_a33855963180` | 0.500 | 1.000 |
| `q_ae367d28b36e` | 0.500 | 1.000 |
| `q_b314a6f22a40` | 0.000 | 0.500 |
| `q_c42eba3443a1` | 0.500 | 1.000 |
| `q_cb315a45c568` | 0.500 | 1.000 |
| `q_cc61f39ffb35` | 0.500 | 1.000 |
| `q_df9c74184ab6` | 0.000 | 0.500 |
| `q_ee41f0d55037` | 0.500 | 1.000 |
| `q_f380cc6a8b86` | 0.500 | 1.000 |
| `q_fb5f3356eb64` | 0.500 | 1.000 |
| `q_cb6c219017c3` | 0.667 | 1.000 |
| `q_34f60c2e9f0f` | 0.333 | 0.667 |
| `q_759f61ea0487` | 0.000 | 0.333 |
| `q_8b4315187653` | 0.000 | 0.333 |
| `q_ba8844aae11e` | 0.333 | 0.667 |
| `q_d6bb2d92f797` | 0.333 | 0.667 |
| `q_e5473415f10d` | 0.333 | 0.667 |
| `q_f0d9c09afe94` | 0.333 | 0.667 |
| `q_abc9fe2cc134` | 0.750 | 1.000 |
| `q_b7e233fa7f28` | 0.000 | 0.250 |
| `q_b93f1fdd026d` | 0.000 | 0.250 |
| `q_2d09d70da314` | 0.500 | 0.250 |
| `q_708b3acaa4af` | 0.500 | 0.250 |
| `q_77ec1fffb1ea` | 0.250 | 0.000 |
| `q_0c1e7a451adf` | 0.333 | 0.000 |
| `q_3c6f2fa51369` | 0.667 | 0.333 |
| `q_3d898e8c06c4` | 0.333 | 0.000 |
| `q_8e85e785acdb` | 0.667 | 0.333 |
| `q_93f141728265` | 0.667 | 0.333 |
| `q_9b05d25d9083` | 0.667 | 0.333 |
| `q_a492824e3e2d` | 0.667 | 0.333 |
| `q_ac1efdb510fd` | 0.667 | 0.333 |
| `q_af6e09d04fe1` | 0.667 | 0.333 |
| `q_c76b44e6c278` | 0.667 | 0.333 |
| `q_ce7bbd7f2fe0` | 0.333 | 0.000 |
| `q_fe4458d9a053` | 0.667 | 0.333 |
| `q_5c00bfde427f` | 1.000 | 0.500 |
| `q_6e206936a428` | 0.500 | 0.000 |
| `q_75a866d0c19a` | 1.000 | 0.500 |
| `q_7d46a263cc5e` | 1.000 | 0.500 |
| `q_b45579d68acf` | 1.000 | 0.500 |
| `q_bf6b0a71f307` | 1.000 | 0.500 |
| `q_c47f6141bc0e` | 1.000 | 0.500 |
| `q_c57403339f61` | 1.000 | 0.500 |
| `q_d67484ed3af8` | 1.000 | 0.500 |
| `q_d80daa6ae44d` | 1.000 | 0.500 |
| `q_e15e0be13ff6` | 1.000 | 0.500 |
| `q_e229d1bc4d81` | 0.500 | 0.000 |
| `q_f2072d8afcc1` | 1.000 | 0.500 |
| `q_fefbca1e0399` | 1.000 | 0.500 |

### `hybrid`

| question | service | in process |
|---|---:|---:|
| `q_10498eca31f3` | 0.500 | 1.000 |
| `q_129b2f200790` | 0.500 | 1.000 |
| `q_1f98a3c17bc8` | 0.000 | 0.500 |
| `q_245bce76c022` | 0.500 | 1.000 |
| `q_30cd3e6db249` | 0.500 | 1.000 |
| `q_36354d7cda10` | 0.500 | 1.000 |
| `q_375d4884e61a` | 0.500 | 1.000 |
| `q_6f94f73cf735` | 0.000 | 0.500 |
| `q_880825bef06d` | 0.500 | 1.000 |
| `q_a659df2d5d21` | 0.500 | 1.000 |
| `q_a7cd54e75b1d` | 0.000 | 0.500 |
| `q_a9c698fa2a12` | 0.500 | 1.000 |
| `q_b2d5eeb9fcdb` | 0.500 | 1.000 |
| `q_bacb8f7027ac` | 0.500 | 1.000 |
| `q_cd98f7a11a1b` | 0.000 | 0.500 |
| `q_cdc6fb1f67c5` | 0.500 | 1.000 |
| `q_f6db5c3ea63d` | 0.000 | 0.500 |
| `q_1bcd79ad955c` | 0.333 | 0.667 |
| `q_33f4f746ada8` | 0.333 | 0.667 |
| `q_5e7db224eeea` | 0.333 | 0.667 |
| `q_679b23562e6d` | 0.333 | 0.667 |
| `q_6c64366d68b7` | 0.333 | 0.667 |
| `q_a492824e3e2d` | 0.000 | 0.333 |
| `q_cb6c219017c3` | 0.333 | 0.667 |
| `q_d46e1032aa0f` | 0.333 | 0.667 |
| `q_10858d1e1287` | 0.250 | 0.500 |
| `q_14eddb2ca789` | 0.500 | 0.750 |
| `q_b93f1fdd026d` | 0.000 | 0.250 |
| `q_de59e6ce2b95` | 0.500 | 0.750 |
| `q_6109588cf963` | 0.750 | 0.500 |
| `q_708b3acaa4af` | 0.500 | 0.250 |
| `q_77ec1fffb1ea` | 0.250 | 0.000 |
| `q_9822deb9a9e4` | 0.500 | 0.250 |
| `q_6790197a1931` | 0.333 | 0.000 |
| `q_8019821ea1f8` | 0.667 | 0.333 |
| `q_83313cf31ae0` | 0.667 | 0.333 |
| `q_aef477283d07` | 0.667 | 0.333 |
| `q_c9026578ae75` | 0.667 | 0.333 |
| `q_f5998b60cd89` | 0.667 | 0.333 |
| `q_2897374a7613` | 1.000 | 0.667 |
| `q_067aa23facf3` | 1.000 | 0.500 |
| `q_3486e79bd959` | 1.000 | 0.500 |
| `q_467c709ce472` | 1.000 | 0.500 |
| `q_bc9bb2870c08` | 1.000 | 0.500 |
| `q_c06a7dfd9a35` | 1.000 | 0.500 |
| `q_cdea8fb945a2` | 1.000 | 0.500 |
| `q_eb154510f7be` | 1.000 | 0.500 |
