# O1 Traces in MLflow: the live walk (issue #509)

Whether MLflow holds what a chat model was given and what it answered, on a stack with real models: each turn of the
agent and each written description one trace, and nothing of the work waiting for it. The steps were fixed in the
[plan](../plans/traces-in-mlflow.md#o14-the-live-walk) before the walk. Counts and codes only.

**Run.** 2026-12-29, one new Compose project started by `scripts/stack.py up` from an empty database, with the embedder
`qwen3` and the extractor on remote model servers. The provider was `openrouter` with the model that `env.sample` names,
`google/gemma-4-26b-a4b-it`, on one host, and for two steps `anthropic` with `claude-haiku-5-5`. The corpus is every
fifth text of `evals/demos/agent-cases-dev`: 160 synthetic texts in two languages, 61 concepts, 13 communities and 8
domains. The build is O1.3's; the shorter wait for MLflow ([below](#the-four-turns-without-a-trace)) came in on the way,
and the last two turns ran with it and with what the review of O1.3 changed. The machine ran a test suite beside part of the walk, so the
times are upper ones.

## Answer

| What the walk had to show | Shown |
|---|---|
| both projects are there, and the address that `stack.py` prints opens them | yes |
| as many descriptions are traced as are written | yes, 11 of the 11 written with tracing on: 8 of the pre-warm, 2 asked for as the map's page does, 1 that a turn caused, found by the turn's `correlation_id` |
| a turn is one trace, whole | yes, for the 14 of 18 turns that ended with MLflow there and ready: 12 answered, 1 cancelled, 1 failed. The other four are [told of below](#the-four-turns-without-a-trace) |
| from the page alone a reader can say why a turn ended as it did | yes: for the failed one, which call failed and by what code; and for an answered one it showed [a fault of the agent](#what-a-trace-told) |
| MLflow stopped in the middle of a turn: the turn answers | yes; the next turn after its return is traced, with neither service restarted |
| with MLflow stopped each service ends inside ten seconds, with the exit code it has without traces | yes: `agent` in 2.4 seconds with 143, `description` in 2.0 with 0 |
| `IG_TRACE_DAYS=0` and `up`: no container, no trace, both services as before | yes: a turn answered and a description was written; the volume stays |
| one question on the other provider | yes, at the second attempt: the first failed at the provider (`upstream_error`). 7 calls of the model, the cached tokens told apart |
| the spend is within the cap | yes: 0.46 USD of 3 |

After the first ten turns and nine descriptions the tokens in the traces were held against the gateway's own counters:
3,720,288 for the agent and 26,851 for the descriptions, in both to the token. The turns' rows have 18,963 fewer: the
last call of the cancelled turn, which ended after its row was closed.

## What was asked

Ten questions in one conversation, one of them in Ukrainian and one stopped after 8 seconds, and eight in conversations
of their own around the steps with MLflow. 15 were answered, one was stopped, and two failed at the provider. The
longest turn took 831 seconds and 27 calls of the model, the one with the most calls 371 seconds and 33. MLflow's file
holds 15 traces of the agent, one of them incomplete, and 11 of descriptions, in 21 MB.

## The tools

What `tools/compose/traces.py` counts over the 14 traced turns. The first `map`, `search` and `read` of a turn are the
loop's own, so 42 of the 141 calls were not the model's choice.

| Tool | Calls | Share | Turns | Failed |
|---|---|---|---|---|
| `search` | 61 | 43 % | 14 | 4, all `repeated`: a search that the context already holds |
| `read` | 43 | 30 % | 14 | 0 |
| `map` | 14 | 10 % | 14 | 0 |
| `find_entities` | 11 | 8 % | 5 | 0 |
| `facet` | 8 | 6 % | 6 | 0 |
| `find_nodes` | 2 | 1 % | 2 | 0 |
| `describe` | 1 | 1 % | 1 | 0 |
| `notes` | 1 | 1 % | 1 | 0 |

## The four turns without a trace

`traces.py` lists these four, and the one description that was written with tracing off, and no other fault. In
particular the trace of each answered turn holds at least as many calls of the model as its row counts.

- **Two ran while MLflow was stopped.** One had begun before: it stays on the page "in progress", with the 8 steps
  written until then and without its tags. On a copy of the walk's file the deletion by age took it with the others.
- **One ran with tracing switched off.**
- **One was asked as soon as `up` said that the stack was ready**: the first question on the other provider, which
  failed. The agent had asked MLflow 4 seconds after its own start, MLflow answered 5 seconds later, and the next
  attempt was to come 30 seconds after the first. It now comes after 5, so the time in which a question leaves no trace
  is about five seconds where it was thirty. With both started together the traces began 14 seconds after the agent,
  and the last question of the walk, asked a second after `up` had ended, was traced.

One more was missing when it was looked for at once: the stopped turn. Its row says `cancelled` at the reader's word,
and its trace ends with the call of the model under way, 16 seconds later here.

## What a trace told

A turn asked for the description of a topic. Its stored answer was a call of a tool written out as text, and its row
says `answered`. The trace says how that came about. The model called `describe` and was given the text; its next reply
was a whole answer; `complete` found nothing lacking in it. Then `rewrite` asked for the answer once more, without tools.
The first writing was a call set as code, which the loop knows and refused; the second was the same with a stray word
before it, which the loop does not know, and it took the place of the good draft.

Of the 14 turns that the open model answered, two hold a written call, the other in a form of its own among an answer.
Neither is a matter of tracing, and nothing of the agent was changed for them here. Both are in the
[agent's roadmap](../agent/06-roadmap.md#a6-later).

## What stays open

- **A call written as text can still become an answer**, as above.
- The walk is one small corpus and 18 turns. That a burst loses nothing was measured without a model, when the server was
  chosen ([plan](../plans/traces-in-mlflow.md#o12-mlflow-in-the-stack-and-the-descriptions)).
- A turn that MLflow is there for takes longer by about a quarter of a second, against the 50 ms that the plan allowed
  ([Loop §2](../agent/07-loop-library.md)): a turn of the walk took from 7 seconds to 14 minutes.
