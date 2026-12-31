# Graph exploration on the fly, milestone N3 (epic #546)

The plan is [`docs/plans/graph-exploration.md`](../plans/graph-exploration.md). Each package fixed its rules before
it read a number, and they are told here where they are read. Of the lifelong corpus the report gives shares, counts
and times only: no name, title or text.

What the repository has of it: N3.1 to N3.3, and of N3.6 the reader of the passes and this report. The card and the
topic of N3.5 are not merged. They are built on the branch of their pull request, #554, and every number below that
is of a card, of a topic or of the build "now" is of that branch.

What came of it:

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
- **N3.5, on its branch.** A node that `find_nodes` lists comes with its card, and a passage of `search` and `read`
  with the topic that it lies in, behind a profile's key that is on in `window-64k` alone. Its rules were read
  without a model. A list of ten keeps its nodes' state, lead and names within its bound in each of 70 recorded
  queries, as they are and with every node described, once a lead is cut at 160 characters (C1). A call takes what
  it took (C2). The three topics that hold the most of a search's passages hold as much of a subject as the first
  three that `find_nodes` lists: 0.49 against 0.43 on the made-up corpus, 0.39 against 0.39 on the real one (C3).
  **The size part of C3 fails for the legend of the plan and for its short form**: a search fills its 8,000
  characters with passages. So the topic is shown in the room that is left, which 547 of 962 recorded searches and
  813 of 823 recorded readings have; so built, no search loses a passage and 888 of the 962 grow by a tenth at the
  most, which holds the part.
- **N3.6.** A node without a description is described on the fly in time: 72 of 72 within 20 seconds (D1). But the
  names and terms of a description do not lead a search to a narrow subject, on either corpus (D2 fails), so the
  description of `describe` gained no hint; and its result keeps its names and passages within its bound (F), so
  nothing of it is cut. In the screening one turn of Haiku's twelve, and none of the open model's, took a way into
  the graph that a list could not give before, so the two builds were read with the cards on and the rule of quality
  claims nothing. Over 360 turns, two passes of each build on both models, **neither model is ahead and neither is
  behind, a turn over the real corpus takes no fewer calls, and no harm fails on Haiku**: its questions of one fact
  took 1.116 times the calls where the rule allows 1.1, all of it in two follow-ups of the 16 questions. **So by the
  plan's table the card and the topic do not go for merging by the reading, and the owner keeps them on their
  branch.** The models do follow a card: over the real corpus the open model read the passages that a card named in
  4 and 6 of its 18 turns, and nothing shows that those turns are the better for it. The readings cost 8.64 USD of a
  cap of 12.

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
more often in the community beside a listed topic (30 of 523) than in the topic (13 of 870), which is why N3.5, on its
branch, gives that community a name and a state. The first passage that a call in such a scope gives, a listing's too,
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

## The card of a listed node and the topic of a passage

N3.5, issue #549. No model was asked: every number is read through the stand's navigation and the agent's own tools,
over the lifelong corpus and `dev-cases-2`, by the plan's rules C1 to C3, which were written before them. What is
built sits behind the profile key `context.cards`, on in `window-64k` alone, on the branch of pull request #554. It
is not merged, since the paid reading below did not send it for merging (plan, D7): the specifications of this
repository tell nothing of it, and this section is of that branch, with its profiles, its tests and its build.

### What is built

- **Navigation.** A node that `POST /nodes:search` lists comes with the card that the map has of it without a model:
  the state of its description, its title and lead where it has one, its entities by type with their leading names,
  its leading documents. It comes with its two best passages of those that the question found, and with the
  community next above it by its name and the state of its description. A result of `POST /search` and an extract
  of `POST /chunks:read` name the topics that the passage lies in, three at the most, each with its community. They
  are added fields: no model call, no new vector, table or recount
  (on that branch, 07 §7.3, §7.8 and §7.9).
- **The agent**, where a profile sets `context.cards`: `find_nodes` shows the card, and `search` and `read` show
  `in` with each passage, the topic that it lies in, and once a result `topics`, the three that hold the most of
  what it shows (on that branch, 13 §7.1). The three tools' descriptions name the new
  fields and say nothing of when to call them. With the key off the results and the descriptions are what they
  were, which tests hold for the two other profiles.

### The size of a card (C1)

