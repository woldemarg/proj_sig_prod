# Stage 6 library check and health reference (WP6.1)

> M-run removed `tools/analytics/library_check.py`, `tools/parity/health.py` and `tools/parity/test_health.py` (PL-103); the history at M-demo's merge (`f95cd48`) keeps them.

Questions (plan WP6.1; [ADR 0006](../ssd/adr/0006-community-detection-on-analytical-projection.md);
[05 §12](../ssd/services/05-analytics-ssd.md#12-open-questions-and-decisions), A-3): which community-detection
library may analytics use? It must give connected communities, take a resolution parameter, start from a given
partition and repeat its result under a fixed seed, all four together. And what are the prototype's structural
health markers on the reference corpus, which Stage 6's health report must reproduce
([05 §10](../ssd/services/05-analytics-ssd.md#10-testing-and-acceptance-criteria), criterion 5)?

## Answer

- **One candidate passes every check: `leidenalg` 0.12.0**, which runs on `igraph` 1.0.0. Its licence is
  GPL-3.0-or-later, and `igraph`'s is the GPL. **Only a copyleft library passes, so the choice goes to the owner
  before WP6.5 merges** (plan WP6.1). WP6.2 to WP6.4 and WP6.6 do not import the library and go on meanwhile.
- **`graspologic-native` 1.3.1 (MIT) is out.** It scores a graph with self-loops differently from the graph they
  stand for: the level-1 partition scored differently with its communities aggregated than on the original graph,
  on ten of ten graphs. A probe gave the aggregated graph a modularity near 0, for loop weights from 0 to 10, against
  0.87 on the original. So a second detection on the aggregated graph (plan decision 7) optimises another problem.
  On ten planted graphs whose level-1 communities must merge, its level 2 put the whole graph in one community every
  time.
- **`igraph`'s own Leiden 1.0.0 is out, on the warm start.** It needs the node weights passed explicitly. Without
  them its modularity objective leaves a self-loop's weight out of a node's strength, and level 2 merged
  everything. With them it scores the aggregation correctly and recovers the planted groups on ten of ten graphs.
  But started from its own result on one of the ten, it moved away from it: from 4 to 5 level-1 communities, at a
  higher modularity.
- **The health reference is captured.** The prototype's own code on the whole reference corpus gives 522 bridging
  anchors and 1,198 co-mention edges, the Stage 3 gate's counts, and a clustering of **0.493** (05 §10's 0.49).
  `fixtures/reference/health.json` holds the eight markers of
  [05 §7.4](../ssd/services/05-analytics-ssd.md#74-health-reports)'s structural layer, with their units, definitions
  and tolerances.

## The library check

`tools/analytics/library_check.py` runs each candidate's Leiden on modularity behind one function,
`detect(graph, resolution, seed, start)`. This is the shape the service gives its library
([05 §4](../ssd/services/05-analytics-ssd.md#4-non-functional-requirements)). The candidates run in an environment
of their own, outside the lock:

```text
uv run --no-project --with numpy --with scipy --with graspologic-native==1.3.1 --with igraph==1.0.0 \
    --with leidenalg==0.12.0 python tools/analytics/library_check.py
```

The graphs are planted partitions with edge weights uniform in [0.5, 1.5].

- **One level:** eight blocks of 30 nodes, with an edge probability of 0.3 inside a block and 0.005 between blocks.
- **Two levels:** sixteen blocks of 12 nodes in four groups, with an edge probability of 0.6 inside a block, 0.06
  between blocks of one group, and 0.002 between groups. Ten such graphs are drawn, with generator seeds 2 to 11.

The graphs hold no isolated node, since the service gives each isolated concept a community of its own. Detection seed
42; resolutions 0.25, 1 and 4.

| Check | How | `graspologic-native` | `igraph` | `leidenalg` |
|---|---|---|---|---|
| connected | every community of every result induces a connected subgraph: both graphs, three resolutions, started from nothing and from a partition whose communities are all disconnected | yes | yes | yes |
| resolution | communities at 0.25, 1 and 4 on a two-level graph, strictly increasing | 4, 6, 16 | 4, 6, 16 | 4, 5, 16 |
| seed | two calls with one seed give one membership, on both graphs | yes | yes | yes |
| one level recovered | the eight planted blocks at resolution 1 | yes | yes | yes |
| aggregation | at resolution 0.25, the level-1 partition scores the same with its communities aggregated (the weight inside each on its self-loop) as on the original graph, on the ten two-level graphs | 0 of 10 | 10 of 10 | 10 of 10 |
| warm start | started from its own result on the same graph it returns that result, at level 1 and at level 2, on the ten two-level graphs | 10 of 10 | 9 of 10 | 10 of 10 |
| two levels recovered | level 2 at 0.25 on the aggregated level-1 graph, read back on the nodes, equals the four planted groups | 0 of 10 | 10 of 10 | 10 of 10 |
| licence | package metadata | MIT | GPL | GPL-3.0-or-later |

A candidate that fails a check is out. Two checks go beyond the four properties A-3 names: aggregation and two
levels recovered. Analytics' level 2 is a detection on the aggregated graph, so a library must also optimise
modularity correctly on a graph with self-loops.

How each adapter runs matters, and the script fixes it:

- `igraph` and `leidenalg` run until a cycle no longer improves the partition.
- `graspologic-native` has no such mode. It runs a fixed number of full Leiden cycles, here 50. Its warm start held
  on 8 of the ten graphs at 2 cycles, 9 at 10 and all ten at 50.
- `igraph` gets the node strengths with self-loops counted.

**Pin.** `leidenalg==0.12.0` brings `igraph==1.0.0` and `texttable==1.7.5` (MIT). All three resolve as wheels only,
for Python 3.12, on `x86_64-manylinux_2_28` and on Windows `x86_64`. The service's `pyproject.toml` gains them in
WP6.5, where the library is first imported.

**How WP6.5 calls it:**

```text
leidenalg.find_partition(graph, leidenalg.RBConfigurationVertexPartition, weights="weight",
                         resolution_parameter=r, initial_membership=start, n_iterations=-1, seed=s)
```

The graph is an `igraph.Graph` built from the sorted edge list. Level 2 runs on the aggregated level-1 graph, with
the weight inside a community counted once on its self-loop.

## The health reference

`tools/parity/health.py` runs in the prototype's interpreter, as M2's captures did. It builds the structural layer of
the whole reference corpus with the prototype's own code and calls the prototype's `entity_markers` for clustering,
modularity and components. It takes the counts from the co-mention graph, checks them against the prototype's shares,
and writes `fixtures/reference/health.json`; numpy and scipy are named in its environment block.

| Marker | Value | Tolerance |
|---|---|---|
| `bridging_anchors` | 522 | equal |
| `comention_edges` | 1,198 | equal |
| `isolated_anchors` | 59 | equal |
| `components` | 76 | equal |
| `giant_component` | 406 | equal |
| `degree_max` | 30 | equal |
| `clustering` | 0.4930 | 0.01 |
| `modularity` | 0.8099 | 0.01 |

The prototype computed them with networkx 3.6.1, scipy 1.18.0 and numpy 2.4.6. The workspace lock holds networkx
3.7, which WP6.8 uses for the service's markers. If the two versions disagree beyond the tolerance, WP6.8 reports it
as a PL row and does not tune it away (05 §7.4).

`tools/parity/test_health.py` rebuilds the co-mention graph in CI from the text-free `mentions.json`. It checks that
graph's counts and clustering against `health.json`, and the Stage 3 gate's 522 anchors, 1,198 edges and clustering
0.49. Modularity needs networkx, which the test environment does not install. It is compared with the service's in
WP6.8.

```text
IG_PROTOTYPE_DIR=<prototype> IG_REFERENCE_JOURNAL=<journal> <prototype interpreter> -B tools/parity/health.py
```

## For the owner

**The licence.** `leidenalg` and `igraph` would be dependencies of the analytics service's image. Here are the
options, in the order the plan's risk row names them:

1. Accept the copyleft library for analytics. The plan stays as it is.
2. Keep a permissive library, `graspologic-native` with enough Leiden cycles (50 here), for level 1, and give up
   level 2 as a detection on the aggregated graph. For example, run level 2 on the concepts at the lower resolution,
   started from level 1. Level 2 would then no longer nest level 1, and decision 7, 05 §7.2 and the map's nesting
   would change.
3. Write the second level's aggregation-aware optimisation in the project: a Leiden pass over a graph with
   self-loops, with its own tests.

The repository has no licence file of its own yet.

**Decided** (owner, 2026-12-08): option 1. `leidenalg` and `igraph` are accepted for the analytics service (A-3,
PL-72).
