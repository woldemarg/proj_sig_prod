# M-demo "Upload to map" — implementation plan (roadmap Stages 6, 7, 9, 8)

> M-run removed `tools/parity/scale.py` (PL-103); the history at M-demo's merge (`f95cd48`) keeps it.

## Context

M1 and M2 are done: documents enter through the ingestion boundary, the dual graph (latent, structural and name
layers) grows batch by batch in PostgreSQL equal to the prototype, and the prototype's bridge query runs as a service
behind the edge and passed the M2 retrieval gate (PR #94, merged). The roadmap's next milestone by number is M3,
scale (Stage 5). The owner chose another order (2026-12-07): **the end-to-end path first, scaling mechanics later**.
That is the roadmap's M-demo path (`docs/ssd/12-implementation-roadmap.md` §2): Stages 6, 7, 9 and 8 on top of M2,
with Stage 5 skipped. At its end a person uploads documents and opens a map of them in a browser: communities in two
levels above the concepts, every node described without an LLM, a summary per node from a chat model, search, and the
way from a node down to its chunks and across by an entity. No scale gate is claimed.

Owner's choices for this plan (asked 2026-12-07):

- **Scope and order.** Stages 6 (communities), 7 (passports and reconciliation), 8 (summaries) and 9 (the map).
  Stage 5 comes after this milestone.
- **ADR 0009.** The brief's "Model Relationship and Reconciliation" component is the description service (reading C).
  Step A records the answer in the ADR; Stage 7 is no longer blocked.
- **Chat model.** Claude Haiku through the Anthropic API, configured as the reference project serves its models: a
  provider block of environment variables in `.env`, documented in a committed sample file. The owner supplies the
  key. Summary contexts (chunk text) therefore leave the deployment for a hosted provider: L-2 and L-5 are decided
  for chat. Embeddings and entity extraction stay local.
- **Corpora.** The stage gates run on the reference corpus from its recorded vectors and mentions. One demonstration
  run then uploads the same articles through the edge, embedded live by Qwen3-Embedding-0.6B and extracted by GLiNER
  on the host's GPU, one model at a time as in M2. It is reported and gates nothing.
- **Map renderer.** Canvas 2D in plain static files, no build step and no dependency (N-2 for this version).
- **Communities.** An uncalibrated demo profile. The calibration study and the wanted level sizes wait for Stage 5,
  where a corpus large enough to calibrate on exists. The external review below showed that the specification's own
  demo values (one term, both resolutions 1) give a fragmented top level and a second level equal to the first, so
  the profile starts from other values and the owner picks the default at the Stage 6 gate (decision 9).

Carried from M2 without asking: one GitHub milestone, an epic, one issue and one PR per work package into `develop`;
a stop at each stage gate, where the owner merges `develop` into `main`; development identities at the proxy (O-5 is
not due without a shared environment); corpus-level access only (C-1).

The draft of this plan was read by two independent reviewers against the code and the specifications, and then three
external architecture reviews, passed on by the owner, were judged finding by finding against the repository. The
second and the third end in "approved with conditions". Step A must land before any service code, because until then
the specifications and both READMEs describe another next milestone and a demo profile that cannot draw a map. A load
with a paid model bound must be one run, so the analytics process is held until the load's last epoch (decisions 26,
30). And the demo profile sets the lineage thresholds, so that a merge or a split names its successors (decisions 8,
9). What was done with each finding is in the review sections near the end.

## What the exploration established

| Fact | Consequence |
|---|---|
| The trigger table (`ig_coordinator/rules.py`) already holds every rule of the four stages: the coalesced epoch rules, the run policy (`run_due`, one epoch), the bound join in both orders, and layout and pre-warm after community passports. `tests/test_rules.py` covers them. | The coordinator gains mechanics, not rules. |
| The scheduler refuses the `Raise` of a coalesced job (`NotImplementedError`), and `PUT /v1/corpora` refuses to bind `analytics` and `passport` (IM-17). `POST …/analytics:run` is in the contract and not in the code. | WP6.2 and WP7.1 lift these, each with the stage that runs the kind. |
| The journal import seals its eight batches in one loop, and growth and epoch publication share one worker that takes the oldest job first. | The eight epochs arrive together and one coalesced run covers them. A gate asks for a run on the last epoch, and a per-batch measurement drives one job at a time (PL-53). |
| The join drops a run that completes before the concept passports reach its epoch, and later enqueues only the newest run. | A run can go without a community-passport job; what its lineage retired is closed set-based by the next job (decision 14). |
| An epoch is published as soon as both layers have applied its batch, and a pre-warm follows every community-passports event; that job is not coalesced (`rules.py`). In the live upload the latent layer finishes every batch while the entity process is stopped. | Once the entity process is back, epochs come one at a time, each with a run, a layout and a pre-warm. A load with a paid model bound, and each part of the live upload, holds the analytics process until its last epoch; the coordinator raises the one queued run meanwhile (decisions 26, 30). |
| Roles, schemas and grants for `analytics`, `description` and `navigation` exist since migration 0001; the three schemas hold no table, view or function. `credentials.sql` and Compose know neither `analytics` nor `description`. Job types, their configuration rows, the event and job schemas and the campaign kinds exist. | Each service's first migration creates its tables and contract views; `tests/test_database.py` checks them against 10 §8 as it does today. |
| `graph.concept_redirects` and its view are in the catalogue and were never created (IM-37: "arrives with its first reader, Stage 6"). No merge or split of concepts is written before consolidation is enabled: its campaign arrives with Stage 5, and 12 Stage 10 enables it or defers it. | WP6.3 creates the table and the view, empty; tests plant rows. |
| 05 §6 lets analytics read `concept_redirects_v1` and `entity_comention_v1`; 10 §8 does not list it as their consumer, and lists it for `epoch_changes_v1`, which 05 never reads. `communities_v1` has no chunk count, which the map's circle sizes need. | Step A makes the catalogue the truth (PL-52); the grants need no change, since readers are granted per contract schema. |
| No community-detection library is locked. The specification requires four properties together: connected communities, a resolution parameter, a start from a given partition, a fixed seed (A-3). | WP6.1 checks the candidates before any analytics code; the licence is part of the check. |
| 05 §3.1's demo values set the entity weight to 0 and both resolutions to 1. The supergraph is then the related-pairs graph alone, a community must be connected, and a detection is already stable against merging its own communities. | Each component, an isolated concept included, would be a community of its own at both levels, and level 2 would repeat level 1. The demo profile starts from a positive entity weight and a lower level-2 resolution (decision 9, PL-54). |
| The latent layer applies batch N+1 before epoch N is published. `concepts_v1`, `chunk_concepts_v1` and `chunks_v1` carry the batch that made each row, and `epochs_v1` the batch an epoch reaches. | The export and the concept refresh leave out what is newer than their epoch's batch (decisions 5, 13). |
| `summaries` has no change stamp and `summaries_v1` publishes only `generated_at`; a rebound `summary` profile changes a row's state in the view without touching the row. | `updated_at` on the row and in the view; the validator also takes the bound profiles and the row counts (decisions 15, 25). |
| The roadmap's M-demo row names "the reference corpus, or 100 to 200 articles through the loader". The README says `events:stream` shows state; the coordinator serves `/events` only. | The live run takes any titles file and uploads it in two parts; a larger list is proposed in WP9.7 (decision 30). Step A corrects the README's line. |
| The prototype has health markers for the structural layer (05 §10 criterion 5 cites clustering 0.49; modularity by networkx's Louvain on the co-mention graph, seed 42) and no communities, passports, summaries or map. The repository holds no health reference. | One capture in the prototype's interpreter gives the health reference. Everything else in the four stages is new: its gates are the specifications' own criteria, not parity. |
| Passport terms need chunk text; the committed fixture is text-free. No chunk has a language: ingestion writes none. | As in M2: generated texts in CI, the reference corpus's texts locally through `IG_REFERENCE_JOURNAL`. The passport profile names the stop-word list of a chunk without a language. |
| 07 lets community details, children and `PART_OF` read the served run (`served.run_id`), which the layout worker of Stage 9 sets; its contract marks those operations "Stage 6". | The navigation operations of communities are built in Stage 9, with `served` (PL-59). Stages 6 and 7 are proven on the contract views and through the operations API. |
| The roadmap: "the map does not wait for Stage 8". | Stage 9 is built before Stage 8: the map is usable with passports alone, and the part that calls a paid model comes last, onto a working map. |
| The gateway serves embeddings only: `Route.capability` is `Literal["embeddings"]`, the stub has no chat, `ig_common.http.STATUS` lacks `content_rejected`, the callers of `gateway.json` lack `description`. 08 §3 reduced the backend types "to one type at first: an OpenAI-compatible HTTP endpoint" and keeps "a backend is one adapter". | Stage 8 adds chat with a second backend type for the Anthropic API (PL-62). The gateway's own contract (`/v1/chat/completions`, OpenAI chunk shape) does not change. |
| The provider's SDK is built on another HTTP library than the gateway's client, whose test seam is a transport of its own library. The gateway probes each route once at start and holds `/ready`, which ingestion waits for. No event-stream code exists in the repository. The shared app drops every `422` from a generated OpenAPI document. | The chat adapter owns its client and is tested over a socket; a chat route has no probe; WP8.2 writes the first streaming code; a declared `422` is kept (decisions 21, 22). |
| Claude Haiku 5.5 (`claude-haiku-5-5`): thinking is adaptive and on by default and counts toward `max_tokens`; `disabled` is accepted up to effort `high`; a sampling parameter with a non-default value is refused; a declined request answers 200 with `stop_reason = refusal` and has no server-side fallback; an assistant prefill is refused. | The adapter sends no `temperature`, sets `effort` and `thinking` from the route, and maps a refusal to `content_rejected`. |
| The reference project configures a provider by a block of variables (base address, key, model name, timeouts) in `.env`, with a committed sample. This repository ignores `.env` and `.env.*`. | The sample is committed as `env.sample` (no leading dot); the routes file names variables as `${NAME}` (decision 27). |
| `entity.mentions` is keyed by text hash and extractor profile, without a corpus, and `ig_entity.mentions.load` imports rows made elsewhere. An extraction job whose texts all have rows completes on a worker without the model. The gate's Qwen3 route and the host's embeddings server exist (`gateway.live.json`, `tools/retrieval/embedder.py`). | The live upload needs no GPU image: the ingestion worker embeds through the existing live route, and the host extracts while the stack's entity process is stopped (decision 30). It runs in its own Compose project, so no recorded mention answers for it. |
| The parity embedding profile centres vectors and cannot embed live (02 §3.2, O-2). The parity growth profile holds several cosine-scale values that belong to those centred 384-dimension vectors, not one threshold. | The live corpus binds the Qwen3 embedding profile without centring and a growth profile fitted to Qwen3 vectors by a one-axis sweep (WP9.7). |
| No web code exists. The proxy refuses an anonymous request before any route and serves no file. `Caddyfile` already routes `map` and `health-report` to navigation. | Stage 9 adds a route for the application's files and the application; Node is used for tests only, as it is for the contract check. |
| Host: one 8 GB GPU, 14 and 28 GB of free disk on its two drives, no GPU and no texts in CI. | Two small CPU images are added; models run as host processes, one at a time, after a free-memory check. |

## Technical baseline (additions to M2's)

| Topic | Choice | Why |
|---|---|---|
| Analytics service | `services/analytics` (`ig_analytics`): `export.py` (the named statements of the one consistent read), `supergraph.py` (weights), `detect.py` (the library behind one function, both levels), `lineage.py`, `health.py`, `run.py` (the job handler), `__main__.py`, `profiles.json`. One CPU container with a memory limit, one worker | 05 §4, §9; 11 §2.1 |
| Detection library | chosen by WP6.1 from three candidates, in this order: `graspologic-native` (permissive licence), `igraph`'s own Leiden, `leidenalg` (both copyleft). The check proves the four properties of A-3 on planted graphs. networkx, already locked, for the health markers (the co-mention graph's modularity as the prototype computes it), never for detection | ADR 0006: "the library check remains a prerequisite of Stage 6"; 05 §3 |
| Description service | `services/description` (`ig_description`): `terms.py`, `passport.py` (entities, representative chunks, the member sketch), `concepts.py` and `communities.py` (the two refresh handlers and their reconciliation tables); from Stage 8 `api.py`, `generate.py`, `prewarm.py`. One container: a worker thread and the HTTP listener, as ingestion runs | 06 §9; 11 §2.1 |
| Passport arithmetic | numpy for the representative chunks; the shared word function (`ig_common.forms.words`, `word_grams`) for terms; stop words as profile data | 06 §3.1; no new dependency |
| Navigation | `ig_navigation/map.py` (the named statements of the map and of communities), `layout.py` (the packing and the `navigation.build_layout` handler). One container, as 11 §2.1 has it: the API under the new read-only role `navigation_reader`, the layout worker thread under `navigation`, each with its own database address | 07 §9: the API writes nothing |
| Layout | nested circle packing, computed on the server, deterministic. `circlify` if it resolves and reproduces across platforms, else a port of the front-chain packing (WP9.2 decides: the port, as `circlify` searches every pair; PL-79) | 07 §5 (the first layout profile); N-2 |
| Web application | `web/`: `index.html`, one stylesheet, ES modules (`api.js`, `map.js`, `panels.js`, `sse.js`), drawn on Canvas 2D; tests of its pure functions with `node --test` | owner's choice; 07 §9: static files behind the proxy |
| Chat backend | the official `anthropic` SDK inside the gateway, behind the gateway's unchanged contract. `ig_llm_gateway/chat.py` holds the adapter, its own SDK client (`AsyncAnthropic`, no SDK retries, the route's timeouts) and the translation to the OpenAI shapes | owner's choice; 08: one attempt per backend |
| Chat stub | `ig_llm_gateway.stub` also answers the Messages shape (`POST /v1/messages`, plain and streamed), deterministically, with switches to delay, fail, answer 429, decline, answer empty, lead with a thinking block, send an error event and break a stream. After WP8.2's smoke it also replays the provider's recorded stream, for the model `recorded` | 08 §10; `dev` and `ci` call no model |
| Configuration | `env.sample` at the repository's root lists every variable the Compose files read, the override files included; `.env` is passed with `--env-file` and never committed. The chat block: `IG_ANTHROPIC_API_KEY`, `IG_ANTHROPIC_MODEL` (default `claude-haiku-5-5`), `IG_ANTHROPIC_BASE_URL` | owner's instruction; AGENTS: no secrets in the repository |
| Model runs | Claude Haiku only through the gateway's `summary` route: a ten-request smoke after WP8.2 and the live runs of WP8.8 and WP8.9, inside a stated request budget. Qwen3 and GLiNER only for WP9.7 and the live upload, as host processes, one at a time, after a free-memory check | owner's approvals of 2026-12-06 and 2026-12-07 |

