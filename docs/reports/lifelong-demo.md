# The lifelong demonstration: the recorded run (issue #328)

2026-12-20. Question ([plan](../plans/lifelong-demo.md)): what does the map do while one corpus keeps growing and the
subject, the genre and the language of its documents change, and then a part of it is retired? This is a
demonstration, not a gate: no rule here decides anything, and the report states what each act did, where the map did
not do what the act's sentence says included.

The set is every text the earlier rounds saved: 3,219 documents, 48,846 chunks of the `multilingual` chunking profile,
four genres (`g0` to `g3`), 60 topics, three languages, cut into 62 waves of at most 900 chunks in the fifteen acts of
[`tools/compose/lifelong.json`](../../tools/compose/lifelong.json), with a retirement of 170 documents as the last
act. The stack is the default one (the Qwen3 embedder and the extractor on their remote servers, `qwen3-multilingual`
growth, `multilingual` analytics), without a chat key, so the captions in the frames are top terms. The run was
recorded by `lifelong.py run` one batch an epoch; the numbers below come from its step files through `lifelong.py
table`, and the read-out marked so from the database at the last epoch. Texts, titles, frames and step files stay in
the ignored `corpora/` folder: this report holds codes and aggregates.

## Answer

- **The stack served every epoch.** 63 epochs, one batch each, 63 frames; 3,218 of 3,219 documents processed (one
  refused by the remote embedding server, below); every current chunk has a place in the served run at every step.
- **The graph saturates, the map keeps its grain.** Concepts grew from 214 to 969 over the first genre's 18 topics,
  then to 1,200 over the other 42 topics and three more genres. From act 8 the map holds 18 to 27 domains and 52 to 65
  groups, whatever arrives.
- **A topic in a new language joins its island.** Act 4 (the first topic again, in two new languages) added no concept
  and no group, and the language split read 1.8 %. It stayed under 3 % through act 9 and rose to about 8 % when the
  second and third genres arrived in their other languages.
- **Early topics keep islands of their own; late ones share.** At the end each of the first six topics is its own
  domain's largest topic with 83 % of its chunks there; of the 18 topics of act 14, the last to arrive, 7 are a
  group's largest, with about half of a topic's chunks in one group.
- **Forgetting subtracts.** The retirement took 4,659 chunks and 11,952 memberships; 7 concepts were left without a
  chunk and went dormant, with the 16 pairs the active graph lost; the map kept its 63 groups.
- **The pace grows with the corpus,** from a median of 25 s between a batch's seal and its served run under 10,000
  chunks to 92 s between 40,000 and 50,000.
- **Islands change places.** In 23 of 62 steps the top-level communities present in both epochs moved by more than a
  fifth of the map's diameter (median): an animation of the frames will jump there.

## The acts

`acts.md` as the run wrote it; one row an act, read at the act's last epoch.

