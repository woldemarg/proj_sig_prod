# N3: graph exploration on the fly (`find_nodes` + `describe`) and fewer agent steps

**Status: done, 2026-12-31; the card and the topic of N3.5 are not merged.** N3.1 and N3.2 are built. N3.3 read the
recorded turns, and by its rule no number of empty steps is taken: N3.4 builds nothing
([report](../reports/graph-exploration.md#the-audit-of-recorded-turns)). The predicate of an empty step therefore
lies beside the tool that counts by it (`tools/agent/idle.py`), and not in the agent, whose loop has no call for it.

N3.5 is built behind `context.cards` on the branch of its pull request (#554), and is not merged: the reading of
N3.6 did not send it for merging, and the owner, whose decision it then was, keeps it on its branch (2026-12-31).
Three things there differ from its text below
([report](../reports/graph-exploration.md#the-card-of-a-listed-node-and-the-topic-of-a-passage)): a list of
`find_nodes` has forms of its own and not the map's, whose whole form of ten nodes passes the bound; the size part
of C3 failed for the legend and for its short form too, so the short form is shown only in the room that a result's
passages leave, which holds the part; and the sentence of fact says that an undescribed node "has raw terms, no
text" where the text below has "has only its raw terms", which the names and passages of the same card would
contradict.

N3.6 is read ([report](../reports/graph-exploration.md#descriptions-on-the-fly-and-the-reading-of-two-builds)): D1 and
F hold and D2 fails, so `describe` gains no hint and loses no form. S held in part, on one model, so P was asked with
the cards on; by its table the card and the topic do not go for merging by the reading, since H fails on one model.
Of N3.6 the repository has the reader of the passes and the report. These things differ from the text below:

- D2's union of passages is held at 100, the most that the service ranks.
- S's "by it" is read the narrow way: a way is taken by the call that names its reference and is itself given the
  new text, and not by any later reading; and "the context had not held" is read as "no call of the turn before had
  been given".
- What a way gives is read the broad way. A linked node is one that a description was the first to name, and not the
  only one to: its links, the node above it and the one that it became, and of a community the nodes of its sources,
  which a record does not tell from links. A cold node gives the documents that its description named as well as the
  passages. The text of a passage is what a reading gives, or the part that a search's listing shows.
- A record keeps no name of a card, so each recorded list was asked again for its names.
- D6's share of marks inside the subject is read, on the sweeps, as the share of the cited passages that hold a
  planted sentence.
- The twenty answers of each model that were read by eye are of the made-up corpus.

Milestone N3, epic #546, the one after [N2](scalable-navigation.md): the plan of the owner's brief of 2026-12-31, with
issues #538 and #539 included, approved on 2026-12-31 as its fifth revision after the owner's four reviews. What
follows is that revision; the folders of the recorded passes are written as the passes' names, and its step 0, the
housekeeping of the milestone before it, is left out. One tested, self-reviewed PR per task into `develop`; the owner
merges. One operator, one stand.

## Context

N1 and N2 closed two dead ends (the sentence-window store, a note of communities in a search's result) and left
three facts: on the real corpus the models go to the map by themselves (21 of 36 turns); what they miss is said in
other words (6 to 8 of 85 wordings that share no word with the question, 26 to 30 of 33 that share one); and the
tools take 2 to 8 % of a turn, so time and USD are in the model's own steps. The brief asks for the passage from
exploring the map to reading inside it: a node card in `find_nodes`, `describe` used on undescribed nodes, the
topic of a found passage, and fewer idle steps. Wanted outcome: either more of a hard subject found, or clearly
fewer model steps on a large corpus with no loss, shown on both models by rules written first.

## What the fourth review changed

| # | Finding | Change |
|---|---|---|
| 1, 6 | S could hold on the way that recorded turns already took, on questions chosen for their map calls | S holds only on ways that the old listing could not give, and only above the same count in N2.4's records; a listed node in a scope is a printed row; the questions are chosen by a hash, not by records |
| 2 | P reads `window-64k`, and Compose binds `window-200k` by default | the new fields sit behind a profile key, `context.cards`, on in `window-64k` alone; the other profiles' requests stay today's to the byte; every claim is of `window-64k` |
| 3 | k was chosen and checked on large-window passes | table D is chosen and checked on `window-64k` records alone; the large-window passes are printed beside |
| 4 | idle could replace a hand-off or a spent budget | idle sets `last` only where `onward` left it empty |
| 5 | step 0 closed a milestone that is closed | dropped |
| 7 | the extra arm was one pass against two-pass means | two passes, of one model alone; with both models behind no arm is asked |

The earlier reviews' changes stand. First: the description cache restored before every run, dev and test told
apart, a runtime predicate shared by the audit and the loop, the topic in `read` too, companion keys with their own
form, the card read for the page alone. Second: the stopping hook in `loop.tools`, a reader of its own, stopping
built before the card, C3 in `bridge`, H on recall and model calls, both second passes dropped together. Third: the
sentence of fact about an undescribed node apart from D2, neutral code not dropped, `context.idle` k only on a
saving that P shows.

## Checked in the code and in the recorded turns (read-only)

| Brief's point | What is there | Consequence |
|---|---|---|
| `find_nodes` gives title, terms, size, score | True (`ig_agent/nodes.py` `placed`). The map already has a card without a model: lead, state, entities with names, documents (`ig_navigation/served.py` `MAP`; `nodes.py` `whole`/`brief`/`line`) | N3.5 reuses that card |
| Most nodes have no title | In the lifelong turns of A5H.3 and N2.4, `find_nodes` listed 112, 225, 121 and 138 nodes (the sum of its results' `nodes` counts, equal to the references that carry a name; the unnamed references beside them are the topics' parent communities). Of them 105, 216, 111 and 112 are named by three raw terms | holds |
| `describe` is rarely called | 6 to 8 calls in 18 turns a model, against 12 to 15 `find_nodes` calls; nearly all on nodes that had a text | holds |
| `describe` should give hooks | It does: text, sources, coverage, links, terms, passages, entities by type with names (`nodes.py` `forms`); it writes the text first and waits up to `describe_seconds` (60) | N3.6 checks what survives the bound |
| N2.4 read `describe` on the fly | **No.** The stand ran no description service: a call took 9 s and wrote nothing | both arms are asked anew, with the service on |
| Models already follow a listed node | Counted for this revision in the lifelong records of A5H.3 and N2.4: a later scope, `parent` or `describe` names a node that an earlier `find_nodes` result gave in 5 to 8 of a model's 18 turns, and a document not held before is read after it in 4 to 7. The node is mostly the parent community beside a listed topic; the listed node itself in 1 to 3 turns | that way is old: S counts it for nothing. The parent community is what models follow, so N3.5 gives it a name and a state |
| Idle steps | Open model: 14 and 16 of 18 turns are sent back as unfinished (`look_on`); half of its model calls come after that and bring 41 to 52 % of the cited documents. Haiku: 7 of 18, 20 % of calls, 4 to 6 % of the documents | a stopping rule is chosen and checked on records |
| How a look ends | After `tools` the route `onto` goes to `model`, or to `findings` where `onward` set `last`: to `answer` for `budget`, to a new context for `handoff` (`loop.py`). `complete` and `remaining` run only on a reply without calls | the hook is in `tools`, takes the budget's path, and never replaces a `last` that `onward` set |
| Which window is read | Compose binds `window-200k` to a new corpus unless `IG_AGENT_PROFILE` says otherwise (`deploy/compose/models.yaml`); it opens a turn with 20 passages, `window-64k` with the map's card alone. Every lifelong pass, and N2.4's sweeps in the small window, are `window-64k`; A5H.1's passes and N2.4's sweeps in the large one are `window-200k` | S, P and every claim are of `window-64k`; the other profiles are not changed |
| `loop.py` under 1,000 lines | 976 | at most 8 new lines, all calls into `idle.py` |
| 95 tokens of room in `window-64k` | about 209 characters of tool text | beyond it `card_chars` gives the room |

These numbers were seen before the rules below were written; the report says so.

## Decisions

| # | Decision |
|---|---|
| D1 | Six tasks: #538, #539, and four new ones (audit, stopping, card and topic, `describe` and the reading). "Before" in the paid reading is the head after #539 |
| D2 | Paid cap **12 USD** (owner, 2026-12-31), two passes of each build from the start; own spend file; description spend counted apart inside the cap. One arm alone may pass the cap, by up to 2 USD: the arm that is asked, twice, of the one model that falls behind (the owner's third review) |
| D3 | No new vector, table or background recount; contracts change by added fields only; the system text unchanged; a tool's description changes only where the tool does |
| D4 | #539 is fixed in the grammar (`ig_common.scope`), so navigation and the agent's tools read alike |
| D5 | Sets: `dev-cases-2` for every check before P; `test-cases-2`, read once for this task, for P, and its recorded passes choose and check nothing. The lifelong corpus has one set of 18 questions: nothing is fitted to them, no recorded turn chooses which of them S asks, and the report says that its checks had seen them |
| D6 | "Behind" means a loss with p < 0.05 by the exact paired test over the means of two passes, or the share of marks inside the subject down by more than 0.05. Seconds are printed and decide nothing |
| D7 | #538, #539 and the audit go to the owner for merging when ready. The stopping, the card and `describe` are opened as PRs and go for merging after the reading, by its table. Both sit behind profile keys: `context.idle` (k; 0 is off) and `context.cards` (off: the tools' results and descriptions are today's). The keys are set in `window-64k` alone, the window that was read; `window-200k` and `window-32k` keep today's requests to the byte until they are read. Nothing is dropped for being neutral; what lost stays open for the owner, with the report |

## Tasks

Branches `n3/n3.<k>-<slug>`. #538 and #539 branch
from `develop`; N3.3 to N3.6 chain on each other, each PR based on `develop`.

### N3.0 Set-up
Plan to `docs/plans/graph-exploration.md` (it names passes, never folders); GitHub milestone, epic and four task
issues (Ukrainian), #538 and #539 taken into the milestone with a comment; roadmap rows, `AGENTS.md`.
`tools/agent/design.json`: `spend.package` `N3`, `spend.cap` 12, a spend file of its own.

### N3.1 A refused embedding request is halved (#538)
`services/ingestion/src/ig_ingestion/worker.py`: the embedding step calls `gateway.vectors_or_none`
(`libs/ig_common/src/ig_common/gateway.py`) in place of `gateway.vectors`. A chunk refused by itself fails the job
as today, not retryable, and the error names the chunk; no chunk without a vector is stored. A provider that refuses
everything stops after the helper's two requests. Tests for the issue's three cases; mutants; 02 SSD §8.

### N3.2 A scope clause with several keys (#539)
`libs/ig_common/src/ig_common/scope.py`: inside `all`, a clause that holds more than one of `FORMS` is read as one
clause for each. A companion key goes with its own form alone: `link` with `mentions`; `within` with the one of
`mentions` and `text` that is there. Refused as today: `within` beside both of them, a companion without its form,
anything inside `any` and `not`, more than 8 clauses after the split. No tool schema, description or system text
changes. Tests: equal statements and chunks for the split and the written-out form; `in`, `text`, `dated`, `kind`
never receive `link`; each refusal; mutants. Off the repository: the 19 recorded calls of the N1.5 turn replayed on
the stand (counts only). `docs/agent/01-toolset-ssd.md`, `navigation.openapi.yaml` (one sentence), 07 SSD.

### N3.3 The audit of recorded turns (0 USD)
New `services/agent/src/ig_agent/idle.py`, one pure predicate over a step's calls and what the context held before
it, in the shape that the transcript keeps and a record stores. **A step is empty when every call of it is one of:
refused (a repeated call is refused as `repeated`); a `search` whose every passage the context was listed before; a
`read` that gives no passage whose text it had not.** A call of another tool that answers (`facet`, `map`,
`describe`, `find_nodes`, `find_entities`, `neighbors`) never makes a step empty; a step of `notes` alone is passed
over; a hand-off begins the count anew; the opening's own search, which the model never sees, is not held. Nothing in
it looks at the answer. The loop does not call it yet.

New `tools/agent/steps.py` (no model, counts only; reads run folders given as arguments, as `agent_gate.py` does).

| Records | Passes | Read by |
|---|---|---|
| `window-64k`: lifelong of A5H.3 | a pass of each model | A to E; **D is chosen on these** |
| `window-64k`: lifelong of N1.5 and N2.4; the `dev-cases-2` sweeps of N2.4 | on lifelong two passes of each model; of the sweeps a pass before and one after of each model, and both once more of Haiku | A to E; **D is checked on these** |
| `window-200k`: A5H.1's three passes over the first cases; N2.4's `dev-cases-2` sweeps | three passes of each model; a pass of each model | A to E, printed beside; they choose and check nothing |
| passes over `test-cases-2` | A5H.1's and N1.5's, of each model | A to C alone |

| Table | Gives |
|---|---|
| A, calls by role | a turn's model calls, tokens and USD by what they were: steps with tools, replies cut and asked again, the check of a draft, steps after a send-back, the second writing, findings at a hand-off, repair |
| B, the way into a node | of the nodes that `find_nodes` listed: undescribed (exact, from the stand's `description_api.summaries_v1`), described by a call, entered by a scope, dropped; calls from `find_nodes` to the first passage read inside a node |
| C, empty steps | by the predicate, by class and family. Beside it, as a diagnostic that decides nothing: passages read and never cited |
| D, what stopping would cost | the rule as the loop will run it, replayed on records: after a tool step that the record ends with no hand-off or budget mark, when k steps running were empty (k 2, 3, 4), the look ends as a spent budget ends it. Saved: the model's calls that the recorded turn made after that step, less those that such an ending makes. Lost: the cited subject documents and the stated planted items first given after it. By model and by the kind of corpus (as built: the plan had it by family, which in `window-64k` is the same) |
| E, noise | between two passes of one build in `window-64k` (N2.4's two of Haiku on the sweeps): the spread a question of model calls, tokens and recall. No build asked the lifelong questions twice: P's own two passes of "before" give that spread |

Rule, written before these tables: a k is taken if, on the records it is checked on, it saves at least 10 % of a
model's calls on the lifelong corpus and loses at most 2 % of the cited subject documents on each model, and on the
sweeps no more than 0.01 of recall. The smallest such k is taken. The turns of one fact have no record in this
window: their no-harm is H's, in P. None: no stopping is built, and N3.4's issue is closed with this reading.

### N3.4 The stopping rule (only if N3.3 took a k)
`loop.tools`, after the step's results and its `onward`: `idle.py` counts the empty steps running from what the
context held, and at k, **only where `onward` left `last` empty**, it sets `last` to `budget` with a `budget` mark
that names `idle`. The route `onto` then goes to `findings` and `answer` as it does for a spent budget, and the
model is not asked for another step; a hand-off or a spent budget of the same step stands as it is. Profile key
`context.idle` (k; 0 is off) in `profile.py`. At most 8 new lines in `loop.py`, each a call into `idle.py`; if the
file would pass 1,000, `complete`, `remaining` and `lacking` move to a module of their own first, in a commit that
changes nothing else. `complete` and `remaining` are not touched. `steps.py` then replays table D through
`idle.py`'s own counter and must give N3.3's numbers. #539's loop half (one line of the loop's own after the same
refusal twice running) only if table C shows such runs. Tests, mutants; `agent.openapi.yaml` (the mark's value),
13 SSD, `docs/agent/04`.

### N3.5 The node card in `find_nodes`, and the topic of a passage
Navigation: the card's columns of `served.MAP` (lead, state, entities with names, documents) become one fragment
that `MAP` and `nodes.lookup` share. `nodes.search` ranks the 50-passage pool first and reads the card **for the
page's nodes alone** (`found[:limit]`, as today), from `description_api.passports_v1` and `summaries_v1` and from
documents by a chunk's key: no aggregate over a node's chunks. Items gain the card and `passages`, the node's best
two chunks of the pool with their document; and a topic's parent community comes with its title or leading terms and
its state in place of the bare reference, read for the page's parents alone. No model call.

Agent, under the profile key `context.cards` (`profile.py`; off, a tool's result and its description are today's):
`nodes.find_nodes` shows the items through the map's `FORMS`, the fullest that the bound holds, saying what is left
out.

The topic of a passage, built **only if C3 holds**, under the same key: navigation's `POST /search`,
`/search:batch` and `chunks:read` give each passage's topics (heaviest first, at most 3,
`graph_api.chunk_concepts_v1`, one statement for the page's chunks). The agent's `search` and `read` show `in`, the
heaviest topic, with each result and each extract, and once a result `topics`: of the three topics that hold the
most of what is shown, the reference, title or terms, state, and the parent community by its title or terms. Where
the key is on, the passages that open a turn carry it as well.

`navigation.openapi.yaml` (added fields), 07 §7.9 and its search section, `01-toolset-ssd.md`. The tools'
descriptions gain words for the new fields alone, sent only where the key is on (`catalogue.offered` takes the
profile). With `state`, the description of `find_nodes` gains one sentence of fact, whatever D2 gives: a node whose
state is `absent` has only its raw terms, and `describe` writes its text and gives its entities, passages and
links. No word says when to call it or for which kind of question. The added text is counted first: what passes the
room of `window-64k` comes off `card_chars`; `ig_agent.loop.fixed` and the sizes in 13 SSD and `docs/agent/04` §3.2
are recomputed.

Rules, no model, through the running stand on `lifelong` and `dev-cases-2`:
- **C1 size:** for 9 of 10 recorded `find_nodes` queries the result of 10 nodes keeps at least 8 with state, lead
  and names inside `window-64k`'s 8,000 characters; else the lead is cut shorter before a model reads it.
- **C2 time:** `POST /nodes:search` and `POST /search`, against develop's in the same hour on mains power: alone the
  median is no more than 0.1 s and 0.05 s above; with four at once the 95th percentile is no more than a tenth above.
- **C3 the topic of a passage** (by the bench, before anything is built), read on what a turn is shown: the agent's
  own `search`, `bridge`, 10 passages. On the 16 nameless sweeps of `dev-cases-2` the three topics that hold the most
  of those 10 hold at least half of what the first three topics of `find_nodes` hold of the subject's planted
  sentences; on lifelong no less than those less 0.10 of the rubric's chunks; and for 9 of 10 recorded searches the
  result grows by a tenth at the most and loses no passage to the bound. `hybrid` is printed beside and decides
  nothing. If only the size fails, `topics` shrinks to reference and community. If the first fails: nothing is built.

Tests and mutants: card fields, forms by bound, the card read for the page alone, a passage once a node, the order
and limit of topics, a chunk in no topic, the opening's passages carrying `in`; and with the key off, each tool's
result and the tools sent equal to today's.

### N3.6 `describe` on the fly, and the paid reading
Stand: the description service added to the stand, a `summary` profile bound to the corpora through the coordinator
(the whole profile map kept), written by the Haiku route for both agents.

- **D0 state, and the saved cache:** nodes with a fresh description by level and corpus; then the stand's
  `description.summaries` rows of each corpus are saved as they are after loading. a script off the repository
  restores exactly those rows with the service idle: after D1 and D2, before S, and before every run of an arm in P.
- **D1 time:** a cold node through the agent's `describe`, one and three at once: 95 in 100 within 20 s; else the
  reading counts the waits.
- **D2 the vocabulary bench** (no agent model, `dev-cases-2` and lifelong): for the 16 nameless sweeps and the 18
  lifelong questions, the first three nodes of `find_nodes` at levels 0 and 1, their descriptions written once, and
  searches formed without a model from each: its leading entity names as one `OR` query, its terms, its first
  paragraph; 20 passages each in `bridge`. Holds if with the question's own first 20 they hold at least 0.05 more of
  the 220 planted sentences that share no word with the question than as many passages of the plain ranking, and on
  lifelong no less of the rubric's documents than plain less 0.02. Printed beside: by level, by form, and whether a
  description's sources hold a document of the subject at all.
- **F format:** for 9 of 10 nodes that recorded turns were given, `describe` keeps entity names and passages inside
  8,000 characters; else, under `context.cards`, `forms()` cuts the text's tail before the names.

D2 decides one thing alone: whether, under the key, the description of `describe` gains the hint that a
description's names and terms are words to search by. If D2 fails, the hint is not written, and the report says
that on the made-up corpus a description does not lead to a narrow subject. N3.5's sentence of fact about an
undescribed node does not wait for D2, and S runs either way.

**The paid reading.** `claude-haiku-5-5` and `google/gemma-4-26b-a4b-it`, `window-64k` alone, the description
service on in every arm. "Before" is N3.2's head. An arm is this task's head with the profile's two keys as the
table says. One model, one arm, one pass at a time, **the cache restored before each**; the order is before, now in
the first pass and now, before in the second.

New reader `tools/agent/arms.py` (no model): takes the folders of each arm's passes; gives a question the mean of
its two passes; prints S by each way, Q, E and H, the map calls, the seconds, and the rows of the tables below that
apply. It uses `agent_gate.scored` and `recall`, `labelled.scored` and `score.gained`; tests on made-up records.
`paired.py` (N1.5's five rules, one run of each build) and `passes.py` (the follow-up's gate over the cases alone,
by majority and median) stay as they are.

**S, screening, about 0.8 USD.** `context.cards` on, `context.idle` 0: 6 of the 18 lifelong questions and 6 of the
16 nameless sweeps of `dev-cases-2`, in each set the six whose identifier has the least SHA-256, so that no recorded
turn chooses them. A turn counts if the model takes a way that the old listing could not give and by it reads a
passage the context had not held: of a document it had not, on the lifelong questions; a planted sentence of the
subject, on the sweeps. "By it": the passage is one that the card or the description named, or is read under a
scope that names the way's node or entity. The ways, read from the records' references:

| Way | Counted when the model |
|---|---|
| a cold node | calls `describe` on a node that the saved cache has no text of |
| a card's entity | names in `mentions`, `neighbors` or `find_entities` an entity that a card was the first to name |
| a card's passage | reads a passage or a document that a card's `passages` was the first to name |
| a linked node | describes, or names in a scope, a node that only a description's `links` named |

A node that a `find_nodes` result gave, the listed one or the parent community beside it, named in a scope or
described where it had a text, is the way that recorded turns already take: it is printed as a row of its own and
counted for nothing.

S **holds** on a model if the counted turns are at least 3 of its 6 lifelong turns or at least 3 of its 6 sweeps,
and more than the same count, by the same rules, in N2.4's recorded turns of the same questions in this window. It
holds **in part** if a model has at least one counted turn; else it shows **nothing**. Each way is printed apart,
by model and set, beside its count in N2.4's records.

**P, paired, about 9.5 USD with the descriptions each run writes anew.** The 18 lifelong questions and the 16
nameless sweeps of `test-cases-2`, two passes of each build; its 16 questions of one fact (10 focused, 6
follow-ups), one pass.

- **Q quality:** on a model, the cited documents of the subject (lifelong) or the recall of the sweeps is ahead
  with p < 0.05 by the exact paired test over the means of two passes, and the other model is not behind (D6).
- **E economy:** on a model the median of model calls a lifelong turn falls by at least 15 %, the turn's own tokens
  are not above before, and neither model is behind (D6).
- **H harmless:** on the questions of one fact recall falls by no more than 0.03 and the model calls rise by no
  more than 1.1 times. The calls of `find_nodes`, `describe` and `map` a turn are printed and decide nothing.

What P asks as "now":

| S | A k was taken | P's "now" |
|---|---|---|
| holds on a model, or in part | yes | `context.cards` on, `context.idle` k |
| holds on a model, or in part | no | `context.cards` on; there is no stopping, and E is printed and decides nothing |
| shows nothing on both | yes | `context.cards` off, `context.idle` k: the stopping alone |
| shows nothing on both | no | P is not asked; the milestone ends with its readings |

Where S held only in part, Q is printed and claims nothing. What goes to the owner for merging, read from P:

| What | Goes for merging when | In the profiles |
|---|---|---|
| the card, the topic, the hint (N3.5, N3.6) | they were in "now", their own rules held (C1 and C2; C3 for the topic; D2 for the hint), H holds and neither model is behind. Q is not needed: what costs no model call and loses nothing goes in as neutral, and the report says which it was. Not asked in P, or lost: the PRs stay open, and the owner decides with the report | `context.cards` on in `window-64k` alone; off in `window-200k` and `window-32k`, whose requests a test holds to today's |
| the stopping's code (N3.4) | always; a test holds that at 0 a turn's requests are today's | `context.idle` 0 in every profile |
| `context.idle` k | P shows the saving: on a model the median of model calls of a lifelong turn falls by at least 10 % and by more than the two passes of "before" differ, the `idle` mark ended at least a fifth of that model's lifelong turns over the two passes, H holds and neither model is behind. Else the key stays 0 | k in `window-64k` alone |

Q and E stay the milestone's two measures of success, and are reported whatever goes in. Every claim is of
`window-64k` on these two models; the report names a reading in `window-200k` as the step that would let its keys
be set.

If one model is behind or fails H where "now" held both the exploring and the stopping: one more arm, `context.cards`
on and `context.idle` 0, is asked **of that model alone**, on the lifelong questions and the family that failed, in
as many passes as P asked them. Not behind there by D6 and H holding: the card, the topic and the hint go for
merging, and the key of the stopping stays 0. Otherwise they stay open for the owner. If both models are behind or
fail H, no arm is asked: nothing is switched on, and the owner decides with the report. Where "now" was the stopping
alone, its key stays 0 and no arm is added. The arm is paid from what the cap leaves and, where that is short, from
D2's allowance of up to 2 USD, written in the spend file as a line of its own.

If, by S's measured USD a turn, P would pass the cap, the second pass of both the lifelong questions and the sweeps
is left out; Q, E and "behind" are then of one pass each, and the report says so. Printed and deciding nothing: on
S's six lifelong questions, which P asks too, the model calls of "before", of exploring alone (S) and of "now".
Twenty answers of each model are read by eye. Report `docs/reports/graph-exploration.md`, roadmaps, `evals/README.md`.

## Spend

By N2.4's recorded USD a turn in `window-64k`: lifelong 0.042 (open model) and 0.026 (Haiku), sweeps 0.025 and 0.011.

| Item | USD |
|---|---|
| N3.0 to N3.5 | 0 |
| descriptions for the bench D2 (Haiku), about 200 | about 0.6 |
| screening S, with its descriptions | about 0.8 |
| paired P: 144 lifelong turns (4.8), 128 sweeps (2.3), 64 of one fact (about 1), and the descriptions each run writes anew | about 9.5 |
| **expected, and the cap** | **about 11 of 12** |
| the extra arm, two passes, asked of one model alone and only if it is behind or fails H | about 1.3 (Haiku) to 2.5 (open model): what the cap leaves, then D2's allowance |

## Verification

- `uv run python scripts/check.py` green on every head (pytest in one process); mutants named in each PR; a
  docs-only head runs `check.py contracts`; diff and PR text scanned for machine paths and corpus text.
- `steps.py` reproduces, before a new table is believed, numbers that N2.4's report has (calls a turn, `find_nodes`
  turns, the tools' share of a turn). After N3.4 it gives table D again through the loop's own counter.
- `loop.py` stays under 1,000 lines; tests hold that a look of k empty steps ends, that one with a `facet` or a
  `describe` among them does not, that a step which is due a hand-off still hands off, and that with
  `context.idle` 0 a turn's requests are today's.
- With `context.cards` off, the tools sent and each tool's result equal today's; `window-200k` and `window-32k` at
  the last head give the first request of three questions equal to "before" to the byte.
- Every number that decides a rule is read through the running stand and the agent's own tools; time on mains power.
- The cache: after each restore the count of fresh descriptions by level equals D0's.
- N3.2: recorded calls replayed. N3.5: `MAP`'s rows unchanged (its tests); sizes and times before and after.
- N3.6: in `window-64k` the system text and the untouched tools equal "before" to the byte; `arms.py` prints S and P
  from the runs' records, and S's N2.4 column from the recorded turns; spend file under the cap.

## Risks

| Risk | Held by |
|---|---|
| A description is written from a topic's leading documents; a subject that is 9 % of a topic may not be in it | D2 prints the cover; the report says for which corpus a gain holds |
| The topic of a passage repeats N2.3's rejected note | it is a field and a legend, not a call to act; C3 decides before it is built |
| Stopping hurts the open model, half of whose cited documents come after a send-back | the predicate counts only steps that gave nothing new; D's loss on records it was not chosen on; the key stays 0 unless P shows the saving with neither model behind |
| The default window is not read | both keys are set in `window-64k` alone; a test holds the other profiles' requests to the byte; the report names the reading that is owed |
| S's four ways are rare, and S shows nothing | then P reads the stopping alone, and the card stays open for the owner: the screening did its work |
| Restoring the cache makes every run write its descriptions again | counted apart; in the spend above |
| One writer's descriptions (Haiku) help Haiku's agent more | said in the report; both agents read the same texts |
| Passes differ by 0.12 to 0.14 a question | two passes from the start, of the extra arm too |

## Left out

A reading in `window-200k` or `window-32k`, and so their keys; `context.places`; the sentence-window store; an
index of the vectors (#542); pre-warming every node; another chat or embedding model; the page; switching `rewrite`
or `look_on` off as a whole (roadmap A6).
