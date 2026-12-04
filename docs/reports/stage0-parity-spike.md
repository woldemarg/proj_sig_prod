# Stage 0 parity spike (WP0.2)

Questions (plan WP0.2; [04 §10](../ssd/services/04-graph-ssd.md#10-testing-and-acceptance-criteria), criterion 1;
roadmap §7, first risk): does the copy of the growth engine in `services/graph` reproduce the prototype's latent layer
after every batch, in the prototype's environment and in the service image? Which numeric settings does the image pin?
How long is the first batch, which sets the lease of `graph.grow_latent`?

## Answer

- **The copy is exact.** In the prototype's own environment the copy equals the prototype's engine after every batch:
  counts and the digests of centroids, memberships and relations.
- **The documented numbers belong to the prototype's environment.** There scipy and scikit-learn are conda builds, and
  scipy calls that environment's BLAS. The lock installs the same versions as PyPI wheels; scipy brings its own OpenBLAS.
  The low bits differ from the first batch on. Concept counts stay equal in every batch; membership and relation
  counts differ by one in some batches; after batch 8 the image has 387 concepts, 6,400 memberships and **730**
  relations against the documented 731.
- **On the wheels the result also depends on the BLAS thread count.** One thread with the Haswell kernels gives the
  same result on Windows and on Linux, and in a container limited to four cores. The image pins it.
- **As plan decision 6 provides:** CI replays the copy in the image against the image reference
  (`fixtures/reference/pinned.json`); the documented numbers are checked on the reference environment
  (`prototype.json`). No tolerance is set. The plan's M1 verification now reads the counts the same way (last
  section).

## Setup

| Item | Value |
|---|---|
| Fixture | `fixtures/reference/`: 3,115 × 384 float32 vectors, bytes equal to the reference journal; 40 documents in 8 batches of five (cumulative rows 382, 668, 1,034, 1,584, 2,083, 2,435, 2,802, 3,115); the prototype's engine settings. No text |
| Digest after a batch | the three counts and the SHA-256 of the centroids, of the memberships (chunk, concept, weight) and of the relations (source, target, weight), as stored |
| Equal | all six fields equal after every batch |
| Tool | `tools/parity/parity.py`: `capture`, `reference <name>`, `replay [<name>]` |
| Machine | one x86-64 workstation (16 threads, AVX2, no AVX-512); the Linux image under Docker on the same machine; one run at a time |

## Results

### The first divergence: image reference against the prototype reference

Both references were grown by the prototype's own engine; only the environment differs.

| Batch | Prototype environment (concepts / memberships / relations) | Image, 1 thread, Haswell | Fields that differ |
|---|---|---|---|
| 1 | 102 / 975 / 175 | 102 / 975 / 176 | relations; all three digests |
| 2 | 172 / 1,515 / 319 | 172 / 1,514 / 319 | memberships; all three digests |
| 3 | 237 / 2,177 / 460 | 237 / 2,176 / 460 | memberships; all three digests |
| 4 | 307 / 3,265 / 590 | 307 / 3,266 / 590 | memberships; all three digests |
| 5 | 347 / 4,351 / 649 | 347 / 4,352 / 649 | memberships; all three digests |
| 6 | 358 / 4,998 / 675 | 358 / 4,998 / 674 | relations; all three digests |
| 7 | 375 / 5,717 / 713 | 375 / 5,717 / 713 | all three digests |
| 8 | 387 / 6,400 / 731 | 387 / 6,400 / 730 | relations; all three digests |

The prototype column equals the documented per-batch counts.

How the cause was found: at batch 1, the prototype's engine in the workspace interpreter differs from the reference,
and the copy in the prototype's interpreter equals it, so the difference is the environment, not the code. The
installed binaries then showed the same numpy and the same numpy OpenBLAS in both, and different scipy and
scikit-learn builds. Dictionary learning and orthogonal matching pursuit call scipy's BLAS and LAPACK.

### Replays of the copy

| Run | Environment | Threads / kernel | Reference | Result |
|---|---|---|---|---|
| Reference environment | prototype's interpreter | its default | `prototype.json` | equal after all 8 batches |
| Image | Linux image | 1 / Haswell | `pinned.json` | equal after all 8 batches |
| Image on four cores | Linux image, 4 cores | 1 / Haswell | `pinned.json` | equal after all 8 batches |
| Workspace | Windows, the locked wheels | 1 / Haswell | `pinned.json` | equal after all 8 batches |
| CI | GitHub-hosted runner, the image | 1 / Haswell | `pinned.json` | the parity workflow of this change |

A check of the check: with one constant of the copy's centroid update changed (the floor of the decayed step, 0.01 to
0.0101), the replay at the pinned settings fails at batch 2 on the centroid and relation digests while all three
counts are still equal. Counts alone would have missed it.

### Thread count on the wheels (full replays, final counts)

| Threads | Windows | Linux image | Batch 1 |
|---|---|---|---|
| 16 (default here) | 387 / 6,401 / 730 | 387 / 6,401 / 730, twice | 102 / 975 / 175; the digests differ from `prototype.json` |
| 4 | 386 / 6,396 / 727 | 386 / 6,396 / 727 | 101 / 972 / 173 |
| 1 | equals the image | 387 / 6,400 / 730 | 102 / 975 / 176 |

At one thread count Windows and Linux were equal bit for bit, and a repeated Linux run equalled itself. OpenBLAS caps
the thread count at the cores present (16 requested on four cores ran as four), so only one thread gives the same
result on every machine. It was also the fastest: batch 1 took 80 to 85 s at one thread and about 111 s at 16.

## Pinned in the image

`Dockerfile`, runtime stage: `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `OPENBLAS_CORETYPE=Haswell`. A reference
records the variables it was grown under, and a replay refuses to compare under others. Haswell is the kernel this
workstation selects by itself; the pin keeps an AVX-512 machine on the same kernels. The versions are pinned in
`services/graph/pyproject.toml` and `uv.lock`. Plan decision 7 also records the variables in `growth_log` (Stage 2).

## The first batch and the lease

In the image at the pinned settings, run alone: batch 1 took 85.3 s and all eight 109.1 s; batches 2 to 4 took about
7 s each, batch 5 2.5 s and batches 6 to 8 under 0.1 s each. The lease of `graph.grow_latent` is twice the first batch,
rounded up to the minute: **180 s** (plan decision 4). The worker's heartbeat runs at a third of it (09 §4). These
are in-memory times; the service adds loading and writing the state (Stage 2 measures them).

## What this does not show

- Machines with AVX-512 or another CPU family. The kernel pin covers AVX-512 in principle; no such machine was run.
  The parity workflow on the hosted runner is the first run on another machine.
- The service path. Layer (a), the service path against an in-memory replay in the same container, is Stage 2's.
- Other library versions. A change to the lock runs the parity workflow.
- Whether one membership or relation more or less matters to anything downstream.

## Consequence for the M1 gate

The plan's M1 verification named 387 concepts, 6,400 memberships and 731 relations in the Compose stack. The stack
runs the image, which ends at 730 relations. Following decision 6, the plan now reads the stack's counts against the
image reference after every batch, and the documented 387, 6,400 and 731 against a fresh prototype run on the
reference environment. This sets no tolerance. If the gate should read something else, the owner changes that one
row of the plan.
