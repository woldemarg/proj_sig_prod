# M2 "Prototype parity" — implementation plan (roadmap Stages 3–4)

> M-run removed `tools/compose/m1.py`, `tools/compose/measure.py`, `tools/parity/scale.py` and the report `docs/reports/stage3-structural-parity.md` (PL-103); the history at M-demo's merge (`f95cd48`) keeps them.

## Context

M1 is done: documents enter through the ingestion boundary and the prototype's latent layer grows in PostgreSQL,
batch by batch, equal to the prototype (PRs #23–#47 on `develop`; PR #48 into `main` is open). The roadmap's next
milestone is **M2, prototype parity** (`docs/ssd/12-implementation-roadmap.md` §6): Stages 3 and 4. At the end of M2
the whole dual graph is built incrementally (entities, the structural layer, the name layer, epochs that join both
branches), the three in-place campaigns work, and the prototype's bridge query runs as a service behind the edge and
passes the proposal's Phase 1 retrieval gate. The graph database mirror is then no longer needed.

Owner's choices for this plan (asked 2026-12-06):

- **Models.** The entity extractor model (GLiNER) and Qwen3-Embedding-0.6B may run locally on a single 8 GB GPU. No other
  model runs, and M2 calls no LLM.
- **The Wikipedia measure of the gate (IM-40)** is expansion parity on the reference corpus: for 200 random seed sets
  the service's bridge step returns exactly the prototype's chunks, and with the same base scores the same top 5.
- **"Zero regression" on MuSiQue** is judged as no significant regression: the 95 % paired-bootstrap interval of
  (service − in-process) recall@5 on the 1,600 test questions is not wholly below zero, and `bridge` stays above
  `hybrid`. Everything is tuned on the 1,600 development questions; the test split is run once.
- **Document-level access (C-1)**: not in this version. A role holds for a whole corpus.

Carried from M1 without asking: one GitHub milestone, an epic, one issue and one PR per work package into `develop`;
a stop at each stage gate, where the owner merges `develop` into `main`. No shared environment exists in M2, so the
identity provider (O-5) is not due: the proxy carries fixed development identities, one per role.

Four reviews are applied, and what was done with each finding is at the end: an independent design review of the
draft (14 findings) and the owner's three reviews of 2026-12-06 (M2-F01 to M2-F07; ten points, chiefly on how
events are consumed during a campaign; five guardrails, M2R3-F01 to F05, with the verdict "approved"). Each premise
of the owner's reviews was checked against the code and the specifications before it was applied. In the first,
one does not hold and one part is already done. In the second and the third all hold; two are met by a smaller
means than the one proposed (decision 5; the `ETag` of decision 17).

## What the exploration established

| Fact | Consequence |
|---|---|
| The pure trigger evaluator (`ig_coordinator/rules.py`) already holds the rules for `entity.extract`, `entity.resolve`, `graph.build_structural` and the key join for epochs. The scheduler refuses an event that carries a `campaign_id`; `pipeline.campaigns`, `timers` and `job_type_config` exist and are unused. | Stage 3 adds database mechanics and handlers, not a new trigger table. |
| Roles and empty schemas for `entity` and `navigation` exist; no entity or navigation table, view or OpenAPI file does. `epochs.py` publishes cause `batch` only and checks the latent marker only. | Each service's first migration creates its tables; `navigation.openapi.yaml` is committed before Stage 4 code (PL-08). |
| Once a corpus has a sealed batch, a per-batch profile kind cannot be bound to it. | Parity runs on new corpora that bind `extractor`, `resolution`, `structural` and `growth` before the first seal. The M1 corpus stays latent-only and is a regression case. |
| The prototype's entity code is three small modules (`mentions.py` 111 lines, `graph.py` 172, `query.py` 49) on the standard library, numpy and scipy; only `extract` imports the model. `canon`, `words`, `word_grams` and five patterns are reusable as they are. | Ported once with the prototype's own cases. The whole-corpus build (`EntityGraph.build`, `comention`, `bridges`) becomes the tests' reference implementation. |
| The four structural numbers depend only on which chunk holds which mention form; the 815 also needs chunk texts. | Structural parity runs in CI from a text-free mention fixture. Name parity on the reference corpus runs locally with the texts, as M1's text-dependent tests do. |
| The reference corpus's mention cache is one git-ignored local file of the prototype (319 kB, 3,552 rows for 3,115 chunks: stale rows are never pruned). It is **not** in the saved reference journal. Its key is the first 16 hex digits of the SHA-1 of the chunk text; rows are `[surface, label, score]` without offsets. | Step 0 saves it before anything else. The import maps keys through the stored chunk texts and stores null offsets. |
| Both mention caches (reference corpus and MuSiQue) were written with the same model, seven labels, threshold 0.5 and extractor library 0.2.29. The model revision was not pinned; the locally cached snapshot is one revision. | One extractor profile serves both corpora. It pins that revision. |
| Prototype name layer: the vocabulary is `words(canonical form)` of every form longer than two characters and not numeric; a text holds the vocabulary's forms among its word n-grams (1 to 6 words, never across a line break); a name bridges at degree 2 to 100; names have no co-mention. Several canonical forms can share one `words` form. | Name links attach to every entity that shares the form; "815" counts distinct forms (decision 6). |
| Prototype bridge query: base = dense + 0.1 × min-max(BM25) over all passages; seeds = the base's top 2; candidates = passages sharing with a seed a bridging name the question does not contain; score = base + 0.2 × the best cosine to the residual query `unit(q − (q·s)s)` of a seed; seeds stay first; ties by passage id. Confirmed recall@5 on the 1,600 test questions: 0.603, against 0.585 for the fusion baseline and 0.554 for dense. | The ranking is ported as pure functions and compared with the prototype's on recorded inputs. |
| The MuSiQue evaluation set (31,869 passages, 3,200 questions split 1,600/1,600, 1,024-dimension unit vectors of passages and questions, mentions of every passage, per-question result rows) exists only as git-ignored local files of the prototype. Passages were embedded and extracted as `title`, a line break, `text`. A vector file's name is the hash of its inputs (revision, precision, sequence length, prompt, texts). | Step 0 saves the set and verifies the vector files by recomputing their names. The gate corpus stores one chunk per passage with that two-line text. |
| The prototype has no Wikipedia question set with gold answers. Its Wikipedia track was 200 random cases on the reference corpus: equal candidate sets between two implementations of the expansion. | The owner named the measure (above). |
| The evaluation's BM25 is the prototype's own (k1 1.5, b 0.75, tokens `\w+`, no stop words). PostgreSQL's built-in rank is a cover-density rank without document frequencies. | The largest Stage 4 risk. A spike measures it first, on the development split (WP4.1). |
| The reference corpus's vectors are mean-centred; a query vector cannot be centred the same way at query time. | `POST /search` runs dense and bridge only on an uncentred embedding profile (decision 15). The reference corpus serves the expansion parity, at the SQL level. |
| The gateway already applies the query prefix (`input_type = query`) and lists `navigation` as a caller; its stub serves 384 dimensions only. `ig_ingestion/gateway.py` holds the route check a second caller needs; `ig_ingestion/journal.py` is tied to the parity profiles and their dimension. | The stub learns to replay recorded vectors; the route check moves to `ig_common`; the import takes a profile set. |
| Development host: one 8 GB GPU and limited free disk; no GPU and no texts in CI. | Models run as host processes, one at a time, after a free-memory check; no GPU image is built in M2. |

## Technical baseline (additions to M1's; no ADR is touched)

| Topic | Choice | Why |
|---|---|---|
| Entity service | `services/entity` (`ig_entity`): `mentions.py`, `extract.py`, `resolve.py`, `__main__.py`, `profiles.json`. One container, two worker threads (extractor, resolver). The model is an optional dependency extra with the extractor library pinned to 0.2.29 | 03 §9; 11 §2.1; M1 decision 11 |
| Word forms | `libs/ig_common/forms.py`: `canon`, `words`, `word_grams` and the patterns, the one copy that `entity` and `navigation` import | 07 §7.3: the question is normalised with the same word function, not a copy |
| Graph service | `structural.py` beside `latent.py`; a second worker thread (`graph-structural`), so a build never waits behind a growth | 04 §9 |
| Navigation service | `services/navigation` (`ig_navigation`): `api.py`, `expand.py` (the named SQL statements), `search.py` (pure ranking functions on numpy), `__main__.py` | 07 §5, §9 |
| Queue | `claim_job` is not changed in M2 (decisions 1 and 9) | the campaign design needs no pause; no M2 job type needs a running limit |
| Edge | one Caddy container (`deploy/compose/Caddyfile`): one token per role, identity headers removed and set, routing by sub-resource to the three APIs, its own refusals in the common error format, a request timeout (decision 20) | 11 §2.1, §6; 10 §7, §9 |
| Lexical search | a generated `tsvector` column (configuration `simple`) on `ingestion.chunks` with a GIN index; OR query of the question's words; a BM25 score computed in SQL (O-3, PL-42: the spike found `ts_rank_cd` short), its document frequencies and lengths counted on each call (PL-43) | 02 §6.4; the Stage 0 spike's set-up |
| Dense search | stays the exact scan | the gate must not be confounded by an approximate index; the per-corpus index needs run-time DDL (Stage 5) |
| Model runs | host processes on the GPU, never a second claimant of the Compose project's queue: the service's extraction code as an offline run on the texts (3.11) and a small OpenAI-compatible embeddings server for Qwen3 run from the prototype's environment (`tools/retrieval/embedder.py`); model files are read from local caches, offline | reproduces the stored artefacts' library versions; no image of several gigabytes on the development host's disk |
| Local evidence | two git-ignored folders outside the repository, found through `IG_REFERENCE_JOURNAL` (now with the mention cache) and `IG_RETRIEVAL_DATA` (the MuSiQue set); the prototype through `IG_PROTOTYPE_DIR` | M1's convention |

