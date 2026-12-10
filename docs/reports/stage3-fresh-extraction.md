# Stage 3: a fresh extraction against the mention cache (WP3.11)

Question ([12 Stage 3](../ssd/12-implementation-roadmap.md#stage-3-entities-the-structural-layer-and-the-name-layer-parity),
main risks): extractor output can differ from the cached mentions across library versions. Run on the reference
corpus's texts, does the service's extractor give the mentions that the prototype cached? What would a difference do
to the five numbers of the Stage 3 gate? How fast does it run, and in how much GPU memory?

The report gates nothing. Parity uses the imported cache (plan decision 12).

## Verdict

**A fresh extraction gives the cache's mentions,** on the host and again in the project's model image with the locked
library versions ([In the model image](#in-the-model-image-m-run)).

| | |
|---|---|
| Forms and labels | <ul><li>All 3,115 chunks (3,102 distinct texts) keep the cache's canonical forms and labels.</li><li>Of 3,555 mentions, none is lost, none is gained, and none changes its label.</li></ul> |
| Scores | Two scores differ on the host and eight in the model image, each by 0.0001, the last of the four decimals both sides round to |
| The five numbers of the Stage 3 gate | <ul><li>The same from either set of forms.</li><li>2,396 entities, 522 bridging anchors, 1,681 attachments, 1,198 co-mention edges and 815 bridging name forms.</li></ul> |
| Failures | no text failed, and none exceeded the model's 2,048-word window |

**Speed and memory.**
- On one 8 GB laptop GPU, the extractor reads 58 texts a second in portions of 16 on the host, and 76 in the model
  image. That is about two fifths, and half, of the Stage 5 gate's lower bound, 150 chunks a second on one GPU
  ([12 Stage 5](../ssd/12-implementation-roadmap.md#stage-5-scale-mechanics)).
- Its tensors need at most 2.4 GiB.
- What the memory allocator reserves on top of that depends on the run. On the host it grew past the card (see
  [Throughput and memory](#throughput-and-memory)); in the model image, with the cache given back after each batch,
  it stayed under the card, and inside the extractor's share with expandable segments (see
  [In the model image](#in-the-model-image-m-run)).

## How it ran on the host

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

## In the model image (M-run)

M-run runs the extractor inside the Compose project, from the model image the lock builds
([11 §2.1](../ssd/infrastructure/11-deployment-operations-ssd.md#21-reference-packaging)), so the comparison was
repeated there before the host run is removed (work package R2.4).

| | |
|---|---|
| Where | <ul><li>The model image, on the same 8 GB laptop GPU, with no network, a read-only root and a temporary `/tmp`.</li><li>The model files from a volume that `model-init` filled with the manifest's files only; `HF_HUB_CACHE` names it, and `HF_HUB_OFFLINE` and `TRANSFORMERS_OFFLINE` are set.</li><li>The journal and the prototype's code mounted read-only.</li></ul> |
| Versions | gliner 0.2.29, as the profile pins; transformers 5.16.1; torch 2.15.0 with CUDA 13.2 |
| Code | as above, and the allocator's cache is given back after each batch, as the worker now does after each job ([03 §9](../ssd/services/03-entity-ssd.md#9-deployment-and-configuration)) |
| Forms and labels | all 3,115 chunks keep the cache's forms and labels: none lost, none gained, none relabelled |
| Scores | eight differ, each by 0.0001, the last decimal |
| The five numbers | the same: 2,396, 522, 1,681, 1,198 and 815 |
| Failures | none; no text exceeded the window |
| Speed | 18.6 s to import and load; 3,102 texts in 40.6 s, 76.4 texts a second, in portions of 16 |

**Memory, batch by batch.** Each batch's peak, with the cache given back after it:

| | Allocated by tensors | Reserved by the allocator, per batch | Peak reserved |
|---|---|---|---|
| The allocator's default | 2.36 GiB | 6.34, 4.17, 3.92, 4.69, 4.90, 6.23, 5.51, 4.13 GiB | 6.34 GiB |
| `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` | 2.34 GiB | 1.81, 1.87, 2.12, 2.62, 1.83, 1.95, 1.91, 2.18 GiB | 2.62 GiB |

- Giving the cache back after each batch stops the creep: the reservation no longer grows from batch to batch, as it
  did up to 9.5 GiB on the host.
- Within a batch the default allocator still reserves up to 6.3 GiB, above the extractor's 3.5 GiB share of the
  card ([11 §8](../ssd/infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks)).
- With expandable segments, the first remedy of that section, it reserves at most 2.6 GiB, inside the share, at the
  same speed (77.8 texts a second) and with the same result (eight scores in the last decimal, the same five numbers).
  The setting is the model override's, and R2.6 measures it with both models on the card.

**The process.** In the same image, the entity process with `IG_ENTITY_MODEL=parity` and `IG_ENTITY_DEVICE=cuda`
answered `/ready` 46 s after it started, from a new volume; it registered the parity extractor profile under the same
id as before, and its log holds no request to the model hub. Loaded and idle, it holds 0.9 GiB of the card.

## What follows

- **Parity keeps the imported cache** (decision 12). Under the `parity` profile on this stack, a fresh extraction would
  reproduce it, apart from a score's last decimal.
- **The worker keeps its model loaded from job to job, and gives the allocator's cache back after each.** On the host,
  without that release, the reservation crept past the card batch by batch. In the model image, with it, one job of
  the default allocator reserved up to 6.3 GiB, and with expandable segments 2.6 GiB.
- **For Stage 5**, the throughput gate measures on its own driver.
  - The gap to the gate's 150 chunks a second is a factor of two on this laptop GPU in the model image (76 a second),
    and of two and a half on the host (58).
  - The worker now gives the allocator's cache back after each job; with expandable segments a batch stays inside the
    extractor's share of one card.
- **The result holds for the two builds above.** Another build of torch, transformers or CUDA needs its own run, which
  takes about a minute in the model image.
