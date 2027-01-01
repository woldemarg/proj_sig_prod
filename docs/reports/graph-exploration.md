# Graph exploration on the fly, milestone N3 (epic #546)

The plan is [`docs/plans/graph-exploration.md`](../plans/graph-exploration.md). Each package fixed its rules before
it read a number, and they are told here where they are read. Of the lifelong corpus the report gives shares, counts
and times only: no name, title or text. It is written as the milestone goes: a package that is not read yet has no
section.

What came of it so far:

- **N3.1, N3.2.** An embeddings request that a provider refuses is halved until the chunk that it refuses stands
  alone, and the failure names that chunk (issue #538). A clause of a scope that holds several forms is read as a
  clause for each (issue #539): the 19 calls that one recorded turn lost to it are all taken now, and each gives what
  the same scope written out gives.
- **N3.3.** In `window-64k`, the window that the readings are of, recorded turns hold almost no step that gives its
  context nothing: 0 to 9 steps in 100 are empty and no turn has three of them running. Ending a look after two
  would save 1.4 % of the open model's calls on the real corpus, where the rule asks for 10 %, and none of Haiku's.
  **No number is taken, and no stopping is built** (N3.4). In the large window, which chooses nothing, 17 to 20 of
  100 steps of the open model are empty, and ending a look after two would miss the rule's numbers there too. The
  calls go elsewhere: a third or more of them write and check the answer, and half of the open model's calls come
  after its first draft was sent back, a fifth to a quarter of all being steps with tools.

## The audit of recorded turns

N3.3, issue #547. No model was asked. `tools/agent/steps.py` reads the records that earlier passes left
([`evals/README.md`](../../evals/README.md)) and counts by the predicate of `tools/agent/idle.py`; the numbers of its
rule are `design.json`'s `steps`.

### What was read

| Records | Passes | Turns | Read for |
|---|---|---|---|
| `window-64k`, the lifelong corpus, A5H.3 | one of each model | 18 and 18 | every table; **the number is chosen on these** |
| `window-64k`, the lifelong corpus, N1.5 and N2.4 | two of each model | 36 and 36 | every table; **the number is checked on these** |
| `window-64k`, the 16 nameless sweeps of `dev-cases-2`, N2.4 | the open model before and after; Haiku before and after, twice | 32 and 64 | the same |
| `window-200k`, the first cases, A5H.1; the sweeps of `dev-cases-2`, N2.4 | three of each model; one of each | 244 and 244 | every table, printed beside: they choose and check nothing |
| `window-200k`, `test-cases-2`, A5H.1 and N1.5 | two of each model | 172 and 172 | tables A to C alone: the set is not read for what stopping would cost |

The numbers of the plan's context were seen before its rule was written; the tables below were not.

### The tool against the earlier report

Before a new table is believed, the tool gives what [N2.4's report](scalable-navigation.md#over-the-real-corpus)
has of the same records:

| Of the lifelong passes, A5H.3's and N2.4's | The open model | Haiku | The report |
|---|---|---|---|
| calls of the model a turn | 15.7, 18.9 | 12.9, 12.9 | the same |
| calls of the tools a turn, the loop's own among them | 14.8, 20.3 | 19.8, 18.9 | the same |
| turns that call `find_nodes`, of 18 | 8, 10 | 11, 11 | the same |

On the sweeps of `dev-cases-2` the turns that call `find_nodes` are 1, 1, 0, 1, 0, 1 of 16 in the small window and
0, 0 in the large, as that report has them. Its "0.02 to 0.08" of a turn's seconds for all the tools is of four
passes, A5H's over the lifelong corpus and over `test-cases-2`: for them the tool gives 4 % and 8 %, 2 % and 3 %.
Over every pass read here the tools take 1 % to 9 % of the seconds, and 14 % in N1.5's lifelong pass of Haiku, which
that report did not hold.

### What an empty step is

A step is the calls of the tools that one reply of the model asks for. It is **empty** when every call of it is one
of:

- refused: its arguments are wrong, the service refuses it, or it repeats a call of this context (`repeated`);
- a `search` whose every passage the context was listed before, by any tool, with its text or by its reference
  alone; a `search` that finds no passage is counted with these;
- a `read` that gives no passage whose text the context had not.

A call of another tool that answers (`facet`, `map`, `describe`, `find_nodes`, `find_entities`, `neighbors`) never
makes a step empty. A step of `notes` alone is passed over. A context opens with what the loop read for it and not
with what the loop searched for, which the model never sees; one that a hand-off opens holds nothing, and the count
of empty steps running begins anew. Nothing in the predicate looks at the answer.

### Empty steps (table C)

| `window-64k` | Steps | Empty | Refused | Listed before | Read before | Turns with two running | With three |
|---|---|---|---|---|---|---|---|
| lifelong, A5H.3: the open model | 145 | 7 (5 %) | 6 | 0 | 1 | 0 | 0 |
| Haiku | 118 | 0 | 0 | 0 | 0 | 0 | 0 |
| lifelong, N1.5: the open model | 204 | 14 (7 %) | 11 | 0 | 3 | 2 | 0 |
| Haiku | 118 | 0 | 0 | 0 | 0 | 0 | 0 |
| lifelong, N2.4: the open model | 199 | 6 (3 %) | 2 | 1 | 3 | 0 | 0 |
| Haiku | 127 | 1 (1 %) | 0 | 1 | 0 | 0 | 0 |
| sweeps, N2.4: the open model, before | 121 | 11 (9 %) | 6 | 1 | 4 | 1 | 0 |
| the open model, after | 130 | 9 (7 %) | 2 | 5 | 2 | 0 | 0 |
| Haiku, before: two passes | 78, 89 | 0, 2 (2 %) | 0, 0 | 0, 2 | 0, 0 | 0, 1 | 0, 0 |
| Haiku, after: two passes | 74, 92 | 2 (3 %), 2 (2 %) | 1, 0 | 1, 2 | 0, 0 | 0, 0 | 0, 0 |

In the large window the open model's steps are empty more often, 17 % to 20 % of them (68 of 341, 52 of 307 and 63
of 372 on the first cases, 17 of 89 on the sweeps), and 12 % to 13 % on `test-cases-2`; Haiku's 3 % to 5 %. There a
context opens with 20 passages read, so a search or a reading can repeat them from the first step. Two empty steps
run together in 6, 7 and 6 of the open model's 76 turns, and in none of Haiku's. By family the open model's empty
steps of the first cases lie most in the chains (34, 18, 6), the comparisons (12, 13, 15) and the rosters (10, 13,
13).

Of the 13 steps that the table has as listed before, 4 are searches that found no passage. A count that holds each
step against the whole turn, with no contexts, gives 8, 1, 9 and 1 empty steps where the table has 7, 0, 6 and 1 on
A5H.3's and N2.4's lifelong passes: the difference is the steps after a hand-off, whose context no longer holds what
the step repeats. Both counts are of the same records, made beside the tool, which does not print them.

Printed beside, deciding nothing: of the passages that a lifelong turn read, the answer does not cite 66 % to 74 %
for the open model (848 of 1,281; 1,119 of 1,570; 1,345 of 1,819) and 35 % to 41 % for Haiku (181 of 439; 173 of
501; 194 of 512). A passage that was read and not cited is not an empty step: its text was new to the context.

### What stopping would cost (table D)

The rule as the loop would run it, replayed on the records: after a step with which `k` empty steps run, where the
loop did not itself leave the context after it (a hand-off begins the count anew, and a budget's end stands), the
look ends as a spent budget ends it, in two calls: the notes of what the context read, and the answer. Saved are the
calls that the recorded turn made after that step, less those two. Lost is what the answer is credited with and no
tool had given by then: a cited document of the question's rubrics on the lifelong corpus, a stated planted item on
the made-up one.

The rule, written before the table: a `k` of 2, 3 or 4 is taken if, on the records it is checked on, it saves at
least 10 % of a model's calls on the lifelong corpus, loses at most 2 % of the cited documents of the subject on
each model, and on the sweeps no more than 0.01 of recall; the smallest such `k` is taken.

| `k` = 2 | Turns | That end | Calls of the model | Saved | Credited | Lost | Recall lost |
|---|---|---|---|---|---|---|---|
| chosen on, lifelong: the open model | 18 | 0 | 282 | 0 | 142 | 0 | |
| Haiku | 18 | 0 | 233 | 0 | 311 | 0 | |
| checked on, lifelong: the open model | 36 | 2 | 696 | 10 (1.4 %) | 348 | 1 (0.3 %) | |
| Haiku | 36 | 0 | 475 | 0 | 608 | 0 | |
| checked on, sweeps: the open model | 32 | 1 | 442 | 2 (0.5 %) | 171 | 0 | 0.000 |
| Haiku | 64 | 1 | 614 | 5 (0.8 %) | 487 | 0 | 0.000 |
| beside, `window-200k`: the open model | 244 | 20 | 2,205 | 171 (7.8 %) | 1,745 | 53 (3.0 %) | 0.012 |
| Haiku | 244 | 0 | 1,892 | 0 | 2,009 | 0 | 0.000 |

With `k` of 3 or 4 no turn of `window-64k` ends. In the large window the open model's turns that end are 9 and 4,
saving 3.8 % and 2.9 % of its calls for 0.003 of recall. That window's rows choose nothing, and at `k` of 2 they
would not hold the rule's numbers either: 7.8 % of the calls saved where 10 % is asked, 3.0 % of what the answers
are credited with lost where 2 % is allowed, and 0.012 of recall where 0.01 is. No pass in that window asked the
lifelong questions, which the rule reads the first two on.

**No `k` holds, where it is chosen or where it is checked: none is taken.** The saving is a seventh of what the
rule asks for at its best. By the plan no stopping is built, and N3.4 has nothing to build. The predicate therefore
lies with the tool that counts by it, `tools/agent/idle.py`, and not in the agent, whose loop has no call for it:
the plan had it in the service for the loop to share.

The half of issue #539 that the plan left to this table, a line of the loop's own after the same refusal twice
running, is not built either. In `window-64k` a refusal of one tool with one code follows itself in one pass
alone, six times: five are the refusal of that issue's turn, whose cause N3.2 removed in the grammar, and one is a
`read` asked again. In the large window it is mostly a call refused as `repeated` and asked once more, in one pass of
the open model. The tool prints how many such refusals a pass has; which tool and code they are was read beside it,
from the same records.

### What the calls of the model were (table A)

A turn's rows tell what each call of the model was
([04 §7.2](../agent/04-agent-runtime-ssd.md#72-the-loop)): a step
with calls of tools; such a step after a draft was sent back as unfinished; a reply that was not kept and was asked
again; an answer, a draft or the final one; the check of a draft, a short call of its own; the second writing of an
answer; the findings that the loop asks for at a hand-off or after a budget's end; a repair.

| Share of a pass's calls, lifelong, `window-64k`: A5H.3, N1.5, N2.4 | The open model | Haiku |
|---|---|---|
| step | 31 %, 41 %, 37 % | 50 %, 43 %, 49 % |
| step after a draft was sent back | 24 %, 19 %, 23 % | 6 %, 10 %, 7 % |
| answer | 16 %, 14 %, 14 % | 12 %, 13 %, 11 % |
| check of a draft | 15 %, 13 %, 12 % | 12 %, 12 %, 10 % |
| second writing | 10 %, 9 %, 9 % | 11 %, 11 %, 12 % |
| findings | 2 %, 3 %, 4 % | 9 %, 9 %, 8 % |
| reply not kept, repair | 2 %, 2 %, 1 % | 1 %, 2 %, 1 % |

The answer, its check and its second writing are 35 % to 41 % of the open model's calls and 34 % to 36 % of
Haiku's. Steps with tools after a draft was sent back are 19 % to 24 % of the open model's calls and 6 % to 10 % of
Haiku's. All the calls that come after a turn's first send-back, the answers, their checks and the findings among
them, are 48 % to 53 % of the open model's (149 of 282, 169 of 355, 172 of 341) and 20 % to 29 % of Haiku's (48 of
233, 70 of 242, 47 of 233): counted from the marks of the same records, beside the tool.

A call is not a measure of cost. The records of the lifelong corpus hold a turn's sums alone, since its exchanges
are not kept aside, so the table above is of calls. Where each call's own tokens are recorded, on the made-up
corpora, the same roles take:

| Share of the calls, of the prompts' tokens, of the USD | The open model: sweeps in `window-64k`; `test-cases-2` | Haiku: the same |
|---|---|---|
| step | 42 %, 46 %, 43 %; 36 %, 36 %, 32 % | 45 %, 56 %, 42 %; 37 %, 41 %, 35 % |
| step after a draft was sent back | 16 %, 24 %, 22 %; 11 %, 24 %, 21 % | 7 %, 10 %, 4 %; 9 %, 18 %, 8 % |
| answer | 15 %, 21 %, 21 %; 18 %, 25 %, 25 % | 16 %, 22 %, 17 %; 20 %, 33 %, 28 % |
| check of a draft | 14 %, 0 %, 0 %; 18 %, 1 %, 0 % | 16 %, 1 %, 5 %; 20 %, 1 %, 5 % |
| second writing | 9 %, 6 %, 9 %; 13 %, 9 %, 14 % | 9 %, 4 %, 12 %; 14 %, 7 %, 24 % |

Each cell is one pass: the first before N2's build on the sweeps, the second A5H.1's on `test-cases-2`. The check of
a draft is a seventh to a fifth of the calls and one hundredth of the tokens. A step after a send-back reads a
fuller context than a first step, and takes one and a half to two times its share of the calls in tokens. So a
count of the model's calls tells the check too dear and the late steps too cheap; a rule that reads the calls of a
turn is to be read with the turn's tokens beside it.

### The way into a listed node (table B)

Of the nodes that `find_nodes` listed in a pass's turns, each once a turn, with what a later call of the model in
the same turn did with it: the calls of tools that one reply asks for were written before any of them was answered,
so none of them is later than another. A node that had no description when it was listed is told from the record: it
is called by its three leading terms, having no title. The plan would read that from the stand's descriptions; the
record tells the day of the call, and the stand another.

| Lifelong, `window-64k` | Listed | Called by terms | Described later | A scope laid in it | Neither |
|---|---|---|---|---|---|
| A5H.3: the open model | 93 | 86 | 5 | 1 | 87 |
| Haiku | 200 | 191 | 0 | 2 | 198 |
| N1.5: the open model | 102 | 90 | 8 | 3 | 91 |
| Haiku | 227 | 223 | 3 | 4 | 220 |
| N2.4: the open model | 114 | 104 | 1 | 3 | 111 |
| Haiku | 134 | 110 | 5 | 0 | 129 |

| The communities named beside them | Listed | Described later | A scope laid in it | Neither |
|---|---|---|---|---|
| A5H.3: the open model | 56 | 1 | 1 | 54 |
| Haiku | 102 | 5 | 12 | 88 |
| N1.5: the open model | 63 | 3 | 1 | 59 |
| Haiku | 115 | 0 | 6 | 109 |
| N2.4: the open model | 81 | 4 | 6 | 74 |
| Haiku | 106 | 0 | 4 | 102 |

Of 870 listed nodes 804 had no description, and 836 were not touched again. Where a later call lays a scope, it is
more often in the community beside a listed topic (30 of 523) than in the topic (13 of 870), which is why N3.5
gives that community a name and a state. The first passage that a call in such a scope gives, a listing's too,
comes one to three calls of the model after the listing, by a pass's median. On the made-up corpora `find_nodes` is
called in 0 to 3 turns of a pass; no listed topic is entered by a scope there, and a community beside one in two
passes, four times in all.

### Two passes of one build (table E)

Haiku's two passes of each build over the 16 sweeps in `window-64k`, a question against itself:

| Two passes of | Calls of the model, mean and most | Prompts' tokens, thousands | Recall |
|---|---|---|---|
| the build before N2 | 4.1, 15 | 93, 338 | 0.14, 0.86 |
| N2's build | 3.5, 10 | 80, 264 | 0.11, 0.57 |

A question's calls differ by four between two passes of one build, where a turn makes eight to ten. No build asked
the lifelong questions twice.

### What it does not tell

- The roles of table A are read from a turn's rows and marks. The check of a draft and the findings that write no
  note leave no row, and are told by their place among the calls; the tests hold the rule on made-up turns, and no
  record says which call was which. A request that the provider refused outright leaves its mark on the call before
  it, and is counted as a reply of that call that was not kept.
- A node "called by terms" is one whose name in the record is three terms with commas between them. A title of that
  very form would be counted with them.
- The lifelong questions are one set of 18, which every check of this milestone has seen.
- Table D replays an ending on turns that did not end so. What a model would write from the notes of a shorter look
  is not in a record; the table counts what no tool had given, which is the least that is lost.
- Table D is by model and by the kind of corpus, not by the family of a question as the plan had it. In
  `window-64k` the two are one. In the rows beside, eight families are one row, and a comparison has no planted item
  of its own, so nothing counts as lost on it: 6 of the 20 turns that would end there at `k` of 2 are comparisons.
