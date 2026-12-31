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
- Answer synthesis: the service `agent`'s, over this service's operations
  ([ADR 0012](../adr/0012-question-answering-agent.md)). Query routing over several retrieval paths is nobody's.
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
| NAV-13 | Take one description of a part of a corpus, a scope, in every operation that counts, reads or searches a set of chunks (section 7.5). | Proposed (AG-2, accepted by the owner 2026-12-25) |

---

## 4. Non-functional requirements

| Area | Requirement |
|---|---|
| Scalability | `navigation-api` is stateless and scales by replicas. No endpoint's cost grows with the corpus: all are keyed lookups, bounded expansions or top-k searches. |
| Availability | Map browsing depends on PostgreSQL only. With the gateway down, search falls back to lexical ranking and says so. With `description-api` down, node details still carry passports. |
| Reliability | Read-only. The served run and layout switch together, so the map never shows positions of one run with communities of another. |
| Performance | No target is set here. The proposal's Phase 3 gate for graph expansion (p95 under 10 ms) is quoted in the [roadmap](../12-implementation-roadmap.md). [Existing] The prototype measured two-hop expansion at 0.3 ms in process and 9 ms through the graph database at the median, and about 6 ms per question for the bridge query in process (lac: `docs/v4-entity-bridges/query.md`). To measure: latency per endpoint at p50 and p95 against corpus size; search latency by phase. |
| Security | Every request to the API is authenticated at the proxy; the API authorises by corpus and role. [Proposed] The web application's static files are served without a token: they hold no secret (section 9; PL-61). Queries use bound parameters and fixed statements; no client-supplied query language. Chunk text leaves the system only through this API. Search queries are not logged in full. |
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

[Proposed] The three tables arrive with Stage 9 (migration 0032; PL-34, PL-78): a `layout_nodes` row holds a concept
or a community at level 0 to 2, a circle in the unit circle and a parent community or none, and goes with its
layout. A layout build deletes the layouts of runs that analytics has pruned, but the served one (PL-78). `served`
is the one switch of the map: every read of the served run goes through it (section 7.1; PL-60). [Proposed] Migration
0034 indexes `layout_nodes` by (`corpus_id`, `run_id`, `layout_profile`, `level`, `parent_ref`) for the map's level,
a parent's children and the top level (PL-81).

Read models. The API composes its responses from the contracts with joins inside PostgreSQL; it keeps no copy of graph
data. [Proposed] If measurement shows a composed response too slow, the remedy is a materialised view in this schema,
refreshed by a `navigation` job after a new epoch or run. None is defined now.

**Layout profile**

| Parameter | Meaning | Value |
|---|---|---|
| `algorithm` | placement method per level | Intended: a force-directed method or hierarchical radial grouping (proposal §5). [Proposed] The first profile, `packed`, uses nested circle packing computed on the server: each node's children are packed inside its circle; edges are drawn but do not place nodes. It is deterministic and has no parameter to tune; a force-directed profile is the later alternative (N-2; PL-60). |
| `nesting` | children are placed inside the area of their parent | Proposed, so that zooming in never moves the reader elsewhere |
| `stability` | how a layout relates to the previous run's | [Proposed] A node that the served layout holds keeps its place, and the first layout of a corpus starts from none (below; PL-194). Two builds of one run and profile over one served layout give equal rows. Two builds read equal sizes only on one graph state: a concept's size is its member count when the build reads it (PL-79) |
| `seed` | random seed | none: the packing has no random step (PL-60) |