| Act: what arrived | Documents · tokens read, millions | Concepts · `RELATED_TO` pairs | Domains · groups | Largest domain, % | Single-membership concepts, % | Topic purity of the groups, % | Language split, % · centring moves |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 · `g0`, topic 1, en: the first island | 10 · 0.09 | 214 · 2,017 | 4 · 11 | 45 | 3 | – | – · 1 |
| 2 · `g0`, topic 2, en: a wholly new topic | 20 · 0.13 | 318 · 2,811 | 5 · 14 | 30 | 10 | 96 | – · 2 |
| 3 · `g0`, topics 3–6, en: several topics at once | 60 · 0.32 | 509 · 4,531 | 7 · 20 | 21 | 6 | 88 | – · 4 |
| 4 · `g0`, topic 1, uk + ru: one topic again in two new languages | 80 · 0.49 | 509 · 4,511 | 7 · 19 | 28 | 6 | 91 | 1.8 · 5 |
| 5 · `g0`, topics 2–6, uk + ru: the other topics in the new languages | 180 · 1.05 | 517 · 4,433 | 7 · 20 | 18 | 4 | 91 | 2.2 · 7 |
| 6 · `g0`, topics 7–18, all languages: twelve new topics, one at a time | 539 · 2.64 | 969 · 7,970 | 15 · 41 | 14 | 7 | 55 | 2.7 · 16 |
| 7 · `g1`, en: a new genre | 762 · 3.29 | 1,063 · 8,556 | 18 · 51 | 15 | 4 | 47 | 2.7 · 20 |
| 8 · `g2`, en: a third genre | 940 · 3.96 | 1,114 · 8,924 | 19 · 54 | 19 | 4 | 40 | 2.9 · 24 |
| 9 · `g3`, seven topics, en: many short documents of mixed topics | 1,541 · 4.41 | 1,143 · 9,037 | 20 · 54 | 18 | 3 | 38 | 2.8 · 26 |
| 10 · `g1`, ru + uk: a known genre in new languages | 1,665 · 5.50 | 1,176 · 9,112 | 18 · 56 | 20 | 3 | 36 | 7.6 · 30 |
| 11 · `g2`, ru: the same for the third genre | 1,843 · 6.61 | 1,180 · 9,118 | 26 · 60 | 21 | 3 | 36 | 8.0 · 35 |
| 12 · `g3`, seven topics, ru + uk: mixed topics and languages together | 2,479 · 7.22 | 1,186 · 9,100 | 23 · 59 | 22 | 2 | 34 | 7.8 · 37 |
| 13 · `g3`, the eighth topic, all languages: one topic alone after the mix | 2,680 · 7.36 | 1,188 · 9,093 | 19 · 59 | 22 | 2 | 34 | 7.8 · 37 |
| 14 · `g0`, topics 19–36, all languages: the first genre again, topics never seen | 3,218 · 9.61 | 1,200 · 8,982 | 21 · 63 | 18 | 2 | 31 | 6.9 · 40 |
| 15 · every second `g1` document retired | 3,048 · 9.61 | 1,193 · 8,966 | 20 · 63 | 19 | 2 | 32 | 6.3 · 41 |

The columns are defined in the plan. Three of them need their neighbour to be read:

- **Topic purity** falls as topics outnumber groups: 60 topics end in 63 groups. The chance-corrected agreement of
  level 1 with topic (AMI, in `epochs.csv`) was 0.68 after act 5, 0.54 after act 6, 0.47 after act 7, and between 0.43
  and 0.45 from act 9 to the end.
- **Largest domain** is held under a bound that narrows as the map widens (`max_share_l2` 0.5 over the root of the
  map's width against `reference_concepts`): 0.50 at act 1, 0.35 at acts 3 to 5, 0.25 at act 6, 0.227 at the end. No
  epoch's largest domain is over its bound.
- **Tokens read** are the embedding model's own count, 197 a chunk on average, the overlap of neighbouring chunks
  counted in both.

## What each act did

**I. Islands (acts 1 to 5, epochs 1 to 8).** One topic of ten documents is already laid out as 4 domains and 11
groups: a map divides whatever it holds, so "one island" is not what a single topic looks like. The second topic added
104 concepts, one domain and three groups, and the groups read 96 % pure by topic: it went beside the first, not into
it. Four more topics at once gave 7 domains for 6 topics. Act 4 is the clearest step of the run: the first topic in
two new languages, 592 chunks, added no concept (509 to 509), took one group away (20 to 19) and read a language split
of 1.8 %. The other five topics in the new languages added 8 concepts and no domain; the split read 2.2 %.

**II. The genre widens (act 6, epochs 9 to 17).** Twelve new topics, one at a time, 7,830 chunks: concepts 517 to 969,
groups 20 to 41, domains 7 to 15; the detection recorded 37 births of communities and 9 deaths. New topics made new
groups, and the purity of the groups fell from 91 % to 55 % (AMI 0.68 to 0.54): the groups no longer hold one topic
each. At the end of the run 9 of these 12 topics are still a group's largest.

**III. One language, new genres (acts 7 to 9, epochs 18 to 32).** The second genre added 94 concepts, 10 groups and 3
domains, the third 51, 3 and 1. The adaptive centring's frame moved four times in each of the two acts (nine times in
the nine epochs of act 6): a new genre moves a script's mean as a new topic does. The 601 short documents of act 9
added 29 concepts and no group; concepts with a single membership stayed at 3 %, so short texts did not crumble the
graph. Level 1's agreement with genre (AMI) was 0.09 after act 7 and 0.20 after act 8: groups are not genres.

