# M-run: the summary profile's version 2 (R5.1)

Question ([plan](../plans/mrun-clone-to-map.md), "The three questions of the M-demo gate"; decisions 19 to 21): does
version 2 of the default `summary` profile write about the node's subject instead of the material it was given, give
the largest communities enough to go on, keep fragments out of the prompt and fix the title's case, and at what cost?
Does the language rule (06 §12 D-2) hold on a corpus in another language and on a node whose passages are in two?

## Verdict

Version 2 fixes what M-demo's sample found, at about a fifth more input tokens. The language rule holds for a node in
one language and did not hold, by the prompt alone, for a node whose passages are in two; the validator now
checks it by script, and its repair brings most of those nodes into it.

| On the same 46 nodes of the reference corpus | Version 1 (M-demo) | Version 2 |
|---|---:|---:|
| opens with the material, not the subject ("The passages …", "This node …") | 44 | 1 |
| names its own input anywhere in its text (passages, the node, the terms, the names) | 46 | 5 |
| title in title case rather than sentence case | 24 | 0 |
| repairs | 3 | 0 |
| three or four sentences | 44 | 45 |
| body length, characters: min / median / max | 436 / 630 / 913 | 332 / 635 / 893 |
| input tokens per summary, mean: concepts / communities | 958 / 1,010 | 1,053 / 1,284 |
| output tokens per summary, mean: concepts / communities | 224 / 237 | 220 / 198 |
| links per summary, mean: concepts / communities | 2.35 / 2.00 | 2.65 / 2.10 |

- **The frame is the subject now.** Version 1 opened 44 of 46 summaries with "The passages …". Version 2 opens one
  with "The subject …". Five summaries still mention "the passages" once inside their text.
- **The largest communities are written from more.** The three largest top-level communities (2,999, 1,833 and 1,711
  memberships) get six passages, drawn in turn from their three to six largest parts, where version 1 gave three
  passages nearest the centroid. Their parts are listed by their top terms, apart from their neighbours. The input of
  these three grew from 1,012–1,167 to 1,618–1,888 tokens.
- **Fragments are passed over.** Of the passages placed in the 46 prompts, 14 of 130 had fewer than 20 words under
  version 1. Under version 2, 3 of 150 do, each the longest chunk of a node whose chunks are all below the floor.
- **No summary says the node's terms are absent from its passages**, against one by this report's pattern under
  version 1 (the plan, reading by eye, counted five).
- **The title's case is fixed:** every title is in sentence case.
- **The pre-warm writes what a reader needs.** With `prewarm.min_size` at 10 it wrote 25 summaries in 13.2 s
  (version 1: 33 in 17.6 s): the 5 level-2 communities of 24 memberships or more, 7 level-1 communities and 13
  concepts. The 8 level-2 communities of 6 memberships or fewer are written when asked for.
- **Times hold.** Asked one at a time, the first text came after 0.83 s (median); eight at once, a summary was
  complete after 3.11 s (median; slowest 4.09 s).

### The prompt's effect apart from the context's

The 20 communities were also written under version 2's first wording over version 1's context ("prompt alone"):

| 20 communities | Version 1 | Prompt alone | Prompt and context |
|---|---:|---:|---:|
| opens with the material | 19 | 4 | 7 |
| names its own input | 20 | 8 | 10 |
| repairs | 3 | 2 | 0 |
| input tokens, mean | 1,010 | 1,074 | 1,265 |

The frame is the prompt's doing; the context adds the parts and the passages drawn from them, about 190 input tokens
per community, and changes the frame little.

### Two wordings of version 2

Version 2's first wording still called the summarised thing a node. 16 of the 46 summaries opened with "This node …",
"The node …" or "The material …". The adopted wording calls it a subject, and asks the first sentence to begin with the
subject itself, as an encyclopedia entry does; the list's heading says "Neighbouring subjects". That brought the
openings to 1 of 46 and the mentions of the input from 19 to 5. Nothing else changed between the two.

Asked twice, the three largest communities gave bodies of 619 and 641, 635 and 588, 743 and 697 characters, every title
in sentence case both times (first wording).

