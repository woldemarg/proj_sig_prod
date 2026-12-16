# Demo L4 + L2: navigation to sources and the corpus on the page — implementation plan

## Context

The roadmap to the demonstration gives Developer 2 two milestones, both on the "how the graph is shown" side
(`services/navigation`, `web/`):

| Milestone | Goal | Volume |
|---|---|---|
| L4 | from a domain to a fragment of a document in a few clicks | 1.8 person-weeks |
| L2 | the corpus seen and filled from the page | 1.5 person-weeks |

Developer 1 runs L0 + L1 (milestone "L0+L1 Demo kick-off", epic #207). Its KO-B (#209) writes the four navigation
operations both milestones build on into `docs/ssd/contracts/navigation.openapi.yaml`, marked `x-implemented-in`;
Developer 2 reviews that PR. Until it merges, Developer 2 merges queries and helpers with unit tests, no public routes
(plan `demo-kickoff.md`, decision 5).

**Order: L4 first, then L2.** L4 is step 6 of the scenario, the heart of the demonstration, and the roadmap's
intermediate showing at the end of week 2 is L4 on the 150-article corpus. L4 runs on data that exists today. L2 meets
L1 at the seal of a selection (decision 4 of `demo-kickoff.md`) and its epoch strip only shows growth once L1 is in,
so it goes second.

## Facts measured on the running stack (corpus `demo`: 150 documents, 9,536 chunks, 27 epochs, 486 concepts)

1. **The document view needs no new storage and almost no new read.** Every document version has one section holding
   its full text, and a chunk's `char_start`/`char_end` are offsets in it, for processed documents
   (`ingestion/worker.py`, `SECTION`/`CHUNKS`) and imported ones (`ingestion/journal.py`). `GET /chunks/{id}?context=section`
   already returns that text; only `ordinal`, `char_start` and `char_end` are missing from the `Chunk` answer.
2. **The ranking formula holds for most topics and blurs on the hubs.** Share = membership weights of a document's
   current chunks in the node over those of all the node's current chunks. A chunk belongs to 2.6 concepts on average.

   | documents a concept spans | concepts | mean share of the top document | documents to cover 80 % |
   |---|---|---|---|
   | 1 | 147 | 1.00 | 1 |
   | 2–9 | 240 | 0.44–0.69 | 2–4 |
   | 10–45 | 84 | 0.22–0.36 | 6–11 |
   | 53–145 | 15 | 0.06–0.11 | 27–50 |

   The 15 hubs are the largest circles, the ones a viewer clicks first; the largest domain spans all 150 documents.
   An 80 % cover alone lists 50 documents there, so the read needs a `limit` beside the cover.
3. **A domain's ranking is the heaviest read.** An unoptimised probe over the largest domain (163 concepts, 16,577
   memberships) took 1.5 s; L4.1's statement takes 16–32 ms there, 2 ms on the largest concept and under 0.1 ms on
   a typical one, through the existing indexes. The node's share of each document (the second measure) costs
   170–260 ms more when computed per row from the corpus's memberships, about 85 ms when driven from the document's
   chunks; it waits for #209 to name it.
4. **The epoch strip has its data.** `graph_api.epochs_v1` (epoch, cause, batch, `published_at`),
   `analytics_api.runs_v1` (`based_on_epoch`, `status`, `finished_at`), `ingestion_api.batches_v1`, `navigation.layouts`
   (`built_at`). Navigation lists only three columns of `runs_v1` in `READS`; the view has the rest. No migration.
   Today the corpus has one run for 27 epochs (PL-100), which L1 lifts.
5. **Entity types** are the bound extractor profile's `config.labels` in `pipeline_api.profiles_v1`, already read.
6. **`batches:seal` seals one batch** of at most `seal.max_chunks` a call and answers `204` when nothing is pending: the
   page calls it until `204`.

## Review notes for #209 (KO-B), from the facts above

- R-1. Document view: extend `Chunk` with `ordinal`, `char_start`, `char_end` and reuse `?context=section`, instead of
  `GET /chunks/{chunk_id}/document`. One read fewer; the page asks for the text once per document.
- R-2. Ranking: a `limit` (default 10) beside the cover (default 0.8), and `total` / `truncated` in the answer, so a
  hub's panel says "and 40 more".
- R-3. Ranking: the node's own share of each document (the second measure) needs the document's total weight; name
  both fields so the page can sort by either.
