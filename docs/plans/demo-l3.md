# Demo L3: multilingual entities — implementation plan

## Context

The demo kick-off ([report](../reports/demo-kickoff.md)) made epochs live on the stack with models. The roadmap to
the end-to-end demonstration gives Developer 1 one more milestone before the rehearsal: L3, multilingual entities,
with the probes moved out of L0. Developer 2 works L4 and L2 meanwhile ([plan](demo-l4-l2.md)); the two halves share
no endpoint.

The demonstration runs on a mixed corpus in Ukrainian, Russian and English, and the system has been checked on
English texts only:

- the extractor's model (`knowledgator/gliner-bi-base-v2.0`) has an English label encoder, and no test gives it
  Cyrillic (03 §12, E-6);
- an entity is the exact string `canon` gives (`libs/ig_common/src/ig_common/forms.py`), so each case form of a name
  is an entity of its own: names repeat on the panels, the links between topics through entities weaken, and the
  bridge search does not recognise a form in a question;
- the passports have no Russian stop words;
- the chunk's size (characters), the extractor's window (words) and the embedder's bound (tokens) are three numbers
  in three units that nothing compares (matrix, G-11).

Issues: epic #232, milestone «L3 Demo multilingual entities».

## Design decisions fixed before coding

1. **Probes first, each its own PR.** L3.1a (the extractor's model and its window), L3.1b (how the mixed corpus
   groups, and the chunk size) and L3.2 (normalisation) record their rules before their first run and change no
   product code. The owner's merge of a probe's PR approves its decision; the code that rests on it merges after.
2. **One multilingual extractor for the whole corpus,** chosen by its profile. No routing by language, and the
   chunk's `lang` stays empty. The model's files sit in the local `models/` folder and the manifest; building the
   images and starting the containers download nothing. A stack runs one extractor (`IG_ENTITY_MODEL`), so two
   extractor models never share the card. The `parity` profile and its model stay for the parity run.
3. **Normalisation split between the shared word forms and the resolver.** `canon` does not know a mention's label
   and does not lemmatise: it gains only deterministic rules (one Unicode form, one apostrophe, quotes). `words`
   lemmatises Cyrillic words, so `word_grams` recognises case forms in a chunk's text and in a question. The
   resolver picks the key by the mention's label: dates and products without lemmatisation, the other labels with
   it. The signatures of `canon`, `words` and `word_grams` and the calls in navigation and description do not
   change; for text without Cyrillic the keys stay byte for byte. The `exact` profile keeps its id while Cyrillic
   keys change: no corpus in Cyrillic exists yet, and PL-27 is amended to say so.
4. **The extractor profile ships whole.** The new profile carries `max_chunk_chars`, the longest chunk in characters
   its model reads whole, from L3.1a; the binding check (L3.6) only reads it, so the profile's id changes once.
5. **A corpus that groups by language, or mixed by L3.1b's registered rule, narrows the demonstration's sentence:**
   shared topics across languages are not promised. No task is added for it, and this milestone adds no transform of the vectors.
6. **The probe texts are public** and may go to cloud models. The texts, their titles and the manual annotation stay
   outside the repository; reports carry aggregates only.
7. **The summary context in characters (L3.5b) slips first.** The gate does not wait for it.

## Probes

**L3.1a. The extractor's model and window** (#233). Forty public texts, four topics of ten in three languages, each
labelled by topic (a letter) and language, fetched at run time from the loader's article source in three language
editions. A manual annotation of a chunk sample by the profile's seven labels. The candidate 03 §3.1 names,
`urchade/gliner_multi-v2.1`, against the current model, by precision and recall per language and label; whether the
English labels serve Cyrillic text; the candidate's files, revision, licence, memory and speed under the pinned
library, offline. The window: the model's `max_len`, the tokens of a Cyrillic chunk of 1,024 characters, a direct
test that an entity at the tail of the longest chunk is found, and `max_chunk_chars`. Rules and results:
[report](../reports/demo-l3-probes.md), section «Model». Specifications: 03 §3.1 and §12, the matrix; 11 §5.4 and §8 follow with L3.3, which measures the model in the stack.
This plan, `AGENTS.md` pointing at it, and 12 §2 naming the milestone come with this PR.

