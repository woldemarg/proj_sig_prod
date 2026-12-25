# Tool calling with the provider: the gate of increment A4 (issue #386)

The plan is [`docs/plans/scope-and-tool-calling.md`](../plans/scope-and-tool-calling.md). The gate's rules are written
here with their date before its first run. The report gives counts and codes only: no name, title or text of a corpus.
The gate of increment A3 has a report of its own.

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

### Result (2026-12-25)

**Six of the seven rules hold; rule 3 does not, so the gate as written is not passed.** What failed is a request that
takes the tools away in the middle of a loop without a word. The design had not said that the model must be told: at a
budget's end it put `none` on a new history, and asked for nothing there; the text above, written before the fifth
block, gave it more than it said. Told, on the same history or on a new one, the model answered 20 times of 20
(rule 7). The design now asks for that message
([Agent Runtime §6.3](../agent/04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools)), and the gateway's code needed
no change. AG-7 stands on what was asked of it, that every replayed turn is accepted, so A5 can build on this contract
with that message. The owner closed the gate on 2026-12-25 on that condition, with one repeat of an empty answer.

The model behind the route was `claude-haiku-5-5`, the stack's configured one. 201 requests were sent, in one run of
each block.

| # | Rule | Read | Holds |
|---|---|---|---|
| 1 | The contract | the tests of A4.2 and A4.3 pass with the stub | yes |
| 2 | The replay is accepted | 78 of 78 requests of E1, E2 and E4 that carried a replayed turn, and 20 of 20 of E5 | yes |
| 3 | The loop ends | 30 of 32 exchanges: 20 of 20 in E1, 2 of 2 in E2, 8 of 10 in E4 | **no** |
| 4 | The replay is what came | 88 turns, 39 of them with a thinking block, sent back 254 times | yes |
| 5 | The history is cached | 64 of 64 later requests of E1 and E2 | yes |
| 6 | The spend | 201 requests of 240 | yes |
| 7 | An answer asked for without tools is one | 20 of 20 | yes |

**An answer without tools.** With `tool_choice: none` alone the model goes on wanting the tool.

| Asked | Ended in a text by itself | States the value read, and no other | Tokens of an answer |
|---|---|---|---|
| bare | 7 of 10 | 6 of 10 | 85 to 206; the three others 4,096, all but a few of them thinking, 13 to 15 seconds each |
| told | 10 of 10 | 10 of 10 | 117 to 179 |
| fresh | 10 of 10 | 10 of 10 | 166 to 284 |

The seven texts of *bare* are no answers either: six say that the second document is read next, and one repeats the
tool's result. So `none` is never sent without a message that says that no tool can be called and asks for the answer.
The gateway does not add one: what a turn is told is the loop's. The repair of an answer whose citation fails was not
run in its own shape, a message after the model's own text; *told* is the nearest to it.

**The scope.** The model wrote the grammar every time: 48 of 48 arguments parse under the contract's schema.

| Tool | Parse | Select the chunks asked for |
|---|---|---|
| strict | 24 of 24 | 22 of 24 |
| not strict | 24 of 24 | 23 of 24 |

What was wrong is a reading and not a form: three times `within: document` was written for words asked of the chunk
itself. The questions are 24 and made up, so the shares say that a scope can be written, not how often a reader's
question becomes the right one; the reference flows measure that.

**Strictness.** The provider took a scope in one strict tool, and not where two of four were strict:

| Request | Answer |
|---|---|
| one strict tool with a scope, beside `read` | accepted, in every request of E1, E2 and E4 |
| four tools with a scope, all strict | refused: 48 optional parameters, the limit is 24 |
| four, two of them strict: 24 optional parameters | refused: the compiled grammar is too large |
| four, none strict | accepted |

Each of the last three was sent once.

Strictness earned nothing here, and an agent's catalogue has the scope in four tools or more. Its tools that take a scope
are therefore sent with `strict: false`, and the caller's own validation, which stands in any case, holds the arguments
to the full schema.

**Cost and time.** Reported, over the 199 requests that were answered:

| Read | Value |
|---|---|
| prompt tokens; of them read from the cache | 2,735,925; 2,618,328 (96 %) |
| cached tokens against the prompt of the request before, E1 and E2 | 1.000 at the median and at the least: the whole history but its last few tokens |
| a request with `none` after one with `auto` on the same history, 13 of them | the whole prompt before it, less four tokens, read from the cache; the reference has the messages dropped |
| completion tokens, thinking among them | 52,710 |
| seconds a request, median and most: E1; E2 | 1.9 and 5.1; 1.3 and 2.1 |
| E2, first round and thirteenth: prompt tokens; seconds | 13,273 and 16,491; 1.7 and 1.3 |
| turns that asked for several tools at once | all 20 exchanges of E1 in their second round, 3 of E4 |
| right answers: E1; E2; E4 without its last three | 19 of 20; 2 of 2; 7 of 7 |

A round of a growing history costs what it adds: each later request of E2 sent about 270 tokens that the cache did not
hold, and took about as long as the first.

The one wrong answer of E1 is a wrong scope: the question asked for mentions, the model wrote `link: any`, and the
document that came in beside the right ones stated the largest value.

**What it does not say.** One model, of the smallest class; histories of up to 16,500 tokens and thirteen rounds, where a
turn of the agent may hold ten times as many; made-up questions. A newer model may bound strict tools otherwise. No
OpenAI-compatible server was met: none is named.

After the run the tool was corrected in how it judges: a block run twice into one folder is judged run by run, a rule
that nothing was read for says so, an answer cut by the cap ends no exchange, a later request is one of a later round,
and a request that the gateway refuses itself is no request of the provider's. Judged again, the run's rules read the
same. An answer of E1 is now right when it concludes with the title, not when it names it; the twenty kept texts read so
gave the 19 above, where this report first said 20.

One exchange of E1 is kept as a test of the adapter
(`services/llm_gateway/tests/recorded_rounds.json`): the provider's events and the turns it accepted, without the system
text, its ids and signatures replaced by short ones.
