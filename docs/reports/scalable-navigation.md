# Scalable navigation, milestone N2 (epic #535)

The plan is [`docs/plans/scalable-navigation.md`](../plans/scalable-navigation.md). Each package fixed its rules
before it read a number, and they are told here where they are read. Of the lifelong corpus the report gives shares,
counts and times only: no name, title or text.

What came of it so far:

- **N2.1.** `find_nodes` goes by the first 50 passages of a search. On the made-up corpus that the way was chosen
  on, its first five communities hold 0.83 of a narrow subject's sentences, where they held 0.13; on the one kept
  apart, read once, 0.50 where they held 0.21. On the real corpus they hold a little less than before on the
  questions below the ceiling, 0.61 for 0.69. A call takes as long as a search, 1.1 s where it took 0.1, and 3.15 s
  for 95 in 100 with eight at once, which misses the 1.0 s that was set.
- **N2.2.** A search for twelve things takes 3.1 s where it took 14.2, and 3.4 s for 95 calls in 100 against the
  5.0 s that was set: navigation answers several questions in one request, with one pass over the vectors, and the
  agent sends its things in four such requests at once. Three wordings of a question find no more than one does in
  the agent's mode, so nothing is told to the model about them. The exact scan of the vectors passes 1.0 s with
  eight at once between 30 and 44 thousand passages, so an index is asked for in issue #542.

## N2.1. `find_nodes` by the passages of a search (issue #514)

### What was asked

