# Stage 3: a fresh extraction against the mention cache (WP3.11)

Question ([12 Stage 3](../ssd/12-implementation-roadmap.md#stage-3-entities-the-structural-layer-and-the-name-layer-parity),
main risks): extractor output can differ from the cached mentions across library versions. Run on the reference
corpus's texts, does the service's extractor give the mentions that the prototype cached? What would a difference do
to the five numbers of the Stage 3 gate? How fast does it run, and in how much GPU memory?

The report gates nothing. Parity uses the imported cache (plan decision 12).

## Verdict

**A fresh extraction gives the cache's mentions.**

| | |
|---|---|
| Forms and labels | <ul><li>All 3,115 chunks (3,102 distinct texts) keep the cache's canonical forms and labels.</li><li>Of 3,555 mentions, none is lost, none is gained, and none changes its label.</li></ul> |
| Scores | Two scores differ, each by 0.0001, the last of the four decimals both sides round to |
| The five numbers of the Stage 3 gate | <ul><li>The same from either set of forms.</li><li>2,396 entities, 522 bridging anchors, 1,681 attachments, 1,198 co-mention edges and 815 bridging name forms.</li></ul> |
| Failures | no text failed, and none exceeded the model's 2,048-word window |

**Speed and memory.**
- On one 8 GB laptop GPU, the extractor reads 58 texts a second in portions of 16. That is about a third of the Stage 5
  gate's lower bound, 150 chunks a second on one GPU
  ([12 Stage 5](../ssd/12-implementation-roadmap.md#stage-5-scale-mechanics)).
- Its tensors need at most 2.4 GiB.
- What the memory allocator reserves on top of that depends on the run, and on this host it grew past the card (see
  [Throughput and memory](#throughput-and-memory)).

## How it ran

| | |
|---|---|
| Tool | <ul><li>`tools/parity/fresh.py`, in the prototype's interpreter, with `IG_REFERENCE_JOURNAL` and `IG_PROTOTYPE_DIR`.</li><li>It prints a JSON summary, quoted here.</li></ul> |
| Code | <ul><li>`load`, `_predict` and `best_spans` of `ig_entity.extract`.</li><li>The model the `parity` extractor profile pins: `knowledgator/gliner-bi-base-v2.0` at revision `3fdae58`, with its label encoder at the pinned revision. It is read from the local cache, offline, and its window is checked.</li><li>One sentence first, as a worker's start-up runs.</li></ul> |
| What did not run | <ul><li>No worker, no queue and no database.</li><li>The database driver, which that interpreter lacks, and the worker module are stand-ins. These functions never call them.</li></ul> |
| Order | <ul><li>Batch by batch, as the corpus is sealed (eight batches).</li><li>Each batch's distinct texts that were not extracted before are read in the handler's order (by length, then text hash) and in its portions.</li></ul> |
| Versions | gliner 0.2.29, as the profile pins and as the cache's header records; transformers 5.12.1; torch 2.12.1 with CUDA 12.6 |
| Memory check | 6.94 GiB of 8.0 GiB free before the run: at least 6 GB, so portions of 16 (plan decision 12) |
| The five numbers | <ul><li>Counted by the prototype's own `EntityGraph.build` and `EntityGraph.names` over the whole corpus, with caps 50, 10 and 100.</li><li>The cache's forms must give the documented numbers before the model loads, or the tool stops.</li></ul> |

The prototype wrote the cache in its own order and portions; order and portions change the padding of each forward
pass. An earlier arrangement read the whole corpus as one batch. It gave the same forms and labels, with three scores
changed by 0.0001. Which scores move in the last decimal depends on the portions, never which forms are found.

## Throughput and memory

| | Batch by batch (the tool) | The whole corpus as one batch (earlier) |
|---|---|---|
| Library import and model load | 15.8 s | 21.0 s, without the warm-up sentence |
| Extraction of 3,102 texts, portions of 16 | 53.3 s: 58.2 texts a second | 39.6 s: 78.4 texts a second |
| Peak allocated by tensors | 2.37 GiB | 2.37 GiB |
| Peak reserved by the allocator | 9.48 GiB | 5.91 GiB |

**What the memory figures show.**
- The tensors need 2.4 GiB in either arrangement. That is well under the 6 GB (5.6 GiB) floor of decision 12.
- The allocator keeps freed blocks for reuse, so what it reserves depends on the sequence of portion shapes:
  - read in one sorted pass, the shapes grow steadily, and it reserved 5.9 GiB;
  - batch by batch, short and long portions alternate, and it reserved 9.5 GiB, more than the card's 8 GiB.
- A reading, not tested: a reservation past the card is possible only because this host's driver lends system
  memory once the card is full. The allocator's requests then never fail, so it never releases its cache. The lower
  throughput of that run fits memory that has spilled into system RAM.
- On a driver without that fallback, the allocator frees its cache and retries before it reports a lack of memory.

## What follows

- **Parity keeps the imported cache** (decision 12). Under the `parity` profile on this stack, a fresh extraction would
  reproduce it, apart from a score's last decimal.
- **The worker keeps its model loaded from job to job.** On a host like this one its reserved memory can therefore
  creep past the card, as in the batch-by-batch run.
- **For Stage 5**, the GPU image and the throughput gate measure on their own driver.
  - The gap to the gate's 150 chunks a second is a factor of two to three on this laptop GPU.
  - Releasing the allocator's cache between jobs is the first remedy to try if the reserved memory grows there too.
- **The result holds for the versions above.** Another build of torch, transformers or CUDA needs its own run, which
  takes about a minute.
