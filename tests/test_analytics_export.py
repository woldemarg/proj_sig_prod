"""The analytics export (05 §7.2 step 2; PL-54, PL-68) on a corpus grown by the real handlers of both layers: epoch 1
is published, the latent layer has applied batch 2, and batch 3, sealed and not applied, retires batch 1's chunks.
The export of epoch 1 equals a naive computation over the tables, leaves out what batch 2 made, still counts the
chunks batch 3 retires, reads one snapshot under its statement timeout, and its statements use indexes. With the
entity term it holds the hub anchors too, each anchor's chunks, the corpus's and each concept's."""

import re
from collections import Counter
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from entitytest import bound, settle
from graphtest import ABSOLUTE, around, run, schedule, sealed, write
from ig_analytics import export
from ig_analytics.export import Export
from ig_graph import epochs
from pgtest import connect, needs_database, rows

pytestmark = needs_database
CONCEPTS = "SELECT concept_id FROM graph.concepts WHERE created_batch_seq = %s ORDER BY concept_id"
CONCEPT_OF = """
SELECT DISTINCT m.concept_id FROM graph.chunk_concepts m JOIN ingestion.chunks c USING (chunk_id)
JOIN ingestion.documents d USING (document_id) WHERE c.batch_seq = 1 AND d.external_id = %s
"""
ANCHORS_OF = """
SELECT DISTINCT e.entity_id FROM graph.chunk_entities e JOIN ingestion.chunks c USING (chunk_id)
JOIN ingestion.documents d USING (document_id) JOIN graph.entity_nodes n ON n.entity_id = e.entity_id
WHERE c.batch_seq = 1 AND d.external_id = %s AND e.link_type = 'mention' AND n.anchor_status = 'bridging'
"""
INDEXED = re.compile(r"Index (Only )?Scan( Backward)? using|Bitmap Index Scan on")
PARTIAL = "growth_runs_one_active"  # a partial index, read whole: its predicate, the active run, is the condition


def texts(key: str) -> list[str]:
    """A document's texts: two names of its own, each in three chunks (bridging anchors that co-occur), and three
    plain rows."""
    a, b = f"Ada {key}ito", f"Bo {key}und"
    return [
        f"{a} met {b}.",
        f"{a} walked home with {b}.",
        f"{b} waits for {a}.",
        *(f"plain row {key} {i}." for i in range(3)),
    ]


def grown(url: str) -> None:
    """Epoch 1 published (a document around each centre); batch 2 (a document around a fourth direction, and one
    around a centre, whose rows join a concept of batch 1) applied by both layers and not published; batch 3
    sealed, retiring document `d1`'s chunks."""
    bound(url, structural=ABSOLUTE)
    write(url, *((f"d{centre + 1}", around(centre, centre + 1), texts("ABC"[centre])) for centre in range(3)))
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    write(url, ("d4", -around(0, 4), texts("D")), ("d5", around(1, 5), texts("E")))
    sealed(url)
    assert run(url)
    settle(url)  # its epoch is queued and not run
    write(url, ("d1", around(2, 3), texts("F")), version=2)
    sealed(url)


def naive(url: str, term: bool = False) -> Export:
    """The export by the bound's words (05 §7.2), from whole tables read as the administrator, while no layer has
    applied a batch after the epoch's that retires a chunk; with the entity `term`, over the hub anchors too."""
    [(epoch, through, growth_run)] = rows(url, "SELECT epoch, through_batch_seq, growth_run FROM graph.epochs")
    concepts = {
        concept: count
        for concept, count, status, created in rows(
            url,
            "SELECT concept_id, member_count, status, created_batch_seq FROM graph.concepts WHERE growth_run = %s",
            growth_run,
        )
        if status == "active" and created <= through
    }
    retired = dict(rows(url, "SELECT chunk_id, retired_batch_seq FROM ingestion.chunks"))
    current = {chunk for chunk, at in retired.items() if at is None or at > through}
    members = [
        (chunk, concept)
        for chunk, concept, assigned in rows(
            url, "SELECT chunk_id, concept_id, assigned_batch_seq FROM graph.chunk_concepts"
        )
        if assigned <= through and chunk in current and concept in concepts
    ]
    anchors = dict(
        rows(url, "SELECT entity_id, specificity FROM graph_api.entity_nodes_v1 WHERE anchor_status = 'bridging'")
    )
    nodes = rows(url, "SELECT entity_id, mention_degree, anchor_status FROM graph.entity_nodes ORDER BY 1")
    degrees = {a: d for a, d, status in nodes if status == "bridging" or term and status == "hub"}
    mentions = rows(url, "SELECT chunk_id, entity_id FROM graph.chunk_entities WHERE link_type = 'mention'")
    held = Counter(
        (concept, entity) for chunk, concept in members for c, entity in mentions if c == chunk and entity in degrees
    )
    [(chunks,)] = rows(url, "SELECT current_chunks FROM graph.structural_state")
    related = rows(url, "SELECT concept_lo, concept_hi, weight FROM graph.concept_related ORDER BY 1, 2")
    pairs = rows(url, "SELECT entity_lo, entity_hi FROM graph.entity_comention ORDER BY 1, 2")
    redirects: dict[int, list[int]] = {}
    for concept, successor in rows(
        url, "SELECT from_concept_id, to_concept_id FROM graph.concept_redirects ORDER BY 1, 2"
    ):
        redirects.setdefault(concept, []).append(successor)
    return Export(
        epoch=epoch,
        growth_run=growth_run,
        concepts=dict(sorted(concepts.items())),
        related=[(lo, hi, w) for lo, hi, w in related if lo in concepts and hi in concepts],
        anchors=dict(sorted(anchors.items())),
        holdings=[(concept, entity, f) for (concept, entity), f in sorted(held.items())],
        comention=[(lo, hi) for lo, hi in pairs if lo in anchors and hi in anchors],
        redirects=redirects,
        degrees=degrees if term else {},
        chunks=chunks if term else 0,
        members=dict(sorted(Counter(concept for _, concept in members).items())) if term else {},
    )