The plan had the list shown through the forms of the map. A node in the map's whole form, with its passages and the
community above it, takes about 1,300 characters, and a list of ten has 8,000 in `window-64k`. So a list has forms
of its own, each for all of its nodes, and says what a lesser one leaves out: the documents of passages; then the
leads too; then also the names and the passages; and last the card as a whole, where a node is as a list without
cards has it. Where not even that holds every node, the list is the one without cards, so that a card costs a list
no node. The review of this task found that the first build did not keep that: in the least form of a card a list
showed 7 nodes where the list without showed 10, at 2,000 characters. A test now holds the two over a sweep of
bounds.

The rule: of the recorded queries of `find_nodes`, asked again for ten nodes at 8,000 characters, 9 in 10 keep at
least eight nodes with state, lead and names. Of the 73 distinct queries of the `window-64k` passes 70 list ten
nodes now, 61 of them topics and 9 communities. Of their 700 nodes 595 have no description, and so no lead: a list
of topics has three described nodes at the most (55 of the 61 have none), and a list of communities ten. So the rule
was read twice: on the lists as they are, and with a lead longer than a list shows given to every node, which is
what a corpus whose descriptions are all written would list.

| A lead cut at | Lists of the 70 that keep the leads, as they are | With every node described |
|---|---|---|
| 300 characters | 61: fails | not read |
| 250 | 69 | 25: fails |
| 200 | 70 | 59: fails |
| 190 | not read | 63 |
| 180 | not read | 65 |
| 160 | 70: **holds** | 70: **holds** |

A lead in a list has 160 characters. The first build of this task took 250, the longest that held on the lists as
they are. The review asked what a list of described nodes keeps: at 250 it is 25 of 70, the other 45 falling to the
form without any lead. At 160, 36 of the 70 lists as they are come whole and 34 without the documents of passages;
with every node described all 70 come without those documents. A list is 7,124 characters at the median where it
was 2,112, and names 32 things that a later call can take where it named 17, 15 of them passages. The card of a
node without a description is the state, the names and the passages.

### What a call costs (C2)

That branch's navigation and `develop`'s ran beside each other over one database, and the recorded calls were asked
of each in turn, the order swapped from one call to the next, in the same minutes and on mains power: alone, then
four at once. Of `find_nodes` they are the 79 distinct recorded calls; of `search` the first 60 of each corpus,
as `bridge` for ten passages.

| Seconds | Alone, the median | Alone, 95 in 100 | Four at once, the median | Four at once, 95 in 100 |
|---|---|---|---|---|
| `POST /nodes:search`: `develop` | 0.500 | 0.844 | 0.585 | 0.941 |
| with the card | 0.510 | 0.890 | 0.586 | 0.950 |
| `POST /search`: `develop` | 0.445 | 1.022 | 0.458 | 1.142 |
| with the topics | 0.436 | 1.034 | 0.500 | 1.149 |

The rule: alone, the median no more than 0.1 s above for a list and 0.05 s for a search; with four at once, the
time of 95 in 100 no more than a tenth above. **It holds for both**: 0.010 s and a ratio of 1.010 for a list,
0.009 s under and 1.006 for a search. A search's median with four at once is 0.04 s above, which the rule does not
read.

### Whether the topics of a search lead to the subject (C3)

The rule reads what a turn is shown: the agent's own `search`, `bridge`, ten passages. A is the three topics that
hold the most of those ten, B the first three topics that `find_nodes` lists, each by the share that its three hold
of what bears on the question: the subject's planted sentences on the 16 nameless sweeps of `dev-cases-2`, the
chunks of the rubrics' documents on the 18 lifelong questions.

| | A | B | The rule | |
|---|---|---|---|---|
| `dev-cases-2`: the bench, before anything was built | 0.484 | 0.428 | A at least half of B | holds |
| through the built tool | 0.489 | 0.428 | | holds |
| the lifelong corpus: the bench | 0.377 | 0.385 | A no less than B less 0.10 | holds |
| through the built tool | 0.386 | 0.385 | | holds |

The bench and the tool differ where two topics hold as many passages. Printed beside, deciding nothing: with
`hybrid` in place of `bridge` A is 0.599 and 0.357; all the topics that the passages of a result name in `in` hold
0.567 and 0.397. None of the 340 shown passages lies in no topic.

**The size part fails as the plan drew it.** The rule's third part: for 9 of 10 recorded searches the result grows by
a tenth at the most and loses no passage to the bound. The 962 recorded searches of the `window-64k` passes that
answer now were asked again at 8,000 characters with the legend as the plan drew it (reference, title or terms, state,
and the community by its name) and with its short form (reference and community):

| | Holds for | Lose a passage | Longer by more than a tenth |
|---|---|---|---|
| the legend of the plan | 0 of 962 | 481 | 481 |
| its short form | 409 of 962 | 479 | 74 |
| the short form in spare room alone, as built | 888 of 962: **holds** | 0 | 74 |

