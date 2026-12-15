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
- `person`: a named individual; `organization`: a named organisation, institution, company, agency or group;
  `location`: a named place (a country, a city, a region, a natural feature, a named building); `event`: a named
  event, recurring or once; `creative work`: a titled work; `product`: a named product (a device, a vehicle,
  software, a model of a machine); `date`: an explicit date, year, decade or century;
- not annotated: adjectives of nationality or place, names of languages, common nouns, pronouns, numbers that are
  not dates, quantities and durations.

The annotator is the agent that runs the milestone, not a person; the report says so wherever it uses the numbers.
(After the review of the probe's PR the examples in the labels' definitions were made neutral, since some named the
set's subject areas; the labels, their scope and every other rule are as committed before the first run.)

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
113, English 102); it was recorded before any model ran, and the SHA-256 of its text with LF line ends begins `85b8a3a7b4fe964e`. Every number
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
| English (102) | 0.871 / 0.529 / 0.659 | 0.835 / 0.647 / 0.729 | +0.071 | 0.683 | 0.773 | — |

Per label, strict, pooled over the languages:

| Label (spans) | B P / R / F1 | C P / R / F1 |
|---|---|---|
| person (66) | 0.754 / 0.697 / 0.724 | 0.887 / 0.833 / 0.859 |
| organization (47) | 0.625 / 0.532 / 0.575 | 0.761 / 0.745 / 0.753 |
| location (43) | 0.688 / 0.256 / 0.373 | 0.667 / 0.372 / 0.478 |
| event (31) | 0.833 / 0.484 / 0.612 | 0.941 / 0.516 / 0.667 |
| creative work (35) | 0.810 / 0.486 / 0.607 | 0.850 / 0.486 / 0.618 |
| date (76) | 0.714 / 0.066 / 0.120 | 0.636 / 0.276 / 0.385 |
| product (16) | 0 / 0 / 0 | 0 / 0 / 0 |

B finds Cyrillic names but often under another label: its relaxed F1 is above its strict by 0.07 on Ukrainian and by
0.27 on Russian, while C's two scores nearly coincide. By form alone (relaxed), B is ahead on Ukrainian (0.563
against 0.542) and on Russian (0.616 against 0.589). That matters because an entity's key is its form without its
label (`entity/resolve.py`), so the forms decide which entities exist and the labels only what they are called.
Neither model found a product (B named one span a product, wrongly). Informative, not a rule: without the date label,
C's margin is +0.047 on Ukrainian and +0.265 on Russian, and on English B is ahead (0.742 against 0.725).

**Cost.**

| | B | C |
|---|---|---|
| Load from local files, offline | 9.65 s | 7.89 s |
| All 2,123 chunks | 89.9 s | 102.0 s |
| 400 chunks at the set's mean length | about 17 s | about 19 s |
| The 400 shortest chunks | 6.3 s | 5.9 s |
| Peak memory allocated | 2,664 MiB | 3,282 MiB |
| Peak memory reserved | 9,428 MiB | 9,994 MiB |

C took 13 % longer than B over the whole set. Rule 4 names the extractor's share of 11 §8, the whole process's memory
as the driver reports it, and this run did not measure that: it read the allocator's peaks. The host's allocator has
no expandable segments, so its reservation grows batch by batch, as 11 §8 records for B (9.5 GiB). With expandable
segments in the stack, B's share peaked at 2.6 GiB, about its allocated peak here; on that evidence C's share would be
about 3.2 GiB, within 3.5 GiB. That is an estimate; L3.3 measures it in the stack.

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
- The encoder has no hard token bound: its positions are relative (`relative_attention`, no
  `position_biased_input`) and its tokenizer has no maximum length. It was trained on 512 positions
  (`max_position_embeddings`), and Cyrillic chunks pass that with the prompt: 13 at 1,024 characters (up to 659
  tokens), 9 at 960 (up to 552). In 8 of those 9, C still finds a name in the last 300 characters of the whole chunk,
  so the tokens past 512 are read; how well, the sample cannot say. The token part of the rule is taken not to apply.
  This is an inference: were 512 a bound, the rule's 0.9 × 512 = 460.8 tokens would give 704 characters (23 chunks
  pass 460.8 at 960, 4 at 768, none at 704).