```text
services/entity/               new: the registry, the mention store, the extractor, the resolver
services/navigation/           new: the read API (no map, no layout)
services/graph/                + structural.py; epochs.py joins both branches; latent.py learns the regrow replay
services/coordinator/          + campaigns in api.py and scheduler.py
services/ingestion/            + DELETE of a document; the lexical index and the real lexical_search_v1 (migration);
                               journal.py takes a profile set
libs/ig_common/                + forms.py; gateway.py (the route check and embeddings client, moved from ingestion)
deploy/compose/                + entity, navigation, proxy; API ports no longer published
tools/parity/                  + subcommands for the structural and name reference capture
tools/retrieval/               new: lexical spike, gate corpus build, harness, embeddings server, report
tools/compose/m2.py            new: the reference corpus through the stack, both layers
fixtures/reference/            + mentions (text-free), per-batch structural reference, 200 seed sets
docs/ssd/contracts/            + navigation.openapi.yaml
docs/plans/, docs/reports/     this plan; stage3-structural-parity, stage3-fresh-extraction, stage4-lexical-spike,
                               m2-prototype-parity
```

## Design decisions fixed before coding

**Campaigns**

1. **A campaign runs on a quiet corpus and holds the corpus's scheduling.** Creation is one coordinator transaction
   under the corpus's scheduler lock and its event lock: it schedules what is still unscheduled, then refuses with
   `conflict` unless the corpus has no unfinished job outside document processing and no open campaign, the
   campaign's kind is bound and its stage has applied a batch (before the first sealed batch `PUT` changes the
   binding, and a campaign would have no job to switch on), and the corpus binds a `growth` profile (a campaign
   ends with an epoch, `graph.publish_epoch` is a job of that kind, and an epoch row names a run: the gate corpus
   of decision 17 takes no campaign); it inserts the campaign and its jobs, which carry `to_profile`. A partial
   unique index allows one open campaign per corpus. **Events are consumed by two reads, and each event by exactly
   one of them.** While a campaign is open, the corpus's pass reads only the rows
   `campaign_id = <the campaign> AND event_seq > campaigns.event_position`, evaluates them, enqueues, and advances
   `event_position` in the pass's transaction; the corpus cursor does not move. While none is open, the pass reads
   above the corpus cursor as today and skips every row that carries a campaign: its campaign's read has consumed
   it. A batch sealed during a campaign therefore stays behind the frozen cursor, is neither lost nor in the
   campaign's way, and gets its jobs after the campaign, under the binding that is then final. No normal job is
   created beside a campaign, and none is superseded or re-profiled. The cursor is the only source of a corpus's
   jobs outside document processing: the scheduler has no reconcile pass (IM-10) and fires no timer in M2, so the
   hold is complete, across a scheduler restart too; a job source added later must honour it. `claim_job` needs no
   pause. ponytail: a campaign delays every stage of its corpus, not only its own; a per-stage pause arrives if a
   long campaign must not delay the other branch.
2. **The switch job's commit is the point of no return, and the binding follows it.** Replays emit nothing, so a
   campaign has an event exactly from the commit of its switch job (decision 3). Until then an operator may cancel:
   `pipeline.cancel_campaign` waits for the corpus's scheduler lock, locks the campaign's jobs, refuses with
   `conflict` if the campaign has an event, and otherwise cancels its unfinished jobs and closes it, binding
   nothing. The lock and the check are separate statements of the function: the check must see what the lock
   waited for, and one statement would read both from the snapshot taken before the wait. Only a completed job stamps its campaign on an event; the event of a dead job belongs to no campaign
   (`fail_job`), so a campaign whose replay died can still be cancelled. A switch job that is running at that
   moment cannot commit: it completes in the transaction of its writes, and `complete_job` refuses a job that is no
   longer `running`, which rolls the switch back (`Task.finish` works so today). The campaign's read rebinds the
   corpus to `to_profile` when it meets the switch event, before it evaluates it, so the rules find `to_profile`
   bound and need no lookup of their own; between the commit and the rebinding nothing else is scheduled and a
   cancel is refused, so no state mixes the two profiles. After the switch a campaign can only complete; its
   remaining jobs can be retried. The jobs made at creation carry `to_profile` while the corpus still binds
   `from_profile`: their worker reads the profile from the registry and checks it against its own stage's state
   (the run being built), never against the corpus's binding. The run that a cancelled `regrow` was building is
   removed by the first job of the next one; no other kind leaves anything behind (decision 5). When the campaign
   is `completed` or `cancelled`, the corpus cursor moves again. After its first sealed batch a corpus changes a
   per-batch profile only by a campaign: `PUT /v1/corpora` refuses it, also for the extractor, resolution and
   structural kinds, which it swaps in place today.
3. **Jobs per kind.** `regrow`: one `graph.grow_latent` per batch that the active run has applied, on the key
   `graph.grow_latent|<corpus>|<campaign>`; the last has `switch = true`. `reresolve`: one `entity.resolve` job of
   scope `corpus` and cause `reresolve` on `entity.resolve|<corpus>|<campaign>`, which is its own switch (decision
   5); a batch scope would make it wait for a predecessor that the key never has (claim rule 3). `restructure`:
   one `graph.build_structural` with cause `threshold_sweep` on the normal key, with the key's highest sequence as
   its sequence and its `through_change_seq`. What follows an event without a batch is of scope `corpus` too: the
   build after a `reresolve`, and the epoch of any cause but `batch`, which takes its key's highest sequence and
   a null `through_batch_seq` that the handler resolves from the markers (`rules.py` builds both so already; the
   contracts allow it only for a consolidation and a sweep). A replay job emits no event and writes no pending
   change, also when it is run again: only a switch job does. A `regrow`'s switch writes `created` for the
   concepts of the run it activates, so a cancelled `regrow` leaves no change of a run that no longer exists for
   the next batch's epoch to file. This holds for the stub handlers of 3.2 too; the stubs of Stage 0 and the growth worker's "applied
   already" path complete with a `batch` event, which would start a batch epoch inside a campaign.
4. **One evaluator, and every campaign ends with its own epoch.** The trigger table evaluates a campaign's events as
   it does any other, with two additions: an event carries its campaign, and every job derived from it carries the
   same one (today `Event` has no such field and `_job` sets none, so a derived job would be a second, normal
   one). The switch event (`latent.grown` with cause `rebuild`, `structural.built` with `threshold_sweep`,
   `resolved` with the new cause `reresolve` and then its `built`) leads through the existing rules to one epoch
   of that cause, a job of the campaign. The rule that started an epoch from the completion event is removed in
   the PR that first lets a campaign event through, or a campaign would get two. The epoch's event is the
   campaign's last: the read that meets it closes the campaign (`completed`, the completion event) in the same
   transaction, and what the rules derive from an epoch event is normal work, not the campaign's (no such rule
   fires before Stage 6). A campaign is `completed` when all its jobs are `succeeded` and its events are read; a
   dead job keeps it open until the job is retried or, before the switch, the campaign is cancelled.
5. **A `reresolve` is one job that replays in its own transaction and applies the net change.** It creates
   temporary copies of `forms` and `links` from the live tables' definitions, dropped at commit (`ON COMMIT DROP`:
   a temporary table otherwise lives as long as the worker's connection, and the next `reresolve` on it would
   meet the old one), runs 03 §7.3 for every resolved
   batch in order, on the corpus as it was at that batch, with the statements of a normal batch pointed at the
   copies (no feed row, no marker, no event), then compares the copy of `links` with `links` and applies the net
   `remove` and `add` rows, appends them to the feed, sets `forms.projectable` and `forms.resolution_profile`
   from the copy, restamps the entities, writes the `applied` row of its idempotency key, without a batch, as
   every resolve job does (03 §7.5), and completes with `entity.batch.resolved.v1` of cause `reresolve`. The
   copies hold one corpus, the live tables all of them: every statement of the comparison and of the change is
   bound to the corpus. The copies vanish with the transaction. There is one resolver and one schema: nothing is staged in a table that a
   migration must keep in step, the live tables never hold a staged row behind a filter, `forms_v1` changes only
   at the commit, and a cancel or a crash leaves nothing to clean. The build that follows moves no batch marker.
   No link is removed and added back; with an unchanged profile the net change is empty. Every M2 resolution
   profile keys entities as `exact` does, so re-keying and merging are not built, and another keying is refused.
   ponytail: one transaction and one lease for the whole replay, not resumable; per-batch jobs with kept staging
   arrive when a corpus is too large for that, with `reextract` (Stage 5).

