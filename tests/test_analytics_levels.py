"""The reference corpus's communities (05 §10 criteria 1 and 2; plan WP6.5): both layers grown from the text-free
fixture through the real handlers to the eighth epoch, its export read as role `analytics`, and both levels detected
under the demo profile; a second detection, started from the first, returns it (05 §10, stability). The level sizes
at both resolutions are reported, not judged: a correct library need not return fewer communities at a lower
resolution on every graph."""

import json
from collections import Counter
from importlib.resources import files

import networkx as nx
import pytest
from entitytest import bound, settle
from graphtest import ABSOLUTE, run, schedule, start_graph
from ig_analytics import export
from ig_analytics.detect import levels
from ig_analytics.profile import Profile
from ig_analytics.supergraph import edges
from ig_entity import mentions
from ig_graph import epochs, latent
from ig_ingestion import journal
from ingestiontest import FIXTURE, bind_parity
from pgtest import connect, needs_database
from pipelinetest import bind

pytestmark = [needs_database, pytest.mark.parity]
[_DEMO] = json.loads(files("ig_analytics").joinpath("profiles.json").read_text(encoding="utf-8"))
DEMO = Profile.model_validate(_DEMO["config"])


def grown(url: str) -> None:
    """Corpus `c` bound to the parity profiles of both layers and the `absolute` structural profile, its eight
    batches sealed, then every job run until the eighth epoch is published."""
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    with connect(url, "entity") as conn:
        mentions.load(conn, recorded["cache"]["header"], mentions.from_fixture(recorded["chunks"]))
    bound(url, "parity", structural=ABSOLUTE)
    bind_parity(url)
    bind(url, growth=start_graph(url))
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", journal.fixture(FIXTURE)) == list(range(1, 9))
    while settle(url) + run(url, latent.JOB) + run(url, epochs.JOB):
        schedule(url)


def test_every_concept_of_the_reference_corpus_is_in_one_community_of_each_level_and_each_is_connected(
    url: str,
) -> None:
    grown(url)
    with connect(url, "analytics") as conn:
        found = export.read(conn, "c", 60)
    assert found is not None and (found.epoch, found.through) == (8, 8)
    supergraph = edges(found, DEMO.lambda_sem, DEMO.lambda_ent)
    level1, level2 = levels(found.concepts, supergraph, DEMO, ({}, {}), {})
    assert level1.keys() == level2.keys() == found.concepts.keys()
    graph = nx.Graph()
    graph.add_nodes_from(found.concepts)
    graph.add_edges_from((lo, hi) for lo, hi, *_ in supergraph)
    for level in (level1, level2):
        parts: dict[int, set[int]] = {}
        for concept, community in level.items():
            parts.setdefault(community, set()).add(concept)
        assert all(nx.is_connected(graph.subgraph(part)) for part in parts.values())
    assert all(len({level2[c] for c in level1 if level1[c] == community}) == 1 for community in set(level1.values()))
    previous = ({c: 1000 + k for c, k in level1.items()}, {c: 2000 + k for c, k in level2.items()})  # as identifiers
    assert levels(found.concepts, supergraph, DEMO, previous, {}) == (level1, level2)
    sizes = {
        name: sorted(Counter(level.values()).values(), reverse=True) for name, level in (("l1", level1), ("l2", level2))
    }
    report = {
        "concepts": len(found.concepts),
        "edges": len(supergraph),
        "isolated": nx.number_of_isolates(graph),
        "components": nx.number_connected_components(graph),
        "communities": {name: len(values) for name, values in sizes.items()},
        "largest": {name: values[:5] for name, values in sizes.items()},
    }
    print(json.dumps(report))  # reported in the PR and the Stage 6 report