A result without the fields is 7,033 characters at the median of 8,000: the snippets fill the bound, and whatever
is added pushes a passage out. The plan says that if only the size fails, `topics` shrinks to reference and
community; that form fails the same part. **So the short form is built to take spare room alone**, which is the
builder's reading of the plan's fallback and the owner's to weigh: a result shows the passages that it shows
without the key, and of the topic both fields, `in` alone, or neither, whichever its bound still holds. Held to the
rule's own count, that form keeps the part: asked again, each of the 962 searches shows the passages that it shows
without the key, and 74 are longer by more than a tenth, all of them among those that show both fields. Through the
built tools, on the distinct recorded calls of the same passes:

| At the bound of `window-64k` | Asked | Both fields | `in` alone | Neither | Shows what it showed without |
|---|---|---|---|---|---|
| `search`, 8,000 characters | 962 | 483 | 64 | 415 | 960; asked again, 962 |
| `read`, 16,000 | 823 | 805 | 8 | 10 | 823 |

A model would see the topic of a passage in 547 of 962 of those searches, the ones that leave room, and in 813 of
823 readings. Where both fields come, a search is longer by 8.5 % at the median and a reading by 3.5 %. The two
results of a comparison are two answers of navigation, minutes apart: in the run of the table two searches gave
other passages the second time, and when all were asked again none did. Within one answer a result with the fields
shows the passages of the one without by how it is made, which tests hold to the character of a bound.

### The room of the new words

The three descriptions take 801 characters more with their new sentences: 22,191 with version 3 of the system text,
10,087 tokens by the profile's estimate, where the tools and the text took 9,723. `window-64k` had 95 tokens to spare
under its second rule, so by the plan the rest comes off its card of the map: on that branch `context.card_chars` is
10,800 where here it is 11,600, and the 95 tokens stand. What that costs the opening, read through the tool `map`:

| The opening's card | At 11,600 | At 10,800 |
|---|---|---|
| the lifelong corpus, 25 nodes at the top | a list of the 25, with 145 borders | a list of the 25, with 132 |
| the largest top that the brief form holds, by that corpus's nodes (464 characters each at the median) | 24 nodes | 22 |
| `dev-cases-2`, 6 nodes | whole, 7,740 characters | the same |

### What it does not tell

- No model read a card or a topic for these rules. Whether one leads a turn into a node is the screening's question
  (N3.6).
- C1's second reading gives every node a lead of the full length; it is not a list of written descriptions. What a
  list of described topics shows is read again in N3.6, once descriptions are written and before a model reads one.
- A turn's record keeps the references of a result and not its text. The passages of a card are references, so a
  record tells a reading that followed a card. Its names are names: which entity a card was the first to name is
  read by name, from the recorded call asked again, and not from a record's references. And the audit's table B
  tells a listed node from the community beside it by its title, which both have under the key: it is not read on
  such records.
- A call that repeats a list of nodes is told to ask in other words, with the key as without it, though the list
  names passages now. So a reading that follows a list followed its card, and not a line of the loop.
- C3's first two parts say that the topics of a search hold a subject about as well as those of a list. They do not
  say that a model follows them, and on the lifelong corpus both hold under two fifths of it.
- Half of the recorded searches have no room for the topic. Those are the full ones, of ten passages; the rule was
  written so that none of them loses a passage, and the reading of N3.6 has the topic in the others alone.
- The times are of one host and one stand, both builds in the same minutes. A search differs more from one hour to
  another than the two builds differ.
- The recorded calls are those of earlier passes over the same questions, and the lifelong questions are one set
  of 18.
- The passages that open a turn say their topics too where the key is on, which a test holds. The one profile
  with the key opens a turn with no passages, so no reading of this milestone shows them.

## Descriptions on the fly, and the reading of two builds

N3.6, issue #550. The stand ran the description service over the lifelong corpus and the made-up ones, its texts
written by Haiku for both agents. The descriptions as they stood after loading were saved, and put back before each
bench that writes one and before each pass of a model. The rules D1, D2, F, S, Q, E and H are the plan's, written
before a number was read, and each is told where it is read.

### What is built

The reader of the passes, `tools/agent/arms.py`, and nothing in the agent: D2 failed, so the description of
`describe` gains no hint, and F held, so no form of its result is cut. The agent that was read is the one that N3.5
left, on its branch. The reader reads the records of passes, and takes nothing of that branch.

