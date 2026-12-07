import json
from typing import Any

import numpy as np
from entities import CAPS, layer
from parity import FIXTURE
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def load(name: str) -> Any:
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


def test_the_health_reference_is_the_co_mention_graph_of_the_text_free_fixture() -> None:
    reference, chunks = load("health.json"), load("mentions.json")["chunks"]
    markers = {name: marker["value"] for name, marker in reference["markers"].items()}
    assert reference["corpus"] == {"chunks": len(chunks), "caps": CAPS}
    _, _, bridging, pairs = layer(chunks, len(chunks), CAPS["max_degree"], CAPS["link_degree"])
    node = {form: i for i, form in enumerate(sorted(bridging))}
    rows = [node[a] for a, b in pairs] + [node[b] for a, b in pairs]
    cols = [node[b] for a, b in pairs] + [node[a] for a, b in pairs]
    links = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(node), len(node))).tocsr()
    degree = np.diff(links.indptr)
    count, component = connected_components(links, directed=False)
    triangles = np.asarray((links @ links).multiply(links).sum(axis=1)).ravel() / 2
    possible = degree * (degree - 1) / 2
    local = np.divide(triangles, possible, out=np.zeros(len(node)), where=possible > 0)
    assert {name: value for name, value in markers.items() if name not in ("clustering", "modularity")} == {
        "bridging_anchors": len(node),
        "comention_edges": len(pairs),
        "isolated_anchors": int((degree == 0).sum()),
        "components": count,
        "giant_component": int(np.bincount(component).max()),
        "degree_max": int(degree.max()),
    }
    assert abs(markers["clustering"] - local.mean()) < 1e-12
    assert (markers["bridging_anchors"], markers["comention_edges"], round(markers["clustering"], 2)) == (
        522,
        1198,
        0.49,
    )
    assert -0.5 <= markers["modularity"] <= 1 and reference["libraries"]["networkx"]