- Words per chunk at 1,024 characters, by C's window:

| Language | p50 | p95 | max | over 384 | over 345.6 (0.9 × 384) | tokens with the prompt, p50 / p95 / max |
|---|---|---|---|---|---|---|
| Ukrainian | 131 | 227 | 347 | 0 | 1 | 279 / 442 / 659 |
| Russian | 126 | 206 | 409 | 1 | 2 | 262 / 400 / 648 |
| English | 135 | 200 | 257 | 0 | 0 | 216 / 319 / 469 |

- The tail test fails, and it cannot tell truncation from context. On the Cyrillic chunk with the most words, 409
  words in 1,010 characters (a list of dated entries, dense in punctuation, which the word splitter counts), none of
  the three forms C finds in the last 300 characters alone is among the forms it finds in the whole chunk; the
  library dropped the words past 384, so there the cause is certain. At 960 characters the chunk with the most words
  (337) misses two of three. But on 30 control chunks well inside every bound (at most 400 tokens, at least 700
  characters) 66 of 129 tail forms are missing too: a passage read alone gives other spans than read in its
  context. The test is kept as registered and reported; the decision rests on the word bound, which is the
  library's own cut.
- `max_chunk_chars` is **960**: every size from 512 to 960 keeps every Cyrillic chunk of the forty texts within
  345.6 words (at most 337 from 832 to 960), and no size from 1,024 up does (409 words at 1,024). "1,024 fits" does
  not hold. 960 is a property of these texts, not a guarantee: at the density of the 409-word chunk, 960 characters
  hold about 389 words, so a chunk can still pass the window, and the extractor still counts every `truncated`
  text. At 960 the forty texts give 2,278 chunks against 2,123, 7 % more.

### Verdict

| Rule | Result | Holds |
|---|---|---|
| 1. C ≥ B + 0.10, strict F1, on Ukrainian and on Russian | Ukrainian +0.049, Russian +0.229 | **no**, on Ukrainian |
| 2. C ≥ B − 0.10 on English | +0.071 | yes |
| 3. Loads offline under `gliner` 0.2.29 | yes | yes |
| 4. Peak memory within 3.5 GiB, as 11 §8 counts it | not measured that way: 3.2 GiB allocated, 9.8 GiB reserved without expandable segments | open: an estimate of about 3.2 GiB; L3.3 measures it in the stack |
| 5. 400 chunks within 120 s | about 19 s | yes |
| English labels | C-native is lower than C on both Cyrillic languages | the English labels stay |
| Window | `max_chunk_chars` 960 | 1,024 does not fit |
| Tail test (#233, criterion 4) | fails at 1,024 and at 960, and misses 66 of 129 forms on control chunks that are not truncated, so it cannot test truncation | replaced by the word bound behind `max_chunk_chars`; the owner accepts the substitute with the model decision |

**C is not adopted under the registered rules**, and the report stops for the owner: on Ukrainian C beats B by
0.049 in strict F1, half the margin rule 1 asks. The owner's choices, as the numbers read (all against the agent's
annotation, 99 Ukrainian spans in eight chunks):

- **adopt C as an exception**: it is ahead of B by strict F1 on every language and on six labels of seven; by form
  alone B is ahead on both Cyrillic languages (by 0.021 and 0.027), and without dates on English; C took 13 %
  longer, within rule 5; its memory in the stack is L3.3's to measure;
- **name another candidate**, measured by the same rules on the same annotation;
- **keep B**: the weakest on Cyrillic labels, with a window of 2,048 words, so 1,024 characters stay.

The probe recommends the first, with `max_chunk_chars` 960 in the profile.

**The owner's decision** is asked on this report's PR and written here before it merges, so the merge approves a
named choice; L3.3 starts after it. Until then L3.1b measures 960 beside 1,024, which applies only if C is adopted.

## Grouping and chunk size (L3.1b, #242)

