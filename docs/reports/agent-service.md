# The agent as a service: the probe and the gates of increment A5 (epic #404)

The plan is [`docs/plans/agent-service.md`](../plans/agent-service.md). The rules of each measurement are written here
with their date before its first run. The report gives counts and codes only: no name, title or text of a corpus.

## The probe: what a turn's reasoning shows (A5.2, issue #407)

### Rules (2026-12-25, before the first call)

**What is asked.** What a reader can be shown of a model's work between its tool calls. The provider returns the
thinking of a turn as a block whose text is empty unless the request has it shown (`thinking.display`), and bills it the
same either way. By the provider's reference `summarized` gives a summary on both of the gate's models; `updates`, which
needs a beta header, gives the model's notes between calls and is listed for `claude-sonnet-5-5` alone; `omitted` is
the default and gives nothing. In A4's gate 39 of 88 turns held a thinking block, each empty.

**Run.** The block E6 of `tools/gateway/rounds.py`, through the gateway's app in its process, on a routes file kept
outside the repository: one `anthropic` backend, `thinking: adaptive`, effort `medium`, the caller `agent`; first on the
stack's configured chat model, `claude-haiku-5-5`, then on `claude-sonnet-5-5`. The corpus, the two tools and the
questions are A4's, made up from a fixed seed: each question needs a list and then the texts it names. The system text
asks for one sentence of intent before a set of calls, as the agent's will. Exchanges follow one another until ten turns
of calls were read. At most 25 requests a model for a value, 50 in all.

**Counted**, over the turns of calls: those that hold a thinking block; those whose `reasoning` holds text; those whose
`content` holds text beside the calls; those with either.

| # | Rule | What follows |
|---|---|---|
| 1 | `summarized` is asked for first. It gives text on at least 8 of 10 turns of calls | it is the value for that model |
| 2 | It does not, and some turn that holds a thinking block shows none | on `claude-sonnet-5-5` the block is run once more with `updates`, by the same rule; the beta header is then named in the package's PR |
| 3 | It does not, and every turn that holds a thinking block shows it: on the others the model did not think, and no value would show anything | `summarized` stands, since it costs nothing and shows what there is, and on that model the canvas rests on `content` |
| 4 | Both models take one value | it is the default in the gateway's code; else it is a key of the route |
| 5 | The adapter's first meeting with `claude-sonnet-5-5`: no replayed turn is refused, every turn goes back as it came, every request but an exchange's first reads the cache, every exchange ends in a text | the adapter stands as it is; a rule that fails is mended before the agent's loop is run on that model |

**Reported, deciding nothing:** the exchanges whose text gives the right answer, seconds a request, tokens, the cost.

### A sixth rule (2026-12-25, after both models were read and before its first call)

**Why.** `claude-sonnet-5-5` answered every question, and at effort `medium` thought in none of its 15 turns: the
questions are easy. Rule 5 holds as it is written, but the adapter has not yet sent one of that model's own thinking
blocks back, with its signature and with the display that the gateway now asks for. The agent's questions are harder, so
that would first happen inside the loop.

**Run.** The same block on `claude-sonnet-5-5` with the route's effort at `high`, at most 19 requests, so that the
probe stays within its 50. Nothing about the default is decided by it.

| # | Rule | Passes when |
|---|---|---|
| 6 | A thinking block of that model goes back and is taken | at least one turn sent back holds one, equal to what came, and rule 5 holds. If no turn thinks at that effort either, the first live exchange of that model before gate 3 reads it |

### Results (2026-12-25)

46 requests that were answered, 0.15 USD at list prices. A first run sent 20 requests that the provider refused, since
the tool was given no valid key; it measured nothing and is not counted. One value was asked for, `summarized`: by the
provider's reference its text holds the notes that `updates` would show as well, and a turn that did not think has no
block under any value.

| Over the turns of calls | `claude-haiku-5-5`, `medium` | `claude-sonnet-5-5`, `medium` | `claude-sonnet-5-5`, `high` |
|---|---|---|---|
| exchanges, requests | 5, 16 | 5, 15 | 5, 15 |
| turns of calls | 11 | 10 | 10 |
| hold a thinking block | 7 | 0 | 0 |
| of them, show it in `reasoning` | 7 | – | – |
| hold text beside the calls | 8 | 5 | 7 |
| hold either | 9 | 5 | 7 |
| exchanges that gave the right answer | 5 of 5 | 5 of 5 | 5 of 5 |
| seconds a request, median and most | 2.5, 3.8 | 1.9, 2.9 | 1.9, 3.3 |
| USD | 0.006 | 0.088 | 0.056 |