### What the nodes have (D0)

| Corpus | Topics with a description | Communities | Domains |
|---|---|---|---|
| `dev-cases-2` | 0 of 59 | 33 of 33 | 6 of 6 |
| the lifelong corpus | 4 of 1,222 | 62 of 62 | 23 of 25 |

A list of `find_nodes` is of topics unless a call asks for another level. So nearly every node that a list shows is
cold: it has its passport and no text.

### How long a cold node takes (D1)

The rule: asked through the agent's own `describe`, 95 in 100 cold nodes answer within 20 seconds. The nodes are
those of D2 below, 26 cold of 45 on the made-up corpus and 46 of 75 on the real one; the first 12 of a corpus were
asked one at a time and the rest three at once.

| Corpus | Cold nodes | Seconds, median | 95th in 100 | Most | Within 20 s |
|---|---|---|---|---|---|
| `dev-cases-2` | 26 | 6.2 | 6.3 | 12.2 | 26 |
| lifelong | 46 | 6.2 | 10.2 | 10.3 | 46 |

**D1 holds, 72 of 72.** For 69 the text was written. For three the service refused what the model wrote, after its
one repair (a first paragraph of the wrong length, a paragraph without a mark of its source), and the call answered
with the passport and the reason. The later benches asked for four more texts of nodes without one: three were
written and one was refused again.

### Whether a description's words lead to the subject (D2)

No agent model. For each question the first three nodes of `find_nodes` at levels 0 and 1 were described, and
searches were formed from each description without a model: its five leading entity names as one `OR` query, its
first ten terms, its first paragraph; `bridge`, 20 passages each. They were added to the question's own first 20,
rank by rank, until 100 passages were held, and held against the first 100 of the question's plain ranking. The plan
had no bound on the union; the service ranks 100 passages at the most, so a longer union would have had nothing to be
held against.

- Made-up corpus, the 12 sweeps by a subject: of their 220 planted sentences that share no word with the question,
  the share of which a passage is held. The rule asks for 0.05 more than plain.
- Lifelong corpus, 18 questions: of the documents of a question's rubrics, the share of which a passage is held, the
  mean of the questions. The rule asks for no less than plain less 0.02.

| | Made-up corpus | Lifelong corpus |
|---|---|---|
| The question's own 20 passages | 0.050 | 0.161 |
| With the searches of the descriptions, 100 passages | 0.082 | 0.263 |
| The plain ranking, 100 passages | 0.159 | 0.353 |
| With less plain | -0.077: **fails** | -0.090: **fails** |
| Questions ahead, behind | 1, 6 | 2, 16 |

The own 20 hold 0.050 of the 220, which is the number that N1's report has: the bench reads what that one read.
Beside it, deciding nothing, each level and each form alone, against as many passages of the plain ranking:

| With less plain | Made-up corpus | Lifelong corpus |
|---|---|---|
| Topics alone | -0.068 | -0.072 |
| Communities alone | -0.077 | -0.127 |
| The names alone | -0.064 | -0.099 |
| The terms alone | -0.041 | -0.078 |
| The first paragraph alone | -0.077 | -0.128 |

No level and no form is ahead of the plain ranking on either corpus. A description is written from what leads its
node, and a subject that is a small part of a topic is not there. The sources say the same: of the 48 topics listed
for the made-up questions, three a question, the sources of 9 hold a document of the subject, and of the 54 of the
real corpus 30 do; a community's sources are its parts and no documents. **So no hint is written:** the description
of `describe` does not say that a description's names and terms are words to search by, and on these two corpora
they are not.

### What `describe` keeps within its bound (F)

The rule: for 9 of 10 nodes that recorded turns were given, the result of `describe` at 8,000 characters keeps the
names of entities and the passages. Of the 26 nodes that the recorded turns of the lifelong passes described, 26
keep both, at 4,317 characters at the median and 5,254 at the most. The passes over the made-up corpus in this
window recorded no `describe`, so the nodes of D2 were read beside: 45 of 45 and 75 of 75, the longest 5,833.
**F holds**, and no form is cut.

### The size of a card where descriptions are written (C1, read again)

N3.5 read its rule on lists as they are and with a made-up lead on every node. After D1 and D2 had written their
texts, and before the saved ones were put back, the 70 recorded lists were asked again: 325 of their 700 nodes had a
lead, where 105 had. All 70 keep the state, the lead and the names of their ten nodes: 11 come whole and 59 without
the documents of passages, at 6,749 characters at the median and 7,992 at the most, of 8,000. C1 holds on written
descriptions too.

