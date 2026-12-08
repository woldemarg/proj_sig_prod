"""`description.refresh_concepts` (06 §7.2, §7.6; plan WP7.3) on a corpus grown by the real handlers of both layers,
with merges, dormancy and returns planted between epochs. Every active concept within the epoch's batch has the
passport of its current member chunks; each row of the change table does what 06 §7.2 says; `term_totals` and
`level_stats` equal the sums of `node_terms` after every job; a node no epoch touched keeps its passport; a crash
between nodes, then the retry, ends in the rows of a job without one; two epochs coalesced into one job give the parts
two jobs give; a concept of an unpublished batch gets no passport, and a chunk a sealed, unapplied batch retires still
gives its terms."""

import contextlib
from collections import Counter, defaultdict
from typing import Any

import numpy as np
import pytest
from contracts import validate
from entitytest import bound, settle
from graphtest import ABSOLUTE, around, run, schedule, sealed, write
from ig_common.profiles import profile_set
from ig_common.worker import Worker
from ig_coordinator.rules import EPOCH
from ig_description import concepts, passport
from ig_graph import epochs
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import Crash, bind, envelope, logged_events, once, publish, reclaim
from psycopg.types.json import Jsonb

pytestmark = needs_database
[PASSPORT, _] = profile_set("ig_description")
CONFIG = PASSPORT["config"]
STOP = passport.stop_words(CONFIG["terms"], None)
ENTITIES, TERMS = CONFIG["entities"]["count"], CONFIG["terms"]["count"]
MEDOIDS = (CONFIG["medoids"]["candidates"], CONFIG["medoids"]["count"], CONFIG["medoids"]["diversity"])
JOBS = "SELECT job_id::text, status, result FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
REPUBLISH = """
INSERT INTO graph.epochs (corpus_id, epoch, cause, through_batch_seq, through_change_seq, growth_run,
                          structural_profile, counts, thresholds, job_id)
SELECT corpus_id, epoch + 1, 'consolidation', through_batch_seq, through_change_seq, growth_run, structural_profile,
       counts, thresholds, gen_random_uuid()
FROM graph.epochs ORDER BY epoch DESC LIMIT 1
RETURNING epoch, through_batch_seq, growth_run
"""
ACTIVE = """
SELECT c.concept_id, c.centroid::real[] FROM graph.concepts c JOIN graph.growth_runs r USING (growth_run)
WHERE r.state = 'active' AND c.status = 'active' AND c.created_batch_seq <= %s ORDER BY 1
"""
MEMBERS = """
SELECT m.concept_id, c.chunk_id, c.text, v.vector::real[] FROM graph.chunk_concepts m
JOIN ingestion.chunks c USING (chunk_id) JOIN ingestion.chunk_vectors v USING (chunk_id)
WHERE m.assigned_batch_seq <= %s AND (c.retired_batch_seq IS NULL OR c.retired_batch_seq > %s) ORDER BY 2
"""
MENTIONS = """
SELECT x.chunk_id, x.entity_id, e.canonical_form, coalesce(n.specificity, 0) FROM graph.chunk_entities x
JOIN graph_api.entity_nodes_v1 n USING (entity_id) JOIN entity.entities e USING (entity_id)
WHERE x.link_type = 'mention' AND n.anchor_status = 'bridging'
"""
STORED = """
SELECT node_ref, member_count, members_sketch, top_entities, medoid_chunks, top_terms, basis, updated_at
FROM description.passports ORDER BY node_ref
"""


def texts(key: str, other: str = "") -> list[str]:
    """Six chunks that each name the document's two names; with `other`, the last names another document's too."""
    found = [f"Ada {key}ito met Bo {key}und near the {key}lake on day {i}." for i in range(6)]
    if other:
        found[-1] += f" Ada {other}ito came too."
    return found


def scattered(seed: int) -> np.ndarray:
    """Six unit rows in five random directions: a concept each, the first one with the last row as a second member."""
    x = np.random.default_rng(seed).normal(size=(6, 32))
    x[5] = x[0]
    return (x / np.linalg.norm(x, axis=1, keepdims=True)).astype(np.float32)


def grown(url: str) -> str:
    """Corpus `c` with both layers and the default passport profile bound, epoch 1 published over three documents,
    and its refresh queued; the passport profile's id."""
    bound(url, structural=ABSOLUTE)
    profile = bind(url, name="d", passport=dict(CONFIG))["passport"]
    write(
        url, ("d1", scattered(1), texts("A")), ("d2", scattered(2), texts("B")), ("d3", scattered(3), texts("C", "B"))
    )
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    return profile


