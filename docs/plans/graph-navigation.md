# N4: the agent explores the graph by itself (cards, map, coverage, fewer closing steps)

**Status: done, 2027-01-02** ([report](../reports/graph-navigation.md)). Milestone `N4 Autonomous graph navigation`, epic #556, six tasks, N4.1 to N4.6, one
pull request each. Approved by the owner on 2027-01-01 after four reviews. N3 is merged
([plan](graph-exploration.md), [report](../reports/graph-exploration.md)), and this milestone starts from it.

## Context

N2 and N3 gave the agent a locator of nodes, a batch search, traces and two readers of recorded turns. N3.5 built a
card for a listed node and topics in every `search` and `read`; N3.6 read them in `window-64k`. Neither model was ahead
or behind. The no-harm rule failed on Haiku: its 16 one-fact questions kept recall and took 1.116 times the calls
where the rule allows 1.1, all of it in two follow-ups. The owner kept that work on its branch (#554), and
`window-200k`, the window that Compose binds by default, was never given it.

Recorded turns show why the model does little with the graph: a long list of nodes loses its details, a neighbour is a
bare label and a weight, nothing tells the model which parts of the map its own searches touched and left unread, and
the last third of a turn goes into writing and checking the answer.

The milestone makes the moves L2 ↔ L1 ↔ L0 ↔ passage informative without relying on extracted entities, tells the
model what it has not opened, removes closing calls that change nothing, and measures this on research questions over
the `lifelong` corpus with both models. No new tool, no default-off key, no vector index, no new corpus.

## Starting point

- `develop` is `00f89b18`: #551, #552, #553 and #555 of N3 are merged, #554 (the card and the topic of N3.5) is closed
  unmerged, and its branch `n3/n3.5-node-card` stays at `56b85e85`. N4.2 takes code from it by hand.
- N4.1's branch starts from `develop`, and each next one from the one before it. Every pull request is based on
  `develop` and names the open ones that it stands on. After a merge the chain is rebased and the gate run again.
- The services of `develop` equal N3.6's "before" build byte for byte (`services/`, `libs/`, `deploy/`), so N3.6's
  recorded passes are "before" for the regression sets.
- `loop.py` is 976 lines of 1,000.

## Where a draft comes from

A stored turn holds no draft: the contract makes it a live `delta`, and the turn's row keeps a mark `reason: draft`
and nothing of the text. Every replay below that needs a draft took it from the agent's log of exchanges
(`IG_AGENT_DEBUG`), which by the service's own rule is written for synthetic corpora only, since a corpus's text is in
it.

| Replay | Draft source | Standing |
|---|---|---|
| The skip of the second writing, 248 turns | the log: made-up corpora, every request and reply | exact |
| Coverage on sweeps and one-fact turns | the log | exact |
| The 32 sweeps of N2.4 in `window-200k` | the log (all 32 turns have theirs) | exact |
| Coverage on the 36 `lifelong` turns | none. Stand-in: what the final answer cites, of what the turn had been given by its first draft | approximate; decides nothing |
| How often `lifelong` turns would skip | none | unknown |

From N4.1 on the stored turn is enough: the mark of a draft keeps the references that the draft cites and how many of
its marks fail, and no text. (A draft is never a reply that was cut: the loop takes none for an answer.) N4.1's "before" passes over `lifelong` (32 scenario turns, 8 more over the entity-free copy)
then give exact drafts on the real corpus before N4.4 and N4.5 are built. A count that a replay fixes (the share in
N4.4, what "read" is in N4.5) is fixed on exact drafts only.

## What I measured for this plan (no chat model; the stand read only)

| Question | Result | Consequence |
|---|---|---|
| What does the map that opens every turn show in `window-64k`? | All 25 domains as bare lines, 2,360 of 11,400 characters; 217 borders fill the rest. The 10 strongest borders hold a third of the borders' weight and take 610 characters. Beside them 17 domains fit as cards and 8 as lines; at 8,000 characters 9; in `window-200k` all 25 | Cards before borders, as many as fit (N4.3) |
| Does a level of the map need pages? | A community has 1 to 49 topics, a domain 1 to 7 communities. At 8,000 characters each of the 62 communities shows at least 8 topics as cards; today 27 fall to lines | No `cursor` |
| Do words from titles, descriptions and terms improve `find_nodes`? | **No**, in four forms: the share of a question's words at three weights; rare words weighing more with a title above a text; two places kept for the best matches that hold no passage; words only between nodes with equally many passages. The subject's share in the first nodes falls or stays on both corpora | Nothing is built. 1,218 of 1,222 topics have no description to match |
| What does a limit of 3 topics a community do? | `lifelong`: 3.8 → 4.8 communities among the first 8 topics, the subject's share 0.49 → 0.47. `dev-cases-2`: no change | Taken, in the agent |
| When can the second writing be skipped? (exact drafts) | Any valid draft: the open model loses 0.012 of recall on sweeps, 0.028 on profiles. Draft cites at least half of the documents the turn read, in a turn without a hand-off: skipped in 63 of 128 turns of the open model and 72 of 120 of Haiku, recall +0.001 and +0.002 | The strict rule, never after a hand-off |
| How often is the second writing cut and asked again? | In 35 of 54 `lifelong` turns of the open model and 34 of 54 of Haiku (from the turns' marks, which need no draft) | A probe decides whether to ask without reasoning from the start (N4.5) |
| Which unopened communities are worth telling? (exact drafts, made-up corpora) | A community with at least 4 listed passages, at least 15 % of what the turn was listed, none read. Joined to a send-back already due: told on 3 of 32 one-fact turns of each model, with no new send-back. Sending a draft back for it alone would add nothing on the open model and 27 send-backs on Haiku's 64 sweeps, where 10 of 75 told communities hold the subject | Only the joining half is built (N4.4), and with a fifth for the 15 %: the replay that fixed the share is in that task |

Facts that differ from the owner's brief:

- The stand serves 25 domains and 62 communities, not 20 and 63. Of 1,222 topics 4 have a description, so a topic's
  card is mostly its terms, passages and parent.
- Only `window-200k` opens a turn with 20 raw passages. N3's readings were of `window-64k`.
- M.1's ranking signal from titles, descriptions and terms is not built: measured, it does not help. The roadmap records
  it as deferred until a level has descriptions or a hierarchy outgrows the map.
- M.3's "unopened branches in the check of completeness" is built as lines that join the check's send-back, not as a
  reason of its own: see "Left out" for its numbers.

## Decisions

| # | Decision |
|---|---|
| D1 | The scenarios and the telemetry come first (M.4 before M.1). The questions are fixed and their "before" is read before any change exists |
| D2 | Cap **10 USD**, about 8.4 expected; own spend file; models `google/gemma-4-26b-a4b-it` and `claude-haiku-5-5` only |
| D3 | Changes are normal behaviour in every profile that has the tool, with no new profile key. Nothing of N4.2 to N4.5 reaches a deployment before N4.6 (D6), and the default window is inside the reject set (D5) |
| D4 | From #554 come `served.CARD`, `nodes.lookup`, `ABOVE`, `LYING`, the two passages, `parent` and the fix of `held.repeated`. Not carried: `served.TOPICS`, `in` and `topics` in `search` and `read` (the part that added 7 to 8 % of tokens to every turn), `context.cards`. The card differs from N3.5's in one more way: only the leading nodes get it whole. It returns under the rule that stopped it |
| D5 | **Two kinds of reading.** The *reject set* can stop a merge, by N3's rules and numbers (`design.json`): the 18 `lifelong` questions and the 16 sweeps and 16 one-fact questions of `test-cases-2` in `window-64k`, and the same 16 one-fact questions in `window-200k`, both models. Everything else (scenarios, the entity-free arm, telemetry, the other `window-200k` turns) is a *signal*: reported, and no single number of it rejects anything |
| D6 | N4.1 goes for merging when ready. N4.2 to N4.5 open as PRs when ready and wait for N4.6; what then goes for merging is in N4.6 |
| D7 | The system text stays version 3. Only tool descriptions and the loop's own lines change, in words about any corpus, with none about a kind of question |

## Tasks

Branches `n4/n4.<k>-<slug>`, a chain N4.1 → N4.2 → N4.3 → N4.4 → N4.5 → N4.6.

### N4.0 Set-up (no issue)
Plan to `docs/plans/graph-navigation.md`; GitHub milestone, epic and six issues, N4.1 to N4.6 (Ukrainian); roadmap
rows; `design.json`: `spend.package` `N4`, `spend.cap` 10. On the stand: recreate the proxy whose mounted folder is
gone.

### N4.1 Research scenarios, tool telemetry, a replayable draft (M.4 and validation §4)
**Suite** `evals/suites/lifelong-research/questions.json`: ids, kind, language, rubric codes and the text's hash, as
`lifelong-places` has; the texts stay in the ignored set. Eight questions, half in each language:

- **4 overviews**: what the large parts of the collection, or of one area of it, are and what the documents of each
  say. The truth is resolved from the served map when a run begins: the parts that hold at least 5 % of the passages.
  A part counts only where the answer cites a passage or a document that lies in it: a passage by the community and
  domain of its heaviest topic, a document where most of its passages lie. A part named by a node's reference alone is
  printed apart and counts for nothing, since the opening map names every domain.
- **4 multi-branch**: one question over 3 or 4 rubrics whose documents lie in at least 3 different communities,
  checked without a model before the question is accepted.

**Entity-free arm**: 4 of the eight, chosen by hash, asked over the same corpus without its entity layer. Steps:

1. The stand's database is copied on its own server by dump and restore. In the copy the corpus's entities, mentions,
   links and co-mentions are deleted, its passports' entity profiles emptied, and its extractor's profile unbound,
   since the list of entity types is read from that profile and not from the entities.
2. Navigation and description are started against the copy by an override file of the stand, outside the repository.
   The agent stays where it is: of the database it reads the profiles' bindings alone.
3. Checked before a pass: the map lists the same nodes, sizes, titles, descriptions and borders as the stand's;
   the entity types are none, no card has a name or an entity count, `find_entities` finds nothing, `facet` by entity
   is empty, no search result has `via`.
4. After the arm's passes both services are started again without the override. Before any other pass a check holds
   that the entity types are listed and `find_entities` finds again. Each run's folder says which database it read.

So the map's nodes stay and its entity fields go; the system text and the nine tools are the same in both arms.
Descriptions written earlier still name entities in their prose, which the report says. If the copy cannot be served,
the arm is a profile without `find_entities`, named "find_entities off": the system text then loses its paragraph on
the ways in, which is given only with that tool, and `bridge`, `mentions` and `facet` by entity still reach entities;
the report says both and counts those calls.

`labelled.py` learns the second suite. Beside its documents, rubrics and marks it prints the relevant communities that
an answer confirms with a source, and the moves between levels (up, down, sideways, into passages).

**Telemetry**, new `tools/agent/telemetry.py`, printed by both `steps.py` and `arms.py`, by model and by family
(research, multi-branch, one fact, others):

| Measure | Counted as |
|---|---|
| Turn Reach | share of turns in which the model calls the tool, and its mean calls a turn |
| Discovery Yield | for the map's tools, `facet` and `find_entities`: share of calls whose reference a later call uses to get the text of a new passage. For these, `search` and `read`: share of calls that first gave a passage cited in the answer or a note |
| Source Attribution | of the cited documents, the share whose text was first reached by the loop's opening, by a plain search, by the graph (a node's reference, a scope with one, or a passage that a node had named first), by an entity |
| Operating Hygiene | shares of calls refused and repeated; from N4.2 on, whose results count their cards, of those shown with fewer than 8 full ones |

It reuses `arms.named`, `arms.fresh`, `arms.gave`, `steps.cited` and `agent_gate.tools`, and must first reproduce N3's
published counts from the same records.

**A replayable draft**: the mark that a draft leaves (`again`, `reason: draft`) gains the references that the draft
cites and how many of its marks fail. No text. A test holds that every request to the model is byte-equal with and without
it, so the build stays "before".

Read in N4.1, as "before": the eight scenarios, two passes a model; the entity-free arm, one pass.

### N4.2 `find_nodes` v2 (M.1)
- **Navigation** (`served.py`, `nodes.py`, `facet.py`, `scoped.py`, `api.py`): the card's fields, two passages of the
  pool and the named `parent`, read for the page's nodes alone. The ranking of `POST /nodes:search` does not change.
- **Agent** (`nodes.py`, `results.py`): one helper `progressive(cards, lines, room)`: as many leading nodes as fit in
  `room` come as full cards (title, terms, state, lead of 160 characters, names by type, two passages, parent), every
  other node as a line (reference, title, size, score, community). Where fewer than 8 cards would fit, the passages'
  document titles go first. A card is never thinned for the sake of the tail. `counts` gains `cards`.
- **Soft limit, in the agent**: the tool asks navigation for 8 nodes more than `limit` (within the operation's bound),
  puts at most 3 topics of one community among the first 8 and the surplus after them, and shows `limit`. None under a
  `parent` that is a community.
- **Descriptions of the tools**: `find_nodes` (and `neighbors` in N4.3) say that a card's passages are two samples to
  enter by, not all that the node holds. `describe` says what it returns: a node's description, written first where it
  has none, with its sources, links, terms, passages and names by type; a community's parts are listed by `map` with
  `parent`. Counted against `window-64k`'s 95 spare tokens.

Checks without a model: on the recorded queries at `limit` 10, 15, 20 and 25 and 8,000 characters, 9 of 10 keep at
least 8 full cards, else the lead is cut shorter; communities among the first 8; the subject's share; the time of
`nodes:search` against today's, alone and four at once.

### N4.3 `neighbors` with context and a progressive `map` (M.2)
- **Navigation**: `GET /nodes/{ref}/neighbors` answers with its own type, whose nodes are a `Node` and a `card` (the
  same fragment, with the parent and the two representative passages of the passport, each with its document; null for
  entities and chunks). `GET /subgraph` keeps `Graph` of `Node`, and a test holds that its nodes have no `card`.
  `navigation.openapi.yaml` gets the new type.
- **Agent**: `neighbors` lists the closest as cards without entity names, by `progressive`. So a topic leads to a
  readable passage without `describe` or an entity.
- `map`: the room of the 10 strongest borders is set aside first; `progressive` fills the rest with the largest nodes as
  cards and the others as lines; then more borders go into what is left. This also changes the map that opens each
  turn, within today's `card_chars`.

Checks: the forms over all 25 domains and 62 communities at 11,400, 8,000, 6,000 and 4,000 characters; the time of
both operations within today's limits; the page's tests, since it reads `/neighbors` too.

### N4.4 Graph coverage (M.3, parts 1 and 2)
New `services/agent/src/ig_agent/coverage.py`, beside `unread.py`. It asks navigation, through the existing `facet` by
community, where the passages that the turn was listed and those that it read lie: disjoint batches of 200
references, the counts summed. No model call. It runs only in a profile that has `look_on` and the map's tools;
`window-32k` has none of those tools, and a test holds that its requests stay byte-equal.

- **State**: for each community the passages listed and read, and whether a tool named it. It is kept in the turn's
  `again` or `handoff` mark and **with the answered turn** (added fields in `agent.openapi.yaml`), so every answer has
  it as data, whether its second writing was skipped or not. The page's drawing of it is not in this milestone.
- **An unopened community**: at least 4 listed passages, at least a fifth of what the turn was listed, none read. Up to
  3 are told, by title, count and a ready scope, once a turn.
- **The share, and what it is a share of**, are fixed by a replay on exact drafts before the rule is built, because several
  searches inside one community swell the total and can hide a branch that an early wide search found: (a) every
  passage the turn was listed; (b) those listed by searches that had no scope; (c) those listed outside the communities
  in which the turn read something. The one taken reaches the most drafts that cite at most two communities while no
  more than 1 in 10 one-fact turns is told on either model and the share of told communities that hold the subject
  does not fall; if none beats (a), (a) stays. The PR prints all three, on the made-up turns and on N4.1's `lifelong`
  turns. *Fixed by it*: (a), and a fifth. At the 15 % that this plan began with, 4 of 32 one-fact turns of Haiku are told
  by each count; at a fifth, 3 by (a) and 4 by the other two.
- **When**: the lines join what a draft is sent back with for any other reason, where the communities that the draft
  cites and the unopened ones are 3 or more together. They never send a draft back by themselves. A context after a
  hand-off is told the same.
- **In the second writing**: that request, and the answer written at the budget's end, see passages only, and no
  passage says where it lies. On a turn in which the communities read and the unopened ones are three or more together
  (at two, as this plan had it, 26 and 21 of 32 one-fact turns would be given it), they get the
  state as a short block after the passages: the communities read, each by title with the number of its passages read
  (the six largest, then "and n more"), and the unopened ones. At most 600 characters, counted where the request
  is built; built in `coverage.py`, passed to `apart` as one more string. It names places, not sources, and asks for
  nothing. A test holds that a community named in an answer is neither taken for a citation nor breaks the check of
  the marks. An answer whose second writing is skipped (N4.5) does not get the block; it has the state as data.
- **Opening of `window-200k`**: the passages come with one line on which communities they lie in, and the loop's line
  after them names `find_nodes` and `map` beside today's three ways.

What the joining does on recorded turns of the made-up corpora, as of each turn's first draft (exact drafts):

| | Open model | Haiku |
|---|---|---|
| One-fact turns told, of 32 | 3 | 3 |
| Drafts that cite at most 2 communities while another lies unread, on 64 sweeps | 7, of which 6 get the lines | 12, of which 5 |
| New send-backs | none | none |

The drafts that stay untold are those that the check finds complete. Reaching them means sending a draft back for
coverage alone, which is left out: see "Left out" for its numbers. Tests: a one-fact turn is told nothing; 450 listed
passages are counted whole.

### N4.5 Fewer closing steps (M.3, part 3)
- **The skip.** The draft is the answer, with no second writing, where all of these hold: it ended by itself; every
  mark holds by the ledger; it cites at least one document and at least half of the documents that the turn read; the
  turn had no hand-off. The condition lives in `ledger.py` and needs nothing of N4.4.
- **What "read" counts in `window-200k`.** The 20 passages that open a turn there come from about 15 documents, so a
  focused answer that rightly cites one or two would never skip. Two counts are replayed on the 32 sweeps of N2.4 in
  that window (exact drafts): (a) every document whose text the turn got; (b) the documents that the model's own calls
  brought, plus the opening's documents that the draft cites. Sweeps are where (b) can lose: a draft that cites 2 of
  12 relevant opening documents and read nothing more would end the turn. (b) is taken if recall on those sweeps does
  not fall; else (a) stays and the report says what the default window gives up.
- **A second writing without reasoning from the start** is built only if a probe holds. Today `final` asks with
  reasoning and, after a cut, once more without; two thirds of `lifelong` second writings are cut. What is not known
  is whether a writing that today finishes with reasoning is as good without. The probe: the recorded requests of
  second writings that ended by themselves (the log of the made-up corpora), up to 40 a model chosen by hash, are sent
  again without reasoning. It holds where, against the recorded answers, recall falls by no more than 0.03, no model
  is behind by the exact paired test, and the answers keep their drafts' sources as often. If it does not hold,
  `final` stays as it is.
- `catalogue.writes` learns the forms of a call written as text that it still took for an answer. *Built*: a call set as
  code on the last line after a stray word, an object inside a tag of a tool's name, and a line that begins with an
  object under a tool's name, the last two with an argument of that tool. Every answer stored in earlier runs is
  checked: none that is a real answer may be taken for a call.

If `loop.py` would pass 1,000 lines, `lacking`, `remaining` and `complete` first move to a module of their own, in a
commit that changes nothing else.

### N4.6 The reading and the report
"Now" is the head of N4.5; "before" is N4.1's head, whose requests equal today's; one profile a run; the saved
descriptions restored before every pass.

**The reject set**: N3's rules, with N3's numbers from `design.json`.

| Rule | Questions | Before | Now | Fails where, on either model |
|---|---|---|---|---|
| Q | 18 `lifelong`, `window-64k` | N3.6's two passes | one pass; a second where "behind" has p < 0.2 | behind by the exact paired test, p < 0.05, in the cited documents of the subject; or the share of marks inside the subject falls by more than 0.05 |
| Q | 16 sweeps, `window-64k` | N3.6's two passes | two passes | the same, in recall and in the share of cited passages that hold a planted sentence |
| H | 16 one-fact, `window-64k` | N3.6's pass and one more | two passes | recall falls by more than 0.03, or the model's calls rise by more than 1.1 times |
| H | the same 16, `window-200k` | one pass | one pass; a second of both where the calls stand between 1.0 and 1.2 times | the same |

H over two passes is N3's rule read with less chance: in N3.6 one pass decided it, and two turns moved it.

**Amended by the owner on 2027-01-02**, after the open model's first pass of "now" in `window-64k` was read and before
any other: one miss over two passes of the 16 questions, a loss of 0.031, is accepted. Two misses fail as before, and
the rule for the calls stays. Where the one pass of `window-200k` has a miss, both builds are asked a second time there
and the two passes are read the same way. `design.json` keeps 0.03, so `arms.py` prints such a loss as a failure, and
the report gives both.

`window-32k`, which this table leaves out, was read by rule H too, after a review of N4.5 asked for it: the 16 one-fact
questions, the open model, one pass of each build. That was written down before the pass; the report has its numbers.

**Signals**, which reject nothing by one number:

| Signal | What is looked at |
|---|---|
| Breadth | on the 8 scenarios, two passes before and now: relevant communities and rubrics confirmed by sources; cited documents of the subject. Over the entity-free copy: how many turns get from the map to cited passages, and what the entity layer adds on the same questions |
| Grounding | answers written with the coverage block that say which parts they cover and which they left, and that tie a general statement to a node and to a passage: counted, and twenty read by eye. Beside it, how many turns whose draft cites three or more communities skipped the second writing and so were written without the block |
| Default window | 4 scenarios in `window-200k`, one pass before and now |
| Cards | share of `find_nodes` calls with `limit` 15 or more that keep 8 full cards |
| Closing steps | the open model's median of answer, check, second writing, repeat and repair (today 7 on `lifelong`, 3 to 4 on one fact); tokens on one-fact questions; in `window-200k`, how many one-fact turns end on their draft |
| Coverage | of the send-backs that carried coverage lines, how many led to a cited passage in a told community |
| Drift | 4 `lifelong` questions of "before", asked again, against N3.6's records. Where they differ by more than two passes of one build did in N3.6, the report says that Q on `lifelong` is not a clean comparison, and a failure there is traced before it rejects |
| Telemetry | the four measures by family, before and now |

**What goes for merging.**

1. Every rule of the reject set holds on both models: N4.2 to N4.5 go for merging. A gain on the scenarios is the
   bundle's, and the report claims it for no single package.
2. A rule fails: at most two earlier heads are asked on the set that failed, N4.3's first (the navigation without the
   loop's changes). The packages up to the last head that holds go for merging where their own no-model checks held;
   the later ones stay open for the owner, with the numbers. N4.5 needs nothing of N4.4 and is rebased over it if
   N4.4 alone is held back.
3. H fails on N4.2's head itself: the card stays on its branch, as after N3.6, and N4 ends with N4.1 and its
   readings, unless the owner lifts H.
4. The cap is reached before a failed rule is traced: nothing of N4.2 to N4.5 goes for merging, and the report says
   what was not read.

Report `docs/reports/graph-navigation.md`; `evals/README.md`; 07 and 13 SSD; `docs/agent/01`, `04`, `06`; the roadmap;
the traceability matrix. Each code PR updates the specification of what it changes.

## Spend

| Item | USD |
|---|---|
| 8 scenarios, before and now, two passes each, both models | 2.5 |
| The entity-free arm, 4 questions, before and now | 0.65 |
| Reject set in `window-64k`, now: `lifelong` one pass, sweeps and one fact two | 2.8 |
| One fact in `window-64k`, a second pass of "before" | 0.2 |
| One fact in `window-200k`, before and now | 0.65 |
| 4 scenarios in `window-200k`, before and now (no `lifelong` turn was ever recorded there: the least certain line) | 0.7 |
| Drift, 4 `lifelong` questions | 0.3 |
| The probe of the second writing without reasoning | 0.3 |
| A few live turns while building, and descriptions written on the way | 0.3 |
| **Expected** | **8.4** |
| **Reserve** | **1.6** |

The reserve pays, in this order: a second pass where a rule lands near its line (one fact in `window-200k` 0.65,
`lifelong` 1.25); the earlier heads that trace a failed rule (up to 0.9 on the one-fact set). It does not cover all
three at once. If "before" on the scenarios costs clearly more than planned, the `window-200k` scenarios go first,
then the entity-free arm shrinks to three questions; the reject set is not cut.

## Critical files

- `services/navigation/src/ig_navigation/`: `served.py`, `nodes.py`, `facet.py`, `scoped.py`, `api.py`
- `services/agent/src/ig_agent/`: `nodes.py`, `results.py`, `catalogue.py`, `coverage.py` (new), `unread.py` (`telling`
  as the model for its lines), `ledger.py`, `loop.py`, `held.py`, `profiles.json` (`card_chars` only)
- `tools/agent/`: `telemetry.py` (new), `labelled.py`, `steps.py`, `arms.py`, `design.json`
- `evals/suites/lifelong-research/questions.json` (new); `docs/ssd/contracts/navigation.openapi.yaml`,
  `agent.openapi.yaml`

## Verification

- `uv run python scripts/check.py` green on every pushed head, pytest in one process; named mutants in each PR; one
  independent read-only review a PR; the diff and PR text scanned for paths, corpus text and example-topic words.
- Navigation: the map's existing tests pass unchanged on the shared fragment; new tests that the card is read for the
  page's nodes alone, that `nodes:search` ranks as before, and that `/subgraph` has no `card`.
- Agent: tests that at least 8 cards stay whole at each limit, that a card costs the list no node, that the map keeps
  its 10 strongest borders, that a one-fact turn is told of no community, that coverage never sends a draft back by
  itself, that `window-32k` requests are byte-equal, that a draft citing half of what the turn read ends it, that one
  citing less, citing nothing or written after a hand-off is written again, and that the second writing of a turn that
  read in two communities carries the state and that of a turn in one does not.
- The replays that fix a count (the share in N4.4, "read" in N4.5) run before the code they decide, without a model,
  on exact drafts, and their tables go into the PRs.
- Every profile still fits its window (`Profile.unfit`); the added words of the tool descriptions and the coverage
  block are counted, and what passes `window-64k`'s 95 spare tokens comes off `card_chars`.
- End to end on the stand: one overview question on each model, followed in its transcript from the map to a cited
  passage, before the paid passes begin; the same over the entity-free copy, and the stand's check after the copy is
  left.
- `telemetry.py` and the extended `arms.py` give N3.6's published numbers from N3.6's records.

## Risks

| Risk | Held by |
|---|---|
| The card fails H again | it is a rule that stops the merge (N4.6, point 3); the card is lighter than N3.5's by the topics; two passes take the chance out of the reading |
| The default window is read on 16 one-fact questions for H and on 4 scenarios as a signal, no more | said in the report; nothing merges before N4.6 |
| `lifelong` is read in one pass of "now" against two of "before" | a second pass from the reserve where the first is near the line; the report says which it was |
| One "now" holds four changes | the chain's earlier heads trace a failed rule; a gain is claimed for the bundle only |
| Coverage leaves untold the narrow drafts that the check finds complete (Haiku, 7 of 12) | said; the half that would reach them is left out with its numbers |
| The state in the second writing makes a model cite a community where a passage is due | the block names places and asks for nothing; the test on the marks; the share of marks inside the subject is in Q |
| How often `lifelong` turns skip the second writing is not known | N4.1's marks tell it on 32 real turns before N4.5 is built |
| In `window-200k` the looser count of "read" ends a sweep on a draft that cites few of the opening's documents | taken only if the replay on the 32 recorded sweeps shows no loss of recall |
| The entity-free copy is left bound to the stand | the restore and its check are a step of the arm; each run's record names its database |
| The scenarios are written by the same hand that builds | written from the documents' codes before any change, never edited after "before" is read |

## Left out

The index of the vectors (#542) and a corpus of 200–500 thousand passages (Stage 5); topics in every `search` and
`read`; pages in `map`; a ranking signal of words in `find_nodes` (measured; deferred, and recorded so in the roadmap,
until topics have descriptions or a hierarchy outgrows the map); **sending a draft back for coverage alone** (on the
open model nothing would change, since its first draft is sent back today in 54 of 64 sweeps; on Haiku 27 of 64 sweeps
would be sent back with 10 of 75 told communities holding the subject, against 5 of 36 `lifelong` turns with 9 of 10
by the stand-in; N4.1's exact drafts will say more, and it is one condition to add); a rule that a draft citing three
or more communities is always written again with the coverage block (the next step if N4.6 shows that wide turns
skip); the page's drawing of a turn's coverage; a wider default `k` in `search` (replayed from 10 to 20: half as many
again of the subject's documents for 70 % more characters); a limit on how often a draft is sent back; a system text
for a profile without `find_entities`; a new chat or embedding model.
