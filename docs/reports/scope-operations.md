# The operations of a scope: the gate of increment A3 (issue #382)

The plan is [`docs/plans/scope-and-tool-calling.md`](../plans/scope-and-tool-calling.md). The gate's rules are written
here with their date before its first run. The report gives counts and codes only: no name, title or text of the corpus.
The gate of increment A4 has a report of its own.

## Rules (2026-12-25, before the first run)

**What is asked.** Whether the counts, the texts and the search results of a scope are the true ones on a corpus of
working size, and whether they come inside the statement timeout. The fixture's tests ask the same of a corpus of a few
dozen chunks.

**Corpus.** A copy of the lifelong demonstration's database ([report](lifelong-demo.md)): 44,066 current chunks of 3,048
documents, 1,193 topics, 939,495 links to entities, texts in three languages. It was taken by a dump and restored in a
Compose project of its own, which was migrated and built from this branch. Of its services only the database, the
gateway, navigation and the proxy run. The gateway has no chat provider's key. The original stack is read once.

No document of the corpus carries a date or a kind, so `scope_gate.py mark` writes made-up ones on the copy: a date on
half the documents, and on one in five a value that is none (another form, a month 13, a number); one of fourteen kinds
on three in five, and on one in ten an object or a text over the bound.

**Run.** [`tools/compose/scope_gate.py`](../../tools/compose/scope_gate.py) asks through the proxy, as a reader. It
counts from the contract views in plain sets ([`scopes.py`](../../tools/compose/scopes.py)), with no statement and no
function of the service. The scopes are random, from a fixed seed: one to four clauses of every kind, drawn around a
chunk, since clauses drawn apart have none in common on a corpus of this size. They are drawn until 200 select a chunk;
those that select none on the way are asked too.

| # | Rule | Passes when |
|---|---|---|
| 1 | A facet counts right (criterion 1) | for every scope, `facet` by document, topic, community of either level, entity, entity type and chunk equals the count in `chunks`, `share`, `of_item`, order and `total`: the first page, and a page anywhere in the list, in an order and by a link drawn at random. No difference, and no `of_item` above 1 |
| 2 | A scope is what its clauses say (criteria 8, 9, 11) | the `scope_size` of each of those answers, `undated` among it, equals the count |
| 3 | A node's documents (criterion 2) | for every community of the served run and 200 topics, `facet` by document gives the documents and the chunk counts of the node's own operation |
| 4 | A name finds its entity (criterion 3) | every form that the registry's contract shows gives each of its entities as an `exact` match, and every mentioned entity comes for its own name |
| 5 | A reading is whole and within its budget (criteria 4, 10) | the 100 longest documents and 100 others, read on by `next` at a random budget and `around`, give each current chunk once and in order; so do the scopes' texts, with what `left` counts. No text is longer than `max_chars`, and in no extract does a character of the document come twice or go missing |
| 6 | A scoped search in `lexical` mode (criterion 7) | for every scope, it gives the scope's chunks in the order and with the scores of the corpus's whole ranking |
| 7 | A search without a scope (criterion 5) | 200 questions in each of three modes, answered by the release before increment A3 and by this one on the same database, are equal in every field that the older one has |
| 8 | The timeout | no request of rules 1 to 6 fails, and none of the scoped `bridge` searches with questions of twelve words does, one at a time and eight at once |
| 9 | The contract | every answer validates against the contract file |

The gate passes when all nine hold.

**Known before the run.** The stand was tried with two searches and one facet of each kind over the whole corpus. The
facet by entity under both links passed the timeout of five seconds. It took 6.1 s, of which 4 s went to counting each
entity's own chunks. A scope without a clause holds every chunk, so there the count is not needed; with that corrected
the facet takes 1.9 s. A wide scope that has a clause still needs it. **Rule 1 therefore asks no facet under both links
over more than 20,000 chunks**, and the report gives its time. The design's answer to it is stored counts
([Toolset §9](../agent/01-toolset-ssd.md)), which this milestone does not build.

