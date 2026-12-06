# Stage 3 gate: entities, the structural layer and the name layer (WP3.12)

Question ([12 Stage 3](../ssd/12-implementation-roadmap.md#stage-3-entities-the-structural-layer-and-the-name-layer-parity)):
do the entity registry, the link-change feed and the structural and name layers grow batch by batch through jobs and
events, equal to the prototype after each of the reference corpus's eight batches? Do epochs join them with the latent
layer? Do the three in-place campaigns keep what they must keep?

## Verdict

**Stage 3 passes its gate.**
- Every acceptance criterion the stage owns has a test:
  [03 §10](../ssd/services/03-entity-ssd.md#10-testing-and-acceptance-criteria) 1 to 5;
  [04 §10](../ssd/services/04-graph-ssd.md#10-testing-and-acceptance-criteria) 2, the 815 of 3, 4 and 5; and
  [09 §11](../ssd/infrastructure/09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) 1 to 5, on the
  entity and structural jobs.
- CI runs those tests from the text-free fixture. The tests that need the reference corpus's texts run locally.
- The reference corpus runs through the Compose project to eight epochs with both layers. Every epoch's latent counts
  equal the image's reference run, and its structural counts equal the prototype's after the same batch. With the
  journal's texts, the last epoch counts the prototype's 815 name-bridging entities.

**The gate found one defect, now fixed.**
- A job's recorded `finished_at` was the start of the transaction in which it completed.
- A resolution and a build complete inside the transaction of their writes, so both read as a few milliseconds.
- Migration 0024 records the completion's own time.

**The stage review found no correctness defect.** Its findings and the over-engineering audit's changed what
[Stage review](#stage-review) lists.

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 03 §10.1 parity: 2,396 entities after the eighth batch; the feed's net `mention` links are the prototype's forms | `tests/test_resolve.py::test_the_reference_corpus_resolves_to_the_fixture_s_entities_and_mention_links` (fixture, CI); `tools/compose/m2.py` through the stack |
| 03 §10.2 no model in CI | the suite runs on the `stub` model or imported mentions; `tests/test_extract.py::test_a_batch_of_imported_texts_completes_without_the_model_and_one_with_a_missing_text_fails_there` |
| 03 §10.3 a second extraction of a batch reports `texts_extracted = 0` | `tests/test_extract.py::test_the_stub_extracts_each_text_of_a_batch_once_with_its_spans_and_a_repeat_extracts_nothing` |
| 03 §10.4 incremental `name` links equal one whole-corpus projection | `tests/test_resolve.py::test_incremental_links_equal_the_projection_of_the_registry_onto_the_current_chunks`, batch by batch on a generated corpus (CI); `::test_the_reference_corpus_s_name_layer_equals_the_prototype_s` (journal, locally) |
| 03 §10.5 retiring a chunk removes exactly its links | the same generated-corpus test, batch by batch |
| 04 §10.2 structural parity after each batch | `tests/test_structural.py::test_the_reference_corpus_builds_to_the_prototype_s_structural_layer_after_every_batch` (counts and digests, fixture, CI); `tools/compose/m2.py` |
| 04 §10.3 the 815 distinct name forms | `tests/test_resolve.py::test_the_reference_corpus_s_name_layer_equals_the_prototype_s` (locally, with the texts). `tools/compose/m2.py` with the journal checks the epoch's `names_bridging`, which counts entities (plan decision 6): 815 too, since no two entities of this corpus share a bridging form. The bridge-expansion half is Stage 4's (WP4.6) |
| 04 §10.4 every epoch satisfies invariant 3 | `tests/test_publish_epoch.py`: eight epochs of both layers whichever applies a batch first; a batch applied early stays out of the earlier epoch |
| 04 §10.5 a `regrow` keeps the latent layer | `tests/test_regrow.py` (counts and digests of centroids, memberships and relations; PL-41 for retired chunks) |
| 09 §11.1 queued jobs run with the scheduler stopped; no trigger lost after a restart | `tests/test_dual_pipeline.py`, first test: the scheduler stops mid-pass, and the queued jobs and later passes finish the run |
| 09 §11.2 completion events in sequence order | the same test: `resolved`, `built` and `published` events in batch order |
| 09 §11.3 a dead ordered job stops later jobs of its key and nothing else | `tests/test_dual_pipeline.py`, second test: batch 2's resolution dies (`profile_mismatch`); batch 3's waits; growth and batch 1's epoch run; another corpus finishes. Campaigns: `tests/test_campaigns.py` |
| 09 §11.4 the progress contract shows a batch's stages | `tests/test_dual_pipeline.py`, first test: each batch lists its extraction, resolution, build and growth as `succeeded` |
| 09 §11.5 a `reresolve` keeps the structural counts | `tests/test_reresolve.py::test_a_reresolve_of_the_reference_corpus_to_its_own_profile_changes_no_link_count_or_edge` (fixture in CI, journal locally): the campaign's job and its closing build on the reference corpus. The job is queued without its campaign, which needs a growth profile and the grown latent layer. The campaign's own path (the hold, the rebinding, its one epoch, the closing) is proven on generated corpora by the other tests of `tests/test_reresolve.py` and by `tests/test_campaigns.py` |
| 09 §11 end-to-end: three batches, each process stopped once, the same final state | `tests/test_dual_pipeline.py`, first test (below) |
| 04 §10 end-to-end: eight batches give eight epochs of cause `batch` | `tools/compose/m2.py` |

## The reference corpus through the stack

`tools/compose/m2.py` does the following on the Compose project:
- binds corpus `dual` to every parity profile;
- imports the recorded mentions with the entity image, then the reference corpus with the ingestion image;
- waits for eight epochs.

The entity worker holds the `stub` model and extracts nothing, since every text has its row. In the run below,
`IG_REFERENCE_JOURNAL` names the journal, so the texts and mentions are the journal's and the name layer exists:

| epoch | concepts | memberships | relations | anchors | singletons | hubs | bridging | attachments | co-mention | names bridging | growth, s | resolution, s | build, s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 102 | 975 | 176 | 428 | 376 | 0 | 52 | 129 | 48 | 85 | 88.4 | 0.2 | 0.8 |
| 2 | 172 | 1,514 | 319 | 627 | 533 | 0 | 94 | 241 | 141 | 143 | 8.2 | 0.2 | 0.7 |
| 3 | 237 | 2,176 | 460 | 875 | 736 | 0 | 139 | 398 | 188 | 231 | 6.9 | 0.3 | 0.9 |
| 4 | 307 | 3,266 | 590 | 1,352 | 1,106 | 0 | 246 | 724 | 515 | 400 | 7.4 | 0.5 | 2.0 |
| 5 | 347 | 4,352 | 649 | 1,702 | 1,344 | 0 | 358 | 1,148 | 883 | 565 | 3.0 | 0.7 | 3.1 |
| 6 | 358 | 4,998 | 674 | 1,893 | 1,499 | 0 | 394 | 1,269 | 947 | 638 | 0.5 | 0.7 | 3.3 |
| 7 | 375 | 5,717 | 713 | 2,144 | 1,673 | 0 | 471 | 1,501 | 1,117 | 736 | 0.5 | 0.8 | 0.3 |
| 8 | 387 | 6,400 | 730 | 2,396 | 1,874 | 0 | 522 | 1,681 | 1,198 | 815 | 0.6 | 0.9 | 0.1 |

- **Comparison.** Every row equals the references: `pinned.json` for the latent counts, and the prototype's
  `entities.json` for the structural counts after the same batch.
- **Relations.** The 730 relations are the image's reference run, carried from M1; the prototype's own environment
  gives 731.
- **Text-free run.** From the fixture, as the parity workflow's `stack` job runs it after `m1.py`, the same table holds
  with no name layer.
- **Memory.** The graph process's peak resident memory is 274 MiB, the entity process's 92 MiB.

**Durations.**
- A resolution takes under a second a batch. Its cost grows with the corpus, because retro-projection tokenises the
  earlier chunks for each new form (plan decision 8).
- A build takes 0.1 to 3.3 s and follows the batch's link changes.
- Growth's first batch is the cold start that M1 measured.
- Before migration 0024 a job's duration left out the transaction of its writes. M1's growth times were therefore short
  by the write of each batch, and a resolution or a build read as milliseconds.

## Resilience

`tests/test_dual_pipeline.py` runs a three-batch corpus with every layer on the real handlers of the coordinator, of
both graph workers and of the entity service, with the `stub` model. Each process is stopped once, each stop
simulated in-process:
- the sealer before its commit;
- the scheduler in the middle of a pass;
- the resolver inside its write transaction;
- the structural build inside its write transaction.

A stop is a `Crash` raised in one thread, so the process's other worker threads go on. The lease of each stopped job is
reclaimed, and the other worker runs it.

The run ends where an undisturbed run ends:
- the latent layer as the engine grows it in memory;
- the links and the structural counters as those of an entity-only twin, run one job at a time;
- each epoch's counters, both layers', as the twin's and the engine's after the same batch.

Batch 3 resolved and built a second time changes no row of the entity, structural or latent tables and adds no event.

## The fresh extraction

[stage3-fresh-extraction.md](stage3-fresh-extraction.md) (WP3.11):
- the service's extractor, run on the reference corpus's texts, gives the cache's forms and labels;
- the five numbers are unchanged;
- parity keeps the imported cache.

## Stage review

An independent read-only review of the whole stage (the diff since M1, which it did not run), and an over-engineering
audit of the same diff. Each premise was checked before anything changed.

**Review.** No must-fix. The reviewer checked how the handlers interleave and found no defect:
- builds run one at a time on their key, and the log row's key fences a second run;
- resolutions run under the corpus's lock and their `applied` marker;
- each handler completes inside the transaction of its writes, so a lost lease rolls its writes back;
- a cancel and a switch job are ordered by the job's row lock;
- the rebinding pass handles the switch event and the epoch's event;
- an epoch is published at the lower marker, with each layer's counters for its batch.

| Finding | Disposition |
|---|---|
| The `reresolve` job's `sequence` was 0, where 10 §5 gives the last batch it replays | fixed: the job takes the corpus's last resolved batch. The campaign tests expect it, and a mutant that sets 0 is killed |
| The word-function tests, ported with the prototype's cases, used real people's and organisations' names | fixed: invented names of the same shapes (a leading article; quotes and a trailing comma; an inner dot; a possessive; an n-gram inside a question), each checked absent from the reference corpus |
| The gate report was missing | does not hold: the report was not yet committed at the commit the review read |
| `m2.py` spoke of 815 bridging name forms but compares `names_bridging`, which counts entities | fixed in the wording of `m2.py` and of this report. The 815 distinct forms of criterion 3 are proven by `test_resolve.py` with the texts |
| Criterion 5 of 09 §11 runs the reference corpus's `reresolve` job without its campaign | kept, and the criteria table says so. The plan's proof for WP3.10 is the job on the reference corpus. A campaign needs the grown latent layer, and its path is proven on generated corpora |
| Criterion 4 of 09 §11 had no assertion for the Stage 3 stages | fixed: the end-to-end test reads each batch's stages from the progress view |
| Nits | fixed: the in-process stop is described as one; the fresh-extraction report no longer describes the host; a campaign test's name says what it checks; the structural build's unlocked state read cites claim rule 1. Not changed: a `regrow` lists its batches from `pipeline.events`, which is safe while no retention exists; a campaign to a profile its worker refuses goes dead and holds the corpus until an operator cancels it, as plan decision 2 has it |

**Over-engineering audit.** Applied, about 90 lines fewer:
- the campaign's completion event is built by the shared `envelope`, not by hand;
- the operations API reads what a campaign rebinds from `scheduler.KINDS`, one map instead of two;
- the entity process picks its extractor profile with `next(...)`; the resolver's `retro_max` is a slice (null slices
  nothing);
- in the tests: one campaign starter, one set-up of the reference corpus, one generated journal, and the shared
  constants and statements defined once; the campaign tests' two workers are held by an `ExitStack`.

Not applied:
- dropping `extraction_failures.attempts` and `last_attempt_at`, and `entity_nodes.status`. They are columns of 03 §5
  and 04 §5 that merged migrations made; a drop takes a new migration and a change to both SSDs, for a few lines;
- the extractor's model map as a single pair: three lines fewer, and every caller changes.

## Carried to the owner

- **Merge order.** PRs #82 (WP3.10) and #83 (WP3.11) come before this one. Both edit adjacent rows of `AGENTS.md`'s
  layout table, so the second to merge needs a rebase.
- **Relations.** 730 against 731 relations on the image, from M1.
- **Stage 4.** The bridge-expansion half of 04 §10.3 is WP4.6's.
