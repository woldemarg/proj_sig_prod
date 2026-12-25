"""`graph.build_structural` (04 §7.3, §7.8, §10; PL-24; plan WP3.6): the structural and name layers built from the
entity feed batch by batch; against the prototype's reference after every batch (the text-free fixture), and against
a whole-corpus build of the resolver's current links on a generated corpus whose entities cross each cap both ways.
A threshold sweep (plan WP3.8) builds the layers again under another profile's caps, equal to a whole-corpus build
under them."""

import json
import math
import uuid
from collections import Counter
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest
from contracts import validate
from entities import pairs_sha256
from entitytest import IN_ORDER, STATES, bound, document, links, reference_corpus, sealed, settle
from graphtest import ABSOLUTE, REQUEUE
from ig_common.worker import JobFailed, Worker
from ig_entity import mentions
from ig_graph import structural
from ingestiontest import FIXTURE
from pgtest import connect, needs_database, role_url, rows
from psycopg.types.json import Jsonb

pytestmark = needs_database

SMALL = ABSOLUTE | {"max_degree": 3, "link_degree": 2, "bridge_degree": 4}
LOWER = SMALL | {"max_degree": 2, "link_degree": 2, "bridge_degree": 2}
HUBS = ABSOLUTE | {"max_degree": 10, "link_degree": 5, "bridge_degree": 20}  # caps that make hubs of the reference
TABLES = ["entity_nodes", "chunk_entities", "entity_comention", "structural_state", "structural_log"]
STATE = "SELECT applied_batch_seq, applied_change_seq, current_chunks FROM graph.structural_state WHERE corpus_id = %s"
CURRENT = """
SELECT count(*) FROM ingestion_api.chunks_v1 WHERE corpus_id = %s AND batch_seq > 0 AND retired_batch_seq IS NULL
"""
RESULTS = "SELECT result FROM pipeline.jobs WHERE job_type = %s ORDER BY (input->>'batch_seq')::int"
LOGGED = "SELECT counts FROM graph.structural_log WHERE corpus_id = %s ORDER BY batch_seq"
NODES = """
SELECT entity_id, mention_degree, name_degree, anchor_status, name_status, any_degree FROM graph.entity_nodes
WHERE corpus_id = %s
"""
HELD = "SELECT chunk_id, entity_id, link_type, label, score FROM graph.chunk_entities WHERE corpus_id = %s"
EDGES = "SELECT entity_lo, entity_hi FROM graph.entity_comention WHERE corpus_id = %s"
ADDED = """
SELECT chunk_id, entity_id, link_type, label, score FROM entity.link_changes
WHERE corpus_id = %s AND op = 'add' ORDER BY change_seq
"""
INCIDENCE = """
SELECT c.chunk_id, c.entity_id FROM graph.chunk_entities c JOIN graph.entity_nodes n USING (entity_id)
WHERE c.link_type = 'mention' AND n.anchor_status = 'bridging'
"""
PENDING = "SELECT node_ref, change FROM graph.pending_changes WHERE corpus_id = %s AND batch_seq = %s"
STEPS = [  # a chunk per text
    [("a", 1, "Ada Ito met Bo Lund."), ("b", 1, "Ada Ito saw Cy Dee."), ("c", 1, "Bo Lund and Cy Dee.")],
    [("d", 1, "Ada Ito."), ("e", 1, "Ada Ito and Di Fo."), ("f", 1, "with ada ito and bo lund.")],
    [("d", 2, "Di Fo."), ("g", 1, "Bo Lund.")],  # retires d's first chunk
    [("e", 2, "Eve Gil and Cy Dee."), ("f", 2, "plain text."), ("g", 2, "Cy Dee.")],
    [("a", 2, "Ada Ito.", "Bo Lund and Eve Gil.")],  # Ada and Bo lose a chunk and gain one: no net change
    [("h", 1, "plain words only.")],  # no link changes
    [("i", 1, "Eve Gil."), ("d", 3, "plain.")],  # Eve alone leaves the edge it holds as `entity_hi`; Di drops to 0
]
STATE_OF = """
SELECT structural_profile, max_degree, link_degree, bridge_degree FROM graph.structural_state WHERE corpus_id = %s
"""
NEWEST = "SELECT cause, batch_seq, counts FROM graph.structural_log WHERE corpus_id = %s ORDER BY logged_at DESC"
Layers = tuple[dict[int, tuple[Any, ...]], set[tuple[Any, ...]], set[tuple[int, int]]]


