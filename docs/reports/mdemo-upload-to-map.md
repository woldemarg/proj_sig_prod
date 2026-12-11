# M-demo: upload to map (WP8.9, the milestone gate)

> M-run removed `demo.yaml`, the routes files `gateway.chat.json` and `gateway.live-chat.json`, and `demo.py --live`
> (PL-103); the history at M-demo's merge (`f95cd48`) keeps them. `demo.py --model` now runs over `models.yaml`.

Question ([12 §2](../ssd/12-implementation-roadmap.md), M-demo): does a person who uploads documents get a map of them
in a browser, with communities in two levels above the concepts, every node described without a model, a summary per
node from a chat model, search, and the way from a node down to its chunks and across by an entity? Does it hold on
the recorded reference corpus, and on articles uploaded and embedded live?

## Verdict

**M-demo passes its gate.** No scale gate is claimed (Stage 5).

- On the recorded reference corpus, with Claude Haiku bound from the start, the upload gives one run, one pre-warm of 33 summaries in 19.3 s, and a served map whose 13 top-level circles all show a title; summaries asked for on demand stream through the proxy, and every stream ends with `done`.
- The live upload, in two parts with `summary` bound from the start, gives one run and one pre-warm per part: all 39, then all 55, top-level circles show a title. The second part turns 4 summaries stale and closes 12, and none of the 12 nodes that left `active` is served a summary as current (06 §10 criterion 3).
- Criteria 3 and 4 of [06 §10](../ssd/services/06-description-reconciliation-ssd.md#10-testing-and-acceptance-criteria)
  and the chat rows of [08 §10](../ssd/services/08-llm-gateway-ssd.md#10-testing-and-acceptance-criteria) have tests,
  listed below; criterion 3 is also checked on both stacks.
- The stage review of Stage 8 found no must-fix. Its three should-fix findings and two nits are fixed in this package
  (PL-94), and the milestone's over-engineering audit cut what it found, but one tooling copy the owner keeps.

The stage gates before this one: [Stage 6](stage6-communities.md), [Stage 7](stage7-passports.md),
[Stage 9](stage9-mind-map.md) and the Stage 8 measurements ([Stage 8](stage8-summaries.md)).

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 06 §10.3 no summary is served as current for a node that is not `active` | `tests/test_description_api.py::test_a_node_that_is_not_active_is_not_found_with_its_successors_whatever_its_row_holds`; `tests/test_description_summaries.py` (a closed row is never claimed); `demo.py --model` and `demo.py --live` on their stacks: for every summary row whose node is no longer active, its details show no `fresh` summary and asking for one is `not_found` |
| 06 §10.4 a run on an unchanged graph makes no summary stale | `tests/test_description_prewarm.py::test_a_run_s_top_level_and_largest_nodes_are_generated_once_and_a_run_that_changes_nothing_prewarms_nothing`; `tests/test_description_communities.py` (a continuation of the same members stays fresh). The API cannot ask for a second run on the same epoch, so the proof is at the handlers |
| 08 §10.1 an unknown route is `404` and reaches no provider | `services/llm_gateway/tests/test_chat.py::test_a_chat_route_is_no_embeddings_route_and_an_unknown_one_is_not_found` |
| 08 §10.2 a provider's `429` reaches the caller as `429` with `Retry-After` | `test_chat.py::test_a_provider_429_reaches_the_caller_as_429_with_retry_after` |
| 08 §10.4 with the first chat backend failing, the fallback answers and is named | `test_chat.py::test_the_fallback_answers_after_a_failure_before_any_output_and_is_named`, `::test_a_failure_before_the_first_text_is_a_plain_error_and_the_fallback_may_answer` |
| 08 §10.5 a completion's token usage is in the response and the metrics | `test_chat.py::test_the_token_usage_of_a_completion_is_in_its_response_and_in_the_metrics`; streamed: `::test_a_stream_is_the_completion_in_chunks_of_the_contract_with_the_usage_last_then_done` |
| 08 §10.6 exactly one upstream attempt per backend | `test_chat.py::test_a_provider_answer_maps_to_its_error_after_exactly_one_attempt`, `::test_a_refusal_a_rejected_request_or_a_rate_limit_is_not_tried_again_elsewhere` |
| 12 M-demo: upload to a served map with summaries on the recorded corpus | `demo.py --model` (below) |
| 12 M-demo: the live corpus's run beside it | `demo.py --live` with summaries (below) |

## The recorded corpus with summaries

`tools/compose/demo.py --model` on a fresh Compose project with `demo.yaml` and the routes file `gateway.chat.json`:
the stub's embeddings for the recorded vectors, Claude Haiku behind the `summary` route. Corpus `demo` is bound to
every kind from the start, `summary` included; the analytics process is held while the recorded mentions and the
reference corpus with its texts are imported, and started once the newest epoch reaches the eighth batch.

- **One run, one pre-warm.** The eight epochs gave one run, on the eighth: 18 level-1 and 13 level-2 communities, as
  at the Stage 7 and Stage 9 gates. Its pre-warm wrote 33 summaries in 19.3 s with 34 requests (one repair): the
  13 level-2 communities and the 20 largest nodes below them. Every other node with a passport has no summary until
  a reader asks for one.
- **The served map shows the summaries.** All 13 circles of the map's top level have a title.
- **On demand through the proxy,** as a reader, every stream ended with `done`:

  | streamed through the proxy | count | first text, median s | slowest | whole, median s | slowest |
  |---|---:|---:|---:|---:|---:|
  | one at a time | 5 | 0.99 | 1.73 | 2.11 | 2.71 |
  | eight at once | 8 | 2.26 | 3.56 | 3.34 | 4.69 |
  | thinking adaptive, one at a time | 5 | 2.86 | 3.48 | 3.74 | 4.33 |
  | thinking disabled again, one at a time | 5 | 1.04 | 1.27 | 2.30 | 2.53 |

  For the same five requests the gateway saw the provider's first text 0.94 s after it received the request, the
  reader 1.13 s after asking: the model's latency, as in [Stage 8](stage8-summaries.md#verdict). These numbers
  repeat WP8.8's within the provider's spread, and gate nothing.
- **Tokens.** A summary takes about 920 to 1,020 input and 220 output tokens in one request; the largest input of a
  summary made in one request was 1,421 tokens, under the profile's bound of 2,000.
- **Criterion 3 on the stack.** No node of this corpus left `active`: one run, nothing retired, so the stack's check
  holds trivially here, and the live corpus's second part carries it.
- The gateway is stopped at the end, so no model answers behind this map; its stored summaries are still served.

## The live corpus with summaries

`tools/compose/demo.py --live fixtures/reference/titles.txt` in a Compose project of its own, with `demo.yaml` and
the routes file `gateway.live-chat.json`: the host's Qwen3 server embeds, GLiNER extracts on the host's GPU while the
stack's entity process is stopped, and Claude Haiku writes summaries. Corpus `live` binds the Qwen3 embedding profile,
the `qwen3` growth profile and the default `summary` profile from the start. The reference corpus's 40 titles went in
two parts of 20; the article source answered four of them with `429`, so 17 and 19 articles arrived.

| | part 1 | part 2 |
|---|---:|---:|
| sealed batches | 1–4 | 5–8 |
| texts extracted on the host / mention rows stored | 1,214 / 1,214 | 1,369 / 1,369 |
| concepts at the part's last epoch | 265 | 332 |
| communities, level 1 / level 2 | 41 / 39 | 61 / 55 |
| runs | 1 | 1 |
| pre-warm | 59 summaries in 31.1 s | 23.9 s |
| summaries stale after the run's passports | — | 4 |
| model requests | 65 | 55 |
| the map's top level: circles / with a title | 39 / 39 | 55 / 55 |

- **One run and one pre-warm per part** (decisions 26, 30): the analytics process was held until the newest epoch
  reached the part's last batch. The served run switched once, to the second part's run.
- **What the second part changed.** Its run's lineage: 61 continuations, 1 expansion, 2 merges, 1 split, 13 deaths
  and 50 births. Its passports turned 4 summaries stale; the pre-warm then wrote the top level and the largest nodes
  again, and 2 stale summaries remain on nodes below the pre-warm's reach, which a reader's request rewrites. The
  5 communities the run merged or split resolve through the API to their successors (07 §10 criterion 4).
- **Criterion 3.** 12 nodes with a summary row are no longer `active` after the second run; for each, its details
  show no current summary and asking for one is `not_found`. Their rows are `closed`.
- **The walk through the API** passes as at the Stage 9 gate: the map down to the largest concept, a chunk, an entity
  of it and a concept of the entity in another level-1 community, a `lexical` and a `hybrid` search (10 results each;
  this corpus's vectors are not centred, so a question is embedded as they were), and two hops, cut at 200 nodes;
  31 of 31 answers within the bounds.

## The walk in a browser

In headless Chrome on the live stack, signed in as a reader: the map's circles carry the model's titles at every
level shown, and a concept's panel shows its current summary, its mark and the button that writes it again, beside
its terms, entities and representative chunks; a chunk and an entity open from there. The walk's step across to
another branch by an entity was made in a browser at the [Stage 9 gate](stage9-mind-map.md#the-walk-in-a-browser) and
through the API on this corpus (above); here the concept the walk reached by clicking has no entity with a concept in
another branch, so the browser walk stopped at the entity. The screenshots show the corpus's text and were handed over
outside the repository.

## Requests

The milestone's budget is 4,000 requests from 2026-12-10, when the owner doubled it and started the count again
(PL-93); the 123 requests before that, the smoke and WP8.8, are in [Stage 8](stage8-summaries.md). `demo.py` reads a
gateway's counter before each phase and before it stops the gateway, and adds what it read to a ledger outside the
repository; a phase that would pass the budget does not start.

| phase | requests |
|---|---:|
| `--model`: the pre-warm | 34 |
| `--model`: summaries on demand | 13 |
| `--model`: the `thinking` sample, both settings | 10 |
| `--live`: part 1, its pre-warm | 65 |
| `--live`: part 2, its pre-warm | 55 |
| the browser walk on the live map | 2 |
| **the gate** | **179** |
| the owner's look at WP8.8's map, before its stack was removed | 9 |
| **since 2026-12-10** | **188 of 4,000** |

A reader of the live map who asks for a summary that is not fresh makes more requests; they are added to the ledger
from the gateway's counter when the stack is stopped.

## The stage review and the audit

An independent review of Stage 8 as a whole (the gateway's chat, `ig_common.gateway`, description's generation, claim
and endpoint, navigation's relay, the proxy and `web/sse.mjs`) found no contract drift and no must-fix. Its findings,
all fixed in this package:

- **The pre-warm left out every node whose failure was not retryable**, so a refused key, a missing route or a spend
  limit kept the nodes it failed out of every later pre-warm. Now only a node the model declined (`content_rejected`)
  is left out; any other failure is asked for again once its cool-down is over (PL-94, narrowing PL-92).
- **The pre-warm had no circuit breaker** (08 §7): a failing gateway or provider cost every selected node its
  retries. Now, once a node the job handed out has failed for another reason than the model's or its own
  (`not_found`: its passport went after it was selected), the job claims no more and the next run's job takes the
  rest. A row claimed again keeps its earlier error while it is written, so the breaker reads only `failed` rows.
- **The live leg with summaries was not scripted**: `demo.py --live` now binds `summary` from the start with
  `gateway.live-chat.json`, counts each part as a phase of the budget, and checks criterion 3, as `--model` does.
- **A summary's gateway calls carried no correlation id**: a generation's calls, whole and streamed, now carry the
  request's, and the pre-warm's the job's (10 §2).
- **The budget check of the eight streams at once** is described as it is made; Cursor's review of WP8.8 then made
  it count the eight before they start (#163).

The over-engineering audit of the milestone found the services lean. It cut repetition in the tests and the tools:
one `serving()` for the loopback servers, one mock-gateway `Generator` and one copy of the analytics test helpers in
`descriptiontest`, navigation's one-caller `metrics()`, the duplicated `took()` and service tuple in the tools, and an
always-zero `level` parameter. It also listed the `.cursor/` copy of the repository's skills, which stays: the owner
added it.

## What is left

- **For the owner:** the summary sample's quality and its language rule (06 §12 D-2), from the samples of WP8.8
  and this run, outside the repository; whether `thinking` stays `disabled`.
- **Stage 5 (M3)** claims what M-demo measured and reported: the proposal's Phase 3 and Phase 4 targets (PL-65), the
  first token, which is the provider's latency, and the two-hop expansion time. It also brings the calibrated
  analytics profile, the comparison of level-1 communities with document labels, consolidation and the models in
  the stack.
- **The live upload's article source** answers some requests with `429`, and the loader skips those articles; a
  larger upload needs the loader to wait as the source asks.