```text
services/analytics/            new: supergraph, communities in two levels, lineage, health reports
services/description/          new: passports and reconciliation (Stage 7); summaries, their API, pre-warming (Stage 8)
services/navigation/           + map.py, layout.py; communities, children, PART_OF, BRIDGES, the map, the health report
services/coordinator/          + the raise of a coalesced job, analytics:run, binding analytics and passport
services/llm_gateway/          + chat.py (the Anthropic backend), chat and streaming in api.py, the stub's chat
services/graph/                + migration: concept_redirects and its view (empty)
libs/ig_common/                + content_rejected, an event-stream response; a streamed chat call in gateway.py
web/                           new: the Mind Map application (static files) and its node tests
deploy/compose/                + analytics, description; the files route; demo.yaml, gateway.chat.json,
                               gateway.live-chat.json
env.sample                     new: every variable the Compose files read
tools/parity/                  + the prototype's health markers
tools/compose/demo.py          new: upload to map, on the recorded corpus and on the live one
tools/live/                    new: the growth sweep for Qwen3 vectors, the host extraction and its import
fixtures/reference/            + health.json
docs/ssd/contracts/            + description.openapi.yaml
docs/plans/, docs/reports/     this plan; stage6-library-check, stage6-communities, stage7-passports,
                               stage9-live-profile, stage9-mind-map, stage8-summaries, mdemo-upload-to-map
```

## Design decisions fixed before coding

**Order and the coordinator**

