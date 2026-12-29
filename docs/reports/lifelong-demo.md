# The lifelong demonstration: the recorded run (issue #328)

2026-12-20. Question ([plan](../plans/lifelong-demo.md)): what does the map do while one corpus keeps growing and the
subject, the genre and the language of its documents change, and then a part of it is retired? This is a
demonstration, not a gate: no rule here decides anything, and the report states what each act did, where the map did
not do what the act's sentence says included.

The set is every text the earlier rounds saved: 3,219 documents, 48,846 chunks of the `multilingual` chunking profile,
four genres (`g0` to `g3`), 60 topics, three languages, cut into 62 waves of at most 900 chunks in the fifteen acts of
[`scenario.json`](../../evals/demos/lifelong/scenario.json), with a retirement of 170 documents as the last
act. The stack is the default one (the Qwen3 embedder and the extractor on their remote servers, `qwen3-multilingual`
growth, `multilingual` analytics), without a chat key, so the captions in the frames are top terms. The run was
recorded by `lifelong.py run`, one batch an epoch. The numbers below come from its step files, most through
`lifelong.py table`, the times from the files' own timestamps; the read-out marked so comes from the database at the
last epoch; the stop's length, the other loads of the first wave and the embedder's probe come from the run's log.
Texts, titles, frames and step files stay in the ignored `corpora/` folder: this report holds codes and aggregates.

## Answer

- **The stack served every epoch.** 63 epochs, one batch each, 63 frames; 3,218 of 3,219 documents processed (one
  refused by the remote embedding server, below); every current chunk has a place in the served run at every step.
- **The graph saturates, the map keeps its grain.** Concepts grew from 214 to 969 over the first 18 of the first
  genre's topics, then to 1,200 over the other 42 topics and three more genres. From act 8 the map held 18 to 27
  domains and 52 to 65 groups through everything that arrived after it.
- **A topic in a new language joins its island.** Act 4 (the first topic again, in two new languages) added no concept
  and no group, and the language split read 1.8 %. It stayed under 3 % through act 9 and rose to about 8 % when the
  second and third genres arrived in their other languages.
- **Early topics lead domains; late ones share groups.** At the end each of the first six topics is the most frequent
  topic of a domain, and 65 % of their chunks sit in a domain their own topic leads. Of the 18 topics of act 14, the
  last to arrive, 7 lead a group and 2 a domain, with about half of a topic's chunks in one group.
- **Forgetting subtracts.** The retirement took 4,659 chunks and 11,952 memberships; 7 concepts were left without a
  chunk and went dormant, and the active graph ended 16 pairs smaller. The map still has 63 groups.
- **The pace grows with the corpus,** from a median of 25 s between a batch's seal and the end of its analytics run
  under 10,000 current chunks to 93 s over 40,000.
- **Islands change places.** In 23 of 62 steps the top-level communities present in both epochs moved by more than a
  fifth of the map's diameter (median): an animation of the frames will jump there.
- **One run.** Four loads of the first wave grew 166 to 214 concepts from the same texts, so a difference of a few
  concepts or groups between two acts is this run's observation, not a property.

## The acts

The numbers of `acts.md` as the run wrote them, one row an act, read at the act's last epoch; the first column is
shortened here.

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

- **Topic purity** falls as the groups a topic can have fall: 14 groups for 2 topics after act 2, 41 for 18 after act
  6, 63 for 60 at the end. The chance-corrected agreement of level 1 with topic (AMI, in `epochs.csv`) was 0.68 after
  act 5, 0.54 after act 6, 0.47 after act 7, and between 0.43 and 0.45 at the act ends from act 9 on.
- **Largest domain** is under a bound that narrows as the map widens (`max_share_l2` 0.5 over the root of the map's
  width against `reference_concepts`): 0.50 at act 1, 0.35 at acts 3 to 5, 0.25 by the end of act 6, 0.227 at the end.
  While one domain holds more than the bound, level 2 is detected again at a higher resolution: that happened in 13
  epochs (1 to 4, 41 to 48 and 51). No epoch's largest domain is over its bound.
