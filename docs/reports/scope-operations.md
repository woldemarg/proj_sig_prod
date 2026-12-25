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