def refreshed(url: str) -> bool:
    """One refresh job, if one is claimable, by a description worker that validates its jobs and events."""
    handlers = {concepts.JOB: concepts.refresh_concepts}
    with Worker(role_url(url, "description"), "description", handlers, validate=validate) as worker:
        return worker.run_once()


def planted(url: str, changes: dict[str, str], *statements: tuple[str, Any], scheduled: bool = True) -> int:
    """The graph changed by `statements`, then published as the next epoch with `changes`, and, if `scheduled`, its
    refresh queued; the epoch."""
    with connect(url) as admin:
        for statement, params in statements:
            admin.execute(statement, params)
        [(epoch, through, growth_run)] = admin.execute(REPUBLISH).fetchall()
        for node, change in changes.items():
            admin.execute("INSERT INTO graph.epoch_changes VALUES ('c', %s, %s, %s)", (epoch, node, change))
    payload = {"epoch": epoch, "cause": "consolidation", "through_batch_seq": through, "growth_run": growth_run}
    payload |= {"counts": {}, "changed_concepts": len(changes), "changed_entities": 0}
    publish(url, envelope(EPOCH, f"epoch:{epoch}", payload))
    if scheduled:
        schedule(url)
    return int(epoch)


def members(url: str, node: str) -> list[int]:
    return [
        chunk for (chunk,) in rows(url, "SELECT chunk_id FROM graph.chunk_concepts WHERE concept_id = %s", key(node))
    ]


def key(node: str) -> int:
    return int(node.split(":")[1])


def summary(url: str, node: str, state: str = "fresh", shift: float = 0.2) -> None:
    """A summary of `node` written over its members now, under a summary profile of `stale_shift` `shift`."""
    with connect(url, "coordinator") as conn:
        config = Jsonb({"stale_shift": shift})
        [(profile,)] = conn.execute("SELECT pipeline.register_profile('summary', 's', %s)", (config,)).fetchall()
    sketch = passport.sketch(members(url, node), CONFIG["sketch"]["size"])
    with connect(url, "description") as conn:
        conn.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, members_sketch,"
            " summary_profile) VALUES ('c', %s, %s, 'T', 'x', '[]', %s::bigint[], %s)",
            (node, state, sketch, profile),
        )


def states(url: str) -> dict[str, str]:
    return dict(rows(url, "SELECT node_ref, state FROM description.summaries"))


def expected(url: str) -> dict[str, dict[str, Any]]:
    """Each passport's parts by 06 §3 and §7.2, from whole tables read as the administrator: the active concepts of
    the active run within the newest epoch's batch, over their current member chunks."""
    [(epoch, through)] = rows(url, "SELECT epoch, through_batch_seq FROM graph.epochs ORDER BY epoch DESC LIMIT 1")
    active = dict(rows(url, ACTIVE, through))
    members: dict[int, list[tuple[int, str, list[float]]]] = defaultdict(list)
    for concept, chunk, text, vector in rows(url, MEMBERS, through, through):
        if concept in active:
            members[concept].append((chunk, text, vector))
    mentions: dict[int, list[tuple[int, str, float]]] = defaultdict(list)
    for chunk, entity, form, specificity in rows(url, MENTIONS):
        mentions[chunk].append((entity, form, specificity))
    parts = {}
    for concept, centroid in active.items():
        held = members[concept]
        counts = sum((passport.term_counts(text, STOP) for _, text, _ in held), Counter())
        chunks = Counter((entity, form, s) for chunk, _, _ in held for entity, form, s in mentions[chunk])
        vectors = np.array([v for *_, v in held], dtype=np.float64).reshape(len(held), len(centroid))
        ids = [chunk for chunk, *_ in held]
        parts[f"concept:{concept}"] = {
            "terms": passport.kept(counts, CONFIG["terms"]["kept_per_node"]),
            "member_count": len(held),
            "sketch": passport.sketch(ids, CONFIG["sketch"]["size"]),
            "entities": passport.top_entities(((e, f, n, s) for (e, f, s), n in chunks.items()), ENTITIES),
            "medoids": passport.medoids(ids, vectors, np.array(centroid), *MEDOIDS),
            "basis": {"epoch": epoch},
        }
    return parts


