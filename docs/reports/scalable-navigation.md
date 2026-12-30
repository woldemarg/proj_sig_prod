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
