# The agent's clean base, its questions of version 2 and the map in the loop: milestone A5H (epic #496)

The plan is [`docs/plans/agent-map-and-cases.md`](../plans/agent-map-and-cases.md); every rule that is read here was
written there before its first call. Two models are asked: `claude-haiku-5-5`, called Haiku below, and
`google/gemma-4-26b-a4b-it`, the open model. Of the lifelong corpus the report gives counts and codes only: no name,
title or text. What it quotes is of the made-up corpora.

## A clean base (A5H.1, issue #498)

### What was asked

One gate for four changes:

- version 3 of the system text, which does not ask the model to keep `plan.md`, and under which an empty plan is not
  shown;
- `search` reads a query that holds an `AND` and brackets as the model means it;
- the line that sends a draft on says «Your draft is kept. Before it goes to the reader, this is still left», where it
  said «That is not taken as the answer yet»;
- the line that asks for a check of the draft adds that the reader has not seen it.

The 76 questions of `test-cases` were asked three times of each model, on the deployment and under the window of
[#488](agent-service.md#the-gate-of-stored-answers-three-passes-on-two-models-2026-12-29), whose three passes are
«before» here. Plain retrieval was asked once, and so were the four wide questions of `wide-test`. The
open model's plain retrieval ran past its cap on the four overviews, which no rule reads: they were asked again, one to
four times, until each had an answer.

### The rules

Three passes of the 76, and for F1 to F3 the four wide questions as well: 232 turns of each model.

| Rule | Haiku | open model |
|---|---|---|
| C1 what held before holds | yes; «the newest value first», which did not, stays at 6 of 8 | yes, every one |
| C2 no loss: profiles, lists, chains | yes, by the rule: −0.062, where the passes of this build are 0.083 apart; those of the build before were 0.021 | yes: +0.003 |
| C2 no loss: sweeps, overviews | yes: −0.049, where they are 0.084 apart | yes: +0.060 |
| C3 one fact and follow-ups, 16 | yes, 16 as before | yes, at the bound: 15 where it was 16 |
| C4 the price of three passes; turns ended by a budget | yes: 2.60 USD where it was 2.81; none | yes: 4.41 USD where it was 4.81; one, and one before |
| F1 no thing of a search holds an `AND` or half a bracket | yes; it wrote none in 735 searches | yes: none in 574 searches, of which 20 hold an `AND`; before, 92 of 641 did |
| F2 the line is not taken for a refusal; a tool is called after it | **no**: taken so in none of 92 turns, in 2 of 92 before; but 6 turns called no tool where 1 did, and 3 were allowed | yes: taken so in 1 of 108 turns, 4 by the widest reading, in 16 of 101 before; 7 turns called no tool where 9 did, and 11 were allowed |
| F3 no answer speaks of a draft | **no**: 5 answers, 14 before, 3 allowed | yes: none, and none before |

F2's first count is of the first reply after the line, read by eye: whether the model says in its own words that its
answer was not accepted. Of Haiku's turns before the issue counts one; a second was found when this was read again.

Against plain retrieval, whose better form is taken for each family, sweeps, profiles and lists together gain 0.398 on
Haiku and 0.343 on the open model. That is the sweeps and the profiles, ahead on each of the 20 questions. On lists of
one kind the agent is ahead on three questions of ten on either model, level on the other seven on Haiku and behind on
one on the open model.

### The decision

C1 to C4 hold on both models, so the three shipped profiles take version 3 of the system text. F1 holds on both, so the
search keeps its `AND`.

By the plan each of the two lines goes back to its former wording when its own rule fails, and both fail on Haiku.
**They stay all the same, by the owner's decision of 2026-12-29**, taken after Haiku's counts were read and before the
open model's were, and written into the issue at that moment with what the open model had to show:

- the line that sends a draft on stays if the open model holds C1 to C4 and takes it for a refusal less often, without
  its calls of tools after it breaking off. It does: 1 turn of 108 where it was 16 of 101, and 101 turns go on to a tool
  where 92 did;
- the line that asks for a check stays if no more than one answer more of the open model speaks of a draft. None does,
  and on Haiku they fell from 14 to 5.

**What the merged build holds:** all four changes, as they were gated. No line was taken out after the passes. Every
later reading of this milestone is of that build.

### By family

Recall over three passes, before and after (English, Ukrainian):

| Family | Haiku before | after | open model before | after |
|---|---|---|---|---|
| sweeps | 0.81 (0.84, 0.79) | 0.83 (0.82, 0.84) | 0.65 (0.69, 0.62) | 0.78 (0.72, 0.83) |
| profiles | 0.99 (1.00, 0.98) | 1.00 (1.00, 0.99) | 0.88 (0.88, 0.87) | 0.86 (0.89, 0.82) |
| lists of one kind | 0.73 (0.76, 0.70) | 0.71 (0.70, 0.71) | 0.56 (0.77, 0.34) | 0.56 (0.71, 0.41) |
| chains | 0.59 (0.84, 0.33) | 0.48 (0.67, 0.28) | 0.68 (0.80, 0.57) | 0.61 (0.81, 0.42) |
| overviews | 0.88 (1.00, 0.75) | 0.76 (0.69, 0.83) | 0.75 (0.88, 0.62) | 0.71 (0.75, 0.67) |
| one fact | 1.00 (1.00, 1.00) | 1.00 (1.00, 1.00) | 1.00 (1.00, 1.00) | 1.00 (1.00, 1.00) |
| follow-ups | 1.00 (1.00, 1.00) | 1.00 (1.00, 1.00) | 0.94 (1.00, 0.89) | 0.89 (1.00, 0.78) |

Haiku's named things lean down by its chains: 0.26, 0.66 and 0.51 in the three passes, where the build before had 0.53,
0.58 and 0.66. Six questions that differ so much from pass to pass set both the loss and the bound that it is held to.
Its losses are in English, and what it gains is in Ukrainian ([below](#what-haiku-does-less-of)).

What the open model gains is its Ukrainian sweeps. What it loses lies in single questions, as the passes of one build
differ too: one chain of six is at 0.15, 0.15 and 0.00 where it was at 0.55 to 0.80, and in the pass of it that was read
by eye the model read the passage found for each part and not the one beside it, which names its maker; and one
follow-up of six is right in one pass of three, where it was in two. That one asks, in Ukrainian, about «this matter»,
and the model takes another thing's passage, which has the question's very words. It is the follow-up that A5G lost to
the former line; the line is no longer what it stumbles on.

### What Haiku does less of

No rule asks for this; it was read after the gate, because both of Haiku's groups lean down. Over the 40 sweeps,
profiles, lists, chains and overviews, each question's mean of three passes against its mean before, p by random signs,
two-sided:

| A long turn of Haiku | before | after | more on, fewer on | p |
|---|---|---|---|---|
| calls of tools | 15.0 | 13.3 | 12, 27 | 0.008 |
| without `notes` | 14.4 | 13.0 | 14, 23 | 0.03 |
| `notes` | 0.68 | 0.29 | 2, 27 | under 0.001 |
| recall | 0.810 | 0.781 | 11, 15 | 0.25 |
| recall, the 20 in English | 0.877 | 0.798 | 2, 10 | 0.07 |
| recall, the 20 in Ukrainian | 0.743 | 0.763 | 9, 5 | 0.44 |

- **It writes down less of what it finds.** Those are not notes of the plan: of its 97 calls of `notes` before, 93 were
  of findings and four of the plan, and of the 43 now all are of findings. Version 3 asks for them as version 2 did.
  The open model does the same on a smaller scale, 24 of findings before and 11 now.
- **It looks a little less**, over all tools together; no single one falls by more than chance.
- **It no longer asks what a domain is about.** In 8 of its 12 overview turns it had one described, and now in none; one
  turn has a smaller community described.
- **What that costs in recall these passes cannot tell.** The English overviews, 1.00 before and 0.69 now, say less than
  they seem to: a subject counts wherever its word stands, and in five of the six turns before some stood only in a line
  that they had not been read. Held to what an answer tells, the two go from 0.65 to 0.58, by one reading by eye. In the
  Ukrainian two, recall rose while the descriptions went as well.

Of the 232 calls fewer, 211 are fewer before the loop has said a line, so the two lines are not behind those. The text
without the plan is the likeliest reason and not a proven one: the two builds were asked on two days and not in turn.
The open model does not do so: 9.8 calls in a long turn where it made 9.7, and recall 0.712 where it was 0.699
(p 0.60).

### Wide questions

The four of `wide-test`, asked once under a window of 64,000 tokens, print and decide nothing. Two ask of named things,
two by subject, of things that no name tells; of what was planted for them:

| | Haiku before | after | open model before | after |
|---|---|---|---|---|
| named things: read, of 162 | 134 | 132 | 110 | 123 |
| stated of those | 130 | 128 | 84 | 111 |
| by subject: read, of 99 | 67 | 51 | 20 | 39 |
| stated of those | 64 | 45 | 15 | 30 |
| calls of tools, four turns | 159 | 189 | 131 | 155 |
| USD | 0.20 | 0.25 | 0.22 | 0.30 |

The open model reads twice as much of what is asked by subject. It wrote 3 searches with an `AND` here where it wrote
16, so what it gains is not the reading of the word alone. Haiku reads less of the same, in 42 calls where it made 54;
in the two of named things it makes 147 where it made 105, and gives one of the two answers at a budget's end, where
none was. Four questions asked once show no more than a direction.

### The tools

Over the 228 turns of each model's three passes, before and after:

| Tool | Haiku before | after | open model before | after |
|---|---|---|---|---|
| `read` | 765 (30 %) | 709 (31 %) | 720 (39 %) | 709 (40 %) |
| `search`, one a turn the loop's own | 724 (29 %) | 710 (31 %) | 604 (32 %) | 546 (30 %) |
| `find_entities` | 383 (15 %) | 328 (14 %) | 237 (13 %) | 254 (14 %) |
| `facet` | 294 (12 %) | 257 (11 %) | 34 (2 %) | 27 (2 %) |
| `map`, the loop's own first call | 228 (9 %) | 228 (10 %) | 228 (12 %) | 228 (13 %) |
| `notes` | 97 (4 %) | 43 (2 %) | 32 (2 %) | 12 (1 %) |
| `neighbors` | 28 (1 %) | 30 (1 %) | 0 | 0 |
| `describe` | 18 (1 %) | 1 (0 %) | 5 (0 %) | 7 (0 %) |
| `find_nodes` | 2 (0 %) | 1 (0 %) | 5 (0 %) | 9 (1 %) |
| all | 2539, 11.1 a turn | 2307, 10.1 a turn | 1865, 8.2 a turn | 1792, 7.9 a turn |

Haiku writes less than half of the notes it wrote, in 42 turns where it was 89, and makes one call a turn less. The open
model writes 12 where it wrote 32, and is otherwise as it was: it hardly counts, and hardly opens the map below its
first level. An answer costs 0.011 USD and takes 26 seconds at the median on Haiku (0.012 and 25 before), 0.019 USD and
68 seconds on the open model (0.021 and 66). The passes of one build are 1.17 times apart in price on Haiku and 1.31
times on the open model.

## The map of a real corpus (A5H.2, issue #499)

Whether the map can place a question at all, read before the places of a question are shown to a model. No model is
asked: the paths are those of the agent's own tools, called by `tools/agent/places.py`.

### What was read

The lifelong corpus, loaded from its card under the shipped profiles, whose growth centres by script: 3,048 documents in
force, 44,066 passages, 1,222 topics, 62 communities, 25 domains; 47 minutes from the load's start to a settled map.
Eighteen questions were written from its documents, nine in English and nine in Ukrainian: 12 ask about one subject of
the corpus, six about subjects of two or three genres. What bears on a question is every passage of the documents of its
subjects, 391 to 2,801 of them. Read four times, the numbers are the same to the digit.

For each question, the share of those passages that five communities hold, and in brackets what the same five hold of the
whole corpus and how many times that the first is, counted before either is rounded. «Best» takes, one at a time, the community that adds the most, which is about the best that any way of
finding them could do; `find_nodes` takes those whose topics are nearest to the question; «nearest passages» those that
hold the most of the 20 passages nearest to it; «largest» the five largest, whatever is asked, 0.51 of the corpus.

| # | language | subjects | passages | best | `find_nodes` | nearest passages | largest |
|---|---|---|---|---|---|---|---|
| 1 | en | 1 | 822 | 0.99 (0.31, 3.2) | 0.98 (0.36, 2.7) | 0.89 (0.13, 7.0) | 0.98 |
| 2 | uk | 1 | 699 | 0.82 (0.15, 5.3) | 0.70 (0.06, 10.8) | 0.71 (0.08, 8.7) | 0.14 |
| 3 | en | 1 | 391 | 0.92 (0.20, 4.5) | 0.82 (0.25, 3.4) | 0.84 (0.16, 5.3) | 0.12 |
| 4 | uk | 1 | 423 | 0.99 (0.19, 5.3) | 0.95 (0.16, 6.0) | 0.95 (0.16, 6.0) | 0.09 |
| 5 | en | 1 | 413 | 0.67 (0.15, 4.6) | 0.42 (0.17, 2.5) | 0.55 (0.10, 5.3) | 0.12 |
| 6 | uk | 1 | 565 | 0.81 (0.20, 4.0) | 0.69 (0.29, 2.3) | 0.67 (0.13, 5.3) | 0.34 |
| 7 | en | 1 | 1,053 | 0.99 (0.43, 2.3) | 0.86 (0.27, 3.2) | 0.97 (0.25, 3.9) | 0.98 |
| 8 | uk | 1 | 1,029 | 0.97 (0.31, 3.1) | 0.94 (0.33, 2.8) | 0.92 (0.16, 5.6) | 0.94 |
| 9 | en | 1 | 1,022 | 0.98 (0.37, 2.7) | 0.96 (0.27, 3.6) | 0.94 (0.13, 7.4) | 0.96 |
| 10 | uk | 1 | 1,003 | 0.97 (0.43, 2.2) | 0.92 (0.26, 3.6) | 0.75 (0.19, 3.9) | 0.94 |
| 11 | en | 1 | 950 | 0.64 (0.33, 1.9) | 0.39 (0.16, 2.4) | 0.20 (0.07, 3.1) | 0.52 |
| 12 | uk | 1 | 964 | 0.95 (0.32, 2.9) | 0.67 (0.16, 4.1) | 0.66 (0.23, 2.8) | 0.79 |
| 13 | en | 2 | 1,815 | 0.91 (0.37, 2.4) | 0.89 (0.20, 4.4) | 0.72 (0.28, 2.6) | 0.35 |
| 14 | uk | 2 | 1,492 | 0.71 (0.08, 8.9) | 0.55 (0.05, 10.5) | 0.57 (0.20, 2.9) | 0.12 |
| 15 | en | 3 | 2,801 | 0.68 (0.30, 2.2) | 0.46 (0.11, 4.1) | 0.55 (0.23, 2.4) | 0.32 |
| 16 | uk | 2 | 1,978 | 0.94 (0.43, 2.2) | 0.82 (0.35, 2.3) | 0.82 (0.46, 1.8) | 0.89 |
| 17 | en | 3 | 1,879 | 0.76 (0.27, 2.7) | 0.61 (0.15, 3.9) | 0.61 (0.15, 3.9) | 0.41 |
| 18 | uk | 2 | 1,970 | 0.96 (0.40, 2.4) | 0.76 (0.27, 2.8) | 0.79 (0.25, 3.2) | 0.59 |

### S0a and S0b

At the median of the 18:

| Rule | Holds | Read |
|---|---|---|
| S0a, the map has places: the best five hold half of a question and twice their share of the corpus | **yes** | 0.93, 2.8 times |
| S0b, the tools find them: one of the two ways reaches the same two numbers, and is above the five largest on more questions than chance gives, 13 of 18 | **no**: both ways reach the numbers, neither is above the largest often enough | `find_nodes` 0.79, 3.5 times, above on 10 of the 17 that differ; nearest passages 0.73, 3.9 times, above on 10 of 18 |

**What follows by the plan**: no way is chosen as the primer, the communities are not described in advance, the places
of a question are not shown to a model, and the milestone ends with A5H.3. The owner decided to
ask A5H.4 all the same, and against it once version 2 was read ([below](#why-the-places-are-not-shown-to-a-model)).

**Where the rule was missed.** On ten questions both ways are ahead of the five largest, by 0.14 to 0.86. On the other
eight neither is, and they are of two kinds:

- **six had no room to be ahead** (1, 7 to 10 and 16): the five largest hold 0.89 to 0.98 of the subject, 0.01 to 0.05
  short of the best. `find_nodes` is 0 to 0.12 below them, in 0.26 to 0.36 of the corpus where they take 0.51;
- **two are misses of the tools** (11 and 12): the best hold 0.12 and 0.16 more than the largest, and `find_nodes`
  holds 0.25 and 0.28 less than the best, the nearest passages 0.44 and 0.29 less.

The eight are question 1 and every question that asks about two of the four genres alone. The rule compares shares
without their size, and this was seen only after it was read: it says where the rule was missed and does not mend it.
By their size, each way holds more of the question for its share of the corpus than the five largest do on all 18. That
was counted afterwards and decides nothing: five small communities would win it while holding little.
`find_nodes` is under a half on question 11 and on two of the ten as well, 5 and 15.

**Against version 1.** Read by the same tool, the six sweeps of `test-cases` that name no thing have no place: the best
five communities hold 0.92 of the sentences planted for them, 1.3 times their share of that corpus, `find_nodes` 1.0
times and the nearest passages 1.1 times. Questions about a named thing do have one there; those a search by the name
answers without the map. What bears on a question is counted otherwise on the two corpora, planted sentences there and
every passage of its documents here, so the two are not one scale.

### The shape of a subject

The share that the first community holds, what the second and the third add to it, since a passage may lie in up to three,
and what the best five leave out, each at the median:

| | first | second adds | third adds | outside the best five |
|---|---|---|---|---|
| one subject, 12 questions | 0.69 | 0.11 | 0.06 | 0.04 |
| subjects of several genres, 6 | 0.36 | 0.18 | 0.13 | 0.17 |

Version 2 of the questions takes over the first row; the 0.10 that it does not sum to is the fourth and the fifth
community, and the medians. So at the median a subject has one place and some rest. Subjects differ, though: what lies
outside the best five is 0.05 or less for seven of the 12, and 0.18, 0.19, 0.33 and 0.36 for four. A corpus shaped by the
median is easier than the real one for a third of its subjects.

**Without the map.** The 20 passages nearest to a question and 20 found by its own words hold 0.02 of what bears on it at
the median, for that is hundreds of passages: nobody reads such a subject whole, and an answer can only choose well.
Under `window-64k`, by which A5H.3 asks these questions, a turn opens with none of the nearest passages, so there the
model starts from less still.

**Topics.** The five topics that `find_nodes` puts first hold 0.40 of a question in 0.03 of the corpus, 0.48 for one
subject and 0.26 for several genres. For version 1's sweeps that name no thing they held none at the median. The corpora
differ in three things at once, whether a subject has a place, how its question is worded and what is counted, so this
says that the ranking can land on a subject, and not what made it (TQ-6).

## Agent cases, version 2 (A5H.3, issue #489)

Version 1 could not say whether the map helps, since a subject that no name tells had no place on it. Version 2 is two
new corpora beside the old ones, `dev-cases-2` and `test-cases-2`, 800 documents and 86 questions each; the bytes of
version 1 are as they were, and a test holds both to their hashes.

### What is different

| In version 1 | In version 2 |
|---|---|
| a subject of no name is laid over the trades at random | the papers of the 12 subjects lie in two or three topics of two trades, in the shares read above for one subject of the real corpus: 0.69, 0.11, 0.06, and the rest outside |
| six sweeps of no name, three by subject and three by question | 16, eight in each language: 12 by subject, of 26 items, and 4 by question, of 7, which ask what each trade does about one matter and lie over six trades |
| a Ukrainian organization is a bare name, where an English one has a word for its kind; of those that a sentence ties to the thing asked about the open model named 93 of 160, and 200 of 200 in English | every one does, in the case that the sentence asks |
| a member told of over two sentences counts as one told of in one | the truth marks each, and the scorer counts the two apart |
| two to eight sentences for a kind of fact | eight or more |
| a topic of an overview counts by its words | also by a citation of one of its documents |
| the map under `resolution_l1` 2 | 4: the five largest communities then hold 0.54 and 0.47 of the corpora, where on the real one they hold 0.51. Chosen by the sizes of the communities alone |

### Why two sweeps of version 1 stop short

Two of version 1's six sweeps of no name stop at 6 and 11 of 26 items on both models. Read before version 2 was shaped,
from the truth and the six recorded passes of each: whether an item is found hangs on the sentence that tells it. A
subject is told in five sentences, here from the one that was found most often to the one found least.

| Sweep | first | second | third | fourth | fifth |
|---|---|---|---|---|---|
| `sweep-5` | 33 of 36 | 4 of 24 | 0 of 24 | 0 of 42 | 0 of 30 |
| `sweep-6` | 22 of 30 | 25 of 36 | 7 of 36 | 4 of 36 | 0 of 18 |
| `sweep-7`, for comparison | 12 of 12 | 30 of 30 | 37 of 42 | 25 of 36 | 22 of 36 |

The sentences that are found share a word with the question or with the first ones found; the others say the same thing
in words of their own. What a turn reads it mostly states, so the loss is in the search, and it is the same on both
models. That is what makes a subject hard, and version 2 keeps it: a subject there has eight sentences to be told in,
and a sweep meets six to eight of them.

### The corpus held to its rules

Read by `ready.py check` and `places.py`, no model asked. Three rounds were allowed on `dev-cases-2`, two were used. The
shares are of the documents that hold a subject and the medians of all 16 sweeps of no name, but for the room, which is
of the planted sentences.

| | asked | round 1 | round 2, frozen | `test-cases-2`, printed only |
|---|---|---|---|---|
| planted sentences whole in a passage | all | 1,444 of 1,444 | 1,444 of 1,444 | 1,444 of 1,444 |
| Ukrainian names linked to an entity | 0.80 | **0.70** | 0.86 | 0.88 |
| questions that the scorer reads right | 86 | 86 | 86 | 86 |
| a subject's shares: first, second, third community | 0.69, 0.11, 0.06 | 0.77, 0.15, 0.07 | 0.71, 0.12, 0.08 | 0.69, 0.13, 0.08 |
| S0a: what the best five hold of it, and by how many times their size | 0.50, 2 times | 1.00, **1.6 times** | 1.00, 2.8 times | 0.99, 2.9 times |
| S0b, `find_nodes` | 0.50, 2 times | **0.38, 0.7 times** | **0.16, 0.8 times** | **0.15, 0.6 times** |
| S0b, the nearest passages | 0.50, 2 times | 0.85, **1.5 times** | 0.74, **1.7 times** | 0.52, **1.6 times** |
| room: planted sentences in the five places of `find_nodes`, and found without the map | 0.25 more than without | **0.40, 0.26** | **0.13, 0.27** | **0.21, 0.24** |

**Round 1** showed two faults, neither read from a question. Five communities of so small a map held 0.72 of the corpus,
so nothing could be twice as dense as they are: hence `resolution_l1` 4. And the names: the extractor finds an invented
Ukrainian organization less often when it stands in quotation marks. Of the same 147 names, by the word before them,
0.44 to 0.84 are found in «», and 0.76 to 0.97 without. Version 2 writes them without. **Real Ukrainian texts write them
with**, so there the entity layer misses more than the English side shows; that is for a task of its own.

**Round 2** has the map of a real corpus: the best five communities hold a subject 2.8 times as densely as chance, which
is the number of the lifelong corpus. Yet the tools do not find them.

### Why `find_nodes` cannot

Of a subject's 26 planted sentences 18 to 20 lie in one topic, so the place is there. But they are 0.09 of that topic's
passages at the median: its centre and its words are of the trade's own topic. A ranking by a topic's centre sees a
subject only where the subject is what the topic is about, as on the lifelong corpus, whose questions ask for that. Here
the topic that holds most of a subject stands 47.5th of 59 at the median, read on `dev-cases-2`, where chance would put
it 30th. Neither another seed nor another grain would change it. So the third round was not used.

### Why the places are not shown to a model

By the plan the places of a question are shown to a model only if S0b holds on the lifelong corpus and, with room, on
`dev-cases-2`. It holds on neither. After A5H.2 the owner decided to ask A5H.4 all the same, by `find_nodes`, since most
of the questions that missed the rule had no room to win; and once version 2 was read, not to: a way that is blind to a
subject of 0.09 of its topic would show places at chance, the nearest passages only group what an opening shows already,
and the comparison would have left 0.40 USD of the cap. So A5H.4 (issue #500) is not asked. What is left open is told
apart:

- the map does hold places, on both corpora, at nearly three times chance;
- the five communities that hold the most of the 20 nearest passages hold 0.74 of a subject's sentences on
  `dev-cases-2`, where 0.27 are found without the map. They miss the rule by the density, 1.8 times for 2, and by being
  above the five largest on 6 questions of the 13 that differ; by the documents that hold a subject it is 1.7 times and
  8 of 15;
- to find a small subject on the map is a task without a model, held by the same tool and the same rules (issue #514). A
  model is asked only after it.

### What the corpus does not tell

Found by the review of this task on the recorded answers, after the corpora were frozen and Haiku had been asked. Issue
#501 holds what the next draw has to mend. The files stay as they are, for every number below was read on them.

- **Ten members of the lists have their machine beside them after all.** The plain fact that a later question may ask,
  «the X holds so many litres», was laid in the passage of a member that is told of over two sentences, one in each
  list. That passage names the machine, and both models are helped by it: Haiku states 10 of the 10 and 4 of the 69
  others, the open model 6 of 10 and 13 of 69. So a list is read by the members that one sentence ties. Had the ten been
  found as the others are, its whole recall would be 0.70 for 0.75 on Haiku and 0.73 for 0.76 on the open model.
- **25 of the 312 items of the sweeps by subject do not say what the question asks**, by a strict reading: a well that
  ran dry and buckets carried from afar, where work that was held up is asked for. They lie in four sweeps, 10 of 26 in
  `sweep-9`, 6 in `sweep-7`, 6 in `sweep-11`, 3 in `sweep-8`. An answer that weighs them and leaves them out is right
  and loses them; the six of `sweep-7` both models state all the same. Without them the recall of such sweeps is 0.27
  for 0.26 on Haiku and 0.23 for 0.22 on the open model.
- **A passage that an answer sets aside counts as cited.** It lifts the recall where the passage was planted, and lowers
  the support where it was not: of Haiku's 22 marks that hold nothing in these sweeps the review read 20, and each
  stands by a passage that the answer names in order to leave it out.
- **One sentence of the filler competes with `sweep-17`**, on who looks after newcomers in each trade: that somebody has
  shown two newcomers the use of a named device stands in 206 of the 800 documents, 120 English and 86 Ukrainian, beside
  7 items that were planted.

### The first reading

One pass of the 86 questions of `test-cases-2` on each model, under `window-200k`, with plain retrieval once and twice
over; the four wide questions by subject under `window-64k`; and the 18 questions over the lifelong corpus, below. The
build is that of A5H.1, with version 3 of the system text and both of its lines. Every community of the three corpora
was described beforehand, so that a later comparison can take these passes as they are for its arm without the places.
It is one pass: what the passes of one build differ by on version 2 is not known yet. On version 1 the passes of this
build differ by 0.04 of recall in sweeps on both models, and those of the build before it by 0.07 and 0.13.

| | `claude-haiku-5-5` | the open model |
|---|---|---|
| one fact, and follow-ups, 16 | 1.00 | 1.00 |
| profiles, 10 | 1.00 | 0.92 |
| lists, the members that one sentence ties | 158 of 158 | 147 of 158 |
| lists, every member (its limit is [below](#what-the-corpus-does-not-tell)) | 0.75 | 0.76 |
| chains, 6 | 0.82 | 0.76 |
| sweeps by type, 4 | 1.00 | 0.93 |
| sweeps of no name, by question, 4 | 0.79 | 0.68 |
| **sweeps of no name, by subject, 12** | **0.26** | **0.22** |
| overviews, 4 | 0.91 | 0.97 |
| of the 16 sweeps of no name, below 0.9 | 14 | 15 |
| dated differences that open with the newest value, 8 | **6** | 8 |
| differences without dates and variants, 8: no value is called current or replaced, by eye | 8 | 8 |
| gain over plain retrieval in sweeps, profiles and lists, the better form for each family | 0.310, ahead on 29 of 30 | 0.280, ahead on 34 of 35 |
| the five rules of the gate | all hold | **four hold, the first is missed** |
| USD of the pass; of plain retrieval, both forms | 0.98; 0.18 | 1.62; 0.29 |

Overviews are counted by the word, wherever it stands. Three of the seven topics that Haiku's `overview-1` is given stand
only in a sentence that takes them back («An earlier draft listed … I have not verified any of that, so I leave it
out»): by what its answers tell the row is 0.81, which is what plain retrieval has there. No rule of the gate reads it.

Haiku leads with the newest value in 6 of 8 answers, as it did on version 1, where the follow-up's rule asks for 7. Of
its chains one is lost whole, `chain-4`: it found the parts and said that the corpus names no maker; the five others
hold 98 of 100. The open model's plain retrieval ran past its cap on three overviews and was asked them again once.

**The open model misses the first rule by its support.** Its gain and its lead hold. Of its 601 marks in sweeps,
profiles and lists 540 stand by a passage that was planted for the question, 0.899, where plain retrieval's 0.985 less
0.05 asks for 0.935. One answer decides it: `sweep-15` goes on from what was asked to other places where the question's
word is met, 36 of the 61 marks that hold nothing; without that answer the share is 0.955. Those marks are true to their
lines, and beside the question. On version 1 the rule held by the marks of three passes together, 0.952 where 0.918 was
asked, and one of the three alone would have missed it the same way, at 0.906: a single pass of this model can miss it
by one answer. It is reported as missed and was not asked again.

**A subject is found mostly where its sentence shares a word with the question.** The 312 items of the twelve sweeps by
subject are told in 93 pairs of a question and a sentence. Haiku found 20 of the pairs in every document that holds
them, 70 in none and 3 in some; the open model 19, 71 and 3. What goes with it is whether the sentence shares a word
with the question. Two words count as one when their first five letters agree; words shorter than four letters and those
that only frame a question («which documents tell») do not count:

| | items | Haiku | the open model |
|---|---|---|---|
| the sentence shares a word with the question | 89 | 75 | 61 |
| it shares none | 223 | 6 | 9 |
| **planted passages that a tool returned in the turn** | 312 | 89 | 72 |
| stated in the answer | 312 | 81 | 70 |

The direction holds under four other ways of telling a shared word, by the lemma and by the exact form among them. A
sentence that shares a word is often the nearer in meaning too, so the table does not tell the two apart. The models
state nearly all that they are shown, and a fourth of what is there is ever shown to them. By meaning the passage is
seldom found either: the item is one sentence of about eleven, and the others are of the document's trade. Nor do the
models look for long: beside the one search that the loop opens a turn with, they made 28 and 17 over the twelve
questions. Of these 18 and 6 held two words or more of the model's own, and 9 and 2 of those brought a planted passage
that was not seen before. Two things may mend this, and neither is a line of the system text for this kind of question:
a search that finds the same said in other words (issue #515), and a place on the map (issue #514). A first reading for
#515 on `dev-cases-2`, no model asked: of the passages that hold such an item the first 20 of a hybrid ranking hold
0.23, and 0.41 where a passage is ranked by the nearest of its sentences; of the items that share no word with the
question, 0.03 and 0.17.

**The tools used**, calls a turn over the 86: Haiku `search` 3.2, `read` 3.0, `facet` 1.0, `map` 1.0, `find_entities`
0.8, `notes` 0.3, `neighbors` 0.1, 9.5 in all; the open model `read` 3.0, `search` 2.4, `map` 1.0, `find_entities` 0.6,
`facet` 0.2, `notes` 0.1, 7.3 in all. The loop itself opens each turn with one `map`, one `search` and one `read`, so
the models' own calls are 2.2 searches and 2.0 reads a turn on Haiku and 1.4 and 2.0 on the open model. `find_nodes` and
`describe` were called three times by Haiku and five by the open model, in overviews and one sweep: on a corpus of 800
documents they hardly go to the map but for an overview or a wide question, and over the lifelong corpus both do. No
turn failed; one of the open model's ended by its budget. Two answers of Haiku, `comparison-15` and `overview-1`, speak
of a draft that the reader has not seen, and one, `comparison-9`, gives a rule of the system text word for word as a
part of its answer; the open model has none of either.

**The wide questions by subject**, four, each of three sweeps of no name and an overview:

| | `claude-haiku-5-5` | the open model |
|---|---|---|
| planted passages of the twelve sweeps that a tool returned, of 236 | 87 | 47 |
| stated in the answer | **85** | **41** |
| the same twelve asked one at a time, in the pass above | 73 | 68 |
| topics named in the overviews, of 20 | 18 | 13 |
| tool calls a turn; calls of the model | 21.2; 14.5 | 28.0; 30.0 |
| hand-offs, four turns | 4 | 4 |
| seconds a turn, the median; USD, all | 133; 0.12 | 499; 0.29 |

Asked for four things at once Haiku states no less, and the open model six tenths of what it does when each is asked
alone. That is four questions and one pass, and not the number of things alone: under `window-200k` a turn opens with
the 20 passages nearest to its question, which bring 38 of the 236, and under `window-64k` it opens with the map only.
The tools, calls a turn: Haiku `search` 10.2, `facet` 4.5, `read` 2.8, `notes` 2.5, `map` 1.0, `find_nodes` 0.2; the
open model `search` 12.5, `read` 8.5, `notes` 3.2, `map` 1.2, `find_nodes` 1.0, `facet` 0.8, `describe` 0.5,
`find_entities` 0.2. In one of the four turns the open model kept a plan of eight lines, which version 3 of the system
text no longer asks for.

**Twenty answers of each model read by eye**, drawn by a seed, against the verdict of the scorer on each item. Two
disagreements. Haiku's `overview-1` is given three topics that it takes back, as said under the table. And the open
model's overview of the corpus tells of «textile production», which is weaving in other words,
and cites nodes of the map alone, so neither rule gives it the topic. Nothing was changed for it: a rule that took such
words would take too many. What the scorer flags was read too: where two things of one name are mixed, `profile-4` and
`profile-9` of Haiku, the answer does lay both under one name, the second telling the trade of each.

### Over the lifelong corpus

The 18 questions of A5H.2, one pass of each model under `window-64k`. Nothing was planted there, so what is read is
where an answer looked: the documents of the question's subjects that it cites. It does not say whether the answer is
right.

| | `claude-haiku-5-5` | the open model |
|---|---|---|
| answered | 18 of 18 | 18 of 18 |
| documents of the subject cited, the mean | **17.3** | 7.9 |
| the same, 12 questions of one subject / 6 of several genres | 18.0 / 15.8 | 8.5 / 6.7 |
| subjects cited, where a question has several | 14 of 14 | 9 of 14 |
| marks that lie in the subject, the mean | 0.79 | 0.78, over the 17 answers that mark a passage or a document |
| answers that say that they are not whole, by eye | **16** | **0** |
| tool calls a turn; hand-offs, all turns | 19.8; 21 | 14.8; 6 |
| seconds a turn; USD, all | 96; 0.47 | 164; 0.61 |

**The tools used**, calls a turn: Haiku `search` 6.6, `notes` 4.8, `read` 3.7, `facet` 1.8, `map` 1.4, `find_nodes` 0.8,
`describe` 0.4, `find_entities` 0.3; the open model `read` 8.7, `search` 2.3, `notes` 1.6, `map` 1.0, `find_nodes` 0.7,
`describe` 0.4, `facet` 0.1. Over a real corpus both go to the map by themselves: `find_nodes` in 11 and 8 turns of 18,
`describe` in 5 and 5.

**Twelve answers of each model read by eye** (ten drawn by a seed, and the two where the open model cites nothing of the
subject). The measure tells a document's label rightly in every one, and has two limits:

- a mark outside the subject is often apt: the labels part what a question joins, so a document on one side of what is
  asked can stand under another label. The share of marks inside is a lower bound of the aim;
- it reads documents. The open model answered question 14 from the descriptions of topics and cited topics, which counts
  as nothing, though they are of the subject. Such an answer has no share of marks inside, so it is left out of that
  mean and stays in the others.

One zero is a miss: question 11 asks for one genre, and the open model answered from another, Haiku from the one that
was asked for. **Asked for a list, Haiku says how far it got and that the list is not whole, in 16 answers of 18; the
open model never does**, though it cites half as many documents.

### What was met on the way

**Two faults of the product**, neither mended here; each has an issue of its own, #518 and #519.

- **A search over a new small corpus beside a large one ends in 503.** After round 2 of `dev-cases-2`, 800 documents,
  was loaded beside the lifelong corpus, each of nine bridge searches over it failed at the statement's time limit, 5.3
  seconds, and so they did when they were asked again. PostgreSQL had no statistics of the new corpus's rows in the
  table that ties passages to entities. After one `ANALYZE` of that table all nine answered in 0.18 to 0.58 seconds.
  Every corpus here was read after it. It comes again: the demonstration of version 2 was loaded from its card beside
  the others, and 8 of 8 bridge searches over it ended so, where 8 of 8 hybrid ones answered in half a second or less.
  The agent's `search` is a bridge one.
- **Ukrainian organizations in «» are found less often** by the extractor, 0.44 to 0.84 of them by the word before the
  name, where 0.76 to 0.97 are found without the quotation marks.

**Version 1 read again.** Four rules of the scorer changed: a comparison that opens with another thing's value, a member
named with a caveat, members that one sentence ties, a topic given by a citation. The twelve recorded passes of version
1, three of each build on each model, were scored again: no published number moves. One verdict of one pass does:
`comparison-14`, in the first pass of the open model on the build before A5H.1, no longer counts as told, and the
majority of three that is published stays 4 of 4. What is new is printed beside them.

**What is not read here.** What passes of version 2 differ by, which a gate on it needs first: two passes more of both
models are 5.2 USD at this pass's price; conversations and the ten continuations; the comparison with places shown.
About 0.47 USD went into a reading that was stopped before its end and is read by nothing: it had begun before the
communities were described.