def found(url: str) -> dict[str, dict[str, Any]]:
    """Each stored passport's parts, as `expected` gives them."""
    terms: dict[str, dict[str, int]] = defaultdict(dict)
    for node, term, tf in rows(url, "SELECT node_ref, term, tf FROM description.node_terms"):
        terms[node][term] = tf
    return {
        node: {
            "terms": terms[node],
            "member_count": count,
            "sketch": sketch,
            "entities": entities,
            "medoids": medoids,
            "basis": basis,
        }
        for node, count, sketch, entities, medoids, _, basis, _ in rows(url, STORED)
    }


def unbased(parts: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The parts without their basis."""
    return {node: {k: v for k, v in part.items() if k != "basis"} for node, part in parts.items()}


def ordered(nodes: Any) -> list[str]:
    """Node references in the order of their ids, as the job takes them."""
    return sorted(nodes, key=key)


def merged(absorbed: str, into: str) -> list[tuple[str, dict[str, int]]]:
    """The statements that merge concept `absorbed` into `into`, its memberships moved."""
    pair = {"x": key(absorbed), "y": key(into)}
    moved = """
    UPDATE graph.chunk_concepts SET concept_id = %(y)s WHERE concept_id = %(x)s
      AND chunk_id NOT IN (SELECT chunk_id FROM graph.chunk_concepts WHERE concept_id = %(y)s)
    """
    return [
        (moved, pair),
        ("DELETE FROM graph.chunk_concepts WHERE concept_id = %(x)s", pair),
        ("UPDATE graph.concepts SET status = 'merged', redirect_to = %(y)s WHERE concept_id = %(x)s", pair),
    ]


def status(node: str, value: str) -> tuple[str, tuple[str, int]]:
    return "UPDATE graph.concepts SET status = %s WHERE concept_id = %s", (value, key(node))


def consistent(url: str) -> None:
    """`term_totals` and `level_stats` are the sums of the concepts' stored counts (PL-58)."""
    summed = "SELECT 0, term, sum(tf)::bigint FROM description.node_terms GROUP BY term ORDER BY 2"
    assert rows(url, "SELECT level, term, f FROM description.term_totals ORDER BY 2") == rows(url, summed)
    [(nodes,)] = rows(url, "SELECT count(*) FROM description.passports")
    [(total,)] = rows(url, "SELECT coalesce(sum(tf), 0)::bigint FROM description.node_terms")
    assert rows(url, "SELECT nodes, terms_total FROM description.level_stats") == [(nodes, total)]


def test_every_active_concept_gets_the_passport_of_its_member_chunks(url: str, growth: str) -> None:
    profile = grown(url)
    assert refreshed(url)
    parts = expected(url)
    assert found(url) == parts and len(parts) > 3
    consistent(url)
    totals, nodes, total = Counter[str](), 0, 0
    stored = {node: top for node, *_, top, _, _ in rows(url, STORED)}
    for node in ordered(parts):  # each ranked with the level's totals after its own counts, before the next node's
        totals.update(parts[node]["terms"])
        nodes, total = nodes + 1, total + sum(parts[node]["terms"].values())
        assert stored[node] == passport.top_terms(parts[node]["terms"], totals, total / nodes, TERMS)
    assert all(stored.values()) and any(part["entities"] for part in parts.values())
    [(_, status, result)] = rows(url, JOBS, concepts.JOB)
    assert status == "succeeded" and result == {
        "scope": "concepts",
        "basis": {"epoch": 1},
        "nodes_updated": len(parts),
        "summaries_staled": 0,
        "passport_profile": profile,
    }
    assert [e["payload"] for e in logged_events(url) if e["event_type"] == concepts.UPDATED] == [result]
    assert rows(url, "SELECT stream, epoch FROM description_api.passports_v1, description.applied LIMIT 1") == [
        ("concepts", 1)
    ]


def test_each_change_of_the_table_and_a_node_no_epoch_touched_keeps_its_passport(url: str, growth: str) -> None:
    grown(url)
    assert refreshed(url)
    nodes = ordered(found(url))
    x, y, p, q, r, v, t, z, w, untouched = nodes[:10]  # x into y, p into q, r into v; t split; z dormant
    for node in (x, y, t, z, w):
        summary(url, node)
    summary(url, q, shift=0.9)  # its members shift less than its own profile's threshold
    summary(url, v, "failed")  # only a fresh summary turns stale
    before = {node: stamp for node, *_, stamp in rows(url, STORED)}
    changes = {x: "merged", y: "members_changed", p: "merged", q: "members_changed", r: "merged"}
    changes |= {v: "members_changed", t: "split", z: "status_changed", w: "members_changed"}
    statements = [*merged(x, y), *merged(p, q), *merged(r, v), status(t, "split"), status(z, "dormant")]
    epoch = planted(url, changes | {"entity:1": "members_changed"}, *statements)
    assert refreshed(url)
    after = found(url)
    assert not {x, p, r, t, z} & after.keys()  # merged, split, dormant: no passport (06 §7.2)
    assert unbased(after) == unbased(expected(url))
    assert {node for node, part in after.items() if part["basis"]["epoch"] == epoch} == {y, q, v, w}
    assert {node: stamp for node, *_, stamp in rows(url, STORED)}[untouched] == before[untouched]  # untouched (06 §7.6)
    sketches = dict(rows(url, "SELECT node_ref, members_sketch FROM description.summaries"))
    shift = {n: 1 - passport.similarity(sketches[n], after[n]["sketch"], CONFIG["sketch"]["size"]) for n in (y, q, v)}
    assert min(shift.values()) > 0.2 and max(shift.values()) < 0.9  # all three beyond 0.2, below 0.9
    assert states(url) == {x: "closed", y: "stale", q: "fresh", v: "failed", t: "closed", z: "closed", w: "fresh"}
    [*_, (_, _, result)] = rows(url, JOBS, concepts.JOB)
    assert (result["nodes_updated"], result["summaries_staled"]) == (9, 1)  # the entity reference is ignored
    consistent(url)
    planted(url, {z: "status_changed"}, status(z, "active"))
    assert refreshed(url)
    assert found(url)[z] == expected(url)[z] and states(url)[z] == "stale"  # active again: its summary comes back stale
    consistent(url)


def test_a_job_works_through_the_newest_epoch_and_the_next_one_recomputes_nothing(url: str, growth: str) -> None:
    grown(url)  # epoch 1's refresh queued
    x = ordered(expected(url))[0]
    dormant = ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (int(x.split(":")[1]),))
    epoch = planted(url, {x: "status_changed"}, dormant, scheduled=False)
    assert refreshed(url)  # the job of epoch 1, through epoch 2
    assert found(url) == expected(url) and x not in found(url)
    assert {part["basis"]["epoch"] for part in found(url).values()} == {epoch}
    before = rows(url, STORED)
    schedule(url)  # epoch 2's own trigger
    assert refreshed(url)
    assert rows(url, STORED) == before  # the same basis and stamps
    [(_, _, first), (_, _, second)] = rows(url, JOBS, concepts.JOB)
    assert first["basis"] == second["basis"] == {"epoch": epoch} and second["nodes_updated"] == 0
    assert rows(url, "SELECT epoch FROM description.applied") == [(epoch,)]
    consistent(url)


