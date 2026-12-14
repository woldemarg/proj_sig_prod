# M-run: the summary profile's version 2 (R5.1)

Question ([plan](../plans/mrun-clone-to-map.md), "The three questions of the M-demo gate"; decisions 19 to 21): does
version 2 of the default `summary` profile write about the node's subject instead of the material it was given, give
the largest communities enough to go on, keep fragments out of the prompt and fix the title's case, and at what cost?
Does the language rule (06 §12 D-2) hold on a corpus in another language and on a node whose passages are in two?

## Verdict

Version 2 fixes what M-demo's samples found, at about a fifth more input tokens. The language rule holds for a node in
one language and did not hold, by the prompt alone, for a node whose passages are in two; the validator now checks it
by script, and its repair brings most of those nodes into it.

| On the same 46 nodes of the reference corpus | Version 1 (WP8.9) | Version 1 (WP8.8) | Version 2 |
|---|---:|---:|---:|
| opens with the material, not the subject ("The passages …", "This node …") | 39 | 44 | 1 |
| names its own input anywhere in its text (passages, the node, the terms, the names) | 46 | 46 | 5 |
| says the terms or names do not appear in the passages | 2 | 1 | 0 |
| title in title case rather than sentence case | 25 | 24 | 0 |
| repairs | 1 | 3 | 0 |
| three or four sentences | 44 | 44 | 45 |
| body length, characters: min / median / max | 370 / 635 / 829 | 436 / 630 / 913 | 332 / 635 / 893 |
| input tokens per summary, mean: concepts / communities | 958 / 956 | 958 / 1,010 | 1,053 / 1,284 |
| output tokens per summary, mean: concepts / communities | 223 / 213 | 224 / 237 | 220 / 198 |
| links per summary, mean: concepts / communities | 2.31 / 2.00 | 2.35 / 2.00 | 2.65 / 2.10 |
| largest input of a summary made in one request, tokens | 1,421 | 1,392 | 1,993 |

Version 1 has two columns: WP8.9's sample, the plan's baseline, and WP8.8's run of the same nodes, which shows how far
one run of a version moves from another. The counts are this report's patterns over the stored texts (see "How it was
run"); the plan read WP8.9's sample by eye and counted five summaries saying the terms do not appear, where the pattern
finds two.

- **The frame is the subject now.** Version 1 opened 39 and 44 of the 46 summaries with "The passages …". Version 2
  opens one with "The subject …". Five summaries still mention "the passages" once inside their text.
- **The largest communities are written from more.** Of the three largest top-level communities (2,999, 1,833 and
  1,486 memberships), the first two get six passages, drawn in turn from their three and four largest parts, where
  version 1 gave three passages nearest the centroid; their input grew from 1,019 and 1,089 to 1,618 and 1,888 tokens.
  The third has one part, whose representative chunks are its own, so it keeps three. Parts are listed by their top
  terms, apart from the neighbours.
- **Fragments are passed over.** Of the passages placed in the 46 prompts, 14 of 130 had fewer than 20 words under
  version 1. Under version 2, 3 of 150 do, each the longest chunk of a node whose chunks are all below the floor.
- **No summary says the node's terms are absent from its passages.**
- **The title's case is fixed:** every title is in sentence case.
- **The pre-warm writes what a reader needs.** With `prewarm.min_size` at 10 it wrote 25 summaries in 13.2 s
  (version 1: 33 in 17.6 s): the 5 level-2 communities of 24 memberships or more, 7 level-1 communities and 13
  concepts. The 8 level-2 communities of 6 memberships or fewer are written when asked for.
- **Times hold.** Asked one at a time, the first text came after 0.83 s (median); eight at once, a summary was
  complete after 3.11 s (median; slowest 4.09 s).

### The prompt's effect apart from the context's

The 20 communities were also written under version 2's first wording over version 1's context ("prompt alone"):

