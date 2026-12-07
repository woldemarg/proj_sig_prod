# Stage 4: the gate corpus through the service path (WP4.2)

Question ([12 Stage 4](../ssd/12-implementation-roadmap.md), prerequisites; plan decision 17): the retrieval gate runs
on the MuSiQue passages as a corpus of the service. Does the service, fed the recorded vectors and mentions, build
the prototype's name layer on them? What do the resolver and the structural build cost per batch at 31,869 chunks,
ten times the reference corpus?

## Verdict

**The corpus's name layer equals the prototype's**, on every count and on the digests of its (passage, name) pairs,
the bridging ones and all of them. Its link count is the one WP4.1 reported: 196,420 attachments of 25,672 bridging
names, 560,651 (passage, name) pairs in all ([stage4-lexical-spike](stage4-lexical-spike.md), the name layer). A
second run imports nothing and finds the layer equal again.

| | |
|---|---|
| Import | 31,869 texts into the mention store, then eight sealed batches of 3,983 or 3,984 chunks: 347 s |
| Per batch | resolution 4.6 s for the first batch, rising to 13.7 s for the eighth; the structural build 1.8 s to 6.5 s; 60,171 to 107,810 feed rows, three quarters of them name links. Extraction finds every text recorded and takes 0.1 s |
| The whole corpus | built 30 s after the last seal; 721,145 links (159,002 mention, 562,143 name); a database of 674 MB |

## How it ran

```text
<the prototype's interpreter> tools/retrieval/gate_corpus.py names names.json
uv run python tools/retrieval/gate_corpus.py build gate names.json
```

**The prototype's layer.** `names` reads the saved MuSiQue set (`IG_RETRIEVAL_DATA`) and, with the prototype's own
modules (`IG_PROTOTYPE_DIR`), projects the recorded mention forms onto the passages (`anchor_forms`,
`projected_forms`) and builds the name layer at bridge degree 100 (`EntityGraph.build`). It counts the layer from the
(passage, name) pairs, checks the counts against `EntityGraph.build`'s and the digest against its incidence matrix,
and writes both, with a digest of every pair.

**The service's layer.** `build` runs on the host against a Compose project of its own, with the stack's default
settings:

- It binds a new corpus, through the operations API, to the profiles of `tools/retrieval/profiles.json` (chunking
  `passage`: a chunk a passage, since the longest is 2,022 characters; embedding `qwen3`: the recorded 1,024-dimension
  vectors, not centred), the `parity` extractor, the `exact` resolution and the `absolute` structural profile
  (bridge degree 100), and to no `growth` profile.
- It imports the recorded mentions as role `entity`, keyed by their passage's text, then the passages as role
  `ingestion` (`ig_ingestion.journal`, which now takes the profile set): one document and one chunk a passage, the
  text its title, a line break and its text, in passage-id order, with the saved vectors, which are in that order:
  WP4.1's reference reads the file so and reproduces every recorded row, and the set's checksums pin the file.
  `np.array_split` cuts the eight batches.
- The coordinator schedules extraction, resolution and the structural build for each sealed batch. With no `growth`
  profile there is no latent job and no epoch.
- When the eighth build has succeeded, the tool reads each batch's job durations and feed rows, and the name layer
  from the corpus's `name` links: the distinct (passage id, form) pairs of every link to an entity whose canonical form
  a name projects.

Every job succeeded on its first claim: eight of each of `entity.extract`, `entity.resolve` and
`graph.build_structural`.

## The name layer

| | service | prototype |
|---|---:|---:|
| names | 96,506 | 96,506 |
| in one passage only | 70,124 | 70,124 |
| in more than 100 passages | 710 | 710 |
| bridging (2 to 100 passages) | 25,672 | 25,672 |
| (passage, bridging name) attachments | 196,420 | 196,420 |
| (passage, name) pairs | 560,651 | 560,651 |
| SHA-256 of the attachments | `8bcef601…529eb5` | `8bcef601…529eb5` |
| SHA-256 of every pair | `0e59d891…1bbf652` | `0e59d891…1bbf652` |