The third run cost less than the second, since it began with the prefix the second had put in the cache.

| # | Read | |
|---|---|---|
| 1 | not met by either model: 7 of 11 turns, and none | rules 2 and 3 decide |
| 2 | does not apply: no turn held a thinking block without its text | `updates` is not asked for, and no beta header is sent |
| 3 | applies to both. The first model showed each of its 7 blocks; the second had none to show, so that a block of it shows text is the provider's reference's word and was not seen here | `summarized` stands, and the canvas rests on `content` for the other turns |
| 4 | both models take one value | `summarized` is the default in the gateway's code, for a request with tools on a route that thinks |
| 5 | holds: 10 of 10 replays accepted, 15 of 15 turns sent back as they came, 10 of 10 later requests read the cache, 5 of 5 exchanges ended in a text | the adapter stands |
| 6 | not met: at `high` no turn thought either, and the tool's own line for it, "a thinking block goes back in one of them at least", fails in both runs of that model. The other parts of rule 5 hold again | that a thinking block of `claude-sonnet-5-5` shows its text and is taken back is read in that model's first live exchange, before gate 3 |

**What it means for the page.** On easy questions a turn often has nothing to show beside its calls: 2 of 11 turns on the
first model, 5 and 3 of 10 on the second. Both said a sentence before the first set of calls and tended to leave it out
before the second, though the system text asks for one before "a set of tool calls". The agent's system text (A5.8) says
that the later sets have one too, and gate 2 counts it. A turn that has neither shows its calls alone, which is no error.

## Inner gate 1: a turn on the stub stack (A5.5, issue #410)

### Rules (2026-12-25, before the first run)

**What is asked.** Whether the loop of A5.4 holds as a service: behind the proxy, in its container, on the database and
the navigation of the Compose project, with the deterministic model of the stub. It says nothing of how good an answer
is: the stub calls the first tool it is offered, then the first and the last, and cites the first passage it finds. It
fills an argument only where one is required, so the `read` it asks for names nothing and is refused as
`invalid_request`: the walk covers a search whole and a refused call's way back, and a reading is covered by the gate's
tests alone.

**Run.** The Compose project from its base file and the first run's override, on an empty database; the walk
`tools/compose/first_run.py`, which loads four short articles from its stand-in source and waits for their map; then
`tools/compose/agent.py` over that corpus. It binds the profile for the largest window, asks one question and reads the
stream to its end, reads the turn again, asks with the same key, cancels a second question's turn, and deletes the
session. The parity workflow does the same on every change from here on.

