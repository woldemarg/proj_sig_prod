# A5 follow-up: newest value first, previews around the match, both proven in Ukrainian

The plan of the milestone "A5 follow-up" (epic #441, issues #442 to #445), approved by the owner on 2026-12-26.

**Built.** The gate was read on 2026-12-27 on the open model of package 3 alone, and its five rules hold
([report](../reports/agent-service.md#results-2026-12-27)). Two faults that its records showed, of `read` and of the
loop, are mended after it and outside its rules. 28.9 USD were spent. Left for later: the two
models of A5, asked by the same rules.

## Context

The agent milestone (A5) passed its gate and left two known weaknesses:

1. **Dated differences.** When two documents give different values with different dates, the agent reports both as a
   disagreement. In none of the 32 stored answers to dated questions does it open with the newest value.
2. **Previews.** Search and the listing of passages show the first 200 characters of a passage. The agent skips a
   passage whose match stands later. On Haiku this explains 67 of the 182 missed items.

The gate also said little about Ukrainian: about a third of its questions are Ukrainian (one of the four dated ones),
all names stand in one unchanged form, and no result is read by language.

**Outcome.** The agent opens with the newest dated value and gives the earlier one as earlier, without claiming a
replacement that no text states. A preview shows the part of the passage that matched. Every rule of the new gate that
can be is read for Ukrainian on its own, on texts whose names change by case.

## What the approval allows

| Item | Approved |
|---|---|
| Models | Haiku 5.5 for tuning and the gate; Sonnet 5.5 for one control pass. No other |
| Spend | about 13 USD expected, **cap 20 USD**, enforced by the gate's runner. Synthetic texts only |
| Real Ukrainian text, no model | a copy of the lifelong demonstration's database, read and not written. Only counts leave it |
| Start | A5 whole on `develop`, as it is since 2026-12-26 (7e6c09b) |

The owner merges every pull request.

**Changed by the owner on 2026-12-26:** the two models cannot be asked for now, so the tuning and the gate
are planned on the open model of package 3 alone. The cap stays 20 USD and may go up to 30 where needed; before 20 is
passed it is said. Haiku 5.5 and Sonnet 5.5 are to confirm the gate later, on a budget of its own.

Decided by the owner the same day, on A5's measurements: the model of the route `agent` is `claude-haiku-5-5` (AG-9),
and focused questions stay with the agent.

## Measured for this plan (read-only, no model)

- **Replaying the stored listings:** a cut around the match shows 65 of Haiku's 67 lost items (14 of 16 for Ukrainian
  questions, 51 of 51 for English). On Sonnet it shows 16 of 27. This is an upper bound: shown is not yet stated.
- **Today's corpora cannot prove Ukrainian previews.** They hold no name in another case, so matching by word form
  changed nothing there.
- **The lemmatiser is weak on names it does not know**, so a second rule is needed: a shared beginning. Of three
  variants tried on 43 case forms, "five letters shared, endings of at most four" is the best: 43 of 43 right, against
  28 by lemma alone, and it joins the fewest unrelated words of the variants that reach 42 or more (57 pairs for 400
  words). It still joins some, so it may only choose where to cut, never find or count. **It is for Cyrillic words
  only:** in the replay it leaves the 65 of 67 as they are, and applied to Latin words too it loses one.
- **The entity service joins names by the same lemmas.** Only 35 % of invented Ukrainian names keep one lemma through
  five cases. A name that does not becomes several entities.
- **Common nouns do not need the second rule:** 33 of 35 case forms tried keep their lemma.
- **How strictly "newest first" is read matters.** Read over the answer's opening, the 32 old dated answers pass 0
  times. Read over the first sentence or list item that holds a value, they pass 10 times, though they call the values a
  disagreement. Only the first reading tells the old behaviour from the new.
- Cutting in Python is cheap: 100 Ukrainian passages take 100 ms cold, 19 ms warm.
- The new instruction, as drafted below, takes about 134 tokens more in `window-32k`, which has 2 to spare, and 106 in
  `window-64k`, which has 193.

## Packages

Four issues (Ukrainian), four branches, four PRs (English) into `develop`. **1 and 2 need nothing of each other and run
side by side; 3 needs both, 4 needs 3.** No migration, no new dependency, no new setting.

**No stand is updated from `develop` between the merges of 1 and 3.** Version 1 of the instruction says that a listing
shows how a passage begins, which package 1 makes untrue, and version 1 may not be edited.

### 1. Previews around the match (`navigation`)

- **New module `services/navigation/src/ig_navigation/preview.py`** (`api.py` is at 836 of 1,000 lines): a pure function
  from passages and their words to previews, and one helper that reads the names of given entities (`entities_v1`,
  `forms_v1`).
  - **An item of a `text` clause** matches as the index matches it: any word that begins with it, whatever its length,
    and a designation as it is written.
  - **A Cyrillic word of the query or of an entity's name** matches by equal `lemma`, or else by five shared letters
    with endings of at most four. **A Latin word** matches by equality without letter case; `lemma` is not called on it.
    Reuse `WORD`, `CYRILLIC`, `lemma`, `plain` of `libs/ig_common/src/ig_common/forms.py`.
  - A matched word weighs by its rarity among the listed passages, so common words do not choose the place.
  - The window is the best 200 characters, cut between words, with `…` at an end that was cut.
  - **No match, or nothing to match by: the first 200 characters, as today.**
- **Which words:** the query; the `text` items; the names and forms of entities named by `mentions`; **for a `bridge`
  result, also those of the entities it came `via`**, for that result alone. Never those under `not`.
- **`Compiled` stays as it is.** The `text` items come from the request's scope through the existing `scope.leaves`, the
  entities' ids from `Compiled.named`, which already leaves out `not` and follows merged entities. Names are read only
  in a search and in a listing by `chunk`; the other facets run nothing new.
- `search.py` `SNIPPETS` and `facet.py` `SHOWN["chunk"]` return the page's texts; the cut is made in Python.
- `services/agent/src/ig_agent/catalogue.py` speaks of the first 200 characters twice, in `Search` and in `Facet.by`;
  both are reworded here, with the change they describe, and no longer than today: `window-32k` is sent the first.
- Contract and docs: `navigation.openapi.yaml` (two descriptions), 07 §7.3 and §7.6, 13 §7, the Toolset (TQ-11 closed).
- **Model-free rules, committed before the replay:** on the stored gate listings at least 60 of the 67 items are shown.
  On the real text, over 500 sampled links per language, the whole name of the entity stands in the preview in at least
  95 % of cases, with Ukrainian no more than 3 points below English. (Reworded by the owner on 2026-12-26 from "holds a
  mention of the entity", which had first been read as the place that the extractor marked; the report has both
  readings.) The report also counts how many links were met by lemma,
  by shared beginning, and by neither: this is where the second rule is proven on real names.

### 2. Ukrainian material and the scorer (`tools/agent`)

- **Two new corpora**, `dev-cases` and `test-cases`, with new seeds in `design.json`. `planted.py` `built()` takes the
  option; **today's `dev` and `test` stay the same byte for byte** (`DIGESTS` in `tests/test_agent_planted.py`), and the
  new ones are pinned beside them.
  - Half of every family's questions are Ukrainian.
  - Ukrainian documents write names in Cyrillic and in several cases (`{x}а`, `{x}ом` in `words/uk.json`); a name is
    drawn again until its forms share one lemma.
  - **Three of the five Ukrainian focused questions take the opposite: a name whose forms do not share a lemma.** They
    need no entity, so the paid gate meets the second rule of the previews too. `ready.py` counts their links apart.
  - Comparison questions grow from 10 to 20: 8 dated, 4 undated, 4 on the present state, and **4 of a new kind,
    `variant`**: two values of different dates that belong to two variants, so the newer replaces nothing.
- **`score.py` gains `led`:** the answer's opening (before the first blank line or list, headings skipped) gives the
  newest value with its date, and no older value comes before it. `dated()` already reads `14 вересня 2025`,
  `14.09.2025` and ISO dates; it is reused as it is.
- **`agent_gate.py`** reads several passes together (rules in package 4) and prints every measure by language too.
- `ready.py` must pass on both corpora (linked names at least 0.8), read for Ukrainian names on their own.

### 3. The instruction, version 2 (`agent`)

- `prompt.py`: `SYSTEM[2]` is version 1 with three paragraphs changed; version 1 stays, since corpora were asked under
  it. The paragraph on notes is not changed. Drafts, to be tuned: **Every profile** is sent the first two:

  > Where several sources speak of one thing, read each and set down what it states, with its document's date and kind.
  > Before you call a difference a contradiction, read both passages again: another variant or another unit may explain
  > it, and then each value stands for its own. Where one thing has values of different dates, give the newest and its
  > date in your first sentence, before any list, then the earlier one, with its date, as what was written before. Say
  > that it was replaced only where a text says so. Say how many documents have no date; give their values side by
  > side, and call none of them current.

  > Look before you read: a listing shows of a passage only the part nearest your words, so state nothing from it but
  > read the passage. Narrow with a scope, and widen it when it holds too little.

  The third is sent only with `facet`, which `window-32k` does not have. It loses its sentence on listings and keeps its
  advice: "Read enough: read whole what may speak of your subject, twenty passages or more at a call; …".

- `profile.py` accepts version 2. In `profiles.json` the three profiles take it; `window-32k` pays with a smaller
  `card_chars` (3,000 to about 2,650; its minimum is 2,000). `unfit` checks the fit of all three.
- A profile is identified by its content, so these are new rows and **no corpus changes its profile by itself**. The
  README says to rebind each corpus when a stand is updated, and how.
- Tuned on `dev-cases` with Haiku, at most four passes, then frozen before `test-cases` is asked. **The first pass runs
  version 1 on the new previews:** it shows what a corpus that is not rebound gets, and parts the effect of the previews
  from that of the instruction.

**Added by the owner on 2026-12-26, while the package was built:** the agent is to serve models of small to medium size
as well as large ones, so its tools are part of this package too. An open model of 26 billion parameters is asked the
questions of dev, on synthetic texts and within the same cap. Its refused and repeated calls say what is changed: each
change is first tried on recorded contexts, and what holds there is confirmed by a full pass. It is also the model that
the instruction is tuned on and that the gate asks, until the two others can be asked (see "What the approval allows").

### 4. The gate, the report, the documents

A deployment of its own, both arms on one database:
**A** = images of `develop` before this follow-up, **B** = the head of the chain. Haiku asks `test-cases` three times
per arm, Sonnet once in arm B. The two baselines are asked once.

**How three passes become one result:**

| Kind of measure | Read as |
|---|---|
| yes or no for a question (`led`, both sources, both dates, newest state, rule 2) | the majority of the three passes |
| recall of a question | the median of the three |
| support, list precision, items missed after a preview | the counts of the three passes added up, then divided |
| grounding, two things of one name mixed up | must hold in **every** pass |

**Rules, as whole numbers in `design.json` and dated in the report before the first paid run:**

| Rule | Passes when |
|---|---|
| 1. Newest first | `led` on at least 7 of 8 dated questions, **and at least 3 of 4 in Ukrainian** |
| 2. No false update | on the 8 undated and variant questions, at most 1 answer calls a value current or replaced |
| 3. Previews | items missed after being seen only as a preview fall by at least half, **in each language** |
| 4. No loss | recall on sweep and profile questions is not below arm A by more than 0.03, **0.05 in each language** |
| 5. The first gate, on arm B | its rules 1 to 4 with their margins unchanged; of the 16 dated, undated and variant differences at least 14 with both sources; at most 2 of 8 dated ones without both dates; at least 3 of 4 states with the newest value and date |

- Rule 2 cannot be read by words alone ("neither can be called current" is right). A word list flags candidates, the
  developer reads every flagged answer and all Ukrainian comparison answers, and the verdicts go into the report as a
  table.
- Sonnet's pass is reported against rules 1 and 2; it does not decide the gate.
- **If a rule fails:** the result is reported as it is, version 2 is not recommended for binding, and the owner decides.
  The previews rest on their own model-free rules.
- Report: a new section in `docs/reports/agent-service.md`. Closed: `docs/agent` 04, 05 §7, 13, the traceability matrix,
  the plan's copy in `docs/plans/`, `AGENTS.md`, the README.
- **Roadmap (`docs/agent/06-roadmap.md`): one row of its own, "A5 follow-up", between A5 and A6.** Not "A5.1", which is
  the name of a work package of A5. A6 stays as it is, unopened.

## Where Ukrainian is tested

| Level | What |
|---|---|
| Unit, previews | case forms of a known word and of an invented name, with a sound change (`-ець`, `-ок`) and a four-letter ending; a stem from a `text` clause with a long tail; three kinds of apostrophe; `й` and `ї` written as two characters; a designation with Cyrillic letters; mixed scripts, with a Latin word that no Cyrillic rule may touch; a Ukrainian query over an English passage (falls back); no cut inside a word |
| Integration, `navigation` | search and passage listing on a real database with inflected Ukrainian passages: by query, by `text`, by `mentions`, and a `bridge` result whose name stands after character 200 |
| Scorer | `led`, `variant` and dates on written Ukrainian answers, right and wrong ones, one with a lead-in line and a list |
| Real text, no model | 500 links from Ukrainian documents of the lifelong copy, by the rule that met each |
| Paid gate | half of all questions; rules 1, 3 and 4 with a Ukrainian threshold of their own; three questions on names the lemmatiser does not join |
| Page | one Ukrainian question in the browser on the stand: the preview in the results and the answer's opening |

## Verification

- **Every PR:** `uv run python scripts/check.py` with the database tests, one hand-made mutant per new rule, an
  independent review of the diff before the PR opens.
- **Package 1 end to end:** through the proxy on the stub stack, a search and a listing whose match stands after
  character 200, in both languages; `tests/test_navigation_search.py` and `test_navigation_facet.py` updated where they
  pin the first 200 characters; the query-plan tests still pass, the names' statement among them.
- **Package 2:** old digests unchanged; `led` gives 0 of 32 on the stored dated answers, as measured; the reading of
  several passes checked on hand-made records, one with a grounding fault in one pass of three.
- **Packages 3 and 4:** a test that the text of each of the three profiles holds the listing rule and the dated rule,
  and that `unfit` passes; a turn on each profile; then the gate above.

## Risks

| Risk | Answer |
|---|---|
| Names in cases are linked below 0.8 by the extractor | seen by `ready.py` before any paid call; use fewer cases, and report the limit |
| "Newest first" is applied to different variants | the `variant` questions and rule 2 |
| Better previews tempt the model to answer from them unread | version 2 forbids it in a paragraph that every profile is sent; the report counts items stated from a passage that was only previewed |
| The preview hides how a document begins | the title, date and kind stand beside each preview already |
| Rare names unknown to the lemmatiser split into several entities in real corpora | not fixed here; the report gives the measured share as a finding for the entity service |
| Four Ukrainian dated questions are few | three passes each; the report gives counts, not percentages |

## Left out

Reading whole documents for rosters (the report's other recommendation), highlighting matches on the page, stemming in
PostgreSQL, a separate route for simple questions, any change to how passages are found or ranked.