### Rules (registered 2026-12-15, before the first run)

**The corpora.** L3.1a's forty texts, as text files named by language and topic letter only, loaded by the loader
(`--directory`) into four corpora of one stack with models (`models.yaml` on the card of 8 GB, the gateway on Vertex
AI's routes, `IG_EMBEDDER=gemini`, with the Qwen3 route beside it; no chat key, so no summaries):

| Corpus | Embedding and growth profiles | Chunking |
|---|---|---|
| G-1024 | `gemini`, the stack's defaults | `parity`, 1,024 / 128 |
| Q-1024 | `qwen3`, the control | `parity` |
| G-960 | `gemini` | 960 / 128, `recursive_char` with `parity`'s separators, registered for the probe only |
| Q-960 | `qwen3` | 960 / 128 |

Every other kind binds the stack's default profile. Each corpus is read once its last batch has its epoch and the
served run is based on that epoch. 960 is L3.1a's `max_chunk_chars` for the candidate model; the other sizes up to it
are not run.

**Measures**, per corpus, over its chunks:

- *Neighbours* (the vectors alone): for each chunk, its 10 nearest chunks by cosine among the chunks of other
  documents. `s_topic` is the share of them with the chunk's topic; `s_cross` the share with the chunk's topic in
  another language. Under a grouping by topic alone, `s_cross` would equal `e_cross`, the share of other-language
  chunks among the chunks of the same topic in other documents. The cross-language index `X` = mean `s_cross` / mean
  `e_cross`: 1 when language does not matter within a topic, 0 when no neighbour crosses a language.
- *The map*: each chunk is assigned to its concept of highest membership weight, and through it to the served run's
  community at level 1 and at level 2. Per level: topic purity `T` and language purity `L` (the chunks of the
  community's majority topic, or language, over all chunks, summed over communities), and the adjusted mutual
  information of the assignment with the topic (`AMI_t`) and with the language (`AMI_l`), which corrects for chance
  and the number of classes.
- *Embedding bounds*: every document reaches `ready` (none fails at the embedding); the tokens per chunk of the
  Qwen3 server's tokenizer (its bound is 1,024 tokens), p50 / p95 / max per language at both sizes.

**Verdict on grouping**, per embedder, on the 1,024 corpora, at level 1:

- *by language* when `AMI_l` ≥ 2 × `AMI_t`, or `X` < 0.2;
- otherwise *by topic* when `AMI_t` ≥ 2 × `AMI_l` and `X` ≥ 0.5;
- otherwise *mixed*.

The demonstration promises topics shared across languages only when the default embedder (`gemini`) groups by
topic; with *mixed* or *by language* it does not (plan, decision 5). The control's verdict is reported beside it and
decides nothing.

**Verdict on the chunk size.** 1,024 does not fit the candidate's window (L3.1a), so 960 is measured. The topics hold
at 960 when, under the default embedder at level 1, `T` and `AMI_t` are each at most 0.05 below their values at 1,024
and `X` at most 0.05 below. Then the demonstration's chunking profile is 960 / 128, shipped with L3.6 (#238); if not,
the report names the loss and the owner decides between the smaller chunk and the extractor reading a long chunk in
windows (a task of its own). If the owner keeps the current model (L3.1a), 1,024 stays and this verdict does not
apply. The report gives the demonstration corpus's chunk count at each size, scaled from the forty texts.

### Results (2026-12-15)

**The run.** One stack with models on a card of 8 GB, the gateway on Vertex AI's routes with the Qwen3 server beside
it, the four corpora loaded one after another by the loader's directory mode. All 160 documents reached `ready` and
no job failed. Each corpus was read once its served run rested on its last epoch (6 at 1,024, 7 at 960) and no job
was queued or running. The forty texts split into 2,123 chunks at 1,024 (Ukrainian 734, Russian 496, English 893)
and 2,278 at 960 (792, 525, 961): 7.3 % more. Every chunk had a concept, so every chunk is in the map's measures.

**Neighbours, and the map at level 1.** The verdict column applies the grouping rule to each corpus; the rule
decides on the 1,024 corpora.

| Corpus | `s_topic` | `s_cross` | `e_cross` | `X` | Communities | `T` | `L` | `AMI_t` | `AMI_l` | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| G-1024 | 0.913 | 0.314 | 0.730 | 0.430 | 67 | 0.877 | 0.762 | 0.540 | 0.343 | mixed |
| Q-1024 | 0.927 | 0.378 | 0.730 | 0.518 | 26 | 0.882 | 0.478 | 0.664 | 0.040 | by topic |
| G-960 | 0.913 | 0.312 | 0.729 | 0.428 | 64 | 0.846 | 0.814 | 0.504 | 0.342 | mixed |
| Q-960 | 0.922 | 0.374 | 0.729 | 0.513 | 23 | 0.868 | 0.490 | 0.614 | 0.053 | by topic |

**The map at level 2.** Communities count those that hold a chunk.

| Corpus | Communities | `T` | `L` | `AMI_t` | `AMI_l` |
|---|---|---|---|---|---|
| G-1024 | 64 | 0.814 | 0.755 | 0.496 | 0.350 |
| Q-1024 | 22 | 0.881 | 0.475 | 0.669 | 0.039 |
| G-960 | 60 | 0.846 | 0.688 | 0.544 | 0.270 |
| Q-960 | 19 | 0.740 | 0.460 | 0.540 | 0.025 |

**The Qwen3 server's tokens per chunk**, p50 / p95 / max; no chunk exceeds its bound of 1,024 at either size.

| Language | 1,024 characters | 960 characters |
|---|---|---|
| Ukrainian | 370 / 543 / 844 | 344 / 504 / 790 |
| Russian | 279 / 456 / 945 | 264 / 443 / 784 |
| English | 160 / 257 / 445 | 148 / 241 / 432 |

### Verdict

**Grouping: mixed under the default embedder.** At level 1 under `gemini`, `AMI_l` (0.343) is below twice `AMI_t`
(1.080), so not by language; `AMI_t` (0.540) is below twice `AMI_l` (0.686) and `X` (0.430) below 0.5, so not by
topic. The demonstration therefore does not promise topics shared across languages (plan, decision 5): the graph
grows, a fragment is reached, and case forms merge within a language. The control groups by topic and decides
nothing.

Beside the rule: the vectors alone differ less between the two embedders (`s_topic` 0.913 and 0.927, `X` 0.43 and
0.52) than their maps do. Under `gemini` level 1 holds 67 communities, with 76 % of the chunks in their community's
majority language, and level 2 barely coarsens it (64); under `qwen3` level 1 holds 26, with 48 %.

**Chunk size: the topics hold at 960.** Under `gemini` at level 1, `T` falls by 0.031, `AMI_t` by 0.036 and `X` by
0.002, each within 0.05. If the owner adopts C (L3.1a), the demonstration's chunking profile is 960 / 128 with
`parity`'s separators, shipped with L3.6 (#238); if B stays, 1,024 stays. Under the control `AMI_t` fell by 0.050, at
the bound; the control decides nothing. Beyond the rule, the control's level 2 lost more at 960 (`T` 0.881 to 0.740,
`AMI_t` 0.669 to 0.540), which would matter only if `qwen3` became the default.

**The demonstration corpus.** The forty texts give 53.1 chunks a document at 1,024 and 57.0 at 960. At those lengths
the 300–500 documents of the roadmap to the demonstration (outside this repository) make 15,900–26,500 chunks at
1,024 and 17,100–28,500 at 960. That roadmap's own estimate, 20,000–40,000 at 1,024, assumes longer documents than
the probe's; 960 makes it 21,500–42,900. The time to
the map at either size is L6's to measure.

**Embedding.** No document failed at the embedding, and no chunk exceeds the Qwen3 server's bound at either size (the
longest, a Russian chunk of 1,024 characters, is 945 tokens).

