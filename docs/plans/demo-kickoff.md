# Demo kick-off (L0 + L1) — implementation plan

## Context

M-run ended with a fresh clone reaching a served map by the README's commands
([report](../reports/mrun-clone-to-map.md)). The next goal is a live end-to-end demonstration on a mixed corpus,
which the roadmap to it splits into milestones between two developers:

| Milestone | Goal | Developer |
|---|---|---|
| L0 | the decisions and measurements every later milestone needs | both; this milestone carries its cut part |
| L1 | live epochs: the map after the first epoch, growing as documents arrive | 1 |
| L2 | the corpus and its documents on the page | 2 |
| L3 | multilingual entities | 1 |
| L4 | navigation from a topic to its source documents | 2 |
| L6 | the demonstration corpus and the rehearsal | both |
| L5 | the extractor behind the gateway (after the demonstration) | — |

This milestone is Developer 1's start: the cut L0 (the decisions L1 needs in the specification, and the navigation
contract Developer 2 builds against) and L1. Developer 2 starts L4 meanwhile with what does not depend on the
contract. It adds no roadmap stage.

Today the map appears only after a load's last document. Batches are sealed by an operator or by the loader, and the
loader seals once, at its end (IM-28); the run policy asks for no run on an epoch behind the newest sealed batch
(PL-100), so a load's batches give one run, on its last epoch.

## Design decisions fixed before coding

1. **Automatic sealing (PL-105).** The predicate of 02 §7.3, without a timer: as soon as a corpus's ready, unsealed
   chunks reach `seal.max_chunks` (400, a deployment value) they are sealed as a batch; the rest of a load is sealed
   once the load has ended: none of its documents is being processed, and every title holds a document or a skip
   mark. The seal runs in the transaction that finishes a document, ready or failed, which takes the corpus's seal
   lock before the document's row. The loader still seals what is left at its end. No batch size field on the
   corpus, no `open` batch state, no `seal.max_open_age` timer, no migration, and no switch: the reference corpus is
   imported, not processed, so its batches keep the journal's bounds.
2. **A run on every epoch (PL-106).** PL-100's wait is lifted. The first run follows the first epoch; the existing
   coalescing keeps one run running and one queued on the newest epoch. The map may skip epochs.
3. **The pre-warm on a settled corpus (PL-107).** Only when the run's epoch covers the newest sealed batch and the
   corpus has no `ingestion.process_document` or `ingestion.load_articles` job queued or running. The run's epoch is
   read from its event, a campaign's closing epoch included. All are in the coordinator's schema; the rules gain one
   read. The pre-warm's rule listens to the community passports and to
   the load's new completion event, `ingestion.load.completed.v1`, so it does not depend on which comes first; the
   run's key keeps it to one.
4. **The page seals the rest.** A submission of files has no end the worker can see (an unchanged file stays in its
   earlier submission, a refused one adds no document), so the page (L2) seals the rest as the loader does: once the
   documents of a selection are no longer being processed, it calls `batches:seal`, a role the administrator's token
   holds.
5. **The navigation contract (PL-108).** Developer 1 writes the new navigation operations for L4 and L2 into the
   contract, each marked `x-implemented-in`; Developer 2 reviews that PR. It merges before L4's first PR that adds a
   navigation route; until then Developer 2 merges queries and helpers with unit tests, without public routes.

## Step A. The decisions in the specification (KO-A, one docs PR before any L1 code)

| # | Correction | Files |
|---|---|---|
| PL-105 | Automatic sealing: when the worker evaluates the predicate, its lock order, the end of a load, the client's seal of the rest, the correlation id of a batch; IM-28 settled | 02 §7.3, §7.7; matrix (IM-28) |
| PL-106 | PL-100's wait lifted; a run on every epoch, coalesced | 09 §6.2; 05 §7.1, §12 (A-6); 11 §10; matrix (PL-100) |
| PL-107 | The pre-warm on a settled corpus, the run's epoch read with a campaign's; the load's completion event, its payload and subject; the rule's two events | 01 §8; 09 §6.1; 06 §6.2, §7.3, §7.4; 02 §6.3, §7.7; 10 §5, §5.1, §6.2; 11 §10; `events.schema.json`, `jobs.schema.json`; matrix (PL-99) |

Then: this plan in `docs/plans/`, `AGENTS.md` pointing at it, 12 §2 naming the milestone, the README's status line.

## L0. The navigation contract (KO-B)

