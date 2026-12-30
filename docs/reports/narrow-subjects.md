# Narrow subjects: search by sentence windows and the map's locator, milestone N1 (epic #520)

The plan is [`docs/plans/narrow-subjects.md`](../plans/narrow-subjects.md); every rule that is read here was written
there before a number was, and what was added to it is told where it is read. Of the lifelong corpus the report gives
counts only: no name, title or text. What it quotes is of the made-up corpora.

What came of it:

- **the store of sentence windows is not merged**, by the owner's [decision](#the-decision) of 2026-12-30. It and the
  search over it were built and read on two branches that are kept as a record, `n1/n1.2-windows` and
  `n1/n1.3-search`; nothing of them is in the built system, and the sections of N1.2, N1.3 and N1.5 tell what was
  measured there;
- with windows, on the made-up corpora, the search that opens a turn brought 38 of the 223 sentences that share no word
  with their question, where it brings 2. The answers of the two models cited 46 and 45 of them, where they cite 6 and
  9, in one pass each; an earlier pass of Haiku cited 30. Profiles, lists and chains held, for no more calls or money;
- on the real corpus the answers cited about as many documents of the subject as before, so no gain is shown there;
- the price is paid on every load and every search: 733 MB for the 281,283 windows of three corpora, 11 minutes of
  embedding for 44,066 passages, and half a second more for a search asked alone;
- two findings need no further vector. The five communities that hold the most of the best 50 passages of today's
  `hybrid` search hold 0.80 of a subject's sentences on a made-up corpus where those of `find_nodes` hold 0.13; on
  real texts they are not ahead of it. And the agent's `search` for 12 things takes 15 seconds, since its things are
  asked one after another. Both are taken up in epic #535;
- of N1 the built system keeps the bench, `tools/agent/narrow.py`, with the cutter of sentence windows beside it,
  `tools/agent/windows.py`, which the bench alone calls, and a client of the gateway that halves a refused request
  for vectors, and the reading of two passes of the agent question by question, `tools/agent/paired.py`.

## The bench and the choice (N1.1, issue #522)

### What was asked

A passage's vector is of all its sentences, and a topic's centre is of all its passages, so a meaning that fills a small
part of either is lost in it. Two questions were put without a model, by `tools/agent/narrow.py`:

- which way of ranking passages by windows of their sentences finds what is told in other words than the question's,
  and loses nothing of what a name finds;
- whether the best passages of that search, counted by the community they lie in, lead to the places of a subject.

What is searched for are the 1,099 sentences planted in `dev-cases-2`: 755 for its 46 questions that name a thing, 32
for the 4 that ask how the trades differ, and 312 for the 12 subjects, of which 220 share no word with their question.
`test-cases-2` was not read. For the search the candidates are the best 200 of each list, ranked as the agent's `bridge`
search ranks them; the locator's pool is ranked otherwise, as [its section](#the-locator) tells.

### Today

The share of the 312 in the first 20 and 50 passages, and of the 220 that share no word:

| | the 312, first 20 | first 50 | the 220, first 20 | first 50 |
|---|---|---|---|---|
| `bridge`, as served | 0.154 | 0.253 | 0.050 | 0.105 |
| `hybrid`, as served | 0.23 | 0.29 | 0.03 | 0.07 |

The bench repeats what the plan was made from, 0.23 of the 312 by `hybrid` and 0.41 by the best sentence, and its own
ranking gives the first 100 passages of the service but for the order of near ties, by which a share moves by a sentence
from one run to the next. The bars were written into #515 from these numbers, before a new way was read: 0.274 of the
312 in the first 20 and 0.325 of the 220 in the first 50.

### The choice

Each cell is what a way adds to today's `bridge`. «Named» is the loss or gain of the questions that name a thing, in the
first 20.

