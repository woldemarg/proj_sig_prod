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

**All nine rules hold on the corrected build. Two did not at the first reading**, and each fault was in this milestone's
own code: rule 8, by one request of 2,954, and rule 4, by 48 forms of 91,750. Each was corrected with a test that failed
first, the stand was built anew, and the rule was read again ([PL-155](../ssd/traceability-matrix.md)). No rule was
changed, and no difference in a count, a text or a ranking was met in any run.

| # | Rule | Read | Holds |
|---|---|---|---|
| 1 | A facet counts right | 263 scopes, 200 of them with a chunk; 2,954 pages, 155,233 items: no difference, no `of_item` above 1 | yes |
| 2 | A scope is what its clauses say | the same 2,954 answers | yes |
| 3 | A node's documents | 283 nodes, 19,842 documents: of each node its number of documents, and one by one the first 200 that its own operation lists | yes |
| 4 | A name finds its entity | first 91,702 of 91,750 forms, then all of them; all 89,952 own names both times | yes, at the second reading |
| 5 | A reading is whole and within its budget | 200 documents read on in 1,404 answers, 263 scopes; 2,632 extracts | yes |
| 6 | A scoped search in `lexical` mode | 263 searches, 8,753 results | yes |
| 7 | A search without a scope | 600 searches, 32,341 results, equal to the older release's | yes |
| 8 | The timeout | first 1 request of 2,954 facets cancelled; then none of any block, and none of 526 `bridge` searches | yes, at the second reading |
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

- **The facet by entity has little room left.** Its worst case under rule 1 took 4.5 of the five seconds.
- **What rule 1 leaves out does pass the timeout now and then**: facets under both links over wide scopes that have a
  clause, one at a time, over five of the drawn scopes and over all 44,066 chunks. By entity, 1 request of 24 was
  cancelled, and those that divide by an entity's own chunks took 4.2 to 4.8 s at the median; by entity type, 2.6 to
  2.7 s and none cancelled. The time goes to counting each entity's own chunks, and most links are by `name`: under it
  alone 3.8 to 4.0 s in the default order, under `mention` 1.6 s. A larger corpus will pass the timeout more often. The
  design's answer is stored counts, and it is not built: until then a caller counts by `mention`, or orders by `chunks`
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

### What it does not say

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
