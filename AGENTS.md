# AGENTS.md

InsightGraph v4 rebuilds a dual-graph prototype as services on one PostgreSQL cluster. The specification is in
`docs/ssd/` (start at `docs/ssd/README.md`); the current milestones' plans are `docs/plans/demo-l3.md` and
`docs/plans/demo-l4-l2.md`.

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
| `libs/ig_common` | code shared by services, added when its first caller needs it: settings (`IG_*`, validated at start), JSON logs, HTTP and the roles, the migrations' runner, the profiles' registration, the job worker; `forms`, the word forms `entity`, `navigation` and `description` share, Cyrillic words as their lemmas (`pymorphy3`); `centring`, the vectors less their texts' script means under a growth profile's `script_means`, behind the extra `vectors` (numpy) that `graph` and `description` take; `gateway`, the LLM gateway's client; `model_store`, which lays the model files out in the `models` volume and checks them against `deploy/compose/models.json`, each model's only where it runs in the stack (`python -m ig_common.model_store`, run by `model-init`) |
| `services/coordinator` | the coordinator, `python -m ig_coordinator`: `rules`, the trigger table and its evaluator; `scheduler`, the loop that applies it; `api`, the operations API (profiles, corpora, progress, jobs, events, campaigns), where a corpus created without profiles binds the deployment's defaults (`IG_COORDINATOR_DEFAULT_PROFILES`) |
| `services/ingestion` | the ingestion service, `python -m ig_ingestion`: `api`, the ingestion API; `worker`, which splits (`splitter`, the prototype's, ported) and embeds documents, claiming only while the gateway serves the bound profiles' routes; `blobstore`, the uploads by content hash; `sealing`, a corpus's pending changes sealed as its next batch; `loader`, a load of article titles or text files, as the job `ingestion.load_articles` on a second worker thread and as a command (`python -m ig_ingestion.loader`); `journal`, the reference corpus's import from the fixture. It registers `profiles.json` (the parity set) and `live.json` (the `live`, `qwen3` and `gemini` embedding profiles, and the `multilingual` chunking profile) |
| `services/llm_gateway` | the LLM gateway, `python -m ig_llm_gateway`: embeddings and chat, whole or streamed, behind route keys (`IG_GATEWAY_CONFIG`, the routes file); `chat`, the `anthropic` backend; `vertex`, the `vertex` backend (Vertex AI's embeddings); `stub`, the deterministic model server of development and CI; `embedder`, behind the `local` extra, the stack's embeddings server of one model from a local folder |
| `services/graph` | the graph service, `python -m ig_graph`: `engine` and `snapshot`, the latent growth engine, copied once from the prototype; `store`, a growth run's concepts between the engine and the database; `latent`, `graph.grow_latent` and the `regrow` campaign; `structural`, `graph.build_structural` and the `restructure` and `reresolve` changes; `epochs`, `graph.publish_epoch`. It registers `profiles.json` and `live.json` (the `qwen3` and `gemini` growth profiles, and each one's `-multilingual` profile, centred by script) |
| `services/entity` | the entity service, `python -m ig_entity`: `extract`, `entity.extract` with the model `IG_ENTITY_MODEL` names (`stub`, or `multilingual` or `parity` with the `model` extra, or served by the remote GLiNER server whose route `IG_ENTITY_EXTRACTOR_URL` names); `resolve`, `entity.resolve` and the `reresolve` campaign's replay; `mentions`, the import of recorded mentions |
| `services/analytics` | the analytics service, `python -m ig_analytics`: `run`, `analytics.detect_communities`, which ties `export` (a run's input), `supergraph` (its edge weights), `detect` (two levels with `leidenalg`), `lineage` and `health` into one write; `profile`, the analytics profile's shape. It registers `profiles.json` (`demo`) and `live.json` (`multilingual`) |
| `services/description` | the description service, `python -m ig_description`: `passport`, a passport's parts without a database; `concepts` and `communities`, the passports' refresh after an epoch and after a run; `summaries`, a summary's claim and store; `generate`, the generation step (context, prompt, call, validation, one repair); `prewarm`, `description.prewarm`; `api`, the summary endpoint (`docs/ssd/contracts/description.openapi.yaml`) |
| `services/navigation` | the navigation service, `python -m ig_navigation`: `api`, the read API (`docs/ssd/contracts/navigation.openapi.yaml`), as the role `navigation_reader`, which writes nothing; `expand`, walks and their bounds; `served`, what the served run adds (a node's details, children, the map, the health report); `search`, search and the prototype's bridge ranking, ported; `summary`, the relay to the description API; `layout`, `navigation.build_layout`, as the role `navigation` |
| `web` | the map's page, static files the proxy serves without a token: `app.mjs` (the page), `api.mjs` (the API's client), `start.mjs` (the corpora's list and the demonstration), `map.mjs` (the view's arithmetic and the drawing, in the colours of the custom properties `PALETTE` names), `panels.mjs` (the panels, every string set as text), `sources.mjs` (a node's path, children and sources, and a document's text with its chunk marked), `corpus.mjs` (a corpus's documents, and files added under one submission and sealed), `epochs.mjs` (the epoch strip, the epoch the map is on, and the entity types), `sse.mjs` (a summary's event stream), `style.css`, `demo/titles.txt` (the demonstration's 150 article titles), `fonts/` (IBM Plex, under `OFL.txt`); tests in `tests/web/*.test.mjs`, which the gate's `contracts` stage runs with `node --test` |
| `deploy/compose` | the single-node Compose project, `compose.yaml` (the stub stack), and its overrides: `models.yaml`, the real models (`model-init`, the gateway on the routes file of the embedder `IG_EMBEDDER` names, `gateway.gemini.json` (Vertex AI, the default) or `gateway.qwen3.json`, or on its `-chat` twin when `IG_ANTHROPIC_API_KEY` has a value, and the extractor `IG_EXTRACTOR` names, `multilingual` by default or `parity`), with each open model where its address puts it, by the file it includes: empty, in the stack on the GPU from one model image, `embedder.yaml` (the Qwen3 server, `embeddings`) and `extractor.yaml` (the extractor in the entity process); with an address, on that server, `embedder.remote.yaml` (`IG_EMBEDDER_URL`, the gateway's Qwen3 route) and `extractor.remote.yaml` (`IG_EXTRACTOR_URL`, from the entity service's plain image); `cpu.yaml`, over `models.yaml`, the same models on the processor; `first_run.yaml`, the first run's walk (a stand-in article source); `gate.yaml`, the retrieval gate's recorded vectors. `models.json` is the model files' manifest and `Caddyfile` the edge proxy's. `env.sample`, at the root, lists every variable they read, and `tests/test_edge.py` holds it to them |
| `deploy/postgres` | `migrations/`, every service's schema as forward-only SQL in one global order (`python -m ig_common.migrate`, with `IG_ADMIN_DATABASE_URL`: an administrator); `routines.sql`, every function's live body, written by `tests/test_database.py` when it is stale and committed with the migration, from the PostgreSQL image that Compose and CI pin (another server version may print a body differently); `credentials.sql`, the runtime roles' passwords |
| `fixtures/reference` | the reference corpus without its texts: vectors, document and batch bounds, recorded mentions, the pinned numbers, the article titles |
| `tools/compose` | runs against the Compose project from the host: `edge.py` (the proxy's routes, files, roles and refusals), `e2e.py` (ingestion end to end, inside its container), `m2.py` (the reference corpus to eight epochs with both layers, against the pinned numbers), `demo.py` (the same to a served map with passports; `--model`, summaries from the chat provider, within a request ledger outside the repository), `first_run.py` (the start page's path through the API, with `first_run.yaml`) |
| `tools/parity` | parity with the prototype: `parity.py` (the latent engine against the prototype's reference run), `entities.py` (the entity layer's capture, in the prototype's interpreter), `fresh.py` (the extractor in the model image against the recorded mentions) |
| `tools/retrieval` | the retrieval gate: `spike.py` (lexical search against the prototype's BM25), `gate_corpus.py` (the gate corpus), `harness.py` (the gate's run, the bridge sets, the recorded question vectors and their check against an embeddings server) |
| `tools/topology` | the topology experiments of a growth profile under an embedding model, of the map's entity weight, of its top level's balance, of the extractor's threshold with the entity weight, and of the growth rule, the communities' grain and the entity term rehearsed for scale (`docs/plans/gemini-topology-experiments.md`, `docs/plans/multilingual-topology-experiments.md`, `docs/plans/entity-weight-experiments.md`, `docs/plans/domain-balance-experiments.md`, `docs/plans/joint-calibration-experiments.md`, `docs/plans/scale-rehearsal-experiments.md`): `topology.py` (a corpus's vectors and entity links with their scores and labels exported, the arms grown through the engine and the analytics service's markers, `shape` on any seed's saved graph or any quarter's, a named grid at any extractor threshold, entity kernel and resolution factor), `entity_layer.py` (the entity layers recounted over an arm's rows, kept at a threshold, less a label or borrowed from another load, the held-out entity cohesion, the entity term's card), `entity_kernels.py` (the entity term's kernels and frames, its scale and their screen), `joint.py` (the joint round's noise, shortlist and decision, and its controls), `scale.py` (the scale rehearsal's controls and stage decisions), `extraction.py` (the extractor's server against a public labelled set, against itself and without a label), `geometry.py` (the transforms, the geometry card, the cone ratio, the threshold transfer, the language groups), `verdict.py` (the pre-registered rules over the results, `--emit-profiles`), `embed.py` (the paid re-embedding arm, on the owner's word), `corpus.py` (the labelled multilingual set from public pages), `design.json`, `design-multilingual.json`, `design-entity.json`, `design-domains.json`, `design-joint.json` and `design-scale.json` (the arms and every rule parameter) |
| `tests` | the tests that span services (the pipeline, the database, the edge, the Compose files); each package's own tests sit beside it (`services/*/tests`, `libs/ig_common/tests`); marker `parity`: the parity workflow runs them, the gate does not |
| `scripts` | the gate, `check.py` |
| `docs/ssd` | specifications, decision records, contracts; the project's status in `12-implementation-roadmap.md` §2 |
| `docs/plans`, `docs/reports` | milestone plans; spike, gate and milestone reports |

## Rules

- English for code, comments, documentation, commits and pull requests; Ukrainian for issue text.
- One issue, one branch (`m<milestone>/<id>-<slug>`, e.g. `m2/wp3.1-reference-capture`), one PR into `develop`. The
  owner merges.
- An open PR is watched until it merges. Every comment and review thread on it, the owner's or a reviewer's, gets a
  reply in its thread: a finding that holds is fixed on the PR's branch with the gate rerun before the push, and its
  thread resolved naming the commit; one that does not hold, or is deferred to a named work package, stays open
  with the reason, for the owner. A reviewer posts its findings as comments on the PR, inline where the diff shows
  the line and the rest in one summary, as a review of type comment; it writes no report file into the repository.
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
- `README.md` is the repository's front page and a guide to deploying and using the system, in Ukrainian: a PR that
  changes what the Compose project runs or how it is run, how the demonstration runs or what the API offers its
  users updates it in the same PR. The project's status lives in `docs/ssd/12-implementation-roadmap.md` §2: a PR
  that closes a work package or a milestone updates its table, the percent and its date. The percent is the share
  of roadmap stages done, the open stage counted by its merged work packages.
- No module grows past 1,000 lines. The growth engine stays its own module and its arithmetic does not change: the
  parity workflow runs on every change beside the gate, and must stay green.
