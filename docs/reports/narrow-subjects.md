# Narrow subjects: search by sentence windows and the map's locator, milestone N1 (epic #520)

The plan is [`docs/plans/narrow-subjects.md`](../plans/narrow-subjects.md); every rule that is read here was written
there before a number was, and what was added to it is told where it is read. Of the lifelong corpus the report gives
counts only: no name, title or text. What it quotes is of the made-up corpora.

## The bench and the choice (N1.1, issue #522)

### What was asked

A passage's vector is of all its sentences, and a topic's centre is of all its passages, so a meaning that fills a small
part of either is lost in it. Two questions were put without a model, by `tools/agent/narrow.py`:

- which way of ranking passages by windows of their sentences finds what is told in other words than the question's,
  and loses nothing of what a name finds;
- whether the best passages of that search, counted by the community they lie in, lead to the places of a subject.

What is searched for are the 1,099 sentences planted in `dev-cases-2`: 755 for its 46 questions that name a thing, 32
for the 4 that ask how the trades differ, and 312 for the 12 subjects, of which 220 share no word with their question.
`test-cases-2` was not read. The candidates are the best 200 of each list, ranked as the agent's `bridge` search ranks
them.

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
   holds the second bar by one sentence, 73 of the 220 where 72 are asked.

3. **Feedback**, the question joined with its 3 or 5 best windows: +0.236 and +0.245 of the 220 on the way taken, within
   0.02 of it without, by one sentence. Off. On the other way that held it is read as +0.241 and **+0.259**, which is
   7 sentences above the way taken and more than the 0.02. The stages were read one after another so that 12 subjects
   would not be fitted, and that way needs three constants of this embedding model and a second scan of every window for
   each question, so the choice stands; it is what to read again where the first 50 matter more than the time.
4. **The form**: at 512 dimensions +0.209 of the 220, under the bar. The store keeps 1,024.

**The way that is built: one sentence a window, 1,024 dimensions in half precision, a passage scored by the greater of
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
are of the rule that ships. By the first one the other way that holds was ahead by 0.0227 without feedback and would
have been taken. So which of the two is built hangs on a few sentences; that one sentence a window finds the most of
what shares no word, and that a word's weight costs some of it, does not.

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
is put to the owner in #514. What TQ-6 left open is answered: the question embedded as a query does not help a centre.

### To know

- One of about 3,300 requests of the lifelong corpus's windows was refused by a firewall before the model server, which
  reads the bodies; the same texts passed in smaller ones. A client halves a refused request, and leaves
  out a window that is refused by itself; where each text of a request is refused, as by a wrong key, it stops.

## The store and what it costs (N1.2, issue #523)

A corpus that binds the profile `sentence` gets its windows by a command, `python -m ig_ingestion.windows`, over the
gateway that its passages were embedded by:

| corpus | passages | windows | minutes | refused |
|---|---|---|---|---|
| `dev-cases-2` | 3,200 | 31,771 | 1.3 | 0 |
| `test-cases-2` | 3,200 | 31,844 | 1.5 | 0 |
| lifelong | 44,066 | 217,668 | 11.1 | 0 |

The 281,283 windows of the three take 733 MB, 2.7 KB each: three rows of 1,024 numbers in half precision fill a page of
8 KB. No other row, passage or map changed; each corpus kept its eleven other profiles.

**A scan of them all is fast enough**, so there is no index. The rule was 95 of 100 calls within a second with eight at
once, over the larger corpus, on the defaults of Compose and with the other two corpora in the same table:

| seconds, the median / of 95 in 100 | 1 at once | 4 | 8 |
|---|---|---|---|
| the scan of the windows | 0.34 / 0.41 | 0.41 / 0.46 | 0.50 / 0.73 |
| `POST /search`, without windows | 1.23 / 1.42 | 1.52 / 1.70 | 2.75 / 3.39 |
| `POST /nodes:search` | 0.10 / 0.23 | 0.12 / 0.35 | 0.15 / 0.30 |
| the agent's `search` for 12 things | 14.7 / 15.0 | 18.1 / 18.7 | 41.2 / 42.4 |

48 calls of each at each number at once, and 8 of the search for 12 things. The scan is timed at the database, the other
three over HTTP with the question's embedding.

- The first form of the store took 1.11 / 2.47 seconds at eight. Its vectors were kept in their rows, and PostgreSQL
  then moved out the next largest thing, the profile's id, and looked it up once a window. The ids stay in the row too
  now, and a test holds that nothing of a row lies beside it.
- If the time grows with the windows, the rule holds to about 300,000 of them in a corpus. Past that the plan's next
  step is an index for each such corpus, made behind the same function.
- **A search for 12 things is over the plan's 5 seconds without any window**: its things are asked one after another,
  and a `POST /search` over 44,066 passages takes 1.2 seconds, about as much of it for the scan of the passages' own
  vectors as for the search by words. By the plan one call with several vectors is put to the owner as an issue, and not
  built here.