**IV. Other languages on known ground (acts 10 to 12, epochs 33 to 48).** The second genre in its other languages
added 33 concepts; the third added 4, the mixed short documents 6. The language split rose from 2.8 % to 7.6 % in act
10 and stayed at about 8 %: these genres' translations share groups less than the first genre's do. From epoch 41 to
48 the largest domain at the profile's resolution was over its bound (22.8 %), so level 2 was detected at higher
resolutions (0.5 to 0.8, where the profile's is 0.25): 22 to 27 domains, against 18 to 20 in the eight epochs before
and the eight after.

**V. Focus and return (acts 13 and 14, epochs 49 to 62).** One topic alone, 964 chunks, added 2 concepts and no group;
level 2 came back to the profile's resolution, so the domains fell from 23 to 19 though little had arrived. Act 14 is
where the map did least of what its sentence says: 18 topics never seen, 10,462 chunks, added 12 concepts, 4 groups
and 2 domains. The detection recorded 34 births and 28 deaths of communities, the purity fell from 34 % to 31 %, and
at the end 7 of the 18 topics are a group's largest. The new topics are not scattered (a topic's largest group holds
49 % of its chunks on average), but they share their groups with other topics.

**VI. Forgetting (act 15, epoch 63).** 170 documents retired, 4,659 chunks: memberships fell from 123,492 to 111,540,
7 concepts were left without a chunk and are dormant, and the active graph lost 16 pairs (8,982 to 8,966). The map
kept 63 groups and went from 21 domains to 20; the frame moved once (40 to 41); the language split fell from 6.9 % to
6.3 %. The run on the batch of retirements was served 82 s after its seal.

## The last epoch against the labels (read-out)

From the database at epoch 63, by the labels' rule of the plan: each current chunk in the group of its strongest
concept. "Its own" means the group's most frequent topic is the chunk's.

| Cohort | Chunks | Topics | Level 1: chunks in a group of their topic, % | Level 1: topics that are a group's largest | Level 1: a topic's share in its largest group, % | Level 2: topics that are a domain's largest | Level 2: a topic's share in its largest domain, % |
|---|---:|---:|---:|---:|---:|---:|---:|
| `g0`, topics 1–6 (acts 1 to 5) | 4,912 | 6 | 70.5 | 6 | 57 | 6 | 83 |
| `g0`, topics 7–18 (act 6) | 7,830 | 12 | 32.8 | 9 | 42 | 5 | 60 |
| `g0`, topics 19–36 (act 14) | 10,462 | 18 | 26.2 | 7 | 49 | 2 | 58 |
| `g1` (half retired) | 4,454 | 8 | 26.1 | 6 | 30 | 2 | 44 |
| `g2` | 8,515 | 8 | 25.7 | 4 | 61 | 1 | 81 |
| `g3` | 7,893 | 8 | 24.6 | 6 | 35 | 3 | 42 |

