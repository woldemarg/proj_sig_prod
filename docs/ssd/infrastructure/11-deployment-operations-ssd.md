# 11. Deployment, Operations and Observability Specification

| | |
|---|---|
| **Status** | Proposed |
| **Scope** | every deployable of [01](../01-target-architecture.md) and the infrastructure they share |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

This document states how the target system is packaged, configured, secured, observed and operated. It defines
requirements and conventions. It does not contain deployment files: none exist for the prototype ([Existing] the
`lac` repository has no container, Compose or cluster manifests; its only infrastructure is a Neo4j instance addressed
from `.env`), and writing them belongs to the implementation stages of the [roadmap](../12-implementation-roadmap.md).

Nothing in this document changes a running system.

---

## 2. Deployment topology

```mermaid
flowchart TB
    U["Users and operators<br/>(browser)"] --> RP
    EXT["Source systems<br/>(document upload)"] --> RP

    subgraph edge["Edge"]
        RP["Reverse proxy<br/>TLS, OIDC, routing, static web app"]
    end

    subgraph online["Online services (stateless, replicated)"]
        NAV["navigation-api"]
        INGA["ingestion-api"]
        COORD["coordinator"]
        DESA["description-api"]
        AGA["agent-api"]
        GW["llm-gateway"]
    end

    subgraph workers["Workers (claim jobs from the queue)"]
        INGW["ingestion-worker"]
        ENTR["entity-resolver"]
        GRL["graph-latent"]
        GRE["graph-epochs"]
        GRS["graph-structural"]
        ANW["analytics-worker"]
        DESW["description-worker"]
        NAVL["navigation-layout"]
    end

    subgraph gpu["GPU nodes"]
        ENTX["entity-extractor"]
        MS1["embedding model server"]
        MS2["chat model server"]
    end

    subgraph data["Data"]
        PG[("PostgreSQL<br/>schemas: ingestion, entity, graph,<br/>analytics, description, navigation, agent, pipeline")]
        BLOB[("Blob store<br/>source files, parsed text")]
    end

    subgraph obs["Observability"]
        OT["Telemetry collector"] --> BACK["Metrics, logs and traces back ends"]
    end

    RP --> NAV
    RP --> INGA
    RP --> COORD
    RP --> AGA
    AGA --> NAV
    AGA --> GW
    NAV --> DESA
    NAV --> GW
    DESA --> GW
    INGW --> GW
    DESW --> GW
    GW --> MS1
    GW --> MS2
    online --> PG
    workers --> PG
    ENTX --> PG
    INGA --> BLOB
    INGW --> BLOB
    online -.-> OT
    workers -.-> OT
    gpu -.-> OT
```

| Deployable | Kind | State | Scaling unit | Needs GPU |
|---|---|---|---|---|
| `ingestion-api`, `navigation-api`, `description-api`, `agent-api`, `coordinator`, `llm-gateway` | online | none | replicas | no |
| `ingestion-worker`, `description-worker` | worker | none | replicas | no |
| `entity-extractor` | worker | none (model weights in a cache volume) | one replica per GPU | yes |
| `entity-resolver`, `graph-latent`, `graph-epochs` (publishes epochs), `graph-structural` | worker, serial per corpus | in the database (`graph-latent` caches centroids in memory from Stage 5) | replicas only help with several corpora | no |
| `analytics-worker`, `navigation-layout` | worker, memory-bound | none between jobs | one | no |
| Model servers | external to this repository ([Proposed, PL-210] but for the one of `deploy/model-server`, section 2.1) | model weights | by the server's own means | yes |
| PostgreSQL | data | all durable state | vertical first; read replica for `navigation-api` when measured load asks for it | no |
| Blob store | data | source files | — | no |

Only the reverse proxy is reachable from outside. `description-api` and `llm-gateway` are internal.

