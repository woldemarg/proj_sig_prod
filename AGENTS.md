# AGENTS.md

InsightGraph v4 rebuilds a dual-graph prototype as services on one PostgreSQL cluster. The specification is in
`docs/ssd/` (start at `docs/ssd/README.md`); the current milestone's plan is `docs/plans/mdemo-upload-to-map.md`.

## Rule 0: the gate

Once per checkout: `uv sync --all-packages`. Before every commit that changes code: `uv run python scripts/check.py`
(stages lint, types, tests, contracts; name stages to run fewer, e.g. `check.py lint types`). A docs-only change runs
`check.py contracts`. CI runs the same script; the parity workflow also builds the images and runs the Compose
project end to end.

Run pytest in one process (no parallel workers). The database tests run when `IG_TEST_DATABASE_URL` names an
administrator of a server you can spare, such as the Compose project's; they create and drop their own database and
leave the service roles on the server. Without it they are skipped; CI sets it. Where `IG_REFERENCE_JOURNAL` names a
local copy of the reference journal, the tests that need its texts run (the journal import on the full journal, the
mention cache's import, the reference corpus's name layer) and the import tool takes the journal's text; CI has none.

## Layout

| Path | Holds |
|---|---|
| `libs/ig_common` | code shared by services, added when its first caller needs it; `ig_common.forms` holds the word forms (`canon`, `words`, `word_grams`) that `entity` and `navigation` share; `ig_common.gateway` is the LLM gateway's client of its callers (`ingestion`, `navigation`): requests, the route check of an embedding profile and vectors |
| `services/coordinator` | the coordinator; `ig_coordinator.rules` is the trigger table and its evaluator, `ig_coordinator.scheduler` the loop that applies it (an open campaign's events through the campaign's own read, the rest above the corpus cursor), `ig_coordinator.api` the operations API, campaigns included; `python -m ig_coordinator` runs the API and the scheduler loop in one process |
| `services/ingestion` | the ingestion service; `ig_ingestion.sealing` seals a corpus's pending changes as its next batch, `ig_ingestion.api` is the ingestion API, `ig_ingestion.worker` processes documents (`ig_ingestion.splitter` is the prototype's splitter, ported; `ig_ingestion.blobstore` the uploads by content hash); `python -m ig_ingestion` serves the API and runs the worker (`IG_BLOB_STORE_URL`: the upload directory; `IG_LLM_GATEWAY_URL`, `IG_SERVICE_TOKEN`: the gateway); `python -m ig_ingestion.journal` imports the reference corpus from the fixture (with `IG_REFERENCE_JOURNAL`, the local journal's text); `python -m ig_ingestion.loader` loads a directory of text files, or article titles fetched from their source, through the API and seals them; `profiles.json` is its parity profile set |
| `services/llm_gateway` | the LLM gateway; `python -m ig_llm_gateway` serves embeddings behind route keys (`IG_GATEWAY_CONFIG`: the routes file); `python -m ig_llm_gateway.stub` is the deterministic embedding model server of `dev` and `ci`, which replays a file of recorded vectors where `IG_STUB_REPLAY` names one |
| `services/graph` | the graph service; `ig_graph.engine` is the latent growth engine and `ig_graph.snapshot` its snapshot and membership weights, copied once from the prototype; `ig_graph.store` loads a growth run's concepts into the engine and writes back those a batch changed; `ig_graph.latent` is the `graph.grow_latent` handler, which applies a sealed batch to the corpus's active run, or replays a `regrow` campaign's batches into the campaign's own run and switches it in; `ig_graph.epochs` is the `graph.publish_epoch` handler, which publishes a batch that every bound layer has applied, or a change of another cause, as the corpus's next epoch; `ig_graph.structural` is the `graph.build_structural` handler, which applies a resolved batch's link changes to the structural and name layers, or re-evaluates the whole corpus under a `restructure` campaign's profile (a threshold sweep), or applies a `reresolve`'s net change; `python -m ig_graph` registers its default profile set (`profiles.json`: the growth parity and the structural `absolute` profiles), serves `/health`, `/ready` and `/metrics` (each corpus's latest batch statistics and its retired ratio) and runs two workers, `graph-latent` (growth and epochs) and `graph-structural` |
| `services/entity` | the entity service; `python -m ig_entity` loads the model of the extractor profile `IG_ENTITY_MODEL` names (`stub` by default, or `parity`; a real one needs the `model` extra), registers its profile set (`profiles.json`: the parity and `stub` extractors, the `exact` resolution), serves its health and runs `entity.extract` (`extract.py`) and `entity.resolve` (`resolve.py`: a batch, or a `reresolve` campaign's replay of the corpus in temporary copies) on two worker threads; `python -m ig_entity.mentions` imports recorded mentions, before the journal import, from the text-free fixture or from the journal's mention cache |
| `services/analytics` | the analytics service; `ig_analytics.export` reads a run's export, the newest epoch's graph in one snapshot bounded by its batch, `ig_analytics.supergraph` weighs the supergraph's edges (AN-2), `ig_analytics.lineage` matches a level's communities with the previous run's into lineage events (05 §7.3) and `ig_analytics.profile` is the analytics profile's shape; `python -m ig_analytics` registers its profile set (`profiles.json`: the uncalibrated `demo` profile of 05 §3.1) and serves `/health`, `/ready` and `/metrics`; the run's handler arrives with WP6.7 |
| `services/navigation` | the navigation service; `ig_navigation.api` is the navigation API on the read contracts (`docs/ssd/contracts/navigation.openapi.yaml`), ready once every view and function it reads has what it expects (`READS`, `CALLS`); `ig_navigation.expand` holds its named statements and the bounding of a walk (`WALK`, `walk`); `ig_navigation.search` holds search's statements and the prototype's bridge ranking, ported (`BRIDGE`, `pinned`); `python -m ig_navigation` serves it (`IG_LLM_GATEWAY_URL`, `IG_SERVICE_TOKEN`: the gateway, which embeds a search's question) |
| `tools/parity`, `fixtures/reference` | latent parity against the prototype's reference run; the text-free fixture. `tools/parity/entities.py` captures the entity layer in the prototype's interpreter, from the journal's chunk texts and mention cache (`IG_REFERENCE_JOURNAL`): `mentions.json` (form ordinals per chunk) and `entities.json` (the structural layer after every batch, the name layer, 200 bridge cases); `structural` in it is the tests' reference build. `tools/parity/fresh.py` runs the service's extraction code on the journal's texts in that interpreter, on the GPU, against the cache (`docs/reports/stage3-fresh-extraction.md`). `tests/test_latent_parity.py` grows the fixture through the service path (marker `parity`: the parity workflow runs it, the gate does not); `tools/compose/m1.py` grows it through the Compose project to eight epochs, and `tools/compose/m2.py` with both layers (the Stage 3 gate; with `IG_REFERENCE_JOURNAL`, the name layer too); `tools/compose/corpus.py` binds a corpus to the default profile sets and loads a titles file or a directory through the loader in the ingestion image (`fixtures/reference/titles.txt`: the reference corpus's article titles); `tools/compose/edge.py` checks the proxy's routes, roles and refusals on the host; `e2e.py` (Stage 1 end to end) and `measure.py` (Stage 1's measurements) run inside the ingestion container |
| `tools/retrieval` | the retrieval gate's tools; `spike.py` measures built-in full-text search against the prototype's BM25 on the MuSiQue development questions (`docs/reports/stage4-lexical-spike.md`): `lexical` in the workspace's interpreter against a PostgreSQL server, `sql` the same for `lexical_search_v1` on the gate corpus, `compare` in the prototype's (`IG_PROTOTYPE_DIR`), each on the saved set (`IG_RETRIEVAL_DATA`); its query test runs with `IG_TEST_DATABASE_URL`. `gate_corpus.py` builds the gate corpus, a chunk per passage, through the Compose project (`build`, on the host; `profiles.json` holds its chunking and embedding profiles) and holds its name layer against the prototype's (`names`, in the prototype's interpreter; `docs/reports/stage4-gate-corpus.md`). `harness.py` is the M2 gate (`docs/reports/m2-prototype-parity.md`): `bridges` in the prototype's interpreter and `sets` on the gate corpus's database compare the bridge step's sets per question, `replay` writes the stub's file of recorded question vectors, `run` queries the service through the proxy on a split and judges it by the owner's rule, `vectors` checks the live run's question vectors; `embedder.py` is the live run's Qwen3 server on the host, in the prototype's interpreter |
| `scripts` | the gate |
| `deploy/compose` | the single-node Compose project: PostgreSQL, the migrations, the runtime roles' passwords (`deploy/postgres/credentials.sql`), the coordinator, the ingestion API (its uploads on a volume), the LLM gateway (`gateway.json`, its routes file), the embedding stub, the graph process (both its workers), the entity process, the analytics process (its memory limit: `IG_ANALYTICS_MEMORY_LIMIT`), the navigation API and the edge proxy (`Caddyfile`); `gate.yaml` is the retrieval gate's override file, which gives the gateway the gate corpus's route (`gateway.gate.json`: the stub replays recorded vectors; `gateway.live.json`: a server on the host) |
| `deploy/postgres/migrations` | every service's schema as forward-only SQL in one global order; `uv run python -m ig_common.migrate` applies it (`IG_ADMIN_DATABASE_URL`: an administrator). `deploy/postgres/routines.sql` is every function's live body, written by `tests/test_database.py` when it is stale; commit it with the migration, written on the PostgreSQL image that Compose and CI pin (another server version may print a body differently) |
| `docs/ssd` | specifications, decision records, contracts |
| `docs/plans`, `docs/reports` | milestone plans; spike, gate and milestone reports |

## Rules

- English for code, comments, documentation, commits and pull requests; Ukrainian for issue text.
- One issue, one branch (`m<milestone>/<id>-<slug>`, e.g. `m2/wp3.1-reference-capture`), one PR into `develop`. The
  owner merges.
- Names of jobs, events, read contracts and identifiers are defined only in
  `docs/ssd/infrastructure/10-contracts-and-data-models.md`. A deviation from a specification found while coding is
  fixed in that specification in the same PR and recorded in `docs/ssd/traceability-matrix.md`.
- A schema change is a new file `deploy/postgres/migrations/NNNN_<service>_<slug>.sql`, run as `<service>_migrator`;
  an applied file is never edited.
- Deployment configuration is `IG_*` environment variables, validated at start-up (`ig_common.settings`). Logs are
  JSON lines (`ig_common.logs`). Never commit secrets or `.env` files.
- Wording is data-agnostic: no example-topic words in code, tests, documents or PR text; test data is synthetic.
- No machine paths, folders outside the repository or environment names in the repository. Local inputs (the
  prototype, the reference journal) are reached through environment variables.
- `README.md` is the repository's front page, in Ukrainian, and is kept current: a PR that closes a work package or
  a milestone, changes what the Compose project runs or how it is run, how the gate or the demonstrations are run,
  or the roadmap's status, updates the README's status snapshot and roadmap table (milestone and stage status, the
  percent and its date) and its run instructions in the same PR. The percent is the share of roadmap stages done,
  the open stage counted by its merged work packages.
- No module grows past 1,000 lines. The growth engine stays its own module and its arithmetic does not change: the
  parity workflow runs on every change beside the gate, and must stay green.