### The language rule (D-2)

Twelve texts, eight in Ukrainian and four in English, were loaded through the loader into a corpus of their own,
processed by the stack's own models (the Qwen3 embeddings and the GLiNER extractor): 220 nodes, of which 47 have only
Cyrillic passages in their prompt and 64 have passages of both scripts. A passage's script is that of most of its
letters; a node's is that of most of the passages its prompt holds. The sample, fixed before any request, took of each
group the six largest communities and the six largest concepts:

| Group | Nodes | Answered in the script of most of the passages |
|---|---:|---:|
| only Ukrainian passages | 12 | 12 |
| passages in both languages, one in the majority | 11 | 5 |
| passages in both languages, tied | 1 | (answered in English) |

So the model keeps a node's one language, and the prompt's "the language that most of the passages are written in"
does not decide a mixed node: six of eleven were answered in the minority's language, in both directions. As the plan
fixed beforehand, the validator now compares scripts: under the profile's `language` `passages`, a body whose script
is not that of most of the prompt's passages is invalid, and the one repair states the miss. A tie is not checked.

Asked again with the check, the 12 nodes of two languages refreshed, 7 of the 11 were answered in the script of most
of their passages: 5 at once and 2 after the repair. The other 4 kept the minority's language after the repair too.
Each had three passages, split two to one, and its terms or its names mostly in the language it answered in. As first
built, the check failed those 4, which left a reader the passport alone for a node whose passages hold that language;
the repair's answer is now stored in either script. The tie was answered in English the first time and in Ukrainian
the second; a tie is not checked. Whether the check stays a repair (one request more per miss), fails a second miss,
or goes, is the owner's choice (06 §12 D-2).

## How it was run

On a Compose project of its own with `models.yaml` over the base file and the provider's key in the file `--env-file`
names, so that the gateway had the `summary` route (Claude Haiku):

1. `tools/compose/demo.py --model`: the reference corpus with its texts, the default `summary` profile bound from the
   start, one run and one pre-warm, then the 13 largest concepts without a summary on demand.
2. A driver outside the repository, since its output holds the corpus's text: version 2 for the 8 sample nodes the
   first step had not written; the three largest communities again; the 20 communities under the prompt alone; the 46
   nodes under the adopted wording, as a profile of its own bound to the corpus.
3. The language corpus: its profile was version 2 with no pre-warm, its texts loaded by `python -m ig_ingestion.loader`
   from a directory; 24 nodes asked; then the 12 nodes of two languages again (refresh) under the check.

Before was M-demo's sample of WP8.9 (26 concepts and 20 communities of every level), read again at no cost; the same
46 nodes, with the same levels and sizes, were found in the new run. The counts come from patterns run over the stored
texts: an opening "The/This/These" followed by a word for the material; any such word in the text; "do(es) not
appear/occur" and the like; a title whose words after the first are mostly capitalised.

| Phase | Model requests |
|---|---:|
| pre-warm (`demo.py --model`) | 25 |
| on demand (`demo.py --model`) | 13 |
| version 2 for the rest of the sample | 8 |
| the three largest again | 3 |
| prompt alone | 22 |
| adopted wording | 46 |
| language sample | 24 |
| the nodes of two languages under the check | 18 |
| **R5.1** | **159** |

Every stream ended with `done`. The milestone's ledger counts each phase: R5.1 used 159 of its share of 180, of
M-run's 300. The summaries went to the owner outside the repository.

## Worth knowing

- **The input bound is now nearly reached.** The provider counted at most 1,993 input tokens for a request (version 1:
  1,392); `context.max_input_tokens` is 2,000 tokens estimated at three bytes each. On this corpus's chunks dense in
  symbols the estimate is no longer on the safe side by much; a tokeniser is the next step if a corpus passes it.
- **A script is not a language.** Two languages of one script pass the check, as English and French would; a language
  written in two scripts counts as either. The stub's summary is English, so on the `dev` and `ci` stack every summary of a
  corpus in another script now takes a repair.
- **Five summaries still mention "the passages"** inside their text, once each.
