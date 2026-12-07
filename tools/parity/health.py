"""Health reference: the prototype's structural markers on the reference corpus (plan WP6.1; 05 §7.4, §10 criterion 5).

    health.py    prototype's interpreter: the journal and its mention cache (IG_REFERENCE_JOURNAL) and the prototype's
                 own entity and health code (IG_PROTOTYPE_DIR) -> `fixtures/reference/health.json`, the markers of
                 05 §7.4's `structural` layer on the whole corpus, each with its unit, definition and tolerance, the
                 node set, and the versions of the libraries that computed them

The prototype's `entity_markers` computes the clustering, the modularity (networkx's Louvain, seed 42) and the
components. It also needs passage labels, which only its label markers read: every passage gets one label here, and
those markers are dropped. The counts are taken from the co-mention graph itself and checked against the prototype's
shares and layer counts.
"""

from __future__ import annotations

import json
import sys
from importlib import metadata

import numpy as np
from entities import CAPS, journal
from parity import FIXTURE, environment, prototype
from scipy.sparse.csgraph import connected_components

SEED = 42  # entity_markers' default, as the prototype's health report ran
NODE_SET = (
    "the bridging anchors (forms in 2 to max_degree chunks), isolated ones included; an edge joins two of them that "
    "share a chunk, both in at most link_degree chunks (the co-mention graph)"
)
MARKERS = {  # name: (unit, definition, tolerance)
    "bridging_anchors": ("count", "nodes", 0),
    "comention_edges": ("count", "edges", 0),
    "isolated_anchors": ("count", "nodes without an edge", 0),
    "components": ("count", "connected components, an isolated node one of its own", 0),
    "giant_component": ("count", "nodes of the largest component", 0),
    "degree_max": ("count", "the largest degree", 0),
    "clustering": ("coefficient", "mean local clustering over every node, degree below 2 counting 0", 0.01),
    "modularity": ("score", f"modularity of networkx's Louvain partition, resolution 1, seed {SEED}", 0.01),
}


def capture() -> int:
    texts, _, cache, keys = journal()
    graph_code, mention_code, health_code = (
        prototype(f"v4_entity_bridges.{name}") for name in ("graph", "mentions", "health")
    )
    forms = mention_code.anchor_forms(cache, keys)
    graph = graph_code.EntityGraph.build(forms, len(texts), CAPS["max_degree"], CAPS["link_degree"])
    found = health_code.entity_markers(graph, ["corpus"] * len(texts), seed=SEED)
    links = graph.links.tocsr()
    nodes = links.shape[0]
    degree = np.diff(links.indptr)
    count, component = connected_components(links, directed=False)
    values = {
        "bridging_anchors": int(nodes),
        "comention_edges": int(links.nnz // 2),
        "isolated_anchors": int((degree == 0).sum()),
        "components": int(count),
        "giant_component": int(np.bincount(component).max()),
        "degree_max": int(degree.max()),
        "clustering": float(found["co-mention: clustering"]),
        "modularity": float(found["co-mention: modularity"]),
    }
    agree = (
        values["bridging_anchors"] == graph.counts["bridging_anchors"],
        values["comention_edges"] == graph.counts["comention_edges"],
        values["degree_max"] == graph.counts["comention_degree_max"],
        values["components"] == found["co-mention: components"],
        abs(values["isolated_anchors"] / nodes - found["co-mention: isolated anchors"]) < 1e-12,
        abs(values["giant_component"] / nodes - found["co-mention: giant component share"]) < 1e-12,
    )
    if not all(agree):
        sys.exit(f"the graph's counts disagree with the prototype's markers: {agree}")
    reference = {
        "layer": "structural",
        "node_set": NODE_SET,
        "corpus": {"chunks": len(texts), "caps": CAPS},
        "markers": {
            name: {"value": values[name], "unit": unit, "definition": definition, "tolerance": tolerance}
            for name, (unit, definition, tolerance) in MARKERS.items()
        },
        "libraries": {"networkx": metadata.version("networkx")},  # numpy and scipy: `environment`
        "environment": environment(),
    }
    (FIXTURE / "health.json").write_text(json.dumps(reference, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(values), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(capture())
