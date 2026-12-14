"""The reference corpus's communities (05 §10 criteria 1 and 2; plans WP6.5 and WP6.9): both layers grown from the
text-free fixture through the real handlers to the eighth epoch, its export read as role `analytics`, and both levels
detected under the demo profile; a second detection, started from the first, returns it (05 §10, stability). The level
sizes at both resolutions are reported, not judged: a correct library need not return fewer communities at a lower
resolution on every graph. So is the grid of entity weights and level-2 resolutions around the demo profile, for the
owner's choice of the default. With both layers grown one batch at a time and a run after each, consecutive runs are
one batch apart:
the share of the communities that kept their identifier and the lineage events by type are reported after each batch
(PL-53). The eight batches are sealed first, so the run policy asks for a run only on the eighth epoch (PL-100), and
the test asks for each run as an operator does."""

import itertools
import json
from collections import Counter

import networkx as nx
import pytest
from contracts import validate
from entitytest import bound, settle
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE, run, schedule, start_graph
from ig_analytics import export, health
from ig_analytics import run as analytics
from ig_analytics.detect import groups, levels
from ig_analytics.profile import Profile
from ig_analytics.supergraph import edges
from ig_common.profiles import profile_set
from ig_common.worker import Worker
from ig_coordinator import api
from ig_entity import mentions
from ig_graph import epochs, latent, structural
from ig_ingestion import journal
from ingestiontest import FIXTURE, OPERATOR, bind_parity
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import bind

pytestmark = [needs_database, pytest.mark.parity]
[_DEMO] = profile_set("ig_analytics")
DEMO = Profile.model_validate(_DEMO["config"])


def loaded(url: str) -> None:
    """Corpus `c` bound to the parity profiles of both layers and the `absolute` structural profile, its eight
    batches sealed."""
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    with connect(url, "entity") as conn:
        mentions.load(conn, recorded["cache"]["header"], mentions.from_fixture(recorded["chunks"]))
    bound(url, "parity", structural=ABSOLUTE)
    bind_parity(url)
    bind(url, growth=start_graph(url))
    with connect(url, "ingestion") as conn:
        assert journal.load(conn, "c", journal.fixture(FIXTURE)) == list(range(1, 9))


def grown(url: str) -> None:
    """The corpus loaded, then every job run until the eighth epoch is published."""
    loaded(url)
    while settle(url) + run(url, latent.JOB) + run(url, epochs.JOB):
        schedule(url)


def test_every_concept_of_the_reference_corpus_is_in_one_community_of_each_level_and_each_is_connected(
    url: str,
) -> None:
    grown(url)
    with connect(url, "analytics") as conn:
        found = export.read(conn, "c", 60)
    assert found is not None and found.epoch == 8
    supergraph = edges(found, DEMO.lambda_sem, DEMO.lambda_ent)
    level1, level2 = levels(found.concepts, supergraph, DEMO, ({}, {}), {})
    assert level1.keys() == level2.keys() == found.concepts.keys()
    graph = health.graph(found.concepts, ((lo, hi, weight) for lo, hi, weight, _, _ in supergraph))
    for level in (level1, level2):
        assert all(nx.is_connected(graph.subgraph(part)) for part in groups(level).values())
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
    grid = []
    for lambda_ent, resolution in itertools.product((0, 0.25, 0.5, 1, 2), (0.1, 0.25, 0.5, 1)):
        profile = DEMO.model_copy(update={"lambda_ent": lambda_ent, "resolution_l2": resolution})
        weighted = edges(found, profile.lambda_sem, lambda_ent)
        markers = health.report(found, weighted, levels(found.concepts, weighted, profile, ({}, {}), {}))
        grid.append({"lambda_ent": lambda_ent, "resolution_l2": resolution} | markers["supergraph"])
    print(json.dumps({"grid": grid}))  # the owner picks the default from it (plan decision 9)


def test_a_run_after_each_batch_of_the_reference_corpus_reports_what_its_communities_kept(url: str) -> None:
    loaded(url)
    bind(url, name="a", analytics=_DEMO["config"])
    settle(url, build=False)  # every batch extracted and resolved; both layers then grow one batch at a time
    builds, handlers = {structural.JOB: structural.build}, {analytics.JOB: analytics.handler(60, 3)}
    previous, report = None, []
    queued = "SELECT count(*) FROM pipeline.jobs WHERE job_type = %s AND status = 'queued'"
    with TestClient(api.create(role_url(url, "coordinator"))) as operations:
        for seq in range(1, 9):
            with Worker(role_url(url, "graph"), "graph", builds, validate=validate) as builder:
                assert builder.run_once()  # the batch's structural build
            assert run(url, latent.JOB)
            schedule(url)
            assert run(url, epochs.JOB)
            schedule(url)
            assert rows(url, queued, analytics.JOB) == [(int(seq == 8),)]  # the eight were sealed first (09 §6.2)
            asked = operations.post("/v1/corpora/c/analytics:run", headers=OPERATOR)  # so it asks as an operator
            assert (asked.status_code, asked.json()["scope"]["id"]) == (202, str(seq))
            with Worker(role_url(url, "analytics"), "analytics", handlers, validate=validate) as worker:
                assert worker.run_once()
            [(run_id, epoch, metrics)] = rows(
                url,
                "SELECT run_id, based_on_epoch, metrics FROM analytics_api.runs_v1 WHERE corpus_id = 'c' AND current",
            )
            assert epoch == seq  # one batch after the previous run
            members = rows(
                url,
                "SELECT count(*), count(DISTINCT concept_id) FROM analytics.community_members WHERE run_id = %s",
                run_id,
            )
            assert members == [(metrics["concepts"], metrics["concepts"])]  # criterion 1
            lineage = rows(url, "SELECT level, event FROM analytics.lineage WHERE run_id = %s", run_id)
            by_level = [Counter(event for level, event in lineage if level == n) for n in (1, 2)]
            kept = sum(by_level[0][event] for event in ("continuation", "expansion", "contraction"))
            before = previous["communities_by_level"]["1"] if previous else 0
            report.append(
                {
                    "epoch": epoch,
                    "concepts": metrics["concepts"],
                    "communities": metrics["communities_by_level"],
                    "kept_l1": round(kept / before, 3) if before else None,  # of the previous run's level-1 ones
                    "events_l1": dict(by_level[0]),
                    "events_l2": dict(by_level[1]),
                    "changed": metrics["changed"],
                }
            )
            previous = metrics
    print(json.dumps({"batches": report}))  # reported in the Stage 6 report