def built(url: str, corpus: str = "c") -> Layers:
    """The corpus's structural tables: each entity's degrees and statuses, the links, the co-mention edges."""
    nodes = {entity: tuple(rest) for entity, *rest in rows(url, NODES, corpus)}
    return nodes, set(rows(url, HELD, corpus)), set(rows(url, EDGES, corpus))


def whole(url: str, caps: dict[str, Any], corpus: str = "c") -> Layers:
    """A whole-corpus build (04 §7.3, the status rule) of the resolver's current links: every registered entity's
    degrees and statuses; the links, with their `add`'s label and score; two bridging anchors, each held by at most
    `link_degree` chunks, that share a chunk."""
    current = links(url, corpus)
    degree = {kind: Counter(entity for _, entity, k in current if k == kind) for kind in ("mention", "name")}
    either = Counter(entity for _, entity in {(chunk, entity) for chunk, entity, _ in current})

    def status(d: int, cap: int) -> str:
        return "singleton" if d < 2 else "bridging" if d <= cap else "hub"

    nodes = {}
    for (entity,) in rows(url, "SELECT entity_id FROM entity.entities WHERE corpus_id = %s", corpus):
        m, n = degree["mention"][entity], degree["name"][entity]
        nodes[entity] = (m, n, status(m, caps["max_degree"]), status(n, caps["bridge_degree"]), either[entity])
    detail = {(c, e, t): (label, score) for c, e, t, label, score in rows(url, ADDED, corpus)}
    linked: dict[int, set[int]] = {}
    for chunk, entity, kind in current:
        if kind == "mention" and nodes[entity][2] == "bridging" and nodes[entity][0] <= caps["link_degree"]:
            linked.setdefault(chunk, set()).add(entity)
    edges = {(a, b) for held in linked.values() for a in held for b in held if a < b}
    return nodes, {(*link, *detail[link]) for link in current}, edges


def counted(layers: Layers) -> dict[str, int]:
    """The counters of 04 §5 over a build's tables."""
    nodes, _, edges = layers
    bridging = [m for m, _, anchor, *_ in nodes.values() if anchor == "bridging"]
    return {
        "anchors": sum(m > 0 for m, *_ in nodes.values()),
        "singleton_anchors": sum(m == 1 for m, *_ in nodes.values()),
        "hub_anchors": sum(anchor == "hub" for _, _, anchor, *_ in nodes.values()),
        "bridging_anchors": len(bridging),
        "attachments": sum(bridging),
        "comention_edges": len(edges),
        "names_bridging": sum(name == "bridging" for *_, name, _ in nodes.values()),
    }


def swept(url: str, caps: dict[str, Any], corpus: str = "c") -> str:
    """A threshold sweep to a structural profile of `caps`, enqueued as a `restructure` campaign enqueues it (09 §8,
    rule 3) and run; the profile's id. The changes of earlier builds are filed first, as the epochs before a campaign
    file them."""
    with connect(url) as admin:
        admin.execute("DELETE FROM graph.pending_changes WHERE corpus_id = %s", (corpus,))
    with connect(url, "coordinator") as conn:
        register = "SELECT pipeline.register_profile('structural', 'swept', %s)"
        [(profile,)] = conn.execute(register, (Jsonb(caps),)).fetchall()
        key = f"{structural.JOB}|{corpus}"
        highest = "SELECT max(sequence) FROM pipeline.jobs WHERE ordering_key = %s"
        [(highest,)] = conn.execute(highest, (key,)).fetchall()
        cause = str(uuid.uuid4())
        sweep = {"job_type": structural.JOB, "corpus_id": corpus, "profile_id": profile, "ordering_key": key}
        sweep |= {"scope": {"kind": "corpus", "id": cause}, "sequence": highest}
        sweep |= {"correlation_id": cause, "causation_id": cause}
        sweep["input"] = {"batch_seq": None, "through_change_seq": highest, "cause": "threshold_sweep"}
        conn.execute("SELECT pipeline.enqueue_job(%s)", (Jsonb(sweep),))
    with Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder:
        assert builder.run_once()
    return profile


def tables(url: str) -> list[list[tuple[Any, ...]]]:
    return [rows(url, f"SELECT * FROM graph.{name} ORDER BY 1, 2") for name in TABLES]