- R-4. Offsets are Unicode code points (Python, PostgreSQL); the contract should say so, since JavaScript strings index
  UTF-16 units.

## Work packages

One issue, one branch `l4l2/<id>-<slug>` from `develop`, one PR into `develop` each; dependent branches build on each
other and are rebased after each merge; the owner merges. L4.0 has no branch: the epic tracks it. This plan enters the
repository with L4.1's PR.

| Id | Work package | Builds on |
|---|---|---|
| L4.0 | UX mock of both milestones as a Claude artifact on contract-shaped data, shown to the owner and the team; the review of #209 with R-1 to R-4. Not in the repository | — |
| L4.1 | `served.DOCUMENTS`: the ranking statement for a concept, a level-1 community (its concepts in the served run) and a level-2 one (its children's concepts); current chunks only (sealed, not retired, as `search.py`); cover and limit; its plan through indexes, timed on the largest domain. Database tests on a synthetic corpus with known shares. No route | — |
| L4.2 | The routes: `GET /nodes/{node_ref}/documents` with its truncation flag, and the second measure if #209 keeps it; the fragment's position on the chunk read (as #209 settles it); out of `LATER`; 07 §6 where the code deviates | #209, L4.1 |
| L4.3 | The panel: the path "Domain → Community → Topic" and level names; children (existing `/children`); sources with shares; fragments with text; the document view with the fragment highlighted and scrolled to, set as text, offsets as code points | L4.2 (built on the contract's examples meanwhile) |
| L4.4 | The top level: communities below a size threshold drawn faded and unlabelled, a constant in `map.mjs`. L4's gate: step 6 of the scenario by hand with screenshots, README, 12 §2 | L4.3 |
| L2.1 | The reads: `GET /status/epochs` (epochs with their batch, runs with their epoch, layouts, by page) and `GET /status/entity-types` | #209 |
| L2.2 | The corpus view: create a corpus (existing `PUT /v1/corpora/{id}`); its documents with state (existing `GET /documents`); a file picker: one submission declaring the count, each file registered by the existing `POST /documents` with an idempotency key, progress polled, then `batches:seal` until `204` once none is processing | — (existing API, with the document list's order, sizes and totals: PL-119); decision 4 with L1.1 |
| L2.3 | The epoch strip and "map at epoch N of M"; entity-type labels. L2's gate: steps 1, 2 and 7 by hand with screenshots, README, 12 §2 | L2.1, L2.2 |

Every page string from a corpus or a model is set as text (11 §6, PL-61). New page code goes to new modules
(`sources.mjs`, `corpus.mjs`) beside `panels.mjs` and `app.mjs`; its pure functions get `tests/web/*.test.mjs`.

## Schedule

| Week | Work |
|---|---|
| 1 | L4.0 (mock, #209 review), L4.1 |
| 2 | L4.2 after #209, L4.3, L4.4; the intermediate showing |
| 3 | L2.1, L2.2 |
| 4 | L2.3; buffer for L1's seal and the review |
| 5 | L6 with Developer 1 |

## Left out on purpose

- Entity type descriptions and editing the list before a corpus (P1).
- Marks of new and grown communities between runs (P1).
- A document's title in search results, deleting a document from the page (P1 trifles; cheap, taken if time is left).
- Server-side prepared sets, folders and URLs through the API, PDF and DOCX (after the demonstration).
- Calibrating the analytics profile: the page threshold stands in for it.

## Risks

- Hub topics rank flat whatever the formula; the limit and a "focus" sort (the node's share of the document) keep the
  panel readable, but the hubs remain the least telling topics to open first.
- The domain read grows with the corpus (16–32 ms on 9,536 chunks); the `ETag` of the basis caches it per browser,
  and a precomputed table is the fallback (it would need a migration, Developer 1's side).
- #209's shape may change on review; L4.1 holds only the statement, so a change costs a route, not a rewrite.
- The page seal and L1.1's worker seal can meet; both take the corpus's seal lock, and a seal with nothing pending
  answers `204`.
- The epoch strip shows one run per load until L1.2 merges.

## Verification

- `scripts/check.py` green on every PR; parity green.
- L4: on the stack with models, from a domain to a highlighted fragment of a source document in at most four clicks;
  a hub's panel lists at most the limit with "N more".
- L2: a corpus created, files added and the strip showing epochs and runs, from the page only, with screenshots.