**Entities and the structural layer**

6. **Entities, forms and the 815.** An entity is a canonical form; its one name form is `words(canonical form)`. A name
   link goes to every entity that shares the form, so such entities have equal name degrees and the expansion
   equals the prototype's. `names_bridging` counts entities; criterion 3 of 04 §10 counts distinct forms (815).
7. **The registry outlives chunks.** A form stays projectable after the last chunk that mentioned it retires.
   Retiring a chunk removes exactly its links (criterion 5 of 03 §10). The equivalence oracle is the projection of
   the registry's forms onto the current chunks, which is the prototype's result wherever nothing has retired.
8. **Projection in M2 is the n-gram intersection with `scan` retro-projection**, and the resolver reads the corpus as
   of its batch (a chunk that a later seal retired is still current for it), so a lagging resolver gives the same
   feed. A chunk links to an entity once per link type: two spans of one chunk that resolve to one entity give one
   mention link, with the higher score. The resolver and the build write in sets (array-bound statements or
   `COPY`), never a statement per row: the gate corpus has ten times the chunks of the reference corpus, and its
   common one-word forms give many times the name links. ponytail: each batch tokenises the earlier chunks once
   for its new forms, linear in the corpus; the automaton and the `lexical` mode arrive with Stage 5's scale gate.
9. **Nothing merges, fires or is limited in M2.** `exact` produces no `merge` change and consolidation has nothing to
   do, so `entity.consolidate`, timer firing, `redirects` and `cooccurrence` arrive with the first profile that
   merges, and the running limits of `claim_job` with the first deployment that runs more extractors than GPUs
   (both Stage 5). `graph.build_structural` fails a `merge` change as not retryable until then.
10. **The structural build is set-based SQL in one transaction, and its log is its marker.** `graph.structural_log`
    has one row per job under the job's idempotency key, as `growth_log` has: its batch (none for another cause),
    its cause and the counters after it. A job whose key is logged completes again with the logged counters and
    writes nothing; any other job runs steps 1 to 6 of 04 §7.3 and writes its row in the same transaction. The
    change offset cannot be the marker, as 04 §7.8 has it: a batch without link changes, a threshold sweep and a
    `reresolve` without a net change all arrive with `through_change_seq` equal to the applied offset, and each
    must still run, once. `current_chunks` and `applied_batch_seq` move only for cause `batch`, and a batch job
    needs its predecessor applied. `entity_comention` carries `corpus_id`, which its contract view already
    publishes, so a corpus's edges are counted and read without a join. An epoch of batch *N* copies the counters
    of batch *N*, as it copies the latent ones from `growth_log`, even when the layer is ahead; an epoch of another
    cause copies the newest. Counter keys are the prototype's (`anchors`, `singleton_anchors`, `hub_anchors`,
    `bridging_anchors`, `attachments`, `comention_edges`) plus `names_bridging`. They are integers of set logic, so
    one reference serves every platform.
11. **CI needs no model and no text.** The extractor has a built-in `stub` model (runs of capitalised words) for
    `dev` and `ci`. The mention fixture is text-free: per chunk, form ordinals with label and score, imported under
    placeholder surfaces. The importer of the prototype's cache format is tested in CI on generated texts.
12. **Model runs are measured, never a gate input.** Parity uses the imported cache; the fresh-extraction report
    states the difference. Each run checks free GPU memory first (at least 6 GB for the extractor at batch 16, else
    batch 8, else stop and report), and the two models never run at once.
13. **Extraction's failure guard has a floor.** A job fails on `failure_ratio` only for a batch of at least 20 texts;
    below that only when every text failed. A text without spans gets an empty mention row, not a failure.

**Retrieval**

14. **Hybrid over a candidate union.** Candidates are the dense top `n` and the lexical top `n`; every candidate gets
    its exact cosine by a keyed vector read. Ties break by `chunk_id`, and the gate corpus is imported in the
    reference's passage-id order so that this is the prototype's tie order. Three details are the spike's to settle
    by measurement, not by argument: whether a chunk outside the lexical list needs its exact lexical score (a keyed
    score function beside the keyed vector read) or may take 0, measured separately for hybrid candidates and for
    bridged chunks, whose base score in the prototype includes the lexical term; whether the min-max needs the true
    minimum or may take 0; and `n`. The prototype's guards are ported with its functions and tested: equal lexical
    scores scale to 0, a zero residual probe stays zero, and a corpus with fewer chunks than seeds has fewer seeds.
15. **Bridge scoring runs in SQL** on the vector extension's inner product: one statement finds the bridged chunks
    and returns their dot products with the query and with the two residual probes. The import asserts unit
    length; a negative bonus is not clamped. When the corpus's embedding profile centres vectors or does not match
    the gateway's route, the status reports `profile_mismatch` and a `hybrid` or `bridge` request is answered by
    `lexical` (`mode_used = lexical`).
16. **The gate has two layers.** (a) The port is exact: the ranking functions equal the prototype's on recorded
    inputs, and the SQL bridge step returns the prototype's candidate sets, for 200 seed sets on the reference
    corpus and for every question's seeds on MuSiQue. Sets carry no float arithmetic; a difference between the
    ranking functions is accepted only where the two swapped scores differ by less than 1e-6 in the prototype's own
    ranking, and each such case is listed. (b) The deployed service, over HTTP through the proxy, on the test split,
    judged by the owner's rule, with a per-question list of differences. Beside the verdict the report gives both
    bounds of the interval, the service's `bridge` minus the in-process `hybrid` (0.585), and whether the
    difference lies inside the prototype's own parity margin of 0.02: a lexical loss that `hybrid` and `bridge`
    share is then visible, although the rule does not test it. The verdict run uses the recorded vectors.
    A second run embeds the questions live with Qwen3; it is reported beside the verdict, and it first checks that
    live and recorded question vectors agree (mean cosine at least 0.999), which is the check of the prefix bytes.
17. **The gate corpus has no latent layer.** It binds chunking, embedding, extractor, resolution and structural
    profiles and no growth profile: growing 31,869 vectors is Stage 5's scale work. It has no epoch: search answers
    with `basis.epoch = null`, and `GET /status` gives a null epoch and a null lag. A response without an epoch
    carries no `ETag`: a validator made of a null basis would stay the same while the structural layer changes.
    ponytail: such a corpus is not cached; a validator from the structural marker needs a contract view and
    arrives if one is ever served to a browser. A small generated corpus with every kind bound covers search with
    an epoch.
18. **Navigation v0 leaves later stages' fields empty.** `parent`, `passport`, `summary` and `run_id` are null;
    relations `BRIDGES` and `PART_OF` are refused with `invalid_request` until Stage 6; readiness checks only the
    views this release reads. The `navigation` role owns no table yet, so no separate read-only role is made.
19. **Deleting a document** marks the version `deleted` and cancels its job through
    `pipeline.cancel_document_job`, the caller-scoped twin of `retry_document_job`, which sets a `queued`,
    `running` or `dead` job `cancelled`, as `cancel_job` does. A running worker re-checks the version under the
    document's lock and stops; its completion is refused as on a lost lease, so the job neither waits for its
    lease to expire nor runs again. A repeated `DELETE` answers 202 again; chunks retire at the next seal.
20. **The edge in Compose.** One development token per role (`admin`, `operator`, `curator`, `reader`), each a fixed
    identity, read from the environment with development defaults as the gateway's tokens are; incoming identity
    headers are removed, and `X-User-Id` and `X-User-Roles` are set. The three APIs share the prefix
    `/v1/corpora/{corpus_id}`, so the route is chosen by the segment after the corpus: `documents`, `submissions`
    and `batches` go to ingestion; `nodes`, `subgraph`, `chunks`, `search` and `status`, with every later
    sub-resource that navigation's contract names (`map`, `health-report`), to navigation; the rest of `/v1/` to
    the coordinator. A segment ends at `/`, at `:` or at the end of the path: the custom verbs (`batches:seal`,
    `documents/{id}:retry`) must match their resource. A test built from the three committed OpenAPI files sends every path and checks
    which service answered. The proxy's own refusals (no token, no route, upstream down, timeout) have the error
    body of 10 §7 and carry `X-Correlation-Id`. The three API ports are no longer published, and every tool runs on
    the host through the proxy. Inside the Compose project the trust boundary is the project: no second listener
    per API. The gate's live-question run uses a Compose override file, which gives the gateway the host's address
    (`host.docker.internal:host-gateway`, which Linux needs) and a route to the embeddings server on the host; the
    base file keeps the stub as the only model server.

