# A5H: a clean base, agent cases version 2, and the map in the loop

Milestone A5H, approved on 2026-12-29 after three reviews, which held it against the code and the recorded runs; the
cap of its paid runs is 30 USD. It is the milestone after A5G, and issue #489, version 2 of the agent's questions, is
a part of it. The tree it was written on is `develop` at `391d731d`; every number below was read from the code or from
recorded runs.

## Context

A5G ended with three things left to the owner (the report, «What is left to the owner»):

- **The empty plan is still in every opening**, and the system text still asks the model to keep it. Of 189 long turns
  three kept one. To take both out changes every opening, so it is a new version of the system text with a gate.
- **Three small faults of the loop's tools and lines**, each counted in the records: the open model writes `AND` and
  brackets that `search` does not read; the line that sends a draft on is taken for a refusal; Haiku's answers speak
  of «my earlier draft».
- **The map could not be judged on version 1 of the suite.** Its planted sentences lie over the trades at random while
  the map groups by trade, so a subject has no place there, and five communities hold three quarters of anything. The
  prototype of the places was kept on a branch, and issue #489 collected what a second version of the suite needs.

The owner's sequence for the next milestone has four steps: a clean base in `develop`; the map of the lifelong corpus
read without a model; version 2 of the suite (#489) with a small set of questions over the lifelong corpus; the places
as a profile option, off against on.

**Decided by the owner on 2026-12-29:** all four steps are one milestone, and the experiment is asked only if the
reading without a model shows that the map can place a subject; list members tied to their machine over two sentences
stay in the texts and are counted apart, the rule reading the members tied within one sentence; the cap is 30 USD.

**Outcome.** The model is no longer shown or asked for a plan that it does not keep, and the three faults are mended
or shown not to matter. The suite has a second version in which a subject has a place, frozen beside the first. There
is a measured answer, on both models, to whether showing the places of a question changes what the agent finds; the
key reaches `develop` only if it does.

## What was approved

| Item | Approved |
|---|---|
| Models | `claude-haiku-5-5` (provider `anthropic`) and `google/gemma-4-26b-a4b-it` (provider `openrouter`, the host pinned as in the recorded runs). No other. Keys by reference from the environment, never read or printed |
| Spend | 14 to 25 USD by what holds on the way (the table below), **cap 30 USD** for both models together, held by the runner's spend file (`design.json`, a new package `A5H`). A run that would pass the cap is not begun |
| Corpora in paid runs | version 1's `test-cases`; the two corpora of version 2 that this milestone generates; **the lifelong corpus, on both providers**, as E1 already asked it. Its texts and the questions written over it never enter the repository |
| GitHub | milestone «A5H Agent cases v2 and the map in the loop», an epic, four new issues, and #489 joined as the task of version 2 (first line, milestone, scope). One follow-up issue (#501) for the shapes that version 2 leaves out. All in Ukrainian |
| Stand | a Compose project of its own, the one that #488 was asked on, so that the map and the chunks are the same in both arms |
| Merges | the owner's. Every PR goes into `develop` and stays open |

Before each PR an independent read-only review of its diff.

## Measured for this plan (read-only, no model)

**1. Where the plan stands in what the model reads.** One clause of the system text, paragraph 7 of version 1, which
version 2 reuses (`prompt.py`): «…and keep `plan.md` current: what you found and where, where you found nothing, what
is left». One part of every opening, `part("Your plan, plan.md", …)` in `opening.kept`, whose body is never empty
text: `workspace.PLANNED` is three headings. The first row of the notes' index (`Workspace.index`). The note itself is
woven into `workspace.py` in twelve places and into `loop.py` in four. The page already leaves out a plan in which no
line stands (#492).

**2. What the open model writes into `search`.** Of 1,317 recorded searches 124 hold a standalone `AND`:

| Shape | Searches |
|---|---|
| `AND` with brackets and `OR`, as `a OR b OR c AND (x OR y)` | 66 |
| `AND` alone | 27 |
| `AND` with brackets, quotes and `OR` | 16 |
| `AND` with `OR` | 12 |
| `AND` with quotes | 3 |

No query holds `NOT`, and no query holds a bracket without an `AND`. 19 of the 124 hold quotes, 12 of them around a
phrase of several words; no phrase holds an operator or a bracket, and every quote and bracket closes. Read by
precedence, 120 of the 124 give at most eleven things; four give 14, 16, 20 and 32, two of them with several
alternatives at the top. Today `catalogue.things` splits at `OR` alone, so the first shape becomes the things `a`,
`b`, `c AND (x` and `y)`. Navigation has no boolean form: its lexical side ranks by any of the words, and `AND`
becomes a word. The report's count of the same fault: 112 of 590 searches, 15 of 31 in the wide questions about a
subject of no name, where the open model read 20 of 99 planted things and Haiku 67.

**3. The two lines.** `prompt.UNFINISHED` begins «That is not taken as the answer yet»: taken for a refusal in 10 of
140 turns that were sent on by the open model, 2 of 138 by Haiku. `prompt.WHOLE` says «keep what your draft has
right», and 17 of 306 answers of Haiku speak of a draft that the reader never saw.

**4. How two builds are read today.** `passes.py <set> <after> <before>` refuses builds whose pass counts differ and
an even number of passes, so one new pass cannot be held against the three of #488. Its rule 3 asks that items missed
after a preview fall by half, and its rule 4 holds sweeps and profiles to −0.03: both were the follow-up's own rules,
set before any spread was measured. `apart()` already prints what the passes of one build differ by, and `score.ahead`
gives the sign test over pairs, one-sided: under 0.05 is 12 of 16 or 13 of 18 where none ties. In #488 every rule held
on the open model; on Haiku every rule but «1 newest first», 6 of 8 where 7 are asked.

**5. What one build differs from itself by, and what a pass costs** (#488, three passes each, by the scorer):

| | Haiku | open model |
|---|---|---|
| recall of profiles, lists and chains (26), between passes | 0.02 | 0.02 |
| recall of sweeps and overviews (14) | 0.08 | 0.09 |
| one fact and follow-ups (16) | 0 | 0.06 |
| USD of a pass of the 76 | 0.86 to 1.01 | 1.18 to 2.03 |
| USD of a sweep; a chain; a question of one fact | 0.03; 0.02; 0.004 | 0.03; 0.03 to 0.08; 0.005 |
| both baselines, once | 0.15 | 0.25 |
| recall of the ten sweeps, by pass | 0.78, 0.82, 0.85 | 0.65, 0.59, 0.72 |
| sweeps of no name by subject, 26 items each (the median pass) | 0.23, 0.42, 1.0 | 0.23, 0.42, 0.73 |
| sweeps of no name by question, 7 items each | 1.0, 1.0, 1.0 | 0.29, 0.86, 1.0 |

So of the six sweeps of no name Haiku answers four whole, and a pair of arms can differ on two. The two low ones are 6
and 11 of 26 on both models alike, which looks like a bound of the corpus and not of a model; why is read from the
truth before version 2 is shaped (A5H.3). The opening of a turn reads the 20 nearest passages (`loop.NEAREST`).

**6. The generator** (`tools/agent/planted.py`, 550 lines; a corpus's options are keys of its entry in `design.json`,
as `cases` and `comparison` are). The four artificial things that #489 names, where they stand:

- English organization names carry a kind word and Ukrainian ones do not: the Ukrainian name is its own words with one
  ending each (`Cased.__format__`), and no word says what it is. Of the organizations that a sentence ties to the thing
  asked about, the open model named 200 of 200 in English and 93 of 160 in Ukrainian.
- A third of a list's members are tied to the machine by a neighbouring sentence (`apart`: «the machine of this
  document»): 31 and 33 of 180 stated.
- Few sentence forms: `links` 8, `roles` 8, `passing` 5, `apart` 4, `maker`, `part`, `detail` 3, `founded` 2.
- `filler()` draws a new topic of the paper's trade for each passage, and a sweep by subject is planted in four trades
  drawn at random.

`tests/test_agent_planted.py` writes the committed corpora again from their seeds and holds them to `SHA256SUMS`, so
version 1's bytes are guarded.

**7. The lifelong corpus.** The set (ignored by git): 3,219 documents, 3,048 after the retirement, four genres, three
languages, 60 rubrics. **A rubric is a code without a name, and each lives in one genre**; a rubric has 30 documents
at the median, 11 to 210. The recorded run: 44,187 chunks, 1,193 topics, 63 communities, 20 domains; the largest
community holds 0.10 of the topics, where on version 1 five communities held 0.74 to 0.84 of the corpus. A fresh load
from the card gave 1,277 topics, 65 communities and 29 domains, in 22 minutes with 51 to settle. The recorded run kept
no count of chunks by document and community, and a scope has no clause by document, so the reading needs a served
corpus and the statement `LABELS` of `tools/compose/lifelong.py`.

**8. The prototype** (`a5g/a5g.5-prototype`, 653 lines over `develop`): `ig_agent/planning.py` (136 lines), four hooks
of the loop, the keys `places`, `leads`, `late`, `marked`, and the tools `openings.py` and `records.py`.
`tools/agent/places.py` is already in `develop` (#494). In A5G no form changed the first step of either model; 10 of
the 12 places shown then had three terms and no title.

**9. Descriptions in advance.** The shipped `summary` profile writes the domains (`prewarm.levels` is `[2]`); a
community is described when asked. A profile is registered through `POST /v1/profiles` and bound through `PUT
/v1/corpora/{corpus}`, as `ready.py` does for the analytics one, so a stand can describe level 1 in advance without a
change to the repository.

## Packages

Five tasks, each an issue, a branch `a5h/a5h.<n>-<slug>` and a PR into `develop`, built on one another. A5H.1 and
A5H.2 share no file, so the tool and the questions of A5H.2 are written while A5H.1 is built; **the lifelong corpus is
loaded only after the last pass of A5H.1's gate**, so that the load does not weigh on the database and the embedder
while a turn is timed.

| Step | Task | Issue | Kind | Needs |
|---|---|---|---|---|
| A5H.0 | The plan in the repository, the roadmap rows, the milestone | #497 | documents | — |
| A5H.1 | A clean base: version 3 of the system text without the plan, and the three faults | #498 | code and a gate | A5H.0 |
| A5H.2 | Whether the map of the lifelong corpus can place a subject, without a model | #499 | a tool and a reading | A5H.0 |
| A5H.3 | Agent cases version 2, the questions over the lifelong corpus, the first reading | #489 | code and a reading | A5H.1, A5H.2 |
| A5H.4 | The places as a profile option, off against on; the report and the documents | #500 | a measurement, code only if it holds | A5H.3 |

### A5H.0. Set-up

`docs/plans/agent-map-and-cases.md` (this plan); a row «A5H» in `docs/agent/06-roadmap.md` between «A5G» and «A6»;
`docs/ssd/12-implementation-roadmap.md` §2 and §3; the line of `AGENTS.md` that names the last plan. The milestone,
the epic, the issues; #489 gets its new first line and scope.

### A5H.1. A clean base

**Version 3 of the system text** (`prompt.py`, `profile.py`). `SYSTEM[3]` is version 2 with the clause of the plan
taken out of that one paragraph, and `Prompt.version` takes 3. Versions 1 and 2 are not edited.

**An empty plan is not shown** (`workspace.py`, `opening.py`, `loop.py`). One predicate, the page's rule in Python: a
plan in which no line stands but headings. Neither `opening.kept` nor `Workspace.index` is given the version today,
and `index` has three callers, two of them with no profile at hand (the `notes` tool's own view of `index.md`, and the
bundle that the API makes). So **the workspace is told once, where the loop makes it** (`loop.py`, the one line that
calls `workspace.Workspace`, from `profile.prompt.version`), whether a plan without a line is shown. `Workspace.index`
asks it for the row, and `kept` reads the plan through a method of the workspace in place of `notes.notes[PLAN].body`;
a part without text is already left out (`opening.part`). `kept`, `opening`, `reopening` and `closing` keep their
arguments, and `loop.py` changes in that one call. The workspace that the API makes for the bundle keeps today's
default.

The note itself stays: a model that writes one is shown it as today, and the places of A5H.4 are kept in it. The
`notes` tool still names `plan.md` as a path. Under versions 1 and 2 an opening and the index are as today.

**`AND` and brackets in `search`** (`catalogue.things`, about twenty lines; `itertools.product` and `zip_longest` are
imported). A query that holds a standalone `AND` is read by the usual precedence, brackets first, then `AND`, then
`OR`, and each conjunction becomes one thing, its words joined: `a OR b OR c AND (x OR y)` gives `a`, `b`, `c x`, `c
y`. **A phrase in quotes is one token**, kept whole with its quotes whatever stands in it. Words that stand beside a
bracket, before it or after it, are joined to it as by `AND`: `w (a OR b)` and `(a OR b) w` both give `a w` and `b w`
in the order written, so a word after a bracket is neither lost nor tied to the last alternative alone. A bracket that
does not close is read as text. The cap of twelve things and `not_looked_for` stay; where a query gives more, the
things are taken in turn from each alternative at the top, so that a long first alternative does not push the others
out. **A query without a standalone `AND` takes today's path, to the byte.** A conjunction is a ranking and not a
filter, as every search of the tool is; the tool's definition does not change.

**The line that sends a draft on** (`prompt.UNFINISHED`). It says that the draft is kept and what is still left, and
no longer that something was not taken. The candidate: «Your draft is kept. Before it goes to the reader, this is
still left: … Call the tools for it now. Where none of it can bear on the question, write your whole answer again.»
The same for every question; fixed in the issue before a model is asked.

**The draft is the model's own** (`prompt.WHOLE`). One sentence more: the reader has not seen the draft, so the answer
does not speak of one.

**The readers** (`tools/agent`). `agent_gate.counted` gains three counts: searches written with an `AND`; replies that
follow the line and call no tool; answers that speak of a draft. `passes.py` gains one rule, **no loss by group**: for
profiles, lists and chains and for sweeps and overviews it fails only when the later build is behind on more questions
than ahead (`score.ahead` over `together`) and its mean is lower by more than what the passes of one build differ by,
the larger `apart` of the two builds. **Rules 3 and 4 no longer set the exit code**: today `main` adds `previews` and
`no_loss` whenever an earlier build is given and exits 1 if either fails, and rule 3, a fall by half, cannot hold
against #488. They stay in the table and in `run.json`, marked as printed; the new rule is the one of no loss that
decides. `design.json` gets package `A5H` and its cap.

**Tests.** The five shapes of measurement 2 and a bracket that does not close; a word before a bracket and a word
after one, each joined to every alternative in it; a quoted phrase of several words, and one that holds an `OR` and a
bracket, stay whole; a query of two alternatives that gives twenty things looks for both within the twelve; a query
without `AND` gives the things of today; under version 2 an opening and the index are unchanged to the byte, and under
3 they hold no plan until a line stands in it and then hold it, in the tool's view of `index.md` as well; the bundle
is unchanged; no request passes a window under the three profiles (`unfit`); the new rule on made-up records, with a
mutant for each of its two conditions; `passes.py` exits 0 where only rule 3 or 4 fails. Outside the repository: the
1,193 recorded queries without `AND` give the same things as today.

**The gate, each model.** Version 1's `test-cases` on the stand of #488, three passes of the new build against the
three recorded ones, the baselines once, and the four wide questions of `wide-test` once. **Each under the window that
#488 recorded** (`run.json`): the passes of the 76 with the corpus bound to `window-200k` of version 3, then
`wide-test` with it bound to `window-64k` of version 3. Before the build is asked, the three counts are read again
from #488's own passes and written into the issue.

| # | Rule | Read by | Holds when |
|---|---|---|---|
| C1 | what the gates held still holds | `passes.py`, rules 1, 2 and 5.1 to 5.6 | no rule that held in #488 fails: all of them on the open model, all but «1 newest first» on Haiku, where no fewer than the recorded 6 of 8 lead with the newest value. Rules 3 and 4 are printed and decide nothing (measurement 4) |
| C2 | no loss | the new rule | it holds for both groups |
| C3 | short questions | `passes.py`, by the majority of passes | one fact and follow-ups (16): no more than one fact fewer than #488 |
| C4 | the price | `apart` | USD of the three passes at most #488's times the larger ratio between the passes of one build; no more turns end at a budget than in #488, plus one |
| F1 | `AND` is read | the count, and `wide-test` | no thing of a search holds an `AND` or half a bracket. What the open model reads of the 99 planted things of the wide questions is printed against the recorded 20, and decides nothing: four questions |
| F2 | the line is not taken for a refusal | the count, each reply read by eye | the open model's share falls to half of #488's or less; Haiku's count does not rise by more than one; of the turns sent on, no fewer than in #488 call a tool after it, less two |
| F3 | no answer speaks of a draft | the count, read by eye | Haiku's count falls to a quarter of #488's or less; the open model's does not rise by more than one |

**The decision.** The three shipped profiles take `prompt.version` 3 when C1 to C4 hold on both models; otherwise
version 3 stays a version that a profile may name, and the report says where it missed. `AND` stays when its tests, C1
to C4 and F1 hold: it mends a query that the tool cut wrongly and needs no gain, but a live query that still leaves an
`AND` in a thing takes it out. Either line stays only when its own rule holds; what misses is taken out before the PR,
and the PR says that the build that was gated held it. No pass is asked again for that. **What the merged build holds
of the four changes is written into the report and the log**, and every later reading is of that build: the arm «off»
of A5H.3 and A5H.4 is whatever merged, named by its commit in `run.json`.

### A5H.2. The map of the lifelong corpus, without a model

**The stand.** The lifelong set is loaded on the milestone's stand from the card's records, with the retirement.

**The questions.** 18, in English and Ukrainian: 12 about one rubric, three of each genre, and 6 over rubrics of two
or three genres, which is what «several domains» can mean where a rubric lives in one genre. A rubric has no name of
its own, so **a question is written by hand from the documents that carry its code**: their titles in the manifest and
their texts, read for what they have in common. The codes of each question are fixed first, the wording after.

They serve twice: here as queries, in A5H.3 as the agent's questions. Their texts carry the corpus's words, so they
lie beside the ignored set; the repository gets `evals/suites/lifelong-places/questions.json` with each question's id,
language, rubric codes and the SHA-256 of its text.

**The tool** (`tools/agent/places.py`). A second source of the truth beside the planted one: a question's passages are
the current chunks of the documents of its rubrics, by the manifest and the `current` part of `LABELS`. One way more
is printed, **oracle**: the five communities that hold the most of those chunks, which is what any ranking could
reach. The ways of today stay: `ranked`, `passages`, `largest`, `topics`. Two readings more, for A5H.3: **the shape of
a subject**, the shares of a question's chunks in its first, second and third community and outside the five, by the
oracle; and **what is found without the map**, the share of them that the 20 passages of an opening and one search by
the question's own words hold.

**One share on both corpora.** Today `places.share` counts planted sentences. Here a question's passages are every
current chunk of its documents, and that is the share which A5H.3 reads again on version 2, where a subject's
documents are the papers that hold its planted sentences. So the shape is measured and copied as one thing.

| # | Rule | Holds when |
|---|---|---|
| S0a, the map has places | by the oracle, at the median of the 18, five communities hold at least half of a question's chunks and at least twice their share of the corpus |
| S0b, the tools find them | the better of `ranked` and `passages` reaches the same two numbers at the median, and is above `largest` on more questions than below with p under 0.05 by `score.ahead`: 13 of the 18 where none ties |

Half is A5G's bound. Twice the corpus's share is new: on version 1 the rule held by the letter while five communities
held as much of anything. **The way that holds S0b here is the primer**: it is the way by which `dev-cases-2` is
accepted and by which A5H.4 shows the places, and where both hold it is the one with the greater share at the median.
The level of the topics is printed for the open question TQ-6 and decides nothing. **Without S0b the experiment is not
asked**, and the milestone ends with A5H.3.

### A5H.3. Agent cases version 2 (#489)

**New corpora beside the old.** `dev-cases-2` and `test-cases-2` with seeds of their own, 800 documents each, under
`evals/demos/agent-cases-2-dev` and `evals/suites/agent-cases-2` with a `long.json` and `SHA256SUMS` of their own.
Each change is an option of the corpus's entry in `design.json`, and a new sentence form stands under a key that only
such a corpus reads, so version 1 is written again to the byte by the test that guards it.

| What | In version 2 |
|---|---|
| bare Ukrainian organization names | every one is written with a kind noun in its case, the name's own words after it |
| members tied over two sentences | both kinds stay; the truth marks each member's tie; the scorer counts them apart, and a rule reads the members tied within one sentence |
| few sentence forms | at least eight forms where a family has fewer |
| sentences laid over the trades at random | a paper keeps to one topic of its trade; a subject of no name is planted in the papers of two or three topics of two trades and outside them, its papers divided **in the shares that A5H.2 measured for a rubric of the lifelong corpus**: its first, second and third community and what lies outside the five. No share is set by hand, so the larger and the smaller place of a subject differ as they do on a real map; two things of one name stand in different trades |
| the wide questions | `long.json` of version 2 holds the lists of version 1 for named things, whose ids stay, and four lists by subject for each corpus, of three sweeps of no name and an overview as today. Sweeps 1 to 4 are by type, 5 to 16 by subject, 17 to 20 by question, odd ids in English and even in Ukrainian. English: `sweep-5`, `sweep-9`, `sweep-17`, `overview-1`; and `sweep-7`, `sweep-11`, `sweep-19`, `overview-3`. Ukrainian: `sweep-6`, `sweep-10`, `sweep-18`, `overview-2`; and `sweep-8`, `sweep-12`, `sweep-20`, `overview-4`. `tests/test_agent_long.py` holds each list to the truth's ids, forms and languages |
| too few questions of no name | 20 sweeps in place of 10, 16 of them of no name, eight in each language: 12 by subject, the form of 26 items in which both models are far from whole today, and 4 by question, of 7 items, which Haiku answers whole. The other families as in version 1: 86 questions |
| a continuation that asks a plain fact | each list's papers hold one plain fact that no question of the gate asks, and `long.json` lists the continuations. Nothing asks them in this milestone |
| a topic of an overview told in other words | the truth knows each paper's topic, so a topic counts when the answer names it or cites a passage of one of its papers |
| a comparison that begins with another machine's value; a member named with a caveat | two fixes of `score.py`, each with a test made of the answer's form. They hold for version 1 too: its published numbers are read again from the recorded passes, and the report and the cards show both |

**Before it is shaped.** Why two sweeps by subject of version 1 stop at 6 and 11 of 26 on both models is read from the
truth and `where.json`, without a model: which items every pass missed, in which sentence form, and whether a search
by the question's own words returns them. Version 2 keeps what makes a subject hard to find by its words, and the
report says what that is.

**Acceptance of the dev corpus, without a model, in this order.** `ready.py check` holds; 160 of 160 Ukrainian
organization names carry a kind word, and the share of names linked to an entity is at least the design's 0.8; by
`places.py`, on the 16 sweeps of no name, by the primer that A5H.2 chose:

- **S0b on a subject's chunks**: every current chunk of the papers that hold its planted sentences, the share that
  A5H.2 read on the lifelong corpus. The two numbers at the median, above `largest` on at least 12 of the 16 where
  none ties, and the share outside the five communities within 0.10 of the lifelong median;
- **S0b on its planted sentences**, as `places.share` counts today: the same two numbers. A paper's planted sentence
  can lie in another community than most of its chunks, and an answer needs the sentence;
- **room**, on the planted sentences, at the median: `without <= 0.50` and `places >= without + 0.25`, where `without`
  is the share that the opening's passages and one search by the question's words hold, and `places` the share that
  the five places hold. Without it both arms find the same items, and no comparison could show a gain.

The seed and the analytics values may change in three rounds at most, each printed, on dev alone; the shares of a
subject stay those of the lifelong corpus. The test corpus is generated once, with the accepted options; its reading
is printed and tunes nothing. **If dev does not reach all three in three rounds, version 2 is frozen as it stands and
the experiment is not asked.**

**The questions over the lifelong corpus.** The 18 of A5H.2, asked by the gate's runner under `window-64k`. A new
function of `score.py` reads what an answer cites against the labels. **Its measure is one: the documents of the
question's rubrics that the answer cites**, counted once each. Two numbers are printed beside it and decide nothing by
themselves: the rubrics of the question that it cites, and the share of its citations that lie in them. That is where
the agent looked and not whether it is right, and the report says so.

**Before the first reading.** If S0b held on the lifelong corpus and S0b with room on `dev-cases-2`, which are the two
that decide (the test corpus tunes nothing), the communities of all three corpora are described in advance, by a
`summary` profile of the stand with `prewarm.levels` `[1, 2]`, written once by the open model and read by both: about
0.5 USD, paid here. Every reading of version 2 and of the lifelong corpus is then of one state, in both arms.
`run.json` keeps the bindings.

**The first reading, each model**, on the build of A5H.1: one pass of the 86 of `test-cases-2` with both baselines
under `window-200k`, its four wide questions by subject under `window-64k`, and the 18 of the lifelong corpus under
`window-64k`, as every later pass of either arm. 20 answers of each model over version 2 and 10 over the lifelong
corpus are read by eye against the scorer; each disagreement is listed with what was changed. It is the arm «off» of
A5H.4. `evals/README.md` gets the suite's rows and both models' cost, time and result.

**Room, read from it.** For each model, the sweeps of no name that «off» leaves below 0.9 are counted. A model with
fewer than 8 of the 16 is not asked for a gain in A5H.4: too few of its pairs could differ, as with Haiku on version
1. If the other model goes on, it is still asked pass 1 of «on», so that P2 to P6 are read on both.

### A5H.4. The places as a profile option

Asked only if S0b held on the lifelong corpus and S0b with room on `dev-cases-2`, and of a model only if the first
reading left it room. The prototype is brought onto the clean base on its own branch. What differs from A5G's attempt:
a subject has a place, and each place has a title.

**What the block says.** The places stand beside what the opening listed, as where most of the subject lies and what
to look into first; its line says that what lies outside them is found as before, by a search of the whole corpus. No
place is called the whole of a subject, and the loop narrows no call by itself. The same line for every question.

**Which places are shown.** Those of the primer that A5H.2 chose. The prototype knows one way: a `facet` by community
over the passages nearest to the question (`planning.asked`), which is `passages`. If the primer is `ranked`, the hook
asks `find_nodes` with the question at `level` 1 instead, as `places.py` does, and the block's first line says so;
that change is made on the branch before the screen. A way that S0b did not choose is not shown in any form.

**Where the code goes.** The prototype puts `loop.py` at 1,006 lines, over the bound of 1,000, where `develop` has
960. So the finding of the places and the state they need move into `planning.py`, and `loop.py` keeps a call at each
     moment it already has and nothing else of them: it stays under 1,000 lines on the branch as well, before any
     reading is asked from it.

**The screen of the first step**, without a whole turn: the opening of the 16 sweeps of no name and of six questions
of one fact of `dev-cases-2`, and of the 18 of the lifelong corpus, the first reply asked once in each form
(`openings.py`). Forms: `today`; `places`, the lines and five titled places. One more round at most, of forms named
here: `three`, three places; `late`, the places at the end of the first listing, where the first two replies are read.
Every form asked is printed with its counts.

- Holds for a model when, in one form: of the 16, at least 8 first replies go into a shown place (a scope `in` it, a
  `describe` of it, or `map` under it) and at least five more than under `today`; of the 18, at least 9 and at least
  five more than under `today`; of the six of one fact, at least five make no map call of their own.
- Half, and not the 7 of 10 of A5G: where the opening's passages already hold what is asked, to read them is the right
  first step, and a model that goes to the map on the other half is using it. Five more than `today` is what shuts out
  the answer of A5G, where no form moved either model.
- A model for which no form holds is not asked for a gain; if a form holds for the other, it is asked pass 1 of «on»
  in that form, for P2 to P6. If none holds for either, the experiment ends here.

**The comparison**, `test-cases-2` and the lifelong corpus, the arm «on» being the screen's form:

1. **Pass 1 of «on»**: what the first reading asked. Then a stop that was set beforehand. The comparison goes on only
   if the places are used (of the 16, at least 8 turns read in a shown place or describe one), «on» is ahead on at
   least as many of the 16 as behind, and of the questions of one fact and the follow-ups it states no more than one
   fact fewer, with no more calls of the model a turn at the median. A stop for no effect cannot make a gain out of
   chance; the passes are three and no more whatever they show.
2. **Passes 2 and 3 of both arms**: the 16 sweeps of no name and the four overviews.

| # | Rule, each model | Holds when |
|---|---|---|
| P1, a gain | of the 16 sweeps of no name, by each question's median over three passes, the mean recall of «on» is above that of «off» with p under 0.05 by the exact paired test (below). The sign test, overviews and the wide questions by subject are printed |
| P2, no loss where a thing is named | profiles, lists by the members tied within one sentence, and chains (26), one pass: fails only when «on» is behind on more questions than ahead with p under 0.05. Version 2 has no spread of its own yet, so the sign test stands in for a bound; a smaller loss it cannot tell |
| P3, short questions | one fact and follow-ups (16): no more than one fact fewer; comparisons (20): no more than one fewer right; grounded answers: no more than one fewer |
| P4, the price | USD of the 16 over three passes at most «off» times the larger ratio between the passes of one arm; no more turns end at a budget, plus one; what the loop adds to a context is bounded by a test |
| P5, the real map | the lifelong corpus, one pass, by the documents of a question's rubrics that an answer cites: «on» is not behind on more of the 18 than ahead with p under 0.05 (`score.ahead`), and the share of its citations that lie in the rubrics is not lower by more than 0.10 at the mean. It can stop the key and cannot carry it |
| P6, the places are sound | every place that the loop names is a node that the session was given |

**How P1 is read, and what it can show.** The sign test counts on how many questions an arm is ahead and not by how
much, and it has little left where an arm answers some questions whole. So P1 is read by the exact paired test of the
mean: the 16 differences with every one of the 65,536 assignments of signs, one-sided, a new function of `score.py`
beside `ahead`. Recall is a count out of 26 or 7, so a difference is often exactly nought and many assignments give
the very sum that was seen: p is the share of assignments whose sum is **at least** the one seen, counted over
fractions as `score.share` gives them, so that no tolerance is needed. All differences nought gives 1; one above
nought and fifteen noughts gives 0.5; sixteen above nought gives 1 of 65,536. By a simulation with the noise that #488
recorded between passes of one turn (about 0.10 of recall on Haiku and 0.20 on the open model), 16 questions and three
passes:

| True gain in recall | the exact paired test | the sign test |
|---|---|---|
| none | 0.05 | 0.03 |
| 0.06 on Haiku | 0.53 | 0.39 |
| 0.08 on the open model | 0.37 | 0.23 |
| 0.12 on the open model | 0.68 | 0.49 |
| 0.15 on the open model | 0.85 | 0.67 |

So the comparison can show a gain of 0.12 to 0.15 on the open model, and mostly not a smaller one. A gain of 0.06 and
0.08 would pass the sign test on both models at once in about one run of ten, which is why the rule no longer asks it.

**The decision.**

- **A gain on both models**, P2 to P6 holding on both: `context.places` is built into `develop`, off by default.
- **A gain on one model**, while on the other P2 to P6 hold and on the 16 «on» is not behind on more questions than
  ahead with p under 0.05: built the same way, and the report says for which model it was shown. That is A5G's rule
  for a candidate that holds on one model. Two models read at 0.05 each give a change without effect about one chance
  in ten to show on one of them; what that buys is a key that stays off.
- **Otherwise** nothing is merged, the branch is kept, and the report says what was shown.

What is built: `ig_agent/planning.py`; in `loop.py` the calls of the one form that was asked; in `profile.py` one key
of `Context`, `places`, the number of places shown, 0 by default, beside `rewrite` and `look_on`, and `late` only if
that is the form that was asked. The prototype's `leads` and `marked` are not brought over: the lines belong to
`places`, and every place has a title. The shipped profiles do not change. To switch the key on in them is not a part
of this milestone: it needs a reading of the conversations, about 3 USD, and the owner's word. One test over the two
models' 32 pairs together is not used: the same 16 questions asked of two models are not 32 independent pairs.

**The report and the documents**, in this PR: `docs/reports/agent-map-and-cases.md`, a section for each task, each
with the two models side by side, the tools that were used and what the passes differ by. `docs/agent` 01 (TQ-6: what
was measured on a real map and what stays open), 04 §7.2 (version 3) and §3.1 (the key, if built), 06;
`docs/ssd/services/13-agent-ssd.md`; the traceability matrix; `evals/README.md`; `README.md`; the roadmap's status.

## Spend

| Reading | open model, USD | Haiku, USD |
|---|---|---|
| A5H.1: three passes of the 76, the baselines, `wide-test` | 5.3 | 3.1 |
| A5H.2: none asked; the stand writes the domains' descriptions | 0.2 | — |
| A5H.3: one pass of the 86 with baselines and four wide questions; the 18 of the lifelong corpus | 3.3 | 2.3 |
| A5H.3, only if the experiment is to be asked: the communities described in advance, three corpora | 0.5 | — |
| A5H.4: the screen of the first step | 0.3 | 0.2 |
| A5H.4: pass 1 of «on», with the 18 | 3.0 | 2.2 |
| A5H.4: passes 2 and 3 of both arms, 20 questions | 2.1 | 2.0 |

| Path | USD | Left under the cap |
|---|---|---|
| S0b or room does not hold without a model: the clean base, version 2 and its first reading | 14.2 | 15.8 |
| the screen holds for neither model | 15.2 | 14.8 |
| the stop after pass 1 | 20.4 | 9.6 |
| the whole comparison on one model, pass 1 of «on» on the other | 22.4 | 7.6 |
| the whole comparison on both models | 24.5 | 5.5 |

What is left is for the open model's price, which differs 1.7 times between passes of one build, and not for asking a
group again. A group that misses its rule is reported as missed, and the owner decides. No conversation of 24 is asked
in this milestone.

## Verification

- **Every PR:** `uv run python scripts/check.py` with the database tests; a hand-made mutant for each new rule; the
  independent review of the diff; the diff and the PR text searched for private and topic words.
- **A5H.1:** the tests above; the 1,193 recorded queries; the stand built from the branch, a turn on each profile on
  the stub stack; then the gate, read by `passes.py` and `long.py read` from the runs' folders alone.
- **A5H.2:** `places.py` on the served corpus, run twice with the same numbers; its truth held to the manifest's own
  counts; the questions' hashes checked against the file.
- **A5H.3:** `SHA256SUMS` of version 1 unchanged and of version 2 written; `test_agent_planted.py` regenerates all
  four committed corpora; `ready.py check` and `places.py` on both new corpora; an answer made of the truth scores 1
  on every question of version 2 and an empty one 0; version 1's numbers before and after the scorer's fixes.
- **A5H.4:** every form of the screen kept with its replies; the exact paired test held to cases worked by hand (all
  differences nought: 1; one above nought and fifteen noughts: 0.5; sixteen above nought: 1 of 65,536) and to the sign
  test where every difference is of one size, with a mutant that counts a sum only when it is greater; the rules read
  by `passes.py` and `agent_gate.py read` from the runs' folders alone; if the key is built, with it off a turn's
  transcript is the same to the byte.
- **End to end:** the stand from the head of the chain, both providers in turn, the suites by their cards' commands.

## Risks

| Risk | Answer |
|---|---|
| Four changes share one gate, and a loss cannot be laid on one of them | each has a count of its own; a loss is reported with the family it shows in and the counts; one more pass with a change taken out is about 2.6 USD and the owner's decision |
| A line is taken out after the gate, so the merged build is not the gated one | said in the PR; the line returns to the wording that #488 was asked under |
| `AND` read where it is a word | it is read as `OR` is today, standing alone between words; the two sides then join into one thing, which is the query without that word |
| A conjunction divides `k` among more things | the cap of twelve and `not_looked_for` hold as today; C4 reads the price |
| Version 2 is shaped until the map likes it | a subject's shares come from the lifelong corpus and none is set by hand; three rounds of the seed and the analytics values, on dev alone, all printed; the test corpus is generated once and tunes nothing; the lifelong corpus is the reading that was not shaped |
| «On» looks only into the places and loses what lies outside them, while «off» already finds most | the block's line keeps the search of the whole corpus; room is read twice before the comparison is paid, without a model on dev and from the first reading on test |
| A true gain is missed | the exact paired test in place of the sign test; a gain on one model builds the key; the table says what gain can be shown. A gain under 0.10 would need 24 questions or five passes, about 3 to 4 USD more, and is left to the owner |
| The map of a made-up corpus does not group by topic | acceptance is a measurement, with a stop; then version 2 is still frozen with its other mends, and only the experiment is lost |
| What an answer cites is not what it gets right | said wherever the number stands; it stops the key and cannot carry it |
| The stop after pass 1 reads the test corpus | it stops for no effect alone; the number of passes is fixed |
| One pass cannot show a small loss on named things | said in P2; the conversations and a spread of version 2 are named as what switching the key on still needs |
| Descriptions written by one model serve both | both arms of a model read the same ones, so the pair is fair; `run.json` keeps the profile |
| The remote model servers are not reachable when the lifelong corpus is loaded | the load waits; no other model is used; A5H.1 does not need them |
| Haiku's prompts past 100,000 tokens cost five times | the lifelong corpus is asked under `window-64k`; the runner prices each call and holds the cap |

## Left out

- The record after a turn (`context.record`): the study found no fact for it to gain. Version 2 plants what a later
  study of it needs.
- The plan note taken out of the workspace and of the `notes` tool: twelve places of `workspace.py`, and the places of
  A5H.4 are kept in it.
- Conversations of 24 and continuations: the change of A5H.1 takes out text that 98 of 100 turns never filled, and the
  six follow-ups, asked three times, are its reading over two turns.
- `context.places` switched on in the shipped profiles.
- Two shapes of #489, into a follow-up issue (#501): what several communities together do not cover, which needs a
  truth of what is absent; a list that knows it is incomplete.
- A strict filter for a conjunction; `NOT`, which no recorded query holds; lower-case «and», which is a word.
- 24 sweeps of no name, or five passes: either lifts what the comparison can show by about 0.15 of chance at 0.08 to
  0.12 of gain, for 3 to 4 USD that the cap does not hold beside the open model's price.
- A split of a subject between its places that is set by hand so that the larger hides the smaller.
- Version 2's own spread from three whole passes of one build: about 6 USD, the first thing a later gate on it needs.
- Sonnet. Live readings under `window-32k`. The level of the topics as a primer. The places coloured on the map.
