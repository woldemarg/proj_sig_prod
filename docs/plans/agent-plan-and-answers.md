# A5G: the agent's plan, the map, and what is stored as an answer, held on two models

Milestone A5G, approved on 2026-12-28 after three reviews, which held it against the code and the recorded runs; the
cap of its paid runs is 40 USD. It solves issues #462 and #477, and validates the evals while it measures with them.
The tree it was written on is `develop` at `f20aeb67`.

## Context

Two issues are open on the agent, and the owner wants them solved as one milestone:

1. **#462: a tool call written as text is stored as an answer.** A small model sometimes writes its reasoning and ends
   with a call as text. The marks in it are valid, so it is stored as grounded, and since #456 every later turn of the
   conversation is shown it.
2. **#477: the plan note stays empty.** Every session has `plan.md` with three headings that the model is asked to
   keep. It does not, so a follow-up question starts from nothing but the earlier answers. The issue proposes that the
   service fills the plan after a long turn.

What the owner added:

- **Evals are the third task.** They moved into `evals/` (milestone E1, merged). The two fixes are measured with them,
  which also checks the move: faults found are fixed, new questions are added, the cards are put in order.
- **Two models.** Every result is read on `claude-haiku-5-5` (the frontier one) and on Gemma 4 26B (the open one), and
  a change counts only where it holds on both.
- **Is the plan needed at all?** A study settles, before code is written, whether a plan is needed, in what form, and
  who writes it, so that the model uses it and results improve.
- **A plan has to steer the search inside one question** (the first review): a deep search should start from the map,
  by the descriptions of its communities, and keep its course over 10 to 40 steps.
- **A rule must not reject a working change by chance** (the second review): a bound has to lie outside what one
  build differs from itself by.
- **A rule, a call and a step must name what the code and the suite hold** (the third review).

**Outcome.** No text with a written call is stored as an answer. The plan either becomes something both models use,
with a measured gain inside a turn and across turns, or stays as it is with the numbers that say why. The evals hold
both models side by side.

## What was approved

| Item | Approved |
|---|---|
| Models | `claude-haiku-5-5` (provider `anthropic`) and `google/gemma-4-26b-a4b-it` (provider `openrouter`, the host pinned as in the recorded runs). No other. Keys by reference from the environment, never read or printed |
| Spend | 10 to 26 USD by what the study decides (the table below), **cap 40 USD** for both models together, held by the runner's spend file (`design.json`, package `A5G`). The two committed synthetic corpora only |
| GitHub | milestone «A5G Plan and stored answers», an epic, four new issues in it and one outside it for version 2 of the suite (all Ukrainian). #462 and #477 join the milestone: first line, milestone, and in #477 its step 1 moves to the study's issue |
| Start | all of it from `develop` now, in the order of the packages |
| Stand | a Compose project of its own, removed at the end; recorded runs of earlier milestones are only read |
| Merges | the owner's. Every PR goes into `develop` and stays open |

Before each PR an independent read-only review of its diff.

## Measured for this plan (read-only, no model)

**1. Written calls are more frequent and more varied than #462 says.** In 4,469 stored answers of the recorded runs
(3,100 on the open model, 1,182 on Haiku, 187 on Sonnet) six are a call written as text; the issue knew two of 332.
Some runs' folders hold copies of an earlier run's records: 3,645 of the answers are different ones (2,660, 798, 187),
the six among them. The shares of measurements 2 and 4 are of records too: of the open model's 1,138 long turns 1,022
are different ones.

- All six are on the open model. Five were written by the step that writes the answer again without tools (the mark
  before it is `again: draft`); the sixth at a budget's end (`again: cut`): a sentence of intent, then a JSON list of
  calls, stored as a partial answer.
- Six spellings: `<tool_call>{…}</tool_call>`, `<tool_code>{…}</tool_code>`, `name {…}` on a line, `<call:name(…)>`,
  `name(arg='…')` in a code block, `[{"name": {…}}, …]`. One follows Ukrainian reasoning. Five of the six cite nothing.
