# Stage 4: built-in full-text search against the prototype's BM25 (WP4.1)

Question ([12 Stage 4](../ssd/12-implementation-roadmap.md), main risks): the bridge query's base ranking fuses the
dense cosine with the evaluation kit's BM25 over every passage. The service will have PostgreSQL's built-in full-text
rank instead, over a candidate list. How much recall does that cost on the MuSiQue development questions? Which
lexical settings does WP4.4 build?

## Verdict

**No configuration of the built-in rank passes the owner's rule.** The owner chose, on 2026-12-07, a BM25 score
computed in SQL (O-3; PL-42 of the [traceability matrix](../ssd/traceability-matrix.md)). WP4.4 built it, and on
PostgreSQL's lexemes it passes the owner's rule at every list size ([below](#bm25-in-sql-on-the-simple-lexemes-wp44)).

| | |
|---|---|
| The reference | reproduces the prototype exactly: recall@5 on the test questions 0.603 `bridge`, 0.585 `hybrid`, 0.554 `dense`, and all 9,600 recorded rows (three methods, 3,200 questions) |
| The candidate list alone | costs nothing. With the reference's own BM25 and exact lexical scores for the candidates outside the list, a list of 100 gives the reference's recall to the last question, for `hybrid` and `bridge` alike. With a zero for them `bridge` loses nothing (each interval reaches zero or lies above it) and `hybrid` loses up to 0.011 |
| The built-in rank | costs `bridge` 0.027 to 0.049 of recall@5 on the development questions, each interval wholly below zero. The best configuration (normalisation by length, exact scores for the candidates outside the list) gives −0.0265 [−0.0338, −0.0193], and its `bridge` (0.5776) is below the in-process `hybrid` (0.5965). `hybrid` loses 0.067 to 0.206. A longer list does not help |
| Time | the lexical step alone, the built-in top-*n* query, takes 0.91 s at the median (1.5 s at p95) for a list of 100, which the planner scans in one process, and 0.32 s (0.5 s) for 200 or 500, where it adds two parallel workers. A question's OR query matches nearly every passage, so PostgreSQL ranks them all, and a BM25 score in SQL over the same query would rank as many. The prototype's whole bridge query takes about 6 ms in process ([07 §4](../ssd/services/07-navigation-ssd.md)) |

## Rules (fixed on 2026-12-07 in commit e389084, before the first run)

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

## How it ran

| | |
|---|---|
| Tool | <ul><li>`tools/retrieval/spike.py lexical`, in the workspace's interpreter: the passages into a table of their own, with a generated `tsvector` column and its GIN index, on PostgreSQL 17.12 (the image Compose pins).</li><li>Each development question's exact `ts_rank_cd` for every passage it matches, at the three normalisations in one query, on 12 connections in parallel.</li><li>The top-*n* query timed alone, one at a time, on every 16th development question (100 of the 1,600), at every *r* and *n*. Each query is planned for its own words: no statement is prepared.</li></ul> |
| Comparison | <ul><li>`tools/retrieval/spike.py compare`, in the prototype's interpreter (`IG_PROTOTYPE_DIR`), on the saved set (`IG_RETRIEVAL_DATA`, checked against its sums).</li><li>The reference is the prototype's own functions: its BM25, its fusion, its bridge scoring, its name layer and its recall. A split's cosines are one matrix product, as the prototype computes them, so that its ties fall the same way.</li><li>The service model reuses the reference's name layer and residual ranking, so only the lexical side differs.</li></ul> |
| Deviations | <ul><li>The first run asked one normalisation per query, serially, and timed every question. A query takes over a second, so that run would have taken about five hours, and it was stopped.</li><li>The first full run timed prepared statements: the driver prepares a statement after its fifth execution, and a prepared statement's generic plan cannot read the question's words (see [Time](#time)). The run was repeated with each query planned for its own words, and on every 16th question rather than the first 100, which are all of one question type. Its grid equals the first full run's point for point.</li><li>The rules were not changed.</li></ul> |

## The reference

| | `dense` | `hybrid` | `bridge` |
|---|---:|---:|---:|
| recall@5, test (recorded: 0.554, 0.585, 0.603) | 0.5539 | 0.5850 | 0.6028 |
| recall@5, development | 0.5631 | 0.5965 | 0.6041 |
| rows that differ from the recorded ones (ten best passages, both splits) | 0 | 0 | 0 |

Harness check: with the reference's BM25, every passage a candidate and exact lexical scores for the chunks outside
the list (*h* and *b* exact), the service model gives the reference's `hybrid` and `bridge` scores, bit for bit, for
all 1,600 development questions.

## The candidate list alone

The reference's BM25 as the service's lexical score, over a candidate list of *n*. *b* changes nothing here, so the
table shows *b* zero.

| *n* | *h* | `hybrid` | `bridge` | `bridge` − reference | `hybrid` − reference |
|---:|---|---:|---:|---|---|
| 100 | zero | 0.5857 | 0.6044 | +0.0004 [−0.0043, +0.0046] | −0.0108 [−0.0151, −0.0071] |
| 100 | exact | 0.5965 | 0.6041 | 0 | 0 |
| 200 | zero | 0.5908 | 0.6085 | +0.0045 [+0.0009, +0.0079] | −0.0057 [−0.0088, −0.0031] |
| 200 | exact | 0.5965 | 0.6041 | 0 | 0 |
| 500 | zero | 0.5939 | 0.6064 | +0.0023 [−0.0006, +0.0052] | −0.0027 [−0.0049, −0.0008] |
| 500 | exact | 0.5965 | 0.6041 | 0 | 0 |
| 31,869 | exact | 0.5965 | 0.6041 | 0 | 0 |

- With exact scores for the dense candidates outside the lexical list, a list of 100 is the reference.
- A zero costs `hybrid` up to 0.011. It does not cost `bridge`, whose base weighs the lexical score a third as much;
  at *n* 200 `bridge` even gains 0.0045.
- The reference's top 5 is outside the service's ranked chunks on at most 2 questions (*n* 100, zero), and on none
  otherwise.

## The built-in rank

`ts_rank_cd` on the `simple` configuration, the query the OR of the question's lexemes. *b* moves `bridge` by at most
0.0011. The table shows `hybrid`, `bridge` and its difference with *b* zero, and the difference with *b* exact beside
it; the last column counts the questions whose reference top 5 holds a chunk the service does not rank (*b* zero).

| *r* | *n* | *h* | `hybrid` | `bridge` | `bridge` − reference | `bridge` − reference, *b* exact | `hybrid` − reference | not ranked |
|---:|---:|---|---:|---:|---|---|---|---:|
| 0 | 100 | zero | 0.4420 | 0.5681 | −0.0359 [−0.0444, −0.0283] | −0.0362 [−0.0448, −0.0288] | −0.1545 [−0.1669, −0.1414] | 7 |
| 0 | 100 | exact | 0.4816 | 0.5631 | −0.0410 [−0.0495, −0.0329] | −0.0410 [−0.0495, −0.0329] | −0.1149 [−0.1272, −0.1013] | 5 |
| 0 | 200 | zero | 0.4194 | 0.5627 | −0.0414 [−0.0502, −0.0331] | −0.0414 [−0.0502, −0.0331] | −0.1771 [−0.1910, −0.1632] | 0 |
| 0 | 200 | exact | 0.4816 | 0.5631 | −0.0410 [−0.0495, −0.0329] | −0.0410 [−0.0495, −0.0329] | −0.1149 [−0.1272, −0.1013] | 0 |
| 0 | 500 | zero | 0.3979 | 0.5584 | −0.0456 [−0.0545, −0.0369] | −0.0456 [−0.0545, −0.0369] | −0.1986 [−0.2134, −0.1836] | 0 |
| 0 | 500 | exact | 0.4816 | 0.5631 | −0.0410 [−0.0495, −0.0329] | −0.0410 [−0.0495, −0.0329] | −0.1149 [−0.1272, −0.1013] | 0 |
| 1 | 100 | zero | 0.4365 | 0.5652 | −0.0389 [−0.0475, −0.0310] | −0.0390 [−0.0478, −0.0309] | −0.1600 [−0.1735, −0.1466] | 7 |
| 1 | 100 | exact | 0.4932 | 0.5637 | −0.0403 [−0.0485, −0.0327] | −0.0409 [−0.0490, −0.0333] | −0.1033 [−0.1153, −0.0911] | 5 |
| 1 | 200 | zero | 0.4121 | 0.5595 | −0.0445 [−0.0535, −0.0362] | −0.0443 [−0.0533, −0.0360] | −0.1844 [−0.1986, −0.1700] | 0 |
| 1 | 200 | exact | 0.4932 | 0.5631 | −0.0409 [−0.0490, −0.0333] | −0.0409 [−0.0490, −0.0333] | −0.1033 [−0.1153, −0.0911] | 0 |
| 1 | 500 | zero | 0.3924 | 0.5548 | −0.0493 [−0.0588, −0.0403] | −0.0493 [−0.0588, −0.0403] | −0.2041 [−0.2181, −0.1882] | 0 |
| 1 | 500 | exact | 0.4932 | 0.5631 | −0.0409 [−0.0490, −0.0333] | −0.0409 [−0.0490, −0.0333] | −0.1033 [−0.1153, −0.0911] | 0 |
| 2 | 100 | zero | 0.4039 | 0.5713 | −0.0328 [−0.0415, −0.0245] | −0.0317 [−0.0401, −0.0235] | −0.1927 [−0.2064, −0.1770] | 6 |
| 2 | 100 | exact | 0.5295 | 0.5772 | −0.0268 [−0.0343, −0.0196] | −0.0265 [−0.0338, −0.0193] | −0.0670 [−0.0771, −0.0569] | 4 |
| 2 | 200 | zero | 0.3947 | 0.5694 | −0.0347 [−0.0432, −0.0269] | −0.0342 [−0.0430, −0.0261] | −0.2018 [−0.2159, −0.1862] | 1 |
| 2 | 200 | exact | 0.5295 | 0.5776 | −0.0265 [−0.0338, −0.0193] | −0.0265 [−0.0338, −0.0193] | −0.0670 [−0.0771, −0.0569] | 0 |
| 2 | 500 | zero | 0.3906 | 0.5683 | −0.0358 [−0.0443, −0.0277] | −0.0358 [−0.0443, −0.0277] | −0.2059 [−0.2201, −0.1921] | 0 |
| 2 | 500 | exact | 0.5295 | 0.5776 | −0.0265 [−0.0338, −0.0193] | −0.0265 [−0.0338, −0.0193] | −0.0670 [−0.0771, −0.0569] | 0 |

- Every configuration keeps `bridge` above `hybrid`, by 0.048 at least, but every interval lies wholly below zero;
  the highest upper end is −0.0193. None passes.
- The best `bridge` (0.5776) is also below the in-process `hybrid` (0.5965): the service's `bridge` would not even
  reach the fusion baseline it is meant to beat.
- Normalisation by length (2) is best, and exact scores for the candidates outside the list help it. With exact
  scores a longer list moves `bridge` by at most 0.0006.
- The loss is the scorer's, not the list's: with BM25 the same lists cost nothing. The likely reason, not measured
  here, is that the cover density of an OR query over every word of the question, stop words included, is not the
  term-frequency and document-frequency weighting of BM25. `hybrid`, which weighs the lexical score three times as
  much, shows it most.

## Decision 14's three details

- **The minimum of the scaling.** No development question matches every passage, under BM25 or under the built-in
  rank: on all 1,600 some passage scores 0, so taking 0 as the minimum is exact.
- **A chunk outside the lexical list.** Under BM25 a zero for a dense candidate (*h*) does not lower `bridge` at any
  *n* (each interval reaches zero or lies above it) and costs `hybrid` 0.003 to 0.011; a zero for a bridged chunk
  that is no candidate (*b*) changes nothing. Under the built-in rank exact scores for the candidates raise `hybrid`
  by 0.04 to 0.14, and *b* moves `bridge` by at most 0.0011.
- ***n*.** With BM25, 100 suffices: exact scores outside the list then give the reference, and zeros do not lower
  `bridge`.

So a BM25 score, in SQL or by an extension, needs no keyed score function for `bridge` at *n* 100: *h* and *b* may be
zero. It needs exact scores for the candidates outside the list only if the service's `hybrid` must equal the
in-process one (−0.0108 at *n* 100 with a zero).

## The name layer

The prototype's name layer on the 31,869 passages (`EntityGraph.names`): every recorded mention form longer than two
characters and not numeric, projected onto each passage's word n-grams; a name held by 2 to 100 passages bridges them.
Counts only.

| | |
|---|---:|
| names (forms found in at least one passage) | 96,506 |
| bridging names (2 to 100 passages) | 25,672 |
| names in one passage only | 70,124 |
| names in more than 100 passages | 710 |
| (passage, name) pairs, every name | 560,651 |
| (passage, bridging name) attachments | 196,420 |
| the ten largest numbers of passages per name | 5,517, 5,508, 5,201, 4,732, 4,692, 4,198, 4,037, 3,006, 2,967, 2,404 |
| development questions naming a bridging name (the bridge step skips it) | 1,041 of 1,600 |

WP4.2 compares its name layer with this one per form: its bridging forms with the 25,672 bridging names, and their
chunk links with the 196,420 attachments. Its `links` can hold more name links than attachments, since a name link
goes to every entity that shares a form (decision 6).

## Time

A development question's OR query matches nearly every passage: 31,514 at the median, 31,749 at p95 and 31,829 at
most, of 31,869. The top-*n* query, in milliseconds:

| *r* | *n* 100: median / p95 / max | *n* 200 | *n* 500 |
|---:|---|---|---|
| 0 | 908 / 1,546 / 2,621 | 321 / 563 / 878 | 318 / 542 / 864 |
| 1 | 906 / 1,538 / 2,672 | 317 / 540 / 853 | 317 / 519 / 882 |
| 2 | 906 / 1,521 / 2,741 | 320 / 527 / 983 | 318 / 526 / 1,022 |

- Planned for its own words, the query scans the table: nearly every row matches, so the GIN index does not help.
- For a list of 100 the planner scans in one process; for 200 and 500 it adds two parallel workers, which make the
  query about three times faster, at every normalisation. On 20 questions on a quiet server: 1,019 ms at the
  median for 100, 333 ms for 200. The planner likely underestimates the rank's cost per row, so whether it
  plans the workers turns on the list's length.
- A generic plan, which a prepared statement gets after its fifth execution and which a SQL function may cache,
  cannot read the words. It assumes few matches and takes the index (a bitmap scan over the GIN index, at either
  length). On the same 20 questions the generic plan's median was 1,362 ms for 100 and 1,411 ms for 200. WP4.4's
  function must be planned per call, or it inherits that plan, and WP4.4 checks which plan it gets.
- The cost lies in the query form, an OR over every word of the question, which ranks nearly the whole corpus. A BM25
  score in SQL over the same query would rank as many chunks.
- This is the lexical step alone. The prototype's whole bridge query takes about 6 ms in process.

## For WP4.4

No built-in configuration passes, so the choice (O-3) went to the owner, with three options:

1. **A BM25 score computed in SQL**, from a per-corpus table of document frequencies and lengths, on the same
   `tsvector` and query. It needs no extension. If its tokens matched the evaluation kit's, the BM25 rows above are
   what it would give; the time stays that of the query form.
2. **A BM25 extension.** Not measured here; it adds a dependency to the database image.
3. **First measure BM25 on PostgreSQL's tokens**, in process: the `simple` configuration's lexemes are not the
   evaluation kit's `\w+` tokens, so this tells whether the tokens alone cost recall before either is built.

**The owner chose the first, on 2026-12-07.** WP4.4 builds a BM25 score in SQL on the `simple` configuration's index
and the OR query. With BM25 this run supports *n* 100 with *h* and *b* zero for `bridge` (decision 14 above). Its
tokens are the `simple` configuration's lexemes, not the evaluation kit's `\w+` tokens, so WP4.4 measures what they
cost on the development questions, as this spike did.

## BM25 in SQL on the `simple` lexemes (WP4.4)

WP4.4 built the owner's choice as `ingestion_api.lexical_search_v1` (migration 0025): BM25 with the evaluation kit's
constants over the `simple` configuration's lexemes, held in a generated column with a GIN index, and each chunk's
word occurrences in another. It keeps no table: the OR query matches every current chunk that holds a word of the
question, so the document frequencies are counted on those chunks, and N and the mean length on the corpus's current
chunks, on each call (PL-43). It was measured here, with the rules above, on the gate corpus that WP4.2 builds
through the stack.

**How it ran.** `tools/retrieval/spike.py sql`, in the workspace's interpreter, against a Compose project of its own
with migration 0025 applied:

- The gate corpus holds 31,869 current chunks. `sql` checks that they are one per passage and that each holds the
  passage's two-line text, by its hash.
- It records every match of every development question.
- `compare` then runs the grid of this report, with the scorer `sql` in place of the three normalisations.
- The time is that of `lexical_search_v1` alone, for 100 questions (every 16th), one at a time on a quiet server.

| | |
|---|---|
| The function | equals the kit's BM25 on PostgreSQL's tokens. On 20 development questions (every 80th), the kit's own BM25 class, given each passage's and question's `simple` lexemes in place of its `\w+` tokens, matches the same chunks, and the scores agree to 7.2e-16 relative. A difference below therefore comes from the tokens alone |
| The tokens | differ from the kit's in 14,277 of the 31,869 passages, by about 1 % of their count (2,573,045 lexemes against 2,567,020 tokens): a dotted abbreviation stays one lexeme, a hyphenated compound is indexed whole beside its parts, a decimal number stays one, and a minus sign stays with its number |
| Recall | every configuration of `sql` passes the owner's rule. At the same configuration, `sql` differs from BM25 on the kit's tokens by −0.0002 to +0.0017 of `bridge` recall@5 and by −0.0002 to −0.0009 of `hybrid` (table below). The report's choice rule picks *n* 200 with *h* and *b* zero: `bridge` 0.6088, +0.0047 [+0.0009, +0.0085] against the reference. *n* is fixed on the development questions in WP4.9 |
| Time | `lexical_search_v1` alone takes 437 ms at the median (537 ms at p95, 743 ms at most) for a list of 100, and the same for 200 and 500 (430 and 432 ms): it scores every match, whatever the list's length. The built-in rank above took 908 ms for 100 and 321 ms for 200. With JIT compilation, PostgreSQL's default, the median was 852 ms: compiling took about as long as the query, so the function turns it off. The two runs' scores are equal bit for bit |

`bridge` and `hybrid` recall@5 on the 1,600 development questions; in brackets, the paired difference of `bridge` to
the reference (0.6041) and its 95 % interval:

| *n* | *h*, *b* | `sql` `bridge` | `bm25` `bridge` | `sql` `hybrid` | `bm25` `hybrid` |
|---:|---|---|---|---:|---:|
| 100 | zero | 0.6043 (+0.0002 [−0.0048, +0.0050]) | 0.6044 (+0.0004) | 0.5855 | 0.5857 |
| 100 | exact | 0.6057 (+0.0017 [+0.0001, +0.0034]) | 0.6041 (+0.0000) | 0.5958 | 0.5965 |
| 200 | zero | 0.6088 (+0.0047 [+0.0009, +0.0085]) | 0.6085 (+0.0045) | 0.5899 | 0.5908 |
| 200 | exact | 0.6057 (+0.0017 [+0.0001, +0.0034]) | 0.6041 (+0.0000) | 0.5958 | 0.5965 |
| 500 | zero | 0.6081 (+0.0040 [+0.0008, +0.0073]) | 0.6064 (+0.0023) | 0.5932 | 0.5939 |
| 500 | exact | 0.6057 (+0.0017 [+0.0001, +0.0034]) | 0.6041 (+0.0000) | 0.5958 | 0.5965 |

- *h* and *b* move together in this table. *b* changes nothing at any *n*, for either scorer, as in the grid above.
- With *h* zero, `hybrid` stays below the reference (from −0.0110 at *n* 100 to −0.0033 at *n* 500). It does so with
  the kit's tokens too: the cost is the candidate list's, not the tokens'.
- The function breaks ties by `chunk_id`. The gate corpus is imported in passage-id order, so this is the
  prototype's tie order. The measurement reads every match, so the function's own cut at *k* is not part of it.
- The reference reproduces again: 0.603 / 0.585 / 0.554 on the test questions, every recorded row, and the harness
  point equal on all 1,600 development questions.
