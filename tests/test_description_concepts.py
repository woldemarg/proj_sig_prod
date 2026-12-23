"""`description.refresh_concepts` (06 §7.2, §7.6; plan WP7.3) on a corpus grown by the real handlers of both layers,
with merges, dormancy and returns planted between epochs. Every active concept within the epoch's batch has the
passport of its current member chunks; each row of the change table does what 06 §7.2 says; `term_totals` and
`level_stats` equal the sums of `node_terms` after every job; a node no epoch touched keeps its passport; a crash
between nodes, then the retry, ends in the rows of a job without one; two epochs coalesced into one job give the parts
two jobs give; a concept of an unpublished batch gets no passport, and a chunk a sealed, unapplied batch retires still
gives its terms. Under adaptive centring a passport reads its centroid and its run's means in one frame, and after a
regrow's switch the old run's epoch has none, so nothing is written."""

import contextlib
from collections import Counter, defaultdict
from typing import Any

import numpy as np
import pytest
from descriptiontest import CONFIG, described, grown, key, planted, states, summary, texts
from entitytest import bound, settle
from graphtest import (
    ABSOLUTE,
    ADAPTIVE,
    MEAN,
    SCRIPT_MEANS,
    around,
    jobs,
    latin,
    moved,
    read_on,
    rebind,
    run,
    schedule,
    sealed,
    switched,
    write,
)
from ig_common.worker import Task
from ig_description import concepts, passport
from ig_graph import epochs
from pgtest import connect, needs_database, rows
from pipelinetest import Crash, bind, logged_events, once, reclaim
from psycopg.types.json import Jsonb

pytestmark = needs_database
STOP = passport.stop_words(CONFIG["terms"], None)
ENTITIES, TERMS = CONFIG["entities"]["count"], CONFIG["terms"]["count"]
MEDOIDS = (CONFIG["medoids"]["candidates"], CONFIG["medoids"]["count"], CONFIG["medoids"]["diversity"])
JOBS = "SELECT job_id::text, status, result FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
TABLES = [
    *(f"SELECT * FROM description.{t} ORDER BY 1, 2, 3" for t in ("passports", "node_terms", "node_entities")),
    "SELECT * FROM description.term_totals ORDER BY 1, 2, 3",
    "SELECT * FROM description.level_stats",
    "SELECT node_ref, state FROM description.summaries ORDER BY 1",
]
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
SELECT x.chunk_id, x.entity_id, e.canonical_form, coalesce(n.specificity, 0), e.label, n.mention_degree,
       n.anchor_status = 'bridging'
FROM graph.chunk_entities x
JOIN graph_api.entity_nodes_v1 n USING (entity_id) JOIN entity.entities e USING (entity_id)
WHERE x.link_type = 'mention'
"""
STORED = """
SELECT node_ref, member_count, members_sketch, top_entities, medoid_chunks, entity_profile, top_terms, basis,
       updated_at