- **Tokens read** are the embedding model's own count, 197 a chunk on average, the overlap of neighbouring chunks
  counted in both.

## What each act did

**I. Islands (acts 1 to 5, epochs 1 to 8).** One topic of ten documents is laid out as 4 domains and 11 groups, not as
one island: one domain would hold more than the bound of 0.50, so level 2 was detected at resolution 0.7, where the
profile's is 0.25. The second topic added 104 concepts, one domain and three groups, and the groups read 96 % pure by
topic: it went beside the first, not into it. Four more topics at once gave 7 domains for 6 topics. Act 4 is the
clearest step of the run: the first topic in two new languages, 592 chunks, added no concept (509 to 509), left one
group fewer (20 to 19) and read a language split of 1.8 %. The other five topics in the new languages added 8 concepts
and no domain; the split read 2.2 %.

**II. The genre widens (act 6, epochs 9 to 17).** Twelve new topics, one at a time, 7,830 chunks: concepts 517 to 969,
groups 20 to 41, domains 7 to 15; the detection recorded 37 births of communities and 9 deaths. New topics made new
groups, and the purity of the groups fell from 91 % to 55 % (AMI 0.68 to 0.54): the groups no longer hold one topic
each. At the end of the run 9 of these 12 topics lead a group.

**III. One language, new genres (acts 7 to 9, epochs 18 to 32).** The second genre added 94 concepts, 10 groups and 3
domains, the third 51, 3 and 1. The adaptive centring's frame moved four times in each of the two acts; it had moved
nine times in the nine epochs of act 6. The 601 short documents of act 9 added 29 concepts and no group, and the share
of concepts with a single membership did not rise (3.9 % to 3.4 %): short texts did not crumble the graph. Level 1's
agreement with genre (AMI) was 0.09 after act 7 and 0.20 after act 8: groups are not genres.

**IV. Other languages on known ground (acts 10 to 12, epochs 33 to 48).** The second genre in its other languages
added 33 concepts; the third added 4, the mixed short documents 6. The language split rose from 2.8 % to 7.6 % in act
10 and stayed at about 8 %. The figure is pooled over every topic held in more than one language, and no split was
read by genre, so it says only that these genres' documents in other languages share groups less than the first
genre's did. From epoch 41 to 48 the largest domain at the profile's resolution was over its bound (22.8 %), so level
2 was detected at higher resolutions (0.5 to 0.8): 22 to 27 domains, against 18 to 20 in the eight epochs before and
the eight after.

**V. Focus and return (acts 13 and 14, epochs 49 to 62).** One topic alone, 964 chunks, added 2 concepts and no group;
level 2 came back to the profile's resolution, so the domains fell from 23 to 19 though little had arrived. Act 14 is
where the map did least of what its sentence says: 18 topics never seen, 10,462 chunks, added 12 concepts, 4 groups
and 2 domains. The detection recorded 34 births and 28 deaths of communities, the purity fell from 34 % to 31 %, and
at the end 7 of the 18 topics lead a group. The new topics are not scattered (a topic's largest group holds 49 % of
its chunks on average), but they share their groups with other topics.

**VI. Forgetting (act 15, epoch 63).** 170 documents retired, 4,659 chunks: memberships fell from 123,492 to 111,540,
7 concepts were left without a chunk and are dormant, and the active graph ended 16 pairs smaller (8,982 to 8,966).
The map still has 63 groups, with 2 deaths and 1 split among its communities, and went from 21 domains to 20; the
frame moved once (40 to 41); the language split fell from 6.9 % to 6.3 %. The analytics run on the batch of
retirements ended 83 s after its seal.

## The last epoch against the labels (read-out)

From the database at epoch 63, by the labels' rule of the plan: each current chunk in the group of its strongest
concept. A topic leads a group, or a domain, when it is the most frequent topic there.

