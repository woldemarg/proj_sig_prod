# Autonomous graph navigation, milestone N4 (epic #556)

The plan is [`docs/plans/graph-navigation.md`](../plans/graph-navigation.md). Each package fixed its rules before it
read a number. Of the lifelong corpus the report gives shares, counts and times only: no name, title or text.

**Result.** With the four packages both models answer questions about one fact in fewer calls and no model is behind in
quality, so N4.2 to N4.5 go for merging. On questions over several branches of the map the open model confirms 33 of 34
communities where it was 31, for half the calls and tokens. Its overviews lose: it confirms 4 parts of 46 by a source
where it was 14, since it answers from the map's descriptions and opens no document.

**What did not come.** The models do not turn to the graph more often. Where they do, a list of nodes leads on to a text
about twice as often. Neither model needs the entity layer to reach the sources of several branches.

## The packages, without a model of the reading

Each of these was measured over recorded turns and served maps, before any answer of the new build was asked for. The
models are `google/gemma-4-26b-a4b-it`, "the open model", and `claude-haiku-5-5`, "Haiku".

### Lists that keep their cards (N4.2, PL-206)

172 queries of `find_nodes` from recorded turns, at 8,000 characters, the bound of `window-64k`:

| | Before | Now |
|---|---|---|
| Lists of 10, 15, 20 and 25 nodes that keep eight whole cards, or all their nodes | | 172 of 172 at each length |
| The same, were every node described at full length | | 172 of 172 up to 20 nodes, 147 at 25 |
| Communities among the first eight topics, 151 lists | 3.8 | 4.5 |
| The share of the first eight topics that hold the subject, 18 questions of the lifelong corpus | 0.49 | 0.47 |
| The same, 16 questions of a made-up corpus | 0.75 | 0.75 |
| `nodes:search` alone, median and 95 in 100 | 0.57 and 1.03 s | 0.57 and 0.98 s |
| The same, four at once, two rounds | 0.67 and 1.23 s | 0.67 and 1.24 s |
| The same, four rounds more | 0.70 and 1.20 s | 0.71 and 1.14 s |

A ranking signal from titles, descriptions and terms was measured for the plan in four forms, and put more of a subject
first in none. It is deferred until the topics have descriptions, which 4 of 1,222 have, or a hierarchy outgrows the
map.

### Neighbours with cards, and the map's room (N4.3, PL-207)

Over the served map of the lifelong corpus, 25 domains, 62 communities and 217 borders between the domains:

| | Before | Now |
|---|---|---|
| The map that opens a turn of `window-64k` | 25 lines, no card | 16 cards, 9 lines, 15 borders |
| The same in `window-200k` | 25 whole | 25 whole |
| Communities that show their topics by lines alone, at 8,000 characters | 26 of 62 | none |
| 20 neighbours of a node, median, alone and four at once | 18 and 27 ms | 27 and 43 ms |

### What a turn passed over (N4.4, PL-208)

The rule as it is built, over recorded turns with their exact drafts:

| | Haiku | Open model |
|---|---|---|
| Turns about one fact that would be told of an unopened community | 3 of 32 | 1 of 32 |
| Wide turns that would be told | 26 of 128 | 11 of 96 |
| Of the communities told of, those that hold the subject | 8 of 33 | 4 of 13 |
| First drafts that it would send back if it could do so alone, which it does not | 55 of 128 more | 4 of 96 more |

### Fewer closing steps (N4.5, PL-209)

Recorded turns with their exact drafts. Recall is the share of what was asked that the text tells:

| Window, model | Questions | End on the draft | Recall of those drafts, and of their second writings |
|---|---|---|---|
| 64k, Haiku | one fact | 30 of 32 | 1.000 and 1.000 |
| | wide | 57 of 105 | 0.281 and 0.274 |
| 64k, open model | one fact | 24 of 32 | 1.000 and 1.000 |
| | wide | 39 of 93 | 0.256 and 0.254 |
| 200k, Haiku | wide | 10 of 16 | 0.550 and 0.538 |
| 200k, open model | wide | 8 of 16 | 0.428 and 0.428 |

Then 40 recorded second writings of each model were sent again without reasoning, by rules fixed before: recall falls by
0.03 at the most, no model is behind by the exact paired test, and the answers keep their drafts' sources as often.