FROM description.passports ORDER BY node_ref
"""


def members(url: str, node: str) -> list[int]:
    return [
        chunk for (chunk,) in rows(url, "SELECT chunk_id FROM graph.chunk_concepts WHERE concept_id = %s", key(node))
    ]


def expected(url: str, centred: bool = False) -> dict[str, dict[str, Any]]:
    """Each passport's parts by 06 §3 and §7.2, from whole tables read as the administrator: the active concepts of
    the active run within the newest epoch's batch, over their current member chunks; `centred`, the representative
    chunks among the members' rows as the growth read them, on its run's Latin mean (the texts are Latin)."""
    [(epoch, through)] = rows(url, "SELECT epoch, through_batch_seq FROM graph.epochs ORDER BY epoch DESC LIMIT 1")
    active = dict(rows(url, ACTIVE, through))
    members: dict[int, list[tuple[int, str, list[float]]]] = defaultdict(list)
    for concept, chunk, text, vector in rows(url, MEMBERS, through, through):
        if concept in active:
            members[concept].append((chunk, text, vector))
    mentions: dict[int, list[tuple[Any, ...]]] = defaultdict(list)
    for chunk, *mention in rows(url, MENTIONS):
        mentions[chunk].append(tuple(mention))
    parts = {}
    for concept, centroid in active.items():
        held = members[concept]
        grams = (CONFIG["terms"]["ngrams"], CONFIG["terms"]["min_letters"])  # the default profile's: no digit-only word
        counts = sum((passport.term_counts(text, STOP, *grams) for _, text, _ in held), Counter())
        chunks = Counter(mention for chunk, _, _ in held for mention in mentions[chunk])
        bridging = ((e, form, n, s) for (e, form, s, _, _, bridges), n in chunks.items() if bridges)
        named = [(e, form, label, n, degree) for (e, form, _, label, degree, _), n in chunks.items()]
        vectors = np.array([v for *_, v in held], dtype=np.float64).reshape(len(held), len(centroid))
        vectors = latin(vectors, read_on(url)) if centred else vectors
        ids = [chunk for chunk, *_ in held]
        parts[f"concept:{concept}"] = {
            "terms": passport.kept(counts, CONFIG["terms"]["kept_per_node"]),
            "member_count": len(held),
            "sketch": passport.sketch(ids, CONFIG["sketch"]["size"]),
            "entities": passport.top_entities(bridging, ENTITIES),
            "profile": passport.entity_profile(named, len(held), CONFIG["entities"]["per_label"], capped=False),
            "stored": {e: n for e, _, _, n, _ in named},
            "medoids": passport.medoids(ids, vectors, np.array(centroid), *MEDOIDS),
            "basis": {"epoch": epoch},
        }
    return parts


def found(url: str) -> dict[str, dict[str, Any]]:
    """Each stored passport's parts, as `expected` gives them."""
    terms: dict[str, dict[str, int]] = defaultdict(dict)
    for node, term, tf in rows(url, "SELECT node_ref, term, tf FROM description.node_terms"):
        terms[node][term] = tf
    stored: dict[str, dict[int, int]] = defaultdict(dict)
    for node, entity, chunks in rows(url, "SELECT node_ref, entity_id, chunks FROM description.node_entities"):
        stored[node][entity] = chunks
    assert terms.keys() | stored.keys() <= {node for node, *_ in rows(url, STORED)}  # a node without one has no rows
    return {
        node: {
            "terms": terms[node],
            "member_count": count,
            "sketch": sketch,
            "entities": entities,
            "profile": profile,
            "stored": stored[node],
            "medoids": medoids,
            "basis": basis,
        }
        for node, count, sketch, entities, medoids, profile, _, basis, _ in rows(url, STORED)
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


@pytest.mark.parametrize("centred", [False, True])
def test_every_active_concept_gets_the_passport_of_its_member_chunks(url: str, growth: str, centred: bool) -> None:
    if centred:  # the representative chunks are then the nearest the centroid among the rows the growth read
        rebind(url, growth, "centred", script_means=SCRIPT_MEANS)
    profile = grown(url)["passport"]
    assert described(url)
    parts = expected(url, centred)
    assert found(url) == parts and len(parts) > 3
    other = expected(url, not centred)
    assert [parts[n]["medoids"] for n in parts] != [other[n]["medoids"] for n in parts], "premise: the spaces differ"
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


COUNTED = """
SELECT 'concept:' || m.concept_id, e.label, count(DISTINCT x.entity_id), count(*)
FROM graph_api.chunk_concepts_v1 m JOIN graph_api.chunk_entities_v1 x USING (corpus_id, chunk_id)
JOIN entity_api.entities_v1 e USING (entity_id) WHERE x.link_type = 'mention' GROUP BY 1, 2
"""


def labelled(url: str) -> dict[tuple[str, str], tuple[int, int]]:
    """Each stored profile's entities and chunks by node and type."""
    profiles = rows(url, "SELECT node_ref, entity_profile FROM description_api.passports_v1")
    return {(n, part["label"]): (part["entities"], part["chunks"]) for n, p in profiles for part in p["labels"]}


@pytest.mark.parametrize("cap", [None, 1])
def test_a_profile_counts_every_mention_by_type_also_beyond_the_cap_of_the_stored_rows(
    url: str, growth: str, cap: int | None
) -> None:
    kept = {} if cap is None else {"kept_per_node": cap}
    grown(url, passport=CONFIG | {"entities": CONFIG["entities"] | kept})
    with connect(url) as admin:  # a hub: counted by its type, though no bridging anchor
        admin.execute("UPDATE graph.entity_nodes SET anchor_status = 'hub' WHERE entity_id = 1")
    assert described(url)
    counted = {(node, label): (entities, chunks) for node, label, entities, chunks in rows(url, COUNTED)}
    assert labelled(url) == counted and max(n for n, _ in counted.values()) > 1
    parts = expected(url)
    assert any(1 in part["stored"] for part in parts.values()), "premise: a concept mentions the hub"
    if cap is None:
        assert found(url) == parts
    for node, part in found(url).items():
        most = sorted(parts[node]["stored"].items(), key=lambda en: (-en[1], en[0]))[:cap]
        assert part["stored"] == dict(most)
        assert part["profile"]["capped"] == (len(parts[node]["stored"]) > len(most))


def test_a_profile_without_the_cap_writes_no_entity_profile_and_clears_the_rows(url: str, growth: str) -> None:
    grown(url)
    assert described(url)
    assert rows(url, "SELECT FROM description.node_entities")
    without = Jsonb(CONFIG | {"entities": {"count": 5}})
    with connect(url, "coordinator") as conn:
        [(profile,)] = conn.execute("SELECT pipeline.register_profile('passport', 'before', %s)", (without,)).fetchall()
        conn.execute("UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE kind = 'passport'", (profile,))
    planted(url, dict.fromkeys(found(url), "members_changed"))
    assert described(url)
    assert set(rows(url, "SELECT passport_profile, entity_profile FROM description.passports")) == {(profile, None)}
    assert not rows(url, "SELECT FROM description.node_entities")


def test_a_profile_that_caps_the_stored_rows_without_the_names_per_type_fails_its_job_at_once(
    url: str, growth: str
) -> None:
    grown(url, passport=CONFIG | {"entities": {"count": 5, "kept_per_node": 200}})
    assert described(url)
    assert jobs(url, concepts.JOB) == [("dead", 1, "profile_mismatch")]


def test_under_adaptive_centring_each_passport_reads_its_centroid_and_its_run_s_means_in_one_frame(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A move commits after the job began and before its first node is read: every passport reads the moved centroid
    with the moved means, never one without the other (04 §3.3, step 3c)."""
    rebind(url, growth, "adaptive", **ADAPTIVE)
    grown(url)
    check, done = Task.check, []

    def moving(task: Task) -> None:
        if not done:
            done.append(moved(url))
        check(task)

    monkeypatch.setattr(Task, "check", moving)
    assert described(url) and done
    assert not np.allclose(read_on(url), MEAN), "premise: the run's means are not its profile's"
    parts = expected(url, centred=True)
    assert found(url) == parts and len(parts) > 3


def test_after_a_regrow_s_switch_a_job_on_the_old_run_s_epoch_reads_no_frame_and_writes_nothing(
    url: str, growth: str
) -> None:
    """The newest epoch, which changed every node, is the old run's: its nodes and the new run's are left to the
    switch's epoch, the passports as they were (04 §7.7)."""
    rebind(url, growth, "adaptive", **ADAPTIVE)
    grown(url)
    assert described(url)
    before = [rows(url, query) for query in TABLES]
    planted(url, dict.fromkeys(found(url), "members_changed"))
    switched(url)
    assert described(url)
    assert [rows(url, query) for query in TABLES] == before
    [*_, (_, status, result)] = rows(url, JOBS, concepts.JOB)
    assert (status, result["nodes_updated"]) == ("succeeded", 0)


def test_each_change_of_the_table_and_a_node_no_epoch_touched_keeps_its_passport(url: str, growth: str) -> None:
    grown(url)
    assert described(url)
    nodes = ordered(found(url))
    x, y, p, q, r, v, t, z, w, untouched = nodes[:10]  # x into y, p into q, r into v; t split; z dormant
    for node in (x, y, t, z, w):
        summary(url, node, members(url, node))
    summary(url, q, members(url, q), shift=0.9)  # its members shift less than its own profile's threshold
    summary(url, v, members(url, v), "failed")  # only a fresh summary turns stale
    before = {node: stamp for node, *_, stamp in rows(url, STORED)}
    changes = {x: "merged", y: "members_changed", p: "merged", q: "members_changed", r: "merged"}
    changes |= {v: "members_changed", t: "split", z: "status_changed", w: "members_changed"}
    statements = [*merged(x, y), *merged(p, q), *merged(r, v), status(t, "split"), status(z, "dormant")]
    epoch = planted(url, changes | {"entity:1": "members_changed"}, *statements)
    assert described(url)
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
    assert described(url)
    assert found(url)[z] == expected(url)[z] and states(url)[z] == "stale"  # active again: its summary comes back stale
    consistent(url)


def test_a_job_works_through_the_newest_epoch_and_the_next_one_recomputes_nothing(url: str, growth: str) -> None:
    grown(url)  # epoch 1's refresh queued
    x = ordered(expected(url))[0]
    dormant = ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (int(x.split(":")[1]),))
    epoch = planted(url, {x: "status_changed"}, dormant, scheduled=False)
    assert described(url)  # the job of epoch 1, through epoch 2
    assert found(url) == expected(url) and x not in found(url)
    assert {part["basis"]["epoch"] for part in found(url).values()} == {epoch}
    before = rows(url, STORED)
    schedule(url)  # epoch 2's own trigger
    assert described(url)
    assert rows(url, STORED) == before  # the same basis and stamps
    [(_, _, first), (_, _, second)] = rows(url, JOBS, concepts.JOB)
    assert first["basis"] == second["basis"] == {"epoch": epoch} and second["nodes_updated"] == 0
    assert rows(url, "SELECT epoch FROM description.applied") == [(epoch,)]
    consistent(url)


def test_the_set_based_repair_removes_passports_no_change_names_and_restores_one(url: str, growth: str) -> None:
    grown(url)
    assert described(url)
    x, v = ordered(found(url))[1:3]
    for node in (x, v):
        summary(url, node, members(url, node))
    retired = (
        "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state) VALUES (%s, %s, %s, %s)"
    )
    [(run,)] = rows(url, f"{retired} RETURNING growth_run", "c", "g", "e", "retired")
    regrown = ("UPDATE graph.concepts SET growth_run = %s WHERE concept_id = %s", (run, key(v)))  # left in the old run
    planted(url, {}, status(x, "dormant"), regrown)
    assert described(url)
    assert not {x, v} & found(url).keys() and states(url) == {x: "closed", v: "closed"}
    consistent(url)
    planted(url, {}, status(x, "active"))
    assert described(url)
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
        described(url)
    [(first, *_, stamp)] = rows(url, STORED)  # the first node's transaction committed
    assert crashed.is_set()
    [(job_id, _, _)] = rows(url, JOBS, concepts.JOB)
    with connect(url) as admin:
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    assert described(url)
    parts = expected(url)
    assert found(url) == parts
    assert [(node, at) for node, *_, at in rows(url, STORED) if node == first] == [(first, stamp)]  # on the basis
    [(_, status, result)] = rows(url, JOBS, concepts.JOB)
    assert status == "succeeded" and result["nodes_updated"] == len(parts) - 1  # a repeat skips it (06 §7.6)
    consistent(url)


def test_the_repair_writes_a_passport_of_another_profile_again(url: str, growth: str) -> None:
    """What a `repassport` cancelled before its switch leaves behind (09 §8, rule 5)."""
    grown(url)
    assert described(url)
    x, *others = ordered(found(url))
    before = {node: stamp for node, *_, stamp in rows(url, STORED)}
    with connect(url) as admin:
        other = "UPDATE description.passports SET passport_profile = 'passport:other@000000000000', top_terms = '[]'"
        admin.execute(other + " WHERE node_ref = %s", (x,))
    planted(url, {})
    assert described(url)
    assert found(url)[x] == expected(url)[x]
    assert {node: stamp for node, *_, stamp in rows(url, STORED) if node in others} == {n: before[n] for n in others}
    assert len(rows(url, "SELECT DISTINCT passport_profile FROM description.passports")) == 1
    consistent(url)


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("late", ["write", "removal"])
def test_an_attempt_whose_lease_ran_out_leaves_a_node_a_later_attempt_wrote(
    url: str, growth: str, late: str, cancelled: bool
) -> None:
    """The late attempt computed the node on epoch 1, as active or, with a batch bound before the node's batch, as not
    active; it writes after a later attempt of its job wrote the node on epoch 2 (06 §7.6), or, the attempt of a
    cancelled `repassport`, after the bound profile's refresh did (09 §8, rule 5)."""
    bound = grown(url)["passport"]
    profile = "passport:cancelled@000000000000" if cancelled else bound
    planted(url, {})
    assert described(url)  # every passport on epoch 2
    [(through, run_id)] = rows(url, "SELECT through_batch_seq, growth_run FROM graph.epochs WHERE epoch = 1")
    before = [rows(url, query) for query in TABLES]
    concept = key(ordered(found(url))[0])
    named = {"corpus": "c", "applied": 0, "epoch": 1, "through": through if late == "write" else 0, "concept": concept}
    with connect(url, "description") as conn:
        assert concepts.refreshed(conn, named | {"run": run_id, "profile": profile}, CONFIG) == (False, False)
    assert [rows(url, query) for query in TABLES] == before


def test_an_attempt_whose_lease_ran_out_restores_no_node_a_later_attempt_removed(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The late attempt computed the node on epoch 1 as active; before its write, the next epoch made the node dormant
    and a later job removed its passport and closed its summary (06 §7.6)."""
    profile = grown(url)["passport"]
    assert described(url)
    concept = key(ordered(found(url))[0])
    node = f"concept:{concept}"
    summary(url, node, [concept])
    [(through, run_id)] = rows(url, "SELECT through_batch_seq, growth_run FROM graph.epochs WHERE epoch = 1")
    original, after = concepts.ahead, []

    def late(conn: Any, named: Any) -> bool:
        monkeypatch.setattr(concepts, "ahead", original)
        dormant = ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (concept,))
        planted(url, {node: "status_changed"}, dormant)
        assert described(url)
        after.append([rows(url, query) for query in TABLES])
        return bool(original(conn, named))

    monkeypatch.setattr(concepts, "ahead", late)
    named = {"corpus": "c", "applied": 1, "epoch": 1, "through": through, "concept": concept, "run": run_id}
    with connect(url, "description") as conn:
        assert concepts.refreshed(conn, named | {"profile": profile}, CONFIG) == (False, False)
    assert after and [rows(url, query) for query in TABLES] == after[0]
    assert node not in found(url) and states(url)[node] == "closed"


def test_two_epochs_coalesced_into_one_job_give_the_parts_of_two_jobs(url: str, growth: str) -> None:
    grown(url)  # epoch 1's refresh queued and not run
    x = int(ordered(expected(url))[0].split(":")[1])
    dormant = ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (x,))
    epoch = planted(url, {f"concept:{x}": "status_changed"}, dormant)
    assert [status for _, status, _ in rows(url, JOBS, concepts.JOB)] == ["queued"]  # raised to the newer epoch
    assert described(url) and not described(url)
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
    assert described(url)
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