The order of arrival shows: the topics that came while the map was small each hold a domain; a topic that came to a
map of a thousand concepts is concentrated in one or two groups it shares. `g2` is the other pattern: its eight topics
sit together (81 % of a topic in its largest domain, and one of the eight is a domain's largest), so the genre reads
mostly as one domain and its topics do not separate at the top level. 35 of the 63 groups hold less than 80 % of one
genre.

## The pace

Seconds from a batch's seal to its run being served, by the corpus's current chunks:

| Current chunks | Steps | Median, s | Largest, s |
|---|---:|---:|---:|
| under 10,000 | 13 | 25 | 141 |
| 10,000 to 20,000 | 13 | 41 | 46 |
| 20,000 to 30,000 | 12 | 50 | 57 |
| 30,000 to 40,000 | 13 | 68 | 88 |
| 40,000 to 50,000 | 12 | 92 | 102 |

The two largest values under 10,000 chunks are the first and third epochs (139 s and 141 s). The whole recording took
2 h 58 min from the first seal to the last served run, of which 23 minutes were the stop described below. The median
time between two seals was 133 s: the documents' processing, the wait above (52 s at the median over the run), the
step's statistics and its frame.

## The islands' places

`moved` is the median distance the top-level communities present in two consecutive epochs travelled, as a share of
the map's diameter. Over 62 steps its median is 0.046; it is over 0.05 in 30 steps, over 0.10 in 28 and over 0.20 in
23, with a largest value of 0.60. The layout packs the top level again for every run, largest first, so an island
changes place when the order of sizes changes. The frames are same-size captures of a fresh page each, so they line
up; where an island sits in each is that run's layout. A layout that keeps an island's place between runs is a change
in the navigation service, outside this work (issue #330).

## The run's controls

- Every step's epoch holds exactly one new batch, has its run served with no lag, its step file and its frame.
- The current chunks at the last epoch, 44,066, are the manifest's 48,846 less the failed document's 121 and the
  retired 4,659; the batches' sums agree at every step, and the labels left no chunk out at any step.
- The epoch's counts equal the health report's concepts and pairs at all 62 waves. At the retirement they exceed it by
  the 7 dormant concepts and the 23 pairs that touch them: an epoch counts every concept its growth run holds, the
  analytics run the active ones. The table's graph column reads the served run for that reason.
- Step 49's file has an empty list of sealed batches: its batch had been sealed before the stop, and the step was
  taken again on the resume. Its epoch and batch are the 49th.
- One document of 3,219 failed (0.03 %; the stop rule was 5 %): the gateway answered 502, not retryable, for its
  embedding, the remote server's refusal of its text. The set's other texts went through.

## What the run found in the tools

Both are fixed in the recorder's pull request (#329), with their tests.

- **A read that did not end.** At step 49 the read of the gateway's counters (`docker compose exec`) passed its 60 s
  timeout. Its command was killed, but a process the command had started lived on and held the output pipes, and the
  read then waited on those pipes with no bound. The recording stood for 23 minutes until that process was stopped by
  hand, and resumed at the same step. The tools' container reads now write to files, so a timeout ends.
- **The graph column after a retirement.** It read the epoch's counts, which still hold the dormant concepts, and
  showed 1,200 concepts and 8,989 pairs for act 15. It now reads the served run: 1,193 and 8,966.

## Not reproducible to the digit

The procedure is reproducible; the numbers are not, to the digit. The remote embedder returns vectors that differ in
their last digits between two calls on the same texts (largest difference 1.6e-4 in a coordinate, smallest cosine
0.9999992 on one request sent twice). Four loads of the first wave, 662 chunks and 91,426 tokens each time, grew 166,
170, 212 and 214 concepts. A re-run will follow the same acts and give a map of the same kind, not the same counts.

## Left for the owner

- **Islands' places.** A layout that keeps places would make the frames an animation without jumps; the numbers above
  are its measure (issue #330).
- **Late topics share groups.** The grain was set on a map of 36 topics; with 60 topics and four genres the map still
  holds about 20 domains and 60 groups. Whether a wider corpus should get a finer map is a calibration question this
  run only shows.
- **An epoch's counts after a retirement** include the concepts the retirement emptied; the served run's do not.
- **Summaries.** The recording ran without a chat key. After it, the scratch stack's gateway was given the key and the
  corpus the `summary` profile, so the page there writes summaries on request; no frame shows one.