| | Haiku | Open model |
|---|---|---|
| Recall with reasoning, and without | 0.564 and 0.562 | 0.523 and 0.542 |
| Questions behind, and ahead | 2 and 2 | 3 and 3 |
| Answers that keep the draft's sources, of 40 | 40 and 40 | 37 and 38 |
| Tokens written | 74,906 and 55,490 | 108,149 and 12,401 |
| Cited passages that bear on the question, which no rule of the probe held | 363 of 439 and 360 of 456 | 213 of 231 and 227 of 256 |

The three rules hold on both models. The last row is why the reading below holds the share of marks inside the subject.

## The reading

### What was asked

"Before" is the head of N4.1 (#563), whose requests are those of `develop` byte for byte; "now" is the head of N4.5
(#567), with all four packages in it. One profile a run, the description service on, and the saved descriptions put back
before every pass. The rules and the numbers of their limits are N3's (`tools/agent/design.json`), fixed in the plan
before a pass.

| Questions | Window | Passes before | Passes now |
|---|---|---|---|
| 18 over the lifelong corpus, 44 thousand passages | 64k | N3.6's two | two of the open model, one of Haiku |
| 16 sweeps of `test-cases-2`, a made-up corpus | 64k | N3.6's two | two |
| 16 about one fact, of the same | 64k | N3.6's one and one more | two |
| The same 16 | 200k | one | one |
| 8 research questions over the lifelong corpus | 64k | two | two |
| 4 of them | 200k | one | one |
| 4 of them, over a copy of the corpus without its entity layer | 64k | one | one |

Every turn of both builds was answered. Eight turns of "before" over the research questions were asked a second time,
since the provider had refused their calls as overloaded: of the open model `branches-3` in the first pass and
`branches-1`, `-2` and `-3` in the second, of Haiku `branches-1`, `-2`, `-4` and `overview-3` in the first. The records
of the first time are kept and are in no table here. No turn of "now" was asked twice.

**The recorded passes still serve as "before".** Four of the 18 lifelong questions were asked again of the old build.
Their cited documents of the subject lie 2.38 (open model) and 2.00 (Haiku) a question from N3.6's mean, where N3.6's own
two passes lie 3.33 and 4.56 from each other.

### The set that can stop a merge

Rule Q fails where a model is behind by the exact paired test (p below 0.05) or where the share of cited passages that
bear on the subject falls by more than 0.05. Rule H fails where recall falls by more than 0.03 or the model's calls rise
by more than 1.1 times.

| Rule and questions | | Open model, before and now | Haiku, before and now |
|---|---|---|---|
| **Q**, 18 lifelong, 64k | cited documents of the subject | 8.44 and 8.61 (behind: p 0.61) | 16.22 and 16.78 (p 0.60) |
| | share of marks inside the subject | 0.78 and 0.75 | 0.80 and 0.78 |
| **Q**, 16 sweeps, 64k | recall | 0.30 and 0.32 (p 0.71) | 0.37 and 0.36 (p 0.42) |
| | share of passages that hold a planted sentence | 0.84 and 0.87 | 0.83 and 0.86 |
| **H**, 16 one fact, 64k | recall | 1.000 and **0.969** | 1.000 and 1.000 |
| | the model's calls | 7.9 and 5.6 | 5.3 and 4.9 |
| **H**, 16 one fact, 200k | recall | 1.000 and 1.000 | 1.000 and 1.000 |
| | the model's calls | 4.1 and 3.6 | 4.1 and 3.2 |

**No model is ahead and none is behind in quality. One number breaks its limit**: one of the open model's 32 answers about
one fact lost its fact, a fall of 0.031 where the rule allows 0.03, and `arms.py` says `NO` to it. The owner accepted one
miss over two passes, after the first pass of the open model was read and before any other result
([plan](../plans/graph-navigation.md#n46-the-reading-and-the-report)). In that turn the model announced a search in the
place of an answer, was sent back once, announced it again, and the loop took the announcement for the answer. A turn that read no
text is written once in both builds, so the skip of the second writing did not decide it; whether the milestone made the
model do it cannot be told from one turn. Issue #569 is to send such an answer back.

**Q on the open model was read over two passes.** In the first its share of marks inside the subject was 0.69, which
alone breaks the limit. A second pass was fixed in the run's log before it was asked; it gave 0.82. Two passes of this
build so differ by 0.12 on 18 questions. In both one question (`place-4`) was answered about another subject, as in one
of the two passes that N3.6 recorded of its own new build. The answers that end on their draft are not the cause: their
share is 0.78 and 0.90.

**The limit for calls lies inside the open model's own noise.** Two passes of the same old build over the one-fact
questions took 8.75 and 7.00 calls a turn, 1.25 times. Read by one pass, as in N3.6, the rule can fail or hold by chance.

### The research questions

These reject nothing. A part of the map counts where the answer cites a passage or a document that lies in it. Both
passes together, `window-64k`:

| | Open model, before and now | Haiku, before and now |
|---|---|---|
| **Multi-branch**, 4 questions: communities confirmed by a source, of 34 | 31 and **33** | 30 and 31 |
| the model's calls a turn | 30.0 and **16.2** | 13.9 and 11.0 |
| tokens a turn, thousands | 646 and **324** | 311 and 251 |
| **Overviews**, 4 questions: parts confirmed by a source, of 46 | 14 and **4** | 26 and 24 |
| the model's calls a turn | 6.8 and 5.0 | 11.0 and 9.5 |
| cited documents a turn | 4.6 and 0.8 | 8.8 and 12.0 |

**Questions over several branches take the open model half the work for as many branches.** The gain is uneven: five of
its eight turns took 7 to 12 calls and one still took 40, where the longest of "before" took 41.

**Overviews lose on the open model.** All its eight answers ended on their first draft, and six of them cite nodes of the
map alone: the model describes some parts, says what each description says and opens no document. Before, half of its
answers did so. A description is a source that the rules allow, so the draft counts as complete, and a turn that read no
document has none to cite half of. One of the eight cites nothing at all (#569).

In `window-200k`, one pass over four of the questions: both builds and both models confirm all 7 communities of the two
multi-branch ones; of the 12 parts of the two overviews the open model confirms 4 and 5, Haiku 7 and 7. Haiku takes
13.5 calls and 765 thousand tokens a turn before, 10.0 and 446 now; the open model 10.0 and 279, then 8.2 and 193.

### Without the entity layer

Four of the eight questions, chosen by a hash, were asked over a copy of the corpus with the same map and no entities:
no names, no mentions, no links between them, and search without its bridges. One pass of each build, against the same
four questions over the whole corpus in two passes. Descriptions written earlier still name entities in their prose.

| | Open model, before and now | Haiku, before and now |
|---|---|---|
| Parts confirmed by a source, of 19: whole corpus, by pass | 10, 7 and 7, 7 | 11, 11 and 10, 11 |
| without the entity layer | 10 and 9 | 17 and 18 |
| of them in the two multi-branch questions, of 7, without the layer | 7 and 6 | 7 and 7 |
| the model's calls a turn, without the layer | 13.5 and 7.2 | 9.2 and 14.2 |
| Turns that cite a passage or a document, of 4, without the layer | 3 and 3 | 4 and 4 |

**Neither model needs the entities to get from a question to the sources of several branches.** That Haiku confirms more
parts without them comes from one overview, of which it confirms all 7 parts in both builds over the copy and 0, 0, 0 and
2 over the whole corpus. One pass over four questions does not show why, and it is no case against the entity layer: on
the 18 lifelong questions an entity was the first way to 21 % of what the open model cites.

### How the models work with the tools

**The models do not go to the map more often. Where they do, more comes of it.** Over the real corpus in `window-64k`:

| | | Open model, before and now | Haiku, before and now |
|---|---|---|---|
| Turns that call `find_nodes` | 18 lifelong | 58 % and 50 % | 56 % and 56 % |
| | multi-branch | 88 % and 38 % | 38 % and none |
| | overviews | 50 % and 38 % | 50 % and 38 % |
| Calls of `find_nodes` after which a passage was read by what they gave | 18 lifelong | 30 % and **80 %** | 32 % and **55 %** |
| | multi-branch | 33 % and **86 %** | 89 % and no call |
| | overviews | none and none | none and 60 % |
| Cited documents that the graph gave first | 18 lifelong | 12 % and 17 % | 9 % and 13 % |
| | multi-branch | 16 % and 25 % | 43 % and 1 % |
| Turns that call `neighbors` | all three | none and 1 of 52 | none and none |

A plain search gives most of what is cited: 62 % on the open model's lifelong questions and 85 % on Haiku's. Haiku
answered the eight multi-branch turns of "now" from searches almost alone, and confirmed as many communities. `map`
opens every turn, and both models seldom ask for more of it: 1 and 3 of the 54 lifelong turns. So the cards did what
they are for, a list of nodes leads on to a text, and nothing in this build makes a model choose the map over a search.

Calls refused or repeated stay few: at most 3 % of the calls of `search`, `read` and `find_nodes` are refused, and 8 %
of the open model's searches are repeated on the lifelong questions, where it was 3 %. Four lists of `find_nodes` kept
seven whole cards of ten nodes, one under the eight that N4.2 holds: the model had asked for five lists in one reply, and
the calls of one reply share the room of a step.

### The other signals

| | Open model, before and now | Haiku, before and now |
|---|---|---|
| Lists of `find_nodes` of 15 nodes or more that keep eight whole cards | no such list | 12 of 12 |
| Calls that close a turn, median: 18 lifelong | 7 and 5 | 4 and 3 |
| one fact, 64k | 3 and 2 | 3 and 2 |
| sweeps | 5 and 5 | 3 and 2 |
| Turns that end on their draft: 18 lifelong | 1 of 36 and 12 of 36 | 5 of 36 and 3 of 18 |
| one fact, 64k | 1 of 32 and 26 of 32 | none and 29 of 32 |
| one fact, 200k | none and 15 of 16 | none and 16 of 16 |
| Tokens of a turn about one fact, thousands: 64k | 98 and 57 | 53 and 58 |
| 200k | 41 and 45 | 54 and 47 |
| Second writings cut at their cap, 18 lifelong | 23 of 34 and none of 20 | 23 of 31 and 4 of 15 |
| Turns told of an unopened community, 64k | 9 of 128 | 15 of 110 |
| of them, answers that then cite a passage there | 3 | 9 |
| Turns over the lifelong corpus whose draft cites three communities or more and is the answer, so that no writer was given the block | 17 of 52 | 5 of 34 |

Tokens of a turn about one fact fall by four tenths on the open model in `window-64k` and by an eighth on Haiku in
`window-200k`; in the other two places they rise by about a tenth, with fewer calls.

**What a turn covered is stored, and no answer speaks of it.** In 46 answers over the real corpus the writer was given the
block that names the communities read. Twenty of them, chosen by a hash, were read by eye. None names a community. The
ten of Haiku say what they did not reach, and the ten of the open model do not; both did the same before the block, in
47 of 52 and 1 of 52 answers. So the block changes nothing that the reading can see. The count itself is on every answer
as data.

## What is decided

By the plan's first case, every rule of the set that can stop a merge holds on both models, with the one miss that the
owner accepted. **N4.2 to N4.5 (#564 to #567) go for merging together.** They were read together, so the report claims no
gain for any one of them, except where the packages' own checks above show it.

What speaks for the merge: on both models a question about one fact takes fewer calls in both windows with no model
behind in quality, the open model covers several branches for half the tokens, and a list of nodes leads on to a text
about twice as often. What speaks against: the open model's overviews, where it now opens hardly any document. The plan
names overviews a signal, which rejects nothing; the owner has the number before the merge.

Two things that the milestone was to bring did not come:

- The models do not choose the map over a search more often.
- The block that tells the writer what the turn covered changes nothing that a reader can see in the answers.

## What the readings cost

Of the cap of 10 USD, 7.62 were spent.

| | USD |
|---|---|
| 8 research questions, 64k, two passes of each build | 1.99 |
| `test-cases-2`, 64k: two passes now, and one more of before for the questions about one fact | 2.17 |
| 18 lifelong questions, 64k, now: two passes of the open model, one of Haiku | 1.77 |
| 4 of them asked again of the old build, for the drift | 0.28 |
| `test-cases-2` in 200k, one pass of each build | 0.55 |
| 4 research questions in 200k, one pass of each build | 0.37 |
| 4 research questions without the entity layer, one pass of each build | 0.31 |
| The probe of the second writing without reasoning | 0.16 |
| Two turns walked through by hand before the passes | 0.02 |

## What is left

- **An overview should open documents.** Today an answer may cite a node's description alone. Whether an overview has to
  cite the sources under it is the owner's to decide; the check of a draft would then ask for them.
- **An answer that cites nothing in a turn that read nothing is taken** (#569). It is 2 of 1,430 stored answers, both of
  the open model, and one of them is the lost fact above.
- **The block of coverage in the second writing** costs up to 600 characters and shows no effect. It can be taken out,
  with the count kept as data, or the page can draw the count, which no one does yet.
- **The choice between the map and a search** is the model's, and the cards did not move it. What could move it is the
  text that a turn opens with or the tools' descriptions, which this milestone changed by a few words only.
- The ranking of nodes by words waits for descriptions of topics, or for a map that no longer fits a request.
- Not read: `window-32k`, whose requests are today's, by a test; other corpora; more than two passes.