**L3.1b. Grouping and chunk size** (#242). The forty texts to a map on the stack with models under the default
embedder and under `qwen3` as control: topic purity by topic and by language, the share of a chunk's nearest
neighbours with the same topic in another language; no embedding fails; the local embedder's tokens per chunk. If
L3.1a found that 1,024 characters do not fit, a smaller chunking profile within `max_chunk_chars` runs under the
current growth profiles, and the report says whether the topics hold and how many chunks the demonstration corpus
gets. Specifications: 02 §3.1 and §12. Section «Grouping and chunk size».

**L3.2. Normalisation** (#234). The mentions of the chosen model on the forty texts: entities before and after,
false merges and unmerged forms on a manual sample of pairs, with the date and product exception and without it; the
resolver's time per batch; the lemmatiser's install from `uv.lock`, offline, on a read-only file system, its
licences and the three images' sizes; the rule that sends a Cyrillic word to the Ukrainian or the Russian
dictionary; how keys, forms and text grams stay consistent; the entity's display form; passport terms on lemmas. The
table of examples (input and output of `canon`, `words` and the resolver's key per label) is the agreement with
Developer 2, who reviews the PR. Specifications: 03 §3.2, §7.3, §10–§12, 06, 07. Section «Normalisation».

## Extractor

**L3.3** (#235). The new extractor profile with L3.1a's model, revision, library, the seven labels, threshold,
window and `max_chunk_chars`; the model's files in `deploy/compose/models.json` and the README's download commands;
`load` for a model without a separate label encoder; `models.yaml` and `cpu.yaml` bind the profile by default and
start the extractor with it. `parity` does not change; the parity workflow and `tools/parity/fresh.py` keep it.

## Normalisation

**L3.4** (#236). `canon`'s rules, `words`' lemmatisation (one function of `forms.py` that `words` and the resolver
share; no label logic in the module), the resolver's key by label, the lemmatiser's dependency in `ig-common` and
`uv.lock`, the display form L3.2 chose; L3.2's examples as tests. Text without Cyrillic gives the same keys,
forms and grams; the reference's pinned numbers and the parity workflow do not move.

## Descriptions

**L3.5a** (#237). A Russian stop-word list in the passport profile and in `no_language` (a new profile id); each list
holds its words and their case forms, reviewed by their uses in the forty texts, and a chunk's word is compared by its
form before its lemma (L3.2: passing a list through `words` misses case forms whose first parse is another word;
PL-116: a list of lemmas filters content words that share a function word's lemma).

**L3.5b** (#247). `tokens` and `cut` in `description/generate.py` count characters, with the characters per token
measured on passages of three languages from the gateway's `prompt_tokens`. Slips first.

## Chunk budget

**L3.6** (#238). The binding of profiles to a corpus refuses a chunking profile longer than the bound extractor
profile's `max_chunk_chars`, naming both profiles and both numbers; an extractor profile without the field is not
checked. If L3.1b chose a new chunk size, its chunking profile and the model stack's default come in the same PR.

## Gate

**L3.7** (#239). The forty texts once to a map on a fresh stack with models and the default profiles; the numbers
beside the probes'; `docs/reports/demo-l3.md`, 12 §2, the README; the milestone's review; a stop for the owner.

## Left out of L3 on purpose

- The corpus script and the build of the demonstration corpus (L6); the extractor behind the gateway (L5).
- Re-extraction of an existing corpus: a new extractor profile is a new corpus.
- New entity labels (E-5) and the labels' descriptions; merging entities across languages; stemming in full-text
  search; the language of summaries on a mixed corpus (the owner's question).
- A transform of the vectors and a new fit of a growth profile (`docs/plans/gemini-topology-experiments.md`).
- A token bound of the embedders in the binding check; the adaptive chunker of 02 §3.1.

## Working rules for every PR

- One issue, one branch `l3/<id>-<slug>` from `develop`, one PR into `develop`; dependent branches build on each
  other and are rebased after each merge. The owner merges.
- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only
  change. A deviation from a chapter is fixed in that chapter and recorded in the matrix (the next free `PL-nn` at
  the PR's time).
- A probe records its rules, with their date, before its first run; its tool and raw outputs stay outside the
  repository.
- Every PR gets an independent review before it is opened; its findings applied or declined in the body.

## Verification

- L3.1a, L3.1b and L3.2 merged: the model, the chunk size and normalisation approved; the probes' report holds their
  numbers.
- On the stack with models the forty texts reach a map with no failed document and no truncated chunk.
- Case forms of one name are one entity, and the bridge search recognises them in a question.
- The gate's numbers stand within these margins of the probes': strict F1 per language at most 0.05 lower; the
  entity count after normalisation within 10 %; topic purity at most 0.05 lower under the same embedder.
- Building the images and starting the stack download nothing; the parity workflow on the English reference is
  green.

## Risks

- The mixed corpus groups partly by language under the default embedder (L3.1b: mixed); the demonstration's
  sentence is narrowed, and topics shared across languages are not promised.
- The candidate model is ahead of the current one on three languages but below L3.1a's registered margin on
  Ukrainian; the owner adopted it as an exception (2026-12-16). Another candidate needs the owner's approval.
- A smaller chunk needs the growth profiles rechecked and grows the corpus: by 7 % at 960 characters on the probe's texts (L3.1a), where the roadmap to the demonstration (outside this repository, section H, point 4) guessed about half. L3.1b: at 960 the topics hold within 0.05 under the default.
- Lemmatising every Cyrillic word of every chunk costs resolution time per batch (L3.2: 1 to 3 s).
- A dictionary lemmatiser may merge distinct names or split one; the display form may read as a lemma. L3.2: on
  Russian 3 of 30 sampled joins were false merges, above the registered 5 %; the owner adopted it under a bar of 15 %.