| # | Rule | Read in |
|---|---|---|
| 1 | The turn ends `answered`, with a text; its first call is a search that finds passages, and every call that began has ended | the walk |
| 2 | The rows of the stream, their answer and their usage equal those of the stored turn, field by field, and the same key gives the same turn and the same rows | the walk |
| 3 | A second turn, cancelled while it runs, ends `cancelled` without an answer. The stub answers in well under a second, so up to ten questions are asked until a cancel finds its turn running; none found is a failure | the walk |
| 4 | Criterion 3 of the [runtime's design](../agent/04-agent-runtime-ssd.md): never more model calls than `budget.steps` and three | `test_the_steps_are_never_passed_and_the_model_is_told_once_before_they_end` in `tests/test_agent_loop.py` |
| 5 | Criterion 4: every request of a turn begins with the one before it, up to a fresh context | `test_a_request_begins_with_the_one_before_it`, there |
| 6 | Criterion 6: on each shipped profile, against a model that asks for the most in every reply, no request is larger than the window less the output's cap. **It is read here with the two tools there are**, `search` and `read`, and with the first system text. It is read again with every tool in A5.8, and on the stand at the second gate | `test_no_request_passes_the_window_whatever_the_model_asks_for`, there, for each profile |
| 7 | Criterion 7: a turn connects to the database, navigation and the gateway alone | `test_a_turn_reaches_no_address_but_the_database_s_navigation_s_and_the_gateway_s` in `tests/test_agent_turns.py` |

A rule that fails is mended before the next package builds on the loop. **Reported, deciding nothing:** the seconds of
the turn, its model calls, tool calls and rows, and the attempts the cancel took.

### Results (2026-12-25)

**Passed.** The images were built from the package's own head, on an empty database.

| # | Read | |
|---|---|---|
| 1 | three walks of three | `answered` in 0.2 to 0.9 s with 3 model calls and 3 calls of tools: two searches that found passages, and the refused `read` |
| 2 | three of three | 8 rows, equal in the stream, in the stored turn and under the repeated key |
| 3 | three of three | the first question asked was cancelled while it ran, after 1 model call, and has no answer |
| 4 to 7 | the gate's tests pass at this head | the largest request with its reply took 180,523 tokens of 200,000, 48,570 of 64,000 and 27,668 of 32,000 |

**One fault, in the walk.** Its first run took the empty body of a deleted session for JSON and stopped there. The
service had answered as its contract says; the walk was mended.

**Beside the rules.** The last step of `first_run.py`, which restarts the whole project, failed on this host in both
runs, after the corpus was loaded and served: it starts the one-shot containers again beside a database that is itself
restarting, and `credentials` did not find it. That step is older than this package, reads nothing of the agent, and
passes in the parity workflow.

## Inner gate 2: the flows and ten live turns (A5.9, issue #414)

### Rules (2026-12-25, before the first run)

**What is asked.** Whether the whole catalogue, the notes and the loop hold on a corpus of a real size: the flows of
[`docs/agent/05-reference-flows.md`](../agent/05-reference-flows.md) by a script without a model, then ten turns of the
stack's configured chat model. It does not say whether the agent beats plain retrieval: that is the third gate's, on
the synthetic corpora.

**The corpus** is a copy of the lifelong demonstration's database: 3,219 documents, 44,066 current chunks, three
languages, no dates and no kinds. The stand is a Compose project of its own, built from this package's head, with the
stored degrees of an entity (A5.0) in it. Nothing else reads or writes the copy during a run. Its questions name the
corpus's own subjects and stay outside the repository.

**Block 1, before any live turn.** Criterion 6 of the [runtime's design](../agent/04-agent-runtime-ssd.md), with the
tools and the system text that ship: each profile against the smallest window it is offered for, and the card of this
corpus against its bound.

**Block 2, the flows.** `tools/agent/flows.py`, through the proxy as a reader: the catalogue of the agent and its
client of navigation, at most four requests at once, results cut by the bounds of `window-200k` and then of
`window-64k`, whose tools are all nine; `window-32k` ships with four and carries out none of the flows whole. Ten walks
stand for the eight families, a sweep being three (by type, by subject, by question). Each is walked over three
subjects drawn by a fixed seed, the overview once: types among the corpus's eight most frequent, names among the sixty
that most chunks of a type mention, topics as the leading terms of a community, questions as those of three domains
together. A step asks only for what the results before it showed. What a flow writes down is left out, since the
catalogue has no notes: they are block 3's. No chat model runs, so `describe` gives the text there is or the passport.

**Block 3, ten turns** through the agent's API, on `claude-haiku-5-5` and `window-200k`: one of each family and two
more, the sweep by subject and the sweep by question. The follow-up is the second turn of the profile's session, and
the others have a session each. One at a time.

| # | Rule | Passes when |
|---|---|---|
| 1 | Block 1 | no profile's rule fails, and no card passes its bound |
| 2 | Block 2: a flow can be carried out with the catalogue alone (criterion 6 of the [toolset](../agent/01-toolset-ssd.md)) | under both profiles every walk reaches its last step with a text, or a description, to answer from; no call is refused for its arguments; no result passes its bound |
| 3 | Block 3: a turn ends | ten of ten `answered` |
| 4 | The arguments are valid | at most 5 % of the calls refused as `invalid_arguments`, and no turn with three such refusals in a row |
| 5 | Notes are written | of the seven turns whose flow writes any (the three sweeps, the profile, the chain, the roster, the comparison), at least five write a note beside the plan |
| 6 | Citations hold | at least eight of the ten answers are `grounded`, none of them after its repair dropped every mark, and each of the ten cites something |

A rule that fails names a fault; it is mended and its block is read again before the third gate, on the same questions.

**Reported, deciding nothing:** the calls cancelled at navigation's timeout, by tool and dimension, in both blocks;
the results cut; the calls and the writes of notes refused, by tool and code; the replies that were no answer; the
hand-offs and the ends of a budget; the sets of calls that came with a sentence or a reasoning before them, the first
of a turn apart from the later ones; the tokens of the tools and the system text as the gateway counts them, beside
the estimate; seconds, tokens and the cost of a turn, from which the spend of the third gate is estimated again.