1. **The unit**, at `max(passage, window) + 0.1 · words`:

   | sentences, step | windows a passage | the 312, first 20 | the 220, first 50 |
   |---|---|---|---|
   | 1, 1 | 9.9 | +0.250 | +0.191 |
   | 2, 1 | 8.9 | +0.224 | +0.168 |
   | 2, 2 | 5.2 | +0.212 | +0.155 |
   | 3, 1 | 7.9 | +0.179 | +0.114 |
   | 3, 2 | 4.7 | +0.170 | +0.118 |

   None reaches +0.22 of the 220 at this weight, so the next stage read both the best unit and the cheap one, 2 step 2.

2. **The fusion**, on one sentence; on 2 step 2 no fusion holds the second bar, the best +0.191:

   | | the 312, first 20 | the 220, first 50 | named | holds |
   |---|---|---|---|---|
   | `max(passage, window)` | +0.253 | +0.227 | +0.018 | yes |
   | the same + 0.1 · words | +0.250 | +0.191 | +0.020 | no |
   | the same + 0.3 · words | +0.212 | +0.109 | +0.041 | no |
   | `max(passage + 0.3 · words, window)` | +0.208 | +0.145 | +0.020 | no |
   | `max(passage + 0.3 · words, 1.2 · window)` | +0.269 | +0.236 | +0.007 | yes |
   | reciprocal ranks | +0.176 | +0.114 | +0.033 | no |

   The two that hold are 0.009 apart, within the 0.02 that the rule allows, so the one without a constant is taken. It
   holds the second bar by one sentence, 73 of the 220 where 72 are asked. No one kind of question that names a thing
   may lose more than 0.05 in the first 20: by the way taken none loses, the worst, the focused ones, being level, and
   by the other that holds the sweeps by type lose 0.026.

3. **Feedback**, the question joined with its 3 or 5 best windows: +0.236 and +0.245 of the 220 on the way taken, within
   0.02 of it without, by one sentence. Off. On the other way that held it is read as +0.241 and **+0.259**, which is
   7 sentences above the way taken and more than the 0.02. The stages were read one after another so that 12 subjects
   would not be fitted, and that way needs three constants of this embedding model and a second scan of every window for
   each question, so the choice stands; it is what to read again where the first 50 matter more than the time.
4. **The form**: at 512 dimensions +0.209 of the 220, under the bar. The store kept 1,024.

**The way that was taken: one sentence a window, 1,024 dimensions in half precision, a passage scored by the greater of
its own cosine and its best window's.** It has no weight that would have to be measured again for another
embedding model.

| the first 20 / 50 | today | with windows |
|---|---|---|
| the 312 | 0.15 / 0.25 | 0.41 / 0.53 |
| that share a word, 92 | 0.40 / 0.61 | 0.91 / 0.99 |
| that share none, 220 | 0.05 / 0.10 | 0.20 / 0.33 |
| sweeps by a question, 32 | 0.22 / 0.38 | 0.44 / 0.59 |
| questions that name a thing, 755 | 0.32 / 0.45 | 0.34 / 0.54 |

It reaches the first of the issue's targets, 0.40, and stops short of the second, 0.35.

The rule by which short pieces join was mended between two readings of all of this, for the lengths it gave on the
lifelong corpus: a run of short lines had gone on joining the piece before it, up to 958 characters. The numbers above
are of the rule that the bench cuts by. By the first one the other way that holds was ahead by 0.0227 without feedback
and would have been taken. So which of the two is taken hangs on a few sentences; that one sentence a window finds
the most of what shares no word, and that a word's weight costs some of it, does not.

How long a search takes is read in N1.2, on the store itself, and not here as the plan had it.

### The same way over the lifelong corpus

44,066 passages of real texts have 217,668 windows, 4.9 a passage where the made-up corpus has 9.9. No sentence is
planted there, so what is read is how much of what stands first comes from the documents of the topics that a question
was written from, over 18 questions:

| of the first 20 / 50 passages | mean | the least of 18 |
|---|---|---|
| today | 0.73 / 0.69 | 0.10 / 0.14 |
| with windows | 0.70 / 0.68 | 0.05 / 0.06 |