1. **Stages run 6, 7, 9, 8.** Each ends with a gate and a stop for the owner. Navigation is not touched before
   Stage 9: until a layout exists there is no served run, and a community read without one would have to follow
   "the current run", which rule 5 of 10 §8 forbids. Stage 6 and Stage 7 are proven on the contract views (tests and
   the gate's tool read them as the consuming role) and through `GET /v1/corpora` (`last_run`), jobs and progress.
2. **The raise of a coalesced job is one `UPDATE`.** For a `Raise` the scheduler rewrites the key's queued job of
   highest sequence in its own transaction: scope, input, sequence, profile, idempotency key, causation,
   correlation and trace context of the newer trigger, `WHERE job_id = … AND status = 'queued'`. If no row is
   updated the job was claimed meanwhile, and the job is enqueued instead. No pipeline function is added; a test
   holds the rewritten key to `enqueue_job`'s own (the same trigger enqueued afterwards returns the raised job). A
   raise adds no job; a key may still hold two queued jobs after a retryable failure, which the claim rules already
   order. A running job never needs a raise: both coalesced handlers work through the newest epoch they can see,
   and a trigger above the running job's sequence enqueues the next one.
3. **Binding and the run policy.** `PUT /v1/corpora` binds `analytics` from WP6.2 and `passport` from WP7.1. It
   refuses (`conflict`) to change `analytics` once the corpus has a job of `analytics.detect_communities` in any
   state, and `passport` once it has a job of `description.refresh_concepts` (PL-66, which replaced PL-51's "once the
   log holds a run"), as it refuses other kinds after a sealed batch; a kind the request omits counts as a change.
   `analytics:run` is `conflict` while a campaign is open. Those kinds change by `reanalyse` and `repassport`, which arrive with the calibrated profile
   (Stage 5). `summary` and `layout` change freely: a summary of another profile reads as stale, and the next layout
   is built under the new one. The policy stays one epoch between runs; `analytics.changed_fraction` is not built
   while that is 1, since every epoch already asks for a run. `POST …/analytics:run` takes the scheduler's hold,
   asks for a run on the newest epoch through the same coalescing and returns the key's job for that epoch; it is
   `conflict`, naming the job, when any job of the key is dead (a dead earlier job blocks the key), and when
   `analytics` is unbound or no epoch exists. Its use is a corpus that binds `analytics` after its first epochs. A
   trigger at or below the key's highest sequence over all its jobs changes nothing: the scheduler already computes
   it so, and 10 §5.1's "the queued scope" is corrected to say it.
4. **A dead job of an epoch or a run is retried, never cancelled.** `POST /v1/jobs/{id}:retry` requeues it, and
   the handler then works through the newest epoch, so one retry covers everything published since. Cancelling
   stays refused for an ordered job (PL-49): a cancelled job keeps its key and its sequence, and its epoch could
   never be asked for again.

**Communities**

5. **A run is a pipeline of pure steps** (export, weights, detection, lineage, health, write) with the library
   behind one function, as 05 §4 asks. The export is one `REPEATABLE READ` transaction with a statement timeout; the
   computation holds no transaction while the worker's heartbeat runs; the write is one transaction that first
   re-checks the run's row under a lock (09 §4). `based_on_epoch` is the newest epoch the export saw, and the export
   leaves out what is newer than that epoch's batch: a concept created after it, a membership assigned after it, a
   chunk sealed after it, and a related pair with an end outside the exported concepts. A chunk counts as current
   when it was not retired at or before that batch, the test `ig_entity.resolve` already applies; one whose
   retirement a layer has applied has no membership (latent) or no mention (structural) left to read. The
   latent layer runs ahead of publication, and a concept of the next batch has no structural links and no passport
   yet. Values the graph changes in place (related-pair weights, statuses, counts) are the newest, which is the
   lower bound of 04 §6.
6. **Tables are plain, and old runs are deleted.** The per-run tables are not partitioned: partitions per run need
   DDL at run time, which Stage 5 brings for ingestion too. `IG_ANALYTICS_KEEP_RUNS` earlier runs are kept
   (default 3), the rest deleted in the write transaction; `communities` and `lineage` keep every row. A consumer
   that names a pruned run finds no rows: a community-passport job then completes without work, and the map answers
   as decision 15 says. ponytail: `DELETE` of a run's rows, partitions when a run's rows are too many to delete in
   the write.
7. **Two levels by a second detection on the aggregated graph**, each with a start from the previous run, both
   defined on concepts, so that level 2 needs no lineage: a concept starts in the level-1 community it had (ids
   through `concept_redirects_v1`), a new concept alone; a level-1 community starts in the previous level-2
   community that held most of its concepts, else alone. After a `regrow` every concept is new, so every community
   is a birth and the old ones are retired.
8. **Lineage is the whole table of 05 §7.3, and the demo profile uses all of it.** All seven
   events are implemented and tested on constructed partitions, because Stage 7's criterion 5 needs a planted merge
   and a planted split through real jobs. 05 §3.1 leaves `lineage.containment` and `lineage.size_change` unset in
   the demo profile, which turns a merge or a split into a death and a birth: the retired community names no
   successor, and the two-part upload could show none. The demo profile sets both (decision 9), and a test profile
   leaves them unset, for the behaviour 05 §3.1 describes. Step
   A fixes what 05 leaves open: one row per event; `expansion` and `contraction` replace the `continuation` row
   and count as continuations in any share of continued communities;
   `from_ids` and `to_ids` for every event; ties go to the higher Jaccard value, then the lower `community_id`;
   level 2 is matched on its concepts.
9. **The demo profile is the first default, and it uses both terms.** 05 §3.1's demo values (weights 1 and 0, both
   resolutions 1) cannot give a readable map. With the entity weight 0 the supergraph is the related-pairs graph
   alone, and since a community is connected, each of its components (an isolated concept included) is a community
   of its own at both levels. And a second detection at the first level's resolution finds nothing to merge: the
   first is already stable against merging its communities. `analytics:demo@…` therefore starts from a positive
   entity weight and a lower level-2 resolution: weights 1 and 0.5, resolutions 1 and 0.25, `theta` 0.5,
   `containment` 0.5 (most of a community's concepts), `size_change` 0.25, warm
   start, a fixed seed. These are starting values, not a calibration. The Stage 6 gate reports components, isolated
   concepts, edges by term and level sizes for them and for a grid of entity weights and level-2 resolutions around
   them, computed offline from one export; the owner confirms the default or picks another row of the grid, which
   is registered as the default before Stage 9 builds a map on it. The gate also counts the lineage events by type
   on the run that adds one batch at a time. No gate is measured on these values. The owner picked level-2
   resolution 0.5 at the Stage 7 gate (2026-12-08), the rest as started (PL-77).
10. **Health markers are named once and compared with the prototype's.** `tools/parity` captures the prototype's
    structural markers on the reference corpus into `fixtures/reference/health.json`: numbers, with each marker's
    definition, node set and the library version that made it. The service computes the same definitions on its
    export, which reads the co-mention pairs in the same snapshot. Counts and degree maxima must equal the
    reference; clustering and modularity must agree within the tolerance PL-56 states (the structural layer is in
    CI from the text-free fixture). Modularity is computed as the prototype computes it (05 §3: networkx's Louvain
    on the co-mention graph, default resolution, seed 42); the detection library is not run on that graph. If the
    two interpreters' library versions disagree beyond the tolerance, that is reported and brought to the owner as
    a PL row, not tuned away. Markers that need labels are not computed.

**Passports and reconciliation**

11. **`stale_shift` stays in the summary profile.** The passport jobs apply the staleness test, and they read the
    threshold from the profile each summary row names (`profiles_v1`), so Stage 7 needs no `summary` binding and
    the value stays free for Stage 8's tuning (D-5). The `summaries` table and `summaries_v1` arrive in Stage 7 with
    their state machine's reconciliation half, and the default summary profile is registered then; tests plant
    summary rows, and no row is generated before Stage 8.
12. **What 06 §3 and §5 leave open is fixed in Step A:** concepts are level 0; `applied.stream` is `concepts` or
    `communities`; `f(x)` is the term's frequency summed over the nodes of the level and `A` the level's terms per
    node; an entity's frequency in a node is the number of the node's chunks that mention it; representative
    chunks are chosen among the `medoids.candidates` chunks nearest the centroid by maximal marginal relevance with
    the profile's diversity; the sketch is the `sketch.size` smallest hashes of the member ids, from which the
    Jaccard similarity of two member sets is estimated; the JSON shapes of `top_terms`, `top_entities` and
    `medoid_chunks`. Terms are the shared word function's unigrams and bigrams, counted from its word list
    (`word_grams` returns a set), without the profile's stop words of the chunk's language. No chunk has a language
    yet, so the profile names the list applied to a chunk without one; the default profile applies the union of
    its lists. A language without a list is not filtered (G-11 stays open for it). At the Stage 7 gate the owner
    asked for better terms: a gram that holds a word of fewer than `terms.min_letters` letters is not counted, and a
    markup command is no word (PL-77).
13. **The concept refresh covers every change it can meet.** Beside the table of 06 §7.2: `status_changed` back to
    `active` recomputes the passport; an `entity:` reference is ignored; after a `regrow` the passports of the old
    run's concepts are removed by the set-based repair and their summaries closed. The job works through the newest
    epoch it reads and stamps that epoch as the basis, as analytics does; like the export, it leaves out what is
    newer than that epoch's batch and counts a chunk as current by the same test, so the repair gives no passport
    to a concept of a batch that is not yet
    published. `term_totals` changes only by the
    difference of a node's old and new counts, in the node's transaction.
14. **Community passports are sums over their concepts' stored parts** (06 §7.3), never a second pass over the
    chunks. The job checks that concept passports have reached the run's `based_on_epoch` and fails as retryable if
    not; the join guarantees that much. The export's bound keeps a concept of a later batch out of a run, but a
    member can still lack parts (a concept that was dormant through the run's epoch and is active again): it is
    left out of the sums and counted in the result, and the job does not fail for it. After its own lineage the job closes, set-based, every summary whose community is no longer `active`:
    a run that completed before the concept passports caught up gets no job of its own, and what it retired must
    not keep a current summary. By the same set it removes those communities' passports and term rows, which
    06 §7.3 does not say, and it computes a community level's totals over the run's communities only. Otherwise the
    terms of every retired community, all of them after a `regrow`, would stay in the level's weights and in the
    validator's count.

**The map**

15. **`served` is the one switch.** The layout job writes `layout_nodes`, sets the layout `ready` and switches
    `served` in one transaction, unless a run of a newer epoch is already served; it appends
    `navigation.layout.built.v1` there. Community details, children, `PART_OF`, `BRIDGES`, the map and the default
    of the health report read `served.run_id`; chunk, entity and concept details and search read the newest data,
    as today. A corpus without a served run answers `not_found` for a community and an empty map. So does a corpus
    whose served run analytics has pruned, which takes more failed layouts in a row than runs are kept; the status
    says which case it is. The `ETag` of an answer that carries passport or summary fields (the map, node details)
    takes, beside the epoch and the batch: the served run and layout, the bound passport and summary profiles, and
    the count and newest `updated_at` of the corpus's passports and of its summaries, read with the basis (07 §6.1:
    "a new epoch, run, passport or summary changes the `ETag`"). The count catches a removed passport, the bound
    profile a summary that reads as stale after a rebind, and `updated_at` every change of a summary's state, not
    only a new text. `getMap` gains the validator in the contract. ponytail: two indexed aggregates per answer; a
    per-corpus change marker when a corpus has too many nodes for that. The stamps are the clock's, taken before
    commit, so a change that commits after a later-stamped one can hide behind the newest stamp: WP9.3 decides the
    validator with that in mind, for example a per-corpus change counter taken under a row lock (PL-73). WP9.3
    decided: the sum of the stamps in place of the count and the newest stamp, since a positive stamp that moves
    forward moves the sum in any commit order, on every graph read's `ETag` (PL-80).
16. **The packing is deterministic and has no previous positions to start from.** Level-2 circles are packed in the
    unit circle, level-1 circles inside their parent, concepts inside theirs; a circle's area follows its
    memberships (PL-52); siblings are placed by size descending, then id, so two builds of one run and profile give
    equal rows.
    ponytail: a node may move between runs; a force-directed profile that starts from the previous layout is the
    later alternative (N-2).
17. **The map's edges are `BRIDGES` at every level:** between concepts from `supergraph_edges_v1`, between
    communities of a level from `community_edges_v1`, both of the served run. `MapNode.title` and `summary_state`
    are read from `summaries_v1`, which exists from Stage 7; the title is null without a summary, and the
    application then shows the top terms. With `parent`, the map serves that node's children, whose level follows
    from the parent: `level` defaults to the top level only without a parent, and a `level` that contradicts the
    parent is `invalid_request`.
18. **Every published reference resolves.** A community that is `merged`, `split` or `retired` answers with its
    status and its successors from `lineage_v1`; a concept through `concept_redirects_v1`. `communities_v1` has a
    row per kept run, so a community outside the served run is read from its newest kept run, else from its
    identity row: one row either way. The application follows a successor a bounded number of times. Tests plant
    the redirects and a split, since no M-demo corpus merges concepts. Node details carry the node's position in
    the served layout (its level and circle; null for a node the layout does not hold), so the application can move
    its window to a node reached through an entity or a search in another branch, where a window cut by its limit
    might not hold the node. Without a position it opens the panel and leaves the map where it is.
19. **The application is static and holds nothing.** The proxy answers a request for an existing file of `web/`,
    and for the root as its `index.html`, without a token (the files hold no secret). That route stands before the refusal, and every other path behaves
    as today: `/v1/` and the diagnostics refuse an anonymous request, and an unknown path is the proxy's
    `not_found`. The page asks once for a token and keeps it for the browser session only; the tokens are the
    proxy's development identities (O-5). Same origin, so no CORS. Every string that comes from a corpus or a model
    is set as text, never as markup, under a content security policy without inline script (11 §6). The page
    draws the served window of circles and labels, zooms into a circle by asking for its children's level, and has
    panels for a node (passport, summary), a chunk, an entity's other chunks and concepts, and a search box (N-3:
    a feature of the map in this version). It polls `GET /status`; `events:stream` is not built.
20. **Readability is the owner's judgement.** 07's N-2 is decided "by a prototype on real data in Stage 9": the
    Stage 9 gate ends with screenshots and a live stack for the owner's review, as Stage 7 ends with a sample of
    passports and Stage 8 with a sample of summaries.

**Chat and summaries**

21. **The gateway gains a second backend type, `anthropic`, and one chat adapter.** It calls the Messages API
    through the official SDK with the SDK's retries off (08: one attempt per backend) and the route's timeouts. The
    adapter owns its client: the SDK is built on another HTTP library than the gateway's own client, so the
    embeddings path and its test transport stay as they are, and the chat tests reach the stub over a loopback
    socket. Step 0 records the SDK version the lock resolves, and the adapter is written against that version's
    documentation. The gateway's contract stays as committed: `POST /v1/chat/completions`, streamed in the OpenAI
    chunk shape with the usage in the last chunk. A chat adapter for the `openai` type arrives with the first
    self-hosted chat server. A route is an embeddings route or a chat route (a tagged union on `capability`); a
    chat route has `effort` and `thinking` and no embeddings field.
22. **What the adapter maps.** `system` messages are joined into the provider's `system` parameter; a request that
    ends with an `assistant` message is `invalid_request` (the model refuses a prefill). `temperature` is not sent
    (the model refuses a non-default value); `max_tokens` is. `stop_reason`: `end_turn` and `stop_sequence` are
    `stop`; `max_tokens` is `length`, also when no text came, since thinking shares the cap; `refusal` is
    `content_rejected` (422) before any byte and an `error` event after the first. Usage is the Messages usage
    under the OpenAI names. Errors are mapped by the SDK's exception class and the provider's error type, not by
    status alone, since an error inside a stream carries no useful status: a timeout and 504 are
    `upstream_timeout`; a connection failure and 5xx are `upstream_error`; 401, 402, 403 and 404 are
    `upstream_error`, not retryable (the gateway's configuration, not the caller's request); 400 and 413 are
    `invalid_request`; 429 is `rate_limited`, not retryable when the provider says a spend limit is reached. A
    route's `fallback` list is tried on `upstream_error`, `upstream_timeout` or an empty completion before any
    output (08 §7 rule 3), never on a refusal; an empty completion with no fallback left is `content_rejected`.
    The gateway's first byte follows the provider's first text, which is what lets a failure "before any byte"
    fall back. A chat route has no start-up probe: `/ready` stays the embedding probes (rule 1), so a refused key
    or an unreachable provider never stops ingestion; an unset key refuses the start, as for every backend, and a
    wrong one is a non-retryable `upstream_error` on the first request.
23. **The summary route starts at effort `low` with thinking `disabled`.** The output is a title and a few
    sentences, and the proposal's target is a first token within half a second. WP8.8 measures both settings of
    `thinking`, the adaptive one under a larger cap, and keeps the one the numbers and the sample support.
24. **A summary is plain text in a fixed shape, and the reader keeps no unvalidated text.** The model writes three
    or four sentences, then a line `Title:` and a line `Links:` with numbers from the list of neighbouring nodes
    the prompt gave. The numbers are stored as the node references they stand for, and a line without numbers is
    valid: a node without neighbours can give no other. The service sends the sentences as `delta` events while
    they come and holds the two closing
    lines back, line by line, so that neither ever reaches a `delta`. It parses and validates at the end: a title,
    a body within the profile's length bounds, links within the list. Sentences are not counted, since an
    abbreviation's full stop would fail a good answer. It closes every generation with a `summary` event carrying
    the stored `{title, text, links, state, basis, generated_at}` of 06 §6.1, which replaces what the deltas
    showed. One repair request states what failed; it is not streamed, and its result
    arrives as that `summary` event. A second failure is `failed` with its cool-down and an `error` event, on
    which the application drops what the deltas showed, as it does on a refusal, and shows again the stale summary
    the stream opened with, if it sent one: the row keeps its earlier text through `generating` and `failed`
    (06 §7.1, DE-10). The prompt asks for the language of the
    passages. The profile's `output.max_tokens` is 600 while the text is about 250 tokens; a `length` finish is
    invalid like any other and takes the repair. `concurrency` is the environment variable only.
25. **One generation per node, claimed in the row, and it outlives its reader.** What needs generating is decided
    on the state as `summaries_v1` gives it: for a request, `absent`, `stale` (a row of another profile than the bound
    one included), `failed` once its cool-down is over, or `fresh` with `refresh`; for pre-warming, `absent` or `stale`.
    The row carries `updated_at`, stamped on every change; the cool-down counts from it, so no further column is
    needed. A request or the pre-warm job claims a node by one insert-or-update that sets `generating` and
    `generating_until` where the row is absent, unclaimed or expired; a second caller gets the stale text or
    `202`, and a waiting stream polls the row and ends as soon as it leaves `generating` (`summary` when fresh,
    `error` when failed or closed) or the claim's time ends. The claim returns the `generating_until` it wrote, and
    the store is conditional on the row still being `generating` with that value; a take-over writes a later one,
    so no further column is needed. The result is therefore stored only by the writer whose claim
    still stands, so a writer whose claim was taken over stores nothing. A generation is a task of the description process: a reader
    that leaves does not stop it, which is also what "continues in the background" asks of the JSON answer.
    Pre-warming generates the levels and the largest nodes the profile names, skips a node that fails, and appends
    one event. The description API is reached by navigation only, with a service token both processes are given
    (10 §9) and the reader's identity headers; navigation relays the stream, and the proxy flushes an event stream
    as it comes.
26. **A real model is called in three places only.** A smoke of at most ten requests when WP8.2 is done
    (unstreamed, streamed, both `thinking` settings, a stream the client leaves), sent through the gateway's
    container; its recorded stream becomes the stub's fixture. Then WP8.8 (the summaries of the reference corpus:
    pre-warm, on demand, the measurements) and WP8.9 (the live corpus). An epoch is published as soon as both
    layers have applied its batch, and each brings a run, a layout and a pre-warm, which is not coalesced. So with
    a real model bound, `demo.py` keeps the analytics process stopped while a load is sealed and the layers catch
    up, and starts it when the newest epoch reaches the newest sealed batch: the coordinator has raised the one
    queued run meanwhile, and the load gives one run, one layout and one pre-warm. `summary` is then bound from the
    start, not just before
    the last batch. The second `thinking` setting is
    measured on a fixed sample of nodes by `refresh`, after the gateway is restarted on the other route. The
    budget is 2,000 requests for the milestone, about 5 million input and 1 million output tokens at the model's
    listed prices, about one dollar. The request counter lives in the gateway's memory and the runs use several
    Compose projects, so `demo.py` reads it before each phase and before it stops a gateway, adds what it read to a
    local file that git ignores,
    and stops when the file's total and the next phase would pass the budget. The key is read by the gateway from its
    variable; no tool prints it.
27. **The provider block is environment variables, as in the reference project.** `env.sample` documents
    `IG_ANTHROPIC_API_KEY`, `IG_ANTHROPIC_MODEL` and `IG_ANTHROPIC_BASE_URL`. `.env` reaches Compose by
    `--env-file`, and the override file names the three in the gateway's `environment`, since an environment file
    alone only feeds Compose's substitution. `load` expands `${NAME}` inside the parsed string values of the
    routes file and refuses a name that is unset. `gateway.json` keeps the stub as the only model server of the
    base file, now with a `summary` route the stub answers. `demo.yaml` is the one override file of the live
    runs: it gives the gateway the host's address and key and the chat block, and mounts the routes file
    `IG_DEMO_ROUTES` names: `gateway.live.json` (the host's embeddings; it exists), `gateway.chat.json` (the
    stub's embeddings, the provider's chat) or `gateway.live-chat.json` (the host's embeddings, the provider's
    chat). `gate.yaml` stays the M2 gate's.

**The live upload**

