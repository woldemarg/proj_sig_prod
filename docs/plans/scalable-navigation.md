# N2: scalable navigation

**Status: done, 2026-12-31** ([report](../reports/scalable-navigation.md)). N2.1 and N2.2 are built and read without
a model; N2.3 was read and builds nothing; N2.4 read both models and shows no gain in the answers. What the readings
left open the owner decided on 2026-12-31 ([decisions](../reports/scalable-navigation.md#the-owners-decisions)).

Milestone N2, epic #535, the one after [N1](narrow-subjects.md). Its structure is the owner's decision of 2026-12-30,
taken with the decision not to merge N1's store of sentence windows
([report](../reports/narrow-subjects.md#the-decision)); it went through no review of its own, so each package fixes
its rules before it reads a number, and says so in its report.

## Context

N1 looked for a subject that no name tells by the vectors of single sentences. The store of those windows was not
merged: for a graph that grows in the background without end it is a standing price in indexing, memory and latency,
and its gain was shown on a made-up corpus and not on real texts. N1 left two findings that need no further vector in
the database:

| Finding | Measured in N1 | Package |
|---|---|---|
| the nodes of the map by the best 50 passages of today's search | the first five communities hold 0.80 of a narrow subject's planted sentences, where by the topics' centres they hold 0.13 (`dev-cases-2`) | N2.1 |
| the agent's `search` asks its things one after another | 12 things over 44,066 passages: 14.7 s, and 41.2 s with eight calls at once | N2.2 |

**Outcome wanted.** The agent, on both models, finds its way in a large graph by its tools alone: it finds the places
of a subject on the map, searches several wordings within seconds, and sees in which other communities what it found
lies. Nothing is added to the store or to the write path of a corpus.

## Decided

- **No new vector in the database.** Everything is counted from what a corpus has already.
- **The system text does not change,** and no rule is added for a kind of question: the tools become better. A
  tool's description changes only where the tool does, and is then read in N2.4.
- **Without a model first.** There is one paid reading, at the end, under a cap.
- **`context.places` stays off.**

## Packages

One issue, one branch `n2/n2.<k>-<slug>`, one pull request into `develop` each; the owner merges. Before each: tests
first, mutants on every new rule, an independent read-only review, the full `scripts/check.py`.

| Package | Issue | What | After |
|---|---|---|---|
| N2.1 | #514 | `find_nodes` by the best 50 passages of a search, with no new store; the open question TQ-6 closed | |
| N2.2 | #534 | a search for several things in one request, within 5 s; several wordings on plain vectors; the size of a corpus from which `chunk_vectors` needs an index | |
| N2.3 | #536 | a short note in a search's result of the communities that hold what was found beyond the passages shown | N2.1 |
| N2.4 | #537 | one paid reading of what was built, on both models | N2.1 to N2.3 |

### N2.1 `find_nodes` by the passages of a search (#514)

`POST /nodes:search` takes the first 50 passages of the `hybrid` ranking for the question, counts them by the nodes of
the asked level, a passage once a node, and returns the nodes by that count. The question is embedded as a query, the
vector that `search` ranks by. The request and the response keep their fields. No migration.

Read without a model before the build, the rules written first: whether the vectors alone give the same coverage, at
about half the price; whether a tail by the topics' centres brings back what the count loses on real texts; whether the
service's 200 candidates of each list give the 50 that 400 gave when the way was measured. Then read through the
running service by `tools/agent/places.py` on `dev-cases-2` and the lifelong corpus, and on `test-cases-2` once.

Done when: the contract holds for levels 0, 1 and 2, a `parent` and the answer by words; on `dev-cases-2` the first
five communities hold at least 0.75 of a subject's planted sentences at the median, and on the lifelong corpus no less
than today's share less 0.10; the time of a call is printed for 1, 4 and 8 at once against 1.0 s for 95 in 100.

### N2.2 A search for several things (#534)

The agent's `search` takes up to 12 things in a call and asks navigation for each in turn. Three ways are read, the
cheapest first: the same requests at once; one request to the gateway for all the vectors; one pass over the table for
several vectors. Beside it, without a model: what several wordings of a question add on plain vectors where each has
its own 20 passages, and the scan's time at 44 thousand, 200 thousand and a million passages, from which the size is
named at which an index is needed.

Done when a call for 12 things over 44,066 passages takes 5 s or less for 95 in 100, each thing with the results that
a request of its own gives, and no statement meets the service's limit.

Read on 2026-12-30: 3.4 s for 95 in 100, by the first and the third way together, `POST /search:batch` with one pass
for several vectors (migration 0049) and the agent's things in four requests at once. Three wordings add nothing in
the agent's mode, so no task on the description of `search` follows. The scan passes 1.0 s with eight at once
between 30 and 44 thousand passages; the index is issue #542.

### N2.3 The other communities of a search (#536)

Where the passages that a search found beyond those it shows lie in communities that the shown ones do not, its result
names two or three of them, each with its reference, title and count; where they do not, it says nothing. Where to
make the note, in navigation's answer or in the agent's catalogue, is chosen in the package. Read without a model: of
the communities named, the share that hold a passage of the subject not yet returned, and on how many questions about
one fact the note comes for nothing.

Read on 2026-12-30, by rules written first, in four forms of the note: none holds. With a search inside each
community named, the 20 passages of a search hold 0.04 to 0.08 less of a narrow subject's sentences than as many
passages of the plain ranking, where 0.05 more was set, and the note comes on 11 to 16 of the 16 questions of one
fact, where 4 was set. So no note is built, nothing changes in the product, and #536 is closed with the reading.

### N2.4 The paid reading (#537)

A cheap check first, on `dev-cases-2` and the lifelong corpus: whether the models go into the communities that are
named. Then one pass of `claude-haiku-5-5` and of `google/gemma-4-26b-a4b-it` over the 86 questions of `test-cases-2`
and the 18 of the lifelong corpus, against the recorded passes that N1 was held against, read by
`tools/agent/paired.py`. The rules are written before the first number, as N1's were. The cap is 6 USD
(`tools/agent/design.json`, `spend`), over a spend file of its own.

N2.3 built nothing, so the cheap check has no communities named to follow. What it asks in their place, and with it
whether the full reading is run, is fixed with the package's rules, before its first number.

Read on 2026-12-30 for 3.60 USD. On `dev-cases-2` neither model called `find_nodes` in any of 16 sweeps, where 4 turns
were set, so the 86 questions were not asked. On the lifelong corpus the answers are not behind in the documents of
the subject that they cite. The small window was added with rules of its own: there Haiku is 0.096 behind the earlier
build in one pass of each, p 0.045, and 0.028 behind over two, p 0.049. The rule of no harm fails; the owner took N2.1
as built, reading the loss as the difference between passes.

## Left out

`context.places` and the plan of a turn; the system text; the store of sentence windows; another embedding or chat
model; the index of `chunk_vectors` itself, which is a package of its own since N2.2 found the size near (issue
#542).