Windows neither add nor lose much by this measure, which cannot see what they are for: a passage of another topic that
tells of the thing in one sentence counts as a miss. No rule of N1.1 reads it. The agents' answers over this corpus are
held to a rule in N1.5.

### The other wording

Two more wordings of each of the 16 questions were written by a reader who saw the questions alone, and committed before
a reading. The three lists together, at the same number of passages:

| the first 20 / 50 | the 312 | the 220 |
|---|---|---|
| today, one wording | 0.15 / 0.25 | 0.05 / 0.10 |
| today, three | 0.18 / 0.26 | 0.13 / 0.19 |
| with windows, one | 0.41 / 0.53 | 0.20 / 0.33 |
| with windows, three | 0.48 / 0.62 | 0.32 / 0.50 |

The gain in the first 20 is 0.03 and 0.07, under the 0.15 by which an issue would follow. Over the lifelong corpus, with
the first two other things that each model's own recorded searches had looked for (16 of the 18 questions have such by
the open model), the share of the first 20 falls: from 0.70 to 0.62 by the open model's words and to 0.68 by Haiku's.
The nodes that the three lists together lie in hold no more either: by the count of 50, 0.79 of the sentences for 0.80
with windows off and 0.87 for 0.85 with windows on, and S0b fails as it does by one wording.

### The locator

A node leads by how many of the pool's best 50, 100, 200 or 400 passages lie in it, by the share of the node that they
are, or by how far their count is above chance. The plan names the last three depths; 50 was added before any was read.
The rules are those of `places.py`: S0b, that the five communities hold
half of the passages of a subject's papers and twice what they hold of the corpus, and are above the five largest on
more questions than chance gives; the same without the comparison for the planted sentences; and room, that they hold
0.25 more of the sentences than a turn finds without them.

**The pool is not the agent's search.** It is ranked in `hybrid`, without the bridge, over the best 400 passages of each
list: with windows off by `passage:0.3`, as the service ranks in that mode, and with windows on by `max:0@1.1`. What a
turn finds without the nodes, for the room, is its opening by the agent's `bridge` search over the best 200 of each
list, by `passage:0.1` with windows off and by `max:0@1.1` with them on, and one search by the question's words. As the
rows were typed, for `<set>` either `dev-cases-2` or `lifelong`:

```text
narrow.py nodes <set> <corpus> <cache> <folder> passage:0.1 passage:0.3    windows off
narrow.py nodes <set> <corpus> <cache> <folder> max:0@1.1 max:0@1.1        windows on
```

`dev-cases-2`, 16 questions, today's ranking and the arms that hold the most:

| the five communities by | S0b: held, times the corpus's, above the largest | the sentences | room | above today's |
|---|---|---|---|---|
| the topics' centres, today | 0.16, 0.8, 4 of 15 | 0.13, 0.5 times | no | |
| the same, the question embedded as a query | 0.16, 0.7, 2 of 15 | 0.15, 0.6 times | no | 3 of 6 |
| the count of 50, windows off | 0.75, 1.7, 7 of 12 | 0.80, 1.98 times | yes, 0.80 for 0.27 | 11 of 13 |
| the count of 50, windows on | 0.87, 2.3, **11 of 15, p 0.059** | 0.85, 2.3 times | yes, 0.85 for 0.50 | 13 of 15 |
| the surprise of 50, windows on | 0.75, 2.8, 6 of 14 | 0.78, 2.8 times | yes, 0.78 for 0.50 | 11 of 14 |
| the count of 400, windows off | 0.49, 1.2, 9 of 15 | 0.50, 1.4 times | no, 0.50 for 0.27 | 11 of 14 |
| the count of 100, windows on | 0.85, 2.2, 10 of 16 | 0.85, 2.3 times | yes, 0.85 for 0.50 | 12 of 15 |

The lifelong corpus: S0b on the 13 of its 18 questions that stand off the ceiling, where the largest five do not already
hold what the best could:

