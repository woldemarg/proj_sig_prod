# Stage 4: built-in full-text search against the prototype's BM25 (WP4.1)

Question ([12 Stage 4](../ssd/12-implementation-roadmap.md), main risks): the bridge query's base ranking fuses the
dense cosine with the evaluation kit's BM25 over every passage. The service will have PostgreSQL's built-in full-text
rank instead, over a candidate list. How much recall does that cost on the MuSiQue development questions? Which
lexical settings does WP4.4 build?

## Rules (fixed on 2026-12-07, before the first run)

**Data.** The prototype's MuSiQue set: 31,869 passages, each indexed as its title, a line break and its text; the
1,600 development questions; the recorded passage and question vectors; the recorded mentions. The test questions
are read only to reproduce the prototype's own numbers. No configuration of the service is scored on them.

**Reference.** The prototype's own modules, in its interpreter, at the final growth stage:
- `dense`: the cosine;
- `hybrid`: the cosine plus 0.3 times the BM25 score (k1 1.5, b 0.75), min-max scaled over every passage;
- `bridge`: the bridge query's locked row: the cosine plus 0.1 times the scaled BM25 is the base, its top 2 are the
  seeds, and the chunks the name layer bridges to from them are ranked with weight 0.2 on the residual query.

It must reproduce the recorded test recall@5 (0.603 `bridge`, 0.585 `hybrid`, 0.554 `dense`) and the recorded rows:
each question's ten best passages for the three methods on both splits.

**Service model.** What WP4.4 and WP4.6 would build, with the reference's vectors and name layer, so that only the
lexical side differs:
- The lexical score is `ts_rank_cd` on a `tsvector` of the `simple` configuration, with rank normalisation *r*. The
  query is the OR of the question's own lexemes under that configuration.
- The candidates are the lexical top *n* and the dense top *n*, ties in passage order.
- A candidate outside the lexical list takes either 0 or its exact score (variant *h*).
- The scaling divides by the top lexical score, with 0 as the minimum.
- `hybrid` is the cosine plus 0.3 times the scaled score, over the candidates.
- `bridge` is the base (weight 0.1) over the candidates, its top 2 as seeds, and the bridged chunks. A bridged chunk
  that is not a candidate takes either 0 or its exact lexical score (variant *b*).
- The residual ranking is the reference's, over the candidates and the bridged chunks. Every other chunk is not
  ranked. Ties are in passage order.

**Grid.** *r* ∈ {0, 1, 2}, *n* ∈ {100, 200, 500}, *h* and *b* ∈ {zero, exact}: 36 configurations, each scored on the
1,600 development questions.

**Harness check.** The service model with the reference's own BM25 as its lexical score must give the reference's
scores for every question when *n* is every passage. At each *n* of the grid it then shows what the candidate list
alone costs.

**Measures.** Per configuration:
- recall@5 of the service's `hybrid` and `bridge`;
- the paired bootstrap (1,000 resamples, seed 42) of (service − reference) recall@5, for `bridge` and for `hybrid`;
- the service's `bridge` minus its `hybrid`.

**The owner's rule, on the development split.** A configuration passes when the 95 % interval of (service `bridge` −
reference `bridge`) recall@5 is not wholly below zero and the service's `bridge` is above its `hybrid`.

**Choice.** Among the configurations that pass, the one with the highest `bridge` recall@5. Ties go to zero before
exact (*b*, then *h*), then the smaller *n*, then the lower *r*. If none passes, the choice between a BM25 score
computed in SQL and a BM25 extension (O-3) goes to the owner before WP4.4 merges.

**Also reported.**
- The minimum of the scaling: on how many questions every passage holds a query word. Taking 0 is then not exact.
- How often the reference's top 5 holds a chunk the service would not rank.
- The name layer on this corpus: bridging names, links in all and the largest degrees. Counts only, no names.
- The lexical search's time: the number of chunks each question's OR query matches, and the time of the top *n*
  query with the GIN index.