## Step 0. Save the evidence (first action after approval)

Copy, into git-ignored local folders outside the prototype, and record SHA-256 sums:

- the reference corpus's mention cache, beside the saved journal;
- the MuSiQue set: passages, questions, mentions, the passage and question vector files, the confirmation record and
  the per-question result rows; and the exact bytes of the query prompt and the embedding settings.

Verify before anything else starts: every one of the 3,115 chunks has a cache row under its key; the 31,869 passage
ids equal the mention ids and the vector rows; each vector file's name equals the hash of its inputs; the vectors are
unit length. Record the prototype's commit and the state of its working tree. Dry-resolve the extractor library and
its dependencies against the workspace's lock, for Linux and for the development host. An off-machine copy is the owner's call.

## Step A. Record the decisions and open the milestone (one docs PR, before any code)

Specification corrections found while planning, recorded in `docs/ssd/traceability-matrix.md` §5 as PL-19 onward.
None changes an ADR's decision. The enum additions rest on IM-44: no release is deployed.

Each row is an edit of the text of the sections it names, not a matrix entry only. Four passages describe the
machine that this plan replaces, and Step A rewrites them whole, so that 3.2 cannot be built from the old text:
09 §6 (the two reads of decision 1); 09 §8, rules 2, 3 and 5 and the `reresolve` and `regrow` rows of its table
(today: a campaign pauses the queued jobs of its stage and they resume at the switch); 04 §7.7 (today: normal
latent jobs wait in the queue, resume at the switch and complete without changes for replayed batches); and the
re-resolution part of 03 §7.4 (today: live forms and links are rewritten batch by batch, and the views mix two
profiles). `paused_job_types` stays in the table, unused, and says so. A contract file that a test compares with
generated output changes in the work package that implements it; Step A names the change. Step A is merged before
any code of 3.2.

| # | Correction | Files |
|---|---|---|
| PL-19 | A campaign runs on a quiet corpus and holds its scheduling: the cursor is the only source of the corpus's jobs (IM-10), and a job source added later honours the hold; events are consumed by two reads, the campaign's position and the corpus cursor, which is frozen while a campaign is open and skips campaign rows otherwise; a campaign needs its kind bound, a batch applied and a `growth` profile; `status` is `running`, `completed` or `cancelled`; one open campaign per corpus; an `operator` starts and cancels it; the completion event's `jobs_dead` is 0; rule 3's per-stage pause and `paused_job_types` are not used (PL-05, PL-12 amended) | 09 §3.2, §6, §8, §9; 04 §7.7; 10 §6.2; coordinator OpenAPI |
| PL-20 | The switch job's commit is the point of no return: `pipeline.cancel_campaign` refuses a campaign that has an event, and a cancelled switch job cannot complete; the scheduler rebinds before it evaluates the switch event; a campaign job's profile is checked against the registry and the stage's own state, not the corpus's binding; after the first sealed batch `PUT /v1/corpora` refuses to change any per-batch kind | 09 §3.1, §6, §8; coordinator OpenAPI |
| PL-21 | Jobs and keys per campaign kind: a `regrow` replays the batches its run has applied, a `reresolve` is one job of scope `corpus`; a replay job emits no event and writes no pending change, also when it is run again, and the switch of a `regrow` writes `created` for its run's concepts; scope `corpus` and a null batch for the `reresolve` job, its `resolved` event and its build, and for an epoch of any cause but `batch`, which takes its key's highest sequence; the sweep's sequence and `through_change_seq` | 01 §8; 03 §6; 04 §7.2, §7.3, §7.5, §7.7; 09 §8; 10 §5, §5.1, §6.2; `jobs.schema.json`, `events.schema.json` |
| PL-22 | Every campaign ends with its own epoch job; a derived job carries its event's campaign; the completion event starts no epoch; the epoch's event closes the campaign, and what follows an epoch is normal work | 01 §8; 09 §6.1, §8 |
| PL-23 | `reresolve` is one job that replays in temporary copies of `forms` and `links` and applies the net change; `forms.projectable` changes at its commit only, and the views never mix two profiles; one link per chunk, entity and link type; cause `reresolve` on the resolve job, on the resolved and built events and on the build job; the job's `applied` row has no batch; the clean-up of 03 §7.4 is the job's | 03 §5, §7.3, §7.4; 04 §7.3; 09 §8; `events.schema.json`, `jobs.schema.json` |
| PL-24 | `graph.structural_log` under the job's idempotency key is the marker of an applied build, since the change offset cannot be; `current_chunks` and the batch marker move only for cause `batch`; `corpus_id` on `entity_comention`; the structural keys of an epoch's `counts`; `epochs.job_id` for causes other than `batch` | 04 §5, §7.3, §7.5, §7.8 |
| PL-25 | Name links per entity sharing a form; what criterion 3 counts; a form outlives its last mention, and the oracle's vocabulary is the registry's; the resolver reads the corpus as of its batch | 03 §5, §7.3, §10; 04 §10 |
| PL-26 | The mention import: source format, key mapping, null offsets, the text-free fixture, the configuration check | 03 §5, §10; 12 Stage 3 |
| PL-27 | `merge`, `entity.consolidate`, timer firing, `redirects`, `cooccurrence` and the running limits arrive in Stage 5; the rows that name them earlier (03 §10 unit, 04 §10 integration, 09 §6 step 5, §6.3, IM-21) say so | 03 §5, §7.4, §10; 04 §7.3, §10; 09 §6 |
| PL-28 | The extractor's `stub` model; the pinned model revision; the offline cache; the failure guard's floor and its error code | 03 §3.1, §7.2, §9; 11 §3 |
| PL-29 | `scan` and the n-gram intersection in Stages 3–4, the automaton and `lexical` mode in Stage 5; the word functions live in the shared library | 03 §7.3, §11; 07 §7.3 |
| PL-30 | The lexical index and query form; dense search stays exact until Stage 5's per-corpus index | 02 §5, §6.4; 12 Stages 4, 5 |
| PL-31 | Hybrid scoring over the candidate union; the lexical score of bridged chunks; tie-breaks, also for a truncated hub; the guards for equal scores, a zero probe and few chunks; bridge scoring in SQL on the inner product | 07 §7.3, §7.4 |
| PL-32 | The gate: the Wikipedia measure (IM-40 closed), the two layers, the owner's rule, development-only tuning | 07 §10; 12 Stage 4 |
| PL-33 | A corpus without a growth profile has no epoch: `basis.epoch` may be null in a read response (the one event that carries a basis keeps an integer), `GET /status` gives a null lag, and such a response carries no `ETag`; centred profiles refuse dense search | 07 §6.1, §7.1, §8; 10 §9; `common.schema.json` |
| PL-34 | Navigation v0's empty fields and refused relations; no separate read-only role before Stage 9 | 07 §5, §6.1, §9 |
| PL-35 | `DELETE`: `cancel_document_job` cancels a queued, running or dead job; a repeat answers 202; a `duplicate` cannot be deleted; a document with a sealed version and a newer one in flight | 02 §6.1, §7.1, §7.4; ingestion OpenAPI |
| PL-36 | The proxy: product, one token and identity per role, routing by sub-resource with custom verbs, its refusals in the common error format, unpublished ports, the Compose trust boundary against 10 §9's listener rule, the override file of the live run, the diagnostics endpoint's contract | 10 §7, §9; 11 §2.1, §4, §6; IM-20 |
| PL-37 | C-1 decided: corpus-level access only in this version | 10 §12; 11 §6; 12 §5; matrix G-01 |

Then: save this plan as `docs/plans/m2-prototype-parity.md`; update `12-implementation-roadmap.md` §5 and §6; run
`node docs/ssd/tools/check-contract-names.mjs`; create the GitHub milestone "M2 Prototype parity", an epic and one
issue per work package below.