| the five communities by | held, times the corpus's | above the largest | above today's, of the 18 |
|---|---|---|---|
| the topics' centres, today | 0.69, 3.9 | 10 of 13, p 0.046 | |
| the count of 50, windows off | 0.62, 2.7 | 10 of 13, p 0.046 | 7 of 16 |
| the count of 50, windows on | 0.72, 3.1 | 10 of 13, p 0.046 | 11 of 18 |

**No arm holds every rule on `dev-cases-2`.** With windows off, by which the plan decides (D7), the count of 50 fails
S0b twice, at 1.7 times the corpus's share where 2 is asked and above the largest on 7 of 12 questions where 10 are, and
the sentences at 1.98 times. With windows on it fails by one question, 11 of 15 where 12 are asked. Over the lifelong
corpus, where S0b is held by today's ranking too, it holds. A deeper pool does worse on `dev-cases-2`, as it fills with
passages that are near to every question of a trade, and to divide by a node's size does not mend it. By the plan's
table `find_nodes` stays as it is and `context.places` is not opened.

What the table did not foresee is how far the pool is ahead of today's ranking where S0b fails for both: 0.80 and 0.85
of a subject's sentences where the centres hold 0.13, above them on 11 of 13 and 13 of 15 questions, and level with them
on real texts. The chance of that, 0.011 and 0.004 one-sided, is of the best of 12 arms on the same 16 questions and at
the depth that was added; at a depth of the plan it is 0.50 by the count of 400 with windows off, 11 of 14 (0.029), and
0.85 by the count of 100 with windows on, 12 of 15 (0.018). Whether `find_nodes` should take the pool for its own sake
was put to the owner in #514, who took it with windows off ([the decision](#the-decision)). What TQ-6 left open is
answered: the question embedded as a query does not help a centre.

### To know

- One of about 3,300 requests of the lifelong corpus's windows was refused by a firewall before the model server, which
  reads the bodies; the same texts passed in smaller ones. A client halves a refused request, and leaves
  out a window that is refused by itself; where each text of a request is refused, as by a wrong key, it stops.

## The store and what it costs (N1.2, issue #523)