Three operations in `docs/ssd/contracts/navigation.openapi.yaml`, each with synthetic example answers and
`x-implemented-in` naming its milestone, listed in `LATER["navigation"]` of `tests/test_openapi.py`:

| Operation | Milestone | Answers |
|---|---|---|
| `GET /v1/corpora/{corpus_id}/nodes/{node_ref}/documents` | L4 | a node's documents by share: the membership weights of a document's current chunks in the node over those of all the node's current chunks (a community or a domain sums its topics); beside it, the share of the document the node takes; the documents that together cover 80 % of the node, a parameter with that default |
| `GET /v1/corpora/{corpus_id}/status/epochs` | L2 | the corpus's epochs, runs and batches, by page |
| `GET /v1/corpora/{corpus_id}/status/entity-types` | L2 | the labels of the bound extractor profile |

A chunk's text in its document is `GET …/chunks/{chunk_id}?context=section`, the version's whole text; L4 adds the
chunk's ordinal and its offsets to that answer, with their code. Current chunks are sealed and not retired, as in
search. Every path sits under a segment the proxy already sends to navigation (`nodes`, `chunks`, `status`), so the
`Caddyfile` does not change. The owner approves the ranking formula and the 80 % default. 07 §6, PL-108, and in chapter
10 the names it lacks.

## L1. Live epochs

| Id | Work package | Builds on |
|---|---|---|
| L1.1 | Automatic sealing in the worker: the seal in the finishing transaction, the seal lock before the document's row, the end of a load, the batches' correlation id; the load's completion event | Step A, L1.2 |
| L1.2 | The run policy without PL-100; the pre-warm on a settled corpus, on the community passports and on the load's end; `Lookups` reads the corpus's open document and load jobs and the run's epoch, a campaign's included; the tests and tools that relied on one run a load | Step A |
| L1.3 | The milestone's gate: on the stack with models, a load of 60 titles gives several epochs and runs, the map before the load ends, one pre-warm; the time to the first epoch and to the first map in `docs/reports/demo-kickoff.md`; 12 §2 | L1.1, L1.2 |

L1.2 comes first: once every epoch asks for a run, no test counts one run a load, and sealing as a load goes (L1.1)
changes none of them. Both update the README.

## Left out of the kick-off on purpose

- The sealing timer (`seal.max_open_age`), a batch size per corpus, the `open` batch state.
- A threshold of changes between runs (`analytics.changed_fraction`) and a limit on pre-warms.
- Sealing after a deletion (the next seal or an operator takes it).
- An index on `documents.submission_id`: not needed. The end of a load is read on each of its documents' finishes from
  the load's titles, through their primary key, so a finish reads as many rows as the load has titles.
- The probes of languages, extractor model and chunk size (L3); the page (L2); navigation to sources (L4).

## Working rules for every PR

- One issue, one branch `kickoff/<id>-<slug>` from `develop`, one PR into `develop`; dependent branches build on
  each other and are rebased after each merge. The owner merges.
- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only
  change. A deviation from a chapter found while coding is fixed in that chapter and recorded in the matrix.
- Every PR gets an independent review before it is opened; its findings applied or declined in the body.

## Verification

- KO-A and KO-B merged; the contract check is green.
- On the stack with models, a load of 60 documents gives several epochs; the map appears after the first run and
  grows after the next ones; exactly one pre-warm.
- The time to the first epoch and to the first map recorded in `docs/reports/demo-kickoff.md`.
- Every PR passed the gate and an independent review; the parity workflow is green.

## Risks

- Runs on every epoch cost analytics time on larger corpora; the coalescing bounds them to one running and one
  queued, and run time on 20 to 40 thousand chunks is not measured yet (L0's timing probe, L6).
- A map that skips epochs may read as uneven growth; the status already shows the epoch the map is on.
- A corpus whose last change seals nothing (a last document that failed after the last seal) gets its pre-warm at
  its next run; a reader's request generates a summary meanwhile.
- Tests and tools that counted one run a load (`tests/test_analytics_levels.py`, `tools/compose/first_run.py`,
  `tools/compose/demo.py`, the comment in `deploy/compose/first_run.yaml`) and those that pin PL-100
  (`services/coordinator/tests/test_rules.py`) change with L1.2.
- A selection of files whose uploads pause for longer than processing, an epoch and a run gets a pre-warm at the
  pause and another at its end, a few dozen requests each (09 §6.1).