28. **The live corpus binds its own profiles:** the gate's Qwen3 embedding profile (1,024 dimensions, no centring;
    O-2 for this corpus), the parity extractor, `exact`, `absolute`, and a growth profile `qwen3` fitted by a
    sweep on one axis: a factor `s` on the cosine distance of every cosine-scale value of the parity growth
    profile, `1 − s·(1 − value)` (the two bounds of
    the assignment threshold, the soft-merge bound, the activation alignment, the related-pair weight; WP9.7 lists
    them from the engine). That is what a component shared by all vectors does to a cosine, and centring took such
    a component out of the parity vectors; unlike an added offset, the factor keeps every value below 1 and the
    values in their order. The reference articles' chunks are embedded by Qwen3, the engine grows them offline at
    a grid of factors, and the factor whose concept count is nearest the reference's on the same texts is
    registered; a grid point that leaves no related pair is out. The sweep is reported and is not a calibration:
    it keeps the live map from being one concept or
    three thousand.
29. **Embedding is live through the stack; extraction is a host run.** The ingestion worker embeds through the
    gateway's route to the host's Qwen3 server. The gateway probes an embedding route once, at its start, so it is
    started only while that server is up.
30. **The host never claims from the queue, and the upload comes in two parts.** The live corpus runs in its own
    Compose project and volumes, so no recorded mention answers for a text the host did not extract. The stack's
    entity process is stopped while a part is uploaded and sealed, so the extraction jobs wait. The host tool reads
    the sealed chunks' texts from the contract view, extracts them with the service's own code, and imports the
    rows by text hash (`ig_entity.mentions.load`); the report counts texts extracted against rows found. The entity
    process is started again and completes every job from the stored rows. The host tools import only the
    repository's code and need an interpreter that has the entity service's `model` extra with GPU support. A
    variable names it; on this host it is the prototype's, as for M2's tools, since a second GPU environment does
    not fit its disk. The two models never hold the GPU together: the embeddings server is stopped before the
    extraction and started again for the questions of search. `demo.py` scripts the whole sequence as one command
    over any titles file and uploads it in two parts: the map of the first part, then the rest, with a report of
    what the addition changed (communities continued, summaries turned stale, the served run switched). In each
    part the analytics process is held with the entity process and started when the newest epoch reaches the
    part's last batch (decision 26). A part is then one run, and the report compares two consecutive runs: the
    lineage events between them by type, the summaries the passports event counts as staled, the switch. The
    default file is the reference list; a list of about 150 articles, the roadmap's other M-demo corpus, is
    proposed in WP9.7's PR for the owner's approval and run the same way.

## Step 0. Close M2 out and check the inputs (first action after approval)

- M2's tracking: the closing comment and label of issue #71 and its epic row (PR #94 is merged). The epic and the
  milestone stay the owner's to close.
- Remove what only the M2 gate needed: the gate corpus's Compose project with its volumes, the spike's database and
  the lexical-spike project. The report holds their numbers.
- Verify the saved evidence again (checksums of the reference journal and its mention cache), and record the head of
  `develop`, the free disk on both drives and the free GPU memory.
- Dry-resolve the new libraries against the workspace's lock, for Linux and for the host: the three detection
  candidates, `circlify`, `anthropic` (its resolved version is recorded for decision 21). Nothing is installed yet.
- The owner's key is first needed for the ten-request smoke that ends WP8.2; everything earlier runs on the stub.

## Step A. Record the decisions and open the milestone (one docs PR, before any code)

Specification corrections found while planning, recorded in `docs/ssd/traceability-matrix.md` §5 as PL-50 onward.
None changes an accepted ADR's decision; ADR 0009 takes the owner's answer. Each row is an edit of the text of the
sections it names. A contract file that a test compares with generated output changes in the work package that
implements it; Step A names the change.

| # | Correction | Files |
|---|---|---|
| PL-50 | M-demo is the next milestone, before M3, in the order 6, 7, 9, 8 (owner, 2026-12-07); ADR 0009 answered: reading C, the description service (D-1, O-1, T-05 and G-14 closed) | 12 §2, §5, §6; ADR 0009; 06 §1.3, §12; 01 §16; matrix; the project README and the specification README |
| PL-51 | The raise of a coalesced job: the fields the scheduler rewrites, which queued job it raises, and the fall-back to an enqueue; `analytics` and `passport` are bound from their stages (IM-17 closed) and not changed, an omitted kind included, once the log holds a run or a passports event; `reanalyse` and `repassport` arrive with the calibrated profile, not with Stages 6 and 7; `changed_fraction` is not evaluated while the policy is one epoch; a trigger at or below the key's highest sequence over all its jobs changes nothing (10 §5.1 said "the queued scope"; the scheduler already computes it so); `analytics:run` returns the key's job for the newest epoch and is `conflict`, naming the job, when any job of the key is dead; a dead epoch- or run-scoped job is retried | 09 §3.2, §6, §6.1, §6.2, §8; 10 §5.1; 12 §2; coordinator OpenAPI |
| PL-52 | The catalogue: analytics reads `concept_redirects_v1` and `entity_comention_v1` and not `epoch_changes_v1`; `concept_redirects` and its view are created in Stage 6, empty; `run_communities.chunks` becomes `memberships`, the sum of its concepts' member counts (a chunk in several of them counts in each), and `communities_v1` gains it | 05 §5, §6; 10 §8; 04 §5; 12 Stage 6; IM-37 |
| PL-53 | What a coalesced pipeline shows at a gate: epochs published together are covered by one run, so a gate asks for a succeeded run on the last epoch, not a run per epoch; the continuation share after one added batch is measured with one job at a time and counts every community that kept its identifier, an `expansion` or a `contraction` included; a resilience run is compared on the graph's counts, one succeeded run on the last epoch, every active concept in one level-1 community, every job succeeded and (Stage 7) a passport per active node, not on run or community counts; the comparison of level 1 with document labels waits for Stage 5's evaluation harness | 05 §10; 06 §10; 09 §11; 11 §8; 12 Stages 6, 7 |
| PL-54 | Analytics tables are plain and pruned by `DELETE`, three earlier runs kept by default (partitions with Stage 5); the profile's JSON shape; the demo profile's starting values (weights 1 and 0.5, resolutions 1 and 0.25, `containment` 0.5, `size_change` 0.25) and why 05 §3.1's cannot serve; the export leaves out what is newer than its epoch's batch and a related pair with an end outside the exported concepts, counts a chunk as current by the epoch's batch, and what stays a lower bound; an edge is a pair of positive combined weight; a profile that sets sparsification is refused until a measured edge count asks for it; no run time limit before Stage 5's measurement, the export's statement timeout bounds the read; the determinism test calls the pure steps twice on one export, its rows shuffled | 05 §3, §3.1, §5, §6, §7.2, §9, §10; 11 §5.1; 12 §2 |
| PL-55 | Lineage: one row per event, the fields of each event, tie-breaks, level-2 matching; both levels' warm start, defined on concepts | 05 §7.2, §7.3 |
| PL-56 | Health markers: names, units, node set and tolerance per marker; the reference fixture; modularity by the prototype's method | 05 §3, §7.4, §10 |
| PL-57 | The passport profile's shape; levels, streams, `f(x)` and `A`, entity frequency, the choice of representative chunks, the sketch, the JSON shapes; terms by the shared word function and stop words per language as profile data, with the list of a chunk without a language | 06 §3.1, §5, §7.2 |
| PL-58 | The concept refresh: a return to `active`, entity references, a `regrow`, the basis it stamps, and nothing newer than its epoch's batch; `summaries` and `summaries_v1` gain `updated_at`, and both tables an index by corpus and `updated_at`; a community's member without stored parts; the set-based close of summaries of communities that are not `active`, the removal of their passports and term rows, and a community level's totals over the run's communities only; criterion 1 read as "a passport exists, and the stream's newest passports event is at or beyond the epoch or the run"; `summaries` and `summaries_v1` exist from Stage 7, and `stale_shift` is read from the row's own summary profile | 06 §7.1, §7.2, §7.3, §7.6, §10; 10 §8; 12 Stage 7 |
| PL-59 | Navigation's community operations (community details, children, `PART_OF`, `BRIDGES`, parent, passport, the health report) are implemented in Stage 9 with `served`; a corpus without a served run, or whose served run was pruned; the `ETag` with the bound profiles and the passports' and summaries' count and newest change, on `getMap` too; a community outside the served run read as one row; a node's position in the served layout in its details; the read-only role `navigation_reader` for the API beside the worker's role, in one container; `events:stream` moves to Stage 10 | 07 §6, §7.1, §7.2, §8, §9; navigation and coordinator OpenAPI; 10 §9; 11 §2.1 |
| PL-60 | The layout: the packing's rule, sizes and sibling order, determinism in place of "initial positions", the profile's shape, the switch rule by epoch; the map's edges and their relation name; `MapNode.title`; with `parent`, the map's level follows from it, and a `level` that contradicts it is `invalid_request` | 07 §5, §6.1, §7.2; 10 §2.1 |
| PL-61 | The web application: static files, Canvas 2D (N-2 for this version), the anonymous route for existing files and the root only, the token for a browser session, strings as text and the content security policy, the search box (N-3 for this version), status by polling | 07 §9, §11, §12; 11 §2.1, §6 |
| PL-62 | The gateway: backend type `anthropic` beside `openai`; chat and embeddings routes; `effort` and `thinking`; what the adapter sends and refuses (`temperature`, `system`, a prefill); the mapping of stop reasons, refusals, empty output, usage and errors by class; no start-up probe for a chat route; the first byte after the first text; variables in the routes file's string values; a declared `422` kept in a generated document; L-2 and L-5 decided for chat (owner, 2026-12-07) | 08 §3, §5, §6, §7, §9, §12; 10 §7; 11 §3, §6; llm-gateway OpenAPI |
| PL-63 | Description's API: `description.openapi.yaml`; the summary's shape (links stored as node references, an empty list valid), validation by length and not by a sentence count, and repair, `output.max_tokens` 600; the events' order (every generation closes with `summary`; `delta` is body text; the repair is not streamed; after an `error` the stale summary the stream opened with stands); the language rule (D-2's first value); what is claimable, read as the view gives the state, and the cool-down from `updated_at`; the insert-or-update claim and the store conditional on the `generating_until` the claim returned; a waiting stream ends when the row leaves `generating`; a generation outlives its reader; navigation's service token; `concurrency` as a setting only; `IG_DESCRIPTION_API_URL`; `getSummary` gains 400, 422 and 429 | 06 §3.2, §6.1, §7.4, §7.5, §9; navigation OpenAPI |
| PL-64 | The live corpus: O-2 decided for it (Qwen3, no centring); the growth profile from a one-axis sweep of a factor on the cosine distance; extraction as a host run while the entity process is stopped, in the corpus's own Compose project; the upload in two parts; the analytics process held in each part, and in every load with a paid model bound, so that a load is one run; a second, larger titles file | 02 §3.2, §12; 01 §16; 03 §9; 11 §2 |
| PL-65 | The proposal's Phase 3 and Phase 4 gates are measured and reported in M-demo and claimed with Stage 5; the expansion pilot is reported at the SQL level on the reference corpus | 11 §8; 12 Stages 6, 8, 9 |

Then: save this plan as `docs/plans/mdemo-upload-to-map.md` and point AGENTS at it; update
`12-implementation-roadmap.md` §2, §5 and §6; bring both front pages in line with it in the same PR: the project
README's roadmap table and its "after M2" paragraph name M-demo as the next milestone, not M3, and its list of
status endpoints loses `events:stream`, which the coordinator does not serve; the specification README loses its
"nothing here is implemented" banner and states what M1 and M2 implemented, and its "recommended first milestone"
sentence gives way to the current one. Then run `node docs/ssd/tools/check-contract-names.mjs`; create the GitHub
milestone "M-demo Upload to map", labels `analytics`, `description` and `web`, an epic and one issue per work package
below. Branches are `mdemo/wp<n>-<slug>`.