**Built on the branch `n1/n1.2-windows` and not merged** (PR #530, closed). There a corpus that bound a profile of
the kind `windows` got its windows by a command, over the gateway that its passages were embedded by:

| corpus | passages | windows | minutes | refused |
|---|---|---|---|---|
| `dev-cases-2` | 3,200 | 31,771 | 1.3 | 0 |
| `test-cases-2` | 3,200 | 31,844 | 1.5 | 0 |
| lifelong | 44,066 | 217,668 | 11.1 | 0 |

The 281,283 windows of the three took 733 MB, 2.7 KB each: three rows of 1,024 numbers in half precision fill a page of
8 KB. No other row, passage or map changed; each corpus kept its eleven other profiles.

**A scan of them all was fast enough**, so no index was made. The rule was 95 of 100 calls within a second with eight at
once, over the larger corpus, on the defaults of Compose and with the other two corpora in the same table:

| seconds, the median / of 95 in 100 | 1 at once | 4 | 8 |
|---|---|---|---|
| the scan of the windows | 0.34 / 0.41 | 0.41 / 0.46 | 0.50 / 0.73 |
| `POST /search`, without windows | 1.23 / 1.42 | 1.52 / 1.70 | 2.75 / 3.39 |
| `POST /nodes:search` | 0.10 / 0.23 | 0.12 / 0.35 | 0.15 / 0.30 |
| the agent's `search` for 12 things | 14.7 / 15.0 | 18.1 / 18.7 | 41.2 / 42.4 |

48 calls of each at each number at once, and 8 of the search for 12 things. The scan was timed at the database, the
other three over HTTP with the question's embedding.

- The first form of the store took 1.11 / 2.47 seconds at eight. Its vectors were kept in their rows, and PostgreSQL
  then moved out the next largest thing, the profile's id, and looked it up once a window. The ids were then kept in
  the row too, and a test held that nothing of a row lay beside it.
- If the time grows with the windows, the rule would hold to about 300,000 of them in a corpus. Past that the plan's
  next step was an index for each such corpus, made behind the same function.
- **A search for 12 things is over the plan's 5 seconds without any window**: its things are asked one after another,
  and a `POST /search` over 44,066 passages takes 1.2 seconds, about as much of it for the scan of the passages' own
  vectors as for the search by words. One call with several vectors is issue #534. The three rows that have no window
  in them are those that `narrow.py timed` reads.

## Search over the windows (N1.3, issue #515)

**Built on the branch `n1/n1.3-search` and not merged** (PR #531, closed). There `POST /search` ranked a passage by
the greater of its own cosine and its best window's where its corpus bound windows. Everything below was asked of the
running service, over the same corpus of today's build and of that one.

### What it finds

On `dev-cases-2`, in `bridge`, the agent's mode; the planted sentences whose passage is in the first 20 or 50:

| | n | today, 20 | with windows, 20 | today, 50 | with windows, 50 | #515 asks |
|---|---|---|---|---|---|---|
| subjects | 312 | 48 (0.154) | **125 (0.401)** | 79 (0.253) | 163 (0.522) | 0.274 in 20 |
| of them, share no word with the question | 220 | 11 (0.050) | 41 (0.186) | 23 (0.105) | **72 (0.327)** | 0.325 in 50 |
| of them, share a word | 92 | 37 (0.402) | 84 (0.913) | 56 (0.609) | 91 (0.989) | |
| how the trades differ | 32 | 7 | 14 | 12 | 19 | |
| questions that name a thing | 755 | 245 (0.325) | 259 (0.343) | 340 (0.450) | 407 (0.539) | no more than 0.02 lost in 20 |

Both bars held, the second by nothing to spare: 72 sentences where 72 are asked. Of the issue's targets, 0.40 and 0.35,
the first was reached and the second was not. No kind of question that names a thing lost a sentence in the first 20.
The nearest were the rosters, level at 142 of 247; the chains went from 0 to 9 of 180.

**`test-cases-2` was read once**, after the way was frozen, in `bridge`:

| | n | today, 20 | with windows, 20 | today, 50 | with windows, 50 |
|---|---|---|---|---|---|
| subjects | 312 | 35 (0.112) | **121 (0.388)** | 55 (0.176) | 154 (0.494) |
| of them, share no word with the question | 223 | 2 (0.009) | 38 (0.170) | 6 (0.027) | **67 (0.300)** |
| of them, share a word | 89 | 33 (0.371) | 83 (0.933) | 49 (0.551) | 87 (0.978) |
| how the trades differ | 32 | 10 | 14 | 13 | 18 |
| questions that name a thing | 755 | 259 (0.343) | 264 (0.350) | 372 (0.493) | 405 (0.536) |

The gains, +0.276 and +0.273, were above the +0.12 and +0.22 that the plan asked of the way, from a lower start than on
`dev-cases-2`. Of the questions that name a thing one kind lost in the first 20: the chains, 13 to 9 of 180, a loss of
0.02 where 0.05 is allowed.

### What it shows

A result's preview is 200 characters of its passage, those that hold the words of the question. On the branch, where a
window was nearer than the passage, it showed that window, with the words where both had room. Over the first 20
results in `bridge`:

| | today | with windows |
|---|---|---|
| the planted sentence of a subject is in the preview | 34 of 48 | 123 of 125 |
| the same, of a question that names a thing | 145 of 245 | 193 of 259 |
| the name asked for is in the preview, where the passage holds it | 253 of 278 | 286 of 294 |
| a bridge's preview holds a name that it came by | 505 of 524 | 309 of 381 |

The last row is the price. A bridge that a window found too showed the window and not always the name, which the
answer gives beside it, in `via`. Without that the first row would be 104 of 125 and the third 258 of 294.

### What it costs

The lifelong corpus, 44,066 passages with 217,668 windows, on the defaults of Compose. The rows of today are those of
N1.2:

| seconds, the median / of 95 in 100 | 1 at once | 4 | 8 |
|---|---|---|---|
| `POST /search`, today | 1.23 / 1.42 | 1.52 / 1.70 | 2.75 / 3.39 |
| `POST /search`, with windows | 1.74 / 1.96 | 2.13 / 2.46 | 3.64 / 5.45 |
| the agent's `search` for 12 things, today | 14.7 / 15.0 | 18.1 / 18.7 | 41.2 / 42.4 |
| the same, with windows | 19.3 / 21.0 | 23.2 / 24.8 | 36.2 / 37.2 |

Windows added half a second to a search asked alone. No statement was ended by the service's limit of 5 seconds, which
holds for one statement and not for the search; the slowest search took 5.6 seconds. The search for 12 things is over
the plan's 5 seconds without windows and was so with them. Its two readings at eight at once, 41 seconds and 36, are
of eight calls each and tell of no gain. A scope that holds the whole corpus took 2.4 seconds where it takes 1.7, and
with eight at once 4.1 where it takes 3.2.

### Without windows

480 searches over two corpora that bound none, in each mode, whole and inside a scope, asked of both builds: 470 gave
the same passages, roles, previews and parts. The same build asked twice gave 469: the model server's vectors of one
question differ in the fourth place, and near ties change places.

## The agents' reading (N1.5, issue #524)

### What was asked

One pass of the 86 questions of `test-cases-2` on each model, under `window-200k`, and of the 18 questions over the
lifelong corpus under `window-64k`. Beside the first, plain retrieval without an agent: with one search on all 86, and
with two on the 40 sweeps, profiles and lists. «Before» is the recorded passes of
[A5H.3](agent-map-and-cases.md#the-first-reading), «after» the same stand and corpora with the search of the branch
`n1/n1.3-search` and `windows` bound.

The agent is the same. Its profile has the same id; since then its code gained only tracing and a limit on how many
variants a word search with brackets opens into; and the fixed start of Haiku's prompt, the system text and the tools, is
of the same size, 7,824 tokens. Both models were read at once, for 4.04 USD of the 10 allowed. `tools/agent/paired.py`
reads the rules and asks no model.

### The rules

| | `claude-haiku-5-5` | the open model |
|---|---|---|
| **1 gain**: the 16 sweeps that name nothing, mean recall | **0.391 to 0.566, p 0.002**; ahead on 9 of 9 that differ | **0.338 to 0.498, p 0.013**; ahead on 10 of 13 |
| of them the 12 by a subject | 0.260 to 0.433, p 0.008 | 0.224 to 0.413, p 0.004 |
| **3 harmless**: profiles, lists and chains, 26 | holds, +0.033 | holds, +0.047 |
| the first gate's five rules | all hold, as before | all hold; the first was missed before |
| **4 cost**: tool calls a question | holds, 9.5 to 9.2 | holds, 7.3 to 6.5 |
| USD a question | 0.0114 to 0.0111 | 0.0188 to 0.0153 |
| **5 real corpus**: documents of the subject cited, the mean of 18 | holds, 17.3 to 16.8, behind by p 0.37 | holds, 7.9 to 9.7 |
| marks inside the subject | 0.79 to 0.79 | 0.78 to 0.76 |

Rule 1 holds on both models at the first look, so nothing was asked again. With two models each tested at 0.05, one of
them would show a gain by chance about once in ten times. Here the weaker result has p 0.013.

### Told in other words

Rule 2 only reports; nothing passes or fails by it. Of the 312 sentences of the twelve subjects, by whether they share a
word with their question; a sentence is cited where the answer marks its passage:

| | share a word, 89: before, after | share none, 223: before, after |
|---|---|---|
| the search that the loop opens a turn with returns | 33, **83** | 2, **38** |
| any tool returns, Haiku | 80, 89 | 9, 55 |
| the answer cites, Haiku | 75, 89 | 6, **46** |
| any tool returns, the open model | 61, 84 | 11, 47 |
| the answer cites, the open model | 61, 84 | 9, **45** |

The first row is the surest of them: no model has a part in it, and it is the same on both. What the models find by
searches of their own adds little to it, 17 and 9 of the 223, over 24 and 17 searches. Plain retrieval, which asks the
same search once, goes from 0.19 and 0.18 of the sweeps to 0.35 on both models.

The corpus repeats its sentences: the 312 are copies of 93. With windows Haiku and the open model found every copy of
38 and 35 of them, where they find 20 and 19, and no copy of 52 and 55, where it is 70 and 71.

**The size of the gain is less sure than the gain**, for two reasons on Haiku:

- one pass differs from the next. A5H set aside a pass of the same earlier build that it had begun before the
  communities were described. It holds the twelve sweeps by a subject on Haiku, and there their recall is 0.356 and not
  0.260: 30 of the 223 were cited, for the model's own searches had found more. Against that pass the gain is 0.077, and
  the paired test does not show it (p 0.17). The rule was written against the recorded pass and holds against it;
- to cite is not always to answer. Haiku names passages in order to leave them out («none says they stayed away from
  work»): 23 of its 135 cited sentences with windows, and 14 of 81 without. Less those, the 16 sweeps gained 0.153 and
  not 0.174, with the same p, and 29 of the 223 were cited where 5 are. The open model does not do so.

### By family

Mean recall, before and after:

| | Haiku | the open model |
|---|---|---|
| one fact, and follow-ups, 16 | 1.00, 1.00 | 1.00, 1.00 |
| profiles, 10 | 1.00, 1.00 | 0.92, 0.91 |
| lists, 10 | 0.75, 0.77 | 0.76, 0.86 |
| chains, 6 | 0.82, 0.94 | 0.76, 0.80 |
| sweeps by type, 4 | 1.00, 0.99 | 0.93, **0.73** |
| sweeps of no name, by a question, 4 | 0.79, 0.96 | 0.68, 0.75 |
| sweeps of no name, by a subject, 12 | 0.26, 0.43 | 0.22, 0.41 |
| overviews, 4 | 0.91, 0.94 | 0.97, 0.84 |

- **The two falls that are large** are the open model's, in families that no rule reads. `sweep-4` asks which
  periodicals there are and who prints each or writes to it; with windows the answer told who writes in them, and held
  none of 48 where it holds 44. In the pass that A5H set aside, without windows, it held 12. Two of its four overviews
  named one topic fewer each. One pass cannot tell either from chance.
- **The first rule of the first gate** asks for support, the share of an answer's marks that lead to a passage planted
  for the question, no more than 0.05 below plain retrieval's. Without windows the open model misses it because of one
  answer that strayed from its question. With them its support was 0.967, where 0.939 was asked. Haiku's was 0.935,
  where 0.931 was asked, a hair above: plain retrieval's rose to 0.981, and its own fell from 0.951, mostly by two
  answers. `sweep-5` marked ten passages that it lists as not about the question, and `profile-2` six true mentions of
  the firm on a line with a planted sentence.

**The tools used**, calls a turn over the 86, before and after: Haiku `search` 3.2, 3.0, `read` 3.0, 3.1, `facet` 1.0,
0.8, `find_entities` 0.8, 0.8, `notes` 0.3, 0.2; the open model `read` 3.0, 2.8, `search` 2.4, 2.1, `find_entities` 0.6,
0.4, `facet` 0.2, 0.1. Each turn holds one `map`, the loop's own. In all 86 turns Haiku called `find_nodes` once and
twice, the open model three times and once, so these questions do not read the map's locator (issue #514).

### Over the real corpus

The lifelong corpus has nothing planted, so what is read is which documents of the subject an answer cites. The 18
questions, before and after:

| | Haiku | the open model |
|---|---|---|
| documents of the subject cited, the mean | 17.3, 16.8 | 7.9, 9.7 |
| subjects cited, where a question has several, of 14 | 14, 13 | 9, 13 |
| marks that lie in the subject, the mean | 0.79, 0.79 | 0.78, 0.76 |
| tool calls a turn | 19.8, 20.7 | 14.8, **20.7** |
| seconds a turn, the median; USD a question | 96, 114; 0.026, 0.027 | 164, 215; 0.034, **0.044** |
| a `search`, seconds, the median | 1.0, 1.6 | 1.9, 2.8 |

**Rule 5 holds and nothing more: on real texts the windows bring no gain that this measure shows.** Its questions ask
for a subject that fills whole documents, which the vector of a passage finds as well; N1.1 read the same
[without a model](#the-same-way-over-the-lifelong-corpus). The gain above is of a sentence that differs from the
passage around it, and how often a real question asks for one is not known.

Rule 4 is read over the 86 questions. Over these 18 the open model would miss it, at 1.40 times the calls and 1.31
times the price. One turn decides it: `place-13` made 80 calls where it made 11, 19 of them a `read` with the same mistake
in its scope, ran out of its 40 steps and answered with what it had. Without it the two are 1.15 and 1.18.

### Read by eye

Twenty answers of each model, drawn by a seed, were read against the scorer by a reader who had no part in the rest. Of
195 items of Haiku three are credited where the reader would not, or not in full: a maker that the answer names and sets
aside, a member of a list told with one of its two roles, a keeper told in part wrongly. Of 184 of the open model one is,
a member with one role of two; and `comparison-12`, which holds both right values, adds two of another machine. Nothing
that was told went without credit.

**None of the missed sentences of the six sweeps that were drawn had been returned by a tool.** Over all twelve by a
subject the tools returned 9 and 2 more of the 223 than the answers cite, so what is not told was nearly always not
found. Where something is missing, Haiku says that its answer may not be whole in 5 of 5 answers, and the open model in 0
of 7; its `sweep-10` names two documents and says that none tell of mice.

### What stayed poorly found

Three subjects, with windows too: vermin in the stores, wages paid late or in part, and smoke in the rooms, where the
answers cited 2 to 9 of 26; of the wages the open model cited 3, and 7 without windows. Most of their sentences tell
the thing by its signs («wet wood was put on, and the whole house smelt of it for a week»): the vector of one sentence
does not hold that either.

## The decision

**The owner, 2026-12-30: the store of sentence windows is not merged.** The graph is to grow in the background without a
pause and to gather large sets of documents. There the windows are a standing charge on indexing, on memory and on the
time of a search, and what they give is mostly of one made-up construction, a sentence that differs from the passage
around it, and not of real texts. PRs #530 and #531 are closed without a merge and their branches kept as the record of
this report; issues #523 and #515 are closed with them.

What N1 found for moving over a large graph fast, with no further vector in the database, is the work of epic #535:

- **`find_nodes` by the pool** (#514): the five communities that hold the most of the best 50 passages of today's
  `hybrid` search, windows off. On a made-up corpus they hold 0.80 of a subject's sentences where those by the topics'
  centres hold 0.13. On the real one they
  are not ahead, 0.62 of a subject's passages for 0.69, and it costs a search where the centres cost a tenth of a
  second;
- **a search for several things in one call** (#534): twelve take 15 seconds asked alone and 41 with eight at once,
  since they are asked one after another. With it the other wording is read again: three wordings of a question, at the
  same number of passages and without a window, put 0.13 of the 220 into the first 20 where one puts 0.05;
- **a result of a search that tells which communities hold more of what it found** (#536): in 86 turns of the build
  that stays Haiku called `find_nodes` once and the open model three times, so a better locator alone changes no
  answer;
- one paid reading of the three together, on both models (#537).

The setting that shows a model the places of a question, `context.places`, stays off: no arm of the locator held the
rules that would open it, [above](#the-locator).