### Whether a model takes a new way (S, the screening)

Six of the 18 lifelong questions and six of the 16 sweeps of `dev-cases-2` that name nothing, in each set the six
whose identifier has the least SHA-256, were asked of both models with `context.cards` on, the saved descriptions put
back before each model's pass. A turn is counted where a call of its model names a reference that one of four ways
gave and is given, by that call, the text of a passage that its context had not: on the lifelong corpus one of a
document that it had no passage of, of a sweep one that holds a planted sentence of its subject. The reader's
definitions were committed before a pass was asked. The plan's "by it" is read the narrow way, and what a way gives
the broad way, where a record does not tell the plan's words apart:

- a way is taken by the call that names its reference and is itself given the new text, and not by any later
  reading;
- "its context had not" is read as "no call of the turn before had been given";
- the text of a passage is what a reading gives, or the part of it that a search's listing shows, both in what a
  call is given and in what the turn had before it. Were it what the tool `read` gives alone, in both, one lifelong
  turn of the open model would be counted too, by a card's passage whose document a search had listed: the reading
  would then be in part on both models, which the plan's table answers alike;
- a call names what the service read of it: its arguments with their shapes set right, and the references of a
  reading told apart where one text holds several. The review of this task asked for that after the passes; of the
  5,159 recorded calls of the screening and of the two builds, none names another reference so read than as it was
  written. What the service does to a reading by what the turn knew, which a record does not keep apart, is not
  repeated: a document's reference a digit off set right, and one that the turn had left out beside a scope;
- a cold node gives its own reference, and the passages and documents that its description was the first to name;
- a card's passage is one that a list of nodes was the first to name, or its document;
- a card's entity is one that a call was the first to give, by a name which a list had shown before and the question
  does not hold. A record keeps no name of a card, so each recorded list was asked of navigation again for its names;
- a linked node is one that the description of another was the first to name: one of its links, the node above it or
  the one that it became, and of a community the nodes of its sources, which a record does not tell from links. The
  plan has a node that "only" a description's links named; here a list that names the node later takes nothing back.

A node that a list named, or the community beside it, is the way that turns took before the cards: it is printed and
counted for nothing. The reading holds on a model where three of its six turns of a set are counted, and more than
in N2.4's recorded turns of the same questions; it holds in part where one turn is counted.

| Model | Questions | Turns | A cold node | A card's entity | A card's passage | A linked node | A listed node | Counted | In N2.4's turns | Reads |
|---|---|---|---|---|---|---|---|---|---|---|
| open model | lifelong | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | nothing |
| open model | sweeps | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | nothing |
| Haiku | lifelong | 6 | 0 | 1 | 0 | 0 | 0 | 1 | 0 | in part |
| Haiku | sweeps | 6 | 0 | 0 | 0 | 0 | 0 | 0 | 0, 0 | nothing |

The column of N2.4 gives its counted turns; of the old way, a listed node, its turns of the same six lifelong
questions have one of each model.

**S shows nothing on the open model and holds in part on Haiku**, by one turn of twelve. In that turn two lists of
nodes came with their cards; the next step asked `find_entities` for six names, three of them names that the cards
had shown and the question does not hold; and two later steps read under the scopes of two of those entities and
were given passages of documents that the turn had none of. No recorded turn of that question read under those
entities. One of the three names an earlier pass had asked for without a card, so a model can come to such a name
by itself.

Beside it, deciding nothing, on the same six questions of each set:

| | Open model, lifelong | Haiku, lifelong | Open model, sweeps | Haiku, sweeps |
|---|---|---|---|---|
| Calls of the model a turn, N2.4 to now | 19.8 to 21.0 | 12.8 to 14.3 | 19.5 to 17.5 | 8.8 and 11.8 to 9.3 |
| Turns that called `find_nodes` | 2 to 2 | 4 to 5 | 0 to 0 | 0 and 1 to 0 |
| Calls of `describe`, cold among them | 2, 0 to 3, 2 | 5, 1 to 0, 0 | none | none |

- On the made-up corpus no turn of the twelve called `find_nodes` or `describe`, with the cards as without: there the
  map is not asked, which N2.4 found too. So the sweeps read nothing of a card, and S is of the lifelong corpus alone.
- The open model described two cold topics in one turn. It had their references from the topics of a search's
  passages, which is what N3.5 added to a passage; each text was written in 6 seconds; and what it then read was of
  documents that it had. It is the one turn of the 24 that named a passage's topic in a later call.
