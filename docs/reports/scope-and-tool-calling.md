# Scope and tool calling: the gates of increments A3 and A4 (issues #382, #386)

The plan is [`docs/plans/scope-and-tool-calling.md`](../plans/scope-and-tool-calling.md). Each gate's rules are written
here with their date before its first run. The report gives counts and codes only: no name, title or text of a corpus.

## Gate A4: tool calling with the provider

### Rules (2026-12-25, before the first call)

**What is asked.** Whether an agent's loop can rest on the gateway's contract: a turn of the model returned as it came,
its results after it, until the model answers in text (AG-7 of
[Agent Runtime §6.3](../agent/04-agent-runtime-ssd.md)). The stub's tests show the mapping; only the provider shows that
it takes its own turns back, that it caches the history, and that its model writes a scope.

**Run.** `tools/gateway/rounds.py` runs the gateway's app in its process, on a routes file kept outside the repository:
one `anthropic` backend, the stack's configured chat model, `thinking: adaptive`, effort `medium`, the caller `agent`.
The corpus is made up from a fixed seed (`tools/gateway/made_up.py`): 24 documents of three chunks. The model has two
tools, `count`, which takes a scope under the contract's own schema, and `read`, which returns one document; both are
strict. If the provider refuses the scope's schema as a strict tool, `count` is sent without strictness from then on, and
the report says which words the provider refused it with. The system text ends in made-up lines, so that the first
request holds more than 6,144 tokens: half as many again as 4,096, the largest smallest cacheable prefix the provider's
reference names for any model. The tool stops if it holds fewer.

**The calls**, by the question each block answers:

| Block | Question | What is run | Requests, about |
|---|---|---|---|
| E1 | is a replayed turn accepted every time | 20 exchanges that need a list and then the texts it names | 80 |
| E2 | does the cache follow a growing history, what does a round cost | 2 conversations of twelve rounds, each document naming the next | 26 |
| E3 | does the model write the grammar of a scope, does the provider take its schema, does strictness earn its place | 24 sets of chunks, each asked for under a strict tool and one that is not; one request with a scope in four strict tools, as many as the agent's catalogue has | 49 |
| E4 | does a loop leave the straight way and come back | 4 exchanges whose tool fails once, 3 that ask for three texts at once, 3 that may call no tool after the first round | 25 |

One exchange shows that a replay can work, twenty how often it does: with none of twenty refused, the share refused is
below 14 % with 95 % confidence. A request that the gateway answers as retryable (a rate limit, an overload, a time-out)
is sent again up to twice, twenty seconds apart. A block whose harness proves wrong may be repeated once; the report then
says so and keeps both.

| # | Rule | Passes when |
|---|---|---|
| 1 | The contract | the tests of A4.2 and A4.3 pass with the stub |
| 2 | The replay is accepted | no request of E1, E2 or E4 that carries a replayed turn is refused (400) |
| 3 | The loop ends | every exchange of E1, E2 and E4 ends in a text within 16 requests |
| 4 | The replay is what came | the blocks of every turn sent back equal, as JSON, the blocks of the provider's stream, put together from its events without the SDK; at least one turn holds a thinking block |
| 5 | The history is cached | every request of E1 and E2 after its exchange's first reports cached prompt tokens above zero |
| 6 | The spend | 240 requests at most |

The gate passes when all six hold.

**Reported, deciding nothing:** the exchanges whose text gives the right answer; E3's scopes that parse under the
contract's schema, and those that select the chunks the question asks for, strict and not; the cached tokens against the
prompt of the request before, which says how much of the history was read from the cache; seconds a request; turns with
several calls; whether four strict scopes are taken in one request.

### A fifth block (2026-12-25, after E1 to E4 were read and before its first call)

**Why.** Rule 3 failed in E4: of the three exchanges that may call no tool after the first round, two ended without a
text. Each time the model spent all 4,096 tokens of its answer on thinking, and the third said that it was reading the
next document. The request took the tools away and did not say so. The agent never asks like that: at a budget's end it
puts `tool_choice: none` on a new history whose opening asks for the answer
([Agent Runtime §7.4](../agent/04-agent-runtime-ssd.md#74-context)), and a repair adds a
message that says what is wrong (§7.5). So the failure stands as read, and the block asks whether those two ways hold.

**The calls**, about 42:

| Part | What is run | Requests |
|---|---|---|
| ten first rounds | a question about two documents, of which the model reads one | 10 |
| each ended in three ways, with `tool_choice: none` | *bare*: at once, as in E4; *told*: after a message that no tool can be called any more and the answer is wanted now, with what is missing; *fresh*: on a new history of the question, what was read, and that message | 30 |
| the scope in four tools | none of them strict; two of them strict, which holds 24 optional parameters, the most the provider takes | 2 |

A first round that calls no tool, or two, is left out and counted.

| # | Rule | Passes when |
|---|---|---|
| 7 | An answer asked for without tools is one | every *told* and every *fresh* answer is a text that ended by itself (`stop`) |

**Reported, deciding nothing:** how often *bare* ends so; the tokens of each way's answers; the answers that state the
value read and no other; whether the two sets of four tools are taken.