def test_the_reference_corpus_builds_to_the_prototype_s_structural_layer_after_every_batch(url: str) -> None:
    recorded = json.loads((FIXTURE / "mentions.json").read_text(encoding="utf-8"))
    reference = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))
    reference_corpus(url, structural=ABSOLUTE)
    settle(url, build=False)  # every batch resolved before its build: a build reads its own batch's changes only
    ordinal = {mentions.placeholder(n): n for n in range(recorded["forms"])}
    form = {entity: ordinal[key] for entity, key in rows(url, "SELECT entity_id, canonical_key FROM entity.entities")}
    row = {chunk: n for n, (chunk,) in enumerate(rows(url, IN_ORDER))}  # the fixture's chunk rows
    after = []
    with Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder:
        while builder.run_once():  # one batch at a time, in order
            counts = rows(url, LOGGED, "c")[-1][0]
            del counts["names_bridging"]  # the name layer needs the texts (test_resolve.py, locally)
            pairs = [(form[a], form[b]) for a, b in rows(url, EDGES, "c")]
            counts["incidence_sha256"] = pairs_sha256((row[c], form[e]) for c, e in rows(url, INCIDENCE))
            counts["comention_sha256"] = pairs_sha256((min(pair), max(pair)) for pair in pairs)
            after.append(counts)
    assert after == reference["batches"]  # criterion 2 of 04 §10, after each of the eight batches
    assert built(url) == whole(url, ABSOLUTE)
    assert rows(url, STATE, "c") == [(8, rows(url, "SELECT max(change_seq) FROM entity.link_changes")[0][0], 3115)]
    original = built(url)
    swept(url, HUBS)  # a sweep to caps under which the reference corpus has hubs (plan WP3.8)
    layers = built(url)
    assert layers == whole(url, HUBS) and layers[2] != original[2]  # fewer co-mention edges, too
    assert counted(layers)["hub_anchors"] > 0 == after[-1]["hub_anchors"]
    swept(url, ABSOLUTE)
    assert built(url) == original


def test_incremental_layers_equal_a_whole_corpus_build_as_entities_cross_each_cap_both_ways(
    url: str, growth: str
) -> None:
    bound(url, structural=SMALL)  # caps 3 / 2 / 4; with the growth profile, so its builds file pending changes
    bound(url, structural=SMALL, corpus="o")  # another corpus, built beside it, without a growth profile or an epoch
    document(url, "x", ["Ada Ito met Bo Lund.", "Bo Lund saw Ada Ito."], corpus="o")
    sealed(url, "o")
    seen, before = [], {}
    for seq, step in enumerate(STEPS, start=1):
        for name, version, *texts in step:  # a chunk per text
            document(url, name, texts, version)
        sealed(url)
        settle(url, corpora=("c", "o"))
        layers = built(url)
        assert layers == whole(url, SMALL)
        nodes = layers[0]  # 04 §7.5: a new node is `created`, a node whose anchor or name status moved `status_changed`
        changed = [e for e, node in nodes.items() if e not in before or before[e][2:4] != node[2:4]]
        filed = {(f"entity:{e}", "status_changed" if e in before else "created") for e in changed}
        assert set(rows(url, PENDING, "c", seq)) == filed
        before = nodes
        assert rows(url, STATE, "c")[0][2] == rows(url, CURRENT, "c")[0][0]
        seen.append(counted(layers))
    assert [counts for (counts,) in rows(url, LOGGED, "c")] == seen
    changes = "SELECT corpus_id, change FROM graph.pending_changes"
    assert set(rows(url, changes)) == {("c", "created"), ("c", "status_changed")}  # and none of corpus `o`
    # Ada's anchor degree 2, 4, 3, 2 crosses `max_degree` up and down and `link_degree` down; Bo's 2, 2, 3, 2 crosses
    # `link_degree` both ways; the name "ada ito" (2, 5, 4, 2) crosses `bridge_degree` both ways; the Ada-Bo edge goes
    # while both keep degree 2
    assert [(c["hub_anchors"], c["bridging_anchors"], c["comention_edges"], c["names_bridging"]) for c in seen] == [
        (0, 3, 3, 3),
        (1, 2, 1, 2),
        (0, 4, 0, 4),
        (1, 2, 1, 3),
        (1, 3, 1, 4),
        (1, 3, 1, 4),
        (1, 3, 0, 4),
    ]
    other = built(url, "o")
    assert other == whole(url, SMALL, "o") and len(other[2]) == 1
    assert [counts for (counts,) in rows(url, LOGGED, "o")] == [counted(other)]
    with connect(url, "navigation") as conn:  # the read contracts (10 §8), as a reader
        specificity = conn.execute("SELECT specificity FROM graph_api.entity_nodes_v1 WHERE corpus_id = 'o'")
        assert [s for (s,) in specificity] == [pytest.approx(math.log(2))] * 2  # ln(1 + 2 chunks / degree 2)