| Cohort | Chunks | Topics | Level 1: topics that lead a group | Level 1: chunks in a group their topic leads, % | Level 1: a topic's share in its largest group, % | Level 2: topics that lead a domain | Level 2: chunks in a domain their topic leads, % | Level 2: a topic's share in its largest domain, % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `g0`, topics 1–6 (acts 1 to 5) | 4,912 | 6 | 6 | 70.5 | 57 | 6 | 65.2 | 83 |
| `g0`, topics 7–18 (act 6) | 7,830 | 12 | 9 | 32.8 | 42 | 5 | 25.8 | 60 |
| `g0`, topics 19–36 (act 14) | 10,462 | 18 | 7 | 26.2 | 49 | 2 | 11.9 | 58 |
| `g1` (half retired) | 4,454 | 8 | 6 | 26.1 | 30 | 2 | 16.2 | 44 |
| `g2` | 8,515 | 8 | 4 | 25.7 | 61 | 1 | 11.3 | 81 |
| `g3` | 7,893 | 8 | 6 | 24.6 | 35 | 3 | 15.8 | 42 |

With the order of arrival: the six topics that came while the map was small each lead a domain, six domains in all,
and for five of them that domain is also the topic's largest. A topic of act 14, which came to a map of a thousand
concepts, has about half its chunks in one group, which it shares: 7 of the 18 lead one. One run cannot separate the
order of arrival from the topics themselves. `g2` is another pattern: a topic has 81 % of its chunks in its largest
domain and only one of the eight leads a domain, so the genre reads mostly as one domain and its topics do not
separate at the top level. 35 of the 63 groups hold less than 80 % of one genre.

## The pace

