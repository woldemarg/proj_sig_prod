# Demo L3 probes: the extractor's model, grouping and chunk size, normalisation

The probes of the milestone «L3 Demo multilingual entities» ([plan](../plans/demo-l3.md), section «Probes»). Each
section states its rules, registered with their date before the probe's first run, then its results. The texts,
their titles, the annotation and the raw outputs stay outside the repository; this report carries aggregates only.

## Model (L3.1a, #233)

### Rules (registered 2026-12-15, before the first run)

**The set.** Forty public texts: four topics (A to D) of ten, each topic with four Ukrainian, three Russian and three
English texts (16, 12 and 12 in all). The topics are neutral subject areas with many named entities; the titles are
chosen by hand, one subject a text, and kept outside the repository with their topic letter and language. The texts
are fetched at run time by the loader's `fetch` (`ig_ingestion.loader`, the same query) from the Ukrainian, Russian
and English editions of its article source. They are split by the `parity` chunking profile (`recursive_char`,
1,024 characters, overlap 128) with `ig_ingestion.splitter.split`.

**The annotation sample.** Twenty-four chunks: for each language and topic two chunks of two different texts, drawn
with seed 42 among the chunks of at least 300 characters. Each chunk is annotated before any model's output for it
is read, by these guidelines:

- a span is a name as the text writes it (its case form kept), the longest that names one thing; nested names are
  not annotated separately;
- `person`: a named individual; `organization`: a named organisation, institution, company, team, group of
  performers or agency; `location`: a named place (a country, a city, a region, a river, a mountain, a named
  building or venue); `event`: a named event (a competition, a festival, a named historical event, a mission's named
  phase); `creative work`: a titled work (a book, a piece of music, an album, a film, a painting); `product`: a named
  product or vehicle (a device, a spacecraft, software, a model of a machine); `date`: an explicit date, year,
  decade or century;
- not annotated: adjectives of nationality or place, names of languages, common nouns, pronouns, numbers that are
  not dates, quantities and durations.

The annotator is the agent that runs the milestone, not a person; the report says so wherever it uses the numbers.

**The arms.** B, the current model of the `parity` profile (`knowledgator/gliner-bi-base-v2.0` with the label
encoder `BAAI/bge-small-en-v1.5`); C, the candidate 03 §3.1 names (`urchade/gliner_multi-v2.1`). Both with the
profile's seven English labels and threshold 0.5, through the pinned library (`gliner` 0.2.29), offline. A secondary
arm, C-native, runs C with the seven labels in the chunk's language on the Cyrillic chunks; it informs, it decides
nothing.

**Scoring.** Per chunk, the set of `(canon(surface), label)` pairs after the product's best-span-per-form rule
(`best_spans`); the annotation becomes the same set. Strict: a pair matches when form and label are equal. Relaxed:
when the form is equal. Precision, recall and F1, micro-averaged over the chunks, per language; per label pooled over
the languages. The sample size is stated beside every number.

**Decision.** C is adopted when all hold:

1. C's strict F1 is at least B's plus 0.10, on the Ukrainian chunks and on the Russian chunks each;
2. C's strict F1 on the English chunks is at least B's minus 0.10;
3. C loads from local files with `HF_HUB_OFFLINE=1` under `gliner` 0.2.29;
4. C's peak device memory while extracting portions of 16 chunks stays within the extractor's share of the card,
   3.5 GiB (11 §8);
5. a batch of 400 chunks of the set extracts in at most 120 seconds on the reference card (8 GB).

If 1 or 2 fails, C is not adopted and the report stops for the owner: another candidate needs the owner's approval.
If 3, 4 or 5 fails, the report names the cost and the owner decides. The English labels stay when C-native's strict
F1 is not higher than C's by more than 0.05 on either Cyrillic language; otherwise the report names the difference
for the owner (the label list is one for the whole corpus).

**The window**, measured for the adopted model (and reported for both):

- the words of each chunk by the library's word splitter (the pattern `TOKEN` in `entity/extract.py` counts the
  same), against the model's `max_len`;
- the encoder's tokens of each chunk with the label prompt, and whether the tokenizer or the encoder bounds them;
- a direct test: on the longest Cyrillic chunk of the set, the forms C finds in its last 300 characters given alone
  must all be among the forms C finds in the whole chunk;
- `max_chunk_chars`: the largest size `s`, a multiple of 64 from 512 to 2,048, for which every Cyrillic chunk of the
  forty texts under `recursive_char` of size `s` (overlap 128) has at most 0.9 × `max_len` words (the margin of
  02 §3.1's `l_max`) and, if the encoder bounds tokens, at most 0.9 of that bound with the prompt. The verdict
  "1,024 fits" holds when `max_chunk_chars` is at least 1,024.

**Also recorded:** every file the adopted model reads while it loads (by an audit hook on file opens), with its size
and SHA-256; its revision and licence; the library versions of the run beside the lock's.