| 20 communities | Version 1 (WP8.9) | Version 1 (WP8.8) | Prompt alone | Prompt and context | Adopted wording |
|---|---:|---:|---:|---:|---:|
| opens with the material | 17 | 19 | 4 | 7 | 1 |
| names its own input | 20 | 20 | 8 | 10 | 1 |
| repairs | 1 | 3 | 2 | 0 | 0 |
| input tokens, mean | 956 | 1,010 | 1,074 | 1,265 | 1,284 |

"Prompt alone" and "prompt and context" are the first wording. The frame is the prompt's doing; the context adds the
parts and the passages drawn from them, about 190 input tokens per community, and changes the frame little.

### Two wordings of version 2

Version 2's first wording still called the summarised thing a node. 16 of the 46 summaries opened with "This node …",
"The node …" or "The material …". The adopted wording calls it a subject, and asks the first sentence to begin with the
subject itself, as an encyclopedia entry does; the list's heading says "Neighbouring subjects". That brought the
openings to 1 of 46 and the mentions of the input from 19 to 5. Nothing else changed between the two.

Asked twice under the first wording, the three largest communities of the sample (two at level 2, of 2,999 and 1,833
memberships, and one at level 1, of 1,711) gave bodies of 619 and 641, 635 and 588, 743 and 697 characters, every
title in sentence case both times.

### The language rule (D-2)

Twelve texts, eight in Ukrainian and four in English, were loaded through the loader into a corpus of their own,
processed by the stack's own models (the Qwen3 embeddings and the GLiNER extractor): 220 nodes, of which 47 have only
Cyrillic passages in their prompt and 64 have passages of both scripts. A passage's script is that of most of its
letters; a node's is that of most of the passages its prompt holds. The sample, fixed before any request, took of each
group the six largest communities and the six largest concepts. Each node, without its text:

| # | Node | Size | Passages, Ukrainian : English | First answer | With the check |
|---:|---|---:|---|---|---|
| 1 | level-2 community | 391 | 1 : 5 | English | English, at once |
| 2 | level-1 community | 357 | 1 : 5 | English | English, at once |
| 3 | level-2 community | 296 | 3 : 3 | English | Ukrainian (a tie: not checked) |
| 4 | level-1 community | 225 | 4 : 2 | Ukrainian | Ukrainian, at once |
| 5 | level-1 community | 35 | 1 : 5 | Ukrainian | English, at once |
| 6 | level-1 community | 7 | 2 : 1 | English | English, after the repair too |
| 7 | concept | 100 | 1 : 2 | Ukrainian | English, after the repair |
| 8 | concept | 75 | 1 : 2 | Ukrainian | Ukrainian, after the repair too |
| 9 | concept | 49 | 1 : 2 | English | English, at once |
| 10 | concept | 17 | 1 : 2 | Ukrainian | Ukrainian, after the repair too |
| 11 | concept | 13 | 1 : 2 | English | English, after the repair |
| 12 | concept | 11 | 1 : 2 | Ukrainian | Ukrainian, after the repair too |
| 13 | level-1 community | 33 | 6 : 0 | Ukrainian | — |
| 14 | level-2 community | 33 | 3 : 0 | Ukrainian | — |
| 15 | level-1 community | 4 | 2 : 0 | Ukrainian | — |
| 16 | level-2 community | 4 | 2 : 0 | Ukrainian | — |
| 17 | level-1 community | 2 | 1 : 0 | Ukrainian | — |
| 18 | level-1 community | 2 | 1 : 0 | Ukrainian | — |
| 19 | concept | 20 | 3 : 0 | Ukrainian | — |
| 20 | concept | 13 | 3 : 0 | Ukrainian | — |
| 21 | concept | 11 | 3 : 0 | Ukrainian | — |
| 22 | concept | 10 | 3 : 0 | Ukrainian | — |
| 23 | concept | 10 | 2 : 0 | Ukrainian | — |
| 24 | concept | 8 | 3 : 0 | Ukrainian | — |

