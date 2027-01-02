# 03. Entity Extraction and Resolution Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `entity` |
| **Deployables** | `entity-extractor` (GPU worker; CPU for development and small corpora), `entity-resolver` (one per corpus at a time) |
| **Schema** | `entity`; read contracts in `entity_api` |
| **Decision record** | [ADR 0004](../adr/0004-entity-service-boundary.md) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** The structural layer is what connects passages that share a specific thing. This service decides
what those things are: which spans are mentions, which mentions are the same entity, and which chunks contain a known
form that the extractor missed.

**Responsible for**

- Extracting mentions from chunk texts with a span-extraction model, once per distinct text and extractor profile.
- Normalising surface forms and resolving them to entities; maintaining the entity registry, its surface forms and its
  redirects.
- Projecting the dictionary of known forms onto chunk texts (the name layer's links).
- Publishing an ordered feed of **link changes** for the graph service.
- Publishing the form dictionary for query-side name lookup.

**Not responsible for**

- Counting how many chunks hold an entity, classifying it as singleton, bridging or hub, or relating entities to each
  other. Those are graph structure ([04](04-graph-ssd.md)).
- Serving the chunk–entity incidence. The graph service is its system of record for readers; this service keeps only
  the links it has emitted and not withdrawn (`links`), so that it can withdraw them, and can regenerate the feed
  from its mention store.
- Relationship (triple) extraction. The system has no typed relations between entities [Existing: K1, K3].
- Calling the LLM gateway.

---

## 2. Context and architectural position

```mermaid
flowchart LR
    ING[("ingestion_api<br/>chunks, batch_chunks,<br/>lexical_search")] --> X["entity-extractor<br/>(GPU)"]
    X --> M[("entity.mentions")]
    M --> R["entity-resolver"]
    ING --> R
    R --> REG[("entity.entities,<br/>forms, redirects")]
    R --> LC[("entity.link_changes")]
    LC -.->|"entity_api.link_changes_v1"| GR["graph"]
    REG -.->|"entity_api.entities_v1, forms_v1"| NAV["navigation, description"]
```

The two roles share one schema and one contract and differ in everything operational:

| | `entity-extractor` | `entity-resolver` |
|---|---|---|
| State | none (pure function of text and profile) | the registry of a corpus |
| Bound by | GPU | CPU and database I/O |
| Parallelism | across batches and across GPUs | one job at a time per corpus, in `batch_seq` order |
| Model | the extraction model, in-process | none |

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| ENT-1 | For a sealed batch, extract mentions for every distinct `text_hash` among its added chunks that has no mention row under the active `extractor` profile. | Existing (`mentions.py`, `refresh`: "the ids missing from the cache are extracted") |
| ENT-2 | The extractor's input is the chunk text only, never the document title. | Existing (K6) |
| ENT-3 | A mention row holds, per distinct canonical form in the text, the best-scored span: surface text, label, score, and its character offsets. | Existing (`extract` keeps the best-scored surface form per canonical form) / Proposed (offsets) |
| ENT-4 | Route each text to the model its language requires, as the profile defines. | Intended (proposal §3) |
| ENT-5 | Resolve every mention to an entity under the active `resolution` profile; create the entity on first sight. | Existing (exact match) / Intended (aliases) |
| ENT-6 | Maintain, per entity, the set of surface forms in the shared word normal form, for projection and for query-side lookup. | Existing (`mentions.py`, `words`; `graph.py`, `by_words`) |
| ENT-7 | Project the form dictionary onto chunk texts incrementally: new chunks against the whole dictionary, new forms against earlier chunks. | Intended (proposal §3, "two-sided delta projection") |
| ENT-8 | Append a link change for every added or removed link, with a gapless per-corpus `change_seq`. | Proposed |
| ENT-9 | Emit `remove` changes for the links of retired chunks. | Proposed |
| ENT-10 | Merge entities found to be the same; record a redirect; emit the link changes the merge implies. | Intended (proposal §3, `entity_aliases`) |
| ENT-11 | Regenerate the complete link-change feed of a corpus from stored mentions on request, without running the model. | Proposed (mirrors "a replay extracts nothing new") |
| ENT-12 | Record item-level extraction failures without failing the batch, up to the profile's failure ratio. | Proposed |

### 3.1 Extractor profile

Identity parameters (they define the output, and therefore the `profile_id`):

| Parameter | Prototype value |
|---|---|
| `models` | one model for all texts: `knowledgator/gliner-bi-base-v2.0`; the multilingual `urchade/gliner_multi-v2.1` was used for the Ukrainian evaluation. [Proposed, PL-28] Each model is pinned to a revision of its files, and the extractor library to a version (0.2.29, the one that wrote the prototype's caches). [Proposed, PL-111] Measured on the demonstration's three languages against an agent's annotation ([probes report](../../reports/demo-l3-probes.md)): `urchade/gliner_multi-v2.1` is ahead of the current model by strict F1 on each, on Ukrainian by less than the registered margin, and behind it on Cyrillic by form alone; the owner adopted it as an exception (2026-12-16). [Proposed, PL-117] It is the extractor profile `multilingual`, the model stack's default: `urchade/gliner_multi-v2.1` (Apache-2.0) at its revision, and `microsoft/mdeberta-v3-base` (MIT), the encoder its library reads beside it, pinned as `encoder`, as the current model's label encoder is pinned as `labels_encoder`; `parity` stays for the parity run and for the corpora bound to it |
| `routing` | language → model |
| `labels` | `parity`: the seven labels of the recorded mentions' header (person, organization, location, event, creative work, product, date). [Proposed, PL-127] `multilingual`: the same without `date`. Dates link unrelated topics most. Leaving the label out of the request moved 4.5 % of the other spans on 300 sampled chunks (PL-126, [report](../../reports/scale-rehearsal-experiments.md)), and the owner accepted that shift (2026-12-18). On a public labelled set, strict F1 on person, organisation and location at the profile's threshold falls by at most 0.009 per language, against a bound of 0.02 ([plan](../../plans/scale-mechanisms.md)). A corpus created from now on binds the new profile; an existing one keeps its own |
| `threshold` | 0.5. [Proposed, PL-125] Calibrated with the entity weight on a 36-topic set in three languages, every threshold from 0.3 to 0.9 read from the links' stored scores ([plan](../../plans/joint-calibration-experiments.md)); run: no threshold with any weight passed, so 0.5 stays ([report](../../reports/joint-calibration-experiments.md)) |
| `max_tokens` | the model's window; longer texts are truncated and counted. [Proposed, PL-111] The window is the model's `max_len` in words by the library's word splitter (2,048 for the current model, 384 for `multilingual`), punctuation counted as words; the candidate's encoder has no hard token bound (relative positions, trained on 512). On the probe's forty texts every Cyrillic chunk of at most 960 characters stays within 0.9 of the candidate's window (`max_chunk_chars`), and one of 1,024 does not; denser text can still pass it, and truncated texts are still counted |
| `max_chunk_chars` | — (new). [Proposed, PL-117] The longest chunk in characters the model reads whole on the probe's texts, 960 under `multilingual` (above); `parity` has none. [Proposed, PL-118] The binding of profiles to a corpus refuses a chunking profile whose `chunk_size` is larger, naming both profiles and both numbers ([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)); the model stack binds the chunking profile `multilingual`, 960 / 128, with this extractor |
| `mask_quotes` | — (new). [Proposed, PL-201] Under `multilingual` the model reads a text that has a Cyrillic letter with a space for each quotation mark « » „ “ ” ", since it takes a mark for a word and then misses the name inside: of 830 invented organizations in « » it finds 0.42 with the marks and 0.80 with spaces ([report](../../reports/quoted-names.md)). A mark is one character, so every offset stays, and a span's surface is the text's own, with the marks right beside it that make pairs with those inside. A text without a Cyrillic letter is read as it is: on labelled English news spaces gave more wrong spans and no more right ones. `parity` has no such key: its spans are the prototype's |
| `failure_ratio` | — (new); applies to a batch of at least 20 texts; below that the job fails only when every text failed (section 7.2) |

[Proposed, PL-134] **A corpus's own entity types.** A new corpus may take its own labels from a file
`{threshold, entities: [{label, description}]}`: 1 to 25 entities (the types the multilingual model was trained on in
one request), `description` and `threshold` optional. The coordinator registers the deployment's default extractor
profile under them as `extractor:custom@…`: `labels` in the file's order, `descriptions` by label, and `threshold` when
given; the models, routing, library and window stay, so the worker that serves the default serves it. A label with a
description is given to the model as that text, in place of the label, and its mentions keep the label; the library
takes no examples. On 30 chunks of ten article texts, short labels alone found 253 mentions and the same labels with
descriptions 222, with `organization` down from 5 to 1 and `place` from 4 to 0 (counts, not checked against an
annotation), so a description is for a label that is ambiguous alone.
The model reads the descriptions, and the labels without one, before every chunk, so they hold at most 500 characters
together. Measured on `urchade/gliner_multi-v2.1` as live tensors, in single precision on a processor, over 16 Cyrillic
chunks of 960 characters: 60 characters of labels give inputs of 325 tokens and a peak of 0.71 GiB beside the weights,
500 give 461 and 1.17, 1,000 give 576 and 1.68, 2,000 give 811 and 3.05. The profile's own labels peaked at 3.0 GiB of
the share of 3.5 on the card ([11 §8](../infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks)), so the
0.46 GiB that 500 characters add still fit it; no run on a card has checked this. The resolver's rules by label (section
3.2) know `date` and `product` alone: a Cyrillic mention of any other label, such as a brand's, is keyed by its lemmas.

Execution parameters (deployment configuration, not part of the profile): batch size (prototype: 16), numeric
precision, inference runtime. [Existing] The prototype keys its cache on model, labels and threshold only
(`mentions.py`, `MENTION_KEYS`). A change of runtime or precision must be shown to leave the extracted forms within an
agreed tolerance before it is rolled out (section 10).

[Proposed, PL-28] The built-in model `stub` marks every run of capitalised words as a span, with one label and a fixed
score. It needs no model files and no GPU; the `dev` and `ci` profile sets use it, so that no test needs a model.

### 3.2 Resolution profiles

| Profile type | Canonical key | Merging | Source |
|---|---|---|---|
| `exact` (parity) | `canon(surface)`: lower case, surrounding punctuation and quotes stripped, whitespace collapsed, a leading article dropped | none: "USA" and "United States" are two entities | [Existing] `mentions.py`, `canon` |
| `normalised` | `exact` plus: corporate suffixes removed; lemmatisation of noun phrases for inflected languages; deterministic keys for registry identifiers (URLs, domains, tickers, registration numbers with a checksum) | none beyond the key | [Intended] proposal §3 |
| `blocked` | as `normalised` | background merging inside blocks (first normalised word, character 3-gram MinHash, lexical neighbours of the name), block size capped; a pair merges only if both surface similarity and overlap of co-occurring entities agree | [Intended] proposal §3 |

The proposal also names vector neighbours and vector similarity of names for `blocked`. They need name vectors and an
embedding call, which this service does not have ([01 §5](../01-target-architecture.md#5-service-dependency-map));
adding them adds `llm-gateway` to the resolver's dependencies and is decided when `blocked` is built (Stage 5).

Projection parameters, in every profile: `max_form_words` (prototype: 6), minimum form length (prototype: more than two
characters), exclusion of numeric forms (prototype: `NUMBER` pattern), the retro-projection mode (`scan` or
`lexical`; `lexical` from Stage 5, PL-29), and `retro_max`, the most earlier chunks one new form is projected onto
(unset in the parity profile).

[Proposed, PL-27] Until Stage 5 every resolution profile keys entities as `exact` does and merges nothing; `normalised`
and `blocked`, `merge` changes, `entity.consolidate`, `redirects` and `cooccurrence` arrive with the first profile that
merges.

[Proposed, PL-113, amending PL-27] The demonstration's Cyrillic rules, measured by L3.2
([report](../../reports/demo-l3-probes.md), «Normalisation»), were adopted by the owner on that report's PR, under a
false-merge bar of 15 % that the owner set in place of the registered 5 % (Russian: 3 of 30 sampled joins). Under them,
`exact` normalises a key with a Cyrillic letter without a new profile type:

- `canon` takes, in each whitespace-separated token with a Cyrillic letter, one Unicode form (NFC) and one apostrophe
  for its variants (’ ʼ ‘ ′ \`) before it strips the surrounding punctuation, so that a decomposed letter keeps its
  mark; in a key with a Cyrillic letter each quote « » „ “ ” " is then a space, so that a quote between two words
  keeps them apart ([Proposed, PL-115]).
- The key of a label other than `date` and `product` has every Cyrillic word replaced by its lemma. The lemma is the
  normal form of the word's first parse, followed until a form repeats: it is the chain's fixed point or, when the
  chain cycles, the cycle's smallest form. The dictionary is `pymorphy3`'s Ukrainian one when the word holds і, ї, є
  or ґ, the Russian one when it holds ы, э, ъ or ё, else the one that alone knows the word, else the Ukrainian. A word
  of one letter is left as it is.
- `words` applies the same rules to each such token before it splits the text into words, then lemmatises every
  Cyrillic word, whatever the label. So an entity's form, `words(key)`, meets a chunk's grams, a question and a
  passport's terms in any case and with any apostrophe.
- An entity with a Cyrillic key has as its canonical form the surface of the span its first mention link carries
  (section 7.3), since a key of lemmas can lose a name's agreement.

A key without a Cyrillic letter, its form and its canonical form are unchanged byte for byte; a Cyrillic letter is one
of the block's letters, not its signs and marks. The profile keeps its id, since no corpus in Cyrillic existed before.
[Proposed, PL-115] The rules live in `ig_common.forms` (`tokens`, `lemma`, `lemmas`), which `words` and the resolver
share and which knows no label; the key by label is the resolver's `key`. The lemmatiser and its dictionaries are the
packages `pymorphy3` (MIT), `pymorphy3-dicts-uk` and `pymorphy3-dicts-ru` (data under CC BY-SA 3.0; the Ukrainian
package's metadata also names GPLv3), pinned in the lock and installed with an image; loading a dictionary reads its
files and writes nothing. Keys rest on their versions, so another version is a new resolution profile, as a new runtime
is a new extractor profile (section 3.1). A `reresolve` replay keys mentions anew but creates no entity, so on a corpus
keyed before these rules it fails with `conflict`; none exists. A corpus built before these rules that does hold
Cyrillic text is loaded again into a new corpus (`rebuild_corpus` comes with Stage 5): a new batch would key its
names anew beside its earlier keys. The examples use common words and invented names. They
are the agreement between the resolver and its readers: bridge search ([07 §7.3](07-navigation-ssd.md#73-search)) and
passport terms ([06 §3.1](06-description-reconciliation-ssd.md#31-passport-profile)); the resolver's tests read the
table.

| Surface (label) | `canon` | Key | Form, `words(key)` | `words` of the surface |
|---|---|---|---|---|
| Остапа Вербицького (person) | остапа вербицького | остап вербицький | остап вербицький | остап вербицький |
| Остапом Вербицким (person) | остапом вербицким | остап вербицкий | остап вербицкий | остап вербицкий |
| Зеленому Яру (location) | зеленому яру | зелений яр | зелений яр | зелений яр |
| «Північної мануфактури» (organization) | північної мануфактури | північний мануфактура | північний мануфактура | північний мануфактура |
| Северной мануфактурой (organization) | северной мануфактурой | северный мануфактура | северный мануфактура | северный мануфактура |
| Об’єднання майстрів (organization) | об'єднання майстрів | об'єднання майстрів | об'єднання майстрів | об'єднання майстрів |
| Об‘єднання майстрів (organization) | об'єднання майстрів | об'єднання майстрів | об'єднання майстрів | об'єднання майстрів |
| Осіннього ярмарку (event) | осіннього ярмарку | осінній ярмарок | осінній ярмарок | осінній ярмарок |
| березні 1990 року (date) | березні 1990 року | березні 1990 року | березна 1990 рок | березна 1990 рок |
| березня 1990 року (date) | березня 1990 року | березня 1990 року | березень 1990 рок | березень 1990 рок |
| смартфона «Ліра 5» (product) | смартфона ліра 5 | смартфона ліра 5 | смартфон лір 5 | смартфон лір 5 |
| Зошита «Світанок» (creative work) | зошита світанок | зошит світанок | зошит світанок | зошит світанок |
| компанії D’Arvelle (organization) | компанії d’arvelle | компанія d’arvelle | компанія d’arvelle | компанія d’arvelle |
| the Example Society's (organization) | example society's | example society's | example society | the example society |

The table shows the limits as well: one name in two languages stays two entities, and a date keeps one key per case.
The dictionary can give a word of a date or a product another word's lemma, so only forms that share a lemma meet.

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | Extraction scales with the number of GPU workers; each claims whole batches. Resolution is serial per corpus and must process a batch in time bounded by the batch and the number of *new* forms, not by the corpus. |
| Reliability | Mention rows are written with keyed inserts, so concurrent or repeated extraction of the same text is harmless. A resolver batch commits atomically with its marker. |
| Performance | No target is set here. The proposal's Phase 2 gates are quoted in the [roadmap](../12-implementation-roadmap.md): extractor throughput of 150–300 chunks per second on one GPU, and delta projection under 2 seconds for a 5,000-chunk batch. To measure: chunks per second per GPU by language and length; resolver time per batch against corpus size. |
| Security | Model weights are loaded from a local, verified cache; workers have no outbound network access after the model is present. Mention text is not logged. |
| Observability | Metrics: texts extracted and served from the store; extraction throughput; truncated texts; item failures; entities created and merged; links added and removed; resolver duration; `change_seq` high-water mark and the graph's lag behind it. |
| Maintainability | Normalisation and merge rules are pure functions with table-driven tests; the model runtime is behind one function (`extract(texts, profile) → spans`). |

---

## 5. Data model and persistence

| Table | Key | Main columns |
|---|---|---|
| `mentions` | (`text_hash`, `extractor_profile`) | `spans` (jsonb array of `{surface, label, score, start, end}`), `lang`, `truncated`, `extracted_at` |
| `extraction_failures` | (`text_hash`, `extractor_profile`) | `error` (jsonb), `attempts`, `last_attempt_at` |
| `entities` | `entity_id`; unique (`corpus_id`, `canonical_key`) | `canonical_form`, `label`, `status`, `redirect_to`, `resolution_profile` (the profile that last resolved it), `created_change_seq` |
| `forms` | (`corpus_id`, `form_words`, `entity_id`) | `origin` (`canonical`, `alias`), `projectable` (boolean), `resolution_profile` |
| `redirects` | (`from_entity_id`) | `to_entity_id`, `reason`, `change_seq`, `evidence` (jsonb) |
| `link_changes` | (`corpus_id`, `change_seq`) | `batch_seq`, `op` (`add`, `remove`, `merge`), `chunk_id`, `entity_id`, `link_type` (`mention`, `name`), `label`, `score`, `resolution_profile`; for `merge`: `from_entity_id`, `to_entity_id` |
| `links` | (`corpus_id`, `chunk_id`, `entity_id`, `link_type`) | the links emitted and not withdrawn; written in the transaction that appends their changes; partitioned by corpus |
| `applied` | the job's `idempotency_key` | `corpus_id`, `stage`, `batch_seq` (null for a corpus-scoped job: a `reresolve` or a consolidation), `campaign_id`, `through_change_seq`, `applied_at` |
| `cooccurrence` | (`corpus_id`, `entity_lo`, `entity_hi`) | `texts` (count); used only by the `blocked` profile (Stage 5 or later, as `redirects`) |

Notes:

- `mentions` is not scoped by corpus: the same text in two corpora is extracted once. It is the service's most
  expensive artefact (GPU time) and is included in backups.
- A mention's span offsets refer to the chunk text; any chunk with that `text_hash` has the same text. Mentions
  imported from the prototype's cache have null offsets (PL-26): the cache stores, per text, rows
  `[surface, label, score]` under the first 16 hexadecimal digits of the SHA-1 of the text, after a header with the
  model, labels, threshold and library version. The import maps the keys through the source's own texts (the
  journal's chunk texts), so it needs no corpus and runs before the corpus's first seal. It stores the rows under the
  parity extractor profile and refuses a source made with another model, labels, threshold or library version than
  that profile's, and a text without a row. A corpus that takes imported mentions binds that parity extractor, not
  `stub`: its `entity.extract` jobs then find every text extracted, and complete on a worker that holds the `stub`
  model only (section 7.2); `stub` is bound by the corpora that import none. The text-free fixture of the reference
  corpus holds, per chunk, form ordinals with label and score, imported under the chunk's placeholder text with
  placeholder surfaces.
- `forms.form_words` is the word normal form shared by forms, texts and questions: lower-case words, possessives and the
  punctuation between words dropped ([Existing] `mentions.py`, `words`). An entity has one name form, `words(canonical
  form)` (`words(key)` for a Cyrillic key under PL-113, section 3.2). Under the `exact` profile several entities may
  share one `form_words` (the prototype's `by_words` maps a form to several anchor columns): a name match then links the
  chunk to every entity that has the form (PL-25). Under the other profiles a form belongs to one entity.
- A form stays projectable after the last chunk that mentioned it retires: the registry outlives chunks (PL-25).
- A chunk has at most one link per entity and link type (the key of `links`): two spans of one chunk that resolve to
  one entity give one `mention` link, with the higher score (PL-23).
- `link_changes` is a feed, not a store of record. It may be truncated below the graph's applied offset once the
  retention window has passed; a `reresolve` campaign recomputes the links from stored mentions and appends only
  the net change.

**Identifier relationships.** `text_hash` (from `ingestion`) → `mentions`; a mention's surface → `canonical_key` →
`entity_id`; `entity_id` is the node identity the graph uses for both the structural and the name layer
([10 §2.1](../infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)).

**Provenance.** A link change of type `mention` is backed by a span in `mentions`; a link change of type `name` is
backed by a `forms` row and can be verified on the chunk text; a merge is backed by `redirects.evidence`.

---

## 6. Interfaces and contracts

The service has no HTTP API.

| Direction | Name | Contract |
|---|---|---|
| consumes job | `entity.extract` | scope: batch; input `{batch_id, batch_seq}`; result `{texts_extracted, texts_cached, items_failed}` |
| consumes job | `entity.resolve` | scope: batch; ordered; input `{batch_id, batch_seq}`; result `{through_change_seq, entities_created, entities_merged, links_added, links_removed}`. The one job of a `reresolve` campaign: scope corpus, input `{cause: reresolve}`, on a key of its campaign; result with `cause = reresolve` and no batch (PL-21) |
| consumes job | `entity.consolidate` | scope: corpus; shares the ordering key of `entity.resolve`; result as `entity.resolve` with `cause = consolidation` (Stage 5, PL-27) |
| emits | `entity.batch.extracted.v1` | |
| emits | `entity.batch.resolved.v1` | carries `through_change_seq`, the high-water mark the graph must reach |
| reads | `ingestion_api.batch_chunks_v1`, `chunks_v1`, `lexical_search_v1` | |
| publishes | `entity_api.entities_v1` | `entity_id`, `corpus_id`, `canonical_form`, `label`, `status`, `redirect_to`, `resolution_profile` |
| publishes | `entity_api.forms_v1` | `form_words`, `entity_id`, `corpus_id`, `resolution_profile` (projectable forms only) |
| publishes | `entity_api.link_changes_v1` | `change_seq`, `corpus_id`, `batch_seq`, `op`, `chunk_id`, `entity_id`, `link_type`, `label`, `score`, `resolution_profile`, `from_entity_id`, `to_entity_id` |

**Link change semantics**

| `op` | Meaning for the consumer |
|---|---|
| `add` | the chunk has a link of `link_type` to the entity |
| `remove` | the link no longer exists (the chunk was retired, or re-resolution withdrew it) |
| `merge` | every link to `from_entity_id` is now a link to `to_entity_id`; a chunk linked to both keeps one link |

Changes are totally ordered per corpus by `change_seq`. The same (`chunk_id`, `entity_id`, `link_type`) is never added
twice without a `remove` between.

Errors: job errors use [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model);
`profile_mismatch` when stored mentions of a batch belong to another extractor profile than the one the resolver was
asked to use: [Proposed, PL-25] a text of the batch has neither a mention row nor a failure row under the corpus's
extractor profile; and, until Stage 5, when the resolution profile keys otherwise than `exact` or projects otherwise
than by `scan` (PL-27, PL-29). A text whose extraction failed resolves without spans.

Versioning: [10 §10](../infrastructure/10-contracts-and-data-models.md#10-versioning-and-compatibility).

---

## 7. Processing logic and state transitions

### 7.1 Stages of a batch

```mermaid
stateDiagram-v2
    [*] --> sealed: ingestion.batch.sealed
    sealed --> extracted: entity.extract succeeded
    extracted --> resolved: entity.resolve succeeded (ordered)
    resolved --> [*]: graph.build_structural consumes link changes
```

### 7.2 Extraction (`entity.extract`)

1. Select the distinct `text_hash` values of the batch's added chunks that have no row in `mentions` for the profile
   and no row in `extraction_failures`. [Proposed, PL-28] A failure is final: a failed text counts as failed in every
   later batch and is not tried again, and `attempts` stays 1. So a text's rows do not change once a batch that holds
   it is extracted, and its resolution does not depend on when the resolver runs (section 7.3).
2. Group by model according to the profile's routing; order by length; run the model in batches. [Proposed, PL-28]
   Until a profile names a second model, `models.default` reads every text and `routing` is empty. [Proposed, PL-201]
   Under `mask_quotes` it reads a Cyrillic text with spaces for its quotation marks, and each span is then taken from
   the text itself (section 3.1).
3. For each text keep, per canonical form, the best-scored span.
4. Insert mention rows with `ON CONFLICT DO NOTHING`, in portions, with a heartbeat between portions. A text with more
   words than `max_tokens`, as the extractor library splits words and as the model reads the text, is marked `truncated`.
5. A text that makes the model fail is recorded in `extraction_failures` with the error `{code: content_rejected,
   message}`, whose message is the error's class and never the text; a portion that fails is tried again text by text,
   and the job continues. If failed texts exceed `failure_ratio` of a batch of at least 20 distinct texts (those
   extracted before included), or, in a smaller batch, if every text failed, the job fails with `content_rejected`
   (PL-28). A text without spans gets a mention row with no spans, not a failure row. A fault of the device (its
   memory exhausted, the accelerator lost) is no text's failure: the job fails as a retryable `internal_error` and
   records no failure row.

Precondition: the batch is sealed. Postcondition: every text of the batch has a mention row (possibly with no spans)
or a failure row. Idempotent by key; a repeated job extracts only what is missing.

A worker holds the one model that its configuration names, loaded at start-up, and needs a profile's model only when
it has a text to extract (PL-28). Its model serves a profile whose models, routing and extractor library equal those
of the profile it was loaded for; labels and threshold are read per job. A batch whose texts all have mention rows
completes on a worker whose model does not serve the profile, and a batch with a missing text fails there with
`profile_mismatch`. A corpus whose mentions were imported therefore runs on a worker with the `stub` model only.
Model files are read from a local cache, offline; a worker never downloads them. [Proposed, PL-120] Or the profile's
model is served by a remote GLiNER server, which the worker asks text by text (section 9): a server out of reach,
or one that refuses the key or the rate, gives the job back unspent and holds the worker's claims until it answers,
while any other refusal is the text's failure.

### 7.3 Resolution

Job `entity.resolve`. One transaction per batch, ending with the `applied` marker. The resolver reads the corpus as
of its batch: a chunk that a later seal retired is still current for it, so a resolver that lags behind later seals
appends the same feed (PL-25).

0. **Order.** If the job's `idempotency_key` has an `applied` row, complete with its stored `through_change_seq`.
   Otherwise the preceding batch must have an `applied` row (the first batch excepted), or the job fails with
   `conflict` (retryable). The claim rule of
   [09 §3.1](../infrastructure/09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service) makes this
   rare; the check makes it safe.
1. **Mentions to entities.** For each added chunk, read the spans of its text; compute the canonical key of each surface
   under the profile (under `exact`, with section 3.2's Cyrillic rules, PL-113); look up or create the entity; register
   its name form, `words(canonical form)`, in `forms`. [Proposed, PL-25] Under `exact` the canonical form is the key.
   [Proposed, PL-113] Under section 3.2's Cyrillic rules, an entity with a Cyrillic key takes as its canonical form
   the surface of the span its first mention link carries, and its name form is `words(key)`. A new entity takes the label and the `change_seq`
   (as `created_change_seq`) of its first mention link in the batch.
2. **Mention links.** Append `add` changes of type `mention` for (chunk, entity), one per pair, with the best score of
   the chunk's spans that resolve to the entity and that span's label; of equal scores the earlier span is kept.
3. **Name links for new chunks.** Find the projectable forms among the word-normalised lines of each added chunk. A
   match is a form occurring as a sequence of whole words, of at most `max_form_words` words, within one line; it
   links the chunk to every entity that has the form. Append `add` changes of type `name`. Until Stage 5 the match is
   the prototype's: the intersection of each line's word n-grams with the projectable forms; Stage 5 replaces it by a
   multi-pattern automaton (PL-29).
4. **Name links for new forms.** For every form that became projectable in this batch, find earlier current chunks
   that contain it: candidates from `ingestion_api.lexical_search_v1` (mode `lexical`, from Stage 5) or from a scan of
   the corpus (mode `scan`), each verified by the same word-sequence match. This covers a new entity whose form is
   already known: its earlier chunks are linked to it as well. Append `add` changes of type `name`. A `name` change
   carries no label and no score.
5. **Retirements.** For every retired chunk of the batch, append `remove` changes for its rows in `links`.
6. **Marker.** Insert the `applied` row for the job's `idempotency_key`, with `batch_seq` and `through_change_seq`;
   complete the job.

Every `add` inserts a `links` row and every `remove` deletes one, in the same transaction. The steps write in sets
(array-bound statements or `COPY`), never one statement per row. `change_seq` is gapless per corpus, assigned under
the corpus's lock: [Proposed, PL-25] the transaction-level advisory lock on (`hashtext('entity.links')`,
`hashtext(corpus_id)`), which every writer of a corpus's feed takes before it reads the feed's last `change_seq`.

Equivalence required with the prototype: steps 3 and 4 together must yield exactly the links that `projected_forms`
yields when run over the whole corpus ([Existing] `mentions.py`, `projected_forms`: the intersection of each text's
word n-grams of up to six words with the vocabulary). [Proposed, PL-25] The oracle is the projection of the registry's
projectable forms onto the current chunks. It equals the prototype's result wherever no chunk has retired; after a
retirement the registry keeps the forms of the retired chunk, whereas the prototype's vocabulary, rebuilt from the
current chunks, would drop a form whose only mention retired.

Retro-projection (step 4) stops for a form after `retro_max` earlier chunks, in order of batch and chunk id, a
`resolution` profile parameter, so the resolver's work per batch is bounded by the profile, not by the corpus. The
equivalence above holds for forms under the bound and fully in the parity profile, which sets none. The resolver does
not count degrees or read the graph's profile; over-cap incidence is the graph's concern
([04 §3.2](04-graph-ssd.md#32-structural-profile)).

**Co-occurrence without the graph.** The `blocked` profile needs to know whether two candidate entities appear among
the same other entities. The resolver maintains `cooccurrence` from the mention spans it processes. It does not read
the graph service's tables; this keeps the dependency graph acyclic
([01 §5](../01-target-architecture.md#5-service-dependency-map)).

### 7.4 Consolidation (`entity.consolidate`)

Runs on a timer under the same ordering key as `entity.resolve`, so the two never interleave. It evaluates merge
candidates under the `blocked` profile, writes `redirects`, sets the absorbed entity's status to `merged`, moves its
forms, and appends one `merge` change per merged pair. With the `exact` and `normalised` profiles it has nothing to do.
It arrives in Stage 5 with the first profile that merges (PL-27).

**Re-resolution** (the `reresolve` campaign, [09 §8](../infrastructure/09-orchestration-messaging-ssd.md#8-reprocessing-campaigns);
PL-23). One `entity.resolve` job of scope `corpus` and cause `reresolve` replays the corpus under the new profile in
its own transaction:

1. Create temporary copies of `forms` and `links` from the live tables' definitions, dropped at commit
   (`ON COMMIT DROP`: a temporary table otherwise lives as long as the worker's connection, and the next `reresolve`
   on it would meet the old one).
2. Run steps 1 to 5 of section 7.3 for every resolved batch in `batch_seq` order, from the stored mentions, on the
   corpus as it was at that batch, with the statements of a normal batch pointed at the copies: no feed row, no
   `applied` row and no event per batch.
3. Compare the copy of `links` with the corpus's rows of `links`; append the net `remove` and `add` changes to the
   feed and apply them to `links`; set `forms.projectable` and `forms.resolution_profile` from the copy; stamp the
   entities with the new `resolution_profile`.
4. Write the job's `applied` row, without a batch, and complete with `entity.batch.resolved.v1` of cause `reresolve`.

The copies hold one corpus and the live tables every corpus: every statement of the comparison and of the change is
bound to the corpus. `forms_v1` and `links` change only at the commit, so a reader of the entity layer never sees two
profiles mixed, and a cancel or a crash leaves nothing to clean. The structural layer follows at the closing build,
as it follows every batch: until that build commits, a reader that joins `forms_v1` with `chunk_entities_v1` sees the
new forms beside the old links. No link is removed and added back; with an unchanged profile the net
change is empty. `graph.build_structural` applies the changes as usual, and one epoch of cause `reresolve` publishes
them. The replay is one transaction under one lease and is not resumable; per-batch jobs with kept staging arrive when
a corpus is too large for that, with `reextract` (Stage 5).

The replay reads every resolved batch's chunks, the retired ones included, with their texts and stored mentions, so a
retention of retired chunks ([02 §12](02-ingestion-ssd.md#12-open-questions-and-decisions), I-6) must keep them while
the corpus can be re-resolved. A replay that meets a key the registry lacks, a `mention` link in its net change, or a
registered form it never met has read other mentions than its batches were resolved from: the job fails with
`conflict`, is not retried, and changes nothing.

Entity identity is the canonical key, not the profile. Every resolution profile of Stages 3 and 4 keys entities as
`exact` does, so an entity's key is unchanged and it keeps its id. A `reresolve` to a profile that keys otherwise is
refused until Stage 5, which brings these effects:

| The entity's key under the new profile | Effect |
|---|---|
| unchanged | the entity keeps its id; `resolution_profile` is updated |
| held by another entity | merged into that entity: a redirect and one `merge` change |
| new to the corpus | the entity is re-keyed in place and keeps its id |

A profile whose keys are finer than the current one would need splits, which the change feed does not have: such a
change is a `rebuild_corpus`.

### 7.5 Idempotency, retry, recovery

| Stage | Key | Repeat behaviour |
|---|---|---|
| extract | (`text_hash`, `extractor_profile`) | extracts only missing texts |
| resolve | `applied` row for the job's `idempotency_key` (it carries the profile and the campaign, so a campaign's replay is new work; a `reresolve` row has no batch) | sees the marker; completes with the stored `through_change_seq`, and the counts that its batch's feed rows give (a `reresolve`'s rows have no batch, so its repeat reports none; no operation repeats a job that completed, which it did in the transaction of its writes) |
| consolidate | `applied` row for the job's `idempotency_key` | as resolve |

A resolver that crashes mid-batch rolls back the whole batch: no partial link changes become visible. A `reresolve`
that crashes rolls back the whole replay, and its temporary copies vanish with the transaction.

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| `ingestion` | reads batch contents and chunk texts; calls `lexical_search_v1` | a missing or unsealed batch: the job fails with `not_found` (not retryable); a slow lexical search: the batch takes longer, nothing is lost |
| `graph` | the graph reads `link_changes_v1` from its offset up to `through_change_seq` | the graph is behind: changes accumulate; nothing in this service waits for the graph |
| `coordinator` | jobs and events | [09 §7](../infrastructure/09-orchestration-messaging-ssd.md#7-reliability) |
| `navigation` | reads `forms_v1` to find the names a question mentions | none at run time |

Sequence: the entity branch of [01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | `entity-extractor` | `entity-resolver` |
|---|---|---|
| Runtime | container with GPU access, or CPU for development and small corpora; model weights in a mounted cache | CPU container |
| Replicas | one per GPU | one or more; the ordering key guarantees one active job per corpus |
| Configuration | `IG_ENTITY_DEVICE` (`cuda` or `cpu`), `IG_ENTITY_BATCH_SIZE`, `IG_ENTITY_PRECISION`, `IG_ENTITY_RUNTIME`, `IG_ENTITY_MODEL_CACHE` ([Proposed, PL-96] the last gives way to the model hub's own cache variable, below) | none beyond the database; the retro-projection bound is in the profile, the consolidation schedule in `pipeline.timers` |
| Secrets | database credential (role `entity`); a model hub token only where the cache is filled at start-up | database credential |
| External dependencies | PostgreSQL; the model files ([Proposed, PL-120] or the remote GLiNER server, whose route `IG_ENTITY_EXTRACTOR_URL` is a secret, as is its key, `IG_ENTITY_EXTRACTOR_KEY`, [Proposed, PL-210]) | PostgreSQL |
| Health | `/ready` after the model is loaded and a one-sentence inference succeeds | `/ready` when the database is reachable |

[Proposed, PL-28] Both run as worker threads of one container, `entity`. On the stub stack it holds the `stub` model;
the real model is the package's `model` extra, which the model image installs (PL-96, below), or is served by a remote
server (PL-120). A process that runs the model reads its files from a local cache, offline. Its configuration is
`IG_ENTITY_MODEL` (an extractor profile of the set, by its name or its model's name; `stub` by default),
`IG_ENTITY_DEVICE`, `IG_ENTITY_BATCH_SIZE` (texts a portion, 16) and `IG_ENTITY_POLL_SECONDS`; precision and runtime are
the library's defaults, and the cache is the model hub library's own. The extractor library reads a bi-encoder's label
encoder, or a model's own encoder, at the cache's `main`, without a revision: the start-up checks that `main` is the
revision the profile pins (`labels_encoder`, `encoder`). `/ready` follows the start-up, which runs one sentence through
the model before the workers start.

[Proposed, PL-64; replaced by PL-96] For M-demo's live corpus, extraction was a host run while the stack's entity
process was stopped, in the corpus's own Compose project, so no recorded mention answered for a text the host did
not extract ([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)). The model
override replaced it; what follows is how it ran. While a part of the upload was
uploaded and sealed, the process was stopped and the extraction jobs waited. A host tool read the sealed chunks' texts
from `ingestion_api.chunks_v1`, extracted them with the service's own code under the parity extractor profile, and
imported the rows by text hash (`ig_entity.mentions.load`); it reported the texts extracted against the rows found.
The entity process was then started again and completed every job from the stored rows: a job whose texts all have
rows needs no model. The host tools imported only the repository's code; they needed an interpreter that had this
service's `model` extra with GPU support, named by a variable. The embeddings server on the host was stopped while
they ran, so one model held the GPU at a time. The GPU image and the extractor inside the stack were left to Stage 5
([Proposed, PL-96] amended: they arrived with M-run, below).

[Proposed, PL-96] M-run brings the extractor into the stack before Stage 5 (PL-28 amended) and replaced the host run
above once its replacement was proven. The `entity` container runs from the project's model image, which installs
this package with its `model` extra beside the gateway's embeddings server
([11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)), with `IG_ENTITY_MODEL=parity`
and `IG_ENTITY_DEVICE=cuda` ([Proposed, PL-117] `IG_ENTITY_MODEL` is the profile `IG_EXTRACTOR` names, `multilingual`
by default, the same the coordinator binds to a new corpus; `parity` for the corpora bound to it; the multilingual
encoder's SentencePiece tokenizer is converted with `protobuf` (BSD-3-Clause), in the `model` extra). It reads the
model and its encoder offline from the read-only `models` volume,
laid out as the model hub's cache by `model-init` with the `main` reference the start-up checks (the variables are in
11 §2.1). The process releases the allocator's cache after each job, and checks the device's free memory before it
loads, refusing with the numbers when it is below its share of the card (11 §8). The locked library versions are not
the host run's: the fresh-extraction comparison was repeated in the image (R2.4) before the host run was removed.
The lock's `gliner` is the version the real extractor profiles pin, and a test holds the two together; Dependabot
leaves the library alone, since a new version is a new extractor profile.

[Proposed, PL-120] **A remote extractor.** Where `IG_ENTITY_EXTRACTOR_URL` names the route of a GLiNER server
(`gliner.serve`, from the library's `serve` extra), the process holds the profile's model as that server's and loads
none: it runs from the service's plain image, without the `model` extra, `torch` or a model file, and needs no GPU
(11 §2.1: `IG_EXTRACTOR_URL`, PL-122). The start-up asks the server's readiness (`<route>/v1/ready`) and refuses a
server that names another model than the profile's `models.default`; the revision the profile pins is the server's to
serve, which no answer of the server shows, so the server is started from that revision. Each text is one request,
`{text, labels, threshold}` to `{entities}`, with `IG_ENTITY_BATCH_SIZE` requests in flight, which the server batches
with the library's defaults (`flat_ner`, no `multi_label`), as the local model reads them; `truncated` is counted
here, against the profile's window, as before. A server out of reach (no connection, a time-out, or its proxy's 502,
503 or 504), [Proposed, PL-210] or one that refuses the key (401) or the rate (429), is no text's failure: the
worker logs the status once, the job goes back to the queue unspent, and the extract worker claims none until the
server's readiness names the model again, as ingestion waits for the embeddings route (02 §7.2); any other refusal is
the text's, a 403 too, which a filter before the server gives to one text and not to the readiness. The server is `gliner.serve` of `gliner` 0.2.30 or later, the first with that API, while the local model
pins 0.2.29: like the revision, the library is the server's to keep, and the readiness names the server's `--model-id`,
which defaults to its `--model`, so a server started from a folder is given the model's name. The `stub` profile runs in
the process whatever the setting. [Proposed, PL-210] `IG_ENTITY_EXTRACTOR_KEY`
(`IG_EXTRACTOR_KEY` of the deployment), when set, goes with every request as `Authorization: Bearer <key>`, the
readiness included, so a wrong key stops the start-up, and one replaced or revoked later holds the worker's claims until
the process starts with the right one; empty, no credential is sent. The key and the route are both
`Secret`, since the address of a server that checks no caller is the key to it. The chunks' texts leave the deployment
for the server. The extractor behind the LLM gateway stays the later design (L5).

[Existing] The model is about 750 MB and needs roughly 5 GB of GPU memory at batch size 16
(lac: `docs/v4-entity-bridges/configuration.md`). [Proposed, PL-96] Superseded on the single node by the budget of
[11 §8](../infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks), which rests on the
fresh-extraction report's measurement. On CPU the same code runs more slowly; the throughput is to be
measured. A slow batch does not lose its lease, because mentions are written in portions with a heartbeat between
them (section 7.2). The device is deployment configuration: it must not change the extracted forms beyond the
tolerance of section 10.

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | `canon` and `words` behave as the prototype's (the prototype's own cases in `v4_entity_bridges/tests/test_entities.py` are ported) on text without Cyrillic, and as section 3.2's examples on Cyrillic text (PL-113); projection matching; link-change generation for add and retire (merge from Stage 5, PL-27) |
| Integration | repeated and concurrent extraction of one batch leaves one mention row per text; resolver crash rolls back the batch; `change_seq` is gapless; the importer of the prototype's cache format, on generated texts; a cache of another configuration is refused |
| Contract | events, job results and the three read contracts |
| Equivalence | incremental projection (steps 3 and 4 over a sequence of batches) equals the projection of the registry's projectable forms onto the current chunks (section 7.3), on the reference corpus (locally, with its texts) and on a generated corpus with planted forms, including a form whose only mention retires and returns (in CI) |
| Model | a changed runtime or precision reproduces the canonical forms of a fixed sample within the agreed tolerance; the tolerance is set when the first optimised runtime is introduced. Stage 3 ran the service's extraction under the `parity` profile on the whole reference corpus: the cache's forms and labels, unchanged ([report](../../reports/stage3-fresh-extraction.md)) |
| End-to-end | a batch flows from sealed to resolved and the graph applies its changes |

Acceptance criteria:

1. **Parity.** With the `exact` profile, the prototype's extractor profile and the prototype's mention cache imported
   for the reference corpus (locally; in CI the text-free fixture of section 5), the registry holds 2,396 entities
   after the eighth batch, and the feed's net `mention` links are those of the prototype's forms
   (lac: `docs/v4-entity-bridges/health-markers.md`).
2. **No model in CI.** The full test suite runs with imported mentions or the `stub` model.
3. A second extraction job for the same batch reports `texts_extracted = 0`.
4. Net `name` links after eight incremental batches equal the links of one whole-corpus projection.
5. Retiring a chunk removes exactly its links.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable as is | `canon`, `words`, `word_grams`, the patterns (`EDGE_PUNCT`, `WORD`, `POSSESSIVE`, `NUMBER`, `ARTICLE`) of `v4_entity_bridges/mentions.py`; the best-span-per-form rule of `extract`. [Proposed, PL-29] The word functions live once in the shared library (`ig_common`), which `entity`, `navigation` and `description` import: a question is normalised by the same function as a text. [Proposed, PL-113, PL-115] On text with a Cyrillic letter they take section 3.2's rules and lemmas; on other text they are the prototype's |
| Replaced | the single-file cache (`read_cache`, `refresh`) by the `mentions` table; the n-gram set intersection by a multi-pattern automaton with word-boundary checks (Stage 5; Stages 3 and 4 keep the intersection and `scan`, PL-29); first-appearance ids by registry ids |
| New | language routing; the registry; redirects; the change feed; retro-projection; consolidation |
| Extraction speed-ups named by the proposal | precomputed label embeddings for the bi-encoder model; length-sorted batches; half precision; an exported runtime. Each is an execution change validated by the model test above. |
| Risk | the candidate generator of retro-projection (`lexical` mode) must return a superset of the true matches; a BM25 tokeniser that splits words differently from `words` could miss a chunk. The equivalence test is the guard; `scan` mode is the fallback. |
| Risk | lemmatisation quality for inflected languages decides whether the `normalised` profile helps or harms; measure on the evaluation corpus before adopting it. [Proposed, PL-113] Measured for the demonstration's Cyrillic rules by L3.2 ([report](../../reports/demo-l3-probes.md), «Normalisation») |
| Risk | merges are hard to undo. A wrong merge is corrected by splitting the redirect and regenerating links for the affected entities; the redirect's `evidence` is kept for that purpose. |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| E-1 | Extraction and resolution in one service, with graph persistence elsewhere. | Accepted (2026-12-04): [ADR 0004](../adr/0004-entity-service-boundary.md) |
| E-2 | Which resolution profile is the first production profile: `exact` (validated) or `normalised` (intended)? | Open; `exact` until the evaluation suite shows a gain. [Proposed, PL-113] For the demonstration, `exact` carries section 3.2's Cyrillic rules, as the owner adopted them (L3.2); `normalised` stays intended |
| E-3 | Is the title read by the extractor? The confirmed retrieval result read title and text; the product reads text only (K6); the proposal restates text only. | Kept as text only; the residual difference (0.002–0.004 recall@5 on the development splits: lac `docs/v4-entity-bridges/query.md`) is accepted unless the owner decides otherwise |
| E-4 | Storage of full incidence for forms above the hard cap. | Proposed: not stored; revisit if corpus-relative caps make former hubs bridging again |
| E-5 | Extending the label set with domain types. The proposal notes the bi-encoder's speed is nearly independent of the number of labels. | Open; a new label set is a new extractor profile and a re-extraction campaign |
| E-6 | Multilingual model choice and the token limit that goes with it. | Measured (PL-111, [probes report](../../reports/demo-l3-probes.md), against an agent's annotation): the candidate is ahead by strict F1 on three languages but misses the registered margin on Ukrainian; its window is 384 words, 960 characters of Cyrillic text on the probe's texts. The owner adopted it as an exception (2026-12-16) |