def test_the_set_based_repair_removes_passports_no_change_names_and_restores_one(url: str, growth: str) -> None:
    grown(url)
    assert refreshed(url)
    x, v = ordered(found(url))[1:3]
    for node in (x, v):
        summary(url, node)
    retired = (
        "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state) VALUES (%s, %s, %s, %s)"
    )
    [(run,)] = rows(url, f"{retired} RETURNING growth_run", "c", "g", "e", "retired")
    regrown = ("UPDATE graph.concepts SET growth_run = %s WHERE concept_id = %s", (run, key(v)))  # left in the old run
    planted(url, {}, status(x, "dormant"), regrown)
    assert refreshed(url)
    assert not {x, v} & found(url).keys() and states(url) == {x: "closed", v: "closed"}
    consistent(url)
    planted(url, {}, status(x, "active"))
    assert refreshed(url)
    assert found(url)[x] == expected(url)[x] and states(url) == {x: "stale", v: "closed"}
    [*_, (_, _, result)] = rows(url, JOBS, concepts.JOB)
    assert (result["nodes_updated"], result["summaries_staled"]) == (1, 1)
    consistent(url)


def test_a_crash_between_nodes_then_the_retry_ends_in_the_rows_of_a_job_without_one(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url)
    crashed = once(monkeypatch, concepts, "refreshed")
    with contextlib.suppress(Crash):
        refreshed(url)
    [(first, *_, stamp)] = rows(url, STORED)  # the first node's transaction committed
    assert crashed.is_set()
    [(job_id, _, _)] = rows(url, JOBS, concepts.JOB)
    with connect(url) as admin:
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    assert refreshed(url)
    parts = expected(url)
    assert found(url) == parts
    assert [(node, at) for node, *_, at in rows(url, STORED) if node == first] == [(first, stamp)]  # on the basis
    [(_, status, result)] = rows(url, JOBS, concepts.JOB)
    assert status == "succeeded" and result["nodes_updated"] == len(parts) - 1  # a repeat skips it (06 §7.6)
    consistent(url)