- Haiku called `describe` in none of its six lifelong turns, where its recorded turns of the same questions have five
  calls: with the state, the lead and the names in the list, it did not ask for the text. Six turns do not say
  whether that holds.

By the plan's table, a reading that holds in part on a model has the two builds read with the cards on, and
its quality rule printed without a claim.

### The first request of a turn, in each window

The plan holds `window-200k` and `window-32k` to the requests of the build before, and in `window-64k` the system
text and the tools that are not changed. Both builds were asked on the stand for what the first request of a turn is
made of, three questions in each window, and the parts were held together by their hashes.

| Window | The system text | The tools' definitions | The map's card | The passages that open a turn |
|---|---|---|---|---|
| `window-200k` | equal | equal, all nine | equal | equal, for each of the three questions |
| `window-32k` | equal | equal, all four | equal | the window opens with none |
| `window-64k` | equal | six of nine equal | equal | the window opens with none |

In `window-64k` the definitions of `search`, `read` and `find_nodes` differ: they are the three that N3.5 changed,
and the words are those for the new fields. So the two builds of the reading below differ in what those three tools
are said to give and in what they give, and in nothing else that a model reads.

### The two builds read together (P)

"Before" is the head of N3.2 and "now" the head of N3.5's branch, both in `window-64k` with the description service
on. By the plan's table a screening that holds in part has "now" asked with `context.cards` on; no number of empty
steps was taken (N3.3), so there is no stopping in it.

- The 18 questions of the lifelong corpus and the 16 sweeps of `test-cases-2` that name nothing: two passes of each
  build. The set's 16 questions of one fact, ten focused and six follow-ups, each follow-up after the profile that it
  continues: one pass of each build. With those profiles that is 180 turns a model and 360 in all, and each was
  answered.
- The order was before, now, now, before, one model at a time, on mains power. The saved descriptions were put back
  before each model's pass, and each time the same 169 rows stood: the 128 of D0's table and 41 of `test-cases-2`.
- `test-cases-2` was read this once. The lifelong questions are one set of 18, which the benches and the screening
  above had seen.

What a turn took, the mean of a build's two passes; the questions of one fact have one pass:

| A turn | Open model, before | now | Haiku, before | now |
|---|---|---|---|---|
| Lifelong: calls of the model | 18.2 | 18.6 | 12.8 | 13.9 |
| Lifelong: tokens, thousands | 344.6 | 369.8 | 292.3 | 316.0 |
| Lifelong: USD | 0.0373 | 0.0408 | 0.0272 | 0.0282 |
| Lifelong: seconds | 199 | 230 | 113 | 118 |
| Sweeps: calls of the model | 13.2 | 12.8 | 9.0 | 9.8 |
| One fact: calls of the model | 8.8 | 6.7 | 5.4 | 6.0 |

The rules are the plan's. A question has the mean of its two passes in each build, and "ahead" and "behind" are the
exact paired test over those means, at 0.05. A model is behind also where the share of its marks inside the subject
falls by more than 0.05, which on the sweeps is read as the share of its cited passages that hold a planted
sentence. The reader prints the rules of this table, the recall to two places and the calls as a turn's mean, what each
pass took and, as `screened` over the same passes, the turns by their ways. The sums and the third places here and
the other numbers below (what two passes differ by, the turns and calls of the map, the answers read by
eye, the spend) were counted from the same records by readings that the repository does not keep.

| Rule | Open model | Haiku |
|---|---|---|
| Q, lifelong: documents of the subject that an answer cites, 18 questions | 8.44 to 8.67; ahead p 0.37, behind p 0.66 | 16.22 to 15.78; ahead p 0.74, behind p 0.28 |
| The share of its marks inside the subject | 0.78 to 0.78 | 0.80 to 0.81 |
| Q, sweeps: recall, 16 questions | 0.303 to 0.340; ahead p 0.055, behind p 0.95 | 0.370 to 0.390; ahead p 0.23, behind p 0.78 |
| The share of its cited passages that hold a planted sentence | 0.84 to 0.91 | 0.83 to 0.83 |
| E, lifelong: the median of the model's calls of a turn | 16.2 to 19.2, for more tokens | 11.0 to 11.2, for more tokens |
| H, one fact: recall, 16 questions | 1.000 to 1.000 | 1.000 to 1.000 |
| H, one fact: the model's calls | 140 to 107 | 86 to 96, 1.116 times |

- **Q: neither model is ahead, and neither is behind.** The screening held only in part, so Q is printed and
  claims nothing either way. The nearest to a gain is the open model's sweeps, at p 0.055.