## Stage 6. Communities

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 6.1 Library check and health reference | a check script over the candidates on planted-partition graphs: every community connected; the resolution changes the number of communities; a seed repeats the result; started from its own result on the same graph, the library returns that result, at both levels; licence and wheels for Linux and the host. `tools/parity`: the prototype's structural markers on the reference corpus into `health.json`, with their definitions, node sets and library version | ADR 0006; 05 §11, A-3; 05 §10 criterion 5 | `docs/reports/stage6-library-check.md` names the library and pins it; a candidate that fails a property is out; if only a copyleft library passes, the choice goes to the owner before 6.5 merges. The capture reproduces clustering 0.49 and the structural counts of the Stage 3 gate |
| 6.2 Coordinator (beside 6.3) | the raise as one `UPDATE` of the key's queued job of highest sequence (decision 2); the unsupported kinds reduced to `passport`; binding `analytics`, and the refusal to change it after a run; `POST …/analytics:run` under the scheduler's hold (decision 3); the tests that pin the refusal rewritten in the same PR | 09 §3.2, §6, §6.1, §6.2; 10 §5.1; coordinator OpenAPI | a newer epoch raises the queued job and adds none; after a raise, `enqueue_job` of the same trigger returns the raised job; a raise that meets a claimed job enqueues; a trigger at or below the key's newest changes nothing; with forced interleavings a claim between the read and the raise loses no trigger; `analytics:run` returns the key's job for the newest epoch and is `conflict` in its three cases; a `PUT` that omits a bound `analytics` after a run is refused; a dead run job, retried, covers the newest epoch; the generated OpenAPI equals the committed one |
| 6.3 Schema and skeleton (beside 6.2) | migrations: the nine analytics tables and the seven `analytics_api` views (`communities_v1` with `memberships`); `graph.concept_redirects` and its view; the package, its settings, the `demo` profile from PL-54's starting values (not from the table 05 §3.1 held before Step A); the process (`/health`, `/ready`, `/metrics`), the Compose service with its memory limit, the credential, the mypy list, the edge tools' process lists | 05 §5, §6, §9; 10 §2, §8; 11 §2.1, §5.1 | the grants matrix and the view columns equal the catalogue; `communities_v1` shows a community whose runs are gone once, with its status; the process is ready on a migrated database and registers its profiles twice the same |
| 6.4 Export and supergraph | the export's named statements in one snapshot, bounded by its epoch's batch (active concepts with member counts, related pairs, the concept-anchor frequency table aggregated in the database, specificities, the co-mention pairs of the health report); the weight of AN-2 with both terms kept apart; a pair of positive combined weight is an edge; a profile that sets sparsification is refused | 05 §3 (AN-1, AN-2, AN-9), §7.2 steps 2 and 3 | the weight on hand-computed cases, both terms; a pair of zero weight is no edge; the export of a fixture database equals a naive computation; a dormant concept is not exported; the statements' plans use indexes; a batch applied during the export does not change it; a concept, a membership and a chunk of a batch beyond the epoch's are left out, with every related pair that ends at such a concept; a chunk that a sealed, not yet applied batch retires still counts |
| 6.5 Detection and levels | the library behind one function; level 1 and level 2 with their starts (decision 7); `community_edges` per level; no thread setting, since the library runs on one thread (PL-69) | 05 §3 (AN-3, AN-4, AN-5, AN-11), §7.2 steps 4 and 5 | planted partitions are recovered; criteria 1 and 2 of 05 §10 on generated graphs and on the reference corpus; two calls on one export, the second with its rows shuffled, give equal membership; on a planted graph built so that its level-1 communities must merge, level 2 at the lower resolution is coarser than level 1; on the reference corpus the level sizes at both resolutions are reported and not judged, since a correct library need not return fewer communities on every graph; a level-1 community made of two earlier ones starts in the level-2 community that held most of its concepts |
| 6.6 Lineage and identity | the pure matching of two partitions into events (decision 8); minted and continued `community_id`s; statuses `merged`, `split`, `retired`; a test profile that leaves the two lineage thresholds unset, as test configuration (it is not registered) | 05 §3 (AN-6, AN-7), §7.3; 10 §2, §4.4 | one case per event type and the ties; an unchanged partition continues every community; ids of a previous run that used redirected concepts still match; under the test profile a merge shows as a death and a birth, and under the demo profile as a merge that names its predecessors |
| 6.7 The run | the handler: open or reopen the row by job, the export, the existing-run case (IM-06), steps 3 to 7, the write in one transaction (rows, statuses, the previous run `superseded`, `current_run`, pruning, the event, the completion); `ig_analytics` metrics from `runs.metrics` | 05 §3 (AN-8), §7.1, §7.2, §7.5; 09 §4, §7.5 | criteria 3 and 4 of 05 §10; a run under a new epoch on an unchanged graph records only continuations; a failed run leaves the previous one current and nothing of its own visible; a job run again returns the same run; a crash at each step, then the retry, ends in the same rows; pruned runs' rows are gone while every identity resolves; the event validates against its schema |
| 6.8 Health reports | the markers of the three layers on the export, written with the run (decision 10) | 05 §3 (AN-10), §7.4 | criterion 5 of 05 §10: the structural markers of the reference corpus against `health.json`, counts equal and ratios within PL-56's tolerance (CI, from the text-free fixture); the supergraph's markers on hand-made graphs |
| 6.9 The gate | the reference corpus through the Compose project to eight epochs and a succeeded run on the eighth, named by `last_run` (`tools/compose/demo.py`, its first part); a `parity`-marked test that grows the reference fixture one batch at a time with a run after each, for the continuation share and the lineage events by type after each added batch; on the three-batch synthetic corpus with the real handlers: each process stopped once, compared on PL-53's counts; components, isolated concepts, edges by term and level sizes for the default and for a grid of entity weights and level-2 resolutions around it, for the owner's pick of the default; export time, edge count, peak memory, detection time; a full review and an over-engineering audit of the stage | 12 Stage 6; 05 §10; 09 §11; 11 §8 | **Stage 6 gate**: 05 §10 criteria 1 to 5 and its test rows but the comparison with labels (Stage 5); the end-to-end row of 09 §11 including the run; `docs/reports/stage6-communities.md` |

## Stage 7. Passports and reconciliation

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 7.1 Schema and skeleton | migrations: `node_terms`, `term_totals`, `level_stats`, `passports`, `summaries` (with `updated_at`), `applied`, an index by corpus and `updated_at` on `passports` and on `summaries`; the views `passports_v1` and `summaries_v1` (with `updated_at`); the package, its settings, the default passport profile (its stop-word lists as data, with the list of a chunk without a language) and the default summary profile; the process and its Compose service; the credential, the mypy list, the edge tools' process lists; no unsupported kind left: binding `passport` and the refusal to change it, with the test that pins it rewritten | 06 §5, §6.2, §9; 10 §8; 09 §6 | the grants matrix and view columns; `summaries_v1` reads a row of another summary profile than the bound one as `stale`; every change of a summary row moves its `updated_at`; a corpus binds `passport` and an epoch enqueues the refresh |
| 7.2 The passport's parts (pure) | terms, counted from the word list, and their class-based weight; entity ranking; representative chunks; the sketch and its estimate (decision 12) | 06 §3 (DE-2, DE-3, DE-4), §3.1 | the weight on hand-computed cases; stop words per language, a chunk without a language, and a language without a list; the selection against a brute-force one on small sets; the sketch's estimate within a stated error of exact sets of several sizes |
| 7.3 `description.refresh_concepts` | the epochs above the applied one, bounded by the newest epoch's batch; the table of 06 §7.2 with decision 13; `term_totals` by difference; the staleness test on summaries, its threshold from the row's profile; the set-based repair; the marker and the event | 06 §3 (DE-1, DE-7, DE-8, DE-12), §7.2, §7.6 | one case per row of the table; a merged concept (planted) leaves no passport; `term_totals` equals the sum of `node_terms` after any sequence of changes; a job run again recomputes nothing; a crash between nodes, then the retry, ends in the same rows; two epochs coalesced into one job give the passports of two jobs; a concept of a batch that is not yet published gets no passport; a chunk that a sealed, not yet applied batch retires still gives its terms |
| 7.4 `description.refresh_communities` | the precondition; passports from the members' stored parts for each level, a member without parts left out and counted; the lineage table applied to summaries, then the set-based close and the removal of the passports and term rows of communities that are not `active`; a community level's totals over the run's communities; a run without rows completes without work; the key (`node_ref`, `run_id`); the event (decision 14) | 06 §3 (DE-9, DE-10), §7.3, §7.6; 09 §6.1 | one case per lineage event on planted summary rows; the join fires in either order and never before the concept passports reach the run's epoch; a job before its precondition fails as retryable and succeeds later; a member without stored parts does not fail the job; two runs complete before the concept passports catch up, and the first run's retired community has no current summary and no passport; after two runs, and after a `regrow`, a community level's `term_totals` equals the sum of the `node_terms` of the run's communities; a repeat skips passports on the basis |
| 7.5 The gate | the reference corpus with its texts through the Compose project: a passport for every active concept and community, and each stream's newest passports event at or beyond the last epoch and run (`demo.py`, its second part); with the gateway's container stopped and no `summary` profile bound, the same; graph rows planted between two epochs, then the real analytics and description jobs under the demo profile: one merge and one split; the resilience run compared on PL-53's counts; refresh time per changed node; a sample of passports of each level for the owner; a full review and an audit of the stage | 12 Stage 7; 06 §10 criteria 1, 2, 5; 11 §8 | **Stage 7 gate**: 06 §10 criteria 1 (as PL-58 reads it), 2 and 5; `docs/reports/stage7-passports.md`; the sample holds the corpus's words, so `demo.py` writes it outside the repository (`IG_PASSPORT_SAMPLE`) and the report gives counts. Whether the sample is readable is the owner's judgement |