def test_a_chunk_counts_once_by_either_link_as_its_two_links_come_and_go(url: str) -> None:
    bound(url, structural=SMALL)
    document(url, "a", ["Ada Ito.", "ada ito."])  # the second by its name alone
    sealed(url)
    settle(url)
    [(chunk, ada)] = rows(url, "SELECT chunk_id, entity_id FROM graph.chunk_entities WHERE link_type = 'mention'")
    params = {"corpus": "c", "seq": 1, "applied_batch": 1, "every": False} | SMALL
    steps = [
        ([], (1, 2, 2)),
        ([("remove", "name")], (1, 1, 2)),
        ([("add", "name")], (1, 2, 2)),
        ([("remove", "mention")], (0, 2, 2)),
        ([("add", "mention"), ("remove", "name")], (1, 1, 2)),
        ([("remove", "mention")], (0, 1, 1)),
        ([("add", "mention"), ("add", "name")], (1, 2, 2)),
    ]
    with connect(url, "graph") as conn:
        for changes, degrees in steps:
            structural._apply(conn, params, [(op, chunk, ada, link, None, None) for op, link in changes])
            assert rows(url, "SELECT mention_degree, name_degree, any_degree FROM graph.entity_nodes") == [degrees]
    with connect(url) as admin, pytest.raises(psycopg.errors.CheckViolation):  # as a build that moves two of the three
        admin.execute("UPDATE graph.entity_nodes SET mention_degree = mention_degree + 2")


def test_a_batch_without_link_changes_is_built_once_and_a_repeated_job_writes_nothing(url: str) -> None:
    bound(url, structural=ABSOLUTE)
    for name, texts in (("a", ["Ada Ito met Bo Lund.", "Bo Lund saw Ada Ito."]), ("b", ["plain words only."])):
        document(url, name, texts)
        sealed(url)
    settle(url)
    first = [r for (r,) in rows(url, RESULTS, structural.JOB)]
    assert [(r["batch_seq"], r["through_change_seq"], r["comention_edges"]) for r in first] == [(1, 8, 1), (2, 8, 1)]
    assert rows(url, STATE, "c") == [(2, 8, 3)]  # the second batch moved the batch marker and the chunk count
    before = tables(url)
    with connect(url) as admin:
        admin.execute(
            "UPDATE pipeline.jobs SET status = 'queued', available_at = now() WHERE job_type = %s", (structural.JOB,)
        )
    assert settle(url) == 2
    assert tables(url) == before
    assert [r for (r,) in rows(url, RESULTS, structural.JOB)] == first  # the logged result, read again


def test_a_batch_whose_predecessor_is_not_built_fails_as_a_retryable_conflict(url: str) -> None:
    bound(url, structural=ABSOLUTE)
    for name in ("a", "b"):
        document(url, name, [f"{name.upper()}x Here."])
        sealed(url)
    settle(url, build=False)
    with connect(url) as admin:  # the queue counts batch 1 as done, though its build never ran (09 §3.1 rule 3)
        done = "UPDATE pipeline.jobs SET status = 'succeeded', finished_at = now(), lease_expires_at = NULL"
        admin.execute(done + " WHERE job_type = %s AND input->>'batch_seq' = '1'", (structural.JOB,))
    with Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder:
        assert builder.run_once()
    assert rows(url, STATES, structural.JOB) == [("1", "succeeded", None, None), ("2", "queued", "conflict", "true")]
    assert tables(url) == [[]] * len(TABLES)