- **E does not hold on either model**, and decides nothing, since no stopping was built: a turn over the lifelong
  corpus takes as many calls of the model as it took or more, and 7 to 8 in 100 more tokens on both.
- **H holds on the open model and fails on Haiku**: its questions of one fact took 1.116 times the calls, where the
  rule allows 1.1, for the same recall.

**So, by the plan's table, the card and the topic do not go for merging by this reading: no harm fails on one model.**
The plan leaves the decision to the owner then, who keeps them on their branch (2026-12-31). The plan's further arm is
for a "now" that held both the exploring and the stopping, which this one did not, so none was asked.

### Where no harm fails

All ten calls more are in two of Haiku's six follow-ups, which took 9 and 13 calls where they took 4 and 4. In both
the turn opened the scope of an entity, its first draft was sent back, and it then read that scope to its end, in
three and five readings. The other 14 questions of one fact took 74 calls where they took 78, and the ten focused
ones are level or one call fewer, each. The same loop sent the same kind of draft back in both builds: what differs
is that the model opened a scope. One pass does not tell whether the cards led it there, and the window has no
earlier record of these questions to set beside it. A single turn moves this rule either way: of the 33 calls fewer
of the open model, 22 are one focused question, which took 27 calls before and 5 now.

### What two passes of one build differ by

| A question differs, between two passes of one build, by | Open model, before | now | Haiku, before | now |
|---|---|---|---|---|
| Lifelong: documents cited | 3.3 | 2.7 | 4.6 | 3.9 |
| Lifelong: calls of the model | 8.0 | 8.6 | 3.7 | 3.8 |
| Lifelong: the share of marks inside | 0.10 | 0.13 | 0.07 | 0.06 |
| Sweeps: recall | 0.13 | 0.15 | 0.23 | 0.09 |

| The mean of each pass | Open model, before | now | Haiku, before | now |
|---|---|---|---|---|
| Lifelong: documents cited | 8.06, 8.83 | 8.44, 8.89 | 16.72, 15.72 | 15.50, 16.06 |
| Lifelong: the median of the model's calls | 16.0, 14.5 | 16.0, 18.0 | 10.0, 10.5 | 12.0, 11.5 |
| Sweeps: recall | 0.295, 0.310 | 0.310, 0.371 | 0.333, 0.407 | 0.360, 0.421 |

In the documents that an answer cites, on both models, and in Haiku's sweeps, the two builds differ by less than the
two passes of "before" do: Haiku's two passes of "before" are a whole document apart, and its two builds 0.44. The
open model's sweeps and calls are not so: its builds are 0.037 of recall apart where its passes of "before" are
0.015, and 3.0 calls at the median where 1.5. By questions: on the lifelong corpus the open model's "now" cites more
on 8 and fewer on 8, Haiku's more on 5 and fewer on 10; on the sweeps "now" is ahead on 8 and behind on 5, and on 7
and 5.

### How the turns went to the map

Over the lifelong corpus, each build's two passes of 18 turns:

| | Open model, before | now | Haiku, before | now |
|---|---|---|---|---|
| Turns that called `find_nodes` | 12, 9 | 9, 11 | 10, 10 | 14, 15 |
| Calls of `find_nodes` | 17, 10 | 9, 12 | 12, 13 | 15, 20 |
| Calls of `describe`; of nodes without a text | 12, 9; 5, 0 | 7, 4; 0, 2 | 2, 3; 1, 0 | 3, 3; 0, 2 |
| Turns that took a way which a list did not give before | 0, 0 | 4, 6 | 0, 0 | 3, 1 |
| by a card's passage | | 4, 6 | | 1, 0 |
| by a card's entity | | 0, 0 | | 1, 1 |
| by a linked node | 0, 0 | 0, 0 | 0, 0 | 1, 0 |
| by a cold node | 0, 0 | 0, 0 | 0, 0 | 0, 0 |
| Turns that entered a listed node, the old way | 2, 1 | 0, 0 | 1, 1 | 1, 1 |

- **The cards are read and followed.** Over all 18 questions the open model read, in 4 and 6 of its turns, passages
  that a card had named, and was given documents that it had not held; the six questions of the screening had shown
  none. Haiku took such a way in 3 turns and in 1. A list had no passage and no name before, so "before" has none of
  the first two ways by what it is: the count says that the ways are taken, and not that a turn is better for them.