`find_nodes` compared a question with the centre of each topic. A subject that is a small part of a topic is averaged
away in that centre. [N1](narrow-subjects.md#the-locator) read twelve other ways without a model and found one that
needs no new vector: take the best 50 passages of today's `hybrid` search and count the nodes in which they lie. This
package builds it into `POST /nodes:search` and reads it through the running service.

The corpora are those of N1: `dev-cases-2`, a made-up one of 3,200 passages in which a subject is a sentence in papers
about something else, with 16 questions that name nothing; and the lifelong corpus of real texts, 44,066 passages,
with 18 questions, of which 13 stand below the ceiling, where the five largest communities do not already hold as
much as the best five could. What is read is the share of what bears on a question that lies in the five communities
put first for it: on `dev-cases-2` the sentences planted for a subject, and for the rule S0b the passages of the
papers that hold them; on the lifelong corpus the passages of the documents of a question's rubrics.

### The rules

Written on 2026-12-30, before the first reading of the package:

| Rule | What it decides |
|---|---|
| A, vectors alone | The 50 best passages by cosine replace the `hybrid` ones, at about half the price of a call, if on `dev-cases-2` the five communities hold at least 0.75 of a subject's sentences and no less than the `hybrid` pool less 0.03, and on the lifelong corpus no less than the `hybrid` pool less 0.03 |
| B, the tail by centres | The nodes that hold none of the 50 follow in the order of the topics' centres only if with that tail the five communities hold at least 0.66 on the lifelong corpus, within 0.03 of what the centres held alone; else that ranking and its centring are removed |
| C, the candidates | The service keeps its 200 candidates of each list if the count by them is within 0.02 of the count by 400, which N1 measured; else `find_nodes` takes 400 |
| Time | 95 calls in 100 within 1.0 s on the lifelong corpus with eight at once, the embedding counted. A miss is reported with what each part takes and does not stop the package: an index of the vectors is N2.2's question |
| Served | Through the running service the five communities hold at least 0.75 of a subject's sentences on `dev-cases-2`, and on the lifelong corpus no less than 0.59, which is 0.10 under what the centres held; then `test-cases-2` is read once |

### Before the build

Read on the build before the change. The rows of the centres and of 400 candidates are those of the bench's
command, `tools/agent/narrow.py nodes`. The rows of 200 candidates and of the tail by centres, the counts under
rules A to C, and the parts of a call further down were read with one-off changes of the bench that are not kept:
the command reads 400 candidates and has no arm for a tail. The median share that the first five communities hold,
and on how many of the questions that differ a way is above the centres:

| The communities by | `dev-cases-2`: sentences | S0b, the papers' passages | above the centres | lifelong: S0b, 13 questions | above the centres |
|---|---|---|---|---|---|
| the topics' centres, as served | 0.13 | 0.16 | | 0.69 | |
| the topics' centres, the question embedded as a query | 0.15 | 0.16 | 3 of 6 | 0.69 | 6 of 12 |
| the 50 of `hybrid`, 400 candidates | 0.80 | 0.75 | 11 of 13 | 0.62 | 7 of 16 |
| the 50 of `hybrid`, 200 candidates | 0.85 | 0.86 | 10 of 13 | 0.61 | 7 of 17 |
| the 50 by cosine alone | 0.31 | 0.34 | 11 of 14 | 0.72 | 11 of 16 |
| the 50 of `hybrid`, 400, then the tail by centres | 0.80 | 0.75 | 11 of 13 | 0.62 | 9 of 16 |

- **A: the `hybrid` pool stays.** By cosine alone the communities hold 0.31 of a made-up subject's sentences, far
  under 0.75: 92 of the 312 sentences share a word with their question, and the words find them. The two pools
  share 13.5 of their 50 passages at the median on `dev-cases-2` and 18 on the lifelong corpus.
- **B: the centres go.** The 50 passages lie in 17 to 19 communities at the median. They lie in fewer than
  five on none of the 16 questions of `dev-cases-2` and on 2 of the 18 of the lifelong corpus, so the tail seldom
  enters the first five, and with it the share stays 0.62, under 0.66. A node that holds none of the 50 is not
  returned.
- **C: the service's 200 candidates stay.** On the lifelong corpus the count by 200 is within 0.01 of the count by
  400. On `dev-cases-2` it is 0.05 above it for the sentences and 0.11 for S0b, which is outside the 0.02 that the
  rule wrote, on the side that the rule did not foresee: it was written against a loss. Its letter says 400. The 200
  were taken, since they lose 0.01 on the lifelong corpus, inside the rule's 0.02, and nothing on the made-up one,
  need no setting of their own, and make the pool the very passages that `search` would list. The first 50 by 200
  candidates differ from those by 400 on 14 of 16 questions and on all 18: with 400 more passages enter that hold a
  word of the question and are far from it. This departs from the rule's letter and is the owner's to accept or to
  reverse, by one argument of the call.

### Through the running service

`tools/agent/places.py` asks the agent's own tools of the stack. The first five communities that `find_nodes` gives:

| | Before, by the centres | Now, by the passages of a search |
|---|---|---|
| `dev-cases-2`, 16 questions: a subject's planted sentences, the median | 0.13, 0.5 times the corpus's share | **0.83**, 2.1 times |
| the same, S0b: the passages of its papers; above the five largest communities | 0.16; on 4 of 15 | 0.82; on 8 of 13 |
| the same: what the first five topics hold | 0.04 | 0.77 |
| lifelong, the 13 questions below the ceiling: the passages of a subject's documents | 0.69, 3.9 times | 0.61, 3.6 times |
| the same, above the five largest communities | on 10 of 13 | on 10 of 13 |
| lifelong, all 18 questions | 0.79, 3.5 times | 0.78, 3.7 times |
| lifelong, all 18: what the first five topics hold | 0.40 | 0.44 |
| `test-cases-2`, 16 questions, read once: a subject's planted sentences, the median | 0.21 | **0.50**, 1.6 times |
| the same, S0b: the passages of its papers; above the five largest communities | 0.15, 0.6 times | 0.52, 1.5 times; on 7 of 15 |
| the same: what the first five topics hold | not read | 0.38 |

Both served bars hold: 0.83 against 0.75, and 0.61 against 0.59. The served count stands under the bench's row of
200 candidates on `dev-cases-2`, by 0.02 for the sentences and by 0.04 for S0b: the service breaks a tie by the
better passage and the bench by reference, and the fifth community is often one of several that hold as many.

**The set kept apart shows less.** `test-cases-2` was read once, after the way and its depth were fixed on
`dev-cases-2`, and the rule set it no bar. Its five communities hold 0.50 of a subject's sentences where the centres
held 0.21 (the reading of A5H.3), which is under the 0.75 that `dev-cases-2` was held to. By question it falls three
ways: on 6 of the 16 they hold 0.77 or more, on 5 between 0.38 and 0.62, and on 5 they hold 0.27 or less, where the
search for the question does not put the subject's passages among its first 50. The communities of the passages that
a turn opens with, which is another search and a count by `facet`, hold 0.62 there and miss other questions. So of
the gain on `dev-cases-2` a part is of the set that the depth and the candidates were chosen on.

S0b, the rule by which a corpus's places would be shown to a model, is still missed on all three corpora: the five
communities are above the five largest on 8 of the 13 questions that differ on `dev-cases-2`, on 7 of 15 on
`test-cases-2`, and on 10 of 18 on the lifelong corpus. So `context.places` stays off, as the plan decided.

### What a call costs

`tools/agent/narrow.py timed` over the lifelong corpus, 48 calls of each kind, on the Compose defaults. Seconds, the
median and for 95 calls in 100:

| | One call | Four at once | Eight at once |
|---|---|---|---|
| `POST /nodes:search`, before | 0.10 / 0.23 | 0.12 / 0.35 | 0.15 / 0.30 |
| `POST /nodes:search`, now | 1.09 / 1.26 | 1.23 / 1.42 | 2.70 / 3.15 |
| the same, a second run | 1.10 / 1.31 | 1.43 / 1.98 | 2.99 / 3.69 |
| `POST /nodes:search` under a `parent`, the second run | 0.78 / 0.94 | 0.82 / 1.00 | 1.24 / 1.71 |
| `POST /search`, `bridge` | 1.23 / 1.54 | 1.52 / 2.09 | 2.67 / 3.34 |

**The time rule is missed:** 3.15 s for 95 in 100 with eight at once, and 3.69 s in a second run, against 1.0 s. A
call is now a search and costs what a search costs. Under a `parent` it is quicker than over the corpus, though the
`parent` asked was the widest there is, the largest community of the map's top level: the vectors read are then the
scope's, and not every vector of the corpus. No call met the statement's limit of 5 s. The parts of a call over the
corpus, each run by itself against the same database, 36 times:

| Part | One call | Eight at once |
|---|---|---|
| the gateway: the route and the question's vector | 0.06 / 0.18 | 0.07 / 0.42 |
| the words, `lexical_search_v1` | 0.47 / 0.64 | 0.54 / 1.18 |
| the vectors, `dense_search_v1`, a scan of every passage | 0.47 / 0.54 | 1.68 / 2.80 |
| the vectors of the passages that the words alone found | 0.04 / 0.14 | 0.05 / 0.71 |
| the nodes of the 50 passages | 0.01 / 0.01 | 0.01 / 0.02 |

The count by node is a hundredth of a second. Alone, the two scans share the time; with eight at once the scan of
the vectors takes most of it. That scan and its index are N2.2's question (#534), for `search` and for this alike.

### To know

- **The gain is shown on a made-up corpus.** On real texts the five communities hold a little less than by the
  centres on the questions below the ceiling (0.61 for 0.69) and the same on all 18 (0.78 for 0.79): there a subject
  fills whole documents, and a topic's centre sees it.
- **On real texts the vectors alone did best,** 0.72, above the centres on 11 of 16 questions, and on the made-up
  corpus worst, 0.31. Rule A was written for the made-up corpus's bar and keeps `hybrid`. Which pool serves a real
  corpus better is not settled by 18 questions; it is one constant of `ig_navigation.nodes`.
- **By itself the locator will change few answers.** In the 86 turns of the recorded passes of today's build
  `find_nodes` was called once by one model and three times by the other. Its use depends on N2.3.
- **What the agent's tool says changed with it.** Its description tells what `score` and `concepts` now are, and its
  result gives `total`, the number of nodes that hold one of the passages, which it left out while every node was
  ranked. Both are read in N2.4. The description is 52 characters longer, so the tools and the system text take
  9,723 tokens by the profiles' estimate where they took 9,699, and the profile `window-64k` has 95 tokens to spare
  under its second rule where it had 119: a tool's description that grows by more than that needs room made for it.
- **`score` is of the passages that were found.** A small `parent`, or a small corpus, has fewer than 50, and then a
  score of 1.0 may stand for three passages. A passage sealed after the newest epoch lies in no topic yet: it counts
  in the pool and in no node, and a pool of such passages alone lists no node.
- **Two other callers of the route read another thing now.** The second baseline of the agent's gate takes its scope
  from the first topic that `find_nodes` gives, so its recorded passes are of the ranking by centres. And the gate
  of the scope's operations (`tools/compose/scope_gate.py`) asks the route with a passage's text of up to 2,000
  characters, which is now a search for hundreds of words: its published count is of the removed ranking, and it was
  not run again. Neither decides this package.

## N2.2. A search for several things (issue #534)

### What was asked

The agent's `search` takes a query that names up to twelve things and looks for each by itself. It asked navigation
for them one after another, and each request scanned the corpus's vectors and its words anew: over the 44,066
passages of the lifelong corpus a call for twelve things took 14.2 s at the median and 15.3 s for 95 calls in 100.
The package asks three things, without a model and without a new store: the cheapest way in which such a call takes
5 s or less; whether three wordings of a question find more than one does when each has its own passages; and from
which size of a corpus the exact scan of the vectors needs an index.

### The rules

Written on 2026-12-30, before the first reading of the package:

| Rule | What it decides |
|---|---|
| T, the way | Three ways, the cheapest first: (1) the agent sends the same requests at once, as many as its client has places; (2) one request to navigation for all the things, with one request to the gateway for their vectors; (3) with it one statement that reads the corpus's vectors once for all the questions. A way holds if a call for twelve things over the lifelong corpus, asked alone, takes 5.0 s or less for 95 calls in 100, of 24 calls, and no call fails with 1, 4 and 8 calls at once. The cheapest way that holds is built; a dearer one is read only where the cheaper misses. That each thing gets the results of a request of its own is held by a test and not by the reading |
| W, several wordings | A task on the description of `search` opens if on `dev-cases-2` three wordings, their lists taken in turn up to 60 passages, hold at least 0.15 more of the 312 planted sentences than the first 60 of one wording, and on the lifelong corpus no less than the first 60 of one wording less 0.02. The lists are ranked in `bridge`, the agent's mode; `hybrid` is printed beside it and decides nothing. On the lifelong corpus the share read is of the first passages those that lie in the documents of a question's rubrics, the mean over the questions that have other wordings, and both sets of wordings, each model's own recorded searches, have to hold |
| I, the index | The scan as `dense_search_v1` makes it is timed with 1, 4 and 8 at once at 44,066 passages, and at 200 thousand and a million of generated unit vectors of 1,024, on the Compose defaults and with `shared_buffers` that hold the vectors; smaller generated sizes are added if 44 thousand is already over. The size is named, as the two measured sizes that it lies between, at which 95 scans in 100 with eight at once pass 1.0 s. An issue for an index follows if that size is under 200 thousand passages with either setting; the index is not built here |

### The way of a call for twelve things

`tools/agent/narrow.py timed` asks the agent's own `search` for twelve things, each a question of the lifelong set,
24 calls of each kind, through two clients of four places each, as two agent processes have. Seconds, the median and
for 95 calls in 100:

| The way | One call | Four at once | Eight at once |
|---|---|---|---|
| before: a request a thing, one after another | 14.23 / 15.34 | 17.96 / 19.68 | 30.65 / 31.73 |
| 1: the same requests, four at once | 4.71 / 5.45 | 13.72 / 17.11 | 29.27 / 58.21 |
| 2: one request, its statements in turn | about 14, by the parts below: not built | | |
| 3 alone: one request, one pass for the twelve vectors | 9.73 / 10.77, at the database | | |
| 1 and 3 together, as built: four requests at once, three things each | **3.08 / 3.35** | 8.26 / 9.91 | 15.11 / 19.13 |

**T holds by the last row**, 3.35 s for 95 calls in 100 against 5.0, and no call failed or met the statement's
limit of 5 s at any of the three loads. Two earlier bodies of the pass were read the same way before the last: the
first, which took over half as long again, gave 3.59 / 4.24, 8.92 / 12.18 and 16.27 / 21.51, and the second, which
fetched each stored vector twice, 3.42 / 3.89, 8.81 / 10.84 and 16.26 / 21.13. Way 1 misses by half a second: four
scans at once slow each other. Way 2 cannot hold, since the parts that a request would still run in turn take
14 s. Way 3 alone misses too, and shows why: the pass for the vectors is no longer what a call waits for. The parts
of one search over the corpus, each run by itself, where a thing is a question of 20 words that some 20 thousand of
the passages share a word with:

| Part | One question, the median | Twelve in turn |
|---|---|---|
| the gateway: the question's vector | 0.07 | 1.0; twelve in one request 0.16 |
| the words, `lexical_search_v1` | 0.51 | 6.0 |
| the vectors, `dense_search_v1`, before | 0.47 | 5.9 |
| the vectors, `dense_search_v1`, now | 0.35 | 4.3 |
| the vectors, one pass for several | | 0.52 for three, 0.90 for twelve |
| the vectors of the passages that the words alone found, by key | 0.05 | 0.9 |
| the bridge step | 0.13 | 1.7 |

So what was built is both: navigation answers several questions in one request, with one request of the gateway
and one pass over the vectors, and the agent sends its things in as many such requests as its client has places,
so that the words and the bridge step of the things run four at once. Read at the database before the build, three
requests at once took 4.02 / 4.38 s and two 5.50 / 6.18.

**The rule was not followed to its letter.** It named three ways and said to build the cheapest that holds. What
holds, and was built, is the first and the third together: a way that the rule did not name, chosen after the first
and the third had been read. Way 2 was not built to be read, and its row is the sum of the parts above. Way 3 alone
was read at the database, one call at a time, and not through the service at the three loads.

**What the build changes** (`POST /search:batch`, migration 0049):

- `dense_search_v1` took each vector out of its row twice, once for the distance in its list and once for the
  order: a vector of 1,024 lies outside its row and is fetched at each use. With the distance taken once a scan
  takes 0.35 s where it took 0.47, with the same rows. That serves every search and `find_nodes` alike.
- `dense_searches_v1` makes the pass for several vectors: a copy of each stored vector is fetched once and held for
  the distances to all the questions. A test holds its rows to those of `dense_search_v1` for each vector, to the
  last bit and with ties.
- The agent's `search` gives the model what it gave: the same fields, the same order of the things, the same
  description. Whether its turn goes on is asked before the call, as before any tool's, and not again between its
  requests, which are sent at once.
- A text that the provider of the vectors refuses by itself costs its own question the vector, in a request for
  several as in a request for one: the request of the gateway is halved down to it, and the others are searched by
  their vectors.

The other calls gained by the scan alone, `tools/agent/narrow.py timed`, 48 calls of each kind, before (the second
run of N2.1) and now:

| | One call | Four at once | Eight at once |
|---|---|---|---|
| `POST /search`, `bridge`, before | 1.23 / 1.44 | 1.42 / 1.81 | 2.65 / 4.19 |
| `POST /search`, `bridge`, now | 1.15 / 1.51 | 1.23 / 1.61 | 2.14 / 2.57 |
| `POST /nodes:search`, before | 1.10 / 1.31 | 1.43 / 1.98 | 2.99 / 3.69 |
| `POST /nodes:search`, now | 0.98 / 1.19 | 1.19 / 1.49 | 2.19 / 3.03 |
| `POST /nodes:search` under a `parent`, before | 0.78 / 0.94 | 0.82 / 1.00 | 1.24 / 1.71 |
| `POST /nodes:search` under a `parent`, now | 0.81 / 1.21 | 0.87 / 1.08 | 1.25 / 1.70 |

N2.1's rule of 1.0 s for `find_nodes` with eight at once is still missed, 3.03 s where it was 3.69. The rows of
«now» are one reading, of the build as it is merged. A reading of the same scan one build earlier gave
1.09 / 1.30, 1.28 / 1.62 and 1.60 / 2.58 for `POST /search`, and 0.96 / 1.17, 1.13 / 1.30 and 1.66 / 2.39 for
`POST /nodes:search`: with eight at once two readings differ by up to half a second.

### Several wordings

Read through the running service by a one-off script that is not kept: for each question that has other wordings,
`POST /search` for each wording, and of what bears on the question the share in the passages taken. On
`dev-cases-2` the 16 questions that name nothing have two more wordings each, written by a reader who saw the
questions alone (`suites/agent-cases-2/dev/wordings.json`); the share is of the 312 planted sentences.

| `dev-cases-2`, 312 sentences | `bridge`: all | share a word, 92 | share none, 220 | `hybrid`: all | share a word | share none |
|---|---|---|---|---|---|---|
| one wording, its first 20 | 0.15 | 0.40 | 0.05 | 0.23 | 0.73 | 0.03 |
| one wording, its first 60 | **0.28** | 0.66 | 0.12 | 0.29 | 0.83 | 0.07 |
| three wordings in turn, 60 | **0.29** | 0.46 | 0.22 | 0.47 | 0.79 | 0.34 |
| three wordings, the first 20 of each, 29 passages at the mean | 0.28 | 0.43 | 0.21 | 0.46 | 0.78 | 0.33 |

On the lifelong corpus the other wordings are the searches that each model made for the question in its recorded
pass, and the share is of the passages taken those that lie in the documents of the question's rubrics, the mean:

| Lifelong corpus | `bridge`: the open model's wordings, 16 questions | Haiku's, 18 questions | `hybrid`: the open model's | Haiku's |
|---|---|---|---|---|
| one wording, its first 20 | 0.750 | 0.731 | 0.572 | 0.578 |
| one wording, its first 60 | **0.694** | **0.686** | 0.533 | 0.536 |
| three wordings in turn, 60 | **0.629** | **0.675** | 0.566 | 0.618 |
| three wordings, the first 20 of each, 50 passages at the mean | 0.635 | 0.690 | 0.564 | 0.623 |

**The task on the description of `search` does not open.** In `bridge`, the agent's mode, three wordings hold 0.29
of the planted sentences where one wording's first 60 hold 0.28: 0.01 more where 0.15 was asked. On the lifelong
corpus one set of wordings loses 0.065, more than the 0.02 allowed, and the other 0.011. What three wordings find
of the sentences that share no word with the question, 0.22 for 0.12, they lose among those that share one, 0.46
for 0.66: a second wording seldom keeps the word that the first was found by.

In `hybrid` three wordings do add: 0.47 for 0.29 on `dev-cases-2`, and 0.03 and 0.08 on the lifelong corpus. But on
the real corpus `hybrid` with three wordings stays under `bridge` with one, 0.566 and 0.618 against 0.694 and 0.686.
So nothing is told to the model about wordings, and the tool's mode stays.

### From which size the scan needs an index

The scan was timed as `dense_search_v1` makes it, by a one-off script that is not kept: 24 scans alone, then 48
with four and 48 with eight at once, each for a random unit vector, after a pass that warms the server; at 200
thousand 12, 24 and 48, and at a million 6, 8 and 16. A generated corpus is unit vectors of 1,024 normal draws
under passages of 891 characters, in partitions of its own on a server of the image that Compose runs, so that a
scan reads its rows alone. The real corpus is the lifelong one in the stack's own database, whose table also holds
19 thousand vectors of other corpora. `shared_buffers` were the default 128 MB, and then 8 GB for the generated
corpora and 2 GB for the real one, more than their vectors take (5.4 GB at a million). Seconds, the median and for
95 scans in 100:

| Passages | The defaults: one scan | Four at once | Eight at once | Buffers that hold the vectors: one scan | Four at once | Eight at once |
|---|---|---|---|---|---|---|
| 10,000 | 0.06 / 0.08 | 0.09 / 0.10 | 0.22 / 0.25 | 0.06 / 0.07 | 0.10 / 0.14 | 0.23 / 0.25 |
| 20,000 | 0.14 / 0.23 | 0.21 / 0.27 | 0.47 / 0.53 | 0.12 / 0.14 | 0.19 / 0.23 | 0.48 / 0.56 |
| 30,000 | 0.20 / 0.27 | 0.29 / 0.34 | 0.67 / **0.69** | 0.17 / 0.20 | 0.26 / 0.33 | 0.68 / **0.76** |
| 44,066, generated | 0.30 / 0.34 | 0.43 / 0.47 | 0.96 / **1.02** | 0.28 / 0.37 | 0.37 / 0.49 | 0.98 / **1.13** |
| 44,066, the real corpus | 0.36 / 0.41 | 0.54 / 0.60 | 1.00 / **1.09** | 0.30 / 0.35 | 0.38 / 0.54 | 1.02 / **1.07** |
| 100,000 | 0.73 / 1.35 | 0.99 / 1.15 | 2.16 / 2.32 | 0.62 / 0.68 | 0.82 / 0.96 | 2.25 / 2.37 |
| 200,000 | 1.46 / 1.53 | 2.01 / 2.17 | 4.47 / 5.05 | 1.23 / 1.35 | 1.80 / 1.97 | 4.56 / 4.84 |
| 1,000,000 | 9.12 / 10.29 | 10.79 / 10.97 | 23.91 / 24.52 | 6.49 / 6.95 | 9.38 / 10.07 | 25.01 / 28.74 |

**The size lies between 30 and 44 thousand passages, with either setting.** With eight at once 95 scans in 100
take 0.69 s and 0.76 s at 30 thousand, 1.02 s and 1.13 s at 44 thousand, and 1.09 s and 1.07 s on the real corpus.
That is under 200 thousand, so an index of the vectors is asked for in issue #542. It is not built here.

- **Larger buffers help a scan that runs alone and not eight at once.** At a million a scan alone takes 6.5 s where
  it took 9.1; with eight at once the time is the same at every size, so it is not the reads of the server's files
  that bound it there.
- **The time grows with the corpus in a straight line,** about 7 microseconds a passage alone and 23 with eight at
  once. At 200 thousand passages 95 scans in 100 with eight at once take 5.05 s, which is the service's limit for a
  statement: from there a search fails and no longer only waits.
- **Most of a scan is the reading of the vectors.** Of the 0.35 s over the real corpus 0.12 s are the rows without
  their vectors, 0.21 s the vectors, which lie outside their rows and are fetched one by one, and 0.03 s the
  distances.
- **The readings vary by a tenth of a second at eight at once, and more where the server was busy.** Three rows
  were read more than once; the table gives one reading of each. The others with eight at once: at 30 thousand on
  the defaults 0.68 s, and 1.00 s in a first reading taken right after the next corpus was loaded; at the generated
  44 thousand with larger buffers 1.32 s and, in a first reading, 1.67 s; on the real corpus on the defaults 1.14 s
  and 1.33 s. None moves the size out of its two bounds.
- **A generated corpus scans a little faster than the real one,** 0.30 s for 0.36 alone: the real table holds the
  vectors of other corpora too, and its passages are of every length.

### To know

- **The words are what a search waits for now.** `lexical_search_v1` takes 0.51 s a question, more than the scan
  of the vectors, and nothing of it is shared between the questions of a request: its statement reads every chunk
  of the table in turn, those of every corpus, and matches each against the question. That is why a request for
  twelve takes 9.7 s by itself, and why the things still go in four requests. It is not this package's to change.
- **A question asked with others gets the single request's answer as far as its vector is the same.** The tests
  hold the two equal in every field for equal vectors, and on the real corpus the pass gives each of twelve vectors
  the rows of a scan for it, bit for bit. But the stack's model server gives a text a slightly different vector by
  the texts beside it in a request: by about a thousandth of a radian, and by nothing between two requests for the
  text alone. So through the running service the scores of twelve questions asked together lie within 0.0003 of
  those asked alone. In `bridge` and in `hybrid` the first 20 passages of each of the twelve are the same, in the
  same order; of the first 100 in `hybrid`, six questions have near ties in other places, two to eight places each,
  and none has a passage that the other list lacks. By words alone the answers are equal in every field. A stored
  passage's vector differs in the same way by the batch it was embedded in. A request of the gateway for each
  question would make the answers equal, at 0.07 s a question; it is not built.
- **A call still waits behind others.** One agent process sends four requests to navigation at once, whatever the
  number of its turns. The bench's calls go through two such clients, so with eight calls at once four calls share
  the four places of each, and a call for twelve things takes 15 s at the median: its requests stand in line. No
  request failed there.
- **A pass for several vectors takes longer than a scan for one, so it meets the statement's limit of 5 s at a
  smaller corpus.** Over the 44,066 passages, with eight statements at once, a pass for three vectors, as the agent
  sends them, takes 1.08 s at the median and 1.12 s for 95 in 100, and a pass for twelve 1.47 and 1.55 s, where a
  scan for one takes 1.00 and 1.09 s. In a straight line that is the limit at about 200 thousand passages for three
  vectors, as for a single scan, and at about 140 thousand for a request of twelve. Nothing bounds the vectors of a
  statement below the twelve of a request: the index of issue #542 comes before either size.
- **A request for several questions holds one database connection** for all of them, three times as long as a
  search for one where the agent sends three things a request. Navigation's pool has eight; with eight requests in
  flight its readiness probe finds no connection and logs so, before this change and after it.
- **The times are of one host,** a laptop on mains power with the stack and the bench on it, and of the Compose
  defaults but where a row says otherwise. They are told to compare the ways, not as a service's numbers.
- **Nothing was added to a corpus:** no vector, no index, no column. Migration 0049 replaces one function's body
  and adds one function.