[Proposed] The `packed` profile is `{"algorithm": "packed"}`: the rule below is the method's, so a profile names no
other value (PL-60). Level-2 circles are packed in the unit circle, level-1 circles inside their parent, concepts
inside theirs. A circle's area follows its `memberships` (a concept's: its member count, [10 §8](../infrastructure/10-contracts-and-data-models.md#8-read-contracts)):
siblings' areas are in proportion to it, and each packing is scaled to fit inside its parent. Siblings are placed by
area descending, then by id. Every `x`, `y` and `r` is in the frame of the unit circle, so one viewport selects at
every level. [Proposed] The method is the front chain of Wang et al. (2006) as d3-hierarchy's `packSiblings` has it,
ported; a packing is scaled so that the circle centred on its bounding box that holds it is its parent's, which leaves
a little slack beside the smallest enclosing circle. An area is at least 1, so a community whose `memberships` is 0 and
a concept the active growth run no longer holds still have a circle. The method takes square roots and the four
operations only, and nothing random, so a run and a profile give the same rows on every platform (PL-79).

[Proposed, PL-194] **Places are kept between runs.** A community that lineage continues keeps its identifier
([05 §7.3](05-analytics-ssd.md#73-lineage-matching)), and a concept has its own, so the served layout, the one on the
map until this build, tells where each was. Inside a parent that it holds, at every level:

- a node that it holds starts at its place there, as a share of the parent's circle; one that comes from another
  parent, at the rim on the side it was on; a new one at the rim;
- the siblings are then parted by as little as it takes, the smaller of two moving more, inside the circle that their
  packing takes, so that circles stay about as large as packed ones and areas in proportion. Circles that are still
  not apart after 100 rounds are wedged, and the circle around them widens by a thousandth a round until they are.

Siblings of which the served layout holds none, or whose parent is new, are packed as above. So a corpus's first run is
packed whole, and so is the first one after a regrow, whose concepts and communities are all new. The rule belongs to
the method, so the profile does not name it, and a corpus takes it with its next run. It moves an island only as far as
the sizes around it ask; where a few islands become more, each has to give way.

Concept positions inside a level-1 community are part of the layout. Chunks and entities have no stored position; the
web application arranges the few it shows around their concept.

---

## 6. Interfaces and contracts

### 6.1 HTTP (`navigation-api`, public through the reverse proxy)

All paths are under `/v1/corpora/{corpus_id}`; a corpus alias is accepted in its place and resolved through
`pipeline_api.corpora_v1` per request, so switching the alias moves readers to the rebuilt corpus. Conventions: [10 §9](../infrastructure/10-contracts-and-data-models.md#9-http-api-conventions).

| Method and path | Parameters | Response (main fields) |
|---|---|---|
| `GET /map` | `level` (default: the top level, without `parent` only); `parent` (a `node_ref`; children of that node, whose level follows from it); `bbox` (optional viewport); `limit` | `nodes[]` `{node_ref, level, x, y, r, size, title, lead, top_terms, summary_state, entity_counts, entity_counts_partial, documents}`, `edges[]` `{source, target, weight}` (`BRIDGES`), `basis`, `truncated` |
| `GET /nodes/{node_ref}` | — | `{node_ref, type, status, redirect, parent, label, size, passport, summary, counts, position, basis}` |
| `GET /nodes/{node_ref}/children` | `limit`, `cursor` | `items[]` (community → child communities or concepts; concept → chunks by weight; entity → chunks), `next_cursor`, `basis` |
| `GET /nodes/{node_ref}/neighbors` | `relation` (one of the relationship names of [10 §2.1](../infrastructure/10-contracts-and-data-models.md#21-node-and-edge-references)), `limit` | `nodes[]`, `edges[]`, `truncated`, `basis` |
| `GET /subgraph` | `seeds` (up to 20 `node_ref`), `hops` (1 or 2), `relations`, `max_nodes`, `max_edges` | `nodes[]`, `edges[]`, `truncated`, `basis` |
| `GET /chunks/{chunk_id}` | `context` (`none` or `section`) | `{chunk_id, text, ordinal, char_start, char_end, document, section, concepts[], entities[], retired}`, `basis` |
| `POST /search` | `{query, mode: "hybrid" \| "bridge" \| "lexical", k, explain?, scope?, reach?}` | `results[]` `{chunk_id, score, rank, role: "seed" \| "bridge" \| "base", via?: [entity node_ref], snippet, document: {ref, title, date, kind}, topics: [{ref, community}]}`, `mode_used`, `basis`; with a scope also `scope_size`, `resolved` and each result's `in_scope` |
| `POST /search:batch` | `{queries: [1 to 12 questions], mode, k, explain?, scope?, reach?}` | `answers[]`, one for each question in the order of `queries`, each what `POST /search` answers for it alone (section 7.3; PL-203) |
| `POST /nodes/{node_ref}/summary` | as [06 §6.1](06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) | forwarded to `description-api`; the stream is passed through |
| `GET /status` | — | newest sealed batch, epoch, run, served layout, the map's state, pipeline lag, bound profiles |
| `GET /health-report` | `run_id` (default: the served run) | the markers of `analytics_api.health_reports_v1` (role `operator`) |
| `GET /nodes/{node_ref}/documents` | `coverage` (default 0.8), `limit` | `{node_ref, items[] {document, share, document_share, chunks, chunk_id}, truncated, total, basis}` |
| `GET /status/epochs` | `limit`, `cursor` | `items[]` `{epoch, cause, published_at, through_batch_seq, batch, run}`, `next_cursor` |
| `GET /status/entity-types` | — | `{extractor_profile, labels[]}` |
| `GET /status/documents` | — | `{documents, chunks, dated {documents, from, to}, kinds[] {kind, documents}, other_kinds}` |
| `POST /chunks:facet` | `{scope, by, level?, labels?, link?, order?, limit?, cursor?}` | `items[]` by the dimension, `total`, `truncated`, `next_cursor`, `scope_size {chunks, documents, undated?}`, `resolved`, `basis` |
| `POST /entities:search` | `{name, labels?, scope?, limit?}` | `items[]` `{ref, name, label, status, redirect, match, chunks, mention_degree, name_degree, anchor_status, name_status, specificity}`, `total`, `truncated`, `basis`; with a scope also `scope_size`, `resolved` |
| `POST /chunks:read` | `{refs?, scope?, from?, around?, max_chars?}` | `extracts[]` `{document: {ref, title, date, kind}, chunks, starts, text, complete, next, topics: [{ref, community}]}`, `chars`, `truncated`, `left` `{documents, chunks}`, `basis`; with a scope also `scope_size`, `resolved` |
| `POST /nodes:search` | `{query, level?, parent?, limit?}` | `items[]` `{ref, level, title, lead, top_terms, summary_state, entity_counts, entity_counts_partial, documents, size, score, community, domain, concepts, passages: [{ref, document}], parent: {ref, title, top_terms, summary_state}}`, `mode_used`, `total`, `truncated`, `basis`; with a `parent` also `resolved` |

Release v0. [Proposed] Stage 4 serves the node, neighbours, subgraph, chunk, search and status endpoints; the others
arrive with Stages 9 and 8. Fields that later stages fill are null in v0: `parent`, `passport`, `summary` and
`basis.run_id`. The relations `BRIDGES` and `PART_OF` read analytics' contracts and are refused with
`invalid_request` until Stage 9 (PL-34). [Proposed] Every operation on communities (a community's details, its
children, `PART_OF`, `BRIDGES`, a node's parent and passport, the map and the health report) arrives in Stage 9 with
`served`, since it reads the served run and no run is served before the first layout (section 7.1). The summary
arrives in Stage 8 (PL-59). [Proposed] WP9.3 serves them all but the map, which WP9.4 serves; `/subgraph` walks
every relation when the request names none (PL-80, PL-81).

[Proposed, PL-108] A node's documents, `GET /status/epochs` and `GET /status/entity-types` were contracted before they
were built, so that the page of L2 and L4 is built against their examples; L4 serves a node's documents and L2 the other
two ([plan](../../plans/demo-kickoff.md)). A node's documents rank the documents a concept or a community is made of: a
document's `share` is the sum of the membership weights (`graph_api.chunk_concepts_v1`) of its current chunks in the
node over that sum for all the node's current chunks, a community's weights summed over its concepts in the served run
(a level-2 community's through its level-1 communities); `document_share` divides the same sum by the document's weights
in every concept, and is 0 when they are. Current chunks are sealed and not retired, as search reads them (section 7.3).
Each document names its chunk of highest weight in the node, its weights summed as the share sums them, which opens its
text. The list stops once the shares reach `coverage` (0.8 by default) or at `limit`; `total` counts every document with
a share. [Proposed, PL-138] The statement is the shared library's (`ig_common.documents`): a topic's description takes
its sources from the same ranking ([06 §7.5](06-description-reconciliation-ssd.md#75-generation-step-shared)). A node
whose current chunks weigh nothing lists no document, nor does a community outside the served run (NAV-10 gives the
redirect); a concept lists its chunks' documents in any status, as its children do. ponytail: a node's documents add its
memberships up on each request, a cost that grows with a community, and a listed document's `document_share` joins the
corpus's memberships (about 5 ms at 25,000); a table of shares per run once either grows too large. A chunk's text in
its document is `GET /chunks/{chunk_id}` with `context = section`: the section's text, the whole version's normalised
text while a version has one section ([02 §7.2](02-ingestion-ssd.md#72-ingestionprocess_document)). Its `Chunk` carries
the chunk's `ordinal` and its offsets in that text, which count Unicode code points, the end excluded ([02
§5](02-ingestion-ssd.md#5-data-model-and-persistence)): a page highlights the chunk without joining chunks, and converts
the offsets where its strings count UTF-16 units. The epochs read `graph_api.epochs_v1`, `ingestion_api.batches_v1` and
`analytics_api.runs_v1`, newest first, each with the run the map serves on it, else a running one, else the latest
finished; the cursor names the last listed epoch, so an epoch published meanwhile does not shift the pages. The entity
types are the `labels` of the bound `extractor` profile. Every path sits under a segment the proxy already sends to this
service (`nodes`, `chunks`, `status`), so the proxy does not change.

[Proposed, PL-149] `GET /status/documents` says what a corpus's documents say of themselves, which a reader needs to ask
about a period or a kind: how many documents hold a current chunk, and how many chunks; how many of them carry a `date`,
and the first and last of these; and the twelve kinds with most documents, with the number of the others. A document
whose first batch is not sealed, and a deleted one from the batch that retires its chunks on, hold no current chunk and
are not counted, so the numbers are those of the scope without a clause (section 7.5), and the two keys are read as its
clauses read them. It carries no `ETag`: a registration changes the answer without a batch. ponytail: it reads the
corpus's chunks and documents on each request.

[Proposed, PL-150] `POST /chunks:facet` counts a scope's chunks over one dimension: by document, topic, community,
entity, entity type or chunk. What an item shows, its three numbers and the orders are those of the
[Toolset §5.5](../../agent/01-toolset-ssd.md); section 7.6 says how they are counted. An option that the dimension does
not have, an order it does not know and a cursor this API did not give are `invalid_request`. A page holds `limit`
items, all that the setting allows when it is left out, and never more than `IG_NAVIGATION_MAX_NODES`.

[Proposed, PL-151] `POST /entities:search` finds entities by name, in a corpus or in a scope: the way in for a question
that starts from a name. The answer is candidates in the order of the [Toolset §5.4](../../agent/01-toolset-ssd.md), at
most as many as a facet's page, and has no cursor: a name that meets more is a name to narrow, by its words, by `labels`
or by a scope. Section 7.7 says how a name is matched.

[Proposed, PL-152] `POST /chunks:read` returns text, one extract a document: a document from its beginning or from a
chunk on, the part of a corpus that a scope names, or named chunks, each with up to three neighbours on either side.
The answer holds at most `max_chars` characters, all that `IG_NAVIGATION_MAX_CHARS` allows when it is left out, and at
most `IG_NAVIGATION_MAX_NODES` extracts; `next` of an extract is where the same document is read on. The rules are
those of the [Toolset §5.6](../../agent/01-toolset-ssd.md); section 7.8 says how the text is chosen and joined. A
request with neither `refs` nor a scope, and `from` without one document alone in `refs`, are `invalid_request`; a
retired chunk, and a `from` of another document, are `not_found`.

[Proposed, PL-154, PL-202] `POST /nodes:search` finds topics, or with `level` 1 or 2 the communities that hold them, by subject:
the way in for a question that names no entity. The answer is at most as many nodes as a facet's page, and has no
cursor. `parent` keeps it to one community's topics; a merged or split one is read as its successors, which `resolved`
names, one outside the served run is `not_found`, and a `level` that is not below the parent's is `invalid_request`.
The rules are those of the [Toolset §5.9](../../agent/01-toolset-ssd.md); section 7.9 says how the question is read.

[Proposed, PL-206] The passage from the map to the text needs no second call. A node that `POST /nodes:search` lists
comes with what the map shows of it without a model, with the best two passages of its count and with the community
next above it by its name (section 7.9). A result of `POST /search` and an extract of `POST /chunks:read` name the
`topics` that the passage lies in, each with its community (sections 7.3 and 7.8). Every field is an added one: no
field that the answers had changes, no model is called, and nothing is stored for it
([plan](../../plans/graph-exploration.md), N3.5).

Map. [Proposed] One level of the served layout (PL-60). Without `parent`, `level` defaults to the top level; with
`parent`, the map serves that node's children, one level below the parent, and a `level` that contradicts it is
`invalid_request`. With `bbox`, the nodes are those whose circles meet it. The nodes come largest
first, at most `limit` of them, and `truncated` says when the window was cut. The edges are `BRIDGES` at every level,
between the returned nodes only: between concepts from `analytics_api.supergraph_edges_v1`, between communities of a
level from `analytics_api.community_edges_v1`, both of the served run. `size` is the node's `memberships` (a
concept's: its member count). `top_terms` comes from the node's passport. `title` and `summary_state` come from
`description_api.summaries_v1`; `title` is null without a summary, and the web application then shows the top terms.
[Proposed, PL-141] `lead` is the first paragraph of a description, which stands alone
([06 §7.5](06-description-reconciliation-ssd.md#75-generation-step-shared)): a level read at a glance once its nodes are
described. It is null without one, and for a text without `sources`, version 2's, whose first paragraph is not one.
[Proposed, PL-137] Two fields say what a node is without a model. `entity_counts` is `{label: {entities, density, top}}`
from the passport's entity profile ([06 §5](06-description-reconciliation-ssd.md#5-data-model-and-persistence)): every
type of the node, with `top`, three names by the profile's rank, for the three types that hold most of its entities and
empty for the others, so that a level's answer stays small; null where the passport has no entity profile.
`entity_counts_partial` says that the figures are lower bounds: a community's are where its profile is `capped`, and a
concept's never are, since they are counted before the cut. `documents` is the titles of the documents its
representative chunks come from, in the chunks' order, each once, three at most, looked up by chunk. The node's details
hold the whole profile, `capped` among it.
[Proposed] The parent is a community, since the map holds no level below a concept: another node is `invalid_request`,
and a community that the served layout does not hold is `not_found`. `bbox` is four finite numbers `x0,y0,x1,y1` with
`x0 <= x1` and `y0 <= y1`, in the frame of the unit circle; any other is `invalid_request`, refused before the basis,
and each is brought within [-3, 3], which changes no answer, since a circle lies within [-2, 2]. A circle meets the
window when its centre is no farther from the window than its radius; without `bbox` the window is the square around the
unit circle, which meets every circle. Circles of equal radius come by reference. The edges come heaviest first, then by
their ends, at most `max_edges`, and `truncated` is set when the nodes or the edges were cut. A concept that the active
growth run no longer holds is not on the map, as it is no child (section 7.4). A level the served layout does not hold
gives an empty map. Without a served run, or with one that analytics has pruned, the map is empty and a parent is
`not_found`. `top_terms` are the passport's terms in its order, an empty list without one; `summary_state` is `absent`
without a summary row (PL-81). ponytail: a level's circles are scanned for the window; a spatial index when a level
holds too many.

Bounds. `limit`, `max_nodes` and `max_edges` have server-side maxima set in configuration. An expansion that meets a
node with more neighbours than the bound returns the heaviest ones and `truncated: true` (order in section 7.4).
[Proposed] `/neighbors` answers the node's neighbours without the node itself, at most `limit` of them; `/subgraph`
answers the seeds and what they reach (PL-44). Each node comes with its `label`, so a reader of a graph answer asks for
no node to name it: an entity's canonical form, a chunk's document title and, for a concept or a community, its
summary's title or, without one, the three leading terms of its passport (PL-171); null for one with neither. A list of
children and a node's details hold the same.

Node details. [Proposed] A node's `counts` are a chunk's concepts, mention links and name links; a concept's members
and the batches that created and last changed it; an entity's mention and name degrees, their statuses and its
specificity. `size` is a concept's member count and an entity's mention degree. A chunk becomes a node when it is
sealed. An id past the largest one is `not_found`, and so is a community while no run is served (PL-44, PL-80).
`redirect` names a merged or split node's successors, by id: a concept's from `graph_api.concept_redirects_v1`, an
entity's its `redirect_to` (a split entity records none, so its `redirect` is empty; PL-44), a community's below
(PL-80).

[Proposed] From Stage 9 (PL-59): a community's details carry its level, its parent, its counts (concepts and
`memberships`), its passport, its status and, for a community that is not `active`, its successors; its `size` is its
`memberships`, as on the map. A community of the served run is read from that run. `communities_v1` has a row per
kept run, so a community outside the served run is read from its newest kept run, else from its identity row: one row
either way. A concept's `parent` is its level-1
community in the served run, and its passport is the newest. `position` is the node's place in the served layout,
`{level, x, y, r}`, and null for a node the layout does not hold (a chunk, an entity, a concept newer than the served
run, a community outside it). With it the web application moves its window to a node reached in another branch.
[Proposed] A community of the served run is `active` there, whatever its identity row says: a later run whose layout
is not served yet may have ended it, and the map still shows it. Outside the served run a community has its identity's
status and no parent. Its `counts` are `{level, concepts, memberships, run_id}` of the row it is read from, null but
the level from the identity row. `passport` and `summary` are the node's rows of `description_api.passports_v1` and
`summaries_v1` without `node_ref` and `corpus_id`, null without one (PL-80).

Children. [Proposed] A node's children come heaviest first, then by type and id: a level-2 community's level-1
communities by `memberships` and a level-1 community's concepts by member count, both of the served run, so a
community outside it has none; a concept's chunks by the weight of their membership; an entity's chunks by the score
of their best link, nulls last. A chunk has none. A concept that the active growth run no longer holds (after a
`regrow`, until a run of the new one is served) is no node: a community's children and `PART_OF` leave it out, while
the served layout still draws its circle. A page holds at most `limit` children, within
`IG_NAVIGATION_MAX_NODES`. `next_cursor` is where the next page starts, decimal digits; a cursor that is not one the
API gives, a longer one included, is `invalid_request`, refused before the basis. The order is fixed, so the request has no `order`
(PL-80). ponytail: a page is an offset into the sorted children; a key cursor when a node has too many to sort for
each page.

Health report. [Proposed] The markers of a run of the corpus, by layer and name, for role `operator`: the served
run's by default. A marker's `value` is null where it cannot be computed. A run of another corpus, a run without
markers (pruned, or never finished) and a corpus without a served run are `not_found`. The report carries no
validator (PL-80).

Search answers. [Proposed] A result's `snippet` is the preview of its passage; [Proposed, PL-153] its `document` is the
chunk's, with the two keys of its metadata read as a scope reads them; `via` names a bridge's entities, those of the
names it shares with a seed. With `explain`, `scores` gives the parts of a result's score:
`dense`, the cosine; `lexical`, the score of `lexical_search_v1`, null outside its list; `bonus`, what the bridge adds,
1.2 for a seed and 0.2 times the best residual cosine for a bridge, null otherwise. A `hybrid` or `bridge` score is
`dense` plus the mode's lexical weight times `lexical` divided by the question's best lexical score (inside a scope, the
scope's best), plus `bonus`; a `lexical` score is `lexical` (PL-45).

Previews. [Proposed, PL-179] The preview of a passage, in an answer of search or of a facet by chunk, is the part of its
text that holds most of what it was asked by, at most 200 characters (`ig_navigation.preview`). It shows and does no
more: no result, count or order depends on it.

- **What it is asked by**: the words of the question; the items of the scope's `text` clauses, but for one under `not`;
  the own names of the entities that its `mentions` clauses name, merged ones followed; and for a bridge the names of
  the entities in its `via`, for that result alone. The names are read by one statement, and only here.
- **What a word meets.** An item of a `text` clause meets a word that begins with it. Another word meets a word of the
  text that the entities' forms join with it (`ig_common.forms`): the same word, letter case aside, and for a Cyrillic
  one the same lemma. A compound of letters meets by its parts too, as in the index; `AB 14.5`, which the index finds by
  `AB-14`, is not met by that. The dictionary knows few names, so two Cyrillic words also meet when they begin with five
  letters alike and end in four others at most. That joins some words that are not akin, which costs a preview its
  place and nothing else; it is why no search and no count may use it. A Latin word has no such rule.
- **Which words come first.** A word of up to four letters most often names nothing (`when`, `with`, `коли`), and in the
  passages that a name found it is the rare one. So where the question or name that holds it has a longer word, or a
  designation, it counts only in a passage that holds none of the others.
- **Which place.** The more places of a word there are in the passages listed together, the less it weighs (by the
  square root), so that a common word does not choose the place; a word met twice in one place counts once. The
  heaviest 200 characters are shown, the first of equals, cut between words, with `…` at an end that was cut. A passage
  of up to 200 characters is shown whole.
- **Nothing met**: the first 200 characters. So it is where a scope names a topic or a document and nothing else.

Reference resolution. A request for a node whose status is `merged` or `split` returns `200` with `status` and
`redirect: [node_ref, ...]`; the web application follows it. A `retired` or `dormant` node returns its last known
details with the status. An unknown reference is `404 not_found`. [Proposed] A community's successors come from
`analytics_api.lineage_v1`, a concept's from `graph_api.concept_redirects_v1`; the web application follows a
successor a bounded number of times (PL-59). [Proposed] A community's successors are the `to_ids` of the `merge` or
`split` event whose `from_ids` hold it; a `retired` community names none (PL-80).

Caching. `GET` responses carry an `ETag` derived from the basis (`epoch`, `run_id`, and the passports and summaries
an answer carries) and `Cache-Control: private`. A request with a matching `If-None-Match` is answered `304`. The
basis is read with the request, so a new epoch, run, passport or summary changes the `ETag` without a cache server and
without the API consuming events. A document registered again under another title shows it at the next seal. [Proposed]
A corpus without an epoch answers with `basis.epoch = null` (section 7.1), and a response without an epoch carries no `ETag`: a validator made of a null basis would stay the same while the structural layer
changes (PL-33). [Proposed] The `ETag` starts with the newest epoch and the newest sealed batch,
`"<corpus_id>.<epoch>.<batch_seq>…"`: a seal changes a chunk's details before the epoch that follows it (section
7.1). The graph's own changes between a seal and its epoch, by a growth, a resolution or a build, change the `ETag`
with that epoch. An `If-None-Match` that names it, also as a weak validator, or that is `*`, is answered `304` before
the read, once the request's parameters are valid. A request reads one snapshot: its statements run in one read-only
transaction at repeatable read, so its basis and its data agree (PL-44). [Proposed] From Stage 9 the `ETag` also
follows what the answers describe (PL-59), and every graph read carries the same one,
`"<corpus_id>.<epoch>.<batch_seq>.<described>"`; `getMap` carries it and answers `304` as the other reads do.
`described` is the first 16 hexadecimal digits of an MD5 digest of the served run and layout, the corpus's succeeded
run, the bound `passport` and `summary` profiles (a rebound `summary` turns a summary stale without touching its row),
and the sums of the change stamps of the corpus's passports and of its summaries. A stamp is positive and moves
forward with every change of its row, so a sum moves with a refreshed, added or removed row and with every change of
a summary's state, in whatever order the changes commit; the newest stamp alone misses a change that commits after a
later one, and a count adds nothing to the sum. A run's write changes the succeeded run, and it moves a community
outside the served run to its newest kept run (PL-80). ponytail: two index-only scans of a corpus's passports and
summaries per read; a per-corpus change counter when a corpus holds too many nodes for that.

Statement timeout. [Proposed] Every statement of a request runs under `IG_NAVIGATION_STATEMENT_TIMEOUT`, set on the
API's connections; a statement that exceeds it is cancelled and the request is `503 dependency_unavailable`, retryable
(PL-44). [Proposed, PL-150, PL-200] The same connections plan every statement at each request, and without the values of
its parameters: no connection prepares one, and `plan_cache_mode` is `force_generic_plan`. Every corpus shares the
tables, and their statistics are taken anew only when a tenth of a table has changed. Until then a corpus just loaded is
not in them, and a planner that is told its name expects one row of it and loops over thousands; without the name it
takes a corpus for one of average size. A plan that a connection keeps from before a corpus grew loops in the same way.
The price is a corpus much smaller than the average: it is read by a scan of the table that all corpora share, whose
time grows with what they hold together (3,200 chunks beside 297,000, in memory: 0.13 s to count them, 1 ms by the
index). That ends when each corpus has its partition (PL-30, Stage 5), since these plans prune partitions; they use no
partial index whose condition names a corpus, so a corpus's vector index has to be its partition's.
Nor do they compile a statement (`jit = off`): the compiler is started by a plan's estimated cost, and of the 1.3 s of a
facet by community over one chunk it took 1.2.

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
terms. Until then the map keeps the previous run. Community details, children, `PART_OF`, `BRIDGES`, a concept's
parent, the map and the health report's default read the served run (`served.run_id`), so the map and the details
always agree; search, chunk, entity and concept details use the newest data at once. Before the first run exists, the
map is empty and the status endpoint says why; search already works.

[Proposed] `served` is the one switch (PL-59). A corpus without a served run answers `not_found` for a community and
for the health report without a `run_id`, and an empty map. So does a corpus whose served run analytics has pruned,
which takes more failed layouts in a row than analytics keeps earlier runs
([05 §5](05-analytics-ssd.md#5-data-model-and-persistence)). `GET /status` says which case it is: no run yet, no
layout yet, or a served run that is pruned. [Proposed] Its `map_state` is `no_run` (no succeeded run), `no_layout` (a
succeeded run, none served), `served` or `pruned`, beside `run_id` and `layout`, the served run and layout profile
(PL-80).

[Proposed] A corpus that binds no `growth` profile never has an epoch, as an epoch names a growth run (the evaluation
corpus of section 10 is one). Its read and search responses carry `basis.epoch = null`, and `GET /status` gives a null
epoch and a null lag (PL-33).

### 7.2 Layout build (`navigation.build_layout`)

1. In one `REPEATABLE READ` transaction read the run's communities of both levels with their parents and
   `memberships`, the concepts of each level-1 community with their member counts, and the circles of the served
   layout. [Proposed] Edges place nothing, so the build reads none (PL-60).
2. [Proposed] Pack the circles by the rule of section 5: level-2 circles in the unit circle, level-1 circles inside
   their parent, concepts inside theirs; areas by `memberships`, siblings by area descending, then by id (PL-60). Nodes
   that the served layout holds keep their places (PL-194). Two builds of one run and profile over one served layout
   give equal rows.
3. In one transaction: write `layout_nodes`, set the layout `ready`, switch `served` to this run and layout unless
   a run of a newer epoch (`runs_v1.based_on_epoch`) is already served, since layout jobs are not ordered, and append
   `navigation.layout.built.v1`. This mirrors the switch of `current_run` in
   [05 §7.2](05-analytics-ssd.md#72-steps-of-a-run). [Proposed] A failed build sets the layout `failed` and leaves
   `served` as it was (PL-60).

Key: (`run_id`, `layout_profile`). A repeated job finds a `ready` layout and completes. [Proposed] The job takes the
run and its epoch from its input. A run without communities (one that analytics has pruned, or never wrote) completes
the job without work and without an event. The layout is `building` from before the packing, in a statement of its
own, and `failed` after an error, a lost lease included. The read of step 1 also takes the corpus's newest epoch,
which the build records (10 §8 rule 3): a concept's member count is the one it reads, at or beyond that epoch, as the
export's values changed in place are (05 §6). The transaction of step 3 also deletes the layouts of runs that analytics
has pruned, but the served one (PL-78) and the build's own: if analytics pruned its run meanwhile, the next build
deletes it, so the event's count stays true. A layout's `metrics` are the seconds of its read and packing, its
circles and the epoch it saw, `{"seconds", "nodes", "epoch"}`, and `/metrics` gives those of each corpus's served
layout; the event's `levels` counts the layout's levels, concepts included (PL-79).

`navigation-api` only reads `served` and the layouts; it writes nothing. [Proposed] It runs under a read-only role,
and the build under the `navigation` role (section 9; PL-59).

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
   function from the shared library, so neither holds a copy (PL-29). [Proposed, PL-113] With the Cyrillic rules of
   [03 §3.2](03-entity-ssd.md#32-resolution-profiles) in that function, a question's case forms of a name meet its
   form; the call does not change.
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

[Proposed, PL-153] **Inside a scope** (section 7.5) the ranking is the same, over the scope's chunks as if they were the
corpus. Its candidates come from one statement: the exact cosine to each of its vectors, the best `n`; and the corpus's
lexical ranking, every hit of it and not its best `n`, of which the scope's best `n` are kept, since the corpus's best
for a common word mostly lie outside a narrow scope. A lexical score is the one the corpus gives, counted over the
corpus's statistics, and its share is of the scope's best. The seeds are the scope's best two. A bridge lies in the
scope; with `reach: corpus` it may lie anywhere, and `in_scope` says whether it does, so that a search which starts
inside one domain finds what its names lead to in another. `reach` without a scope, or in another mode, is
`invalid_request`. Since then the request is refused for a key it does not know: `scope` misspelt would search the
corpus. ponytail: each scoped search scores every hit of the corpus and reads the scope's vectors one by one; a lexical
function that takes the scope's condition, and a vector index, when that is too slow.

[Proposed, PL-206] **The topics of a passage.** Each result names the active topics that its chunk lies in
(`graph_api.chunk_concepts_v1`): the heaviest first by the chunk's weight in them, of two as heavy the one with the
lower id, three at the most, and each with its community of level 1 in the served run, which is null for a topic
grown since and where no run is served. A dormant topic is not named, and a chunk that no topic holds, as one sealed
after the newest epoch, has an empty list. One statement reads them for all the passages of a request, those of
every question of `POST /search:batch` among them, a passage of two answers once and each chunk by its key
(`ig_navigation.served.TOPICS`). [Measured] It costs a search nothing that its rule could see: on the stand's two
corpora, for 120 recorded searches asked of this build and of the one before over one database in the same minutes,
a search alone takes 0.44 s at the median on both, and with four at once 1.15 s against 1.14 s for 95 in 100
([report](../../reports/graph-exploration.md)).

[Proposed, PL-203] **Several questions in one request.** `POST /search:batch` takes up to 12 questions under one mode,
`k`, scope and reach, and answers each as `POST /search` answers it alone, in the order asked. It saves what the
questions share. Their vectors come from the gateway in one request, or in as many as the route's `max_batch` asks
for. Without a scope the dense candidates of all of them come from one pass over the corpus's vectors,
`ingestion_api.dense_searches_v1` ([02 §6.4](02-ingestion-ssd.md#64-read-contracts)), where a request each would scan
them once a question. The words, the keyed reads and the bridge step run for each question in turn, in the request's
one snapshot; inside a scope so do the dense candidates, by the scope's own statement. A question whose vector the
gateway does not give is answered by `lexical` and says so in its own `mode_used`, and the others are answered as
asked. A request that would be refused for one of its questions is refused whole. [Measured] Over 44,066 passages a
pass for twelve vectors takes 0.9 s where a scan for one takes 0.36 s. The words of a question take 0.51 s and are
read for each by itself, so the caller that wants twelve answers soonest still sends them in a few requests at once
([report](../../reports/scalable-navigation.md)).

An answer is the single request's for the same vector of its question, to the last bit. [Measured] The stack's model
server gives a text a vector that differs by about a thousandth of a radian with the texts beside it in a request,
as it gives a passage by its batch. So over the 44,066 passages the scores of twelve questions asked together lay
within 0.0003 of those asked alone: the first 20 passages of each were the same in the same order, in `bridge` and
in `hybrid`, and among the first 100 near ties changed places.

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
| `BRIDGES` | concept ↔ concept; community ↔ community of one level | `analytics_api.supergraph_edges_v1`; `analytics_api.community_edges_v1` (both of the served run; PL-60) |
| `PART_OF` | concept → community → community | `analytics_api.community_members_v1`, `communities_v1` (of the served run) |

[Proposed] Truncation of a hub follows a fixed order, so every call returns the same neighbours: weight descending,
nulls last, then the neighbour's id. `BRIDGES` and `PART_OF` are refused until Stage 9 (section 6.1; PL-31, PL-34,
PL-59). [Proposed] From WP9.3 they read the served run, and reach nothing without one (PL-80).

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
- [Proposed] `PART_OF` runs from a concept to its level-1 community and from that to its level-2 one, without a
  weight; `BRIDGES` runs from the lower id to the higher, with the edge's weight. From a community and from the higher
  end they read the indexes of migration 0033 ([05 §5](05-analytics-ssd.md#5-data-model-and-persistence); PL-80).

Path finding between two nodes is not offered in the first version (section 12, N-4).

### 7.5 The scope

[Proposed, PL-149] A scope says which part of a corpus an operation works on: a set of current chunks, written as
clauses that must all hold. Its grammar, bounds and meaning are those of the [Toolset
§4](../../agent/01-toolset-ssd.md); this section says how it is built (`ig_navigation.scope`). The grammar and the forms
of a reference are the shared library's (`ig_common.scope`), one definition for these requests and for the tools of the
agent ([13 §7.1](13-agent-ssd.md#71-the-tools)). A clause is read as the form whose key it holds; one that holds no such
key is refused, and so is one under `any` or `not` that holds two. [Proposed, PL-205] A clause of `all` that holds the
keys of several forms is read as a clause for each of them (Toolset §4.1).

- **The request.** The schema is two levels deep, as the grammar is: `any` holds clauses of nodes, entities or words,
  `not` one of these or a kind. Every object of it refuses a key it does not know, so a misspelt clause is
  `invalid_request` and not a wider scope.
- **References.** The nodes are read by the statement a node's details use. A merged or split one is followed to its
  current successors, and the answer's `resolved` names both. `not_found` names a reference that leads to no current
  node: an unknown one, a retired chunk, a community outside the served run, a document without a current chunk. Its
  `details.refs` lists every unknown one, or where there is none every one that is not current, so that a caller can
  ask again without them.
- **The statement.** A scope compiles to the common table expression an operation's statement begins with, `scope
  (chunk_id, document_id)`. Each clause lists its chunks, in constant text with bound parameters, and the clauses are
  put together as the sets they are: `INTERSECT` for `all`, a union for `any`, `EXCEPT` for `not`. The expression is
  `MATERIALIZED`, so it is read once and first. A set operation hashes or sorts, so its time follows what the clauses
  hold also on tables without statistics; joined with the corpus's chunks instead, the same lists took over 20 seconds
  on 50,000 chunks not analysed since their load, against 1.3 at most so. The price is that each clause is read whole,
  also beside a narrower one. ponytail: a clause that holds most of a million chunks takes 4 to 13 seconds, past the
  statement timeout; stored lists of a community's chunks and of a word's when a corpus grows so large.
- **Dates.** With a `dated` clause there is one more step before it, `base`: the chunks of the other clauses. The
  documents a range leaves out for want of a date, `undated`, are counted there; a scope that had already dropped them
  could not say how many they were.
- **A document's keys.** `date` counts when it has the form `YYYY-MM-DD` with a month and a day that exist in some year,
  `kind` when it is a string of 1 to 32 characters ([02 §5](02-ingestion-ssd.md#5-data-model-and-persistence)). Both
  are told by a pattern and compared as text by code point. There is no cast, so no value a loader wrote fails a
  statement.
- **Words.** A clause of words is `ingestion_api.lexical_match_v1`
  ([02 §6.4](02-ingestion-ssd.md#64-read-contracts)).
- **The log.** Each operation of `ig_navigation.scoped` writes one line for each request, a refused one included;
  search, which takes a scope too, writes none. The line holds the corpus as the request names it, by its id or an
  alias, the operation, its status and seconds, the kinds of the scope's clauses with how many references or words each
  holds, its size, and whether the answer was cut. No reference, word or name in the corpus is in it.

ponytail: a clause of a `kind` reads each document of the corpus, and a scope without a clause each current chunk; an
index on the two keys, or stored counts, when a corpus makes them slow.

### 7.6 The facet

[Proposed, PL-150] One statement, which begins with the scope, answers with one row: the scope's size, the number of
items and a page of them (`ig_navigation.facet`).

- **A chunk counts once.** `chunks` is the distinct chunks of the scope that belong to the item: a chunk in two topics
  of one community is one of the community's, a chunk linked to an entity by both links one of the entity's. An item's
  own chunks, by which `of_item` divides, are the chunks of a scope that names the item, listed by the scope's own
  fragments (section 7.5), so the two are counted alike and the ratio never passes 1. A community's `size` counts
  something else and is not used. A scope without a clause is every current chunk: there an item's own chunks are those
  it counts, and they are not counted twice.
- **An entity's own chunks are read, not counted** (PL-164): `graph` keeps them for each link, `mention_degree`,
  `name_degree` and, for both, `any_degree` ([04 §5](04-graph-ssd.md#5-data-model-and-persistence)). A batch that
  retires chunks takes them out of every scope when it is sealed and out of the degrees when its structural build
  commits, once its texts are extracted and resolved. Between the two an entity's `of_item` is low by the part of its
  chunks that the batch retired, and the order `own` follows it; it never passes 1.
- **What is left out.** A topic that has grown since the served run is in no community yet, and a facet by community
  passes over its chunks. In a corpus without a served run a facet by community is empty.
- **From the scope outwards.** The scope is made first; an entity's links and what an item is are looked up from it by an
  index, and a topic's community and an entity's type once for each and not for each of its chunks. The memberships in
  topics come from a view that itself joins the topics (`chunk_concepts_v1`); looked up for each chunk, they left the
  planner that join, and it read every topic for every chunk, on analysed tables too. They are therefore read whole
  beside the scope's chunks, and those of the scope kept.
- **Order and pages.** Every order ends in the item's number, so it is total. A cursor is a place in the list, as the
  children's pages have it (section 6.1): each page is counted anew on its own basis, and a reader that sees `basis`
  change begins again. A cursor of the last item's counts would save nothing, since each page counts and orders the
  whole list.
- **The weight of a chunk**, with `by = chunk`, is the sum of its memberships in the topics the scope names, those of a
  named community among them and each topic once, else its best score among the links to the entities the scope names,
  else null. A chunk of the scope in none of the named topics weighs 0; one whose link has no score weighs null and
  comes last.

ponytail: over a corpus of 44,000 chunks with 940,000 links a facet takes two seconds at most, and three with eight at
once; by entity type 4.1 and 4.3 s ([times](../../reports/scope-operations.md)). The memberships read whole cost a third
of a second, for a narrow scope too. The own chunks of a document, a topic or a community are counted at each call, a
page's or, where the order divides by them, every item's; stored ones when a corpus makes that slow.

### 7.7 Entities by name

[Proposed, PL-151] One statement, as a facet's (`ig_navigation.entities`).

- **Two sides.** The name is read as the registry reads a mention ([03 §3.2](03-entity-ssd.md#32-resolution-profiles)):
  its leading article and the marks around it are dropped, so that a name copied from a text meets the entity made of
  it; a form that itself begins as an article does ("a b", of a name "A/B") is met by the name's words with it. Its
  words, in the form that entities, texts and questions share (`ig_common.forms`), are held against the corpus's
  forms: equal, `exact`; every word whole and in any order, `words`; every word the beginning of one of the form's,
  `prefix`. The name itself, as written and as the registry reads it, letter case aside, is held against the entities'
  own names, an `exact` match too: a name longer than six words, shorter than the profile's bound or all digits has no
  form that the contract shows ([03 §3.2](03-entity-ssd.md#32-resolution-profiles)). An entity comes once, by its best
  match. A name without a letter or a digit has no words and meets own names alone.
- **Lemmas.** A Cyrillic word meets another by its lemma, which is taken from the word alone. A case form that the
  dictionary reads as another word, an adjective's as a verb's, does not meet the name; its `prefix` match on a stem
  does.
- **Inside a scope** `chunks` is the count of a facet by entity over `mention` links (section 7.6), by its own
  statement; an entity that no chunk of the scope mentions is left out. Without one it is the `mention_degree`.
- **An entity that the graph has not linked**, new since the last epoch, has the degrees 0 and is a `singleton`. A
  merged one is listed under its own forms with the entity it became in `redirect`.

ponytail: each search reads the corpus's forms and own names whole, about a tenth of a second for 90,000 entities; a
word index on the forms when a registry is too large for that.

### 7.8 Reading

[Proposed, PL-152] The list first, then the texts (`ig_navigation.reading`).

- **The list.** One statement gives each document its chunks to read, in the document's order: those that were asked
  for and, with `around`, those as near to one of them. References come in the order they are given in, a document at
  its first; a scope's documents by the number of their chunks in it, then by reference. With both, a document is read
  inside the scope and a named chunk as it is. The list is whole before the budget cuts it, so two calls that differ
  in `from` alone see one list, and reading on by `next` meets each chunk once. `from` itself need not be in the list:
  the extract begins at the first chunk of the list at or after it. It gives that chunk whole, and so gives again what
  the chunk shares with the last one of the answer before.
- **The budget.** An extract may take an equal part of what is left, over the documents still to come, so what one
  leaves passes on. It holds whole chunks, and where the budget holds them at least those up to the first that was
  asked for, so that a small part gives no neighbours without it. The first document that this no longer fits ends the
  answer: its extracts are the first documents of the list, and `left` counts the rest. The answer's first extract is
  then as much of its list as fits: neighbours alone, or one chunk that is cut when it alone is longer than the budget.
  Such an extract is not `complete`, and `next` is the chunk after it.
- **The text.** Two chunks of one section that overlap are joined by their offsets, the common part once; two that
  follow each other without an overlap get a line break, for the white space the splitter drops; anything between them
  that was not chosen is marked by a line `[…]`. `starts` says where in the text each chunk's part begins, a line
  between two parts being the later one's, so that a reader can tell which chunk says what (PL-173). The code is the shared library's (`ig_common.documents.extract`), which
  a description's sources are joined with ([06 §7.5](06-description-reconciliation-ssd.md#75-generation-step-shared)).
- **The topics.** [Proposed, PL-206] An extract names the three active topics that hold the most of the chunks it
  gives, by the sum of those chunks' weights in each, with their communities, as a search names a passage's (section
  7.3): of what was read and of no chunk beyond it, from one statement for the answer's extracts.

ponytail: a scope of a whole corpus lists every chunk of it to read the first few documents; a cut of the list by
document when a corpus makes that slow.

### 7.9 Topics by subject

[Proposed, PL-154, PL-202] The nodes in which the best passages for a question lie (`ig_navigation.nodes`).

- **The passages are a search's.** The question is embedded as section 7.3 embeds it, as a query, and ranked in
  `hybrid` mode over the service's candidates of each list. Its first 50 passages are the pool. Under a `parent` they
  are the first 50 of the same search in the scope of that community.
- **The count.** An active topic that holds a passage of the pool is listed with `score`, the share of the pool that
  lies in it. A node that holds none is not listed, nor is a dormant topic. Ties go to the node that holds the better
  passage, then by reference. A topic grown since the served run comes with a null `community` and `domain`. A
  passage sealed after the newest epoch lies in no topic yet: it counts in the pool and in no node.
- **Communities** are counted the same way, a passage once in a community however many of its topics hold it.
  `concepts` is the number of a community's topics that hold a passage of the pool. A topic in no community stands in
  no group.
- **Without a vector** (section 8) the active topics are ranked by the share of the question's words, as lemmas
  (`ig_common.forms`), that a topic's title and top terms hold; one that holds none is left out, and `mode_used` is
  `lexical`. A community comes by its best topic's score, with `concepts` its topics among the 50 leading ones.
- **What a node comes with.** [Proposed, PL-206] The card that `GET /map` gives of a node (section 6.1): its title and
  lead where it is described, the state of its description, its leading terms, its entities by type with the leading
  names of each, and its leading documents; one fragment of the statement serves both (`served.CARD`). `passages` are
  the two best passages of the pool that lie in it, each with its document; none where the nodes were ranked by
  words. `parent` is the community next above it, a topic's community or a community's domain, by its title, its
  leading terms and the state of its description: null at the top, and for a topic grown since the served run. The
  card, the parents and the passages' documents are read for the nodes of the page alone, each by its key, after the
  pool is counted: no aggregate over a node's chunks.

[Measured] The depth of the pool and its ranking were chosen without a model
([report](../../reports/scalable-navigation.md), N2.1). Where a subject is a sentence in documents about something
else, on a made-up corpus, the first five communities hold 0.83 of its sentences; by the cosine to the topics'
centres, which this replaces, they held 0.13. On the made-up corpus that was kept apart, read once, they hold 0.50
where the centres held 0.21. On a real corpus of 44,066 chunks they hold 0.61 of a subject's passages where the
centres held 0.69. A call costs a search: there 0.98 s at the median and 1.19 s for 95 in 100, and 2.19 and 3.03 s
with eight at once, where it took 0.10 and 0.15 s at the median; under a `parent`, the widest of the map's top
level, 0.81 and 1.21 s, and 1.25 and 1.70 s with eight at once. Those are read with the scan of migration 0049
(PL-203); before it a call took 1.09 and 1.26 s, and 2.70 and 3.15 s with eight at once.

[Measured] With the card a call takes what it took: for the 79 recorded calls of the agent's tool, asked of this
build and of the one before over one database in the same minutes, 0.51 s at the median against 0.50 s, and 0.95 s
against 0.94 s for 95 in 100 with four at once
([report](../../reports/graph-exploration.md)).

ponytail: the pool comes from the two scans of a search, of the words and of every vector of the corpus, and the count
itself takes 0.01 s; an index of the vectors when a corpus makes the scans slow (issue #542).

---

## 8. Integration requirements

| With | Interaction | Failure scenario and behaviour |
|---|---|---|
| all data services | read contracts | a contract view missing a column the API expects fails the start-up check, not a request |
| `llm-gateway` | the embedding of a question, for search and for the topics by subject (PL-154) | unavailable or slow beyond the request deadline: lexical fallback, reported in the response |
| `description-api` | summary on demand | unavailable: `503 dependency_unavailable` for the summary; the node details endpoint is unaffected |
| `analytics` | a run triggers a layout | covered by section 7.1; [Proposed] a served run that analytics has pruned is answered as no served run (PL-59) |
| `coordinator` | the layout job; `pipeline_api` for status | [Proposed] The web application polls `GET /status` for progress; the coordinator's `events:stream` is not used before Stage 10 (PL-59) |
| web application | HTTP | the application is static files; it holds no secret and no data between sessions |

A start-up check compares the corpus's `embedding` profile with what the gateway's `embedding` route reports
(`GET /v1/routes`); on a mismatch the dense and bridge modes are disabled and the status endpoint reports
`profile_mismatch`, because a query vector from another model would rank silently wrong. [Proposed] In place of the
start-up check, the comparison runs with each `hybrid` or `bridge` search, before its question is embedded, since
corpora are bound after start-up. A search is answered by `lexical` when the route does not match, when the gateway
fails or answers outside its contract (a vector that is not finite or is zero among it), or when it does not answer within
`IG_NAVIGATION_SEARCH_DEADLINE`, which bounds the connect and each read and write of each of the two requests.
[Proposed, PL-203] Where the provider refuses a request for one of its texts, as a filter before a model server
does, the gateway is asked for a text that says nothing and then for the texts by halves, each request under the
same deadline: of several questions the refused one alone is answered by `lexical`. The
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
| Runtime | CPU container, stateless | CPU container | static files (`web/`) served by the reverse proxy |
| Replicas | two or more where availability is required | one | — |
| Configuration | `IG_NAVIGATION_MAX_NODES`, `IG_NAVIGATION_MAX_EDGES`, `IG_NAVIGATION_MAX_CHARS`, `IG_NAVIGATION_SEARCH_CANDIDATES`, `IG_NAVIGATION_SEARCH_DEADLINE`, `IG_NAVIGATION_STATEMENT_TIMEOUT`, `IG_LLM_GATEWAY_URL`; from Stage 8 `IG_DESCRIPTION_API_URL` (PL-63) | `IG_NAVIGATION_LAYOUT_MEMORY_LIMIT`. [Proposed] Not in this version: the worker shares the API's container, whose limit is the service's; `IG_NAVIGATION_POLL_SECONDS`, 1 second by default (PL-79) | none: the page calls the API on its own origin (PL-61) |
| Secrets | database credential of a read-only role (`SELECT` on the `navigation` schema and on `*_api`), service token. [Proposed] The role is `navigation_reader` (migration 0031; PL-59, PL-78), at `IG_DATABASE_URL`: `SELECT` on the contracts navigation reads, on its own schema and on the migration ledger, the lexical functions (`EXECUTE` on `lexical_search_v1` and `lexical_match_v1`; `dense_search_v1` runs with its caller's rights, over the contracts it reads), and default privileges for later contract objects and navigation tables, per migration role | database credential (role `navigation`, the writer of its schema); [Proposed] at `IG_NAVIGATION_LAYOUT_DATABASE_URL` (PL-78) | none; the reader's token is typed into the page (below) |
| External dependencies | PostgreSQL; `llm-gateway`; `description-api` | PostgreSQL | `navigation-api` |
| Health | `/ready` when the database is reachable and the contract check passed. [Proposed] The check covers only the views that the release reads (PL-34) | `/ready` when the database is reachable | — |

[Proposed] Release v0's defaults: `IG_NAVIGATION_MAX_NODES` 200, `IG_NAVIGATION_MAX_EDGES` 1,000,
`IG_NAVIGATION_STATEMENT_TIMEOUT` 5 seconds (PL-44), `IG_NAVIGATION_SEARCH_CANDIDATES` 200,
`IG_NAVIGATION_SEARCH_DEADLINE` 2 seconds (PL-45). `IG_NAVIGATION_MAX_CHARS`, the most a reading returns, is 36,000
(PL-152), what the largest profile of the agent asks for in one ([13 §7.1](13-agent-ssd.md#71-the-tools)).

A read replica of the database can serve `navigation-api` when read load requires it; nothing in the design depends
on it.

One container. [Proposed] In this version `navigation-api` and `navigation-layout` run in one container, as
[11 §2.1](../infrastructure/11-deployment-operations-ssd.md#21-reference-packaging) has it: the API under
`navigation_reader`, the layout worker as a thread under `navigation`, each with its own database address. The grants, not
the code, keep the API read-only (PL-59). At its start the process registers its profile set (`profiles.json`: the
`packed` layout profile) as `navigation`, and ends if the database is out of reach, as the other processes do, so
that its restart policy starts it again (PL-78).

Web application. [Proposed] Static files in `web/`: a page, a stylesheet and ES modules, drawn on Canvas 2D, with no
build step and no dependency (N-2 for this version; PL-61). [Proposed, PL-83] The page asked for the corpus with the
token, since listing corpora was the operator's, until M-run let a reader list them (PL-98) and the page opened on
the corpora (PL-101, below). A community drawn at least 120 pixels across shows its children. [Proposed] A top-level
community with fewer than ten memberships (`SMALL` in `map.mjs`) is drawn as a faint ring without a label, until it is
drawn wide enough to show its children, unless the whole top level is that small, and still opens its panel when
clicked: on the uncalibrated profile most of the top level is such communities (73 of 83 on the
150-article corpus). Every
map answer holds the circles that meet the window it was asked for, so it is asked again for a window it does not
contain, and a cut one for any other window; the page drops its map, with every answer still on its way, when the
status names another served run, layout profile or map state, or an answer names another run than the map holds
(PL-84). An entity's panel lists at most 20 chunks that mention
it and the concepts those chunks activate, and says when a list was cut. [Proposed, PL-137] A node's panel shows its
entities as a table by type, from the passport's entity profile: a type's distinct entities, its mentions per chunk of
the node and its leading names, each opening the entity; a community's two figures are marked `≥` where the profile is
`capped`. Under a passport without a profile it lists the leading entities. Its pure functions
are tested by `node --test` in the gate's `contracts` stage (`tests/web`), the reading of a summary's event stream
on streams cut anywhere, a broken one included. A node's panel asks for the summary of an active concept or community
as a stream when it opens (06 §6.1): the body text shows as it comes, marked as being written, and the closing
`summary` replaces it; an `error`, or a stream that breaks or ends without `done`, drops that text, shows again the
summary the stream opened with, if any, and says why no new one came. While the node's parts are written first the
panel says how many of the texts are done ([Proposed, PL-142]). A held summary shows with its state (`stale`
among them), and once a stream has ended the panel offers to write the summary again (`refresh`). [Proposed, PL-141] In
a description each mark `[n]` is a button titled by the source it names: a document opens at its heaviest chunk in the
node, which the source names (`chunk_id`), and a part opens its own panel. Beside the state the panel says how many of
the node's documents or parts it was written from and what share of the node they hold, the sum of the sources' shares,
unless that is 0; for an `upgradable` text the button says that it is written again from the parts' descriptions. A mark
that names no source or a document stored without its chunk, and a text without `sources`, are shown as they are. A
document opens at the chunk the text was written from, also once a later version of the document has retired it, and the
panel then says `retired`. Opening another panel aborts the stream; the generation it started goes on and is stored
(PL-91). The reverse proxy answers a request for an existing file of `web/`, and the root as
its `index.html`, without a token, before its refusal of an anonymous request: the files hold no secret. Every other
path behaves as before: `/v1/` and the diagnostics refuse an anonymous request, and an unknown path is the proxy's
`not_found`. Only a `GET` or `HEAD` takes that route, and its answers carry the security headers of 11 §6 (PL-82). The
page asks once for a token and keeps it for the browser session only; the tokens are the proxy's development identities
until O-5. The page and the API share one origin, so no CORS is configured. Every string that comes from a corpus or a
model is set as text, never as markup, under a content security policy that allows no inline script
([11 §6](../infrastructure/11-deployment-operations-ssd.md#6-security)). The page draws the served window of circles and
labels, zooms into a circle by asking for its children, and has panels for a node (passport, summary), a chunk and an
entity's other chunks and concepts, and a search box (N-3 for this version). It follows a successor a bounded number of
times, and moves its window to the `position` of a node reached in another branch; a node without one opens its panel
and leaves the map where it is. It shows progress by polling `GET /status`; the coordinator's `events:stream` arrives
with Stage 10.

[Proposed, PL-108] **A node's place and sources (L4).** A topic's or a community's panel names its level beside its
reference (a domain is a level-2 community, a community a level-1 one, a topic a concept) and lists its parents above
its name, each with its level, asked for at most twice, each a step up. A community lists its first ten children with
their names from `GET /map` with `parent`, as the map draws them, and how many more there are; a topic's children are
chunks and are not listed. The panel lists the node's documents with `limit=10`, reordered by the node's share of each document,
highest first: each with that share as a bar out of the whole document, its share of the node, and its chunks, under a
line that says what the two shares are, and how many documents are left (`total` less those listed). Its representative chunks, three at most, show
their text. A document or a chunk opens the document's view: the text of the chunk's section from `getChunk` with
`context = section`, the chunk marked and scrolled to, cut at its offsets counted as code points (`sources.mjs`, two
text nodes and a `mark` holding the chunk, nothing parsed as markup); a chunk's panel opens it too. From a topic to its
marked chunk is two clicks; from a domain, four. The parts of a panel are asked for at once, and one that fails is left
out. Every panel opened from another, a node's, an entity's, a chunk's, a document's or search results, has a step back,
through the last twenty; a new map or the list starts afresh.

[Proposed, PL-101] **The start view and the design (M-run).** Sign-in asks for the token only. The page then opens on
the corpora, which a reader may list ([09 §3.2](../infrastructure/09-orchestration-messaging-ssd.md#32-operations-api-http-behind-the-proxy-role-operator-unless-marked-admin)):
a table of each corpus's title, newest sealed batch and epoch, and the map's state, which opens a corpus on a click;
`#<corpus>` still opens one directly, and an unknown one, or a name that is no corpus's id, leads back to the list.
[Proposed, PL-191] Above the table, whether or not there is a corpus, stand the deployment's demonstrations as cards
(`GET /v1/demonstrations`, [02 §7.7](02-ingestion-ssd.md#77-a-load-ingestionload_articles)): the title, what it shows,
how many documents it loads, and `live` where they come from the network. One that cannot be loaded says why and has no
button. `Load` opens the dialog of a new corpus (below) with its fields filled in, each of which the user may change:
the card's id, or the first of it with `-2`, `-3`, … that no corpus has, its title and its entity types. It needs the
administrator's token and creates a corpus that did not exist; the card's own profiles, where it has any, are registered
and bound over the deployment's defaults of their kinds, and its load is started by its name. A creation whose answer
was lost, or a load refused after it, is sent again from the dialog into the same corpus; nothing else starts a load, so
a restart never repeats one. While a load runs, its corpus's row shows its progress from the submissions' listing and
the status, polled as the status is, its failed documents in red and those it skipped in grey when there are any; a load
whose job died shows a retry. The page holds a token, not a role: a token of a lesser role gets the service's refusal,
which the page shows in the dialog, or in the status line when the dialog was closed meanwhile.
**A corpus from the page (L2).** Above the table, `New corpus` opens a dialog that creates a corpus with the
deployment's default profiles (the administrator; an id the list holds already opens that corpus rather than renaming
it). [Proposed, PL-134] The dialog takes the corpus's own entity types as an optional JSON file
([03 §3.1](03-entity-ssd.md#31-extractor-profile)); the page checks it first, to say what is wrong with it, and the
coordinator decides; with a file, an id that exists is refused. Its example, shown in place, is that of the first
demonstration that has entity types; without one there is none. The table shows each corpus's id, its documents and their size (the totals of the ingestion API's document list), and its
title opens its map, `Documents` beside it its documents. The top bar holds the way back to the list; under it, a
corpus's view names its title and id, with the map and the documents as two tabs, `#<corpus>` and
`#<corpus>/documents`, and the status; a row below lists, as labels, the entity types its extractor looks for
(`GET /status/entity-types`), and says so when the corpus binds no agent, with what gives a new one its own. The
documents are the newest 500 the ingestion API lists, each with its state and its current version's size, polled as
the status is (PL-119). A choice of text files there, or of a folder, whose `.txt`, `.md` and `.markdown` files are
taken at any depth and the rest counted as skipped (PL-134), opens one submission declaring their number, then registers
each file under it ([02](02-ingestion-ssd.md), `POST .../documents`), with its name, or its path from the folder with
the folder's name, as the `external_id`, so a changed file added again is the document's next version, and each answer,
or the refusal, beside its file. Each
request carries an idempotency key of the choice and the file's place in it; a choice with a refusal keeps its keys
until another is chosen, so sending it again repeats the same requests, and the same content is never registered
twice in any case (ING-1). While the submission's counts name documents `registered` or `processing`, the page asks
again every three seconds, until twenty minutes pass without fewer of them (PL-134); then it seals until nothing is
pending (`204`). The worker seals a full batch on its own, and both take the corpus's seal lock. Registering needs the curator, sealing the
operator; a lesser token's refusal is shown in the choice's state. Beside the documents, the epoch strip lists the
corpus's newest 50 epochs (`GET /status/epochs`), each with the batch it added, or its cause, its time and its run,
the run the map shows marked (as pruned when analytics pruned it). Its head, and the map's status line, say which epoch the map is on, of the newest ("map
at epoch N of M", or "map pruned" when analytics pruned the served run, whose map draws nothing), and how many
sealed batches no epoch holds yet; both are polled with the status, and a failed read of the epochs, or of the status
beside the documents, keeps the last strip without stopping the map's or the documents' poll.
The page takes the design of the owner's visual reference (its tokens, type scale, components and layout, as the
plan lists them) and none of its identity: no icon, mark or name of the reference or its makers, and not its own
typefaces. The typefaces are IBM Plex Sans and IBM Plex Mono, files of the page with their
open licence, so the content security policy allows fonts from the page's own origin
([11 §6](../infrastructure/11-deployment-operations-ssd.md#6-security)). The map's drawing takes its colours from the
page's custom properties, read once, and the canvas is drawn again once the page's fonts have loaded: a concept is
a dark disc, a community a tint of the pane that deepens with each level, outlines are hairlines, the
accent marks the selected circle, and only a selected topic's bridges are drawn, faint in the accent, with the topics
they reach outlined as faintly, and labels are in the page's sans-serif face. The reference has no graph screen,
so the drawing takes these from its tokens. It marks no search hit, since a search answers with chunks and a chunk
has no circle of its own, so the results are listed in the details' pane; and it marks no state of a node, whose
summary's state its panel shows. Only what the page has is
drawn: no screen, tab or dialog is built because the reference shows one. Every colour is a custom property of the
style sheet, and its node tests hold every text colour to a contrast of 4.5 on every surface, the inverse text held on
its own fills (the reference's third text step is nudged up to pass on the raised surface), every property read to
its definition, and the markup and the modules to no image, icon element or inline style but the details' width, a
custom property the sheet defines. The top bar holds the
product's name, the open corpus as the way back to the list, the status line and sign-out; the map's pane holds search, its mode as a segmented control, and the canvas; the details
are the right pane, 340 pixels wide at first, its left edge a grip dragged, or moved by the arrows, to make it wider or narrower.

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
6. [Proposed, PL-149] A scope's chunks, documents and `undated` equal a count made from the contract views without the
   service, for every clause and for random scopes of one to four clauses (`tools/compose/scopes.py`).
7. [Proposed, PL-150] For the same scopes, a facet by every dimension equals that count in its items, `chunks`, `share`
   and `of_item`, no `of_item` passes 1, and a list read page by page neither repeats nor leaves out an item.
8. [Proposed, PL-151] Every form that the contract shows finds its entity as `exact`, and every mentioned entity is
   found by its own name, but for a name longer than the 200 characters that a request may hold; inside a scope,
   `chunks` equals the count of criterion 6's scope.
9. [Proposed, PL-152] No reading is longer than its `max_chars`; read on by `next`, a document gives each current chunk
   once, in order, and no extract repeats an overlap of its chunks.
10. [Proposed, PL-153] A scoped search in `lexical` mode returns the scope's chunks in the order of their scores in the
    corpus; in the other modes its seeds are the scope's, and with `reach: scope` no result lies outside it. Without a
    scope the answers are those of the release before, but for each result's `document`.
11. [Proposed, PL-202] The nodes come by the number of the question's best passages that they hold, the first of a
    `hybrid` search for it, a passage once in a community; no dormant topic is found, and with a `parent` the passages
    are its own and no node is outside it.
12. [Proposed, PL-203] Each of several questions asked in one request is answered as a request of its own answers it,
    in every mode, with a scope and without, and with `explain`; a question that cannot be embedded is answered by
    words while the others are answered as asked; the gateway gets one request for all the vectors, or one for each
    `max_batch` of them.

Criteria 6 to 10 are tests on the fixture's corpus, and were read on a corpus of 44,066 chunks on 2026-12-25 by
`tools/compose/scope_gate.py`: every answer holds them, but a facet by entity was now and then cancelled at the timeout
of section 6.1. With the stored degrees of PL-164 none was in the readings after it
([report](../../reports/scope-operations.md)).

---

## 11. Implementation considerations

| Topic | Note |
|---|---|
| Reusable as is | `residual_queries`, `pinned_ranking`, `unit` (lac: `v4_entity_bridges/query.py`); `word_grams` and `words` for the asked names (lac: `v4_entity_bridges/mentions.py`); the Cypher queries in lac `docs/cypher/queries/` (`bridge_expansion_v4.cypher`, `rag_subgraph_v4.cypher`) as the specification of the SQL statements that replace them |
| Replaced | the static sphere; the array form of `EntityGraph.bridges` by a SQL join over `chunk_entities_v1` |
| Rendering | [Intended] a WebGL graph renderer in the browser (the proposal names two candidates). The choice is a front-end decision and does not affect the API. [Proposed] This version draws on Canvas 2D in plain static files, with no build step and no dependency (N-2; PL-61). A map response is capped and only one module draws, so a WebGL renderer can replace it when a served window holds more circles than a canvas draws smoothly. |
| Graph extension | [Intended, with the proposal's own caveats] an in-database graph engine for the backbone. Not used: the validated traversals are one and two hops, which indexed joins serve, and the extension keeps a private copy of the compiled graph per connection. A pilot in Stage 9 measures relational expansion; only a miss reopens the question ([ADR 0010](../adr/0010-graph-navigation-and-visualisation.md)). |
| Risk | the candidate approximation in search (section 7.3) |
| Risk | layout quality and stability are visual properties with no automatic test; the acceptance is a review on real data. [Proposed] How far the islands move between runs is measured (`moved` in `tools/compose/lifelong.py`; section 5; PL-194) |
| Risk | a composed map response for a level with thousands of nodes; `bbox` and `limit` bound it, and the layout's nesting keeps the top level small |

---

## 12. Open questions and decisions

| # | Topic | Status |
|---|---|---|
| N-1 | A read-only backend and a separate web application; relational traversal first. | Accepted (2026-12-04): [ADR 0010](../adr/0010-graph-navigation-and-visualisation.md) |
| N-2 | Layout algorithm and renderer. | Decided for this version (owner, 2026-12-07; PL-61): nested circle packing computed on the server (section 5), drawn on Canvas 2D. On real data at the Stage 9 gate the owner found the map readable enough for now (2026-12-09, [report](../../reports/stage9-mind-map.md)); a force-directed layout and a WebGL renderer stay the later alternatives |
| N-3 | Is the search endpoint a product feature of the map (a search box) or an API for other systems as well? It decides rate limits and whether results need access filtering per document (C-1 in [10 §12](../infrastructure/10-contracts-and-data-models.md#12-open-questions); corpus-level access only in this version, decided 2026-12-06). | Decided for this version (PL-61): a search box of the map. An API for other systems, with its rate limits and per-document filtering, stays open for the product owner |
| N-4 | Path finding between two nodes. | Not in the first version; bounded bidirectional search can be added on the same contracts |
| N-5 | Question answering: synthesis, a query router, a corpus-wide (community-based) path. | Synthesis decided 2026-12-25: the agent's, a service of its own ([ADR 0012](../adr/0012-question-answering-agent.md)), whose sweep over domains is the corpus-wide path; a query router is not planned |
| N-6 | The embedding model at query time must be the corpus's; a hosted model that is later withdrawn forces a `rebuild_corpus`. | Risk, recorded; it is a reason to prefer a self-hosted embedding model |
| N-7 | The reach-then-rank walk (`DualGraph.reach`) as a retrieval mode. | Not offered: the prototype's evaluation rejected it as a ranking (lac: `docs/v4-entity-bridges/query.md`); the graph it walks is still served for exploration |