The owner's merge of this report approves both verdicts (plan, decision 1).

## Normalisation (L3.2, #234)

### Rules (registered 2026-12-15, before the first run)

**The division of work**, fixed before the probe (plan, decision 3): `canon` gains only deterministic rules; `words`
lemmatises Cyrillic words, so `word_grams` recognises case forms in a chunk's text and in a question; the resolver
picks an entity's key by the mention's label. No label logic enters `ig_common`, and no signature changes.

**The input.** The mentions C (L3.1a's candidate, the probe's recommendation) finds in all 2,123 chunks of the forty
texts, after `best_spans`. If the owner chooses another model, the probe's numbers are rerun on that model's mentions
before L3.4 merges.

**The lemmatiser.** `pymorphy3` with its Ukrainian and Russian dictionary packages (`pymorphy3-dicts-uk`,
`pymorphy3-dicts-ru`), the latest releases, through the dictionary only (no download, no network). A word's lemma is
the normal form of its first parse, taken again until it no longer changes (at most three times), so that a lemma's
lemma is itself and `words(key)` gives the key's own words. `simplemma` is measured in its place only if `pymorphy3`
fails a dependency check below.

**The dictionary of a word**, by the word alone, so that one word gets one lemma in a key, a chunk and a question:
a letter only Ukrainian writes (і, ї, є, ґ) sends it to the Ukrainian dictionary, one only Russian writes (ы, э, ъ,
ё) to the Russian; otherwise the dictionary that knows the word when only one does; otherwise the Ukrainian. Its
errors are counted on every Cyrillic word of the forty texts against the text's own language.

