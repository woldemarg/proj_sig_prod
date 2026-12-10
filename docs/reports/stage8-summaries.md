# Stage 8: summaries by the chat model (WP8.8)

Question ([12 Stage 8](../ssd/12-implementation-roadmap.md#stage-8-summaries)): with the chat provider bound, does a
run's pre-warm write the top of the hierarchy, and does a summary asked for on demand stream to a reader through the
proxy? How do they compare with the proposal's Phase 4 targets? What do they cost in requests and tokens, and which
`thinking` setting does the `summary` route keep?

## Verdict

These are measurements. As PL-65 has it, the Phase 4 targets are reported in M-demo and claimed with Stage 5.

| Target (proposal, Phase 4) | Measured on the reference corpus | |
|---|---|---|
| pre-warming under 40 minutes | 33 summaries in 16.8 s | met |
| time to first token under 0.5 s | median 0.87 s alone, p95 1.40 s; the provider's own first token averages 0.83 s | not met: the provider's latency |
| a complete summary in 3–5 s under concurrent load | eight at once: median 3.06 s, p95 4.71 s | met |

- **Every stream ended with `done`.** Every summary asked for was stored `fresh`, and all but one were valid on their
  first request. The pre-warm made 34 requests for 33 summaries: one repair.
- **The first token is the model's.** The gateway counts 0.83 s on average from a streamed request's start to the
  provider's first text. Through the proxy, navigation and description, a reader waits 0.87 s (median). The stack
  adds about 0.04 s; the target of half a second is the model's to meet, not the stack's.
- **The route keeps thinking `disabled`** (decision 23). With adaptive thinking, the same five nodes took about twice
  as long to their first text and used 1.8 times the output tokens, for summaries of the same shape and length.
  The owner's reading of the sample may still change this.
- **The run used 57 requests**, and the milestone's ledger holds 64 of its 2,000. A summary costs about 1,000 input
  and 210 output tokens.
- **The input bound holds.** The largest input the provider counted for one request was 1,388 tokens, against the
  profile's `context.max_input_tokens` of 2,000, which the service estimates at three bytes a token. The estimate
  stays on the safe side.
- **The sample of summaries** (06 §12 D-2) went to the owner outside the repository, since it holds the corpus's text.
  It has every stored summary and the five pairs of both `thinking` settings.

## How it was run

`tools/compose/demo.py --model` ran in a Compose project of its own, with `demo.yaml` over the base file:
- **The routes file `gateway.chat.json`.** The stub's embeddings answer the parity route, as for every run of the
  recorded corpus. The `summary` and `summary_adaptive` routes call Claude Haiku through the Anthropic API.
- **The provider's variables** (`env.sample`) reached the gateway from the owner's environment file through
  `--env-file`; no tool read or printed the key.
- **Corpus `demo`**, the reference corpus with its texts (`IG_REFERENCE_JOURNAL`), was bound to the default
  `summary` profile from the start.
- **One run, one pre-warm.** The analytics process was held until the eighth epoch reached the last sealed batch. The
  load was one run (18 level-1 and 13 level-2 communities), one community-passports event and one pre-warm job
  (decision 26).

The phases:

| Phase | What | Model requests |
|---|---|---:|
| pre-warm | the job the coordinator queued after the run's community passports: level 2 and the 20 largest nodes below it | 34 |
| on demand | the 13 largest concepts without a summary, streamed through the proxy as a reader: five one at a time, then eight at once | 13 |
| thinking sample | five pre-warmed nodes under a summary profile on the route `summary_adaptive` (output cap 2,000), then again under the default profile | 10 |

Before each phase the tool checked that the ledger's total and the phase's bound stay within the budget. While the
pre-warm ran it read the gateway's count and would have stopped the run at the budget. After each phase it added
the requests the gateway counted to the ledger. At the end it stopped the gateway, so that no model answers behind
the map until the owner asks for one. The map still shows the 46 summaries stored.

## Measurements

Streams through the proxy, as a reader, from the request to the first `delta` and to `done`:

| Streamed through the proxy | Count | First text, median s | p95 s | Whole, median s | p95 s |
|---|---:|---:|---:|---:|---:|
| on demand, one at a time | 5 | 0.87 | 1.40 | 2.13 | 2.29 |
| on demand, eight at once | 8 | 2.18 | 3.39 | 3.06 | 4.71 |
| thinking adaptive, one at a time | 5 | 2.14 | 2.76 | 3.10 | 4.00 |
| thinking disabled again, one at a time | 5 | 0.95 | 1.30 | 1.99 | 2.44 |

Under load the first text waits for a generation slot. The description process runs four generations at once
(`IG_DESCRIPTION_PREWARM_CONCURRENCY`), as many as the route's `max_concurrency` lets in, so of eight readers four
wait for a slot. The whole summary stays within the target. More slots are a setting, bounded by the provider's rate
limits.

The gateway's own counters (`/metrics`):

| Route | Requests | Mean s per request | First token, mean s | Tokens |
|---|---:|---:|---:|---:|
| `summary` | 52 | 1.85 | 0.83 | 60,374 |
| `summary_adaptive` | 5 | 2.78 | 1.78 | 7,766 |

Every request answered `ok`. The pre-warm's requests are not streamed, so the first-token mean is over the 18
streamed ones.

Tokens per stored summary, from the provider's usage that each summary row keeps:

| Summaries | Count | Input tokens | Output tokens | Requests per summary |
|---|---:|---:|---:|---:|
| pre-warmed | 33 | 919 | 211 | 1.03 |
| on demand | 13 | 1,023 | 222 | 1.00 |
| sample, thinking adaptive | 5 | 1,174 | 380 | 1.00 |
| sample, thinking disabled | 5 | 1,174 | 209 | 1.00 |

The 46 stored summaries have bodies of 414 to 800 characters (median 601), within the profile's 100 to 1,200, and
link one to six neighbouring nodes.

## The `thinking` setting

On the same five nodes, under the same prompt and input, adaptive thinking:
- thought on four of the five: its output tokens per summary were 200 to 570, against 197 to 255;
- took 2.14 s to the first text (median) against 0.95 s, and 3.10 s to the end against 1.99 s;
- wrote summaries of the same shape: bodies of 489 to 692 characters, against 541 to 715, and 12 links in all,
  against 10.

Nothing in the numbers asks for the slower setting. The route keeps `disabled`, the setting 08 §9 starts from. The
sample holds both texts of each pair for the owner's reading.

## What is left

- **WP8.9, the milestone gate.** It runs the whole path with summaries on the recorded corpus and on the live one, in
  two parts with `summary` bound from the start. The live corpus's routes file with summaries, `gateway.live-chat.json`,
  holds the host's Qwen3 embeddings and the `summary` route.
- **For the owner:** the sample's quality and its language rule (D-2), and whether `thinking` stays `disabled`.
- **Stage 5** claims the Phase 4 targets (PL-65). The first-token target depends on the provider's latency, not on
  the stack.