Seconds from a batch's seal to the end of its analytics run, by the corpus's current chunks (the community passports,
the layout's build and the switch to the served run come after: [by step](#the-pace-by-step), below):

| Current chunks | Steps | Median, s | Largest, s |
|---|---:|---:|---:|
| under 10,000 | 13 | 25 | 141 |
| 10,000 to 20,000 | 13 | 41 | 46 |
| 20,000 to 30,000 | 12 | 50 | 57 |
| 30,000 to 40,000 | 14 | 69 | 88 |
| over 40,000 | 11 | 93 | 102 |

The two largest values under 10,000 chunks are the first and third epochs (138 s and 141 s). The whole recording took
2 h 58 min from the first seal to the last run's end, of which 23 minutes were the stop described below. The median
time between two seals was 133 s: the documents' processing, the wait above (52 s at the median over the run), the
step's statistics and its frame.

### The pace by step

Read on 2026-12-24 from the run's job journal, in a copy of its database: each job's seconds from its start to its
end, as medians over the same steps, by the corpus's current chunks. A step's batch adds a median of 844 to 892
chunks in every column, so the columns differ by the corpus's size and not by the batch's. One run on one stack: the
values say which step grows, not what a step costs elsewhere.

| Job of a batch | under 10,000 | 10,000 to 20,000 | 20,000 to 30,000 | 30,000 to 40,000 | over 40,000 |
|---|---:|---:|---:|---:|---:|
| `entity.extract` | 9.2 | 9.1 | 9.1 | 8.7 | 9.2 |
| `entity.resolve` | 3.9 | 23.9 | 30.4 | 52.0 | 70.7 |
| `graph.build_structural` | 0.5 | 0.6 | 0.6 | 1.3 | 2.3 |
| `graph.grow_latent` | 9.2 | 11.9 | 21.8 | 23.4 | 39.4 |
| `analytics.detect_communities` | 0.6 | 2.2 | 3.7 | 4.9 | 5.8 |
| `description.refresh_concepts` | 11.4 | 26.4 | 47.8 | 57.5 | 124.8 |
| `description.refresh_communities` | 3.2 | 6.6 | 7.6 | 7.7 | 8.0 |

The epoch's publication and the layout's build take 0.1 s at every size. Seconds from the seal, as medians:

| Reached | under 10,000 | 10,000 to 20,000 | 20,000 to 30,000 | 30,000 to 40,000 | over 40,000 |
|---|---:|---:|---:|---:|---:|
| the epoch | 23 | 37 | 46 | 63 | 86 |
| the end of the analytics run | 25 | 41 | 50 | 69 | 93 |
| the end of the concept passports' refresh | 36 | 64 | 93 | 124 | 212 |
| the end of the layout's build | 41 | 72 | 104 | 134 | 223 |

- **Up to the run, the resolver sets the pace.** Extraction, resolution and the structural build follow one another
  and the growth runs beside them, so the epoch waits for the longer of the two branches. Extraction holds at about
  9 s a batch (a median of 94 chunks a second over the 62 batches that added chunks, on the remote server), while
  resolution grows from 4 s to 71 s: for a batch's new forms it reads every earlier chunk again
  ([03 §7.3](../ssd/services/03-entity-ssd.md#73-resolution)). The growth takes four times longer at the end than at
  the start and stays the shorter branch. The journal does not say what inside a growth job takes that time.
- **After the run, the concept passports do.** The community passports start when the concept passports of the epoch are
  written, and the layout follows them. That refresh grows by the most seconds of all steps, from 11 s to 125 s, and
  wrote 307 and 318 of the 1,200 concepts' passports after the last two batches that added chunks. So the map switches
  to a batch's run a median of 41 s after its seal under 10,000 chunks and 223 s over 40,000, of which 130 s come after
  the analytics run. The first version of this report gave that tail as a few seconds, which holds only for the smallest
  corpus (16 s).

## The islands' places

`moved` is the median distance the top-level communities present in two consecutive epochs travelled, as a share of
the map's diameter. Over 62 steps its median is 0.046; it is over 0.05 in 30 steps, over 0.10 in 28 and over 0.20 in
23, with a largest value of 0.60. The layout packs the top level again for every run, by area, largest first, so
places follow the order of sizes and the set of islands. That order changed in 59 of the 62 steps, and the set in 34.
Every one of the 23 steps over 0.20 came with a change among the six largest circles, but so did 21 of the 32 steps
that moved 0.05 or less: a changed order is needed for a jump and does not always make one. The frames are same-size
captures of a fresh page each, so they line up; where an island sits in each is that run's layout. A layout that keeps
an island's place between runs is a change in the navigation service, outside this work (issue #330).

**Since then the layout keeps places** ([07 §5](../ssd/services/07-navigation-ssd.md#5-data-model-and-persistence),
PL-194; 2026-12-29). Before the work its bar was agreed with the issue's assignee, and the owner's word on it is still
to come: a median `moved` of 0.02 at most, and over 0.20 in at most 5 % of the steps (3 of 62). This run's step files
were not at hand, so the rule was measured on a replay: the same set as its card loads it, 52 batches, grown, built,
published and detected again by the product's own jobs in a database apart, one analytics run an epoch. Both rules laid
out the same 52 runs. The rule was settled on `wiki-150`, and its widening for wedged circles on synthetic runs;
neither was chosen by `lifelong`.

| `moved` | `lifelong`, packed | `lifelong`, places kept | `wiki-150`, packed | `wiki-150`, places kept |
|---|---:|---:|---:|---:|
| steps | 51 | 51 | 10 | 10 |
| median | 0.232 | **0.021** | 0.258 | 0.019 |
| steps over 0.05 | 35 | 8 | 9 | 2 |
| steps over 0.10 | 33 | 3 | 7 | 2 |
| steps over 0.20 | 26 | **0** | 5 | 1 |
| largest | 0.587 | 0.154 | 0.432 | 0.204 |

- On `lifelong` the bar is met for the steps over 0.20 and missed by a hair for the median, 0.0211.
- The median depends on where the first map happens to put its islands. With that map turned or mirrored, 24 starts that
  are equal to the rule, it runs from 0.012 to 0.023, is 0.0176 in the middle and at most 0.02 in 17 of them; over 0.20
  are 2 steps at most.
- A first form of the rule, without the widening for wedged circles, had 0.0189 here and 0.0178 in the middle of the 24,
  but one wedged pair could shrink all the islands, to a radius of 0.722 of the packed one. With it the least is 0.942.
- The replay's packed median is five times this run's 0.046, so its steps are not this run's; the counts over 0.20 are
  alike, 26 of 51 and 23 of 62.
- What still moves is mostly the young map: the steps over 0.10 are epochs 3, 4 and 7 of `lifelong`, with four to six
  islands. Island by island, 5 of 840 moves are over 0.20, against 452.
- Circles stay as large as packed ones in the median step; at the least, a radius was 0.960 of the packed one.
- The level-1 groups move by 0.028 and the concepts by 0.028 in the median step, against 0.229 and 0.251.
- A layout of 1,400 circles takes 0.2 s at most, against 0.01 s.

**A live load** of the `wiki-150` card into the Compose stack on the same day, by the first form of the rule: 11 epochs,
10 maps (epoch 5 had none) of three to six islands, 9 steps. The second column packs the same top levels anew; the
widening gives the third column too, since no circles were wedged.

| `moved` | packed | places kept |
|---|---:|---:|
| median | 0.130 | 0.031 |
| steps over 0.05 | 6 | 3 |
| steps over 0.20 | 4 | 0 |
| largest | 0.598 | 0.075 |
| single islands over 0.20, of 40 | 13 | 0 |

So few islands do not reach the bar's median either: each new one takes room from all. Over the last three steps, where
the map no longer grew, the median island moved by 0.004 and less. A layout took 0.12 s at most.

## The run's controls

- Every step's epoch holds exactly one new batch, has its run served with no lag, its step file and its frame.
- The current chunks at the last epoch, 44,066, are the manifest's 48,846 less the failed document's 121 and the
  retired 4,659; the batches' sums agree at every step, and the labels left no chunk out at any step.
- The epoch's counts equal the health report's concepts and pairs at all 62 waves. At the retirement they exceed it by
  the 7 dormant concepts and the 23 pairs that touch them: an epoch counts every concept its growth run holds, the
  analytics run the active ones. The table's graph column reads the served run for that reason.
- Step 49's file has an empty list of sealed batches: its batch had been sealed before the stop, and the step was
  taken again on the resume. Its epoch and batch are the 49th.
- One document of 3,219 failed (0.03 %; the issue's stop rule is 5 %): the gateway answered 502, not retryable, for
  its embedding, the remote server's refusal of its text. The set's other texts went through.
- The rehearsal before the recording (part I, eight epochs of an earlier load of the same set) held the plan's checks:
  act 1's run was served within the deadline, the token counter rose with it, a second capture of the newest epoch
  from a fresh page equalled its frame below the header's status line, and these controls held on its eight steps.

## What the run found in the tools

Both are fixed in the recorder's pull request (#329), with their tests.

- **A read that did not end.** At step 49 the read of the gateway's counters (`docker compose exec`) passed its 60 s
  timeout. Its command was killed, but a process the command had started lived on and held the output pipes, and the
  read then waited on those pipes with no bound. The recording stood for 23 minutes until that process was stopped by
  hand, and resumed at the same step. The tools' container reads now write to files, so a timeout ends.
- **The graph column after a retirement.** It read the epoch's counts, which still hold the dormant concepts, and
  showed 1,200 concepts and 8,989 pairs for act 15. It now reads the served run: 1,193 and 8,966.

## A re-run gives other counts

The procedure is reproducible; the counts are not. Four loads of the first wave, 662 chunks and 91,426 tokens each
time, grew 166, 170, 212 and 214 concepts, in 10 to 13 groups and 4 or 5 domains: a spread of 29 % of the smallest on
the same texts. The likely cause, not tested on identical vectors, is the remote embedder: it returns vectors that
differ in their last digits between two calls on the same texts (largest difference 1.6e-4 in a coordinate, smallest
cosine 0.9999992 on one request sent twice). A re-run will follow the same acts; its counts, and every difference of a
few concepts or groups this report quotes between two acts, will be its own.

## Left for the owner

- **Islands' places.** Done since: the layout keeps them ([above](#the-islands-places), issue #330). This run's frames
  were taken before it.
- **Late topics share groups.** The grain's reference width, 246 concepts, was set in the scale rehearsal on its
  calibration graphs ([report](scale-rehearsal-experiments.md)); this map is five times as wide, with 60 topics and
  four genres, and holds about 20 domains and 60 groups. Whether a wider corpus should get a finer map is a
  calibration question this run only shows.
- **An epoch's counts after a retirement** include the concepts the retirement emptied; the served run's do not.
- **Summaries.** The recording ran without a chat key, so no frame shows a summary.
