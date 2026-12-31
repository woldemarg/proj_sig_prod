# Scalable navigation, milestone N2 (epic #535)

The plan is [`docs/plans/scalable-navigation.md`](../plans/scalable-navigation.md); what the owner decided on the
readings is [at the end](#the-owners-decisions). Each package fixed its rules before it read a number, and they are
told here where they are read. Of the lifelong corpus the report gives shares, counts and times only: no name, title
or text.

What came of it:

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
- **N2.3.** A note in a search's result of the communities that hold what it found below the passages shown was
  read without a model and is not built. Followed by a search inside each community named, it finds 0.04 to 0.08
  less of a narrow subject's sentences than as many further passages of the same ranking, and it comes on 11 to 16
  of 16 questions of one fact, whose answer the result shows already.
- **N2.4.** Read on both models for 3.60 USD of 6: **no gain in the answers is shown.** On the made-up corpus the
  models do not ask the map, 0 of 32 turns, so by the rule the 86 questions were not asked. On the real corpus they
  ask it in 21 of 36 turns, and the answers are not behind in the documents of the subject that they cite. In the
  small window Haiku fails the rule of no harm twice: 0.096 below the earlier build in one pass of each (p 0.045), and
  0.028 below over two (p 0.049), all of it on the narrow subjects, though the two builds gave it the same search
  results. The faster search saves a hundredth of a turn at the most.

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
  word of the question and are far from it. This departs from the rule's letter, and the owner took it as built;
  400 is one argument of the call.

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
  `find_nodes` was called once by one model and three times by the other. N2.3 was to lead a model to it and
  builds nothing ([below](#n23-the-other-communities-of-a-search-issue-536)).
- **What the agent's tool says changed with it.** Its description tells what `score` and `concepts` now are, and its
  result gives `total`, the number of nodes that hold one of the passages, which it left out while every node was
  ranked. Both were read in N2.4 ([below](#n24-the-paid-reading-issue-537)). The description is 52 characters longer,
  so the tools and the system text take 9,723 tokens by the profiles' estimate where they took 9,699, and the profile
  `window-64k` has 95 tokens to spare under its second rule where it had 119: a tool's description that grows by more
  than that needs room made for it.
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

## N2.3. The other communities of a search (issue #536)

### What was asked

A search shows its first passages, 10 unless more are asked for. What it ranked below them lies somewhere on the map.
The issue asks for a short note in the result: the two or three communities of level 1 that hold those further
passages, each with its reference, title and count, so that a model goes on there; and no note where they are the
communities of the passages shown. Before any of it is built, the issue asks for a reading without a model: of the
communities named, the share that hold a passage of the subject not yet returned, and on how many questions of one
fact the note comes for nothing.

Only navigation holds the passages below those shown, so the note would be a field of its answer, which the agent's
`search` passes on. That was settled without a reading.

### The rules

Written before the first number.

**The note as it is read.** A search for one thing without a scope, in `bridge`, the agent's mode, with 20 passages
shown. The pool is the first 50 passages of the same ranking. Each passage of the pool below the 20 is counted once
in every community of level 1 that holds it, and up to three communities are named: by that count, then by the place
of the community's first passage below the 20. Four forms: only communities that hold none of the passages shown
(`new`) or any (`any`), with at least 2 passages or at least 3.

| Rule | A form holds when |
|---|---|
| G (a), the gain | on the 16 sweeps of `dev-cases-2` that name nothing, the 20 shown with one search of 20 inside each community named hold at least 0.05 more of the 344 planted sentences than as many passages of the plain ranking, 20 for each search made |
| G (b), the places | of the communities named there, at least 0.5 hold a planted sentence that the 20 lack |
| G (c), the silence | on the 16 questions of one fact, 10 focused and 6 follow-ups, the note comes for nothing on 4 at the most: it comes, and no community named holds the fact or the 20 hold it already |
| G (d), the real corpus | on the 18 questions of the lifelong corpus, of the passages taken as in (a) the share that lie in the documents of the question's rubrics is no less than that of as many passages of the plain ranking, less 0.02 |

**If no form holds all four, no note is built:** the package ends with the reading, and what becomes of #536 is the
owner's. Of the forms that hold, rule F takes the one with the largest gain in (a), and within 0.02 of it the quieter
one. Two rules were for a build: K, a `POST /search` no more than 0.1 s slower at the median, and S, an answer without
a note equal in every field to the one before.

Printed beside them, deciding nothing: the pool by the `hybrid` ranking, the one `find_nodes` counts; 10 passages
shown; a pool of 100; the other families of `dev-cases-2`.

**Why 20, as the review of this reading found it.** The rule took 20 for the size that the models ask for most
often. That was a miscount: it counted the baselines' searches, and the search that the loop itself opens a turn
with. Of the 445 searches of the agent in N1's recorded passes over the made-up corpus, 172 are that opening, of 20
passages, whose result the model is not given: it is given those passages read. Of the models' own 273, the open
model asks for the default 10 in all 98; Haiku asks for 30 to 100 in 135 of its 175, and by words alone in 141; 159
of the 273 ask one thing. So the rule's reading is of a turn's opening, and the reading with 10 shown, printed
beside it, is of the open model's own searches. Both are told below. A note on a search by words alone was not read.

### The reading

Through the running service, 2026-12-30. The searches are the agent's `search`; the communities of a passage are
read from the contract views as `find_nodes` reads them (active topics, the served run), with an administrator's
connection and not through a tool. Columns (a) and (b) are of the 16 sweeps that name nothing, (c) of the 16
questions of one fact, (d) of the 18 questions of the lifelong corpus.

| Form | Sweeps with a note | Communities named | (b) of them holding what the 20 lack | (a) of the planted sentences, with the note | as many of the plain ranking | gain | (c) a note for nothing | (d) with the note | plain ranking | difference |
|---|---|---|---|---|---|---|---|---|---|---|
| `new`, 2 | 14 | 34 | 0.41 | 0.183 | 0.267 | -0.084 | 16 | 0.590 | 0.689 | -0.099 |
| `new`, 3 | 11 | 16 | 0.31 | 0.169 | 0.230 | -0.061 | 11 | 0.653 | 0.706 | -0.053 |
| `any`, 2 | 16 | 48 | 0.56 | 0.265 | 0.314 | -0.049 | 16 | 0.611 | 0.669 | -0.058 |
| `any`, 3 | 16 | 45 | 0.58 | 0.265 | 0.302 | -0.038 | 16 | 0.623 | 0.673 | -0.050 |
| the rule | | | 0.5 | | | +0.05 | 4 | | | -0.02 |

**No form holds, so no note is built.** The gain (a) is a loss in every form: the searches inside the communities
bring less than the next passages of the list do. The places (b) hold for `any` alone. The silence (c) fails in
every form: the 20 shown hold the fact on all 16 questions of one fact, and a note comes on 11 of them in the
quietest form and on all 16 in the others. On the real corpus (d) every form is 0.05 to 0.10 below the plain
ranking; (b) is 1.00 there in every form and tells nothing, since a rubric's documents fill the communities named.

With 10 passages shown, the size of the open model's own searches, printed and deciding nothing:

| Form | (a) gain | (b) | (c) a note for nothing | (d) difference |
|---|---|---|---|---|
| `new`, 2 | -0.087 | 0.46 | 16 | -0.116 |
| `new`, 3 | -0.064 | 0.47 | 16 | -0.077 |
| `any`, 2 | -0.020 | 0.62 | 16 | -0.043 |
| `any`, 3 | -0.020 | 0.62 | 16 | -0.039 |

The other printed readings say the same. On the sweeps that name nothing the gain is -0.03 to -0.07 with the pool by
`hybrid` and -0.07 to -0.08 with a pool of 100. Of the other families the profiles lose most, 0.20 to 0.28 by the
rule's reading. The six chains gain 0.07 with the pool by `hybrid` and lose 0.02 to 0.03 by the rule's; no other
family gains more than 0.02 in any reading, on either corpus.

**The 16 questions of one fact are 12 searches.** The six follow-ups have two texts between them, one a language,
and the reading asks a follow-up's own words, where the agent searches it with the question before it. On the 10
focused questions alone the note comes for nothing on 10, 5, 10 and 10.

### Why it fails

Readings added after the first, which decide nothing.

**The control was not too strict.** A search inside a community returns again some of the passages shown, 268 of
the 960 that the 48 searches of the form `any`, 2 return, so the note's side holds fewer different passages than
the plain ranking's. Held against as many different passages of the plain ranking, the gain on the sweeps that name
nothing is -0.084, -0.058, -0.026 and -0.020 in the four forms, and over the 18 questions of the lifelong corpus
-0.100, -0.055, -0.082 and -0.072. No family gains in any of the four.

**The communities of the passages shown hold more of what a search lacks than the others do.** Of what the 20 lack,
the planted sentences on the made-up corpus and the passages of the rubrics' documents on the real one, the
communities named hold:

| | `new`, 2 | `new`, 3 | `any`, 2 | `any`, 3 | Passages in the communities named by `any`, median | Passages of the corpus |
|---|---|---|---|---|---|---|
| sweeps that name nothing | 0.08 | 0.03 | 0.45 | 0.44 | 700 and 678 | 3,200 |
| the lifelong corpus, one rubric | 0.08 | 0.04 | 0.71 | 0.71 | 6,360 and 5,896 | 44,066 |
| the lifelong corpus, several rubrics | 0.08 | 0.08 | 0.61 | 0.61 | 6,189 | 44,066 |

The shares are over every question; one that gets no note counts as nothing held, which is 2 and 5 of the 16 sweeps
in the forms `new`, and 5 and 9 of the 18 questions of the lifelong corpus. So a note that is silent where the
communities are those of the passages shown, as the issue asks, names places that hold little. One that names them
names large ones, a fifth of the made-up corpus and a seventh of the real one, and still leaves out more than half
of what the 20 lack on the made-up corpus. A search inside one is close to the plain ranking again: of the plain
ranking's first 100 passages that lie in a community named by `any`, 2, 20 at the most, the search of 20 inside it
returns 0.84 (48 searches on the 16 sweeps, in communities of 34 to 487 passages, each answer wholly of the
community asked for).

**The count parts few broad questions from the narrow ones.** Among the 30 passages below the 20, the largest count
of one community:

| Questions of `dev-cases-2` | n | Any community: median (least to most) | A community with none of the 20 |
|---|---|---|---|
| sweeps that name nothing | 16 | 14.5 (7 to 28) | 3 (1 to 7) |
| focused, one fact | 10 | 11.5 (8 to 20) | 2.5 (2 to 7) |
| follow-ups, one fact | 6 | 11.5 (9 to 14) | 3 (3 to 3) |

Eleven of the 16 sweeps have no larger a count than a question of one fact has, 20 at the most. A least count of
21, which the review found in these numbers after the reading, is silent on all 16 questions of one fact and on
every other family, and comes on 5 of the 16 sweeps: each time for the same community of 116 passages, in which 15
to 19 of the 20 shown lie already. Read as the four were, it gains nothing either: -0.017 of the planted sentences
by the rule's control and -0.003 against as many different passages, and of the 84 planted sentences that the 20
lack on those five, the community holds 4. On the lifelong corpus it comes on 10 of 18 questions, at +0.013 and
0.00. It is a form fitted to the questions it is read on, and it was not read anywhere else.

### To know

- **Nothing changes in the product:** no field of an answer, no migration, no word of a tool's description. Rules K
  and S had nothing to be read on.
- **#536 is closed with this reading,** by the owner's decision; no other form of the note is asked for.
- **The note would not reach a turn's opening.** There the loop searches by itself and gives the model the 20
  passages read, not the search's result; a note for the opening would be a change of what a context starts from.
- **`find_nodes` gives much of what the form `any` would say, when it is asked.** Since N2.1 it counts the first 50
  passages of a search for the question by node: by the `hybrid` ranking where the note was read by `bridge`, the
  passages shown with the rest, and by topics unless level 1 is asked. How far the two agree was not read.
- **One way of following the note was read:** a search of 20 inside each community named, for the same question. The
  issue names `describe` first; what a model does with a community's description was not read, nor reading a
  community through, which is 700 passages on the made-up corpus and about 6,000 on the real one. Only a paid
  reading would tell either.
- **The sets are small:** 16 sweeps, and 12 different searches for one fact, on one made-up corpus, and 18
  questions on the real one. The rule is missed by 0.09 to 0.13 in (a) and by 7 to 12 questions in (c), not at its
  edge.
- **N2.4's first step had no communities named to follow.** What it asked in their place is told
  [below](#n24-the-paid-reading-issue-537).
- **The scripts of the reading and what they printed are not in the repository;** they are in a comment of the
  issue.

## N2.4. The paid reading (issue #537)

### What was asked

Whether the agent answers better with what N2.1 and N2.2 changed in its tools: what `find_nodes` ranks by, and how long
a `search` for several things takes. The issue sets a cheap first step, whether the models go into the communities that
a search names, and says that without it the full reading is not begun. N2.3 names none, so the first step asks
instead whether the models use the map by `find_nodes`.

«Before» is the recorded passes of [A5H.3](agent-map-and-cases.md#the-first-reading), but for the small window on
the made-up corpus, where the earlier build was asked anew. The models are `claude-haiku-5-5` and
`google/gemma-4-26b-a4b-it`, called the open model below. The system text and eight of the nine tools are the same to
the byte; the description of `find_nodes` has 397 characters where it had 345.

### The rules

Written before the first number of what each is of.

| Rule | |
|---|---|
| M, the map is used | on at least one model, in at least 4 of the 16 sweeps of `dev-cases-2` that name nothing, the turn calls `find_nodes` and a later call goes into a node that it gave. Three turns could not show in the mean of 16, at half a subject more each. If M fails, the 86 questions of `test-cases-2` are not asked, and with them three rules of N1.5 get no reading: the gain on their 16 sweeps, the profiles, lists and chains, and the calls and USD a question |
| 5, the real corpus | on the 18 questions of the lifelong corpus, as in N1.5: the documents of the subject that an answer cites are not behind the recorded pass's with p < 0.05 by the exact paired test, and the share of marks inside the subject falls by no more than 0.05 |
| G64 and H64, added after M was read and before their own numbers | the same 16 sweeps in the window of 64,000 tokens, one pass on develop's build and one on N2's, held by the same test: G64, N2's build is ahead with p < 0.05; H64, it is not behind with p < 0.05 |
| H64 over two passes, added after H64 had failed on Haiku and before the second pass | Haiku is asked once more on each build, and a question's recall is the mean of its two |

M is read on the made-up corpus alone, where the issue names the lifelong one beside it, because the 86 questions that
it decides on are of the made-up kind. It was likely to fail: in the recorded passes over `test-cases-2` the open model
calls `find_nodes` in 3 of 86 turns and Haiku in 1, which was known when the rule was written. G64 and H64 were added
on a guess, that the small window, which opens a turn without passages read, is what leads a model to the map. The
guess was wrong.

### The time

Every `search` of the four recorded passes was asked again without a model, each thing in a request of its own, in
turn, as before N2.2, and then as the agent sends it now. Seconds:

| Recorded pass | Turns | Searches, of them for several things | A turn's searches, mean, before and now | All, before and now | Turns that gain over 1 s | A turn, mean, as recorded |
|---|---|---|---|---|---|---|
| lifelong, the open model | 18 | 42, 29 | 3.9, 1.9 | 70, 34 | 9 | 199 |
| lifelong, Haiku | 18 | 118, 4 | 4.4, 4.0 | 79, 71 | 2 | 109 |
| `test-cases-2`, the open model | 86 | 201, 49 | 0.9, 0.6 | 77, 53 | 10 | 105 |
| `test-cases-2`, Haiku | 86 | 278, 79 | 0.6, 0.5 | 53, 39 | 3 | 35 |

A reader does not see it. All the tools together took 0.02 to 0.08 of the time of the recorded turns; the rest is the
model's. The way before was asked over today's scan of the vectors, which N2.2 made faster too, so the gain is told a
little low.

### Is the map asked

| One pass each | Turns | Turns that call `find_nodes` | Turns that go into a node it gave |
|---|---|---|---|
| `dev-cases-2`, 16 sweeps, 200,000 tokens: the open model, Haiku | 16, 16 | **0, 0** | **0, 0** |
| the same, 64,000 tokens, develop's build | 16, 16 | 1, 1 | 0, 0 |
| the same, 64,000 tokens, N2's build | 16, 16 | 0, 1 | 0, 0 |
| the same, Haiku's second pass: develop's build, N2's | 16, 16 | 0, 1 | 0, 1 |
| the lifelong corpus, 64,000 tokens, recorded | 18, 18 | 8, 11 | 5, 8 |
| the lifelong corpus, 64,000 tokens, now | 18, 18 | 10, 11 | 8, 5 |

**M fails on both models, so the 86 questions were not asked** and `test-cases-2` was not read. The recall of the 16
sweeps in the large window is 0.447 for the open model and 0.454 for Haiku; no earlier pass of these questions is
recorded to hold it against.

The map is asked on the real corpus and hardly at all on the made-up one. On the made-up corpus the window makes no
difference: the large one opens a turn with 20 passages read and the small one does not, and in both the sweeps leave
the map alone. The real corpus was read in the small window alone. Whether it is the corpus or what is asked of it
that leads a model to the map was not read.

### Over the real corpus

| The lifelong corpus, 18 questions | The open model, before and now | Haiku, before and now |
|---|---|---|
| documents of the subject cited, mean | 7.9, 9.6 | 17.3, 16.9 |
| behind, p; ahead, p | 0.95; 0.066 | 0.43; 0.59 |
| subjects cited, where a question has several, of 14 | 9, 13 | 14, 13 |
| marks inside the subject | 0.78, 0.75 | 0.79, 0.80 |
| **rule 5** | **holds** | **holds** |
| calls of the model a turn | 15.7, 18.9 | 12.9, 12.9 |
| calls of the tools a turn | 14.8, 20.3 | 19.8, 18.9 |
| USD a turn | 0.034, 0.042 | 0.026, 0.026 |
| seconds a turn | 199, 276 | 109, 111 |

The answers are not behind, and no gain is shown. The open model cites more documents, and makes 1.37 times the calls
of the tools for 1.24 times the USD and 1.39 times the time; N1.5's bar for the calls and the USD of a question, 1.25
times, is not set for this corpus and would be missed by the calls. In the reading of N1.5 it rose alike against the
same recorded pass, to 9.7 documents, with the earlier `find_nodes` and with N1's sentence windows in the search. So
the recorded pass may be a low one, and this pass cannot tell N2 from the difference between passes.

### In the small window

| 16 sweeps of `dev-cases-2`, 64,000 tokens, mean recall | Develop's build | N2's build | Difference | p of a gain | p of a loss |
|---|---|---|---|---|---|
| the open model, one pass | 0.325 | 0.360 | +0.035 | 0.33 | 0.67 |
| Haiku, the first pass | 0.464 | 0.368 | -0.096 | 0.96 | **0.045** |
| Haiku, the second pass alone, printed | 0.423 | 0.464 | +0.041 | 0.28 | 0.74 |
| Haiku, the mean of two passes | 0.444 | 0.416 | -0.028 | 0.97 | **0.049** |

**G64 holds on neither model. H64 holds on the open model and fails on Haiku,** at the first look and again over two
passes. So by its rule N2's build is behind on Haiku in the small window. What is known of it:

- **The loss is on the narrow subjects.** On the 12 sweeps by a subject both passes of N2's build, 0.288 and 0.321,
  are below both of develop's, 0.333 and 0.349. On the four by a question the two builds are level over two passes,
  0.75 each.
- **The builds give Haiku the same search results.** The 465 different searches of these six passes were asked of
  both builds: 434 results are equal to the byte and 31 but for scores that differ by 0.001 at the most; one build
  asked twice differs in the same way in 27. `find_nodes` was called in none or one of the 16 turns of a pass.
  What is left between the builds is the 52 characters of its description, its own answers in two of Haiku's 32 turns,
  and chance.
- **Passes of one build lie as far apart.** A question's recall differs by 0.14 and 0.12 between two passes of one
  build, and by 0.10 between a pass of each.
- **The second look confirms little, and both failing by chance is rare.** It holds the first pass, and was taken
  because that pass failed: were the builds alike, it would fail again about one time in three. That both looks fail
  has a chance of one to two in a hundred for a model, by shuffling the four passes of each question.
- **Added after the review, deciding nothing:** the exact test over all four passes of a question, not over the means
  of two, has p 0.22 for the 16 sweeps and 0.083 for the 12 by a subject.
- **To settle a difference of 0.03 is dear.** By the spread between the passes of one build it takes about 25 passes
  of each, some 10 USD. No third look was taken: asking until a rule holds would prove nothing.

The open model's +0.035 is one question: `sweep-18`, where the turn on develop's build ran out of its steps and gave a
partial answer. Without it the difference is -0.011.

### Read by eye

Twenty answers of each model on the made-up corpus, whole: ten sweeps in each window. The rule was for answers of the
first step; half are of the small window, and the answers over the lifelong corpus were not read by eye.

- An answer stops at the wordings that share a word with its question. A subject is told in eight wordings; the 15
  answers of each model that were asked by a subject cite one to four of them, most two or three: of those that share
  a word 26 of 33 (the open model) and 30 of 33 (Haiku), of those that share none 6 and 8 of 85. That is the loss N1
  found, and N2 does not touch it.
- Haiku tells what it did not search or read, nearly every time; the open model does not.
- One answer of the open model opens by saying that the corpus has no such mention, and then cites four passages of
  it. One of Haiku lists two documents among six and says beside each that it is not one of them; another speaks of
  texts in a language that the corpus does not have.

### To know

- **Nothing changes in the product by this package.**
- **N2.1 is taken with H64 failed on Haiku,** by the [owner's decision](#the-owners-decisions). The suspects are the
  longer description of `find_nodes` and chance: what a search gives is the same. The description could go back to its
  earlier length, but the words that were added tell a model what the scores now are, and whether that would change
  anything was not read.
- **What the milestone gives the agent today** is a locator that finds a narrow subject on the map when it is asked,
  and a search for twelve things that takes about a fifth of its former time on a large corpus. It is not shown to
  make the answers fuller or cheaper. The time and the USD of a turn are in the model's own steps, 8 to 19 calls, and
  what an answer lacks is in the ranking of the passages.
- **One pass shows only a large gain,** of about 0.12 in the mean of 16. A smaller one, on either model, would have
  been missed.
- **The spend** is 3.60 USD of the 6 allowed, 1.49 for Haiku and 2.11 for the open model, over 164 turns.
- **The scripts of the readings are not in the repository;** they are in comments of the issue.

## The owner's decisions

Of 2026-12-31, on what the readings left open. No number or rule above is changed by them.

- **N2.1 is taken as built,** with the service's 200 candidates where rule C's letter said 400, and with H64 failed on
  Haiku. The owner reads that loss as the difference between passes and not as the locator's: a search gives the same
  on both builds, the made-up sweeps hardly ask the map, and the exact test over all four passes, added after the
  rule, has p 0.22. On the real corpus the models do ask the map, in 21 of 36 turns.
- **N2.2 is taken as built:** four requests at once, each with one pass over the vectors. One request of the gateway
  serves the questions of a request, so the scores stay within 0.0003 of those asked alone. No limit is set on the
  vectors of a statement below the twelve of a request: the index of issue #542 comes before the sizes at which it
  would matter. No issue is opened for `lexical_search_v1`, 0.51 s a question, while all the tools take 0.02 to 0.08
  of a turn.
- **N2.3 stays unbuilt,** and #536 is closed with its reading.
- **The scripts of the one-off readings stay in the comments** of issues #536, #537 and #542, and not in `tools/`.