The corpus holds 562,143 name links, 1,492 more than pairs: a name link goes to every entity that shares the name's
form (decision 6), so 98,828 entities carry 96,506 names, and the structural counter `names_bridging` counts 25,792
entities against the 25,672 bridging forms.

## Per batch

| batch | chunks | extraction, s | resolution, s | build, s | feed rows | of them name links |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3,984 | 0.1 | 4.6 | 1.8 | 60,171 | 40,448 |
| 2 | 3,984 | 0.0 | 6.4 | 2.3 | 74,047 | 54,333 |
| 3 | 3,984 | 0.1 | 7.9 | 2.5 | 85,866 | 65,898 |
| 4 | 3,984 | 0.1 | 8.0 | 2.9 | 91,700 | 71,864 |
| 5 | 3,984 | 0.0 | 9.8 | 3.9 | 95,514 | 75,834 |
| 6 | 3,983 | 0.1 | 10.7 | 5.7 | 103,176 | 82,913 |
| 7 | 3,983 | 0.0 | 11.9 | 5.5 | 102,861 | 82,803 |
| 8 | 3,983 | 0.1 | 13.7 | 6.5 | 107,810 | 88,050 |

Durations are the jobs' own, from start to finish. Every feed row is an `add`: nothing retires in an import.

- **Resolution grows with the corpus, not with the batch.** Each batch projects its new forms onto every earlier
  chunk (the `scan` retro-projection, plan decision 8), so the eighth batch, of the same size as the first, takes
  three times as long. This is the ceiling decision 8 names; the automaton and the `lexical` mode arrive with Stage
  5's scale gate.
- **The build grows likewise**, from 1.8 s to 6.5 s, as the degrees it re-evaluates grow.
- **Feed rows grow** from 60,171 to 107,810 a batch, since later batches also add name links to earlier chunks.

The structural layer after each batch, the first sizes of it on this corpus. The prototype recorded no structural
layer on MuSiQue, so nothing is compared.

| batch | entities | one chunk | hubs | bridging | attachments | co-mention edges | `names_bridging` |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 15,925 | 14,424 | 2 | 1,499 | 5,191 | 3,099 | 2,899 |
| 2 | 29,732 | 26,429 | 12 | 3,291 | 12,163 | 7,942 | 6,198 |
| 3 | 42,599 | 37,287 | 27 | 5,285 | 19,856 | 12,911 | 9,492 |
| 4 | 54,667 | 47,390 | 50 | 7,227 | 27,508 | 18,030 | 12,745 |
| 5 | 65,889 | 56,544 | 68 | 9,277 | 35,973 | 23,774 | 15,961 |
| 6 | 77,260 | 65,740 | 86 | 11,434 | 44,827 | 29,291 | 19,269 |
| 7 | 88,234 | 74,574 | 101 | 13,559 | 53,821 | 35,364 | 22,483 |
| 8 | 98,828 | 82,988 | 126 | 15,714 | 62,367 | 41,540 | 25,792 |

The largest tables at the end: the chunk vectors 173 MB, the link feed 111 MB, the structural layer's chunk links
111 MB, the entity links 91 MB, the chunks 40 MB.

## The second run

The same command again: no text stored, no batch sealed, 6 s, the name layer equal. The mention store and the
journal import skip what the corpus holds.

## For later work packages

- **The ingestion worker is not ready on this corpus.** Its readiness waits until the LLM gateway has a route for
  every bound embedding profile (02 §9), and the stub serves 384 dimensions only, not the `qwen3` profile's 1,024. The
  import does not embed, so the build does not need it; but `docker compose up --wait` on a project that already binds
  the gate corpus fails without the gate's override file, whose route WP4.9 added (`deploy/compose/gate.yaml`).
- **Stage 5 starts from these numbers**: at 31,869 chunks a batch of about 4,000 resolves in under 14 s and builds in
  under 7 s, and both grow with the corpus.