@pytest.mark.parametrize("late", ["write", "removal"])
def test_an_attempt_whose_lease_ran_out_leaves_a_node_a_later_attempt_wrote(url: str, growth: str, late: str) -> None:
    """The late attempt computed the node on epoch 1, as active or, with a batch bound before the node's batch, as not
    active; it writes after a later attempt of its job wrote the node on epoch 2 (06 §7.6)."""
    profile = grown(url)
    planted(url, {})
    assert refreshed(url)  # every passport on epoch 2
    [(through,)] = rows(url, "SELECT through_batch_seq FROM graph.epochs WHERE epoch = 1")
    tables = [STORED] + [f"SELECT * FROM description.{t} ORDER BY 1, 2, 3" for t in ("node_terms", "term_totals")]
    tables.append("SELECT * FROM description.level_stats")
    before = [rows(url, query) for query in tables]
    concept = key(ordered(found(url))[0])
    named = {"corpus": "c", "applied": 0, "epoch": 1, "through": through if late == "write" else 0, "concept": concept}
    with connect(url, "description") as conn:
        assert concepts.refreshed(conn, named, profile, CONFIG) == (False, False)
    assert [rows(url, query) for query in tables] == before


def test_two_epochs_coalesced_into_one_job_give_the_parts_of_two_jobs(url: str, growth: str) -> None:
    grown(url)  # epoch 1's refresh queued and not run
    x = int(ordered(expected(url))[0].split(":")[1])
    dormant = ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (x,))
    epoch = planted(url, {f"concept:{x}": "status_changed"}, dormant)
    assert [status for _, status, _ in rows(url, JOBS, concepts.JOB)] == ["queued"]  # raised to the newer epoch
    assert refreshed(url) and not refreshed(url)
    assert found(url) == expected(url) and f"concept:{x}" not in found(url)  # the parts two jobs leave
    assert {part["basis"]["epoch"] for part in found(url).values()} == {epoch}
    consistent(url)


def test_a_concept_of_an_unpublished_batch_gets_none_and_a_chunk_an_unapplied_batch_retires_still_counts(
    url: str, growth: str
) -> None:
    """Epoch 1 published; batch 2 applied by both layers and not published; batch 3 sealed, retiring `d1`'s chunks,
    and not applied (as the analytics export's test grows it)."""
    bound(url, structural=ABSOLUTE)
    bind(url, name="d", passport=dict(CONFIG))
    write(url, *((f"d{centre + 1}", around(centre, centre + 1), texts("ABC"[centre])) for centre in range(3)))
    sealed(url)
    assert run(url)
    settle(url)
    schedule(url)
    assert run(url, epochs.JOB)
    schedule(url)
    write(url, ("d4", -around(0, 4), texts("D")), ("d5", around(1, 7), texts("E")))  # d5 joins d2's concepts
    sealed(url)
    assert run(url)
    settle(url)
    write(url, ("d1", around(2, 3), texts("F")), version=2)
    sealed(url)
    assert refreshed(url)
    later = {f"concept:{c}" for (c,) in rows(url, "SELECT concept_id FROM graph.concepts WHERE created_batch_seq = 2")}
    [(joined,)] = rows(
        url,
        "SELECT count(*) FROM graph.chunk_concepts m JOIN graph.concepts c USING (concept_id)"
        " WHERE m.assigned_batch_seq = 2 AND c.created_batch_seq = 1",
    )
    assert later and not later & found(url).keys() and joined
    assert found(url) == expected(url)
    [(retired,)] = rows(url, "SELECT count(*) FROM ingestion.chunks WHERE retired_batch_seq = 3")
    assert retired and any("aito" in part["terms"] for part in found(url).values())  # `d1`'s, retired by batch 3
    consistent(url)