[Proposed, PL-165] The ninth service, the agent ([13](../services/13-agent-ssd.md)), has one online deployable,
`agent-api`, in a container of its own. Users reach it through the reverse proxy; it keeps its state in the schema
`agent` of the same PostgreSQL, reads the graph through `navigation-api` and asks its model through `llm-gateway`, and
reaches no model server and no blob store. A process that stops leaves its running turns to their leases: they read as
failed, and their readers ask again. A second deployable of the same service, a server that offers the graph tools to
outside agents, is foreseen later (section 6.1 of the agent's [Toolset](../../agent/01-toolset-ssd.md)).

### 2.1 Reference packaging

| Stage of the roadmap | Packaging | Why |
|---|---|---|
| Stages 0–4, and Stages 6–9 on the M-demo path before Stage 5 ([12 §2](../12-implementation-roadmap.md#2-stages-at-a-glance)) | a single node; one container image per service; the deployables of one service run in one container, [Proposed] as threads of one process (table below); PostgreSQL and a volume as blob store on the same node | proves contracts and parity with the fewest moving parts |
| Stage 5 onwards | `entity-extractor` on GPU nodes of its own; [Proposed, PL-132] on the single node the open models already run on servers of their own where an address names one, the recommended placement | the extractor is the longest GPU job |
| Stage 8 onwards | `llm-gateway` and model servers deployed and scaled separately | provider independence |
| Stage 10 | the production platform chosen by the operator (O-4) | — |

[Proposed] Single-node reference: one container per service, not per deployable. Schemas, roles, contracts and jobs
are unchanged; splitting a container later is a change of entry point, not of code. Inside a container the
deployables run as threads of one process, selected by an entry-point flag; no process supervisor is used.

| Container | Runs | Notes |
|---|---|---|
| `proxy` | reverse proxy; the static web application | from Stage 4 (section 6); [Proposed] Caddy; in `dev`, one fixed token per role instead of an identity provider (O-5); the APIs' ports are not published, and callers reach them through it (PL-36); from Stage 9 it serves the files of `web/`, mounted read-only, without a token (section 6; PL-61) |
| `postgres` | PostgreSQL with the vector extension | lexical search on the built-in full-text index with a BM25 score computed in SQL (O-3); no other extension |
| `coordinator` | scheduler and operations API | |
| `llm-gateway` | the gateway | routes to a model server on the node or to an endpoint allowed by L-5 |
| `ingestion` | `ingestion-api`, `ingestion-worker` | blob store: a named volume |
| `entity` | `entity-extractor`, `entity-resolver` | `IG_ENTITY_DEVICE` = `cuda` or `cpu` |
| `graph` | `graph-latent`, `graph-epochs`, `graph-structural` | |
| `analytics` | `analytics-worker` | from Stage 6; its own memory limit |
| `description` | `description-worker`, `description-api` | from Stage 7 (the worker); `description-api` from Stage 8 |
| `navigation` | `navigation-api`, `navigation-layout` | [Proposed, PL-59] from Stage 9 the API runs under the read-only role `navigation_reader` and the layout worker thread under `navigation`, each with its own database address; before it the API alone, under `navigation` ([07 §9](../services/07-navigation-ssd.md#9-deployment-and-configuration)) |
| `agent` | `agent-api` | [Proposed, PL-165] no port published; ready without navigation or the gateway |
| model server | embeddings; chat from Stage 8 | external to this repository ([Proposed, PL-96] amended for the single node by `embeddings` below, and by PL-210 for `deploy/model-server`, section 2.1); optional when the gateway routes to an existing endpoint; on the M-demo path chat is a hosted provider's (section 6, Models; PL-62) |
| `model-init` | lays the model files out in the `models` volume and verifies them, then exits | [Proposed, PL-96] the override of real models only (below); from the `ig-common` image |
| `mlflow` | what a chat model was given and what it answered (section 7) | [Proposed, PL-195] the override `tracing.yaml` only; the published image, which runs as root, with the rest of the services' hardening; SQLite on the volume `mlflow`; the page on the loopback, without a sign-in; no service waits for it |
| `embeddings` | the gateway package's embeddings server ([08 §9](../services/08-llm-gateway-ssd.md#9-deployment-and-configuration)) | [Proposed, PL-96] the override of real models only; on the internal `models` network; the GPU |

Telemetry on a single node: JSON logs to standard output and `/metrics` on every process; [Proposed, PL-195] with a chat
provider, the traces of its calls in MLflow; the collector and its back ends (section 7) are added where the environment
has them.

[Proposed] In the Compose project's base file the gateway's stub is the only model server; from Stage 8 it also
answers the chat of the `summary` route (PL-62). The Stage 4 retrieval
gate ([07 §10](../services/07-navigation-ssd.md#10-testing-and-acceptance-criteria)) adds a Compose override file
(`deploy/compose/gate.yaml`) that gives the gateway the gate corpus's route. For the verdict run the stub answers it
with the recorded question vectors: `IG_STUB_REPLAY` names a file of one model's vectors by the text the gateway
sends, and a text the file lacks, such as the gateway's start-up probe, gets a seeded vector of their dimension.
[Proposed, PL-96] For the live-question run the stack's own embeddings server answers it: the model override (below)
serves the same route, and the run needs no override of its own. The base file is unchanged (PL-36, PL-48).

[Proposed, PL-64; replaced by PL-96] **The live runs of M-demo.** A corpus uploaded through the edge and processed by
real models (the live corpus) ran in a Compose project of its own, with its own volumes, so no recorded mention answered
for a text the host did not extract. The model override below replaced this path, and the history at M-demo's merge
keeps its files (PL-103). What follows is how it ran, the evidence of the M-demo gate
([report](../../reports/mdemo-upload-to-map.md)). Embedding was live: the ingestion worker embedded through the
gateway's route to the host's Qwen3 embeddings server ([02 §3.2](../services/02-ingestion-ssd.md#32-embedding-profile)).
Extraction was a host run ([03 §9](../services/03-entity-ssd.md#9-deployment-and-configuration)): the stack's entity
process was stopped while a part of the upload was uploaded and sealed; a host tool extracted the sealed texts with the
service's own code and imported the rows by text hash; then the entity process completed every job from the stored rows.
One model held the GPU at a time. In each part the analytics process was held while the load was sealed and the layers
caught up, so that a part was one run and one layout, and one pre-warm where `summary` was bound
([09 §6.1](09-orchestration-messaging-ssd.md#61-trigger-rules)).

[Proposed, PL-96] **Local models in the Compose project (M-run).** The embedding model and the extractor run inside
the project ([Proposed, PL-122, PL-132] or each on a remote server, the recommended placement, below), and the
host-run path above has left the repository, once the same corpus went through the stack's own models. The base file
stays the stub stack, so `dev` and `ci` need no model, GPU, key or download; real models are one override file,
`deploy/compose/models.yaml`:

- **The model files are fetched once, before the containers start**, into a directory `models/` at the
  repository's root, ignored by git and by image builds: one plain folder per model repository (the Qwen3 embedding
  model, and each extractor's model with the encoder its library reads: [Proposed, PL-117] the multilingual one, the
  default, and `parity`'s), each at the revision the manifest pins. [Proposed, PL-133] `scripts/stack.py up` (below)
  fetches the files the directory lacks, on the host; a copy from another machine is as good, since the manifest
  decides. Nothing downloads a model while an image of the stack is built or a container starts.
- **`model-init`** (`python -m ig_common.model_store`, a one-shot service) copies the files into the named volume
  `models`, each where its loader reads it: the embedding model as a plain folder; the extractors' models and encoders
  as the model hub's cache, under their snapshot folders, with the `main` reference the extractor checks. It
  checks every file against the committed manifest `deploy/compose/models.json` (the repository, the place in the
  volume, the size and the SHA-256), copies only when the volume does not already verify, and writes a marker holding
  the manifest's hash last, so an interrupted copy is done again. A missing or different file ends it with the file's
  name, and no model service starts. A new revision is a new manifest, and for the extractor a new profile.
  [Proposed, PL-120, PL-122] The manifest names the process that reads each model (`embeddings` or `entity`); where a
  model runs on a remote server, `model-init` is told so (`IG_MODEL_EMBEDDER=remote`, `IG_MODEL_EXTRACTOR=remote`)
  and neither asks for nor lays out that model's files, whose folders are then not needed; with both on
  servers it lays out none, and `models/` may be empty.
- [Proposed, PL-120, PL-122] **Where each open model runs** is its address, by the file `models.yaml` includes for
  it. Empty, the model is in the stack: `embedder.yaml` holds the embeddings server and `extractor.yaml` the entity
  process described below, on the GPU from the model image. With an address it is on that server:
  `embedder.remote.yaml` (`IG_EMBEDDER_URL`, an OpenAI-compatible server of the same model, which the gateway's Qwen3
  route then calls) runs no `embeddings` service and leaves only its name, under a profile never enabled, for an
  override such as `cpu.yaml` to merge into; `extractor.remote.yaml` (`IG_EXTRACTOR_URL`, the route of a GLiNER
  server) runs the entity process from the base file's image, without the `model` extra, `torch` or a model file
  ([03 §9](../services/03-entity-ssd.md#9-deployment-and-configuration)). The two are independent, and with both
  addresses no model image is built and no GPU is needed. [Proposed, PL-132] Both on servers is the recommended
  placement, which the sample's comments ask the operator to set; the sample leaves both empty, because a server that
  checks no caller makes its address the key to it. A model's texts then leave the deployment for its server. The
  gateway sends the Qwen3 server `IG_EMBEDDER_KEY` as its bearer token (`local` when empty, which a server that checks
  no caller ignores); [Proposed, PL-210] the entity service sends the GLiNER server `IG_EXTRACTOR_KEY` the same
  way, and no credential when it is empty.
- [Proposed, PL-210] **`deploy/model-server`** is a server of both open models for one GPU machine, a Compose project
  of its own that the stack reaches by those two addresses. It departs from this chapter in three ways. Its image
  builds download the models, at the manifest's revisions, since the machine holds no `models/` and its containers have
  no route out. The packages of its GLiNER image, `gliner` apart, are not pinned until a run on a GPU shows versions
  that work on NVIDIA's base image. And its containers fall short of the hardening of section 6, which says how.
- **One model image** runs the model processes in the stack: the gateway's and the entity service's packages with
  their model extras (`local`, `model`), from the one `Dockerfile` by build arguments, under one image name; every
  other image stays without `torch`. The build downloads wheels from the lock, never a model.
- **The model services** mount the volume read-only (the extractor's `HF_HUB_CACHE` names it), set `HF_HUB_OFFLINE`
  and `TRANSFORMERS_OFFLINE`, keep `HOME` and `HF_HOME` on the container's temporary file system, and take the
  host's GPU. The embeddings server is on the
  internal `models` network only, which has no route out; the entity process stays on its database's network.
- **The gateway** mounts the routes file of the embedder `IG_EMBEDDER` names, `gateway.qwen3.json` ([Proposed,
  PL-132] the default) or `gateway.gemini.json` (Vertex AI), or [Proposed, PL-188] the file's twin of the chat provider
  that `IG_CHAT_PROVIDER` names, `-anthropic` or `-openrouter`
  ([08 §3.1](../services/08-llm-gateway-ssd.md#31-route-configuration)); the choice is Compose's substitution, in the
  form that reads an empty value as unset (`${IG_CHAT_PROVIDER:+…}`), because a copied sample leaves the line empty. A
  key alone chooses nothing, so both providers' may be set. The same substitutions name the embedder's embedding and
  growth profiles and, with a chat provider, add `summary=default` and `agent=` the profile `IG_AGENT_PROFILE` names
  (`window-200k` unless set) to the deployment's default profiles
  ([09 §3.2](09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)).
  `scripts/stack.py up` reads the switch before anything starts: a provider that it does not know, or one whose key is
  empty, stops it; a key under an empty switch, and a profile larger than the window, are said and stop nothing. A start
  by `docker compose` alone with a mistaken name stops at the gateway.
  [Proposed, PL-117] One more, `IG_EXTRACTOR` (`multilingual` unless set, or `parity`), names both the default
  `extractor` and the model the entity process holds, so the stack binds only the extractor it runs; a corpus bound
  to the other one is served after the variable is changed and the project brought up again. A batch it received
  while the other extractor ran keeps a `dead` `entity.extract` job (`profile_mismatch` is not retryable, 09 §4), and
  the corpus's epoch stops at it; after the switch each such job is retried (`POST /v1/jobs/{job_id}:retry`, 09
  §3.2), so a deployment whose corpora are bound to `parity` sets the variable before it upgrades. [Proposed, PL-118]
  The variable names the default `chunking` too, the profile of the same name, whose chunks that extractor reads
  whole (960 or 1,024 characters).
  [Proposed, PL-109] It also mounts the host's Google credentials file that `IG_VERTEX_CREDENTIALS` names, read-only,
  at the path its own `IG_VERTEX_CREDENTIALS` holds; unset, it mounts `/dev/null`, which only a `vertex` backend would
  read. Under `gemini` the passages and the questions leave the deployment for Google Cloud; under `qwen3` nothing
  does while `IG_EMBEDDER_URL` is empty, and the Qwen3 server keeps serving under either, for the corpora bound to
  Qwen3. [Proposed, PL-132] Under `qwen3` no Gemini route is served, so while a corpus is bound to `gemini` ingestion
  claims nothing in any corpus and logs the route it misses
  ([02 §9](../services/02-ingestion-ssd.md#9-deployment-and-configuration)). One binding reaches that state and none
  leaves it, since a corpus's embedding profile does not change and no route removes a corpus, so a deployment with
  such a corpus sets `gemini`. [Proposed, PL-122] The
  routes files take the `embeddings` backend's `base_url` from `IG_EMBEDDER_URL`, which the model override sets to
  the stack's server, `http://embeddings:8090/v1`, when the variable is empty.
- **Start order.** `model-init` completed, then `embeddings` healthy, then the gateway, then ingestion; the entity
  process after `model-init` ([Proposed, PL-120] with a remote extractor, after the database's credentials only).
  [Proposed, PL-122] With Qwen3 on a server the gateway waits for no model service; its probe finds the server.
  Both model services have a start period long enough for a cold volume. Every service but the one-shots has the
  restart policy `unless-stopped`; after a host restart containers come back in any order,
  and the stack recovers by itself: the gateway probes a failed route
  again and ingestion claims nothing while it is not ready
  ([08 §7](../services/08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions),
  [02 §9](../services/02-ingestion-ssd.md#9-deployment-and-configuration)).

[Proposed, PL-104] **The models on the processor.** A host without an NVIDIA GPU adds a third file,
`deploy/compose/cpu.yaml`, over `models.yaml`: both model services take no GPU and set their device to `cpu`, and
the processor's speed sets three values that keep an embedding request inside the route's 60 s read time-out: the
model services' `OMP_NUM_THREADS` (8 for the embeddings server, 4 for the extractor, over the image's one) and
ingestion's `IG_INGESTION_EMBED_REQUEST_TEXTS` (8, not 32). The parity numbers stay pinned to x86-64.

[Proposed, PL-133] **One command.** `scripts/stack.py` brings the project up on Linux, macOS and Windows, with the
standard library of Python 3.9 or newer alone. `up` copies `env.sample` to `.env` when there is none and takes the
base file with `models.yaml`. When a model runs in the stack, it asks a container for the GPU and adds `cpu.yaml`
where there is none; a host whose own GPU Docker does not reach stops the start, so the processor is never a silent
fallback. It fetches the model files that `models/` lacks, each checked against the manifest's SHA-256, then builds,
starts and waits. `--cpu` forces the processor and `--stub` takes the base file alone. [Proposed, PL-195] With a chat
provider it adds `tracing.yaml` and prints MLflow's address; `IG_TRACE_DAYS=0` leaves the file out, the next `up` then
removes the container and keeps its volume, and a value the services would refuse stops the start. Any other command (`down`,
`ps`, `logs`) goes to Compose by the project's name, which finds the containers and volumes without the files. The
Compose files do not depend on the script, and `ci` does not use it.

`gate.yaml` stays the retrieval gate's, and replays recorded vectors; its live check runs on `models.yaml`, whose
routes file sends the gate corpus's route to the embeddings server.

The single-node reference is a Compose project; the cluster form is a chart per deployable. ADS, the
reference project, ships both forms for its services, with the gateway hardened in each (read-only root file system,
dropped capabilities, a network policy, secrets by reference); the same conventions apply here.

---

## 3. Environments

| Environment | Purpose | Data | Models |
|---|---|---|---|
| `dev` | a developer's machine; unit, integration and contract tests | fixtures; the reference corpus | stubbed gateway; imported mentions; the extractor's `stub` model (no GPU needed) |
| `ci` | every change: tests, contract checks, migrations against an empty and a populated database | fixtures | stubs, the extractor's `stub` model among them |
| `staging` | parity runs, benchmarks, end-to-end tests, rehearsal of campaigns and upgrades | the reference corpus; a scale corpus (section 8) | real model servers |
| `prod` | the operated system | customer corpora | real model servers |

Rules: an image is built once and promoted unchanged; configuration differs by environment, images do not. Production
data is not copied to other environments.

[Proposed] The extractor has a built-in `stub` model for `dev` and `ci`: it marks runs of capitalised words as
mentions, so no test needs a model, a GPU or a download. The real model is an optional dependency of the `entity`
service, installed only where it runs (its GPU image, the project's model image, arrives with M-run: PL-96); its
profile pins the model's revision, and its files are read offline from a local cache, never fetched at run time
(PL-28; [03 §3.1](../services/03-entity-ssd.md#31-extractor-profile)).

[Proposed, PL-62] Chat in `dev` and `ci` is the gateway stub's; no test calls a provider. A run with a hosted chat
provider uses the model override with [Proposed, PL-188] `IG_CHAT_PROVIDER` naming it and its key set (section 2.1). A
provider's block is environment variables, as in the reference project: `IG_ANTHROPIC_API_KEY`, `IG_ANTHROPIC_MODEL`
(default `claude-haiku-5-5`) and `IG_ANTHROPIC_BASE_URL`; [Proposed, PL-188] `IG_OPENROUTER_API_KEY`,
`IG_OPENROUTER_MODEL` (default `google/gemma-4-26b-a4b-it`), `IG_OPENROUTER_BASE_URL` and `IG_OPENROUTER_HOSTS`, the
hosts that may serve the model, empty for whichever the provider picks; Vertex AI's are `IG_VERTEX_PROJECT`, `IG_VERTEX_LOCATION` and `IG_VERTEX_CREDENTIALS` (PL-109).
[Proposed, PL-165] The agent's model at the chat provider is `IG_AGENT_MODEL`, the summaries' unless set, and
`IG_AGENT_CONTEXT_TOKENS` (200,000) states its window to the callers of the route `agent`; [Proposed, PL-188]
`IG_AGENT_PROFILE` names the profile of a new corpus, which has to fit that window. They are kept in a `.env`
file that is never committed, reach Compose through `--env-file`, and are named in the gateway's `environment` by the
override file, since an environment file alone only feeds Compose's substitution. The providers' reach the gateway and no other
container; the gateway's diagnostics leave the key out, as every secret (section 4), and no tool prints it.
`env.sample`, at the repository's root, documents every variable the Compose files read, the override files' included,
without a secret value; a test holds it to the Compose files.

[Proposed, PL-103] M-run replaces the live runs' override file with the model override, and removes with it what only
the host-run path and finished stages used: the live runs' override and routes files, the host tools of embedding
and extraction, the one-off measuring and checking tools, and the report and raw note that nothing names. The work
package that proves a replacement removes what it replaces, and the history at M-demo's merge keeps every removed
file.

---

## 4. Configuration

Three kinds of settings exist, and they must not be mixed:

| Kind | Examples | Where it lives | Changed by | Effect of a change |
|---|---|---|---|---|
| **Profile** | chunk sizes, the embedding model, extractor labels and threshold, growth parameters, degree caps, analytics resolution, prompts | `pipeline.profiles`, immutable, bound per corpus | an operator, through the coordinator's API | new work uses it; after a corpus's first sealed batch a per-batch kind changes only by a campaign, which also reprocesses existing data ([09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)) |
| **Deployment configuration** | URLs, pool sizes, concurrency, timeouts, limits, log level | environment variables and mounted files | a deployment | behaviour of the process, never the content of derived data |
| **Secret** | database credentials, service tokens, provider keys | the platform's secret store, injected as environment variables or files | a rotation | none on data |

The test that separates the first two: *would two runs with different values produce different rows?* If yes, it is a
profile parameter.

One exception passes the test and stays configuration: `ingestion`'s seal thresholds decide batch boundaries, and
boundaries shape the latent layer. The boundaries are recorded with each batch and every replay uses the recorded
ones, so a changed threshold affects only batches sealed after the change
([ADR 0005](../adr/0005-dual-graph-ownership-and-incremental-construction.md),
[04 §9](../services/04-graph-ssd.md#9-deployment-and-configuration)). Timer schedules are rows of `pipeline.timers`
([09 §9](09-orchestration-messaging-ssd.md#9-data-model)).

Conventions:

- Environment variables are prefixed `IG_`. Shared: `IG_DATABASE_URL`, `IG_LLM_GATEWAY_URL`, `IG_BLOB_STORE_URL`,
  `IG_OTLP_ENDPOINT`, `IG_LOG_LEVEL`, `IG_SERVICE_TOKEN`. Service-specific variables are prefixed with the service
  (`IG_INGESTION_...`, `IG_ENTITY_...`) and listed in section 9 of each service specification.
- A process validates its configuration at start-up and refuses to start on an invalid or missing value.
- A process reports its effective non-secret configuration and its build version on a diagnostics endpoint for
  operators ([Proposed] from Stage 4, with the edge; IM-20). [Proposed] Its answer leaves every secret out: database
  URLs with their credentials, service tokens and the proxy's role tokens (PL-36). [Proposed] It is `GET /diagnostics`
  of every process, for role `operator`, which the proxy routes at `/diagnostics/{service}`; it answers the version of
  each of the process's own packages and every setting the process loaded but those it declares secret (PL-47).
- [Proposed] The proxy's development tokens, one per role (section 6), are read from the environment with
  development defaults (`dev-<role>`), as the gateway's service tokens are (PL-36, PL-47).
- [Proposed, PL-96] Model files are a mounted input, checked against a committed manifest (section 5.4): which model
  a corpus uses is its profile's (the extractor profile pins the revision, the embedding profile names the model), and
  the files only have to be the ones the manifest names. The model hub's own variables (`HF_HUB_CACHE`,
  `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`) are set by the model override, not by a deployment, and so are
  `model-init`'s own: `IG_MODEL_SOURCE` (the mounted directory), `IG_MODEL_STORE` (the volume) and
  `IG_MODEL_MANIFEST`, and [Proposed, PL-120, PL-122] `IG_MODEL_EMBEDDER` and `IG_MODEL_EXTRACTOR` (`remote` where
  `IG_EMBEDDER_URL` or `IG_EXTRACTOR_URL` has an address, section 2.1; blank, `local`).
- [Proposed, PL-195] A service that calls a chat model, `agent` or `description`, reads where its traces go,
  `IG_MLFLOW_URL`, and for how many days they are kept, `IG_TRACE_DAYS` (0 to 3650; 14 unless set). Without the address,
  which `tracing.yaml` alone sets, or with 0 days it traces nothing. A deployment sets the days, for both services at
  once, and `IG_MLFLOW_PORT`, the page's port on the loopback (8090). MLflow's own settings are the module's
  (`ig_common.tracing`), not a deployment's.
- [Existing] The prototype reads a root `.env` with `V4_*` and engine keys (lac: `v4_entity_bridges/settings.py`). Those
  keys become profile parameters, not environment variables: they decide the content of the graph.

---

## 5. Data stores

### 5.1 PostgreSQL

| Topic | Requirement |
|---|---|
| Version and extensions | [Intended] the proposal targets PostgreSQL 16 to 18 with a vector extension and a BM25 extension. [Proposed, PL-151] PostgreSQL 17 at least, the version that Compose and CI pin: `navigation` compares names in lower case under its built-in collation `pg_c_utf8`, which 16 does not have, so that a letter's case is the same on every host. The vector extension must offer exact search and an approximate index. No BM25 extension is used: lexical search scores BM25 in SQL over the built-in full-text index (O-3 in [01 §16](../01-target-architecture.md#16-open-questions), decided 2026-12-07). The deployment therefore needs the vector extension only. |
| Schemas and roles | per service: one schema, one `*_api` schema, a migration role and a runtime role. The migration role owns both schemas and every object in them and applies the service's migrations. The runtime role has usage on them and the data rights its process needs, `SELECT` on the `*_api` schemas it is entitled to read, and `EXECUTE` on the `pipeline` functions that [09 §3.1](09-orchestration-messaging-ssd.md#31-database-functions-used-by-every-service) gives it. Views in `*_api` run with their owner's rights, so a consumer needs no right on the underlying tables. [Proposed] The runtime role is named after its service, and `navigation-api` adds a read-only role from Stage 9 (section 6); the coordinator's schemas are `pipeline` and `pipeline_api`. The migration role is `<service>_migrator`, cannot log in and holds the rights of its runtime role, so its views can read the contracts its service consumes. The `*_api` schemas a role reads are those whose contracts list it as a consumer in [10 §8](10-contracts-and-data-models.md#8-read-contracts). Every runtime role may read the migration ledger `public.schema_migrations`, which readiness checks ([09 §10](09-orchestration-messaging-ssd.md#10-deployment-and-configuration)). |
| Migrations | each service ships versioned, forward-only migrations for its own schema, applied by its migration role before the new version starts. [Proposed] The migrations of all services form one sequence, because a view of one service may read another's contract: each file names its service and runs as that service's migration role; the first, run by the cluster administrator, creates the roles and schemas. An applied file never changes. A change to an `*_api` view follows the compatibility rules of [10 §10](10-contracts-and-data-models.md#10-versioning-and-compatibility). |
| Partitioning | the tables that grow with the corpus are partitioned by corpus; per-run tables by run. A corpus or a run is dropped as a partition, not deleted row by row. Keys of a partitioned table include its partition key. [Proposed] Until the first operation that drops or replaces a corpus (Stage 5), each table partitioned by corpus has one default partition, created by its migration; per-corpus partitions, and how they are created, arrive with that operation. The analytics service's per-run tables are plain until Stage 5 (next row). |
| Analytics runs | [Proposed, PL-54] Until Stage 5 the per-run tables of `analytics` are not partitioned: a partition per run needs DDL at run time, which Stage 5 brings for ingestion too. A run's write transaction keeps the `IG_ANALYTICS_KEEP_RUNS` earlier runs (default 3) and deletes the rows of older ones with `DELETE`; `communities` and `lineage` keep every row. Partitions by run arrive with Stage 5, when a run's rows are too many to delete in the write. A run has no time limit before Stage 5 measures run time; the export's statement timeout bounds its one read, and the computation holds no transaction ([05 §9](../services/05-analytics-ssd.md#9-deployment-and-configuration)). |
| Connections | each process has a bounded pool. If a connection pooler is introduced, it must run in transaction mode; the design is compatible with it because every lock it uses is transaction-scoped ([09 §5](09-orchestration-messaging-ssd.md#5-event-log)). |
| Backup and recovery | continuous archiving with point-in-time recovery. Because jobs, events and data share the cluster, a restore returns every schema to one consistent moment and workers resume from the ledger ([01 §9.4](../01-target-architecture.md#94-alternative-flow-failure-and-recovery)). Recovery objectives are set by the operator (section 11, P-2). |
| What is costly to lose | in order: source registrations and chunk text; chunk vectors and mentions (GPU time to recompute); summaries (LLM time); identities of communities and lineage. The latent layer, the structural layer, analytics runs, passports and layouts are recomputable from those. |

### 5.2 Blob store

Raw source files and parsed text, addressed by content hash. A mounted volume on a single node; an S3-compatible
store when workers run on several nodes. Versioning or backup of the store is required: a `rebuild_corpus` campaign
starts from these files.

### 5.3 What is deliberately absent

No message broker, workflow engine, graph database, separate vector database or cache server
([01 §10](../01-target-architecture.md#10-infrastructure-components) gives the reason for each and the condition that
would change it).

### 5.4 Model files

[Proposed, PL-96] On the single node the model files live in the named volume `models`, filled by `model-init` from the
user's `models/` directory (section 2.1) and mounted read-only by the model services ([Proposed, PL-120, PL-122] the
files of the models that run in the stack only, and none with both on remote servers). The volume is recomputable
from that directory and holds no corpus data; removing it costs one copy at the next start. The directory is the
deployment's input, not the repository's, and is never committed or copied into an image.

### 5.5 Traces

[Proposed, PL-195] The volume `mlflow` holds the traces of section 7: a SQLite file with its write-ahead log on, so that
a reader of a long trace does not hold up a write. It holds text of the corpora and is no system of record: nothing reads
it but its page, and losing it loses no result. Each service deletes the traces of its own project once they are
`IG_TRACE_DAYS` old, at its start and then every hour, a hundred at a call; each deletion that fails is told in the log
and tried again at the next hour. The file's space is used again. What is deleted elsewhere, a session of the agent or a
description, stays in its trace until that age. **Once tracing is switched off, no service deletes by age**: what was
written stays in the volume until the volume is removed, by itself (`docker volume rm <project>_mlflow`, after an `up`
without `tracing.yaml`) or with the stack's others by `down -v`.

---

## 6. Security

| Layer | Requirement |
|---|---|
| Edge | TLS terminates at the reverse proxy. Users authenticate with OpenID Connect against the operator's identity provider (O-5). The proxy forwards a verified identity in the headers of [10 §9](10-contracts-and-data-models.md#9-http-api-conventions); APIs behind it reject requests without one. [Proposed] A development deployment without an identity provider configures one fixed identity per role in the proxy (below); no other environment has that setting. [Proposed] Until the proxy is deployed (Stage 4), API ports are published on the loopback interface only and callers send the identity headers themselves; no API has a default identity. |
| Authorisation | [Proposed, provisional until O-5 decides the roles model] roles per corpus: `reader` (map, search, chunks; [Proposed, PL-98] the corpus list and a corpus's record; [Proposed, PL-99] a corpus's submissions), `curator` (plus document registration and deletion), `operator` (plus the operations API, sealing, campaigns, health reports; [Proposed, PL-99] a load), `admin` (plus corpus and profile management). Enforcement is in each API, not only at the proxy. Until O-5, a role named in `X-User-Roles` holds for every corpus. |
| Document-level access | not in this version: the owner decided on 2026-12-06 for corpus-level access only, so a role holds for a whole corpus (C-1 in [10 §12](10-contracts-and-data-models.md#12-open-questions); PL-37). If a later version needs it, every read contract that returns chunk content gains a filter, and communities and summaries that mix documents of different readers need a policy of their own. This is the largest unpriced requirement in the design. |
| Service to service | `Authorization: Bearer <service token>` with `X-Caller`; tokens are per service and per environment. Mutual TLS between services is the later hardening step on a cluster. |
| Database | per-service roles as in section 5.1; no shared superuser at run time; `navigation-api` uses a read-only role (`SELECT` on its own schema and on `*_api`); `navigation-layout` is the writer of the `navigation` schema. [Proposed] The read-only role, `navigation_reader`, arrives with the first table of that schema (Stage 9), with `EXECUTE` on the search functions navigation calls; until then `navigation-api` uses the `navigation` role, which owns no table (PL-34, PL-59). Invariant 7 of [01 §15](../01-target-architecture.md#15-invariants) is enforced by grants, not by convention. |
| Network | only the proxy is exposed; in the Compose project, for development, PostgreSQL is published on loopback too, [Proposed, PL-195] and so is MLflow's page, which asks nobody to sign in: who reaches the host's loopback reads every trace. Workers have no inbound ports except health and metrics. Only `llm-gateway` may reach model endpoints; only `entity-extractor` may reach the model cache ([Proposed, PL-96] amended below: the embeddings server too). No component needs general outbound internet access at run time; the gateway reaches a hosted chat provider's endpoint where L-5 allows one (PL-62). [Proposed, PL-96, PL-99] On the single node the model cache is the `models` volume, which the extractor and the embeddings server mount read-only; the embeddings server is on the internal `models` network with the gateway alone; the ingestion process reaches the article source of a load (`IG_INGESTION_SOURCE_URL`), the one other outbound address. [Proposed, PL-120, PL-122] With an extractor address (`IG_EXTRACTOR_URL`) the entity process reaches that GLiNER server, another outbound address and not behind the gateway until L5; with an embedder address (`IG_EMBEDDER_URL`) the gateway reaches that Qwen3 server, as it reaches Vertex AI (section 2.1) |
| Data protection | corpus text appears in: `ingestion` tables, the blob store, `description` summaries, and API responses; [Proposed, PL-195] and, where a chat model is traced, in the stack's own trace store, whole (the owner, 2026-12-29: of every corpus, for 14 days; section 5.5). It must not appear in logs, metrics, job inputs, events or error messages ([10 §7](10-contracts-and-data-models.md#7-error-model)). Encryption at rest is the platform's. |
| Models | [Intended] the proposal assumes on-premises models. Whether a hosted provider may receive corpus text is the owner's decision (L-5 in [08 §12](../services/08-llm-gateway-ssd.md#12-open-questions-and-decisions)). Decided by the owner for chat on 2026-12-07 (L-2 and L-5; PL-62): summaries are generated by Claude Haiku through the Anthropic API, behind the gateway, so a summary's context, chunk text among it, leaves the deployment for the provider. For embeddings and entity extraction, [Proposed, PL-132] the owner decided on 2026-12-20 that the recommended placement sends their texts to the operator's own servers of the two open models (in the stack they stay local), and only `gemini` (PL-109) sends texts to a third party's embeddings. A corpus whose text may not leave binds no `summary` profile and keeps its passports, nor an `agent` one, whose turns send the provider every passage they read (PL-165). [Proposed, PL-188] Under `IG_CHAT_PROVIDER=openrouter` the same texts go to that router and to the host of the model it passes them on to; `IG_OPENROUTER_HOSTS` keeps them to the hosts that the operator names. The provider's key is a secret of the gateway alone (section 3). Model weights are pulled once into a verified cache; workers do not download at run time. [Proposed, PL-96] On the single node the user fetches them before deployment and `model-init` verifies them against the manifest (section 2.1); without a chat provider, no text leaves the deployment for a model. [Proposed, PL-120, PL-122] A model with an address sends its texts to that server: entity extraction with `IG_EXTRACTOR_URL`, Qwen3's embeddings with `IG_EMBEDDER_URL`; only both addresses empty with `IG_EMBEDDER=qwen3` and no chat provider keeps every text inside |
| Untrusted content | uploaded files are parsed in the worker with size and type limits; parsed text is data, never instructions: it is delimited in prompts ([06 §4](../services/06-description-reconciliation-ssd.md#4-non-functional-requirements)) and rendered as plain text by the web application, under a content security policy without inline script (PL-61). |
| Supply chain | pinned dependencies and base images; images scanned in CI; containers run as non-root with a read-only root file system where the process allows it. [Proposed, PL-210] In `deploy/model-server` the gateway's root file system is read-only, and its master process is root, which reads the keys' file; the models' containers have neither property until a run on a GPU shows what they write |
| Audit | the event log records every pipeline action with its correlation id; operator actions through the operations API are recorded with the acting identity. |

**The edge in development.** [Proposed] From Stage 4 the single-node reference runs the proxy as a Caddy container
(PL-36):

- One token per role (`admin`, `operator`, `curator`, `reader`), each mapped to a fixed identity and read from the
  environment with development defaults (section 4). The proxy removes incoming identity headers and sets `X-User-Id`
  and `X-User-Roles` ([10 §9](10-contracts-and-data-models.md#9-http-api-conventions)).
- `/v1/demonstrations`, which is of no corpus, goes to `ingestion-api` (PL-190). The four APIs share the prefix
  `/v1/corpora/{corpus_id}/`, so every other route is chosen by the path segment after it: `documents`, `submissions`
  and `batches` go to `ingestion-api`; `nodes`, `subgraph`, `chunks`, `entities`, `search` and `status`, with
  navigation's later sub-resources (`map`, `health-report`), to `navigation-api`; `agent` to `agent-api` (PL-165); the
  rest of `/v1/` to the coordinator. A segment ends at `/`, at `:` or at the end of the path, so a custom verb such as
  `batches:seal` goes with its resource.
- The proxy's own refusals (no token, no route, upstream down, timeout) use the error body of
  [10 §7](10-contracts-and-data-models.md#7-error-model) and carry `X-Correlation-Id`. [Proposed] A request without a
  role token, or with another token, is `unauthenticated`; a path without a route `not_found`; a service that cannot
  be reached `dependency_unavailable`; one that has not begun its answer after `IG_PROXY_TIMEOUT` (120 s)
  `upstream_timeout`. The proxy's `/health` needs no token (PL-47).
- [Proposed, PL-61] From Stage 9 the proxy serves the static web application
  ([07 §9](../services/07-navigation-ssd.md#9-deployment-and-configuration)): a request for an existing file of `web/`,
  mounted read-only, and for the root, answered as its `index.html`, needs no token, since the files hold no secret.
  That route stands before the refusal, and every other path behaves as before: `/v1/` and the diagnostics refuse an
  anonymous request, and an unknown path is the proxy's `not_found`. The page's answers carry security headers, among
  them a content security policy without inline script; the application sets every string that comes from a corpus or a
  model as text, never as markup. The page asks for a role token once and keeps it for the browser session only, and
  calls the APIs on the same origin. [Proposed, PL-82] Only a `GET` or `HEAD` takes the route; another method takes the
  way every other request takes. The headers are `Content-Security-Policy` (`default-src 'none'`; `'self'` for scripts,
  styles, images and connections; `'none'` for the base address, forms and framing), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer` and `Cache-Control: no-cache`. [Proposed, PL-101] The policy gains `font-src 'self'`
  and nothing else, for the page's own font files.
- [Proposed] Each token names the identity `dev-<role>`; the token itself is not passed on. Each answer of a service
  names it in `X-Upstream`, which the route tests read; development only (PL-47).
- The API ports are no longer published; tools on the host call the APIs through the proxy, at `IG_API_URL` with
  the token in `IG_API_TOKEN` (PL-47).
- Inside the Compose project the trust boundary is the project: each API has one listener, which the proxy and the
  project's other containers reach, not the proxy-facing listener of
  [10 §9](10-contracts-and-data-models.md#9-http-api-conventions). This deviation holds for development only; the
  first shared environment brings the second listener with the identity provider and TLS (O-5).

---

## 7. Observability

| Signal | Convention |
|---|---|
| Logs | JSON, one event per line, in the common schema ADS uses for its services (ECS field names), with `service`, `corpus_id`, `job_id`, `correlation_id`, `trace_id` where they apply, and `operation` for what an API's operation says of itself when it ends ([07 §7.5](../services/07-navigation-ssd.md#75-the-scope)). No document text, prompts, completions or credentials. |
| Metrics | every process exposes `/metrics` in the Prometheus text format. Each service's own metrics are listed in section 4 of its specification. |
| Traces | W3C trace context, when tracing is on (it is optional in every contract). It crosses HTTP in `traceparent` and crosses the queue because jobs and events store it ([10 §5](10-contracts-and-data-models.md#5-job-contract), [10 §6.1](10-contracts-and-data-models.md#61-envelope)). A trace therefore follows a document from upload to the epoch that contains it. Export over OTLP to the collector. [Intended] None of this is built. |
| What a chat model was given | [Proposed, PL-195] a trace in MLflow for each turn of the agent and each written description, as below. |
| Health | `/health` (the process is alive) and `/ready` (it can do its work) on every process. |

[Proposed, PL-195] **What a chat model was given, and what it answered.** A log line and a stored row say how a piece of
work ended, not what the model read. With `deploy/compose/tracing.yaml` the services that call a chat model write that to
an MLflow server of the stack, each to a project of its own, through `ig_common.tracing`:

- The project `node-descriptions` has a trace for each description written, whoever asked for it, a reader, the agent or
  the pre-warm, and one of its own for each part written for another node. It holds the node, its model calls, with the
  messages whole, the answer, why it ended and its tokens, and among them the repair, whose prompt says what failed. Its
  tags are `corpus_id`, `node_ref`, `kind`, `origin`, `profile`, `prompt_version`, `model`, `state`, the `epoch` and the
  `run_id` that were read, `repaired`, the `reason` and `message` of a failure, and the `correlation_id` of the request
  or the job, by which the texts written for one request are found together.
- [Proposed, PL-198] The project `agent` has a trace for each turn, under its session: the question and the answer, the
  steps of the graph in short, each request to the model and its reply, each tool call and what the model read of it.
  Its tags are `corpus_id`, `turn_id`, `profile`, `prompt_version`, `model`, `state`, the `reason` of a failure, the `epoch`
  and the `run_id` that were read last, and the `correlation_id`, which the descriptions written for the turn share
  ([Loop §2](../../agent/07-loop-library.md)).
- **Tracing changes nothing of the work.** It begins when the server first answers, asked again every 5 seconds until
  then, and no service waits for that; what was begun before leaves no trace, not a part of one. A trace that was
  open when the server or its service stopped stays "in progress", with the steps written until then, and is deleted at
  its age. Its question, session and tags are written at its end, so it has none, and is found by its time alone. A turn
  that a reader stops is `cancelled` in its row at once, and its trace ends when the model call under way does. MLflow's
  threads send what is written, from a queue of 200; a full queue drops it, and a write has one attempt of 5 seconds. A
  step whose write failed is missing from its trace, and is not sent to the server's files instead, which the deletion by
  age does not reach. A failure is a log line, one a minute for a place, that names its type or its place, never the text
  that an error quotes. A service that stops gives the queue a second as its server shuts down, and `description` one more
  and a write under way its five as its process ends, inside the ten that Docker allows. The agent is ended by the signal
  itself: a write that is still under way then is lost.
- A call of the model that failed and was sent again is one step, whose `retried` lists the codes it failed by: a slow
  model is told from a gateway that was down.
- A service that is given an address and was built without the package stops at its start.
- `tools/compose/traces.py` holds what MLflow has of a corpus against the stack's rows, and counts the agent's tool calls
  ([the live walk](../../reports/traces-in-mlflow.md)). The amounts in dollars on MLflow's page are its own estimate, by
  a price list that it carries, not the provider's.
- The server is asked by the services' network and by the page alone: it refuses another host name, sends no usage data,
  and, as the page and the services' client, calls no address outside the stack.

System-level indicators to put on the first dashboard:

| Indicator | Source | Why |
|---|---|---|
| Pipeline lag: newest sealed batch minus newest epoch's batch | coordinator | the single number that says whether the graph keeps up with ingestion |
| Oldest queued job per job type | coordinator | finds the stuck stage |
| Dead jobs | coordinator (`pipeline.job.dead.v1`) | needs a person |
| Documents by state | ingestion | failed or stuck documents |
| Extraction throughput, items failed | entity | GPU health |
| Link-change backlog | entity and graph | the structural branch is behind |
| Batch growth statistics (threshold, orphans, minted concepts, clamped centroids) | graph | the latent layer's health, as the prototype reports it |
| Age of the current analytics run and layout | analytics, navigation | how stale the map is |
| Summaries by state; generation failures | description | LLM health |
| Gateway errors by code; tokens by route and caller | llm-gateway | provider health and consumption |
| API latency and error rate by endpoint | navigation, ingestion | what users experience |

Alerts start from: a dead job; pipeline lag growing over a configured window; an ordered stage with no completed job
while its queue is non-empty; the gateway not ready; database storage and connection saturation. Thresholds are set
from the first weeks of measurement, not in advance.

---

## 8. Capacity and benchmarks

**This document sets no throughput, latency or capacity target.** The source material contains two kinds of numbers,
and they must be kept apart:

| Kind | Examples | Standing |
|---|---|---|
| Measured on the prototype | 3,115 chunks; about 20 chunks per second of extraction on a laptop GPU; 0.3 ms in-process and 9 ms graph-database expansion; about 6 ms per bridge query (lac: `docs/v4-entity-bridges/`) | [Existing] facts about a 40-document corpus on one machine; not a basis for sizing |
| Estimated in the proposal | one PostgreSQL node for 10 to 50 million chunks; supergraph memory; GPU hours; the gates of its four phases | [Intended] model estimates and goals; each must be confirmed by measurement before anything is sized on it |

The proposal's phase gates are the only acceptance figures in this specification set; they are quoted in the
[roadmap](../12-implementation-roadmap.md) with their source.

What must be measured, and when:

| Stage | Benchmark | Decides |
|---|---|---|
| 1 | embedding throughput through the gateway at several batch sizes; chunk insert rate | ingestion worker count; whether a binary vector encoding is needed |
| 2 | `graph.grow_latent` duration and memory against the number of concepts, in `exact` mode | when the `ann` and `sampled` modes become necessary |
| 3 | extraction throughput per GPU by text length and language; resolver time per batch against corpus size; retro-projection time per new form | GPU count; the retro-projection mode |
| 4 | search latency by phase; one- and two-hop expansion latency on relational joins | the candidate count `n`; whether any read model is needed |
| 5 | all of the above on the scale corpus; vector index build time and recall; storage per million chunks | the node size; the vector index type; partitioning |
| 6 | supergraph export time, edge count, peak memory, detection time | the analytics worker's memory limit; the run policy |
| 7–8 | passport refresh time per changed node; tokens and time per summary; pre-warm duration; time to first token under concurrent load | pre-warm scope; model server sizing |
| 9 | map response time by level; layout build time | bounds and layout parameters |

[Proposed, PL-53, PL-65] On the M-demo path, Stages 6 to 9 run before Stage 5, and their benchmarks are measured on
the reference corpus and reported, not claimed for scale. The proposal's Phase 3 and Phase 4 gates are measured and
reported there and claimed with Stage 5, on the scale corpus. The expansion pilot (one- and two-hop expansion on
relational joins) is reported at the SQL level on the reference corpus. Epochs published together are covered by one
coalesced run ([09 §6.1](09-orchestration-messaging-ssd.md#61-trigger-rules)), so a gate asks for a
succeeded run on the last epoch, not a run per epoch, and a per-batch measurement drives one job at a time. A
resilience run is compared on the counts [09 §11](09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria)
names, not on the number of runs or of communities, which depend on timing.

[Proposed, PL-96] **Two models on one card.** On the single node the embeddings server and the extractor share one
GPU of 8 GB, of which at least 7.2 GiB must be free before the project starts. The budget is the embedding model at
most 3.0 GiB and the extractor at most 3.5 GiB, with 0.7 GiB of headroom. A share is the whole process's memory as
the driver reports it, its CUDA context included. Without the first remedy below the extractor's allocator reserved
5.9 GiB in one sorted pass and 9.5 GiB batch by batch, on a driver that lends system memory
([fresh-extraction report](../../reports/stage3-fresh-extraction.md)). Measured on that card with the allocator's
expandable segments for the extractor (M-run, R2.6), a process's figure being a difference of the card's totals,
since that driver reports none per process: both models resident and idle hold 3.2 GiB (the embeddings server 2.3,
by the drop when it restarted, and the extractor 0.8); the embeddings server reached its share, 3.0 GiB, while a
load's documents were embedded in the route's batches of 64, and the extractor peaked at 2.6 GiB over a load's seven
batches of up to 397 chunks, with hybrid searches embedded meanwhile; the card's peak was 5.3 GiB of 8, the
desktop's 0.4 GiB included, and both processes went back to their idle figures after the load. [Proposed, PL-117]
The multilingual extractor, measured the same way on the same card beside the resident embeddings server (L3.3), holds
1.26 GiB idle and peaked at 3.0 GiB over a load of 2,278 chunks of at most 960 characters in seven batches of up to
387 texts, then went back to its idle figure; the card's peak was 5.7 GiB of 8, the desktop's 0.4 GiB included. Its
share, and so the free memory its start-up asks for, stay as they are. The embeddings
server has no room left in its share: the allocator's expandable segments, set for the extractor only, are its
first remedy too, and a smaller batch of the route the next, both measured before they are relied on.
Each process checks the free memory before it loads and refuses with the numbers, and both release the
allocator's cache: the extractor after each job, the embeddings server after a request when no other waits. A load
uses the models in turn (documents are embedded before a batch is sealed, extraction follows the seal), while a
search may embed one question meanwhile. No value is tuned silently: where a card does not hold the budget, the
further remedies come in the plan's order (a smaller extraction batch, then a memory cap with halving of a batch that
does not fit). Half precision for
the embeddings changes the vectors, so it is a new embedding profile and the owner's decision.

**The scale corpus.** A corpus large enough to exercise growth is a prerequisite of Stage 5 and does not exist yet
(P-1). The proposal's target range is 100 GB and more of source text; the reference corpus is 40 documents. Parity is
proven on the latter and scale on the former; neither replaces the other.

---

## 9. Operations

| Procedure | Outline |
|---|---|
| Deploy or upgrade | apply the migrations, one forward-only sequence (section 5.1); start the new version of producers before consumers when a contract gains a field, consumers before producers when a field is dropped after its deprecation period; workers drain: they finish or release their job on shutdown and the lease covers a crash |
| Roll back | images roll back; migrations do not. A migration must keep the previous version working (expand, then contract in a later release). The rule holds from the first deployed release: before it no previous version runs, and a migration may contract at once (IM-44). |
| Restore | point-in-time recovery of the cluster; restart workers; the scheduler resumes from the restored positions, which the restored jobs match. Files written to the blob store after the recovery point are orphans and are harmless. |
| A dead job | inspect the error; fix the cause; retry through the operations API. For an ordered stage, later batches of that corpus wait behind it. |
| Reprocessing | campaigns only ([09 §8](09-orchestration-messaging-ssd.md#8-reprocessing-campaigns)); each is rehearsed in staging on a copy of the reference corpus |
| Removing a corpus | set its registry row `removed` (the row stays) and cancel its jobs; drop its partitions in every schema; delete a blob only when no document version of another corpus has its content hash; mentions are shared across corpora by `text_hash` and are kept |
| Rotating secrets | service tokens and database credentials are rotated without downtime by accepting the old and the new value for an overlap period |

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Configuration | every process refuses an invalid configuration at start-up, with a message naming the variable |
| Database grants | an automated test acts as each service role and verifies that it cannot read a table outside `*_api` schemas or write outside its own |
| Migration | every migration runs on an empty database and on the previous release's populated database; the previous release's tests still pass against the migrated schema (from the first deployed release, IM-44) |
| Resilience | stopping each process abruptly, once, during a three-batch run still ends in the same final state, compared on the counts [09 §11](09-orchestration-messaging-ssd.md#11-testing-and-acceptance-criteria) names (PL-53) |
| Restore | a restore to a moment in the middle of a run completes the run after restart |
| Observability | one trace links an upload to its epoch; no log line of a full run contains fixture text |
| Security | unauthenticated requests are refused at every API; a `reader` cannot register a document; a service token of one service is refused for another's routes |
| First run | [Proposed, PL-98, PL-99, PL-106, PL-107, PL-134, PL-190] on a new deployment of the stub stack, with a stand-in article source and a batch of one chunk, the start page's walk through the API (`tools/compose/first_run.py`): the corpora's list is empty, and the demonstrations of the repository are listed; a corpus created without profiles binds the deployment's defaults, its extractor under the entity types of the live demonstration (PL-134); a load of a few titles, followed through the list, the newest submission and the status, ends in a served map on the epoch of its last batch, its runs coalesced onto the newest epoch, and one pre-warm for its batches; every container restarted at once, the stack comes back by itself, the corpus is listed and no job is added |

Acceptance criteria for the deployment as a whole:

1. A new environment can be brought up from the repository and its documented configuration alone.
2. The single-node reference runs the reference corpus from upload to a served map.
3. Every indicator of section 7 is visible for that run.

---

## 11. Open questions and prerequisites

| # | Topic | Status |
|---|---|---|
| P-1 | A scale corpus for Stage 5 benchmarks: what data, how large, who provides it. | Open; a prerequisite of Stage 5 |
| P-2 | Recovery objectives (how much loss, how long an outage). | Open; the operator |
| P-3 | Production platform (O-4), identity provider (O-5), secret store. | Open; the operator |
| P-4 | GPU inventory: how many, what memory. It bounds extraction throughput and the choice of chat model. | Open; the operator |
| P-5 | Retention: events and jobs, closed summaries, analytics runs, retired chunks' text. | Open; each has a setting, none has a value |
| P-6 | Whether corpora of different customers share a deployment (C-2 in [10 §12](10-contracts-and-data-models.md#12-open-questions)). | Open; decides isolation requirements |