**The arms**, each a key per mention:

| Arm | Key |
|---|---|
| N0 | today's: `canon(surface)` |
| N1 | N0, then, only for a key with a Cyrillic letter: one Unicode form (NFC), one apostrophe for its variants (’ ʼ ‘ ′ \`), and the quotes « » „ “ ” removed |
| N2 | N1 with every Cyrillic word replaced by its lemma, for every label but `date` and `product` (the exception) |
| N3 | N2 without the exception |

A key without a Cyrillic letter is the same in every arm, byte for byte, so the English reference's pinned numbers
cannot move; the rules are kept to Cyrillic strings rather than shown harmless on Latin ones.

**Measures**, per arm and per language of the text:

- entities: the distinct keys, and the mentions per entity;
- false merges: from the entities whose N2 key joins two or more N1 keys, 60 drawn with seed 42 (30 of each
  Cyrillic language, or all if fewer); one is a false merge when its N1 keys name different things, judged by the
  agent from the chunks they come from. The same for N3's extra joins of `date` and `product`, all of them if fewer
  than 30;
- unmerged forms: pairs of N2 keys of one label and language that share their first four letters and differ in
  length by at most three; 60 drawn with seed 42 (30 a language); a pair is unmerged when both name one thing;
- lemma of a lemma: the Cyrillic words of the texts whose first normal form is not a fixed point;
- time: the resolver's `entity.resolve` jobs of L3.1b's stack on batches of up to 400 chunks without lemmatisation,
  and, offline, the time to lemmatise every word of 400 consecutive chunks of the texts, the added cost per batch,
  with a cache per process and without;
- the dependency: added to `ig-common` on a scratch branch and locked with `uv lock`; the images of `entity`,
  `navigation` and `description` built before and after, their sizes; the `entity` image run with no network and a
  read-only file system lemmatises one Ukrainian and one Russian word; the licences of the code and the dictionaries.

**Verdict.**

- N2 is adopted when on each Cyrillic language at most 5 % of the drawn joins are false merges and the dependency
  checks pass. The licences are named for the owner; a data licence that asks for attribution or share-alike is
  stated, not decided here.
- The exception for `date` and `product` stays unless N3's extra joins hold no false merge and number at least five.
- The added resolution time is reported; above 30 seconds a batch it is a cost the owner weighs.
- The display form: for 20 entities of N2 with two or more surfaces, drawn with seed 42, the key (lemmas, lower case)
  and the first mention's surface are set side by side; the first mention's surface becomes the display form when
  the key reads wrongly (a name whose words lose their agreement, a lemma that is not the name's word) in more than
  two of the 20.
- Passport terms: the Ukrainian stop-word list is passed through the lemmatiser; the report counts the stop words
  whose lemma is not themselves and checks that every case form of a stop word in the texts lemmatises to an entry
  of the lemmatised list. "Passing the lists through `words`" suffices when none is missed.
- The table of examples for 03 (inputs and outputs of `canon`, `words` and the resolver's key per label) uses common
  words and invented names only.

### Results (2026-12-15)

**The input.** C found 15,291 mentions in the 2,123 chunks: Ukrainian 5,161, Russian 3,368, English 6,762. The
lemmatiser is `pymorphy3` 2.0.6 with `dawg2-python` 0.9.0, `pymorphy3-dicts-uk` 2.4.1.1.1663094765 and
`pymorphy3-dicts-ru` 2.4.417150.4580142. The samples were judged by the agent that runs the milestone, from the chunks
the keys come from.

**Entities per arm**, with mentions per entity under N0 and N2:

| Language | N0 | N1 | N2 | N3 | Mentions per entity, N0 → N2 |
|---|---|---|---|---|---|
| Ukrainian | 3,672 | 3,672 | 3,325 (−9.4 %) | 3,314 | 1.41 → 1.55 |
| Russian | 2,270 | 2,270 | 2,034 (−10.4 %) | 2,024 | 1.48 → 1.66 |
| English | 3,826 | 3,826 | 3,826 | 3,826 | 1.77 |

N1 joined no two keys of these texts.

**False merges.** N2 joins two or more N1 keys in 257 Ukrainian and 174 Russian entities. Of the 30 drawn in each,
none is a false merge in Ukrainian. In Russian, three are (10 %):
- one joins two things of one name, which exact keys also join once their forms coincide;
- two join a common noun's case forms taken from chunks about different instances of it.

N3's extra joins of `date` and `product` number 19. All were judged, and one is a false merge: a common noun's forms
naming two objects. The rule does not single out common nouns, so these counts read it literally. Counting only
joins of names, beyond the rules, Russian has 1 of 30 (3.3 %) and the extra joins none.

**Unmerged forms.** The candidate pairs number 2,149 in Ukrainian and 656 in Russian. Of the 30 drawn in each, none
is unmerged in Ukrainian and three are in Russian:
- one from the dictionary rule: a Russian word sent to the Ukrainian dictionary, whose lemma differs from its other
  forms';
- one from the dictionary's guessed lemma of an unknown word;
- one from the exception: two case forms of a year.

**The dictionary rule**, on every Cyrillic word of the texts against the text's own language: it sends 1.5 % of the
Ukrainian tokens (297 of 16,254 types) and 39 % of the Russian ones (3,473 of 11,645 types) to the other language's
dictionary. Beyond the rules, what reaches a key is the lemma: under the registered default (Ukrainian) a word gets
another lemma than its own language's dictionary gives in 0.4 % of the Ukrainian tokens and 10.6 % of the Russian
ones; a Russian default gives 10.5 % and 0.5 %. Four of the 30 one-letter Cyrillic words of the texts change, so an
initial can read as a word.

**Lemma of a lemma.** 654 of the 26,946 Cyrillic word types (2.4 %) change again after one step. Fifteen are not
fixed after the registered three steps: seven reach a fixed point at the fourth, and eight cycle. For those fifteen,
`words(key)` would differ from the key. The arms' counts used the registered three steps.

**Time.** The resolver's `entity.resolve` jobs on L3.1b's stack took 0.35–1.50 s a batch of 335–387 chunks.
Lemmatising every word of 400 consecutive chunks took 0.95 s with a cache per process and 3.05 s without (five
batches): about 1 to 3 s added a batch.

**The dependency.** Added to `ig-common` on a scratch branch, `uv lock` adds four packages: `pymorphy3`,
`dawg2-python` and the two dictionary packages. The images grow by 58 MB each: `entity` from 223 to 281 MB,
`navigation` and `description` from 316 to 374 MB; the model image, which runs the extractor in the stack, carries it
too. The `entity` image, run with no network and a read-only file system, lemmatises a Ukrainian and a Russian word.
Licences: `pymorphy3` and `dawg2-python` MIT; the dictionary packages' code MIT and their data CC BY-SA 3.0; the
Ukrainian package's metadata names GPLv3 as well.

**The display form.** 450 entities of N2 with a Cyrillic key have two or more surfaces; 20 were drawn. The key reads
wrongly in 8: names of several words lose their agreement, and unknown surnames get the dictionary's guessed lemma.

**Passport terms.** 47 of the 134 Ukrainian stop words have a lemma other than themselves. A list passed through the
lemmatiser newly filters 73 word types (501 tokens) of the Ukrainian texts: case forms of stop words, and one
homonym of a content word. The registered check: 85 case forms of stop words (the forms of each stop word's first
parse) occur in the texts, and 13 of them (756 tokens) lemmatise to no entry of the lemmatised list. They are
homonyms whose first parse is another part of speech, and pronouns the dictionary lemmatises two ways. Today's list
filters none of the 13 either, so a lemmatised list loses nothing against it. The commonest of them, a conjunction of
698 tokens, is missing from today's list. How the terms read as lemmas was not measured: a term of two words loses its
agreement as a key does.

**Keys, forms and grams.** Found while measuring: N1's rules change a key, but `words` keeps the text's apostrophe,
so a key's form would miss its own gram in a chunk. The rules N1 applies to keys must apply in `words` too, to each
whitespace-separated token with a Cyrillic letter before the text is split into words: three of the variants split a
word in `words` otherwise. A Latin word with an apostrophe beside Cyrillic ones keeps its own. With each lemma taken to a fixed point,
`words(key)` gives the key's words, and keys, forms and grams agree.

### Verdict

- **N2 is not adopted under the registered rule.** False merges are 0 of 30 in Ukrainian and 3 of 30 (10 %) in
  Russian, above the 5 % bar. The dependency checks pass. The report stops for the owner. The choices, as the
  numbers read:
  - **adopt N2 as an exception.** Two of the three Russian false merges join a common noun's case forms across its
    instances, which is the join exact keys already make between two mentions of one form of that noun. Counting
    names only, Russian has 1 of 30 (3.3 %). Entities fall by 9.4 % in Ukrainian and 10.4 % in Russian, and English
    keys do not change.
  - **keep today's keys**, with N1's deterministic rules only. A name's case forms then stay separate entities, and
    the demonstration does not show them as one.
- **The exception for `date` and `product` stays:** one of N3's 19 extra joins is a false merge under the rule. Dates
  and products keep `canon`'s key, and the resolver keys by label (plan, decision 3). Beyond the rule: the dictionary
  gives some date words another word's lemma, and it splits one year's forms between lemmas, so lemmatised dates would
  not join reliably either.
- **The time** added is about 1 to 3 s a batch, below 30 s.
- **The display form is the first mention's surface,** for a key with a Cyrillic letter: 8 of 20 such keys read
  wrongly, more than two. It can be a case form. A key without a Cyrillic letter keeps today's form.
- **Passing the stop-word lists through `words` does not suffice:** 13 case forms are missed. L3.5a (#237) builds
  each list from the lemmas of its words and of their case forms, reviewed so that no content word enters, and adds
  the missing conjunction. How terms read as lemmas is seen at the gate (L3.7, #239).
- Beyond the rules, for L3.4 (#236), if N2 is adopted:
  - a word of one letter is left as it is (an initial);
  - the dictionary default stays Ukrainian (a Russian default moves the errors to Ukrainian text, 10.5 % against
    10.6 %);
  - a lemma chain is followed until a form repeats, ending at its fixed point or, when it cycles, at the cycle's
    smallest form.

For the owner as well: the dictionaries' data is share-alike (CC BY-SA 3.0), and the Ukrainian package's metadata also
names GPLv3. The owner's decision on N2 is asked on this report's PR and written here before it merges (plan,
decision 1); L3.4 waits for it. Developer 2 reviews the examples of 03 §3.2.