- The narrowed rule (a call tag; a tool's name with its arguments in brackets right after it; a line or an object that
  pairs a tool's name with an object) finds these six and no other answer.
- A looser rule is wrong: with a space allowed before the bracket and a square bracket taken for an argument, it also
  takes three honest answers of Haiku, where a tool's word stands before a bracketed reference.

**2. Neither model keeps the plan.** Recorded turns of six or more model calls:

| Model | Long turns | Wrote into `plan.md` | Another note, the model's or the loop's | Nothing |
|---|---|---|---|---|
| Haiku 5.5 | 238 | 3 (1 %) | 214 (90 %) | 24 |
| Sonnet 5.5 | 29 | 0 | 21 | 8 |
| Gemma 4 26B | 1,138 | 160 (14 %) | 321 (28 %) | 698 (61 %) |

Where a plan was written it is a record of what was found, half of the time late in the turn, and never a list of
what to do. The paid models' turns are of the build of 2026-12-26: **Haiku has not been measured since the loop was
rebuilt** (three questions apart, the README says).

**3. The loop already knows most of a plan without asking the model:** the parts of the question that a draft leaves
out (`lacking`), the things with passages unread (`mentioned`), the calls that found nothing (the turn's steps), what
was read and what the answer cites (the ledger).

**4. The map is almost never used, by either model.** Of all tool calls `describe` is 1.0 % on Haiku (of 5,958),
0.5 % on Sonnet (549), 0.4 % on the open model (16,874); `find_nodes` 0.4 % and 0.5 %; `map` 0.1 %. By family, turns
with a map tool (`describe`, `find_nodes`, `map` with a parent, `neighbors`) among the first three calls:

| Family | Haiku | `describe` in the turn | Open model | `describe` in the turn |
|---|---|---|---|---|
| overview | 21 of 30 | 22 | 52 of 101 | 34 |
| profile | 68 of 74 (`neighbors`) | 0 | 0 of 301 | 1 |
| sweep | 8 of 84 | 0 | 14 of 268 | 0 |
| list of one kind | 18 of 84 | 0 | 1 of 303 | 2 |
| chain | 5 of 44 | 0 | 0 of 152 | 1 |
| comparison, one fact, follow-up | 5 of 190 | 0 | 0 of 1,032 | 0 |

Outside the overviews no turn of Haiku and four of 2,056 on the open model ever asked for a description.

**5. Nothing the loop says leads to the map, and a listing of nodes ends with no line at all.**

- `prompt.BEYOND` ends the opening where it read the nearest passages, and names three ways on: a name
  (`find_entities`), a kind (`facet` by entity), other words (`search`). None is a place on the map.
- `catalogue.way_on` ends a listing of passages and one of entities, and says to read what was listed (`PARTS`,
  `THERE`). That is its job and it stays.
- A listing of nodes (`find_nodes` and `map` in `nodes.py`, `facet` by community or concept) ends with nothing that
  says how a node is gone into.
- The system text describes `find_nodes` and `describe` once, as tools.

**6. The top of the map is already in every opening; what lies under it is not.** The card shows each domain with its
title, the lead of its description and its entity counts (the domains are described in advance). Communities under a
domain are described only when asked (one model call, about 6 s the first time, stored after). `find_nodes` ranks
concepts by default (`level` 0) and communities with `level: 1`. Whether its ranking puts a question on the nodes that
hold its answer has never been measured: it is the open question TQ-6 of `docs/agent/01-toolset-ssd.md`.

**7. Where there is room, and where the map can matter.** Recall on dev, the newest build, the open model (the
report): one fact 1.00, profiles 0.90, overviews 0.81, sweeps 0.75, lists of one kind 0.56, chains 0.54. Of the 76
questions ten have a subject without a name: six of the ten sweeps and the four overviews. The four wide questions
(dev only) are made of profiles, lists and chains, each about a named thing; one of them also holds two sweeps by
type. The comparisons are about a named thing too.

**8. What a continuation can gain.** Each of the ten list questions has one planted fact in its own documents that no
question asks: five in each language. But a fact asked alone is already found by a new search: the follow-ups and the
questions of one fact give 16 of 16 in each of three passes. So a record may gain in calls and not in facts; the
first reading shows which.

**9. What three passes of one build differ by.** The open model, test-cases, the build of the last gate; recall by a
plain count (an item counts when the answer holds each of its names), not yet the scorer's:

| Read | Pass 1, 2, 3 | Spread |
|---|---|---|
| mean recall, the 56 questions that have one | 0.71, 0.79, 0.77 | 0.08 |
| profiles, lists and chains together (26) | 0.59, 0.64, 0.66 | 0.07 |
| profiles (10); lists of one kind (10) | 0.70, 0.78, 0.69; 0.49, 0.56, 0.57 | 0.09; 0.08 |
| sweeps (10) | 0.55, 0.74, 0.72 | 0.19 |
| chains (6); overviews (4) | 0.59, 0.55, 0.78; 0.72, 0.97, 0.72 | 0.23; 0.25 |
| one fact and follow-ups (16), facts stated | 16, 16, 16 | 0 |
| USD of a pass; of its 40 list-like questions | 0.95, 1.18, 1.14; 0.66, 0.94, 0.84 | 1.25 times; 1.43 times |
| median time of a turn: short; list-like | 26, 23, 28 s; 62, 77, 72 s | 1.19 times; 1.23 times |

So a family of 4 to 10 questions cannot carry a bound of 0.02 or 0.05, a pooled group cannot carry 0.02, and one pass
cannot carry a price bound of 1.15. The gate's bounds are of this kind; their numbers are set by the scorer in A5G.3.

**10. The evals as moved.** Five cards: the agent's gate, several passes, long research, the first run, the lifelong
corpus. The runner keeps a turn, its calls and its price, and not the session's notes; the cards give cost, time and
last result for the open model alone; `design.json` holds package `E1` with a cap of 5 USD. A conversation of the long
suite is 18 questions of the corpus (in English four profiles, five lists, four of one fact, four comparisons, one
chain), five about the conversation (`again`) and a `summary`. A frozen suite is version 1 by its hashes: a change is
a new version under a new name. A run's records are kept outside the repository.

**11. `loop.py` has 955 of its 1,000 lines.** New logic goes into other modules.

**12. Price of a turn**, recorded: Haiku 0.004 to 0.006 USD at 3.5 calls (the earlier build); the open model 0.010 to
0.030 USD at 5 to 11 calls. Of a pass's price three quarters are its 40 list-like questions.

## What published practice says of a plan

| Source | What it does | What it gives here |
|---|---|---|
| [Manus, context engineering](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus) | the agent rewrites `todo.md` as it goes, so its aims stand at the end of the context | a plan works by standing where the model reads, not by being a file |
| [Anthropic, context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) | notes kept outside the window and brought back; compaction; sub-agents | what the notes are already for |
| [IterResearch](https://arxiv.org/abs/2511.07327) (ICLR 2026) | each round's context is rebuilt from the question, a report that is rewritten, and the last result | the record is written for the model at fixed moments, not left to it |
| [Deep Agents](https://www.langchain.com/blog/deep-agents) | a to-do tool that does nothing but keep the list in the context | relies on the model calling it, which neither model does here |
| [ReSum](https://arxiv.org/abs/2509.13313) | a summary at the context's limit; a general model extracts key evidence poorly | a written-down record has to be checked for what it lost |
| [GraphRAG, dynamic community selection](https://www.microsoft.com/en-us/research/blog/graphrag-improving-global-search-via-dynamic-community-selection/) | goes down the hierarchy from the top, a model rates each community's report against the question, an unrelated branch is cut with all under it; 77 % fewer tokens at similar quality on the authors' 50 questions | start from the communities the question belongs to, not from the whole corpus. There a model call for each report; here `find_nodes` ranks them without one |
| [GraphRAG, DRIFT search](https://www.microsoft.com/en-us/research/blog/introducing-drift-search-combining-global-and-local-search-methods-to-improve-quality-and-efficiency/) | a primer over the community reports nearest to the question gives a first answer and follow-up questions; each is run as a local search, two rounds; ahead of local search on comprehensiveness in 78 % of the authors' 50 questions | the first step reads the map, the next ones go into its places. There a fixed pipeline; here the agent's own steps are the follow-ups |

None of them measured a model of this size, and the GraphRAG figures are their authors' own. The study below measures.

## Packages

Six tasks, each an issue, a branch `a5g/a5g.<n>-<slug>` and a PR into `develop`. Order: 0, 1, 3, 5, 2, 4.

| Step | Task | Issue | Kind | Needs |
|---|---|---|---|---|
| A5G.0 | The plan in the repository, the roadmap row, the issue for version 2 of the suite | #485 | documents | — |
| A5G.1 | A call written as text is no answer | #462 | code | — |
| A5G.3 | Evals: the agent's cards checked after the move, a record with the notes, the map in the first calls, new questions, the spread by the scorer, the first reading on both models | #486 | code and measurement | A5G.1 |
| A5G.5 | Study: what the plan is for, after a turn and inside it | #487 | measurement, a prototype on its branch | A5G.3 |
| A5G.2 | The plan as the study decides, behind two profile keys | #477 | code | A5G.5 |
| A5G.4 | The gate on both models, the report, the documents | #488 | measurement and documents | A5G.1, A5G.2 |

### A5G.0. Set-up

- `docs/plans/agent-plan-and-answers.md` (this plan), a row «A5G» in
  `docs/agent/06-roadmap.md` between «A5 follow-up» and «A6», the line of `AGENTS.md` that names the plans. The
  milestone, the epic and the issues.
- **An issue for version 2 of the suite** (#489), outside the milestone and its gate. Version 1 stays frozen; what it lacks
  is written there as it is found (A5G.3 item 7, A5G.5), as shapes of questions and not as ready ones: a subject
  spread over several domains that has no name; what several communities leave uncovered; one name that means two
  things in two domains; an answer that is right and that the scorer counts as wrong.

### A5G.1. A call written as text is no answer (#462)

- **One rule, in one place.** `catalogue.py` owns the tools' names and gets `writes(tools)`. A text is a written call
  when it holds one of (as built; the first form of the rule took `name()`, `name("…` and any call tag too):
  - a call tag that opens a call: an object, another tag or a tool's name right after it (`<tool_call>{…`,
    `<call:name(…`, `<invoke name="name"`);
  - a tool's name with an argument of its own (`name(key=…`, `name {"key": …`, `"name": {"key": …`);
  - a line that begins with a tool's name and goes on with an object, or an object that names a tool and its arguments.

  A tool's word in a sentence, with a space before a bracket or a reference in it, is prose. So is a call set as code
  inside a line, by which an answer tells what it looked for, unless it is all of the last line, and `name()` or
  `name("…`, which a passage on software may hold. No list of phrases, no language, no kind of question.
- **Three places of `loop.py`, about five lines.** Changing `answers()` alone would be wrong: such a reply would then
  count as nothing, and `again` would tell the model that its reply was empty.
  - `answers()` asks the rule: a written call is no answer.
  - `why()` names a fourth reason, `written`, for a reply that ended by itself and holds a written call; `cut` and
    `crowded` stay as they are.
  - `again` has the line for it, a new `prompt.WRITTEN`: the reply wrote a call as text and nothing was run; call the
    tool itself, or answer. The mark `again: written` comes of the reason.
- **What follows from these three, without code of its own:**
  - while tools can be called (`after_model`): the reply is nothing, so the turn goes to `again`, is told once and
    goes on; a second reply that is nothing ends the look, as today, and the turn answers from what it has;
  - without tools (`final`): asked once more, without reasoning, with the mark `again: written`. A second such text
    leaves the draft (`over`), leaves the answer unrepaired (`repair`), or, at a budget's end with no draft, ends the
    turn as an empty reply does (`answer`).
- The system text is not touched, so no profile changes.
- **Tests** (`tests/test_agent_loop.py`, `tests/test_agent_catalogue.py`): the six spellings, one of them after
  Ukrainian text; prose that names a tool («the `read` (with a scope) gave…», «the map (its top)», a tool's word
  before a bracketed reference) is an answer; with tools, the model is told `prompt.WRITTEN` and not `prompt.EMPTY`,
  and the turn goes on; without tools, asked again and then the draft stays; a cut reply is still told that it was
  cut.
- **Model-free rule, read before the PR:** of the recorded answers the rule flags the six known and no other,
  and each flagged text is read by eye. The report gets the counts by model.

### A5G.3. Evals: checked, extended, and the first reading on both models

1. **The move is checked for the agent's three cards** (the gate, several passes, long research), which are the ones
   this milestone reads. The numbers that those cards and the report publish are read again from the recorded runs
   with the moved tools (`agent_gate.py read`, `passes.py`, `long.py read`). A difference is a finding: mended here,
   or the card corrected. Their commands are run live once, by the first reading below. The cards of the first run
   and of the lifelong corpus are not run and not checked here.
2. **A record holds the notes.** `Run.researched` (`tools/agent/agent_gate.py`) keeps the session's workspace after
   each turn. `long.py read` prints, for each arm: the long turns, those that left a plan, its lines by section, and
   the lines without a valid reference.
3. **The map in the first calls.** `agent_gate.py read` and `long.py read` print, by family and model: the turns with
   `describe`, `map` with a parent or `find_nodes` among the first three calls, the turns with a scope `in` a
   community, and the communities a turn read in. The table of measurement 4 is its first reading.
4. **What is no answer is counted.** The tables count stored answers that are a written call (by the service's own
   `writes`), which state nothing, and answers that cite nothing, which are named and keep their score: an overview's
   topics have no source to be held to, and that nothing was found is an answer.
5. **New questions**, in `evals/suites/agent-cases/long.json`, all named by the truth's own ids, so the frozen files
   keep their hashes (`SHA256SUMS`):
   - `follows`: ten conversations of three turns, five in each language: a list question, one unrelated question of
     one fact, then a question about the name that the list's paper mentions beside the others. They are asked on both
     corpora: of `dev-cases` the study reads them, of `test-cases` (`follows-test`) the first reading and the gate.
     The six follow-ups of the same corpus are read beside them as the control: there the fact was not read before;
   - **wide by subject**, one question in each language on each of the two corpora: its parts are sweeps by subject
     and an overview of a domain, so a wide question exists that names no thing;
   - **wide of named things on test-cases**, one in each language, built as the four of dev are.

   Every one of them is read by a rule below: the two of dev by S6, the four of test-cases by the first reading and
   by rule 5b. The four that dev has today stay as they are; their published numbers are read again from the records.
6. **Both models on the cards:** cost, time and last result of each agent suite for each model; `design.json` gets
   package `A5G` and its cap.
7. **Twenty answers of each model are read by eye** against the scorer's verdicts, across the families. Each
   disagreement is listed with what was changed; what version 1 cannot hold goes into the issue for version 2. Known
   already: a question about the conversation counts nine organizations where the earlier answer had called two of
   them so.
8. **The spread by the scorer sets the gate's bounds.** `passes.py` prints what the passes of an arm differ by, as
   measurement 9 does. Read on the three recorded passes, without a model, it gives two numbers that are written into
   the report here, before any arm with a key on is asked: the spread of the pooled 26 (0.07 by the plain count) and
   the spread of a pass's USD (1.25 times). The gate uses those and no other.
9. **The first reading, on the build with A5G.1 and before any change to the plan**, each model: both conversations
   (48 turns), the ten continuations of test-cases (30), the four wide questions of test-cases under `window-64k`, one pass of the
   76 on test-cases with both baselines. It is Haiku's first reading on the rebuilt loop, and it is the gate's arm
   «off». It also says whether a record has anything to gain: if the third turn of a continuation already states its
   fact in nine of ten, a record can only save calls.

### A5G.5. Study: what the plan is for

Two questions, read apart: what the plan holds **after** a turn (for the next question), and what it does **inside**
a turn (for a deep search). The candidates:

| | What stands in the plan's place | When | Written by | Model calls added |
|---|---|---|---|---|
| P0 | three headings, as today | — | the model | none |
| P2 | by reference: what was read and not cited, by document; the calls that found nothing; the parts and passages left | after a long turn | the loop | none |
| P3 | the same, with `Found` written out from the passages by the request that `findings` uses | after a long turn | the loop | one for a long turn |
| P5 | the places of the question on the map, with a mark on each, and what is left | from the opening on | the loop | none |

P2 or P3 is the **record**, P5 the **places**; each is built and switched on by itself.

**P5, the map first and a plan over its places.** Four moments, each at a point where the loop already speaks; no new
node of the graph, no new request to the model:

1. **The opening says where the question sits.** As it already reads the card and the nearest passages, the loop asks
   `find_nodes` with the question and `level: 1` (a comparison of vectors, the communities by their best topic) and
   shows the five it leads with: reference, size, domain, and what is stored of it: its title or, where no
   description was written yet, its leading terms and the word that `describe` writes one. The block ends with the
   line that says how a place is gone into: a scope `in` it, and `describe` for what it holds and which documents
   lead it.
2. **The lines that should lead to the map do.**
   - `prompt.BEYOND`, where the opening has it, names a fourth way beside a name, a kind and other words: a subject
     without a name is read in one of the places above.
   - A listing of nodes (`find_nodes`, `map`, `facet` by community or concept) ends with the same line as the block
     of places, where today it ends with none. `way_on` gets this third case; its lines for passages and for
     entities, which say to read what was listed, stay word for word.
   - The same lines for every question; a line names only tools that the profile has.
3. **The plan is those places with a mark on each**, kept by the loop in `plan.md`: read, with the number of its
   passages; looked into and nothing found; not looked into. Under them what the loop already knows is left: the parts
   of the question without an answer, the things with passages unread. The marks come from one `facet` by community
   over the passages read. A line that the model wrote is never changed.
4. **The plan is repeated where the model reads.** From the fourth call on, at every fourth and before a context is
   left, the loop ends the newest result with the places still open, in two lines. `plan.md` is rewritten at the same
   moments, so a fresh context opens with it (`opening.kept` already carries the plan).

P5 is written as a prototype on the study's branch, behind a setting that is off, in a module of its own. Nothing of
it reaches `develop` unless the study holds.

**The rules.** S0 is the one hard stop: without a ranking there are no places to show. S5 may be adjusted, S6 may be
asked once more.

| # | Rule | Read on | Holds when |
|---|---|---|---|
| S0 | the map can place a question | no model: the 76 questions of dev-cases, both languages, by the truth's planted passages; `find_nodes` with `level: 1` and a limit of five | for the ten questions without a name, the five communities hold at least half of the planted passages, at the median. Read beside it: the nearest passages grouped by community; the better one is the primer. It is the stop for P5 and a part of TQ-6's answer, not all of it |
| S1 | the record holds what was lost | recorded turns of each model, 40 long ones, of both corpora: no model answers them again | of the planted facts that a turn read and did not state, the composed plan holds at least half |
| S2 | the record invents nothing | the same | every line of `Found` has a reference that the session was given, or says that it has none |
| S3 | the record is used | dev-cases: the recorded opening of the ten continuations' third turns, asked again with the plan in it | in at least 7 of 10 the first reply states the fact from the plan or reads what the plan names, without a new search |
| S4 | the record does not mislead | dev-cases: the 6 control openings | no first reply answers from the plan what it does not hold |
| S5 | the first step changes, and adds no detour | the opening of 22 dev questions (the ten without a name, six chains, six of one fact), the first reply asked once in each form | of the ten without a name, at least 7 first replies go into a place (a scope `in` it, `describe`, `map` with a parent, `find_nodes`); of the six of one fact, at least 5 first replies are no map call of their own. A first search narrowed to a place is counted and is no detour: it adds no step |
| S6 | a turn does what was meant, and nothing breaks | live, dev-cases, two arms (as today, P5), one pass each: 10 sweeps, 4 overviews, the 2 wide by subject, 2 of the wide of named things (one in each language), 6 chains, 6 of one fact | the places are used: of the ten without a name at least 7 turns read in a place or describe one. Sweeps, overviews and the wide by subject (16): P5 ahead on at least as many questions as behind (`score.ahead`). One fact: no more than one fact fewer, and no more calls a turn at the median. USD of the 30 turns at most the price bound of A5G.3 times today's. The wide of named things, chains and time are printed and decide nothing |

**S5 is adjusted, not passed or failed at once.** It is first read in three forms: as today; the lines; the lines and
the places. If the bars are missed, two more rounds are asked on the same openings, of forms named here and of no
other: three places in place of five; the places at the end of the first listing in place of the opening (the first
two replies are then read); a place without a description marked as such or not. Every form asked is printed with its
counts, also the ones that lost, and how often `describe` was called for a place that had no description. Only dev is
read. The form that reaches both bars with the most first replies into a place goes to S6; if none does after the
rounds, P5 is not screened live.

**S6 is a screen, not a proof of a gain:** one pass cannot show one (measurement 9). It tells whether the gate's money
is worth spending. If only its second bar is missed, those 16 questions are asked once more in both arms and read on
both passes before P5 is dropped.

**The decision, written into the report before A5G.2 begins:**

- **The record:** the cheapest of P2 and P3 that holds S1 to S4 on both models is built. P2 goes before P3: it adds
  no call and no wait. If the first reading shows that a continuation already states its fact, a record is built only
  if S3 shows it saves the search.
- **The places:** P5 is built if S0, S5 and S6 hold on both models.
- If a candidate holds on one model only, it is built behind its key and stays off in the shipped profiles. The
  report says for which model it holds, and the owner decides.
- **If neither holds, nothing changes for the model:** both keys stay off, which is today's empty plan. Only the page
  stops listing a plan that is empty. To take the empty plan, and the paragraph that asks the model to keep it, out
  of what the model reads would change every opening: it is a new version of the system text with a gate of its own.
  The report proposes it with the study's numbers; it is not built here.
- Fixed here: the threshold of a long turn (six calls to begin with), the number of places, how often the plan is
  repeated (every fourth call to begin with), and which of the three sections stay. A section stays where it changed
  a measured result. «Looked, and found nothing» saved one search of 63 so far.

**Decided on 2026-12-29: neither holds, on either model**
([report](../reports/agent-service.md#what-the-plan-is-for-a-study-on-two-models-2026-12-29)). S0, S1 and S4 hold; S2
holds by reference and not, by its letter, written out; S5 fails for the places, 4 and 3 of 10 at the most where 7 were
asked, so S6 was not asked; S3 fails for the record, 1 and 0 of 10 where 7 were asked, mostly because the record does
not tell what the ten continuations ask. So of A5G.2 the page alone is built, and A5G.4 has no arm «on»: of its rules
the first is read, over the turns of the first reading and of two more passes of the 76. What is written below of the
two keys stands as it was planned.

### A5G.2. The plan as the study decides (#477)

- **Two profile keys**, both off by default, as `rewrite` and `look_on` are: `context.record` (the record after a
  turn) and `context.places` (the plan over the map's places). Each switches on its own part and nothing of the
  other, so a part that failed is in no profile. With both off a turn is as today. The shipped profiles do not change
  in this package.
- **Where the code goes.** A new module `ig_agent/planning.py` beside `workspace.py` composes all of it: the places of
  a question (by the navigation's own answer, where a node without a description has no title), the plan's block,
  the two lines that repeat it, the record after a turn. `loop.py` gets one line at each moment it already has
  (`opened`, `onward`, `check`) and two keys of the state for what `complete` last named as left. `workspace.py` (644
  lines) gets `Workspace.recorded(…)`, which writes the loop's block into the plan within the note's 8,000
  characters: the loop's own oldest blocks give way, the model's lines stay. The fourth way of `prompt.BEYOND` and the
  third case of `catalogue.way_on` are chosen by `context.places`.
- **Reused:** `Ledger` for what was read and cited, `held.material` and `opening.noting` with `prompt.NOTING` for P3,
  `workspace.entry` for a call's line, `unread.telling` for what is left, the reference check of `Workspace.gathered`,
  `opening.kept` for carrying the plan into a fresh context, `nodes.find_nodes` and `catalogue.facet` as they run.
- **When.** The places are read with the card. P2 writes before the answer is stored, in the same transaction. P3
  sends the answer to the reader first, then asks, then stores the answer with the plan; a call that fails or runs
  past its bound stores the answer alone.
- **The page:** an empty plan is not listed among the notes, whatever the keys say.
- **Tests:** a model that never calls `notes` has a filled plan after a long turn and none after a short one; the
  model's own plan text is unchanged; a failed call still stores the answer; with both keys off a turn's transcript
  is the same to the byte, and with `record` alone it is the same up to the answer; `places` alone writes no record;
  the answer is sent before any request that the plan adds; what the loop adds to a context is bounded (the places
  within 1,500 characters, a repeat within 300); a listing of passages and one of entities end as they do today;
  under a profile without the map's tools no line names one; no request passes a window under the three profiles
  (`unfit`).

### A5G.4. The gate on both models

**Arms.** «Off» is the first reading of A5G.3. «On» is the final build with every key on that the study left
standing, the corpora bound to that profile by hand. Passes are spent where the spread is (measurement 9): the 36
questions of one fact, follow-ups and comparisons are asked once in an arm, the 40 list-like ones twice.

**How a difference is read**, here and in S6:

- by question, in pairs: `score.ahead` gives the questions ahead and behind and the p of their sign, from each
  question's median over an arm's passes;
- **no loss** fails only when on is behind on more questions than ahead **and** the group's mean is lower by more
  than the bound that A5G.3 set by the scorer: what three passes of one build differ by for the pooled 26;
- **a gain** holds when on is ahead on more questions than behind with p under 0.05, as the earlier gates read it
  (7 of 8);
- a single family is printed and decides nothing: its mean differs by 0.08 to 0.25 between passes of one build;
- for Haiku, whose spread no record holds yet, a bound is the larger of the one A5G.3 set and what its own two
  passes of the arm off differ by;
- **a group that misses is asked once more** in both arms and read again on all its passes. It fails only then.

| # | Rule, read for each model | Key | Holds when |
|---|---|---|---|
| 1 | no written call is stored | — | of all turns of both arms, none has one, by a looser pattern than the service's own, which each stored answer has passed (any call tag, any tool's name before a bracket or a brace), what it finds read by eye, and by eye the answers that cite nothing; the marks `again: written` are counted |
| 2 | a continuation gains | `record` | of the ten, on states the fact in more than off; or in no fewer than off less one, with fewer calls in the third turn at the median. The languages are printed apart and not ruled apart |
| 3 | the control does not lose | `record` | of the six follow-ups, on is no more than one below off |
| 4 | a conversation does not lose | either | of the 36 questions of the corpus in the two conversations: the 18 profiles and lists (nine in each language): no loss; the 8 of one fact: no more than one fact fewer than off; the 8 comparisons and 2 chains are printed. Of the ten questions about the conversation (`again`, five in each language), no more than one fewer than off states at least half of what the earlier answers stated; the two summaries are printed |
| 5a | a question alone is not changed | `record` | the test of the same transcript up to the answer; no turn of the conversations and continuations failed, and every answer is grounded |
| 5b | a question alone gains and none loses | `places` | sweeps and overviews (14) with the two wide by subject under `window-64k`: a gain. Profiles, lists and chains (26) with the two wide of named things under `window-64k`: no loss. One fact and follow-ups (16): no more than one fact fewer than off, and no more calls a turn at the median. Comparisons (20): as many right as off, less one. Grounded answers: as many as off, less one |
| 6 | the price | either | USD of all that an arm asked: at most off times the price bound that A5G.3 set (1.25 by the records). No more turns end at a budget than in off, plus one. What the loop adds to a context is bounded by a test. Time is printed, the first description of a community apart, and decides nothing |
| 7 | the plan is sound | either | every line that the loop wrote has a valid reference or says that it has none; every place it names is a node the session was given |

- **A rule holds for the milestone when it holds on each model.** `context.record` is switched on in the shipped
  profiles when rules 1 to 4, 5a, 6 and 7 hold; `context.places` when rules 1, 4, 5b, 6 and 7 hold. Either is a new
  profile row, and the README says how a corpus is bound to it.
- Where both parts were built, the rules are read with both keys on first. A part is asked alone only when the arm
  misses on the other part's rules: the record alone by the conversations and continuations, the places alone by the
  conversations.
- A gain that is not shown is not a loss: `context.places` then stays off in the shipped profiles, the report says
  «no loss, no gain shown», and the owner decides. The suite can show a gain of about 0.15 in sweeps and overviews; a
  smaller one it cannot tell from the spread for this money.
- **Report:** three sections in `docs/reports/agent-service.md`: the written call, the study, the gate. Each has a
  table of the two models side by side, the tools that were used and what the passes differ by.
- **Documents:** `docs/agent` 01 (TQ-6: what S0 measured and what stays open: the topics at level 0, the question
  embedded as a query, a run that does not centre), 03 §4 and §8 (who writes the plan, its form), 04 §3.1 (the keys),
  §7.2, §7.4, §7.5, 05 (the flows as measured); `docs/ssd/services/13-agent-ssd.md`; the traceability matrix;
  `evals/README.md`; `README.md` (the paragraph that says the two paid models were not asked since); the roadmap rows.

## Spend

| Reading | Open model, USD | Haiku, USD |
|---|---|---|
| A5G.3, the first reading: conversations, continuations, the four wide of test-cases, one pass, baselines | 3.7 | 2.8 |
| A5G.5, asked again: records composed in two ways; first replies in three forms; two more rounds | 1.1 | 1.0 |
| A5G.5, the live screen of P5: two arms, 30 turns each | 2.6 | 2.0 |
| A5G.4, the record alone: conversations and continuations | 1.3 | 1.0 |
| A5G.4, the places alone: the 76 once and their 40 list-like once more, those 40 once more with the keys off, the four wide, the conversations | 5.3 | 4.0 |
| A5G.4, both keys on: the same passes and wide, conversations and continuations | 5.8 | 4.4 |

| Path | USD | Left under the cap |
|---|---|---|
| P5 stops at S0; the record is gated | 10.0 | 30.0 |
| P5 stops at S5 after its rounds; the record is gated | 10.9 | 29.1 |
| P5 is screened and not built; the record is gated | 15.5 | 24.5 |
| only the places are built and gated | 22.5 | 17.5 |
| both are built and gated together | 23.4 | 16.6 |
| both are built, the arm misses on one part, and the other is asked alone | 25.7 | 14.3 |

No card of the first run or of the lifelong corpus is run, so nothing is spent there. Asked once more, when a group
misses: the screen's 16 questions about 3 USD; the gate's sweeps and overviews about 1.7; its profiles, lists and
chains about 2.5. What is left pays for each of these once: a reading that would pass the cap is not begun, the rule
is reported as missed, and the owner decides.

## Verification

- **Every PR:** `uv run python scripts/check.py` with the database tests; one hand-made mutant for each new rule; the
  independent review of the diff; the diff and the PR text searched for private and topic words.
- **A5G.1:** the tests above; the count over the recorded answers; then rule 1 of the gate.
- **A5G.3:** `SHA256SUMS` unchanged; `tests/test_agent_long.py` and `test_agent_gate.py` extended for the notes in a
  record, the counts and the new lists; the published numbers of the three agent cards read again; the two bounds
  printed by `passes.py` from the three recorded passes.
- **A5G.5:** S0 printed by a command of `tools/agent` that anyone can run again on the stand without a model; every
  form of S5 kept with its replies; the screen's two arms read by `agent_gate.py read` from the runs' folders alone.
- **A5G.2:** the tests above; a turn on each profile on the stub stack; the plan read on the page after a long turn.
- **End to end:** the stand from the head of the chain, both providers in turn, the agent's suites by their cards'
  commands; the rules read by `long.py read`, `passes.py` and `agent_gate.py read` from the runs' folders alone.

## Risks

| Risk | Answer |
|---|---|
| The rule takes an honest answer for a call | 0 of 3,645 with the narrowed rule, 3 with the looser one, which is why a space or a square bracket is no call; prose is tested; each flagged text is read |
| A text of reasoning without a call is still stored | out of #462's scope; the tables count answers that cite nothing, so it is seen |
| A line for the map becomes a script for a kind of question | the lines are the same for every question and stand where the loop already speaks; six questions of one fact in S5, S6 and rule 5b show whether they pull a short turn into the map |
| `find_nodes` does not put a question where its answer is | S0, before any model is asked; the nearest passages grouped by community are read beside it |
| A working change is rejected by chance | every bound lies outside what one build differs from itself by, by the scorer; families decide nothing alone; a group that misses is asked once more |
| A change without effect passes by chance | a gain needs p under 0.05 on each model; forms of S5 are named before they are asked and all are printed; the bounds are written down before an arm with a key on is asked; the study reads dev, the gate test |
| The suite has ten questions without a name | two wide questions by subject on each corpus are added and read; a gain on one group is reported as that; version 2 has its issue |
| A record has nothing to gain | the first reading shows it before anything is built; then both keys stay off |
| The plan repeated every fourth call costs tokens | two lines, at the tail, so the cached prefix stays; bounded by a test, and rule 6 reads the price |
| The open model's hosts differ | one host, pinned, the same in every arm; `run.json` keeps it |
| P3 holds the turn open after the reader has the answer, up to 17 s on the open model | P2 is preferred; the answer is sent first, by a test |
| Haiku's prompts past 100,000 tokens cost five times | the runner prices each call by its own prompt and holds the cap |

## Left out

- The model made to write the plan: neither does (measurement 2), and the loop holds the same facts. What a model
  writes by itself is still counted.
- The empty plan taken out of what the model reads: a new version of the system text and a gate of its own, proposed
  by the report if the study finds no use for the plan.
- A line that tells every turn to describe a place before reading in it: five places would be five requests of about
  6 s before the first passage. The place's line says what is stored and what `describe` gives; the model chooses.
- A model call that rates each community against the question, and a request of its own that writes sub-questions:
  the two paid steps of the published GraphRAG methods. The ranking here costs no call, and the agent's steps are the
  sub-questions.
- The whole of TQ-6: the topics at level 0, the question embedded as a query, a run that does not centre.
- The cards of the first run and of the lifelong corpus.
- The parts of P5 measured one without another at the gate: one more arm.
- Version 2 of the suite itself: its issue is opened and filled, its questions are a later milestone.
- Sonnet. A reading of Haiku on the earlier instruction beside the present one. Live readings under `window-32k`.
  Ukrainian chains, which stay weak on the open model. Reasoning that holds no call. The plan's places coloured on
  the map (B-1). Notes that outlive a session.