So the model keeps a node's one language (12 of 12 here, and 46 of 46 in English above), and the prompt's "the
language that most of the passages are written in" does not decide a node of two: on the first ask, 6 of the 11 with
a majority were answered in the minority's language, in both directions. As the plan fixed beforehand, the validator
now compares scripts: under the profile's `language` `passages`, a body whose script is not that of most of the
prompt's passages is invalid, and the one repair states the miss. A tie is not checked.

Asked again with the check, the 12 nodes of two languages refreshed, 7 of the 11 were answered in the script of most
of their passages: 5 at once and 2 after the repair. The other 4 (rows 6, 8, 10 and 12) kept the minority's language
after the repair too. Each had three passages, split two to one, and its terms or its names mostly in the language it
answered in. As first built, the check failed those 4, which left a reader the passport alone for a node whose
passages hold that language; the repair's answer is now stored in either script. Whether the check stays a repair (one
request more per miss), fails a second miss, or goes, is the owner's choice (06 §12 D-2).

## How it was run

On a Compose project of its own with `models.yaml` over the base file and the provider's key in the file `--env-file`
names, so that the gateway had the `summary` route (Claude Haiku):

1. `tools/compose/demo.py --model`: the reference corpus with its texts, the default `summary` profile bound from the
   start, one run and one pre-warm, then the 13 largest concepts without a summary on demand.
2. A driver outside the repository, since its output holds the corpus's text, built on `demo.py`'s own functions:
   version 2 for the 8 sample nodes the first step had not written; the three largest communities again; the 20
   communities under the prompt alone; the 46 nodes under the adopted wording, as a profile of its own bound to the
   corpus. Decision 20 named `demo.py` as the A/B's driver; its later phases ran outside it because they hold text.
3. The language corpus: its profile was version 2 with no pre-warm, its texts loaded by `python -m ig_ingestion.loader`
   from a directory; 24 nodes asked; then the 12 nodes of two languages again (refresh) under the check.

Version 1's columns are M-demo's samples of WP8.9 and WP8.8 (26 concepts and 20 communities of every level), read again
at no cost; the same 46 nodes, with the same levels and sizes, were found in the new run. The counts come from patterns
run over the stored texts: an opening "The/This/These" followed by a word for the material; any such word in the
text; "do(es) not appear/occur" and the like; a title whose words after the first are mostly capitalised.

Every phase ran inside `demo.py`'s `ledgered`, which reads the ledger before each request and ends the phase at its
budget, a total of the ledger set to R5.1's share: 370 for `demo.py --model`, 340 for the A/B's own phases, and the
count at its start plus 30 and plus 24 for the two language phases. No phase reached its stop.

| Phase | Model requests | Ledger after |
|---|---:|---:|
| pre-warm (`demo.py --model`) | 25 | 215 |
| on demand (`demo.py --model`) | 13 | 228 |
| version 2 for the rest of the sample | 8 | 236 |
| the three largest again | 3 | 239 |
| prompt alone | 22 | 261 |
| adopted wording | 46 | 307 |
| language sample | 24 | 331 |
| the nodes of two languages under the check | 18 | 349 |
| **R5.1** | **159** | |

Every stream ended with `done`. R5.1 used 159 of its share of 180, of M-run's 300. The summaries went to the owner
outside the repository.

## Worth knowing

- **The input bound is now nearly reached.** The provider counted at most 1,993 input tokens for a request (version 1:
  1,421); `context.max_input_tokens` is 2,000 tokens estimated at three bytes each. On this corpus's chunks dense in
  symbols the estimate is no longer on the safe side by much; a tokeniser is the next step if a corpus passes it.
- **A script is not a language.** Two languages of one script pass the check, as English and French would; a language
  written in two scripts counts as either. The stub's summary is English, so on the `dev` and `ci` stack every summary
  of a corpus in another script now takes a repair.
- **Five summaries still mention "the passages"** inside their text, once each.