## Stage 9. The Mind Map

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 9.1 Contract, tables and roles | `navigation.openapi.yaml`: the release text, the operations' stages and the validator on `getMap`, with the stage pins of `tests/test_openapi.py`; migrations: `layouts`, `layout_nodes`, `served`; an administrator's migration for the role `navigation_reader` (`SELECT` on the contracts navigation reads and on its own schema, `EXECUTE` on the two search functions, default privileges for later contract objects, per migration role as migration 0001 sets them); the `packed` layout profile; one container: the API under the reader role, the layout worker thread under `navigation`; credentials | 07 §5, §9; 10 §4, §8; 11 §2.1, §6 | the grants matrix covers both roles: the reader writes nothing and can run a search; the readiness check keeps to what the release reads (PL-34), and `READS` gains the layout tables and the Stage 9 views with the package that first reads them (PL-78); the generated OpenAPI equals the committed one for the implemented operations |
| 9.2 `navigation.build_layout` | the packing (decision 16); the handler with the key (`run_id`, `layout_profile`), the one transaction and the switch rule (decision 15), which also deletes the layouts of runs analytics has pruned, but the served one (PL-78); the state of a corpus's map; layout build time in the metrics | 07 §3 (NAV-11), §5, §6.2, §7.1, §7.2 | no two sibling circles overlap and every child lies inside its parent; two builds are equal; a job run again builds nothing; a layout that finishes after a run of a newer epoch is served does not switch back; a failed build leaves the served layout; a pruned run's layout is deleted and the served one kept; the event validates |
| 9.3 Communities in the read API | a community's details (parent, counts, passport, status, successors); a concept's parent and passport; a node's position in the served layout; children with a cursor; `PART_OF` and `BRIDGES` in neighbours and subgraph; `run_id` and `layout` in status; the `ETag`; the health report with the served run as default (decisions 15, 17, 18); the pins of the earlier release in `tests/test_navigation_reads.py` rewritten | 07 §6.1, §7.1, §7.4, §8 | criterion 3 of 07 §10: no answer exceeds its bounds; criterion 4: planted merged-concept and split-community references resolve to their successors; a corpus without a served run, and one whose served run was pruned; a refreshed or removed passport, a summary's change of state and a rebind of `summary` each change the validator; a retired community with two kept runs answers once; a node the served layout does not hold has a null position; every statement on a fixture database with its plan checked for index use; the details and the map of one request name one run |
| 9.4 `GET /map` | the statements for a level, a parent (the level then follows from it) and a window with a limit; the edges of the level; `title` and `summary_state` from `summaries_v1`; truncation; the `ETag` | 07 §6.1; navigation OpenAPI | the nodes of a window are those whose circles meet it, largest first, never more than the limit, `truncated` set when cut; the edges join returned nodes only; `parent` without `level` gives the parent's children, and a `level` that contradicts the parent is refused; a planted summary gives its node a title and changes the validator; the same request twice is the same answer, and a new layout changes the validator |
| 9.5 The files route | the proxy answers an existing file of `web/`, and the root as its `index.html`, without a token, before the refusal; every other path as today; the files mounted read-only; security headers for the page, the content security policy among them | 11 §2.1, §6; 10 §9 | the edge tool: the root, the page and its modules answer without a token; an anonymous `/v1/` or diagnostics request is still refused; an unknown path with a token is still the proxy's `not_found`; no path under the root reaches a service; every `/v1/` path of the OpenAPI files still reaches its own service |
| 9.6 The application | the page of decision 19: the map, the panels, the search box, the status line, every corpus- or model-derived string set as text, a successor followed a bounded number of times, the window moved to the position of a node reached in another branch; its pure functions (the window's arithmetic, hit testing, label choice) tested by `node --test`, which the gate's `contracts` stage runs | 07 §9, §10 end-to-end | the node tests; by hand in a browser on the stack, with screenshots: open the map, zoom to a concept, open a chunk, follow an entity to another branch, run a search; a title holding markup is shown as its characters |
| 9.7 Live profiles and tools (any time after Step A) | `tools/live`: the Qwen3 vectors of the reference articles' chunks and the one-axis growth sweep; the `qwen3` growth profile; the host extraction of a corpus's sealed texts and its import; `demo.yaml` with the host's routes; the live sequence of `demo.py` in two parts, the analytics process held in each; a second titles file of about 150 articles for the owner's approval (decisions 27 to 30) | 02 §3.2; 03 §9; 04 §3; 12 M-demo | `docs/reports/stage9-live-profile.md`: the cosine-scale values, the grid of factors, the concept and related-pair counts, the chosen factor; the import tool on generated texts in CI: every text gets a row, a second run changes nothing, a cache of another configuration is refused |
| 9.8 The gate | `demo.py` whole: bind every kind but `summary`, the recorded reference corpus, eight epochs, a run on the last, passports, a served layout; the walk of 07's end-to-end through the API; with the gateway stopped, the map, a node, a chunk and a lexical search still answer; the live upload through the edge, in two parts, to a served map, in its own Compose project: the reference articles, and the larger list once it is approved; map response time by level, layout build time, one- and two-hop expansion at the SQL level; a full review and an audit of the stage | 12 Stage 9; 07 §10 criteria 3 to 5; 11 §8, §10 criterion 2 | **Stage 9 gate**: 07 §10 criteria 3, 4 and 5 and its end-to-end row; criterion 2 of 11 §10 on the recorded corpus; `docs/reports/stage9-mind-map.md` with the screenshots and the live run, which is reported and gates nothing. The readability review is the owner's |

## Stage 8. Summaries

| WP | Delivers | Specification | Proof |
|---|---|---|---|
| 8.1 Chat in the gateway | the route union and the backend type; `chat.py`: the adapter with its own SDK client and the mappings of decision 22; `POST /v1/chat/completions` unstreamed; the fallback list; `description` among the routes files' callers; variables in the routes file; `content_rejected` in the shared error table, and a declared `422` kept in the generated document; the stub's Messages shape and the base file's `summary` route; `anthropic` in the service's dependencies and the lock, its version pinned | 08 §3 (GW-8), §5, §6, §7; 10 §7; llm-gateway OpenAPI | 08 §10 criteria 1, 2, 4, 5 and 6 on chat, against the stub over a loopback socket: one case per row of decision 22's mapping; a refusal is `content_rejected` and not retried; an answer cut off before any text is `length`; exactly one upstream attempt per backend; the first backend failing or answering empty, the fallback answers and is named; the gateway is ready with a chat route whose key the provider refuses; an unset variable refuses the start; the generated OpenAPI equals the committed one, its `422` included |
| 8.2 Streaming | an event-stream response in `ig_common.http` that passes the correlation middleware; the stream in the OpenAI chunk shape with the usage in the last chunk, its first byte after the provider's first text; an `error` event after the first byte; cancellation and the metrics inside the body's generator; time to first token in the metrics; then the provider smoke of decision 26 | 08 §3, §6, §7 | the stub breaks a stream midway or sends an error event: the client gets the `error` event and no `[DONE]`; a failure before the first byte is a plain error and may fall back; a client that leaves ends the upstream call; the chunks validate against the contract; a streamed answer cut off before any text is one closing chunk with `length` and the usage, then `[DONE]`; the smoke's requests answer as the stub's cases predict, and its recorded stream replays through the stub |
| 8.3 Description's API and the claim | `description.openapi.yaml` committed first, with its entry in `tests/test_openapi.py`; the summary's statements: what is claimable, read as the view gives the state; the insert-or-update claim, take-over of an expired claim, the store conditional on the claim's own `generating_until`, fail with its cool-down, close (decision 25) | 06 §3.2, §6.1, §7.1, §9; 10 §4.6, §9, §11 | with forced interleavings two callers of one node give one generation; an expired claim is taken over, and the writer that lost it stores nothing, also when it finishes while the new claim is open; a `fresh` row of another profile than the bound one is claimed, and a `failed` one only after its cool-down; a result that arrives for a closed node is discarded; every transition of 06 §7.1 and no other. The lease and the cool-down move to the first package that claims (8.5 or 8.6), the deadline and the service token to 8.5, the first operation that reads them (PL-88) |
| 8.4 The generation step | the context from the passport (representative chunks' texts, terms, entities, the numbered neighbours); the prompt; the call; the line-buffered split of body and closing lines, parsing, links as node references, validation by length and the one repair (decision 24); usage and basis stored, as `stale` when the node's passport moved on beyond `stale_shift` meanwhile (PL-88) | 06 §3 (DE-5, DE-6, DE-12), §7.5 | against the stub: a valid answer is stored `fresh`; an invalid or cut-off one is repaired once; two invalid ones are `failed`; a refusal is `failed` without a repair; the closing lines never reach a `delta`, however the provider cuts its chunks; an answer whose sentences end in abbreviations is valid; the context never exceeds the profile's input bound; links outside the list are refused; an answer without links is valid, as for a node without neighbours |
| 8.5 The summary endpoint and its relay | a streamed call in `ig_common.gateway`; `POST …/nodes/{node_ref}/summary` in description (JSON and event stream, by state), with the request's deadline and navigation's service token, and the lease and the cool-down unless 8.6 brought them (PL-88), the generation as a task that outlives its reader; its relay in navigation with the service token | 06 §6.1; 07 §6.1; navigation OpenAPI | each state's answer of 06 §6.1; a call without the service token is refused; the events in order, every generation closing with `summary`; after a failed validation the reader holds the repaired text or none; after a failed regeneration of a stale summary the row and the reader keep the stale text; a waiting stream ends as soon as the row leaves `generating`, with `summary` when fresh and `error` when failed; a reader that leaves does not lose the summary; criterion 3 of 06 §10: no summary is served as current for a node that is not `active`; with the gateway stopped a stale text is still served and a missing one is `dependency_unavailable`; with description stopped, node details answer and the summary is 503; a stored summary changes the node's and the map's validator; the stream passes the proxy unbuffered and is not cut during a repair (the route sets the flush and its timeout explicitly if the proof needs it) |
| 8.6 `description.prewarm` | the selection (levels, the largest nodes, `absent` or `stale` as `summaries_v1` gives it), the concurrency, a failing node skipped, the one event | 06 §3 (DE-5), §7.4; 09 §6.1 | criterion 4 of 06 §10: a run on an epoch that changes no concept (at handler level, two runs of equal membership) makes no summary stale and pre-warms nothing; a membership shift beyond `stale_shift` makes the node stale and the next pre-warm regenerates it, as it does after a rebind of `summary`; a node that fails does not fail the job; no job without a `summary` profile; a job for a run that is no longer current generates nothing (PL-77) |
| 8.7 The application's summary | the node panel streams a summary, replaces the streamed text by the closing `summary` event, on `error` drops the streamed text and shows again the stale summary the stream opened with, if any, shows a stale one with its mark, and asks for a refresh; the parser of the event stream tested by `node --test` | 07 §9 | the node tests on recorded streams, a broken one included; by hand on the stack with the stub |
| 8.8 The live model | `env.sample`; the chat block in `demo.yaml`, `gateway.chat.json`, `gateway.live-chat.json`; the budget check in `demo.py` against its local file; the reference corpus's summaries by Claude Haiku: the analytics process held until the last epoch and so one pre-warm, on demand, the second `thinking` setting on a fixed sample; tokens and time per summary, pre-warm duration, time to first token alone and under concurrent requests; a sample of summaries of each level for the owner (D-2) | 08 §12 (L-2, L-5); 06 §12 (D-2, D-5); 11 §8 | `docs/reports/stage8-summaries.md`: the numbers beside the proposal's targets (pre-warm, first token, whole summary), the request and token counts against the budget, the sample. A test holds `env.sample` to the variables every Compose file reads |
| 8.9 The milestone gate | the whole path with summaries on the recorded corpus and on the live one (`demo.py`), opened in the application; the live one in two parts with `summary` bound from the start: one pre-warm after each part, and the summaries the second part staled; a milestone-wide review and an over-engineering audit; README and AGENTS | 12 M-demo; 06 §10; 08 §10; 11 §10 | **M-demo gate**: 06 §10 criteria 3 and 4; the chat rows of 08 §10; upload to a served map with summaries on the recorded corpus; the live corpus's run reported beside it; `docs/reports/mdemo-upload-to-map.md`. Stop for the owner |

Order. Step 0, then Step A, merged before any code. Then 6.1; 6.2 beside 6.3; 6.4, 6.5 and 6.6 after 6.3 (6.5
after 6.1's report), 6.7 after them, 6.8 after 6.4, 6.9 closes the stage. 7.1 after 6.2 and 6.3 are merged, 7.2 at
any time; both may run beside Stage 6's later packages; 7.3 after them; 7.4 after 7.3 and 6.7; 7.5 closes the
stage. 9.7 runs at any time after Step A. 9.1, then 9.2; 9.3 and 9.4 after 9.1; 9.5 at any time; 9.6 after 9.4
and 9.5; 9.8 closes the stage. 8.1 and 8.2 need nothing of Stages 6 to 9 and may be built beside them (8.2's smoke
needs the owner's key); 8.3 after 7.1; 8.4 after 8.1 and 8.3; 8.5 after 8.2, 8.4 and 9.3; 8.6 after 8.4; 8.7 after
8.5 and 9.6; 8.8 after 8.5 and 8.6; 8.9 closes the milestone. Migration numbers follow the merge order: a branch
rebased over a new migration renumbers its own, which is not yet merged.

If a gate fails, the order of remedies is the specification's: fix the code against the criterion; if the criterion
cannot hold as written, bring the correction to the owner as a PL row before the gate is re-run. No threshold of a
profile is tuned to pass a gate, since no gate of this milestone measures one.

## Existing code each work package builds on

| Work package | Reuse |
|---|---|
| 6.1 | `tools/parity/parity.py` (`prototype`, the capture pattern) and `entities.py` (the structural layer in the prototype's interpreter) |
| 6.2 | `ig_coordinator/rules.py` (`_coalesce`, `Raise`, `run_due`), `scheduler.py` (`Store`, `_apply`, `HOLD`), `api.py` (the refusal after a sealed batch, `retry`), `tests/test_rules.py`, `tests/pipelinetest.py` (`publish`, `bind`, `once`, `Crash`), `tests/pgtest.py` (`held`), `tests/test_operations_api.py`, `test_openapi.py` |
| 6.3–6.8 | `ig_common/worker.py` (`Worker`, `Task.finish`, `JobFailed`), `ig_common/profiles.py`, the process pattern of `ig_graph/__main__.py`, `tests/test_database.py` (the catalogue, the grants matrix), `tests/graphtest.py` and `tests/entitytest.py` (`reference_corpus`, `settle`), `tests/test_publish_epoch.py` (`applied`: epochs with both layers) |
| 6.9, 7.5, 9.8, 8.9 | `tools/compose/m2.py` and `corpus.py`, `tests/test_dual_pipeline.py`, `tests/test_latent_parity.py` (the fixture grown one batch at a time), `.github/workflows/parity.yml` (the stack job) |
| 7.1–7.4 | `ig_common/forms.py` (`words` for counts; `word_grams` gives a set), the ingestion process as the pattern of a worker beside a listener, `tests/ingestiontest.py` (texts, `add`, `seal`), `tests/pipelinetest.py` |
| 9.1–9.4 | `ig_navigation/api.py` (`READS`, `based`, `shown`, `served`), `expand.py` (`NODES`, `ARMS`, `walk`), `tests/test_navigation_reads.py` (`written`, the plan test), `ig_common/http.py`, `ig_common/migrate.py` (an administrator's migration) |
| 9.5, 9.6 | `deploy/compose/Caddyfile` (the snippets), `tools/compose/edge.py`, `tests/test_edge.py`, `scripts/check.py` |
| 9.7 | `tools/retrieval/embedder.py`, `gate.yaml` and `gateway.live.json` (the pattern and the routes), `tools/retrieval/profiles.json`, `tools/parity/fresh.py` (the service's extraction offline), `ig_entity/mentions.py` (`load`), `tools/parity/scale.py` (the engine offline) |
| 8.1, 8.2 | `ig_llm_gateway/api.py` (`Gateway`, the route and caller checks; the embeddings path stays as it is), `stub.py`, `services/llm_gateway/tests/test_gateway.py`. No event-stream code exists: 8.2 writes the first |
| 8.3–8.6 | `ig_common/http.py` (`create_app`, `role`), `ig_common/gateway.py` (`client`, `request`; 8.5 adds the streamed call), `tests/pgtest.py` (`held`), `ingestiontest.Gateway` (a fake gateway) |

## Left out of M-demo on purpose

| Item | Arrives with | Why it is safe |
|---|---|---|
| The calibrated analytics profile, the wanted level sizes, the entity term's weight | Stage 5 | owner's choice; the demo profile holds starting values the owner confirms at the Stage 6 gate, and no gate measures them |
| The comparison of level-1 communities with document labels (05 §10's quality row) | Stage 5, with the evaluation harness | excluded from the Stage 6 gate's claim (PL-53) |
| `reanalyse` and `repassport`; changing a bound `analytics` or `passport` profile | Stage 5, with the calibrated profile | decision 3 refuses the change; a new corpus takes a new profile |
| `analytics.changed_fraction`; a run time limit; sparsification of the supergraph | Stage 5's measurements | the policy is a run per epoch; the export has a statement timeout; a profile that sets sparsification is refused |
| Partitions of the per-run tables | Stage 5 | decision 6; pruning is a `DELETE` |
| A dynamic detection algorithm; local selectivity (A-4); more than two levels | when measured run time or evidence asks | ADR 0006; 05 §12 |
| Merges and splits of concepts | consolidation: its campaign with Stage 5, enabled or deferred in Stage 10 | `concept_redirects` exists and is read; tests plant rows |
| Language detection; stop words and tokenisation for languages without a list (G-11) | the first corpus that needs them | a chunk without a language takes the profile's default list, and the class-based weight still lowers common words |
| A chat adapter for the `openai` backend type; a self-hosted chat model | the first self-hosted chat server | the gateway's contract does not change; a route names its backend |
| Prompt caching and the batch interface of the chat provider | when summary volume makes them pay | the instructions every request shares are below the provider's minimum cacheable size, and the whole milestone costs about a dollar |
| Pre-warming by visits (D-3), deep analysis of a large node (D-4), question answering (O-6, N-5) | not in this version | 06 §12; 07 §12 |
| A WebGL renderer; a force-directed layout | when a served window holds more circles than a canvas draws smoothly | a map response is capped; only `map.js` draws |
| `events:stream`; live pipeline progress in the application | Stage 10 | the application polls status |
| An identity provider, TLS at the edge | O-5; the first shared environment | development identities only |
| A GPU image; the extractor in the stack, on a GPU or on the processor for small additions; Stage 5's scale gates | Stage 5 | models run on the host, and the live sequence is one scripted command; no scale gate is claimed |
| A map of a kept run other than the served one | when two runs must be compared by eye | the health report already takes a `run_id` |
| A browser test in CI | when the application has logic a node test cannot reach | pure functions are tested in node; the walk is by hand with screenshots |

## Working rules for every PR

- Branches `mdemo/wp<n>-<slug>`, each PR against `develop`; dependent branches are built on each other and rebased
  after each merge; no stacked PR bases. Merged migrations are never edited: a change is a new migration.
- Tests first; a hand-made mutant per new rule, each killed by a failing test. Local gate before a push:
  `scripts/check.py` (lint, types, tests in one process, contracts) and a scan of the branch diff for machine paths
  and wording that is not data-agnostic.
- Per PR, an independent read-only review of the diff. At each stage gate: a full review and an over-engineering
  audit of the stage, fixes, the gate re-run, then a stop for the owner.
- Documents, code, commits, PR titles and bodies in English; issue text in Ukrainian; README in Ukrainian, kept
  current by every PR that closes a work package.
- The prototype is read-only and never named by location in the repository; local inputs reach tools through
  environment variables. No `.env` is read or printed; the key reaches the gateway by `--env-file` only.
- Models: Claude Haiku through the gateway in WP8.2's smoke, WP8.8 and WP8.9 within the budget of decision 26;
  Qwen3 and GLiNER on the host for WP9.7 and the live upload, one at a time, after a free-memory check. No other
  model runs.
- A service that gains a third-party import gets it in its own `pyproject.toml`, the lock is updated, and its image
  is built and started once before the PR.
- A deviation from an SSD found while coding is fixed in the SSD in the same PR and recorded in the traceability
  matrix. No module grows past 1,000 lines.
- Compose tests use their own project name and ports and are removed with their volumes; the owner's containers and
  checkout are never touched.

## Verification

| Gate | How it is proven |
|---|---|
| Every PR | `uv run --no-sync python scripts/check.py` against a Compose PostgreSQL; `node docs/ssd/tools/check-contract-names.mjs`; CI's gate and parity workflows |
| Stage 6 | the unit and integration tests of 6.2 to 6.8; the one-batch-at-a-time run of the reference fixture; then `docker compose up --wait`, the recorded reference corpus, and `tools/compose/demo.py` shows eight epochs, a succeeded run on the eighth as `last_run` of the corpus, every concept in one level-1 and one level-2 community, and the structural health markers against the reference |
| Stage 7 | the reconciliation tables case by case; then on the stack with the texts, a passport for every active concept and community and the newest passports events on the last basis, again with the gateway stopped; the planted merge and split through real jobs |
| Stage 9 | the statement, bound and resolution tests; the edge tool with the files route; then `demo.py` to a served layout, the API walk, the walk in a browser with screenshots, the gateway-stopped case, and the live upload to a map |
| Stage 8 / M-demo | the gateway's chat tests against the stub and the ten-request smoke; the claim's interleavings; then the stack with `demo.yaml` and the owner's key: pre-warmed and on-demand summaries on the reference corpus, the measurements, and the whole path on both corpora opened in the application |

## Risks

| Risk | Handling |
|---|---|
| No library has the four properties under a licence the owner accepts | 6.1 runs first and reports before any analytics code; the fall-back is the copyleft candidate by the owner's decision, or no warm start at level 2 with the loss reported |
| The demo profile's starting values read poorly (a crowded top level, or one circle) | they are uncalibrated; the gate reports a grid around them and the owner picks the default before Stage 9; calibration proper is Stage 5 |
| The entity term makes the supergraph dense | the gate reports the edge count by term; sparsification stays refused until a measured count asks for it |
| The coalescing raise loses or doubles a trigger | 6.2 proves it on forced interleavings before any handler depends on it; the handlers work through the newest epoch, so a missed raise delays and never skips |
| A run or a refresh holds a long transaction on the system of record | the export is one read with a statement timeout; the computation holds none; the write is one short transaction (decision 5) |
| Passports are dominated by function words or by one long chunk | stop words as data, applied also to a chunk without a language; the class-based weight; the owner reviews a sample at the gate before the map is built on them |
| The modularity marker differs between the two interpreters' library versions | the capture records the version; a difference beyond the tolerance is reported and brought as a PL row, not tuned |
| The packing library is unmaintained or differs across platforms | 9.2 decides after a determinism test on Linux and the host; the port is about a hundred lines with its own test |
| The hand-made stub drifts from the provider's wire format | the adapter is the SDK's own client pointed at the stub over a socket; the smoke after 8.2 runs the same code against the provider and leaves its recorded stream as the stub's fixture; 8.8 runs it at volume |
| The provider declines, limits or times out | mapped to the common errors; a summary is `failed` with a cool-down and the passport stays; pre-warm skips the node; the request budget stops a runaway |
| A load brings an epoch, a run and a pre-warm per batch while a paid model is bound | `demo.py` holds the analytics process until the load's last epoch, so the coordinator raises one queued run: one run, one layout, one pre-warm; the request count is kept in a local file across restarts and Compose projects |
| The key leaks into a log, an image or the repository | it exists only in the gateway's environment; diagnostics leave secrets out (tested); the diff scan and `.gitignore` cover `.env`; no tool prints it |
| Chunk text leaves the deployment | the owner's decision (L-5 for chat); a corpus that may not leave binds no `summary` profile and keeps its passports |
| The live upload's concept layer is poor under an offset chosen by count alone | it is a demonstration and is reported as one; the recorded corpus carries the gates |
| GPU memory or disk runs out | one model at a time after a free-memory check; two small CPU images; M2's gate stack is removed in Step 0 |
| Navigation's module passes the line limit | the map and community statements go to `map.py`, the layout to `layout.py` |

## Independent design review of 2026-12-07: dispositions

Two reviewers read the draft against the code and the specifications, one the pipeline side (decisions 1 to 14),
one the serving side (decisions 15 to 30). Neither changed the milestone's shape. Every finding was applied except
where the row says otherwise.

**Pipeline side**

| # | Finding | Checked against | Disposition |
|---|---|---|---|
| P1 | must-fix: "eight epochs, a run after each" cannot hold: the import seals all batches at once and one worker grows before it publishes | `ig_ingestion/journal.py` (the sealing loop), `rules.py` (`_coalesce`), the graph process's one latent worker | the gate asks for a run on the last epoch; the per-batch share comes from a one-job-at-a-time test (PL-53, WP6.9) |
| P2 | must-fix: the lineage of a run that gets no community-passport job is never applied | `rules.py` (`_communities_after_run`, `_communities_after_passports`) | the set-based close in WP7.4 (decision 14, PL-58) |
| P3 | a run's member can lack stored parts | 04 §7 (the epoch as a lower bound) | left out of the sums and counted (decision 14) |
| P4 | cancelling a dead epoch- or run-scoped job strands the corpus; retry already covers it | `routines.sql` (retry; the key a cancelled job keeps), `api.py` | decision 4 rewritten; the PL row, the migration and the proof removed |
| P5 | the level-2 start by predecessor loses the level under the demo profile and needs lineage before detection | 05 §3.1, §7.2 | the start is defined on concepts (decision 7, PL-55); 6.5 no longer waits for 6.6 |
| P6 | `stale_shift` need not move to the passport profile | 06 §5 (the row's `summary_profile`), `profiles_v1` | it stays in the summary profile (decision 11) |
| P7 | stop words "of the chunk's language" filter nothing: no chunk has a language; `word_grams` returns a set | migration 0010, `ig_common/forms.py` | a default list for a chunk without a language; counts from the word list (decision 12, WP7.2) |
| P8 | nothing proves that a run on an unchanged graph continues every community | 05 §10; 06 §10 criterion 4 | WP6.1's third property and a proof row in WP6.7 |
| P9 | pruning against consumers that name an older run | 10 §8 rule 5; 05 §7 | a default of three, and both consumers' behaviour stated (decisions 6, 15) |
| P10 | criterion 1 "on the last basis" fails literally for an untouched concept | 06 §7.6; 10 §8 | PL-58 fixes the reading; `demo.py` checks it |
| P11 | the raise: fields missing, the key expression duplicated, two queued jobs possible, `analytics:run` without the hold | `routines.sql` (`enqueue_job`, release), `scheduler.py` | decisions 2 and 3, and WP6.2's proofs |
| P12 | the resilience rows' "same final counts" depend on timing | 09 §11; 11 §8 | PL-53 names the counts compared |
| P13 | modularity is reproducible by the prototype's stated method; the export lacks the co-mention pairs; no tolerance | 05 §3, §7.4 | decision 10, WP6.4, WP6.8, PL-56 |
| P14 | the gate claimed the label-comparison row | 05 §10 | left out to Stage 5 |
| P15–P18 | the refusal's mechanics; what `analytics:run` returns; planting a merge and a split; positive weight as the edge rule, sparsification | `api.py`, coordinator OpenAPI, 06 §10, 05 §3 | decision 3, PL-51, WP7.5, WP6.4 |
| P19 | components bound the level sizes under the demo profile | the engine's related pairs; 05 §10 criterion 2 | decision 9, the risk row and an open item for the owner |
| P20–P23 | `communities_v1.chunks`; PL bookkeeping; the unsupported-kinds set, 7.1's lists and migration numbers; proofs larger than their rows | 10 §8, `scheduler.py`, `ig_common/migrate.py` | PL-52, PL-51, PL-54; WP6.2, WP7.1, Order; determinism without a second database, no memory measurement in 6.1 |

**Serving side**

| # | Finding | Checked against | Disposition |
|---|---|---|---|
| S1 | must-fix: the validator omitted passports and summaries | 07 §6.1 (caching), navigation OpenAPI (`getMap`) | decision 15, PL-59, proof rows in 9.3, 9.4 and 8.5 |
| S2 | must-fix: text shown before validation, and no event for the parsed result or a repair | 06 §6.1 (the events) | decision 24 (body first, a closing `summary` event), PL-63 |
| S3 | must-fix: the SDK cannot be driven through the gateway's transport seam | the provider's SDK reference; `ig_llm_gateway/api.py` | the adapter owns its client; tests over a socket (decision 21) |
| S4 | a chat probe would tie ingestion's start to the chat provider | `api.py` (`lifespan`, `ready`), `compose.yaml` | taken further: a chat route has no probe (decision 22) |
| S5 | mapping errors by status alone is wrong inside a stream and for configuration errors | the SDK's error reference; `_failure` | a mapping by class and type (decision 22) |
| S6 | "generated equals committed" could not pass: every `422` is dropped; test pins unnamed | `ig_common/http.py`, `tests/test_openapi.py`, `tests/test_navigation_reads.py` | WP8.1, WP8.3, WP9.1, WP9.3 name the edits |
| S7 | when pre-warm runs, how the two `thinking` settings are compared, where the budget stops | `rules.py`; coordinator OpenAPI | decision 26; 9.8 binds every kind but `summary` |
| S8 | two override files would mount one routes file | `gate.yaml`, `gateway.live.json` | one override file and three routes files (decision 27) |
| S9 | no streaming code exists to reuse | the repository's Python; `ig_common/gateway.py` | WP8.2 and WP8.5 name the pieces; reuse rows corrected |
| S10 | the claim's open cases: an absent row, a late writer, a reader that leaves, a waiting stream | 06 §6.1, §7.5, §7.6 | decision 25, WP8.3, WP8.5 |
| S11 | navigation's authentication to description was missing | 06 §6.1; 10 §9 | a service token (decision 25, WP8.3) |
| S12 | `max_tokens` is shared with thinking | the model's migration notes | `length` wins over empty; a larger cap for the adaptive variant (decisions 22, 23) |
| S13 | the served run can be pruned | 07 §7.1; decision 6 | answered as no served run (decision 15) |
| S14 | the first provider call came at the milestone's end | the Order paragraph | a ten-request smoke after 8.2 (decision 26); 8.8 after 8.5 |
| S15 | the files route narrowed the refusal; rendering of untrusted strings | `Caddyfile`, `tools/compose/edge.py`; 11 §6 | decision 19, WP9.5, WP9.6 |
| S16 | "the assignment threshold" is several cosine-scale values | `ig_graph/engine.py`, `profiles.json` | a one-axis offset sweep (decision 28) |
| S17 | a live run beside the recorded mentions proves nothing about the host extraction | `ig_entity/mentions.py`, `extract.py` | its own Compose project; counted in the report (decision 30) |
| S18 | the reader role's details; a second Compose service was an avoidable deviation | `ig_common/migrate.py`, migration 0001, 11 §2.1 | one container, two roles; WP9.1 lists the grants |
| S19 | how criterion 4's unchanged second run is made | 06 §10 | WP8.6's proof says how |
| S20–S21 | the fallback's conditions; `system` messages and a prefill | 08 §7 rule 3; llm-gateway OpenAPI | decision 22 |
| S22 | `${NAME}` expansion is a second mechanism | `api.py` (`key_variable`) | kept, narrowed to parsed string values: the owner asked for the provider block in the environment, as in the reference project (decision 27) |
| S23–S25 | who delivers `title`; section references and the sibling order; a proof with description stopped; the caching row's reason | navigation OpenAPI; 07 §5, §7.2, §10 | WP9.4, PL-60, decision 16, WP8.5, the left-out table |

## External architecture review of 2026-12-07: dispositions

The owner passed on an architecture review of the specification set and of this plan. Each finding's premise was
checked against the repository before anything changed.

| # | Finding | Premise, checked against | Disposition |
|---|---|---|---|
| AF-01 | the demo profile (entity weight 0, both resolutions 1) fragments the top level and never uses the entity term | holds: 05 §3.1's demo table; a community must be connected (05 §10 criterion 2); the same point as P19. Its second half holds too: a second detection at the first level's resolution finds nothing to merge | applied: decision 9 starts from the review's values (1 and 0.5; 1 and 0.25), as starting values; the owner picks the default from the Stage 6 grid (PL-54, WP6.5, WP6.9) |
| AF-02 | the export and the concept refresh's repair take in concepts of a batch that is not yet published | holds: 04 §7 and 05 §6 call the epoch a lower bound; 10 §8 gives `created_batch_seq`, `assigned_batch_seq`, `batch_seq` and `through_batch_seq` | applied: both leave out what is newer than their epoch's batch (decisions 5, 13; WP6.4, WP7.3). Values changed in place cannot be bounded and stay a lower bound; decision 14 keeps its count of members without parts |
| AF-03 | the claim misses a rebind's staleness, has no column for the cool-down, and a waiting stream hangs on a failure | holds: 06 §5 (`summaries` has no change stamp), 06 §7.1 (the view makes a rebound row stale) | applied: decision 25, WP7.1, WP8.3, WP8.5, WP8.6. One column, `updated_at`, serves the cool-down too |
| AF-04 | the validator cannot see a summary's change of state, a rebind or a removed passport | holds: 10 §8 (`summaries_v1` has `generated_at` only) | applied: decision 15, PL-58, PL-59, WP7.1, WP9.3 |
| AF-05 | coalescing checks only queued jobs; `analytics:run` hides a dead earlier job | first half does not hold for the code: the scheduler takes the highest sequence over every job of the key (`scheduler.py`, `Store.key`); only 10 §5.1's wording is narrower. Second half holds (the claim rule blocks behind a dead job) | the wording is corrected and `analytics:run` is `conflict` on any dead job of the key (decision 3, PL-51) |
| AF-06 | the live extraction runs in the prototype's interpreter; no 100 to 200 article run and no incremental step | partly: the host tools import only the repository's code and borrow an interpreter with GPU packages; 12 §1 does not forbid that. The roadmap's M-demo row does name 100 to 200 articles, and the recorded import seals all batches at once | applied: the upload in two parts and a larger titles file for the owner's approval (decision 30, WP9.7, WP9.8). Not taken: a second GPU environment (the host's disk) and the extractor on the processor inside the stack (an image with the model; left to Stage 5) |
| AF-07 | the `summary` event's fields; a brittle sentence count; several rows of `communities_v1` for one community; a chunk count that counts a chunk once per concept | holds, except that 06 §6.1 already lists `links`: this plan had dropped `basis`. 10 §8 gives `communities_v1` a row per kept run | applied: decision 24 (06's event, validation by length, line-buffered split), decision 18 (one row, bounded following), PL-52 (`memberships`, named for what it counts) |
| AF-08 | the root path is not a file; a proxy timeout could cut a summary stream during its repair | first holds. The proxy's timeout bounds the response header only, which a stream sends at once (`Caddyfile`) | applied: the root answers `index.html` (decision 19, WP9.5); WP8.5's proof covers a repair, with explicit flush settings if it needs them |
| AF-09 | README placeholders; `events:stream` claimed; no column lists for the `pipeline_api` views; PL rows not folded into the specifications | only the second holds: the README names `events:stream`, and the coordinator serves `/events` only. The README has no placeholder, 10 §8 lists every `pipeline_api` view's columns, and Step A already edits the named sections | Step A corrects the README's line; nothing else to change |

The review's later-stage suggestions (a map of a chosen run, a chat adapter for a self-hosted server) are in the
left-out table.

**Second external review: approved with conditions**

| # | Finding | Premise, checked against | Disposition |
|---|---|---|---|
| R1 | the demo profile in the specification still cannot draw a map; nobody may code Stage 6 from 05 §3.1 as it stands | holds: 05 §3.1 is unchanged until Step A | already ordered: Step A, with PL-54, merges before any code; WP6.3 now names PL-54's values as the profile's source |
| R2 | both front pages point elsewhere: the project README says M3 follows M2 and lists `events:stream`; the specification README says nothing is implemented and names latent parity as the first milestone | holds: the project README's roadmap table and "after M2" paragraph; the specification README's banner and its "recommended first milestone" sentence | applied: Step A corrects both in the same PR (PL-50) |
| R3 | "level 2 is coarser" as a pass or fail on the reference corpus can fail a correct library | holds: a lower resolution need not give fewer communities on every graph | applied: required on a planted graph that must merge, reported on the reference corpus (WP6.5) |

**Third external review: approved with conditions**

| # | Finding | Premise, checked against | Disposition |
|---|---|---|---|
| MD-01 | the two-part upload contradicts "one pre-warm" (decisions 26, 30); while the entity process catches up, every batch brings an epoch, a run and a pre-warm on a paid model | holds: an epoch is enqueued when both layers have applied its batch, and `description.prewarm` follows every community-passports event, uncoalesced (`rules.py`: `_epoch_after_structural`, `_after_community_passports`); the latent layer is idle by then | applied as proposed: the analytics process is held until a load's last epoch, `summary` is bound from the start, and each part of the live upload is one run and one pre-warm (decisions 26, 30; PL-64; WP9.7, WP8.8, WP8.9). The two-part report thereby compares two consecutive runs |
| MD-02 | the demo profile leaves the two lineage thresholds unset, so a merge or a split is a death and a birth without successors | holds: 05 §3.1's demo row and 05 §7.3; decision 8 had kept it | applied: the demo profile starts from `containment` 0.5 and `size_change` 0.25, starting values like the others and the owner's to change at the Stage 6 gate; the unset case moves to a test profile; Stage 7's planted merge and split run under the demo profile (decisions 8, 9; PL-53, PL-54; WP6.3, WP6.6, WP7.5) |
| MD-03 | the export can meet a related pair that ends at a concept beyond its epoch, and a chunk retired by a later batch; passports and term rows of retired communities are never removed | the first holds for pairs: related pairs are rewritten in place. For chunks it holds only until the latent layer applies the retiring batch; after that the membership is gone and the lower bound stands (`ig_graph/latent.py`). The second holds: 06 §7.3 removes nothing for communities, unlike 06 §7.2 for concepts | applied: pairs are kept between exported concepts only, and a chunk is current by the epoch's batch, as `ig_entity.resolve` tests it (decisions 5, 13; WP6.4, WP7.3); the community job removes the passports and term rows of communities that are not `active` and computes a level's totals over the run's communities (decision 14, PL-58, WP7.4) |
| MD-04 | no token for a claim; the application clears a readable stale summary on an error; an empty links line and link numbers; the request counter is lost at a restart | all four hold: decision 25 did not say how a lost claim is known; 06 §7.1 keeps the earlier text through `generating` and `failed`; decision 24 required links within a list that can be empty; the counter is in the gateway's memory. The streamed cut-off was already decision 22's rule | applied, without the proposed `claim_id` column: the claim's own `generating_until` is the token (decision 25, WP8.3). The application shows the stale summary again (decision 24, WP8.5, WP8.7); links are stored as node references and may be none (WP8.4); the count is kept in a local file (decision 26, WP8.8); the streamed cut-off is a proof row of WP8.2 |
| MD-05 | `GET /map` with `parent` and the default `level` returns nothing; a jump to another branch has no coordinates; an added cosine offset can pass 1; default privileges need `FOR ROLE` | the first three hold: 07 §6.1 and the contract default `level` to the top level, `NodeDetail` has no position, and the parity profile's soft-merge bound is 0.55. The fourth is the repository's pattern already: migration 0001 sets default privileges per migration role | applied: the level follows from the parent (decision 17, PL-60, WP9.4); node details carry the position (decision 18, PL-59, WP9.3, WP9.6); the sweep's axis is a factor on the cosine distance, with related pairs counted (decision 28, WP9.7); WP9.1 names the pattern |

Not verifiable from the repository, so each is a named check in its work package: the three libraries' properties
and licences (6.1); the prototype's marker definitions (6.1); that the proxy passes an event stream unbuffered and
the middleware a streamed body (8.2, 8.5); the provider's wire format, the image's certificates and the SDK version
(Step 0, the smoke of 8.2).

## Open for the owner (not blocking)

- **The detection library's licence**, if 6.1 finds that only a copyleft library has all four properties. Decided
  2026-12-08: `leidenalg` is accepted (PL-72).
- **The demo profile's values.** Decision 9 starts from weights 1 and 0.5 and resolutions 1 and 0.25 in place of
  05 §3.1's 1 and 0, 1 and 1. The Stage 6 gate shows a grid around them, and the default the map is built on is the
  owner's pick from it. The profile also sets the two lineage thresholds 05 §3.1 leaves unset (`containment` 0.5,
  `size_change` 0.25), so that a merge or a split names its successors on the map; they are the owner's to change
  at the same gate. Decided 2026-12-08: level-2 resolution 0.5, the rest as started (PL-77).
- **The larger live corpus.** A titles file of about 150 articles is proposed in WP9.7's PR; its content is the
  owner's to approve or replace. Without it the live run stays on the reference list. Decided 2026-12-09: the 110
  titles are approved; the source answered `429` to 30 of the 150, so the run kept 120
  ([Stage 9 report](../reports/stage9-mind-map.md#the-larger-list)).
- **The key and the budget.** The key is first needed for the ten-request smoke after WP8.2, then from WP8.8;
  without it the smoke opens WP8.8 instead. Decision 26's budget of 2,000 requests is a proposal.
- **Three reviews by eye:** the passport sample (Stage 7), the map (Stage 9), the summary sample and its language
  rule (Stage 8, D-2). Decided 2026-12-09: the passports and the map read well enough for now, and the map's
  two-hop expansion time is acceptable. The summaries stay open.
- **Stop-word lists:** the default passport profile carries English and Ukrainian and applies their union to a
  chunk without a language; another language is added as data when a corpus needs it.
- Carried from M2: the 0.02 margin sentence of 07 §10; uploading the same bytes after a `DELETE`; the `ETag` while
  the latent branch is stalled; the cold dense scan and search time (Stage 5).
