# The agent's clean base, its questions of version 2 and the map in the loop: milestone A5H (epic #496)

The plan is [`docs/plans/agent-map-and-cases.md`](../plans/agent-map-and-cases.md); every rule that is read here was
written there before its first call. Two models are asked: `claude-haiku-5-5`, called Haiku below, and
`google/gemma-4-26b-a4b-it`, the open model. The report gives counts and codes only: no name, title or text of a corpus.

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
of a question are not shown to a model, and the milestone ends with A5H.3. To ask A5H.4 all the same is the owner's
decision.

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
