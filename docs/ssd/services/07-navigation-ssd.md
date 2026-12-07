# 07. Graph Navigation and Visualisation Service Specification

| | |
|---|---|
| **Status** | Proposed |
| **Service id** | `navigation` |
| **Deployables** | `navigation-api` (stateless), `navigation-layout` (worker), and the Mind Map web application (static files) |
| **Schema** | `navigation` (layouts only) |
| **Decision record** | [ADR 0010](../adr/0010-graph-navigation-and-visualisation.md) |
| **Contract** | [`navigation.openapi.yaml`](../contracts/navigation.openapi.yaml) |

Evidence tags: **[Existing]**, **[Intended]**, **[Proposed]**, **[Open]** as defined in [00](../00-system-architecture-overview.md).

---

## 1. Purpose and scope

**Why it exists.** Everything upstream produces tables. A person needs a map they can open, zoom and search, and a
front end must never be given the whole graph or direct access to the database. This service is the one read path:
it turns the published read contracts into bounded, visualisation-ready responses.

**Responsible for**

- Read-only HTTP endpoints for the map, node details, neighbourhoods, bounded subgraphs, chunks and status.
- **Search**: the hybrid ranking and the bridge query, the only retrieval methods the prototype has confirmed.
- **Layouts**: precomputed coordinates for the map, one set per analytics run.
- The Mind Map web application that uses those endpoints.
- Resolving old node references through redirects and lineage.

**Not responsible for**

