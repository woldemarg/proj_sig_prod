# Stage 8: summaries by the chat model (WP8.8)

> M-run removed `demo.yaml`, the routes files `gateway.chat.json` and `gateway.live-chat.json`, and `demo.py --live`
> (PL-103); the history at M-demo's merge (`f95cd48`) keeps them. `demo.py --model` now runs over `models.yaml`.

Question ([12 Stage 8](../ssd/12-implementation-roadmap.md#stage-8-summaries)): with the chat provider bound, does a
run's pre-warm write the top of the hierarchy, and does a summary asked for on demand stream to a reader through the
proxy? How do they compare with the proposal's Phase 4 targets? What do they cost in requests and tokens, and which
`thinking` setting does the `summary` route keep?

## Verdict

These are measurements. As PL-65 has it, the Phase 4 targets are reported in M-demo and claimed with Stage 5.

| Target (proposal, Phase 4) | Measured on the reference corpus | |
|---|---|---|
| pre-warming under 40 minutes | 33 summaries in 17.6 s | met |
| time to first token under 0.5 s | median 0.96 s alone (the largest 1.11 s); of that, 0.81 s from the gateway's receipt of the request to the provider's first text | not met: mostly the provider's latency |
| a complete summary in 3–5 s under concurrent load | eight at once: median 2.98 s, the slowest 4.77 s | met |

- **Every stream ended with `done`.** Every summary asked for was stored `fresh`. The pre-warm made 36 requests for
  its 33 summaries: three took a repair.
- **The first token is mostly the model's.** For the same five requests, one at a time, a reader saw the first text
  after 0.96 s on average. The gateway saw the provider's first text 0.81 s after it received the request; that time
  includes the gateway's connection to the provider. The 0.15 s left is the stack in front of the gateway: the proxy,
  navigation's relay, and description's claim and context. The target of half a second needs a faster model or
  provider, not a faster stack.
- **The route keeps thinking `disabled`** (decision 23). Adaptive thinking chose to think on six of ten requests over
  two runs. When it did, a summary used 1.5 to 2.4 times the output tokens. In the run where it thought on four of
  five, its median first text came 2.3 times later. The summaries were of the same shape and length either way. The
  owner's reading of the sample may still change this.
- **Cost.** The run made 59 requests and used 69,607 tokens, input and output together: about 1,000 input and 230
  output tokens per summary. At that rate decision 26's 2,000 requests would use about 2.4 million tokens, under the
  6 million it estimated. Up to this run the milestone made 123 requests: the WP8.2 smoke's 7, an earlier run
  of this package's 57, and this run's 59. The owner then set the budget at 4,000 requests, counted afresh from
  2026-12-10 (PL-93).
- **The input bound holds.** For a summary made in one request, the provider counted at most 1,394 input tokens. The
  profile's bound, `context.max_input_tokens`, is 2,000 tokens estimated at three bytes a token. The estimate stays on
  the safe side on this corpus.
- **The sample of summaries** (06 §12 D-2) went to the owner outside the repository, since it holds the corpus's
  text. It holds every stored summary, and the five sample nodes' summaries pre-warmed, under adaptive thinking and
  again with thinking disabled.

## How it was run

`tools/compose/demo.py --model` ran in a Compose project of its own, with `demo.yaml` over the base file:
- **The routes file `gateway.chat.json`.** The stub's embeddings answer the parity route, as for every run of the
  recorded corpus. The `summary` and `summary_adaptive` routes call Claude Haiku through the Anthropic API.
- **The provider's variables** (`env.sample`) reached the gateway from the owner's environment file through
  `--env-file`. No tool read or printed the key, and no log of the project holds it.
- **Corpus `demo`**, the reference corpus with its texts (`IG_REFERENCE_JOURNAL`), was bound to the default `summary`
  profile from the start.
- **One run, one pre-warm.** The analytics process was held until the eighth epoch reached the last sealed batch. The
  load gave one run (18 level-1 and 13 level-2 communities), one community-passports event and one pre-warm job
  (decision 26).

The phases:

| Phase | What | Model requests |
|---|---|---:|
| pre-warm | the job the coordinator queued after the run's community passports: level 2 and the 20 largest nodes below it | 36 |
| on demand | the 13 largest concepts without a summary, streamed through the proxy as a reader: five one at a time, then eight at once | 13 |
| thinking sample | five pre-warmed nodes under a summary profile on the route `summary_adaptive` (output cap 2,000), then again under the default profile | 10 |

The tool guarded the budget throughout:
- before each request a phase made, and while the pre-warm ran, it read the gateway's count, requests in flight
  included, and would have ended the run at the budget;
- after each phase it added the requests the gateway counted to the ledger;
- at the end it stopped the gateway, so that no model answers behind the map until the owner asks for one. The map
  still shows the 46 summaries stored.

An earlier run of the same sequence, before the independent review's fixes to the tool, gave the same picture:
- the pre-warm: 33 summaries in 16.8 s;
- on demand, one at a time: the first text after 0.87 s (median);
- eight at once: whole summaries in 3.06 s (median).

## Measurements

Streams through the proxy, as a reader, from the request to the first `delta` and to `done`. With five or eight
streams a percentile says no more than the slowest one, so the table gives the slowest:

| Streamed through the proxy | Count | First text, median s | Slowest s | Whole, median s | Slowest s |
|---|---:|---:|---:|---:|---:|
| on demand, one at a time | 5 | 0.96 | 1.11 | 2.04 | 2.20 |
| on demand, eight at once | 8 | 2.01 | 3.21 | 2.98 | 4.77 |
| thinking adaptive, one at a time | 5 | 0.99 | 1.64 | 2.23 | 2.73 |
| thinking disabled again, one at a time | 5 | 0.82 | 1.00 | 1.99 | 2.31 |

**Under load the first text waits for a generation slot.**
- The description process runs four generations at once (`IG_DESCRIPTION_PREWARM_CONCURRENCY`), as many as the
  route's `max_concurrency` lets in, so of eight readers four wait for a slot.
- The whole summary stays within the target.
- More slots are a setting, bounded by the provider's rate limits.

The gateway's own counters (`/metrics`):

| Route | Requests | Mean s per request | First text, mean s | Tokens |
|---|---:|---:|---:|---:|
| `summary` | 54 | 1.83 | 0.82 | 62,269 |
| `summary_adaptive` | 5 | 2.01 | 1.00 | 7,338 |

Every request answered `ok`. The pre-warm's requests are not streamed, so the first-text mean is over the 18 streamed
ones.

The stored summaries, from the provider's usage that each summary row keeps:

| Summaries | Count | Input tokens | Output tokens | Requests per summary | Body, characters | Links |
|---|---:|---:|---:|---:|---|---|
| pre-warmed | 33 | 955 | 227 | 1.09 | 436–769, median 614 | 1–5 |
| on demand | 13 | 1,024 | 221 | 1.00 | 486–913, median 686 | 2–3 |
| sample, thinking adaptive | 5 | 1,166 | 301 | 1.00 | 534–720, median 642 | 1–5 |
| sample, thinking disabled | 5 | 1,167 | 246 | 1.00 | 592–841, median 701 | 1–5 |

Every body is within the profile's 100 to 1,200 characters.

## The `thinking` setting

On the same five nodes, under the same prompt and input, adaptive thinking was compared with the default:

| Run | Thought on | Output tokens per summary, adaptive vs disabled | First text, median s, adaptive vs disabled |
|---|---:|---|---|
| this run | 2 of 5 | 301 vs 246 | 0.99 vs 0.82 |
| the earlier run | 4 of 5 | 380 vs 209 | 2.14 vs 0.95 |

It is counted as having thought where its output was well above the same node's other summaries: 326 to 570 tokens,
against 197 to 281, 1.5 to 2.4 times as many. Its summaries had bodies and links of the same range as the others. The
counts per pair come from the two samples.

Nothing in the numbers asks for the slower setting, and the route keeps `disabled`, the setting 08 §9 starts from.
The sample holds each node's texts under both settings for the owner's reading.

## What is left

- **WP8.9, the milestone gate.** It runs the whole path with summaries, on the recorded corpus and on the live one.
  - The live corpus goes in two parts, with `summary` bound from the start.
  - Its routes file, `gateway.live-chat.json`, holds the host's Qwen3 embeddings and the `summary` route.
- **For the owner:** the sample's quality and its language rule (D-2), and whether `thinking` stays `disabled`.
- **Stage 5** claims the Phase 4 targets (PL-65). The first-token target depends on the provider's latency, not on
  the stack.