**Rule 7.** The embeddings server gives one question slightly different vectors from one request to the next. Both
releases therefore ask through a small server that keeps the first vector of each question. The retrieval gate of
[07 §10](../ssd/services/07-navigation-ssd.md#10-testing-and-acceptance-criteria) is not run again: the saved question
set that it checks by its sums is no longer on the host. Rule 7 stands in its place, and is the stricter of the two: it
asks for equal answers, where the retrieval gate allows a margin of recall.

**Reported, deciding nothing:** the time of each dimension by the scope's size, the whole corpus included; of a scoped
search alone and eight at once (TQ-2); of the document facts. For 200 chunks, whether the topics found for the chunk's
own text begin with the topic it belongs to most, which tells whether a question is prepared as a chunk is. Where the
chunks that a word of a scope selects by the index are not those whose text holds it.

## Result (2026-12-25)

**Eight of the nine rules hold on the corrected build. Rule 8, the timeout, does not hold reliably.** It failed at the
first reading, held at the second and failed at the last: 2 facets by entity of 2,954 were cancelled at five seconds.
The counts are right; the time is short for a facet by entity over a wide scope ([below](#rule-8-at-the-last-reading)).
What would mend it is a design of its own, stored counts; the owner decided on 2026-12-25 to build them as a package
of their own ([Roadmap, A5.0](../agent/06-roadmap.md#a50-stored-degrees-of-an-entity)), which has
[ended the refusals](#after-the-gate-an-entitys-chunks-are-stored) on this corpus.

Two rules met a fault of this milestone's own code at their first reading: rule 8, by one request of 2,954, and rule 4,
by 48 forms of 91,750. Each fault was corrected with a test that failed first, the stand was built anew, and the rule
was read again ([PL-155](../ssd/traceability-matrix.md)). No rule was changed, and no difference in a count, a text or a
ranking was met in any run.

| # | Rule | Read | Holds |
|---|---|---|---|
| 1 | A facet counts right | 263 scopes, 200 of them with a chunk; 2,954 pages, 155,233 items: no difference, no `of_item` above 1 | yes |
| 2 | A scope is what its clauses say | the same 2,954 answers | yes |
| 3 | A node's documents | 283 nodes, 19,842 documents: of each node its number of documents, and one by one the first 200 that its own operation lists | yes |
| 4 | A name finds its entity | first 91,702 of 91,750 forms, then all of them; all 89,952 own names both times (entities that share a name are asked for once). No form and no name is too long to ask | yes, at the second reading |
| 5 | A reading is whole and within its budget | 200 documents read on in 1,404 answers, 263 scopes; 2,632 extracts | yes |
| 6 | A scoped search in `lexical` mode | 263 searches, 8,753 results | yes |
| 7 | A search without a scope | 600 searches, 32,341 results, equal to the older release's | yes |
| 8 | The timeout | first 1 request of 2,954 facets cancelled; then none of any block, and none of 526 `bridge` searches; at the last reading 2 of 2,954 facets, both by entity | **no** |
| 9 | The contract | every answer | yes |

**Rule 8, the first reading.** A facet by community over a wide scope was cancelled at five seconds, and one that
divides by the item's own chunks took 1.2 to 1.4 s over a scope of a single chunk. The database compiled the statement,
because its estimated cost is high; without that it takes 0.1 s. Navigation's connections no longer let it ([07
§6.1](../ssd/services/07-navigation-ssd.md#61-http-navigation-api-public-through-the-reverse-proxy)). The first run was
stopped there, with rules 1 to 3, 5, 6 and 9 read and held, and every block was read again.

**Rule 4, the first reading**, in the second run. The 48 forms belong to names such as "A/B": the form is "a b", and a
searched name loses a leading article. A form is now met by the name's words with the article too. Each of the 48
entities was already found by its own name. The other operations had
not changed since the second run, so of the rules only 4, 5 and 7 were read after this.

### Times

Seconds through the proxy, one request at a time: the median, and the most in brackets.

| Facet by | to 100 chunks | to 1,000 | to 10,000 | more | the whole corpus |
|---|---|---|---|---|---|
| document | 0.03 (0.26) | 0.03 (0.09) | 0.08 (0.25) | 0.23 (0.50) | 0.13 (0.13) |
| topic | 0.13 (0.33) | 0.22 (0.46) | 0.41 (0.71) | 0.64 (0.87) | 0.33 (0.35) |
| community, level 1 | 0.16 (0.53) | 0.40 (0.70) | 0.51 (0.80) | 0.74 (0.99) | 0.32 (0.37) |
| community, level 2 | 0.19 (0.54) | 0.43 (0.78) | 0.49 (0.75) | 0.71 (0.98) | 0.32 (0.36) |
| entity | 0.06 (0.61) | 0.33 (1.33) | 1.02 (2.56) | 2.02 (**4.46**) | 0.69 (0.74); both links 1.64 (1.70) |
| entity type | 0.03 (0.29) | 0.04 (0.10) | 0.23 (0.75) | 1.02 (2.31) | 0.81 (0.86); both links 2.52 (2.56) |
| chunk | 0.03 (0.24) | 0.03 (0.11) | 0.06 (0.25) | 0.21 (0.44) | 0.12 (0.15) |

The scopes' rows take the links as they were drawn, and both links only up to 20,000 chunks.

- **The facet by entity has no room left.** Its worst case under rule 1 took 4.5 of the five seconds in this run, and
  passed them in [the last](#rule-8-at-the-last-reading).
- **What rule 1 leaves out does pass the timeout now and then**: facets under both links over wide scopes that have a
  clause, one at a time, over five of the drawn scopes and over all 44,066 chunks. By entity, 1 request of 24 was
  cancelled, and those that divide by an entity's own chunks took 4.2 to 4.8 s at the median; by entity type, 2.6 to
  2.7 s and none cancelled. The time goes to counting each entity's own chunks, and most links are by `name`: under it
  alone 3.8 to 4.0 s in the default order, under `mention` 1.6 s. A larger corpus will pass the timeout more often. The
  design's answer is stored counts, and this build has none: a caller counts by `mention`, or orders by `chunks`
  (2.3 s).
- **A scoped search costs somewhat more than one without a scope** (TQ-2). In `lexical` mode, for the same eight words,
  0.25 s against 0.19 s at the median over scopes of up to 100 chunks, and 0.44 s against 0.33 s over scopes of more than
  10,000. For the commonest word of the corpus, 0.20 s against 0.17 s, and 0.38 s against 0.17 s. In `bridge` mode with
  twelve words, 0.49 to 1.32 s at the median by the scope's size and 1.61 s at the most; eight at once, 0.90 to 1.80 s
  and 2.90 s.
- **The rest.** A page of a document's text 0.01 s, a scope's 0.03 to 0.30 s, the document facts 0.06 s, topics by
  subject 0.11 s; a name 0.1 s and at the most 2.3 s, eight at once.

### Reported, deciding nothing

- **A question is prepared as a chunk is.** The topics found for a chunk's own text begin with the topic it belongs to
  most for 151 of 200 chunks, and with one of its topics for 169. This says nothing of a reader's question, which is
  shorter (TQ-6).
- **A word's chunks by the index and by the text.** For 14 of 56 words of the drawn scopes the two differ. By the text
  alone come 40 chunks, nearly all where the word follows a slash, a dot, a hyphen or an equals sign: the index keeps a
  path, an address or a compound as one lexeme, and the word does not begin it. By the index alone come 5, all of one
  designation.
- **By hand, as a reader**, the first steps of the roster flow: a name gives its entity; the facet by document, inside a
  clause read `within: document`, its three documents; the longest of them read on by `next` in seven answers, each of
  its 32 chunks once; a search inside the same scope stays in it.

### Read again after the review (2026-12-25)

The review of this package's pull request found that the tool read less than the criteria named beside the rules, and
that part of the service was corrected after the runs above. The tool was extended, the stand was built from the
corrected branch, and the parts that the changes touch were read again on the same 263 scopes. The rules stand as
committed.

| Read | What is new in it | Result |
|---|---|---|
| Rule 5, the scopes' texts | each scope with 0 to 3 neighbours, held to the chunks and neighbours that the views give, in order; `left` counts documents too; each extract holds a chunk that was chosen | no difference in 2,635 extracts, 186 of them with neighbours |
| Rule 4 inside a scope | an entity that the scope mentions is asked by its own name, and what comes counts its chunks as the facet by entity does | no difference over 263 scopes |
| Rule 8 and the other modes of a search | in `bridge` and `hybrid` mode nothing outside the scope comes, but the bridges of a search that may reach the corpus; each result says whether it lies inside | 789 searches, 23,119 results, none wrong and none refused; 6,542 bridges outside, each marked so |
| Rules 1 to 3 and 6 | nothing: the facet's statement lost three fences, and a scope's words are split anew | no difference in 2,952 pages, 154,833 items, 283 nodes and 263 searches; 2 more pages, both by entity, were cancelled at the timeout |
| Rule 7 | nothing: a question's vector is held to have a direction | 600 searches, 32,341 results, equal to the older release's |

The review of the reading itself had found, on a small corpus, an extract that ended with neighbours alone, before the
first chunk that was asked for. That was corrected before this reading.

### Rule 8 at the last reading

Two pages of one facet by entity, over a scope of 3,950 chunks and under both links, were cancelled at five seconds. To
see whether that was chance, the 440 requests by entity of rule 1 were sent twice more, one at a time: **4 of 440 were
cancelled each time**, over scopes of 1,653 to 44,052 chunks, all of them under `name` or both links.

- **Where the time goes.** The statements of five such requests, run at the database without the service, took 1.4 to
  4.6 s, and 60 to 90 % of it went to counting each entity's own chunks: 350,000 to 810,000 look-ups of whether a linked
  chunk is current. The widest scopes are thus within half a second of the timeout on a quiet database.
- **What is not explained.** The same request takes up to three times longer at one reading than at another: the facet
  over 3,950 chunks took 1.9 to 2.1 s when it was timed alone. The host ran other programs too. What slowed it was not
  found then; [it is known now](#after-the-gate-an-entitys-chunks-are-stored).
- **It is not the correction.** The statement with its three former fences and without them took the same time over 48
  scopes of 1,000 chunks and more.
- **Counting all entities in one pass would not mend it**: 2.0 s for the links by `name` and 2.5 s for both, against
  the 2.4 to 3.1 s that the look-ups take over a wide scope.

So a facet by entity under `name` or both links may be refused with `dependency_unavailable`, and a caller may ask
again, count by `mention`, or order by `chunks`. None of the 146 requests by `mention` was cancelled in either pass. The
design's answer is stored counts of each entity's own chunks by link ([Toolset
§9](../agent/01-toolset-ssd.md#9-non-functional-requirements)).

### After the gate: an entity's chunks are stored

Increment A5.0, on the same day, the same copy of the corpus and the same stand
([PL-164](../ssd/traceability-matrix.md)).

**Why one reading took three times longer than another.** The plans of the slow requests, read again and again with
their buffers, do the same work each time: the same rows, the same 2.2 to 3.2 million pages found in memory, the same
small sorts on disk. More memory for sorting removes most of those sorts and hardly changes the time. So the time is the
processor's, spent on some hundred thousand look-ups, and it stretches when the host is busy. The remedy is fewer
look-ups, not another plan.

**What was built.** The entity's chunks by `mention`, by `name` and by either link are stored on its node, and the facet
reads its divisor there. For all 93,559 entities of the corpus the stored number equals the count of the chunks linked
now; the two degrees that were there already did so before. By either link 41 entities have more chunks than by the
better of the two, so that number needed a column of its own.

| 440 requests by entity of rule 1, one at a time | refused | the slowest |
|---|---|---|
| counted at each request, two passes | 4 and 4 | over 5 s |
| stored, two passes | 0 and 0 | 1.75 s |

| The 48 heaviest by `name` or both links | refused | median | the slowest |
|---|---|---|---|
| one at a time, counted | 0 | 2.11 s | 4.37 s |
| one at a time, stored | 0 | 0.82 s | 1.81 s |
| eight at once, counted | 10 | 2.77 s | over 5 s |
| eight at once, stored | 0 | 0.96 s | 2.42 s |

By the scope's size, stored: 0.03 s at the median and 0.24 s at the most up to 100 chunks, 0.05 and 0.30 s up to 1,000,
0.19 and 0.47 s up to 10,000, 0.94 and 1.75 s above. What is left is the links of the scope's own chunks.

**Both links over the widest scopes**, which rule 1 leaves out and of which 1 request of 24 had been cancelled: over all
44,066 chunks by a clause and over the five widest scopes drawn, in the three orders, 1.7 to 1.9 s at the median and
1.95 s at the most. 24 such requests, eight at once, took 2.47 s and 2.98 s, and none was refused.

**What it costs.** A structural build reads the pairs its batch changed twice more, before and after it applies them:
0.2 s together for the median batch of this corpus, of 16,444 changes, and 0.6 s for the largest, of 62,696. The builds
of the release before had taken 0.7 s at the median and 4.6 s at the most.

**Rule 1 read again**, whole: 263 scopes, 2,954 pages, 155,233 items, no difference in a count, a share, an `of_item`, an
order or a total, and no request cancelled, with test runs beside it on the same host.

**What this does not change.** A facet by entity type divides by nothing, so no stored number helps it, and it is now
the slowest: over the same widest scopes and under both links 3.2 s at the median and 4.1 s at the most, one at a time;
eight at once, 4.1 and 4.3 s. None was refused, and little is left of the five seconds.

### What it does not say

The order of a node's documents under rule 3 is not compared, only the documents and their counts. A name is asked as
the registry holds it, in no other case form. Both are tests on the fixture's corpus.

One corpus, of 44,066 chunks, on a stand that served nothing else; this package's tests ran on the same host beside the
second run, so its times are not of a quiet machine. Dates and kinds are made up. The order of the topics found for a
question is not judged. The retrieval gate was not run again, as said above. Whether a question can be answered with
these operations is asked of the agent (increment A5).

### The tool

A review of the tool, made after the second run, planted wrong answers that it passed. A one-chunk extract without its
text, and a scope answered with no text at all, went for right under rule 5. A bridge search that fell back to `lexical`
went for one under rule 8; the second run had counted the modes beside it, and all 526 were `bridge`. The answers of
rule 7 were not held to the contract. Each is now a planted fault of the tool's tests, and rules 5 and 7 were read again
with the corrected tool. Rule 4 asks that a form gives its entity and not that it gives no other. That is now told
beside it: all 91,750 forms were read a third time, and none gave an `exact` match that has neither the form nor its
words without an article.

Before the first run the tool was once started and stopped while it drew its scopes, and nothing was read. Then the
drawing was made faster and each block given a seed of its own; the rules stood as committed.