- The counts lean on what the text of a passage is. Were it what the tool `read` gives alone, and not also the part
  that a search's listing shows, the turns would be 7 and 9 of the open model's and 2 and 4 of Haiku's, nearly all by
  a card's passage: a turn then reads more documents that it had only seen listed. With that asked of the call alone,
  and what the turn had before it left as it is, they are 4 and 6, and 1 and 1. The reader's word for a pass, which
  holds at three counted turns, is the screening's rule of six questions: over a pass of 18 it is not read.
- **Whether they are better for them is not shown.** Beside the rules and deciding nothing: the open model's ten
  such turns cite 9.1 documents of the subject where the same questions had 7.5 before, more in seven and fewer in
  two, and its other 26 turns 8.5 where they had 8.8. Haiku's four cite 17.5 where they had 18.2. The turns are
  chosen by what they did, so this is a place to look and no result.
- **Half of Haiku's lists came without names and passages.** It asks `find_nodes` for 15 nodes or more in 22 of its
  35 calls, and 17 of those lists came in a form that leaves out the lead, the names and the passages, which is what
  the bound holds of so many. Each of the open model's 21 lists was of ten nodes or fewer and showed them. C1 was
  read on lists of ten.
- **`describe` is called less with the cards** by the open model, 11 calls where 21, and as rarely as before by
  Haiku. A text was written for a node that had none 6 times in the passes of "before" and 4 times in those of "now",
  none of which led a turn to a passage that it had not.
- **Haiku goes to the map in more turns**, 14 and 15 of 18 where 10 and 10, and its turns take a call more at the
  mean.
- On the six lifelong questions of the screening a turn took 14.5 calls of the open model before, 21.0 in the
  screening and 18.4 now; of Haiku 13.4, 14.3 and 15.8.
- **The made-up corpus still sends no model to the map**: `find_nodes` is called in 0 to 2 turns of a pass of 16 to
  38, and `describe` in none. What P reads of a card it reads on the lifelong corpus; the sweeps and the questions
  of one fact read the topic of a passage, and whether anything is harmed.

### Read by eye

Twenty answers of each model over the made-up corpus, whole: ten of the sweeps, drawn by a seed, as each build
answered them in its first pass. The answers over the lifelong corpus were not read by eye.

- No answer of "now" names a topic, a node or the map, and none cites a node. The answers of the two builds have one
  form: the open model lists documents with their marks, and Haiku does, and then tells what it searched and did not
  read.
- Both builds stop at the wordings that their searches gave, as N1 and N2 found. On one question both models, in
  both builds, give the same five passages of one wording of eight.
- A question's recall moves both ways between the builds, by which wordings a search gave and what the last writing
  kept: of the open model's ten, three rise by three to five items and two fall by three and four; of Haiku's, two
  fall by three and five and five are level.
- The scorer credits an item where its passage is cited, also in a sentence that says the passage was not read or is
  not what was asked. Haiku writes such sentences in two of the ten answers of "before" and in three of "now", and
  up to six of the ten items credited to one answer stand only there; the open model lists what it states. This
  favours neither build, and it puts Haiku's recall of the sweeps above what its answers tell, in both.
- One of the 40 turns called `find_nodes`, Haiku's in "now". It was given ten nodes with their cards, and no later
  call of it names a node, a card's entity or a card's passage. Its draft was sent back twice, it took 15 calls where
  the turn before took 7, and its recall is the same.

### What was spent

| | USD |
|---|---|
| The descriptions that the benches wrote (D1, D2, F) | 0.07 |
| A turn asked to try the stand | 0.03 |
| The screening, with the two descriptions that it wrote | 0.74 |
| The two builds: the open model 4.72, Haiku 3.08, the ten descriptions that the passes wrote 0.01 | 7.80 |
| **All, of a cap of 12** | **8.64** |

### What it does not tell

- **Anything of another window or another model.** Every number is of `window-64k` on these two models. On N3.5's
  branch the other two windows have the key off and their requests unchanged.
- **Whether the two follow-ups are chance.** No harm was read in one pass, as the plan set it, and its failure lies
  in two turns of 16. A second pass of those questions in both builds would tell; it was not asked, since the plan
  reads the set once.
- **Whether a card helps a question that needs it.** The made-up corpus, where what an answer misses is known,
  sends no model to the map, so the cards were read where the truth is a rubric and not a list of facts.
- **What a list of more than ten nodes should keep.** The forms were sized on lists of ten (C1), and Haiku's lists
  of 15 lose the names and the passages together.
- **The reader's count of a way** takes "by it" narrowly and what a way gives broadly, as told under the screening,
  and a card's names are known by asking each recorded list again, not from the record.
- **Seconds** are of one shared host and decide nothing.
- The descriptions were written by Haiku for both agents.
