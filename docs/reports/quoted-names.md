# Names in quotation marks (issue #519)

Question (03 §3.1; PL-201): the multilingual extractor takes a quotation mark for a word of its own and then misses the
name inside. Does it find more when it reads a space in place of each mark, and does any language lose? No chat model
was asked: the extractor's server alone, by the profile's own labels and threshold (0.5). The report gives counts only:
no name, title or text of a corpus.

## Answer

- **In Ukrainian and Russian it finds more, and loses nothing on labelled sentences.** The profile `multilingual` has
  the key `mask_quotes`: a text with a Cyrillic letter is read with a space for each of « » „ “ ” ".
- **English stays as it was.** On labelled news, spaces gave more wrong entities and no more right ones.
- **The text of an entity is the passage's own**, with the marks right beside it that make pairs with those inside.
- **The map does not move** (section "In the product").

## The places

A place is up to four words between two marks of one kind, the first word with a capital letter; it is found when an
entity of any type overlaps it. The real passages are the current chunks of the lifelong demonstration's corpus
([report](lifelong-demo.md)) that hold such a place: all of them, but for Russian « », 1,250 passages drawn from 3,177.
The invented ones are a corpus of `tools/agent/planted.py` that writes the names of its organizations in « ».

| Texts | Marks | Passages | Places | found with marks | found with spaces |
|---|---|---:|---:|---:|---:|
| Ukrainian | « » | 1,211 | 2,726 | 0.26 | 0.45 |
| | „ “ ” | 37 | 45 | 0.16 | 0.31 |
| | " | 65 | 96 | 0.42 | 0.51 |
| Russian | « » | 1,250 | 2,702 | 0.30 | 0.50 |
| | „ “ ” | 172 | 239 | 0.32 | 0.43 |
| | " | 296 | 597 | 0.47 | 0.63 |
| English | « » | 7 | 11 | 0.27 | 0.36 |
| | „ “ ” | 77 | 122 | 0.25 | 0.30 |
| | " | 1,130 | 1,728 | 0.33 | 0.38 |
| invented Ukrainian organizations | « » | 637 | 830 | 0.42 | 0.80 |
| the same, as an organization | « » | 637 | 830 | 0.40 | 0.75 |

In real texts many of these places are headings and quotations, not names, so a share is no recall: the difference is
what counts. Outside the places the entities stay nearly as they were: of 7,778 in the Ukrainian passages with « »,
7,508 are the same.

**The extra finds.** Of 580 Ukrainian places that spaces alone found, 100 drawn at random were read by hand. The whole
name was found in 93; name and type were both right in 76, and in 17 of the rest the name was whole and the type wrong,
mostly a work named after a person or a place.

## Public labelled sentences

The sentences of WikiANN (Ukrainian, Russian) and CoNLL-2003 (English) that hold a mark, by
the measure of `tools/topology/extraction.py`: exact span and type of person, organization and location. The English row
is what spaces would have given; the profile does not use them there. Its wrong ones rise in 108 sentences and fall in 62
(one-sided sign test, p 0.0003).

| | Sentences | Labelled | right | wrong | F1 |
|---|---:|---:|---:|---:|---:|
| Ukrainian | 748 | 980 | 361 → 381 | 995 → 968 | 0.309 → 0.327 |
| Russian | 466 | 562 | 298 → 301 | 451 → 429 | 0.455 → 0.466 |
| English | 1,925 | 2,301 | 1,859 → 1,850 | 2,008 → 2,062 | 0.603 → 0.596 |

## The marks beside an entity

A model that reads a space in place of a mark ends the entity before it, or begins it after. Left so, a name would be
shown with one mark of a pair for as long as its corpus lives, since an entity keeps the form of its first mention (03
§3.2). In the 904 real Ukrainian and Russian passages where spaces alone found a place, 401 of the 8,104 entities hold a
mark. Of the 401, those shown without a mark that stands right beside them and has its pair inside:

| Which marks beside the entity are taken into it | no opening mark | no closing mark | either |
|---|---:|---:|---:|
| the closing one, when the number of marks inside is odd (the change as first written) | 42 | 22 | 49 |
| on each side, as many as have their pair inside | 0 | 0 | 0 |

The marks " and “ both open and close: one opens where a word begins right after it. None of the 8,104 entities of these
passages changes its key by the rule, since a key is stripped of the marks at its ends (03 §3.2).

## In the product

An invented corpus of 800 documents that writes its 830 names in « », loaded under both versions of the profile, with
the change as first written:

- 0.87 of the names are linked to an entity, against 0.68;
- no entity is shown with one mark of a pair, against 4;
- the map is the same: 48 of 48 topics and 30 of 30 groups hold the same passages. For this the same passages, vectors
  and batches were imported twice, with the extractor's profile alone different.