## Stage 3. Entities, the structural layer and the name layer

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 3.1 Reference capture | new subcommands of `tools/parity`: read the saved cache and texts and re-verify their checksums; run the prototype's own `EntityGraph.build` after each batch and `EntityGraph.names` in the prototype's environment; write the text-free mention fixture, the per-batch structural counts, digests of incidence and co-mention edges, the 815, and the bridge sets of 200 seeded seed sets | 12 Stage 3 prerequisites; 03 §10; 04 §10 | the capture reproduces the documented numbers after each of the eight batches (2,396 / 522 / 1,874 / 0 / 1,681 / 1,198 at the end) and 815; stale cache rows are counted; no chunk lacks a row |
| 3.2 Scheduler and campaign API (beside 3.3) | one migration: campaign status, the one-open-campaign index, the campaign's event position, `pipeline.cancel_campaign` (the lock and the check as separate statements); the scheduler's two reads (decision 1), the campaign carried from an event to its derived jobs, the rebinding before the switch event is evaluated, `_epoch_after_campaign` removed, completion and `pipeline.campaign.completed.v1`; `POST`, `GET` and cancel of a campaign; the `PUT` refusal for every per-batch kind, with the test that asserts the in-place swap today rewritten in the same PR (decisions 1 to 4); stub handlers of its own for the three kinds and for an epoch of any cause, which emit nothing before a switch (the Stage 0 stubs emit a `batch` event from every job) | 09 §3.1, §3.2, §6, §8, §9; 10 §5; coordinator OpenAPI | evaluator rows for a campaign's events (derived jobs carry the campaign and `to_profile`); creation is refused with unscheduled work, a dead job, an open campaign, an unbound kind, no applied batch or no growth profile; a batch sealed during a campaign gets its jobs only afterwards, under `to_profile` after completion and under `from_profile` after a cancel, and a scheduler restart in between creates no job outside the campaign; with a batch sealed in the middle of the campaign's events (before the switch, and between the switch event and the epoch's), the seal is neither lost nor evaluated early, and the campaign ends with exactly one epoch, of its cause, whose job is the campaign's; a replay job run again starts no epoch; with forced interleavings, a cancel that commits while the switch job runs rolls that job's writes back, and a cancel after the switch job's commit is refused although the scheduler has not read the event yet; a campaign whose replay job is dead can be cancelled, and after its switch only retried; a second open campaign fails at the database; one completion event, with `jobs_dead` 0, after a scheduler stop mid-pass; the generated OpenAPI equals the committed one |
| 3.3 Entity schema, forms, mention store (beside 3.2) | migration: `mentions`, `extraction_failures`, `entities`, `forms`, `link_changes`, `links` (partitioned, one default partition), `applied`, the three `entity_api` views; `ig_common/forms.py` ported with the prototype's cases; the profile set (the parity extractor, `stub`, `exact`); the mention import from the cache and from the fixture; the process skeleton and its Compose service | 03 §3, §5, §6, §9, §11; 10 §2, §8; 11 §5.1 | the grants matrix covers the new schema; view columns; a second import changes nothing; a cache of another configuration is refused; all 3,115 texts have a row; the cache-format importer on generated texts (CI) |
| 3.4 `entity.extract` | steps 1 to 5 of 03 §7.2: missing texts only, portions with a heartbeat, the best span per canonical form, failure rows, the guard of decision 13; the `stub` model; the real model behind the extra (pinned revision, offline cache, device and batch settings, `/ready` after a one-sentence inference) | 03 §3.1, §7.2, §7.5, §9 | criteria 2 and 3 of 03 §10; two concurrent jobs of one batch leave one row per text; a failing text is recorded and the job goes on; a small batch with one failure does not fail the job; a batch whose texts all have rows completes on a worker without the profile's model (so the Compose worker runs the reference corpus from the imported cache), and one with a missing text fails there as `profile_mismatch` |
| 3.5 `entity.resolve` under `exact` | steps 0 to 6 of 03 §7.3 in one transaction: entities and forms, mention links, name links for new chunks, `scan` retro-projection (including a new entity that shares a known form), retirements, the marker; one link per chunk, entity and link type; gapless `change_seq` under the corpus's lock; `links` written with the feed, in sets (decision 8); another keying refused | 03 §3.2, §5, §6, §7.3, §7.5 | criteria 1, 4 and 5 of 03 §10; two spans of a chunk that resolve to one entity give one link with the higher score; incremental equals whole-corpus projection on a generated corpus with planted forms, including a form whose only mention retires and returns (CI), and on the reference corpus (locally, with texts); a resolver that lags a later seal gives the same feed; a crash mid-batch leaves nothing; a repeat returns the stored mark; a missing predecessor is `conflict` |
| 3.6 Structural schema and `graph.build_structural` | migration: `entity_nodes`, `chunk_entities` (partitioned; indexed by entity), `entity_comention` with `corpus_id`, `structural_state`, `structural_log` under the job's key, three `graph_api` views with `specificity`; steps 1 to 6 of 04 §7.3, set-based, with the log as the marker (decision 10); the `absolute` profile (50 / 10 / 100); the `graph-structural` worker thread | 04 §3.2, §5, §6, §7.3, §7.4, §7.8, §9 | criterion 2 of 04 §10 after each batch against the reference; incremental equals a whole-corpus build on the fixture and on a generated corpus whose entities cross each cap in both directions; a batch without link changes still moves the batch marker and the chunk count, once; a job run again writes nothing and answers with its logged counters; a batch whose predecessor is not applied is `conflict`; a retirement removes links and lowers degrees; view columns and grants; unit: the status rule and co-mention derivation |
| 3.7 Epochs join both branches | `publish_epoch` checks both markers, records the structural profile and copies both layers' counters for its batch; epochs of the other causes, with the lower marker and the job id; entity status changes become pending changes | 04 §5, §7.5; 01 §8, §15 invariant 3 | eight epochs with `cause = batch`, with the two events in either order; with batch *N + 1* applied first by either layer, epoch *N* holds nothing of it; an epoch of another cause is published once per job; a latent-only corpus publishes as before; criterion 4 of 04 §10 |
| 3.8 `restructure` | the threshold sweep (steps 3 to 6 under the new profile) and its epoch | 04 §7.3; 09 §8 | a sweep to lower caps, which makes hubs the reference corpus lacks, equals a whole-corpus build under them, and the sweep back equals the original; a sweep that moves no cap changes nothing and is logged once; one epoch of cause `threshold_sweep` each; the next batch applies under the bound profile |
| 3.9 `regrow` | replay jobs on the campaign's key into a `building` run made by the first, without an event or a pending change, also for a batch that the run has applied; the switch on the last, which writes `created` for the run's concepts; the removal of a run left being built, with its rows in `concepts`, `chunk_concepts`, `concept_related` and `growth_log`; the `rebuild` epoch; the retired-to-current ratio metric (IM-38) | 04 §7.7, §7.8; 09 §8; PL-01, PL-13 | criterion 5 of 04 §10, on counts and on digests of centroids, memberships and relations; readers see the active run until the switch; a batch sealed during the campaign grows on the new run after it; a crash at the switch leaves the old run active; a replay job run again completes without an event; a cancelled regrow leaves the corpus as it was: the epoch of the next batch names no concept of the cancelled run; the next regrow removes that run and every row of it |
| 3.10 `reresolve` | the one replay job on temporary copies of `forms` and `links`, the resolver's statements taking their target tables as a parameter; the net change, the closing build and epoch (decision 5) | 03 §5, §7.3, §7.4; 09 §8 | criterion 5 of 09 §11 on the reference corpus: no net link change, equal structural counts and digests, and the closing build, which has nothing to apply, is logged once; on a generated corpus, a `reresolve` to another `max_form_words` equals a fresh build under it, links and `forms_v1` alike, and the way back equals the original; `forms_v1` and `links` do not change before the job commits; a job cancelled or stopped part-way leaves no table and no row; two `reresolve` jobs one after the other on one connection both succeed; another corpus's forms and links are untouched; the job's `applied` row has no batch, and the next normal batch resolves after it; the role may create temporary tables (grants matrix); a seal during the campaign adds no `remove`; no link is added twice without a `remove` |
| 3.11 Fresh extraction (any time after 3.4) | the service's extraction code run offline on the reference corpus's texts on the GPU, with no worker, no queue and no write to the Compose project's database (its own worker has the `stub` model and would claim the job first), compared with the imported cache: forms that differ per chunk and the effect on the five numbers; throughput and peak GPU memory | 12 Stage 3 risks; 03 §9, §10 "Model" | `docs/reports/stage3-fresh-extraction.md`. It reports; it gates nothing |
| 3.12 The gate | the reference corpus through the Compose project to eight epochs with both layers (`tools/compose/m2.py`); the parity workflow's jobs for the structural layer; on the three-batch synthetic corpus with the real handlers and the `stub` model: each process stopped once, a batch applied twice, a dead ordered job; resolver and build durations per batch | 12 Stage 3; 09 §11; 11 §8 | **Stage 3 gate**: 03 §10 (1 to 5); 04 §10 (2, the 815 of 3, 4, 5); criterion 5 of 09 §11; `docs/reports/stage3-structural-parity.md` |

## Stage 4. Read path v0 and the retrieval gate

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 4.1 Lexical spike (beside Stage 3, after Step 0) | the MuSiQue passages in a PostgreSQL instance; the harness's in-process reference from the prototype's own modules; on the **development** split, fusion and bridge with built-in lexical scores over a fixed grid (rank normalisation 0, 1, 2; candidate lists of 100, 200, 500) against the prototype's BM25; the three details of decision 14, the lexical score of bridged chunks among them; the size of the reference's name layer on this corpus (links in all, the largest forms); query time of the lexical search | 12 Stage 4 risks; ADR 0002; O-3 | `docs/reports/stage4-lexical-spike.md`: the reference reproduces 0.603 / 0.585 / 0.554 and the saved per-question rows; per grid point the paired difference to the BM25 bridge, with a zero and with an exact lexical score for bridged chunks. If no point meets the owner's rule on development, the choice between a BM25 score computed in SQL from a per-corpus document-frequency table and an extension (O-3) goes to the owner before 4.4 merges |
| 4.2 Gate corpus (after 3.6) | `journal.py` takes a profile set; `tools/retrieval` builds the gate corpus through the service path: one document and one chunk per passage in the reference's id order, the stored vectors, the stored mentions, eight sealed batches, decision 17 | 12 Stage 4 prerequisites; 02 ING-13 | the corpus's name layer equals the prototype's on the same forms, and its link count equals the one 4.1 reported; resolver and build durations and feed rows per batch at 31,869 chunks, ten times the reference corpus: the first numbers for Stage 5 |
| 4.3 Navigation contract and skeleton | `navigation.openapi.yaml` committed first, later operations marked; `basis.epoch` an integer or null in `common.schema.json`, before any search code (PL-33); the process, settings, roles and the readiness contract check; the route check and embeddings client moved to `ig_common`; the gateway's route and caller for `navigation`; the Compose service | 07 §6, §8, §9; 10 §9, §11; 08 §8 | the generated OpenAPI equals the committed one; a missing view column fails start-up, not a request; ingestion's gateway tests pass on the moved client |
| 4.4 Lexical index and `lexical_search_v1` (after 4.1's report) | migration: the generated column, the index, the function in its real form with the spike's configuration; the keyed score function if the spike asks for it | 02 §5, §6.4; 10 §8 | current chunks only; a retired chunk is not returned; the plan uses the index; scores fall with rank |
| 4.5 Read endpoints | node, neighbours, subgraph, chunk and status; one named statement per relation, the two-hop recursive statement with `UNION`, depth and row limits; reference resolution; truncation of hubs in a fixed order (weight, nulls last, then the neighbour's id); `ETag` and `basis`; the statement timeout | 07 §6.1, §7.1, §7.4, §8; 04 §6 | every statement tested on a fixture database, its plan checked for index use; no answer exceeds `max_nodes` or `max_edges`; a hub is truncated to its heaviest neighbours, ties by id, the same on every call; status of a corpus without a growth profile has a null epoch and lag, and its responses carry no `ETag`; unknown, dormant and redirected references; the two-hop expansion equals the reference's reach set |
| 4.6 Search | `hybrid`, `bridge` and `lexical` (decisions 14, 15); the question's names through the shared word functions and `forms_v1`; the query vector through the gateway with a deadline and the lexical fallback; roles and `via` | 07 §6.1, §6.2, §7.3, §8 | ranking functions equal the prototype's on recorded inputs; **criterion 1 of 07 §10**: for 200 seed sets on the reference corpus the bridge step's chunks equal the reference's (also the second half of criterion 3 of 04 §10); the guards: a question that no chunk matches lexically, a query equal to a seed, a corpus of one chunk; with the gateway stopped search answers with `mode_used = lexical`; a centred profile answers with `mode_used = lexical`; a generated corpus with every kind bound answers with its epoch as basis |
| 4.7 `DELETE` of a document | the operation, its transitions and `cancel_document_job` (decision 19) | 02 ING-11, §6.1, §7.1, §7.4 | delete, seal: the chunks retire, exactly their links are removed, degrees fall, search no longer returns them; a version being processed leaves no chunk, and its job ends `cancelled`, not by an expired lease, and does not run again; a document with a sealed version and a newer one in flight: the newer is `deleted`, its job cancelled and nothing of it is ever sealed, and the older one's chunks retire; a repeat answers 202 |
| 4.8 The edge | the proxy container: role tokens, routes by sub-resource, the common error format (decision 20); in the same PR the API ports are unpublished and every caller moves to the proxy, each reading one base address from the environment: `m1.py`, `e2e.py`, `measure.py`, `m2.py` if it exists by then, the loader's caller and the parity workflow's stack job; the loader stops sending identity headers; the diagnostics endpoint with secrets left out | 11 §2.1, §4, §6, §10; 10 §7, §9; IM-20, IM-30 | no API port is published; a request without a token is refused in the common error format with a correlation id; a forged identity header is replaced; the `reader` token cannot register and the `curator` token cannot seal; every path of the three OpenAPI files reaches its own service, the custom verbs (`batches:seal`) and navigation's later sub-resources among them; one service's gateway token is refused on another's routes; the diagnostics answer holds no secret |
| 4.9 Harness and the gate | the stub's replay of recorded vectors; the harness against the service (recall@5, paired bootstrap of 1,000 resamples with seed 42, per-question differences); `n` and the lexical configuration fixed on development; one run on the test split; the live-question run on the override file of decision 20; search time by phase and one- and two-hop expansion time; a full review and an over-engineering audit of the milestone | 07 §10; 11 §8; 12 Stage 4; matrix E-25 | layer (a) on MuSiQue: the SQL bridge sets equal the reference's for every question. **M2 gate**: criteria 1 and 2 of 07 §10 under the owner's rule, reported with both bounds of the interval, the difference to the in-process `hybrid` and the 0.02 margin (decision 16); `docs/reports/m2-prototype-parity.md`, which also records that no graph database is read any more (E-22) |

Order. Step 0, then Step A, merged before any code of 3.2, then 3.1. Then 3.2 beside 3.3; 3.4 and 3.5 after 3.3;
3.6 after 3.5; 3.7 at once after 3.6; 3.8, 3.9 and 3.10 after 3.2 and 3.7, since the real epoch handler takes
another cause than `batch` only from 3.7; 3.11 any time after 3.4; 3.12 closes the stage. Between 3.6 and 3.7
`publish_epoch` still copies the latent counters only and checks the latent marker only, so no corpus with both
layers runs through the stack in between, and `m2.py` is written after 3.7. Of Stage 4, four work packages need
nothing from the Stage 3 gate and run beside it: 4.1 after Step 0, 4.2 after 3.6 (the gate corpus has no epoch),
4.7 at any time, and 4.8 at any time but as one PR: the ports are never unpublished apart from the move of the
tools. The others follow the gate: 4.3, then 4.4 (after 4.1's report), 4.5 and 4.6, which are developed on the gate
corpus, then 4.9.

If the gate's layer (b) fails while layer (a) holds, the order of remedies is fixed: measure in-process which part
costs recall (the candidate lists alone, the lexical scorer alone); raise `n` on development; then bring the choice
of 4.1 (BM25 in SQL, or an extension) to the owner. Each frozen configuration sees the test split once, and every
test run is reported.

## Existing code each work package builds on

| Work package | Reuse |
|---|---|
| 3.1 | `tools/parity/parity.py` (`capture`, `reference`, `digest`, the prototype import) and `tools/parity/test_parity.py` |
| 3.2 | `tests/pipelinetest.py` (`once`, `Crash`, `until`, `running`), `tests/pgtest.py` (`held`, for forced interleavings), `tests/graphtest.py` (`working`; its `stubs` for normal batches only, never for a campaign's jobs), `tests/test_scheduler.py`, `test_stub_pipeline.py`, `test_operations_api.py`, `test_openapi.py`, `test_database.py` (`routines.sql`, the grants matrix) |
| 3.3–3.5 | `ig_ingestion/journal.py` (`Source`, `load`), `tests/test_journal_import.py` (the skip pattern for local texts), `tests/ingestiontest.py` (`add`, `supersede`, `seal`, `bind_parity`), `ig_common/worker.py` (`Worker`, `Task.finish`, `JobFailed`), the profile registration of `ig_graph/__main__.py` |
| 3.6–3.7 | `tests/graphtest.py` (`write`, `schedule`, `run`, `tables`), `tests/test_publish_epoch.py`, `ig_graph/epochs.py` |
| 3.9, 3.12 | `tests/test_latent_parity.py` (the digests), `tools/compose/m1.py`, `tools/parity/scale.py`, `.github/workflows/parity.yml` |
| Stage 4 | `ig_common/http.py` (`create_app`, `role`, `corpus`, `idempotent`, `migrated`), `ig_ingestion/gateway.py` (`check_route`), `ingestiontest.Gateway` and `client_of`, `ig_llm_gateway/stub.py`, `tools/compose/measure.py` and `e2e.py`, `pipeline.retry_document_job` as the pattern for 4.7 |

## Left out of M2 on purpose

| Item | Arrives with | Why it is safe |
|---|---|---|
| `merge` changes, `entity.consolidate`, timer firing, `redirects`, `cooccurrence`; the `normalised` and `blocked` profiles | Stage 5 | `exact` merges nothing (decision 9); the feed's contract has the operation from the start |
| The running limits in `claim_job` | Stage 5, with the GPU image | one extractor process runs one job at a time; ordered types are serial by key |
| A per-stage pause; campaigns on a busy corpus | when a long campaign must not delay the other branch | decision 1 holds the whole corpus's scheduling; no epoch could be published during a campaign in either design |
| Re-keying and merging entities in a `reresolve`; per-batch `reresolve` jobs with kept staging; `reextract`, `rebuild_corpus` | Stage 5 | every M2 resolution profile keys as `exact`, and a second profile brings both; one job replays the reference corpus in seconds (decision 5); until `reextract` exists a bound extractor profile cannot change after the first seal, which no M2 corpus needs |
| Campaigns and epochs on a corpus without a growth profile | when such a corpus needs one | decision 1 refuses the campaign; only the gate corpus is such a corpus (decision 17) |
| The automaton and the `lexical` retro-projection mode | Stage 5 | decision 8; the equivalence test guards whichever matcher runs |
| The vector index; per-corpus partitions | Stage 5 | exact search answers the gate; the index needs run-time DDL |
| A GPU image of the extractor; the throughput gate | Stage 5 | the model path runs as a host process; no release is deployed (IM-44) |
| A latent layer and epochs for the gate corpus | Stage 5 | decision 17; the bridge query reads no concept |
| The map, layouts, children, summaries, the health report; `BRIDGES` and `PART_OF`; concept redirects | Stages 6 to 9 | decision 18; 12 Stage 9 validates criteria 3 to 5 of 07 §10 |
| A read-only navigation role | Stage 9 | the `navigation` role owns no table before the layouts |
| An identity provider, TLS at the edge, a second listener per API | O-5; the first shared environment | the proxy's fixed identities and tokens are a development setting only (11 §6) |
| Document-level access | not in this version (C-1) | the owner's decision |
| A BM25 extension | not needed: after WP4.1 the owner chose a BM25 score in SQL (O-3, 2026-12-07; PL-42), which WP4.4 builds | the spike measured the built-in rank first |
| Coalesced rules, the bound join, the run policy | Stages 6, 7 | no M2 corpus binds those kinds |
| Re-embedding the passages with a live model | before the first corpus that is not imported (O-2, L-5) | the gate reads the recorded vectors; the live run embeds questions only |

## Working rules for every PR

- Branches `m2/wp<n>-<slug>`, each PR against `develop`; dependent branches are built on each other and rebased after
  each merge; no stacked PR bases. Merged migrations are never edited: a change is a new migration.
- Tests first; a hand-made mutant per new rule, each killed by a failing test. Local gate before a push:
  `scripts/check.py` (lint, types, tests in one process, contracts) and a scan of the branch diff for machine paths
  and wording that is not data-agnostic.
- Per PR, an independent read-only review of the diff. At each stage gate: a full review and an over-engineering
  audit of the stage, fixes, the gate re-run, then a stop for the owner.
- Documents, code, commits, PR titles and bodies in English; issue text in Ukrainian.
- The prototype is read-only and never named by location in the repository; its location, the saved journal and the
  retrieval data reach tools through environment variables. No `.env` is read or printed.
- Only the two approved models run, on the host, one at a time, after a free-memory check. No LLM is called.
- A deviation from an SSD found while coding is fixed in the SSD in the same PR and recorded in the traceability
  matrix. No module grows past 1,000 lines.
- Compose tests use their own project name and ports and are removed with their volumes; the owner's containers and
  checkout are never touched.

## Verification

| Gate | How it is proven |
|---|---|
| Every PR | `uv run --no-sync python scripts/check.py` against a Compose PostgreSQL; `node docs/ssd/tools/check-contract-names.mjs`; CI's gate and parity workflows |
| Stage 3 | the structural parity tests per batch from the text-free fixture (CI) and the name parity and both equivalences with the texts (local); the campaign tests (criterion 5 of 04 §10 and of 09 §11); the resilience run on the synthetic corpus; then `docker compose up --wait`, the import tools, and `tools/compose/m2.py` shows eight epochs whose last `counts` hold 387 concepts and 6,400 memberships beside 2,396 anchors, 522 bridging, 1,681 attachments and 1,198 co-mention edges |
| Stage 4 / M2 | the endpoint and statement tests; the expansion parity on 200 seed sets; the security tests through the proxy; then, on the gate corpus built through the stack, layer (a) on every question, the development runs, and one test run whose paired interval and `bridge` − `hybrid` difference go into the milestone report |

## Risks

| Risk | Handling |
|---|---|
| Built-in full-text search costs more recall than the gate allows | WP4.1 measures it on development before any endpoint exists; the remedies and their order are fixed above; the choice between BM25 in SQL and an extension is the owner's |
| The saved evidence is lost before capture (a clean of the prototype's ignored files removes it) | Step 0 copies and verifies it before any other work |
| The incremental name projection, the least direct port, drifts from the whole-corpus result | the equivalence tests on a generated corpus (CI) and on the reference corpus (local) are its guard; 3.5 is not merged without both |
| A campaign is left half-done or meets normal work | it starts only on a quiet corpus and nothing else is scheduled beside it; each event is consumed by exactly one of two reads, so a seal during a campaign is neither lost nor in its way; one open campaign per corpus is a database constraint; before its switch job commits it can be cancelled with nothing to undo, after that only completed, and the two cannot interleave (decision 2); 3.2 proves this on stub handlers, with forced interleavings, before any real handler exists |
| The resolver or the build is too slow at 31,869 chunks, whose name layer is many times the reference's | set-based SQL and set-based writes; 4.1 counts the name layer from the reference before anything is imported; 4.2 measures the service right after 3.6, long before the gate; workers set no statement timeout, and a slow batch keeps its lease by the background heartbeat; the bound is Stage 5's gate, not M2's |
| A fresh extraction differs from the cache | parity does not depend on it (decision 12); the report states the difference and its effect on the five numbers |
| The extractor library does not resolve with the pinned numeric stack | Step 0's dry resolve finds it first; the fallback for 3.11 is the prototype's own environment, as M1's reference run used |
| GPU memory or disk runs out | one model at a time after a free-memory check; no GPU image; evaluation data is a few hundred megabytes |
| The service's arithmetic differs from the prototype's in the last bits | layer (a) compares sets and same-machine functions; layer (b) is a statistic on 1,600 questions with every per-question difference listed (decision 16) |
| Contracts fixed too early | additive change only (10 §10); deviations are corrected in the SSD in the same PR |

## Open for the owner (not blocking)

- Items carried from M1: 730 against 731 relations on the image; no worker checks the migration ledger before it
  claims; the sealing predicate of 02 §7.3 is not evaluated. The last one does not block a corpus larger than one
  batch: the loader already seals until nothing is pending (`ig_ingestion/loader.py`).

## Owner's review of 2026-12-06: dispositions

Each premise was checked first; the middle column names where.

| Finding | Checked against | Disposition |
|---|---|---|
| M2-F01 The scheduler's reconcile pass enqueues normal jobs beside an open campaign | `ig_coordinator/scheduler.py`, 09 §6, IM-10, matrix R-08: there is no reconcile pass; the cursor is the only source of a corpus's jobs outside document processing | the premise does not hold, so nothing is skipped or disabled. Kept from it: the invariant is written into PL-19 (a later job source honours the hold), and 3.2 proves that a seal and a scheduler restart during a campaign create no job outside it |
| M2-F02 A cancel can race the switch; a campaign without batches never switches; which binding a worker checks | `complete_job` and `Task.finish` (a job that is no longer `running` cannot complete, and its transaction rolls back), `cancel_job` (refuses ordered jobs), `latent.py` (compares the job's profile with the run's) | accepted. The point of no return is the switch job's commit, not the scheduler's read; `pipeline.cancel_campaign` under the scheduler lock and the jobs' row locks; the running-switch case is closed by `complete_job` as it is, and is now tested; no campaign without a bound kind and an applied batch; the profile check is against the registry and the stage's state (decisions 1, 2; PL-19, PL-20; 3.2) |
| M2-F03 The change offset cannot mark an applied build | 04 §7.3 step 6, §7.8; 10 §8 (`entity_comention_v1` publishes `corpus_id`) | accepted: the log under the job's idempotency key is the marker; the chunk count and the batch marker move for cause `batch` only; `corpus_id` on `entity_comention` (decision 10; PL-24; 3.6, 3.8, 3.10) |
| M2-F04 One identity cannot prove a refusal by role; shared path prefix; the proxy's error bodies; the gateway's way to a model on the host | `ig_common/http.py` (`X-User-Id`, `X-User-Roles`), the paths of the three OpenAPI files, the networks of `compose.yaml` | accepted: a token per role, routes by sub-resource with a test built from the contracts, the common error format; the host route is an override file for the live run, and the base file is unchanged (decision 20; PL-36; 4.8, 4.9) |
| M2-F05 A `reresolve` must stage which forms are projectable; two spans of a chunk can resolve to one entity | 03 §5, §6 (`forms.projectable`; `forms_v1` publishes projectable forms only) | accepted: the replay does not touch the live `forms`, and `projectable` is set at the switch; one link per chunk, entity and link type (decisions 5, 8; PL-23; 3.5, 3.10). The means changed with point 5 of the second review: temporary copies in one job, not staging tables |
| M2-F06 A zero lexical score penalises bridged chunks; scaling and probe guards; the volume of name links on the gate corpus | the prototype's `minmax` (equal scores give 0) and `unit` (a zero vector stays zero); `sealing.seal` (the import cuts its own batches) | accepted: the spike measures bridged chunks with a zero and with an exact lexical score; the guards are ported and tested; set-based writes; the name layer is counted from the reference first (decisions 8, 14; PL-31; 3.5, 4.1, 4.2, 4.6) |
| M2-F07 What the gate report shows; where a null epoch is specified; the tie-break of a truncated hub; deleting a document with two versions; the loader's sealing; the two open items | `common.schema.json` (`basis` requires an integer epoch), 10 §9, 02 §7.3 and §7.4, `sealing.py`, `loader.py` | accepted but for one part, which is done already: the loader loops the seal until nothing is pending. The owner's gate rule stays as chosen, and the report adds both bounds, the difference to the in-process `hybrid` and the 0.02 margin (decision 16; PL-33, PL-35; 4.5, 4.7, 4.9); the two open items are settled as the review says |

## Owner's second review of 2026-12-06: dispositions

All ten premises hold in the code. Nine are applied as proposed; point 5 is met by a smaller means.

| Point | Checked against | Disposition |
|---|---|---|
| 1 A held cursor cannot both skip seals and read later campaign events | `scheduler.py` (one cursor, read in `event_seq` order; a campaign row is refused today) | accepted: one consumer model, two reads, each event consumed by exactly one (decision 1; PL-19); 3.2 proves it with a seal in the middle of a campaign's events, a restart, completion against cancel, and exactly one epoch |
| 2 Stubs and the "applied already" path emit a `batch` event from every replay | `tests/graphtest.py` (`stubs`), `latent.py` (the applied-already completion), `rules.py` (`_epoch_after_latent`), `epochs.py` (refuses another cause) | accepted: a replay job emits nothing, also when run again; 3.2 has stubs of its own; `_epoch_after_campaign` goes in the PR that lets a campaign event through; the real switch handlers follow 3.7 (decisions 3, 4; 3.2, 3.9; the order) |
| 3 Step A must rewrite the text that describes the other machine | 04 §7.7, 09 §8 rules 2, 3, 5, 03 §7.4 | accepted: Step A rewrites the four passages whole and is merged before 3.2's code |
| 4 Unpublished ports break the host tools | `tools/compose/m1.py`, `e2e.py`, `measure.py`, `compose.yaml` | accepted: 4.8 is one PR that unpublishes the ports and moves every caller |
| 5 Staging twins are a second schema and a second write path | 03 §5, §7.4; `Task.finish` and `epochs.py` (a handler's own transaction around its completion) | accepted in its aim, by another means: one job that replays in temporary copies inside its transaction. A `campaign_id` column would put staged rows into the live tables behind a filter that every read must carry, widen their keys and still need a clean-up after a cancel; the copies need none of it and no table at all. The price is a replay that is not resumable, marked in decision 5 |
| 6 Derived campaign jobs take the old binding and no campaign; no epoch without a growth profile | `rules.py` (`Event`, `_job`, `evaluate`; `graph.publish_epoch` is of kind `growth`), migration 0015 (`epochs.growth_run` is not null) | accepted: an event and its derived jobs carry the campaign; the rebinding precedes the evaluation of the switch event; a corpus without a growth profile takes no campaign (decisions 1, 2, 4) |
| 7 The host extractor and the Compose worker compete for `entity.extract` | `claim_job` (no running limit), the planned Compose service | accepted: 3.11 is an offline run; no second claimant ever works the Compose project's queue; a worker without the profile's model completes a batch whose texts all have rows and fails one with a missing text (3.4, 3.11) |
| 8 `PUT` swaps a per-batch kind in place, and a test asserts it | `api.py` (`PER_BATCH`, the growth-only refusal), `test_operations_api.py` | accepted: the refusal and the rewritten test are one PR, 3.2 |
| 9 Epochs between 3.6 and 3.7 would carry latent counters only | `epochs.py`, `test_rules.py` | accepted: 3.7 follows at once; no corpus with both layers runs in between |
| 10 `basis.epoch` is required as an integer | `common.schema.json` | accepted: changed in 4.3, before search |

## Owner's third review of 2026-12-06 (guardrails): dispositions

| Guardrail | Checked against | Disposition |
|---|---|---|
| M2R3-F01 The one-job `reresolve` needs scope `corpus` and matching contracts | `claim_job` rule 3 (a batch job waits for its predecessor on the key); `rules.py` (`_build_structural`, `_epoch_after_change` build corpus-scoped jobs already); 03 §5, §7.3, §7.5 (`applied` by idempotency key) | accepted: scope `corpus` and cause `reresolve`, no `switch` flag; the contracts of the job, its event, the build and a corpus-scoped epoch in PL-21; the job writes its `applied` row. The reason given for that row (a retry after the commit) cannot occur, since a job completes in the transaction of its writes; it is written because every resolve job has one (decisions 3, 5; PL-21, PL-23; 3.10) |
| M2R3-F02 A cancelled `regrow` leaves pending changes of its run | migration 0015 (`pending_changes` has no run in its key), `latent.py` (the batch writes include pending changes) | accepted: a replay writes none, the switch writes `created` for the run it activates, and removing a run being built removes all its rows (decision 3; PL-21; 3.9) |
| M2R3-F03 A temporary table outlives the transaction; the live tables hold every corpus | the worker keeps one connection (`Worker`) | accepted: `ON COMMIT DROP`; every statement on the live tables is bound to the corpus (decision 5; 3.10) |
| M2R3-F04 `cancel_campaign` in one statement reads a snapshot from before its wait; `cancel_document_job` and a running job | `cancel_job` (cancels `queued`, `running` and `dead`), `complete_job` | accepted: lock and check are separate statements; `cancel_document_job` cancels a queued, running or dead job (decisions 2, 19; PL-35; 3.2, 4.7) |
| M2R3-F05 Custom verbs and later sub-resources in the proxy's routes; the `ETag` of a null epoch | the paths of the OpenAPI files (`batches:seal`, `documents/{id}:retry`, `events:stream`, `analytics:run`); 07 §6.1 | accepted for the routes (decision 20; 4.8). The `ETag` by a smaller means: a response without an epoch carries none. A validator from the structural marker would need a contract view that nothing else reads, and the newest sealed batch would be wrong between a seal and its build (decision 17; PL-33; 4.5) |

## Independent design review of 2026-12-06: dispositions

| # | Finding | Disposition |
|---|---|---|
| 1 | An "idle stage" check on jobs misses unscheduled events, so a replayed batch could still get a normal job | accepted, mechanism changed: creation schedules what is unscheduled and needs a quiet corpus; replays cover what the stage has applied (decisions 1, 3) |
| 2 | Nothing prevents two campaigns on one corpus; `PUT` can still change a per-batch profile in place | accepted: the one-open-campaign index; the `PUT` refusal (decisions 1, 2) |
| 3 | A dead campaign job has no exit once the corpus is rebound | accepted: the binding follows the switch; cancel before it; profile checked before any write (decision 2) |
| 4 | Pending changes of a regrow leak into batch epochs published mid-campaign | closed by decision 1: no batch epoch is scheduled during a campaign; the `rebuild` epoch files the new run's concepts |
| 5 | `reresolve`: the swap must be DML; forms flip under readers; chunks must be read as of the batch; the acceptance never runs the difference; three enums widen | accepted (decision 5; 3.10's second proof; PL-23 under IM-44) |
| 6 | The closing build is safe; a campaign's epoch event must reach the normal rules; the sweep needs caps that make hubs | accepted (decision 4; 3.8's proof) |
| 7 | The deferrals contradict four specification rows; the running limits are undecided | accepted: PL-27 names the rows; the limits are deferred explicitly (decision 9) |
| 8 | The structural counters of a batch need no per-job result | accepted in part: the table stays, so that epochs do not depend on event retention, without the result column (decision 10) |
| 9 | A form that outlives its last mention contradicts "for any corpus state" | accepted: PL-25 states the oracle; 3.5 retires and returns a mention |
| 10 | A lexical score of 0 outside the list, and a minimum of 0, are unproven where the bridge acts | accepted: both are spike variants; BM25 in SQL joins the remedies (decision 14; 4.1) |
| 11 | Renormalising distances and `chunk_id` ties make exact comparison ill-defined | accepted: inner product, unit length asserted, import in id order, per-question differences (decisions 14 to 16) |
| 12 | The import is tied to the parity profiles; no corpus has both search and an epoch; the replay proves plumbing only; the fixture bypasses the cache format | accepted (4.2; decision 17; the live run's vector check; decision 11) |
| 13 | The gate's Wikipedia measure is unnamed | closed by the owner's choice |
| 14 | Use `cancel_document_job`; record the listener deviation; in-container tools bypass the proxy; the word functions belong in the shared library; resolve the model's dependencies first | accepted (decisions 19, 20; the baseline; Step 0) |