def read(
    url: str,
    after_epoch: Callable[[psycopg.Connection], Any] = lambda conn: None,
    timeout: float = 30,
    term: bool = False,
) -> Export:
    """The export as role `analytics`, with the entity `term`'s inputs or without; `after_epoch` runs once the
    export's snapshot is taken and its epoch read."""
    with connect(url, "analytics") as conn:
        execute = conn.execute

        def interleaved(query: Any, params: Any = None, **options: Any) -> Any:
            result = execute(query, params, **options)
            if query == export.EPOCH:
                after_epoch(conn)
            return result

        conn.execute = interleaved  # type: ignore[method-assign]
        found = export.read(conn, "c", timeout, term)
    assert found is not None
    return found


def test_the_export_of_an_epoch_is_the_naive_one_bounded_by_its_batch_and_one_snapshot(url: str, growth: str) -> None:
    grown(url)
    [(kept,)], [(one,)], [(dormant,)] = (rows(url, CONCEPT_OF, document) for document in ("d1", "d2", "d3"))
    [(later,)] = rows(url, CONCEPTS, 2)
    hub, *retiring = sorted(anchor for (anchor,) in rows(url, ANCHORS_OF, "d1"))  # anchors of d1's chunks
    assert retiring
    with connect(url) as admin:  # the centres are far apart: no pair is related, so three are planted
        admin.execute("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (dormant,))
        admin.execute("UPDATE graph.entity_nodes SET anchor_status = 'hub' WHERE entity_id = %s", (hub,))
        for pair in ((dormant, one), (one, kept), (kept, later)):
            admin.execute("INSERT INTO graph.concept_related VALUES (%s, %s, 0.9)", sorted(pair))
        admin.execute("INSERT INTO graph.concept_redirects VALUES (%s, %s, 'merge', 1)", (dormant, kept))
    first = read(url)
    assert first == naive(url)
    assert first.redirects == {dormant: [kept]}  # a redirect, read with the graph
    assert first.epoch == 1
    assert kept in first.concepts and later not in first.concepts and dormant not in first.concepts
    assert first.related == [(*sorted((one, kept)), 0.9)]  # not the pairs that end at the dormant or at batch 2's
    assert hub not in first.anchors and all(hub not in pair for pair in first.comention) and first.comention
    assert all(hub != anchor for _, anchor, _ in first.holdings)
    wide = read(url, term=True)  # the term's: the hub's holdings, each anchor's chunks, the corpus's and a concept's
    assert wide == naive(url, term=True) and wide.anchors == first.anchors and hub in wide.degrees
    assert {(u, a) for u, a, _ in wide.holdings} - {(u, a) for u, a, _ in first.holdings} == {(kept, hub)}
    assert all(f <= wide.members[u] for u, _, f in wide.holdings) and wide.chunks > max(wide.degrees.values())
    joined = "SELECT count(*) FROM graph.chunk_concepts m JOIN graph.chunk_entities USING (corpus_id, chunk_id)"
    assert rows(url, joined + " WHERE m.assigned_batch_seq = 2 AND m.concept_id = ANY(%s)", list(first.concepts))[0][0]
    retired = "SELECT DISTINCT retired_batch_seq FROM ingestion.chunks c JOIN ingestion.documents d USING (document_id)"
    assert set(rows(url, retired + " WHERE c.batch_seq = 1 AND d.external_id = 'd1'")) == {(3,)}
    held = {(kept, anchor) for anchor in retiring}  # by d1's chunks, which batch 3 retires
    assert held <= {(u, a) for u, a, _ in first.holdings}

    during = read(url, lambda conn: run(url))  # batch 3 applied by the latent layer while the export reads
    assert during == first
    applied = read(url)  # once applied, batch 3 has removed the memberships of d1's chunks
    assert not held & {(u, a) for u, a, _ in applied.holdings}
    assert run(url, epochs.JOB)  # epoch 2 published: the export follows the newest epoch
    newest = read(url)
    assert newest.epoch == 2 and later in newest.concepts


def test_the_export_runs_under_its_statement_timeout(url: str, growth: str) -> None:
    grown(url)
    with pytest.raises(psycopg.errors.QueryCanceled):
        read(url, lambda conn: conn.execute("SELECT pg_sleep(1)"), timeout=0.05)


def test_a_corpus_without_an_epoch_has_no_export(url: str) -> None:
    with connect(url, "analytics") as conn:
        assert export.read(conn, "c", 30) is None


def test_the_export_s_statements_use_indexes(url: str, growth: str) -> None:
    grown(url)
    named = {"corpus": "c", "through": 1, "held": ["bridging", "hub"], "run": 1}
    with connect(url, "analytics") as conn:
        conn.execute("SET enable_seqscan = off")  # a scan that no index can serve remains a sequential scan
        for statement in export.STATEMENTS:
            plan = "\n".join(line for (line,) in conn.execute("EXPLAIN " + statement, named))
            assert "Seq Scan" not in plan, plan
            lines = plan.splitlines()  # and no index is read whole: each index scan has a condition on its key
            for at, line in enumerate(lines):
                whole = INDEXED.search(line) and PARTIAL not in line
                assert not whole or "Index Cond" in lines[at + 1], plan
