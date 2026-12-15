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

### Results (2026-12-15)

**The run.** The forty texts hold 1,347,171 characters (Ukrainian 479,962, Russian 314,123, English 553,086) and
split into 2,123 chunks (734, 496 and 893). The annotation of the 24 chunks holds 314 spans (Ukrainian 99, Russian
113, English 102); it was recorded before any model ran, and its SHA-256 begins `85b8a3a7b4fe964e`. Every number
below that rests on it rests on an annotation by the agent that runs the milestone, not by a person. Both arms ran
on one card of 8 GB (a laptop's RTX 4060), outside the stack, every chunk of the set after a warm-up, in portions of
16 sorted by length. The library versions of the run beside the lock's:

| Library | The run | `uv.lock` |
|---|---|---|
| `gliner` | 0.2.29 | 0.2.29 |
| `torch` | 2.12.1 (CUDA 12.6) | 2.15.0 |
| `transformers` | 5.12.1 | 5.16.1 |
| `huggingface-hub` | 1.21.0 | 1.33.0 |

**Quality.** Micro-averaged over the chunks of each language; the number of annotated spans in brackets.

| Language | B strict P / R / F1 | C strict P / R / F1 | C − B, strict F1 | B relaxed F1 | C relaxed F1 | C-native strict F1 |
|---|---|---|---|---|---|---|
| Ukrainian (99) | 0.814 / 0.354 / 0.493 | 0.750 / 0.424 / 0.542 | +0.049 | 0.563 | 0.542 | 0.490 |
| Russian (113) | 0.508 / 0.265 / 0.349 | 0.776 / 0.460 / 0.578 | +0.229 | 0.616 | 0.589 | 0.553 |
| English (102) | 0.871 / 0.529 / 0.659 | 0.835 / 0.647 / 0.729 | +0.070 | 0.683 | 0.773 | — |

Per label, strict F1 pooled over the languages:

| Label (spans) | B | C |
|---|---|---|
| person (66) | 0.724 | 0.859 |
| organization (47) | 0.575 | 0.753 |
| location (43) | 0.373 | 0.478 |
| event (31) | 0.612 | 0.667 |
| creative work (35) | 0.607 | 0.618 |
| date (76) | 0.120 | 0.385 |
| product (16) | 0 | 0 |

B finds Cyrillic names but often under another label: its relaxed F1 is above its strict by 0.07 on Ukrainian and by
0.27 on Russian, while C's two scores nearly coincide. Neither model found a product (B named one span a product,
wrongly). Informative, not a rule: without the date label the Ukrainian margin stays where it is (+0.047), so it does
not come from the annotation of dates.

**Cost.**

| | B | C |
|---|---|---|
| Load from local files, offline | 9.65 s | 7.89 s |
| All 2,123 chunks | 89.9 s | 102.0 s |
| 400 chunks at the set's mean length | about 17 s | about 19 s |
| The 400 shortest chunks | 6.3 s | 5.9 s |
| Peak memory allocated | 2,664 MiB | 3,282 MiB |
| Peak memory reserved | 9,428 MiB | 9,994 MiB |

The host's allocator has no expandable segments, so its reservation grows batch by batch, as 11 §8 records for B
(9.5 GiB). With expandable segments in the stack, B peaked at 2.6 GiB, its allocated peak here. C's allocated peak,
3.2 GiB, is within the extractor's share of 3.5 GiB; that it stays there in the stack is an estimate on B's
evidence, and L3.3 measures it.

**Files.** C reads these files, from the hub's cache at the `main` reference of each repository:

| Repository, revision | File | Bytes | SHA-256 |
|---|---|---|---|
| `urchade/gliner_multi-v2.1`, `443d26d654e0324125a96bebd8e796c14ff2efe6` | `gliner_config.json` | 477 | `e25f61d91620df84aae8076811ee592e926e94d341b82e7bc1be359718f83017` |
| | `model.safetensors` | 1,155,830,112 | `2100142f31627531497850659dcb3821c99d5e71c08a8e01a98e4b11ef32a199` |
| `microsoft/mdeberta-v3-base`, `a0484667b22365f84929a935b5e50a51f71f159d` | `config.json` | 579 | `bcffcd343dc5efa5ef2d5a58d2b405eed108f01cc45b48d0a907b333ec41801f` |
| | `spm.model` | 4,305,025 | `13c8d666d62a7bc4ac8f040aab68e942c861f93303156cc28f5c7e885d86d6e3` |
| | `tokenizer_config.json` | 52 | `3f3978e0c036f2c2588cac34a6047cbb0af0b0dc1814254e291028529805496d` |

The audit hook sees files opened, not files mapped into memory: `model.safetensors` is named by the library's
loader, which takes it before `pytorch_model.bin` when both are present. The encoder's own weights are not read; the
GLiNER file holds them. Licences, by the model cards: `gliner_multi-v2.1` Apache-2.0, `mdeberta-v3-base` MIT.
Loading the tokenizer under `transformers` 5.12.1 logs a warning about the tokenizer's regular expression; the
library's word count equalled `TOKEN`'s on every chunk, and whether the lock's version still warns is L3.3's check.

**The window.**

- C's `max_len` is 384 words; the library reads no word past it. B's is 2,048.
- The encoder does not bound tokens: its positions are relative (`relative_attention`, no `position_biased_input`),
  its tokenizer has no maximum length, and chunks of up to 659 tokens with the prompt ran whole. The token part of
  the rule does not apply.
- Words per chunk at 1,024 characters, by C's window:

| Language | p50 | p95 | max | over 384 | over 345.6 (0.9 × 384) | tokens with the prompt, p50 / p95 / max |
|---|---|---|---|---|---|---|
| Ukrainian | 131 | 227 | 347 | 0 | 1 | 279 / 442 / 659 |
| Russian | 126 | 206 | 409 | 1 | 2 | 262 / 400 / 648 |
| English | 135 | 200 | 257 | 0 | 0 | 216 / 319 / 469 |

- The tail test fails. The longest Cyrillic chunk, 409 words in 1,010 characters (a list of dated entries, dense in
  punctuation, which the word splitter counts), gives three forms in its last 300 characters, and none of them is
  among the forms C finds in the whole chunk.
- `max_chunk_chars` is **960**: every size from 512 to 960 keeps every Cyrillic chunk within 345.6 words (at most 337
  from 832 to 960), and no size from 1,024 up does (409 words at 1,024). "1,024 fits" does not hold. At 960 the
  forty texts give 2,278 chunks against 2,123, 7 % more.

### Verdict

| Rule | Result | Holds |
|---|---|---|
| 1. C ≥ B + 0.10, strict F1, on Ukrainian and on Russian | Ukrainian +0.049, Russian +0.229 | **no**, on Ukrainian |
| 2. C ≥ B − 0.10 on English | +0.070 | yes |
| 3. Loads offline under `gliner` 0.2.29 | yes | yes |
| 4. Peak memory within 3.5 GiB | 3.2 GiB allocated; in the stack an estimate | yes, to be confirmed by L3.3 |
| 5. 400 chunks within 120 s | about 19 s | yes |
| English labels | C-native is lower than C on both Cyrillic languages | the English labels stay |
| Window | `max_chunk_chars` 960 | 1,024 does not fit |

**C is not adopted under the registered rules**, and the report stops for the owner: on Ukrainian C beats B by
0.049, half the margin rule 1 asks. The owner's choices, as the numbers read:

- **adopt C as an exception**: it is better than B on every language and on six labels of seven, as fast, and
  within the memory share; the Ukrainian margin rests on 99 spans in eight chunks, annotated by the agent;
- **name another candidate**, measured by the same rules on the same annotation;
- **keep B**, the weakest on Cyrillic labels.

The probe recommends the first, with `max_chunk_chars` 960 in the profile. L3.3 waits for the owner's answer;
L3.1b runs its grouping and the chunk sizes up to 960 meanwhile.