def test_a_profile_of_another_mode_or_other_than_the_layers_was_built_under_is_refused(url: str) -> None:
    bound(url, structural=ABSOLUTE | {"mode": "corpus_relative"}, corpus="r")
    bound(url, structural=ABSOLUTE)
    for corpus in ("r", "c"):
        document(url, "a", ["Ada Ito."], corpus=corpus)
        sealed(url, corpus)
    settle(url, corpora=("r", "c"))
    with connect(url) as admin:
        admin.execute("UPDATE graph.structural_state SET structural_profile = 'other'")
    document(url, "b", ["Bo Lund."])
    sealed(url)
    settle(url)
    query = "SELECT corpus_id, input->>'batch_seq', status, error->>'code' FROM pipeline.jobs WHERE job_type = %s"
    assert sorted(rows(url, query, structural.JOB)) == [
        ("c", "1", "succeeded", None),
        ("c", "2", "dead", "profile_mismatch"),
        ("r", "1", "dead", "profile_mismatch"),
    ]


def test_a_consolidation_s_build_and_a_merge_change_are_refused_until_stage_5() -> None:
    job = {"corpus_id": "c", "profile_id": "p", "idempotency_key": "k"}
    job |= {"input": {"cause": "consolidation", "batch_seq": None, "through_change_seq": 0}}
    with pytest.raises(JobFailed) as consolidation:
        structural.build(SimpleNamespace(job=job, conn=None))  # type: ignore[arg-type]
    with pytest.raises(JobFailed) as merge:
        structural._apply(None, {}, [("merge", 1, 2, "mention", None, None)])  # type: ignore[arg-type]
    assert [(e.value.code, e.value.retryable) for e in (consolidation, merge)] == [("invalid_request", False)] * 2


def test_a_threshold_sweep_equals_a_whole_corpus_build_under_its_caps_and_the_sweep_back_the_original(
    url: str, growth: str
) -> None:
    bound(url, structural=SMALL)  # with the growth profile, so the sweep files its status changes
    bound(url, structural=SMALL, corpus="o")  # another corpus, whose Ada would be a hub under the lower caps
    document(url, "x", ["Ada Ito met Bo Lund.", "Bo Lund saw Ada Ito.", "Ada Ito."], corpus="o")
    document(url, "y", ["Gus Ho met Ian Jo.", "Ian Jo and Gus Ho."], corpus="o")  # an edge a sweep of `c` keeps
    sealed(url, "o")
    for step in STEPS:
        for name, version, *texts in step:
            document(url, name, texts, version)
        sealed(url)
        settle(url, corpora=("c", "o"))
    original, markers, other = built(url), rows(url, STATE, "c"), built(url, "o")
    assert other[2]
    lower = swept(url, LOWER)
    layers = built(url)
    assert layers == whole(url, LOWER) and counted(layers) != counted(original) and built(url, "o") == other
    assert rows(url, STATE, "c") == markers  # no batch and no chunk: the batch marker and the chunk count stay
    assert rows(url, STATE_OF, "c") == [(lower, 2, 2, 2)]
    assert rows(url, NEWEST, "c")[0] == ("threshold_sweep", None, counted(layers))
    moved = {(f"entity:{e}", "status_changed") for e, node in layers[0].items() if node[2:] != original[0][e][2:]}
    assert moved and set(rows(url, PENDING, "c", len(STEPS))) == moved  # at the layer's batch marker
    [(result,)] = rows(url, "SELECT result FROM pipeline.jobs WHERE profile_id = %s", lower)
    assert (result["cause"], result["batch_seq"], result["structural_profile"]) == ("threshold_sweep", None, lower)
    subject = "SELECT subject FROM pipeline.events WHERE corpus_id = %s AND payload->>'cause' = 'threshold_sweep'"
    assert rows(url, subject, "c") == [("corpus:c",)]  # it has no batch
    swept(url, SMALL)  # back
    assert built(url) == original
    logged = len(rows(url, LOGGED, "c"))
    same = swept(url, SMALL | {"note": "the same caps"})  # moves no cap
    assert built(url) == original and rows(url, PENDING, "c", len(STEPS)) == []
    assert len(rows(url, LOGGED, "c")) == logged + 1 and rows(url, STATE_OF, "c")[0][0] == same
    with connect(url) as admin:  # every build delivered again: each answers from its log row and writes nothing
        admin.execute(REQUEUE, (structural.JOB,))
    with Worker(role_url(url, "graph"), "graph", {structural.JOB: structural.build}, validate=validate) as builder:
        while builder.run_once():
            pass
    assert built(url) == original and len(rows(url, LOGGED, "c")) == logged + 1
