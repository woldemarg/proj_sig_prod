# Stage 9 gate: the Mind Map (WP9.8)

> M-run removed `demo.py --live` and `tools/live/`, whose titles are now behind the reference titles in
> `web/demo/titles.txt` (PL-103); the history at M-demo's merge (`f95cd48`) keeps them.

Question ([12 Stage 9](../ssd/12-implementation-roadmap.md)): does a corpus, once uploaded, give a map that a browser
opens and walks, from the top level down to a concept, a chunk and across by an entity to another branch, with search
beside it? Does every answer stay within its bounds, every published reference resolve, and the map answer with the
LLM gateway down?

## Verdict

**Stage 9 passes its gate.**
- Criteria 3, 4 and 5 of [07 §10](../ssd/services/07-navigation-ssd.md#10-testing-and-acceptance-criteria) and its
  end-to-end row have tests, and `tools/compose/demo.py` checks them on the stack. Criterion 2 of
  [11 §10](../ssd/infrastructure/11-deployment-operations-ssd.md#10-testing-and-acceptance-criteria) holds on the
  recorded reference corpus: from the import through the ingestion boundary to a served map.
- On a fresh Compose project, the LLM gateway's container stopped: the reference corpus's run on the eighth epoch is
  served as a layout of 418 circles. The walk of the end-to-end row passes through the API as a reader, and every
  answer is within the bounds of 200 nodes and 1,000 edges. A second run on the same stack imports nothing and finds
  the same. The same walk passes in a browser.
- The live upload of the reference articles reached a served map in two parts, one run each. Both communities the
  second run split resolve through the API to their successors. So did the larger list the owner approved, 120 of its
  150 articles: its second run's six merges and two splits retired 28 communities, and all 28 resolve to their
  successors. Both runs are reported and gate nothing.

The owner's answers at this gate (2026-12-09):
- **The map reads well enough for now** (07's N-2), judged from the screenshots of both walks and the stacks, which
  were handed over outside the repository, since they show the corpus's text.
- **The two-hop expansion time is acceptable**, against the proposal's 10 ms ([below](#measurements)). It is reported
  here and claimed with Stage 5 (PL-65).
- Stage 7's passports read well enough for now; the rule that leaves a markup command out of a passport's words
  stays; the 110 titles of `tools/live/titles.txt` are approved, and their upload is [below](#the-larger-list).

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 07 §10.3 no answer exceeds `max_nodes` or `max_edges` | `tests/test_navigation_reads.py::test_a_subgraph_reaches_the_nodes_within_its_hops_and_stays_within_its_bounds`; `tests/test_navigation_communities.py::test_a_node_s_children_come_heaviest_first_by_pages_within_the_bound`; `tests/test_navigation_map.py::test_a_window_gives_the_circles_that_meet_it_largest_first_within_the_limit`; `demo.py`: every answer of the walk, on both corpora |
| 07 §10.4 merged-concept and split-community references resolve to their successors | `tests/test_navigation_reads.py::test_a_node_answers_with_its_details_its_status_and_its_successors` (planted concept redirects); `tests/test_navigation_communities.py::test_a_community_outside_the_served_run_answers_once_with_its_status_and_its_successors` (a planted split); the application follows a merge a bounded number of times (`tests/web/panels.test.mjs`); the live uploads' merges and splits through the API |
| 07 §10.5 with the gateway stopped, the map, a node, a chunk and lexical search answer | `demo.py` walks with the gateway's container stopped; on the live stack, the gateway stopped and started again |
| Failure row: gateway down → lexical fallback | `tests/test_navigation_search.py::test_search_falls_back_to_lexical_when_the_query_cannot_be_embedded_as_the_vectors_were`; the live stack: `hybrid`, then `lexical` with the gateway stopped, then `hybrid` again |
| Failure row: a hub → a truncated answer within the bound | `tests/test_navigation_reads.py` (the fixture's hub, cut at its fan-out); `demo.py`: two hops from the largest concept, cut at 200 nodes and 1,000 edges |
| Failure row: `description-api` down → details without a new summary | Stage 8, which brings the description API |
| Integration rows: every statement's plan, the run-and-layout switch, the validators | `tests/test_navigation_reads.py`, `tests/test_navigation_communities.py`, `tests/test_navigation_map.py` (plans and validators); `tests/test_navigation_layout.py` (the switch) |
| Contract rows | `tests/test_openapi.py`; `tests/test_edge.py` and `tools/compose/edge.py` (the files route) |
| End-to-end row: open the map, zoom to a concept, open a chunk, follow an entity to another branch, run a search | `demo.py` through the API on both corpora; in a browser on both stacks (below) |
| 11 §10.2 the reference corpus from upload to a served map | `demo.py` on the recorded corpus; the live upload of the same articles through the loader |

## The reference corpus through the stack

`tools/compose/demo.py` on a fresh Compose project, with `IG_REFERENCE_JOURNAL`: corpus `demo` bound to every kind but
`summary`, the gateway's container stopped before the import. Its first two parts are the Stage 6 and Stage 7 gates,
with their numbers ([Stage 7](stage7-passports.md#after-the-owners-decisions)): 387 concepts, 18 level-1 and 13
level-2 communities, the structural markers equal to the prototype's, a passport for each node. Its third part waits
until the corpus's status serves the run's map, then walks through the API as a reader:

1. the map's top level, then the largest circle's children twice, down to a concept;
2. the concept's details, its passport's representative chunks, an entity of one of them, the chunks that mention
   the entity, and a concept those chunks activate in another level-1 community;
3. a `lexical` and a `hybrid` search for the concept's first term: 10 results each. The corpus binds the parity
   embedding profile, which centres its vectors, so a question cannot be embedded as they were, and `hybrid`
   answers lexically, as the status says;
4. two hops from the concept: 200 nodes and 1,000 edges, cut.

All 12 answers were within the bounds. A second run on the same stack, after its images were built again, imported
nothing and found the same.

## The walk in a browser

A headless browser drove the application, served by the proxy, on both stacks. The script lives outside the
repository, and so do its screenshots, which show the corpus's text. Each walk signs in, zooms with the wheel, clicks
down to a concept, opens one of its chunks and an entity of that chunk, opens a concept of the entity in another
branch, runs a search and opens a result's chunk. The page logged no error on either stack. On the recorded corpus,
a click on an isolated concept, which lies alone in its level-1 community, alone in its level-2 one, opens the
concept (below, R-02).

## The live upload

`demo.py --live fixtures/reference/titles.txt` in a Compose project of its own: the 40 articles fetched from their
source in two halves of 20, embedded by the host's Qwen3 server and extracted on the host's GPU, one model at a time.
Each half is one run (decisions 26 and 30).

| | Part 1 | Part 2 |
|---|---:|---:|
| sealed batches | 1–4 | 5–9 |
| texts extracted, failed | 1,423, 0 | 1,414, 0 |
| concepts, related pairs | 270, 355 | 339, 368 |
| anchors, co-mention edges | 1,363, 539 | 2,399, 1,184 |
| communities, level 1 and 2 | 48, 44 | 65, 57 |
| lineage, both levels | 92 births | 72 continuations, 3 expansions, 2 splits, 15 deaths, 41 births |

The served run switched to the second part's. Each community the second run split answers `split` with the
communities it split into. The walk passed on the live map: 20 answers, the two successors' among them, all within
the bounds, and `hybrid` search was hybrid, since the Qwen3 profile does not centre. With the gateway stopped, the
same search answered lexically and the map and status still answered; once the gateway was started again, it was
hybrid again.

On the live corpus level 2 is barely coarser than level 1 (57 against 65 communities), more so than on the recorded
one (13 against 18). The live supergraph has its own components, and a community is connected. The owner found the
map readable enough for now; the profile's calibration is Stage 5's.

### The larger list

`demo.py --live fixtures/reference/titles.txt tools/live/titles.txt` in another Compose project of its own: the 150
titles in two halves of 75. The source answered `429 Too Many Requests` to 30 of them after the loader's three tries,
15 in each half and seven of the reference's among them, so the loader skipped them and the corpus holds 120 articles.

| | Part 1 | Part 2 |
|---|---:|---:|
| articles, sealed batches | 60, 1–11 | 60, 12–22 |
| texts extracted, failed | 3,711, 0 | 3,861, 0 |
| concepts, related pairs | 428, 417 | 520, 494 |
| anchors, co-mention edges | 2,927, 1,648 | 5,754, 3,308 |
| communities, level 1 and 2 | 80, 73 | 94, 89 |
| lineage, both levels | 153 births | 116 continuations, 3 contractions, 6 merges, 2 splits, 6 deaths, 54 births |

Each half was again one run, and the served run switched to the second part's. All 28 communities the second run
merged or split resolve through the API to their successors; the walk passed with 45 answers, the successors' among
them, all within the bounds, and `hybrid` search was hybrid. Level 2 is again barely coarser than level 1.

## Measurements

From the host through the proxy as a reader, on the recorded corpus, with the second run's numbers. `GET /map`, 20
requests each:

| `GET /map` | Median | 95th percentile |
|---|---:|---:|
| the top level (13 circles) | 43 ms | 54 ms |
| a level-2 community's children | 38 ms | 56 ms |
| a level-1 community's concepts | 50 ms | 74 ms |

The layout of 418 circles took 0.07 s to build.

The expansion pilot ([11 §8](../ssd/infrastructure/11-deployment-operations-ssd.md#8-capacity-and-benchmarks), PL-65)
ran the API's walk, `expand.WALK`, from 100 random active concepts in SQL, inside the navigation container. That walk
follows every relation with a fan-out of 200 per node and bounded rows. Each concept was walked twice. The corpus is
small enough to stay in memory after the import and the walk before, so neither pass reads a cold cache, and the two
agree:

| Expansion | Median | 95th percentile |
|---|---:|---:|
| 1 hop, first | 4.7 ms | 8.3 ms |
| 2 hops, first | 15.0 ms | 48.8 ms |
| 1 hop, repeated | 4.4 ms | 6.2 ms |
| 2 hops, repeated | 14.5 ms | 47.7 ms |

The proposal's Phase 3 gate for expansion is a 95th percentile under 10 ms. One hop is under it, two hops are not.
The prototype's two-hop expansion took 9 ms at the median through its graph database, against 0.3 ms in process
([ADR 0010](../ssd/adr/0010-graph-navigation-and-visualisation.md)); that one followed fewer relations than the API's
walk does. ADR 0010 is to be reconsidered when relational expansion misses the latency the Stage 9 pilot measures as
acceptable. The owner accepts the two-hop time for this version (2026-12-09), so ADR 0010 stands; the claim
belongs to Stage 5 on the scale corpus.

## The stage review

An independent review of Stage 9's code (WP9.1 to WP9.7) found no must-fix and two should-fixes, both in the
application and both fixed:
- **R-01:** the page never compared the run an answer names with the run its map holds. After a switch of the served
  run, until its next status poll, it could draw the new run's circles inside the old run's, against 07 §4. An answer
  of another run now drops the map, which starts again from that answer (`mixed`).
- **R-02:** a sole child is packed onto its parent's circle, and a tie went to the parent, so an isolated concept
  could not be opened from the map. A tie now goes to the circle drawn later, the child, and a parent whose sole child
  lies on its circle leaves its label to the child.

An over-engineering audit listed eight cuts; six were applied, among them one gauge function for the three services'
`/metrics`. Two were declined. The host extraction keeps its own loop, which differs from `fresh.py`'s: that one keeps
a failure as an empty row for its comparison, while the import is to refuse one. And the tools keep
`PYTHONDONTWRITEBYTECODE` on the host interpreter's processes, which run in an environment that must not be written.

## What is left to later stages

- The summaries on the map, the description API's failure row, and the summary panel's stream: Stage 8.
- A fetch that waits as long as the source's `Retry-After` asks, so that a larger list arrives whole: the
  loader's pause doubles from 1.5 s over three tries, which the source outlasted for 30 of 150 titles.
- The expansion and map timings on the scale corpus, and the profile's calibration: Stage 5.