- Any write to another service's data.
- Generating text. Summary requests are forwarded to `description-api`.
- Answer synthesis and query routing over several retrieval paths (O-6 in
  [01 §16](../01-target-architecture.md#16-open-questions)).
- Document upload and pipeline operations; the web application calls `ingestion-api` and the coordinator's
  operations API for those.

**Existing state.** [Existing] The prototype has three read paths, none of them a service: a static HTML sphere of
passages and concepts that does not show entities (lac: `v4_entity_bridges/viz.py`); Cypher queries run by hand
against the Neo4j mirror (lac: `docs/cypher/queries/`); and the bridge query as an in-process function over arrays
(lac: `v4_entity_bridges/query.py`). "v4 ships the graph ... not a query service" (lac:
`docs/v4-entity-bridges/query.md`).

---

## 2. Context and architectural position

```mermaid
flowchart LR
    UI["Mind Map web application<br/>(browser)"] -->|"HTTPS, via reverse proxy"| API["navigation-api"]
    API --> RC[("read contracts:<br/>ingestion_api, entity_api,<br/>graph_api, analytics_api,<br/>description_api, pipeline_api")]
    API -->|"embeddings (query)"| GW["llm-gateway"]
    API -->|"POST .../summary"| DESC["description-api"]
    L["navigation-layout"] --> RC
    L --> LAY[("navigation.layouts")]
    API --> LAY
```

`navigation` is the last consumer of every contract and the producer of none that another service reads.

---

## 3. Functional requirements

| # | Requirement | Tag |
|---|---|---|
| NAV-1 | Serve the top of the map first: the highest level's nodes with positions, sizes, labels and weighted edges between them. | Intended (proposal §5: the client starts with the top-level nodes only) |
| NAV-2 | Semantic zoom: on zoom or selection, serve the children of a node at the next level down; at the lowest level, concepts and their bridging entities. | Intended (proposal §5) |
| NAV-3 | Serve a node's details: passport, summary state and text, counts, status, basis. | Proposed |
| NAV-4 | Serve neighbours by relation, and a bounded subgraph around seed nodes up to two hops. | Existing (the validated expansions are one and two hops: `EntityGraph.expand`, `DualGraph.reach`) / Proposed (endpoint) |
| NAV-5 | Let a reader move from an entity across co-mention to another branch of the map. | Intended (proposal §5) |
| NAV-6 | Serve a chunk with its text, its document and section, its concepts and its entities. | Proposed |
| NAV-7 | Search chunks by a question: hybrid ranking (dense plus lexical) and the bridge query. | Existing (algorithm: `query.py`, `bridge_ranking`; fusion: evaluation kit only) / Proposed (service) |
| NAV-8 | Every response that returns graph structure is bounded, and says so when it was cut. | Proposed |
| NAV-9 | Every response names the basis (epoch, run) it was computed from. | Proposed |
| NAV-10 | A reference to a node that has been merged, split or retired resolves to its successors or to its terminal status. | Proposed |
| NAV-11 | Compute a layout for every analytics run before that run is served on the map. | Intended (proposal §5: server-side precomputed layout) |
| NAV-12 | Report corpus freshness: newest sealed batch, epoch, run, layout, and the pipeline's lag. | Proposed |

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | `navigation-api` is stateless and scales by replicas. No endpoint's cost grows with the corpus: all are keyed lookups, bounded expansions or top-k searches. |
| Availability | Map browsing depends on PostgreSQL only. With the gateway down, search falls back to lexical ranking and says so. With `description-api` down, node details still carry passports. |
| Reliability | Read-only. The served run and layout switch together, so the map never shows positions of one run with communities of another. |
| Performance | No target is set here. The proposal's Phase 3 gate for graph expansion (p95 under 10 ms) is quoted in the [roadmap](../12-implementation-roadmap.md). [Existing] The prototype measured two-hop expansion at 0.3 ms in process and 9 ms through the graph database at the median, and about 6 ms per question for the bridge query in process (lac: `docs/v4-entity-bridges/query.md`). To measure: latency per endpoint at p50 and p95 against corpus size; search latency by phase. |
| Security | Every request is authenticated at the proxy; the API authorises by corpus and role. Queries use bound parameters and fixed statements; no client-supplied query language. Chunk text leaves the system only through this API. Search queries are not logged in full. |
| Observability | Metrics: requests by endpoint and status; latency histograms; truncated responses; search fallbacks; redirect resolutions; the age of the served basis. Traces cross to the gateway and to `description-api`. |
| Maintainability | One module per endpoint group; every SQL statement is named and has a test against a fixture database. |

---

## 5. Data model and persistence

The service owns three tables. Everything else it serves is read through contracts.

| Table | Key | Main columns |
|---|---|---|
| `layouts` | (`corpus_id`, `run_id`, `layout_profile`) | `status` (`building`, `ready`, `failed`), `built_at`, `metrics` |
| `layout_nodes` | (`corpus_id`, `run_id`, `layout_profile`, `node_ref`) | `level`, `parent_ref`, `x`, `y`, `r` |
| `served` | `corpus_id` | `run_id`, `layout_profile` (the run and layout currently on the map; switched by `navigation-layout`, section 7.2) |

[Proposed] The three tables arrive with the layouts (Stage 9). The release of Stage 4 creates none, so the `navigation`
role owns no table before then (PL-34).

Read models. The API composes its responses from the contracts with joins inside PostgreSQL; it keeps no copy of graph
data. [Proposed] If measurement shows a composed response too slow, the remedy is a materialised view in this schema,
refreshed by a `navigation` job after a new epoch or run. None is defined now.

**Layout profile**

| Parameter | Meaning | Value |
|---|---|---|
| `algorithm` | placement method per level | Intended: a force-directed method or hierarchical radial grouping (proposal §5). [Proposed] The first profile uses nested circle packing: each node's children are packed inside its circle, sized by member count; edges are drawn but do not place nodes. It is deterministic and has no parameter to tune; a force-directed profile is the later alternative, chosen on the readability review of Stage 9. |
| `nesting` | children are placed inside the area of their parent | Proposed, so that zooming in never moves the reader elsewhere |
| `stability` | initial positions are taken from the previous run's layout for continuing communities | Proposed, so that the map does not rearrange after every run |
| `seed` | random seed | fixed per profile |

Concept positions inside a level-1 community are part of the layout. Chunks and entities have no stored position; the
web application arranges the few it shows around their concept.

---

## 6. Interfaces and contracts

### 6.1 HTTP (`navigation-api`, public through the reverse proxy)

All paths are under `/v1/corpora/{corpus_id}`; a corpus alias is accepted in its place and resolved through
`pipeline_api.corpora_v1` per request, so switching the alias moves readers to the rebuilt corpus. Conventions: [10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions).

| Method and path | Parameters | Response (main fields) |
|---|---|---|
| `GET /map` | `level` (default: the top level); `parent` (a `node_ref`; children of that node); `bbox` (optional viewport); `limit` | `nodes[]` `{node_ref, level, x, y, r, size, title, top_terms, summary_state}`, `edges[]` `{source, target, weight}`, `basis`, `truncated` |
| `GET /nodes/{node_ref}` | — | `{node_ref, type, status, redirect, parent, size, passport, summary, counts, basis}` |
| `GET /nodes/{node_ref}/children` | `limit`, `cursor`, `order` (`size` or `weight`) | community → child communities or concepts; concept → chunks by weight; entity → chunks |
| `GET /nodes/{node_ref}/neighbors` | `relation` (one of the relationship names of [10 §2.1](../infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)), `limit` | `nodes[]`, `edges[]`, `truncated`, `basis` |
| `GET /subgraph` | `seeds` (up to 20 `node_ref`), `hops` (1 or 2), `relations`, `max_nodes`, `max_edges` | `nodes[]`, `edges[]`, `truncated`, `basis` |
| `GET /chunks/{chunk_id}` | `context` (`none` or `section`) | `{chunk_id, text, document, section, concepts[], entities[], retired}`, `basis` |
| `POST /search` | `{query, mode: "hybrid" \| "bridge" \| "lexical", k, explain?}` | `results[]` `{chunk_id, score, rank, role: "seed" \| "bridge" \| "base", via?: [entity node_ref], snippet}`, `mode_used`, `basis` |
| `POST /nodes/{node_ref}/summary` | as [06 §6.1](06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) | forwarded to `description-api`; the stream is passed through |
| `GET /status` | — | newest sealed batch, epoch, run, served layout, pipeline lag, bound profiles |
| `GET /health-report` | `run_id` (default: the served run) | the markers of `analytics_api.health_reports_v1` (role `operator`) |

Release v0. [Proposed] Stage 4 serves the node, neighbours, subgraph, chunk, search and status endpoints; the others
arrive with Stages 6 to 9. Fields that later stages fill are null in v0: `parent`, `passport`, `summary` and
`basis.run_id`. The relations `BRIDGES` and `PART_OF` read analytics' contracts and are refused with
`invalid_request` until Stage 6 (PL-34).

Bounds. `limit`, `max_nodes` and `max_edges` have server-side maxima set in configuration. An expansion that meets a
node with more neighbours than the bound returns the heaviest ones and `truncated: true` (order in section 7.4).
[Proposed] `/neighbors` answers the node's neighbours without the node itself, at most `limit` of them; `/subgraph`
answers the seeds and what they reach (PL-44).

Node details. [Proposed] A node's `counts` are a chunk's concepts, mention links and name links; a concept's members
and the batches that created and last changed it; an entity's mention and name degrees, their statuses and its
specificity. `size` is a concept's member count and an entity's mention degree. A chunk becomes a node when it is
sealed. A community is `not_found`, as is an id past the largest one, until Stage 6 (PL-44). `redirect` names a
merged node's successor; release v0 records no successor of a split, so a split node's `redirect` is empty (PL-44).

Search answers. [Proposed] A result's `snippet` is the first 200 characters of its chunk's text; `via` names a
bridge's entities, those of the names it shares with a seed. With `explain`, `scores` gives the parts of a result's
score: `dense`, the cosine; `lexical`, the score of `lexical_search_v1`, null outside its list; `bonus`, what the bridge
adds, 1.2 for a seed and 0.2 times the best residual cosine for a bridge, null otherwise. A `hybrid` or `bridge` score
is `dense` plus the mode's lexical weight times `lexical` divided by the question's best lexical score, plus `bonus`; a
`lexical` score is `lexical` (PL-45).

Reference resolution. A request for a node whose status is `merged` or `split` returns `200` with `status` and
`redirect: [node_ref, ...]`; the web application follows it. A `retired` or `dormant` node returns its last known
details with the status. An unknown reference is `404 not_found`.

Caching. `GET` responses carry an `ETag` derived from the basis (`epoch`, `run_id`, summary generation time) and
`Cache-Control: private`. A request with a matching `If-None-Match` is answered `304`. The basis is read with the
request, so a new epoch, run, passport or summary changes the `ETag` without a cache server and without the API
consuming events. [Proposed] A corpus without an epoch answers with `basis.epoch = null` (section 7.1), and a response
without an epoch carries no `ETag`: a validator made of a null basis would stay the same while the structural layer
changes (PL-33). [Proposed] The `ETag` is `"<corpus_id>.<epoch>.<batch_seq>"`, the newest epoch and the newest
sealed batch: a seal changes a chunk's details before the epoch that follows it (section 7.1). The graph's own changes
between a seal and its epoch, by a growth, a resolution or a build, change the `ETag` with that epoch. An
`If-None-Match` that names it, also as a weak validator, or that is `*`, is answered `304` before the read, once the
request's parameters are valid. A request reads one snapshot: its statements run in one read-only transaction at
repeatable read, so its basis and its data agree (PL-44).

Statement timeout. [Proposed] Every statement of a request runs under `IG_NAVIGATION_STATEMENT_TIMEOUT`, set on the
API's connections; a statement that exceeds it is cancelled and the request is `503 dependency_unavailable`,
retryable (PL-44).

Errors: [10 §7](../infrastructure/10-contracts-and-data-models.md#7-error-model).

### 6.2 Jobs and events

| Direction | Name | Contract |
|---|---|---|
| consumes job | `navigation.build_layout` | scope: run; input `{run_id, based_on_epoch}`; result `{run_id, levels, nodes, layout_profile}` |
| emits | `navigation.layout.built.v1` | the result, appended in the transaction that sets the layout `ready` and switches `served` |
| calls | `llm-gateway` `GET /v1/routes` (section 8) and `POST /v1/embeddings`, the route of the corpus's `embedding` profile, `input_type = query` | [08 §6](08-llm-gateway-ssd.md#6-interfaces-and-contracts) |
| calls | `description-api` | [06 §6.1](06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) |
| reads | every `*_api` contract of [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts) | |

---

## 7. Processing logic and state transitions

### 7.1 Which run is on the map

```mermaid
stateDiagram-v2
    [*] --> no_map: corpus has no run
    no_map --> serving: first layout built
    serving --> building_next: description.passports.updated (communities of a new run)
    building_next --> serving: navigation.layout.built (switch run and layout together)
    building_next --> serving: layout failed (keep the previous run on the map)
```

The layout of a run is built after the run's community passports, so a run reaches the map with its titles and top
terms. Until then the map keeps the previous run. Community details, children and `PART_OF` read the served run
(`served.run_id`), so the map and the details always agree; search, chunk and concept details use the newest data at
once. Before the first run exists, the map is empty and the status endpoint says why; search already works.

[Proposed] A corpus that binds no `growth` profile never has an epoch, as an epoch names a growth run (the evaluation
corpus of section 10 is one). Its read and search responses carry `basis.epoch = null`, and `GET /status` gives a null
epoch and a null lag (PL-33).

### 7.2 Layout build (`navigation.build_layout`)

1. In one `REPEATABLE READ` transaction read the run's communities, memberships and `community_edges`, and the
   supergraph edges inside each level-1 community.
2. Place the top level from its weighted edges; then each node's children inside the parent's area; initial
   positions from the previous layout where a community continues (lineage).
3. In one transaction: write `layout_nodes`, set the layout `ready`, switch `served` to this run and layout unless
   the served run finished later than this one (layout jobs are not ordered), append `navigation.layout.built.v1`.
   This mirrors the switch of `current_run` in [05 §7.2](05-analytics-ssd.md#72-steps-of-a-run).

Key: (`run_id`, `layout_profile`). A repeated job finds a `ready` layout and completes.

`navigation-api` only reads `served` and the layouts; it writes nothing.

### 7.3 Search

`mode = hybrid` [Existing as an evaluation baseline; Proposed as a service]:

1. Embed the query through the gateway (`input_type = query`), under the corpus's `embedding` profile.
2. Candidates: the union of `ingestion_api.dense_search_v1` top `n` and `ingestion_api.lexical_search_v1` top `n`.
   [Proposed] Every candidate gets its exact cosine by a keyed vector read, so a chunk of the lexical list alone has
   a dense score too (PL-31).
3. Score: dense cosine plus 0.3 times the min-max-normalised lexical score, over the candidates (the prototype's
   `bm25_fusion` at its validated weight). [Proposed] The minimum is 0: the lexical score is divided by the question's
   best one, a candidate outside the lexical list takes 0, and a question that matches no chunk has no lexical part
   (PL-45).
4. Return the top `k`.

`mode = bridge` [Existing: lac `v4_entity_bridges/query.py`; `docs/v4-entity-bridges/query.md`]:

1. Steps 1–3 of the hybrid mode, with the lexical weight 0.1, give the base ranking.
2. **Seeds**: the base ranking's top 2. They stay first, in base order.
3. **Asked names**: the forms that occur in the question as word sequences of up to `max_form_words` words (from
   the corpus's `resolution` profile; 6 in the parity profile), looked up in `entity_api.forms_v1` (the prototype's
   `named_in`). The question is normalised by the same word function that produced `forms_v1.form_words`
   ([03 §5](03-entity-ssd.md#5-data-model-and-persistence)). [Proposed] `navigation` and `entity` import that
   function from the shared library, so neither holds a copy (PL-29).
4. **Bridges**: chunks that share with a seed a name-layer entity (`link_type = name`, `name_status = bridging`) that
   is not among the asked names (the prototype's `EntityGraph.bridges`). [Proposed] Current chunks only: a chunk that
   a seal retired keeps its links until its batch is resolved (PL-45).
5. **Rank**: a bridged chunk's score is its base score plus 0.2 times its highest cosine to the *residual query* of a
   seed, the unit vector of the query with its component along that seed removed (`residual_queries`,
   `pinned_ranking`). Chunks that are neither seeds nor bridges keep their base score.
   [Proposed] Steps 4 and 5 are one SQL statement on the vector extension's inner product: it finds the bridged
   chunks and returns their cosines to the query and their inner products with the residual queries of the seeds,
   a zero one among them for a residual query of zero length. The import
   asserts that stored vectors have unit length, so the inner product is the cosine. A negative bonus is not clamped
   (PL-31).
6. Return the top `k`, each with its role and, for a bridge, the entities it came through.

The constants (lexical weights 0.3 for `hybrid` and 0.1 for the bridge's base, two seeds, bonus weight 0.2) are the
validated configuration. [Proposed] They are constants of the service's code, not settings: changing one changes the
configuration that the gate validated (PL-45).

[Proposed] Ties in both modes break by `chunk_id`; the evaluation corpus of section 10 is imported in the reference's
passage order, so that this is the prototype's tie order. The prototype's guards are ported with its functions and
tested: a residual query of zero length stays zero, and a corpus with fewer chunks than seeds has fewer seeds (PL-31).
The min-max guard becomes: a question that matches no chunk has no lexical part. With 0 as the minimum, equal lexical
scores scale to 1, where the prototype's min-max over every passage gives 0 only if every passage scores the same
(PL-45).

**One deviation from the validated setup.** The evaluation scored every passage of the corpus for the base ranking; a
service takes the top `n` candidates of each index. A bridged chunk outside both candidate lists has no base score:
its dense cosine comes from the statement of step 5. [Proposed] Three details are settled by measurement, not by
argument, in the Stage 4 lexical spike on the development split of the evaluation set (section 10; PL-31):

- whether a chunk outside the lexical list needs its exact lexical score, from a keyed score function
  ([02 §6.4](02-ingestion-ssd.md#64-read-contracts)), or may take 0; measured separately for hybrid candidates and
  for bridged chunks, whose base score in the prototype includes the lexical term;
- whether the min-max needs the true minimum of the lexical scores or may take 0;
- the candidate count `n`.

The result is an approximation and must be shown not to lose the gain (section 10, criterion 2). [Proposed] The spike
settled them for the BM25 score (PL-42, PL-45): a chunk outside the lexical list takes 0, a hybrid candidate and a
bridged chunk alike, so no lexical score is read by key; the minimum is 0, which is exact on every development
question; `n` is 200 (`IG_NAVIGATION_SEARCH_CANDIDATES`) until the gate's development runs fix it (WP4.9).

`mode = lexical`: lexical candidates only. It is also the fallback when the gateway cannot embed the query, and when
dense and bridge search are refused for the corpus's embedding profile (section 8); the response then has
`mode_used = lexical`.

### 7.4 Bounded expansion

`/neighbors` and `/subgraph` are fixed SQL statements over the read contracts: a recursive query with a depth limit,
`UNION` (not `UNION ALL`) so that cycles end, and a row limit (PL-44).
Relations and their contracts:

| Relation | From → to | Contract |
|---|---|---|
| `ACTIVATES` | chunk ↔ concept | `graph_api.chunk_concepts_v1` |
| `RELATED_TO` | concept ↔ concept | `graph_api.concept_related_v1` |
| `MENTIONS`, `NAMES` | chunk ↔ entity | `graph_api.chunk_entities_v1` (bridging entities unless asked otherwise) |
| `CO_MENTIONED` | entity ↔ entity | `graph_api.entity_comention_v1` |
| `BRIDGES` | concept ↔ concept | `analytics_api.supergraph_edges_v1` |
| `PART_OF` | concept → community → community | `analytics_api.community_members_v1`, `communities_v1` |

[Proposed] Truncation of a hub follows a fixed order, so every call returns the same neighbours: weight descending,
nulls last, then the neighbour's id. `BRIDGES` and `PART_OF` are refused until Stage 6 (section 6.1; PL-31, PL-34).

[Proposed] As built in release v0 (PL-44), one recursive statement serves both endpoints, for one hop or two:

- Each relation is a pair of arms, one per direction, guarded by the walked node's type and by the relations asked.
  `MENTIONS` and `NAMES` reach only the entities that bridge in their layer, unless `names = all`; an entity reached
  is filtered, an entity walked from is not.
- Each node walks its `max_nodes` heaviest edges over the relations asked, in the order above; among neighbours of
  several types, the type comes before the id, and the relation after it (a chunk and an entity can share a mention
  and a name). `UNION` drops a row that an earlier one repeats. The
  walk stops at a fixed number of rows (100,000), and the answer then says `truncated`.
- The answer keeps the first `max_nodes` nodes: nearest hop first, then by the heaviest edge that reached them, in the
  same order. It keeps the edges walked between them, each once, in the same order, at most `max_edges`.
  `truncated` says whether a node's neighbours, the nodes, the edges or the rows were cut.
- An edge's direction is its relation's: chunk to concept (`ACTIVATES`), chunk to entity (`MENTIONS`, `NAMES`),
  the lower id to the higher (`RELATED_TO`, `CO_MENTIONED`).
- `RELATED_TO` from the higher concept reads an index on `concept_hi` ([04 §5](04-graph-ssd.md#5-data-model-and-persistence)).

Path finding between two nodes is not offered in the first version (section 12, N-4).

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| all data services | read contracts | a contract view missing a column the API expects fails the start-up check, not a request |
| `llm-gateway` | query embedding | unavailable or slow beyond the request deadline: lexical fallback, reported in the response |
| `description-api` | summary on demand | unavailable: `503 dependency_unavailable` for the summary; the node details endpoint is unaffected |
| `analytics` | a run triggers a layout | covered by section 7.1 |
| `coordinator` | the layout job; `pipeline_api` for status | — |
| web application | HTTP | the application is static files; it holds no secret and no data between sessions |

A start-up check compares the corpus's `embedding` profile with what the gateway's `embedding` route reports
(`GET /v1/routes`); on a mismatch the dense and bridge modes are disabled and the status endpoint reports
`profile_mismatch`, because a query vector from another model would rank silently wrong. [Proposed] In place of the
start-up check, the comparison runs with each `hybrid` or `bridge` search, before its question is embedded, since
corpora are bound after start-up. A search is answered by `lexical` when the route does not match, when the gateway
fails or answers outside its contract (a vector that is not finite among it), or when it does not answer within
`IG_NAVIGATION_SEARCH_DEADLINE`, which bounds the connect and each read and write of each of the two requests. The
search holds no database connection while it waits. The status endpoint reports what the database shows, an unbound
or centring profile, and not the route (PL-45). [Proposed] The same holds
for a profile that centres vectors (`centring` other than `none`,
[02 §3.2](02-ingestion-ssd.md#32-embedding-profile)): a query vector cannot be centred as the stored vectors were.
The status endpoint then reports `profile_mismatch`, and a `hybrid` or `bridge` request is answered by `lexical`
with `mode_used = lexical` (section 7.3; PL-33).

Sequence: the last steps of
[01 §9.1](../01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph).

---

## 9. Deployment and configuration

| Aspect | `navigation-api` | `navigation-layout` | Web application |
|---|---|---|---|
| Runtime | CPU container, stateless | CPU container | static files served by the reverse proxy |
| Replicas | two or more where availability is required | one | — |
| Configuration | `IG_NAVIGATION_MAX_NODES`, `IG_NAVIGATION_MAX_EDGES`, `IG_NAVIGATION_SEARCH_CANDIDATES`, `IG_NAVIGATION_SEARCH_DEADLINE`, `IG_NAVIGATION_STATEMENT_TIMEOUT`, `IG_LLM_GATEWAY_URL` | `IG_NAVIGATION_LAYOUT_MEMORY_LIMIT` | the API base path |
| Secrets | database credential of a read-only role (`SELECT` on the `navigation` schema and on `*_api`), service token. [Proposed] Before Stage 9 the `navigation` role owns no table, so `navigation-api` uses it and no separate read-only role is made (PL-34) | database credential (role `navigation`, the writer of its schema) | none |
| External dependencies | PostgreSQL; `llm-gateway`; `description-api` | PostgreSQL | `navigation-api` |
| Health | `/ready` when the database is reachable and the contract check passed. [Proposed] The check covers only the views that the release reads (PL-34) | `/ready` when the database is reachable | — |

[Proposed] Release v0's defaults: `IG_NAVIGATION_MAX_NODES` 200, `IG_NAVIGATION_MAX_EDGES` 1,000,
`IG_NAVIGATION_STATEMENT_TIMEOUT` 5 seconds (PL-44), `IG_NAVIGATION_SEARCH_CANDIDATES` 200,
`IG_NAVIGATION_SEARCH_DEADLINE` 2 seconds (PL-45).

A read replica of the database can serve `navigation-api` when read load requires it; nothing in the design depends
on it.

---

## 10. Testing and acceptance criteria

| Level | Expectation |
|---|---|
| Unit | the fusion and bridge ranking functions against the prototype's on recorded inputs; residual query arithmetic; the guards of section 7.3; bounds and truncation; reference resolution |
| Integration | every named SQL statement against a fixture corpus, with its plan checked for index use; the run-and-layout switch; cache validators change exactly when the basis changes, and a response without an epoch carries none |
| Contract | the HTTP endpoints against the committed endpoint table; the gateway and `description-api` calls against stubs of their contracts; the start-up contract check |
| Failure | gateway down → lexical fallback; `description-api` down → details without a new summary; a hub node → truncated response within the bound |
| End-to-end | from the web application: open the map, zoom to a concept, open a chunk, follow an entity to another branch, run a search |

Acceptance criteria:

1. **Bridge expansion parity.** On the reference corpus, for 200 random seed sets, the chunks returned by the bridge
   step (7.3, step 4) equal those of the prototype's `EntityGraph.bridges`. [Proposed] With the same base scores the
   top 5 equal the prototype's too. This is the Wikipedia measure of the proposal's Phase 1 gate, as the owner named
   it on 2026-12-06 (IM-40). The port is exact in two more ways: the SQL bridge step returns the prototype's
   candidate sets for every question's seeds on the evaluation set of criterion 2, and the ranking functions equal
   the prototype's on recorded inputs. Sets carry no float arithmetic; a difference between the ranking functions is
   accepted only where the two swapped scores differ by less than 1e-6 in the prototype's own ranking, and each such
   case is listed (PL-32).
2. **Retrieval regression gate.** On the evaluation set of the confirmed result (1,600 questions over 31,869
   passages), with the embedding model of that result, `mode = bridge` shows no regression of recall@5 against the
   prototype's in-process ranking computed on the same vectors (documented value: 0.603, against 0.585 for the fusion
   baseline; lac: `docs/v4-entity-bridges/query.md`), and stays above `mode = hybrid`. This is the proposal's Phase 1
   gate ("zero regression of recall@5"). [Proposed] It is judged by the owner's rule of 2026-12-06 (PL-32): the
   deployed service, queried over HTTP through the proxy on the 1,600 test questions, shows no regression when the
   95 % paired-bootstrap interval of (service − in-process) recall@5 is not wholly below zero. `n` and the lexical
   configuration are tuned on the 1,600 development questions only; the test split is run once per frozen
   configuration, and every test run is reported. The evaluation corpus is imported with its recorded vectors and
   mentions and binds no `growth` profile, since the bridge query reads no concept (section 7.1). The report gives
   both bounds of the interval, the differences per question, the service's `bridge` minus the in-process `hybrid`,
   and whether the service's `bridge` lies within the prototype's parity margin of 0.02 of the in-process `bridge`. The verdict run uses the recorded
   question vectors; a second run embeds the questions live and first checks that their mean cosine to the recorded
   ones is at least 0.999. If the candidate approximation of section 7.3 fails the gate while criterion 1 holds, the
   remedies come in a fixed order before the endpoint is released: find in process which part costs recall, raise
   `n` on the development split, then the owner decides the lexical scorer (O-3). After the Stage 4 lexical spike the
   owner chose a BM25 score computed in SQL (PL-42); if the gate still fails on it, the scorer returns to the owner.
3. No response contains more than `max_nodes` nodes or `max_edges` edges.
4. A `node_ref` of a merged concept and of a split community each resolve to their successors.
5. With the gateway stopped, the map, node, chunk and lexical search endpoints all answer.

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable as is | `residual_queries`, `pinned_ranking`, `unit` (lac: `v4_entity_bridges/query.py`); `word_grams` and `words` for the asked names (lac: `v4_entity_bridges/mentions.py`); the Cypher queries in lac `docs/cypher/queries/` (`bridge_expansion_v4.cypher`, `rag_subgraph_v4.cypher`) as the specification of the SQL statements that replace them |
| Replaced | the static sphere; the array form of `EntityGraph.bridges` by a SQL join over `chunk_entities_v1` |
| Rendering | [Intended] a WebGL graph renderer in the browser (the proposal names two candidates). The choice is a front-end decision and does not affect the API. |
| Graph extension | [Intended, with the proposal's own caveats] an in-database graph engine for the backbone. Not used: the validated traversals are one and two hops, which indexed joins serve, and the extension keeps a private copy of the compiled graph per connection. A pilot in Stage 9 measures relational expansion; only a miss reopens the question ([ADR 0010](../adr/0010-graph-navigation-and-visualisation.md)). |
| Risk | the candidate approximation in search (section 7.3) |
| Risk | layout quality and stability are visual properties with no automatic test; the acceptance is a review on real data |
| Risk | a composed map response for a level with thousands of nodes; `bbox` and `limit` bound it, and the layout's nesting keeps the top level small |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| N-1 | A read-only backend and a separate web application; relational traversal first. | Accepted (2026-12-04): [ADR 0010](../adr/0010-graph-navigation-and-visualisation.md) |
| N-2 | Layout algorithm and renderer. | Open; decided by a prototype on real data in Stage 9 |
| N-3 | Is the search endpoint a product feature of the map (a search box) or an API for other systems as well? It decides rate limits and whether results need access filtering per document (C-1 in [10 §12](../infrastructure/10-contracts-and-data-models.md#12-open-questions); corpus-level access only in this version, decided 2026-12-06). | Open; the product owner |
| N-4 | Path finding between two nodes. | Not in the first version; bounded bidirectional search can be added on the same contracts |
| N-5 | Question answering: synthesis, a query router, a corpus-wide (community-based) path. | Open (O-6); the proposal's Phase 4 includes it, the brief does not |
| N-6 | The embedding model at query time must be the corpus's; a hosted model that is later withdrawn forces a `rebuild_corpus`. | Risk, recorded; it is a reason to prefer a self-hosted embedding model |
| N-7 | The reach-then-rank walk (`DualGraph.reach`) as a retrieval mode. | Not offered: the prototype's evaluation rejected it as a ranking (lac: `docs/v4-entity-bridges/query.md`); the graph it walks is still served for exploration |
